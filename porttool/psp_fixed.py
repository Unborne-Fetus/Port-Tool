"""Bounded static proof for a fixed-address PSP Allegrex ELF entry."""
import struct

_USER_START = 0x08800000
_USER_END = 0x0A000000


def load_psp_fixed_elf(data: bytes) -> tuple[int, list[tuple[int, int, int, bytes]]]:
    """Return (entry, [(VA, memory size, flags, file bytes)]).

    This intentionally does not support PRX relocation, libraries, imports,
    encrypted executables, or the PSP operating environment.
    """
    if len(data) < 52 or data[:7] != b"\x7fELF\x01\x01\x01":
        raise ValueError("expected a little-endian ELF32 header")
    kind, machine, version, entry, phoff, shoff, flags, eh, phsize, phnum, shsize, shnum, _ = (
        struct.unpack_from("<HHIIIIIHHHHHH", data, 16)
    )
    if (kind, machine, version) != (2, 8, 1) or flags & 0x00ff0000 != 0x00a20000:
        raise ValueError("expected fixed-address Allegrex ET_EXEC")
    if (eh != 52 or phsize != 32 or not 1 <= phnum <= 16 or phoff < eh
            or phoff + phnum * phsize > len(data)):
        raise ValueError("invalid program header table")
    if shoff or shnum:
        if shoff < eh or shsize != 40 or not 1 <= shnum <= 256 or shoff + shsize * shnum > len(data):
            raise ValueError("invalid section header table")
        for n in range(shnum):
            _, stype, _, _, _, size = struct.unpack_from("<6I", data, shoff + n * shsize)
            if stype in (4, 9) and size:
                raise ValueError("relocation sections are outside this fixed-address proof")
    segments = []
    for n in range(phnum):
        ptype, offset, va, _, fsize, msize, perms, align = struct.unpack_from("<8I", data, phoff + n * phsize)
        if ptype == 0:
            continue
        if ptype != 1 or perms not in (4, 5, 6):
            raise ValueError("unsupported program header type or permissions")
        if (not 0 < msize <= 65536 or fsize > msize or offset + fsize > len(data)
                or not _USER_START <= va < va + msize <= _USER_END
                or (align > 1 and (align & (align - 1) or (va - offset) % align))):
            raise ValueError("invalid segment bounds or alignment")
        if any(va < other + length and other < va + msize for other, length, _, _ in segments):
            raise ValueError("overlapping segment mappings")
        segments.append((va, msize, perms, data[offset:offset+fsize]))
    if entry % 4 or not any(p == 5 and va <= entry <= va + len(raw) - 4 for va, _, p, raw in segments):
        raise ValueError("entry is not file-backed executable data")
    return entry, segments


def recover_psp_fixed_entry_c(data: bytes) -> str:
    """Compile a bounded entry leaf, exposing mapped data only to generated host C."""
    entry, segs = load_psp_fixed_elf(data)
    va, _, _, executable = next(s for s in segs if s[2] == 5 and s[0] <= entry < s[0] + len(s[3]))
    start = entry - va
    end = min(len(executable), start + 256 * 4)
    if sum(len(raw) for _, _, p, raw in segs if p != 5) > 16384:
        raise ValueError("initialized data exceeds the proof budget")
    out = ["#include <stdint.h>"]
    for i, (_, size, perms, raw) in enumerate(segs):
        if perms == 5:
            continue
        qualifier = "const " if perms == 4 else ""
        init = ",".join(hex(x) for x in raw) or "0"
        out.append(f"{qualifier}uint8_t psp_data_{i}[{size}] = {{{init}}};")
    out.append("uint32_t porttool_psp_entry(void) {")
    initialized = {0}
    known = {0: 0}
    for pos in range(start, end - 3, 4):
        word, = struct.unpack_from("<I", executable, pos)
        if word == 0:
            continue
        if word == 0x03e00008:
            if pos + 8 > end or executable[pos+4:pos+8] != bytes(4) or 2 not in initialized:
                raise ValueError("return result or delay slot is unsupported")
            return "\n".join(out + ["    return r2;", "}", ""])
        op, rs, rt, imm = word >> 26, (word >> 21)&31, (word >> 16)&31, word&65535
        signed = imm if imm < 32768 else imm - 65536
        r = f"r{rs}" if rs else "UINT32_C(0)"
        t = f"r{rt}" if rt else "UINT32_C(0)"
        value = None
        if op == 15 and rs == 0:
            value = imm << 16
            expr = f"UINT32_C({value})"
        elif op in (9, 12, 13) and rs in initialized:
            arg, sign = {9: (signed & 0xffffffff, "+"), 12: (imm, "&"), 13: (imm, "|")}[op]
            expr = f"{r} {sign} UINT32_C({arg})"
            if rs in known:
                value = {9: (known[rs] + arg) & 0xffffffff, 12: known[rs] & arg, 13: known[rs] | arg}[op]
        elif op == 31 and (word & 63) == 0 and rs in initialized:  # Allegrex EXT
            pos_bits, size_bits = (word >> 6) & 31, ((word >> 11) & 31) + 1
            if pos_bits + size_bits > 32:
                raise ValueError("invalid Allegrex EXT field")
            mask = (1 << size_bits) - 1
            expr = f"({r} >> {pos_bits}) & UINT32_C({mask})"
            if rs in known:
                value = (known[rs] >> pos_bits) & mask
        elif op in (35, 36, 40, 43) and rs in known:
            address = (known[rs] + signed) & 0xffffffff
            width = 4 if op in (35, 43) else 1
            store = op in (40, 43)
            target = next(((i, address-base) for i, (base, size, p, _) in enumerate(segs)
                           if p in ((6,) if store else (4, 6)) and base <= address <= base+size-width), None)
            if target is None or address % width:
                raise ValueError("memory operation is not within an aligned declared data segment")
            i, off = target
            if store:
                if rt not in initialized:
                    raise ValueError("store reads an uninitialized source register")
                for n in range(width):
                    out.append(f"    psp_data_{i}[{off+n}] = (uint8_t)({t} >> {8*n});")
                continue
            expr = " | ".join(f"((uint32_t)psp_data_{i}[{off+n}] << {8*n})" for n in range(width))
        else:
            raise ValueError(f"unsupported or unresolved Allegrex operation at entry+{pos-start:#x}")
        if rt == 31:
            raise ValueError("entry modifies the return address")
        if rt:
            declare = "uint32_t " if rt not in initialized else ""
            out.append(f"    {declare}r{rt} = {expr};")
            initialized.add(rt)
            if value is not None:
                known[rt] = value
            else:
                known.pop(rt, None)
    raise ValueError("no supported return within the bounded entry")
