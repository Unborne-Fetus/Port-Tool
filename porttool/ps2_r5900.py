"""Conservative fixed R5900 ELF native CPU-only proof."""
import struct


def load_r5900_fixed_entry(data: bytes) -> tuple[int, int, bytes]:
    """Accept a small, stripped ELF32 executable with a single EE RX segment."""
    if len(data) < 52 or data[:7] != b"\x7fELF\x01\x01\x01":
        raise ValueError("expected ELF32 little-endian header")
    kind, machine, version, entry, phoff, shoff, flags, eh, phsize, phnum, _, shnum, _ = (
        struct.unpack_from("<HHIIIIIHHHHHH", data, 16)
    )
    if (kind, machine, version) != (2, 8, 1) or flags & 0x00ff0000 != 0x00920000:
        raise ValueError("expected a fixed R5900 ET_EXEC")
    if (eh != 52 or phsize != 32 or phnum != 1 or phoff < eh
            or phoff + phsize > len(data) or shoff or shnum):
        raise ValueError("expected one program segment and no section table")
    ptype, off, va, _, filesz, memsz, perms, align = struct.unpack_from("<8I", data, phoff)
    if (ptype != 1 or perms != 5 or not 4 <= filesz == memsz <= 16384 or off + filesz > len(data)
            or not 0x00100000 <= va < va + memsz <= 0x02000000
            or not va <= entry <= va + filesz - 4 or entry % 4 or va % 4
            or (align > 1 and (align & (align - 1) or (va - off) % align))):
        raise ValueError("invalid fixed executable segment or entry")
    return va, entry, bytes(data[off:off+filesz])


def recover_r5900_entry_c(data: bytes) -> str:
    """Statically lower a straight-line leaf operating on the EE low 64-bit lanes.

    Upper lanes, IOP/VU, coprocessors, syscalls, interrupts, memory operations,
    dynamic control flow and trapping arithmetic are deliberately unsupported.
    """
    va, entry, code = load_r5900_fixed_entry(data)
    start = entry - va
    end = min(len(code), start + 128 * 4)
    initialized = {0}
    lines = ["#include <stdint.h>", "uint64_t porttool_r5900_leaf(void) {",
             "    uint64_t r[32] = {0};"]
    for pos in range(start, end-3, 4):
        word, = struct.unpack_from("<I", code, pos)
        if word == 0:
            continue
        if word == 0x03e00008:
            if pos + 8 > end or code[pos + 4:pos + 8] != bytes(4) or 2 not in initialized:
                raise ValueError("unverified return, delay slot or result")
            return "\n".join(lines + ["    return r[2];", "}", ""])
        op, rs, rt, rd, sa, fn = (word>>26, (word>>21)&31, (word>>16)&31, (word>>11)&31,
                                  (word>>6)&31, word&63)
        imm = word & 65535
        signed = imm if imm < 32768 else imm - 65536
        dst = rt
        a, b = f"r[{rs}]", f"r[{rt}]"
        if op == 15 and rs == 0:
            n = (signed << 16) & 0xffffffffffffffff
            expr = f"UINT64_C({n})"
        elif op in (12, 13, 14, 25, 9) and rs in initialized:
            if op == 25:  # DADDIU sign-extends the immediate to 64 bits.
                expr = f"{a} + UINT64_C({signed & 0xffffffffffffffff})"
            elif op == 9:  # ADDIU wraps at 32 bits then sign-extends the result.
                expr = (f"(uint64_t)(((uint32_t){a} + UINT32_C({signed & 0xffffffff})) "
                        "^ UINT32_C(2147483648)) - UINT64_C(2147483648)")
            else:
                mark = {12: "&", 13: "|", 14: "^"}[op]
                expr = f"{a} {mark} UINT64_C({imm})"
        elif op == 0 and fn in (0x2d, 0x2f) and sa == 0 and rs in initialized and rt in initialized:
            dst = rd
            expr = f"{a} {'+' if fn == 0x2d else '-'} {b}"
        elif op == 0 and fn in (0x38, 0x3a, 0x3c, 0x3e) and rs == 0 and rt in initialized:
            dst = rd
            shift = sa + (32 if fn in (0x3c, 0x3e) else 0)
            expr = f"{b} {'<<' if fn in (0x38, 0x3c) else '>>'} {shift}"
        else:
            raise ValueError(f"unsupported or uninitialized R5900 operation at entry+{pos-start:#x}")
        if dst == 31:
            raise ValueError("entry modifies the return register")
        if dst:
            lines.append(f"    r[{dst}] = {expr};")
            initialized.add(dst)
    raise ValueError("no supported return within bounded entry")
