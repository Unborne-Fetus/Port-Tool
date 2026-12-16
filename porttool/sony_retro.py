"""Sony executable probes and a strict PS1 static leaf-function proof."""
import struct


def probe_sony_executable(data: bytes, suffix: str = "") -> dict | None:
    """Return boot facts, not a compatibility or gameplay verdict."""
    if data.startswith(b"PS-X EXE"):
        result = dict(platform="ps1", format="ps-x-exe", architecture="mips-r3000a", valid=False)
        if len(data) < 2048:
            return result | {"reason": "truncated PS-X EXE header"}
        entry, gp, address, size = struct.unpack_from("<4I", data, 16)
        offset = entry - address
        if (size < 4 or size > len(data) - 2048 or entry % 4 or address % 4
                or not 0 <= offset <= size - 4 or address + size > 1 << 32):
            return result | {"reason": "entry or mapped text is out of bounds"}
        return result | dict(valid=True, entry=entry, global_pointer=gp, load_address=address,
                             load_size=size, entry_file_offset=2048 + offset)
    if data.startswith((b"~PSP", b"\x00PBP")):
        if data.startswith(b"~PSP"):
            return dict(platform="psp", format="psp-wrapped", valid=False,
                        reason="wrapped PSP program requires an explicit trusted loader")
        if len(data) < 40:
            return dict(platform="psp", format="pbp", valid=False, reason="truncated PBP header")
        offsets = struct.unpack_from("<8I", data, 8)
        if offsets[0] < 40 or tuple(sorted(offsets)) != offsets or offsets[-1] > len(data):
            return dict(platform="psp", format="pbp", valid=False, reason="invalid PBP section bounds")
        start, end = offsets[6:]
        if data[start:start + 4] not in (b"~PSP", b"\x7fELF"):
            return dict(platform="psp", format="pbp", valid=False, reason="no recognized PSP program")
        inner = probe_sony_executable(data[start:end], ".prx")
        if not inner or inner["platform"] != "psp":
            return dict(platform="psp", format="pbp", valid=False, reason="no recognized PSP program")
        out = inner | {"format": "pbp", "program_offset": start, "program_size": end - start}
        if "entry_file_offset" in out:
            out["entry_file_offset"] += start
        return out
    if not data.startswith(b"\x7fELF") or len(data) < 52 or data[4:7] != b"\x01\x01\x01":
        return None
    kind, machine, version, entry, phoff, _, flags, ehsize, phsize, phnum = struct.unpack_from(
        "<HHIIIIIHHH", data, 16)
    if machine != 8 or version != 1:
        return None
    if (kind == 0xffa0 or flags & 0x00ff0000 == 0x00a20000
            or (suffix.lower() in (".prx", ".pbp") and flags & 0xf0000000 == 0x20000000)):
        platform, arch = "psp", "mips-allegrex"
    elif flags & 0x00ff0000 == 0x00920000:
        platform, arch = "ps2", "mips-r5900"
    else:
        return None  # Generic MIPS ELF is not necessarily a Sony program.
    result = dict(platform=platform, architecture=arch, format="elf32", valid=False, entry=entry)
    if (kind not in (2, 0xffa0) or ehsize != 52 or phsize != 32 or phoff < ehsize
            or phnum == 0 or phnum > 256 or phoff + phsize * phnum > len(data)):
        return result | {"reason": "invalid ELF program header table"}
    matches = []
    for n in range(phnum):
        ptype, offset, address, _, fsize, msize, pflags, _ = struct.unpack_from(
            "<8I", data, phoff + n * phsize)
        if ptype != 1:
            continue
        if fsize > msize or offset + fsize > len(data) or address + msize > 1 << 32:
            return result | {"reason": "invalid ELF load segment bounds"}
        if pflags & 1 and entry % 4 == 0 and address <= entry <= address + fsize - 4:
            matches.append(offset + entry - address)
    if len(matches) != 1:
        return result | {"reason": "entry does not map uniquely to file-backed executable bytes"}
    return result | {"valid": True, "entry_file_offset": matches[0]}


def recover_ps1_leaf_c(data: bytes) -> str:
    """Recover only an audited, bounded, straight-line PS1 leaf into native C."""
    meta = probe_sony_executable(data)
    if not meta or meta["platform"] != "ps1" or not meta["valid"]:
        raise ValueError("expected a validated PS-X EXE")
    start = meta["entry_file_offset"]
    end = min(2048 + meta["load_size"], start + 64 * 4)
    known = {0}
    lines = ["#include <stdint.h>", "uint32_t porttool_ps1_leaf(void) {"]
    for pos in range(start, end, 4):
        if pos + 4 > end:
            break
        word, = struct.unpack_from("<I", data, pos)
        if word == 0:
            continue
        if word == 0x03e00008:  # jr $ra with verified nop delay slot
            if (pos + 8 > end or data[pos + 4:pos + 8] != bytes(4) or 2 not in known):
                raise ValueError("unverified return, delay slot, or result register")
            return "\n".join(lines + ["    return r2;", "}", ""])
        op, rs, rt, imm = word >> 26, (word >> 21) & 31, (word >> 16) & 31, word & 65535
        if op == 15 and rs == 0:
            expr = f"UINT32_C({imm << 16})"
        elif op in (9, 13) and rs in known:
            signed = imm if imm < 32768 else imm - 65536
            reg = "UINT32_C(0)" if rs == 0 else f"r{rs}"
            expr = (f"{reg} + UINT32_C({signed & 0xffffffff})" if op == 9
                    else f"{reg} | UINT32_C({imm})")
        else:
            raise ValueError(f"unsupported or uninitialized operation at entry+{pos-start:#x}")
        if rt == 31:
            raise ValueError("entry modifies the return address")
        if rt:
            lines.append(f"    {'uint32_t ' if rt not in known else ''}r{rt} = {expr};")
            known.add(rt)
    raise ValueError("no audited return within the bounded entry program")
