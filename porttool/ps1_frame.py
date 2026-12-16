"""Strict static compiler for a bounded PS1 MMIO homebrew frame callback."""
import struct
from .sony_retro import probe_sony_executable


def recover_ps1_frame_c(data: bytes) -> str:
    """Translate a leaf from PS-X EXE to C against a caller-supplied MMIO host.

    This is not a boot environment. The host calls the entry as a frame
    callback, supplying zeroed registers and the separately implemented
    peripherals. Reject unmodeled instructions rather than interpreting them.
    """
    meta = probe_sony_executable(data)
    if not meta or meta["platform"] != "ps1" or not meta["valid"]:
        raise ValueError("expected a validated PS-X EXE")
    start = meta["entry_file_offset"]
    count = min(256, (2048 + meta["load_size"] - start) // 4)
    words = struct.unpack_from(f"<{count}I", data, start)
    pending = [0]
    emitted = {}

    def nop_slot(i):
        if i + 1 >= count or words[i + 1] != 0:
            raise ValueError(f"non-NOP or missing delay slot at entry+{4*i:#x}")

    while pending:
        i = pending.pop()
        if not 0 <= i < count:
            raise ValueError("control flow leaves bounded entry")
        if i in emitted:
            continue
        word = words[i]
        op, rs, rt, imm = word >> 26, (word >> 21)&31, (word >> 16)&31, word&65535
        simm = imm if imm < 32768 else imm - 65536
        r, t = f"r[{rs}]", f"r[{rt}]"
        addr = f"({r} + UINT32_C({simm & 0xffffffff}))"
        c = ""
        next_i = i + 1
        if word == 0x03e00008:
            nop_slot(i)
            emitted[i] = "return 0;"
            continue
        if word == 0:
            pass
        elif op in (4, 5):
            nop_slot(i)
            target = i + 1 + simm
            next_i += 1
            if target < next_i:
                raise ValueError("backward branch or branch into delay slot")
            pending.append(target)
            c = f"if ({r} {'==' if op == 4 else '!='} {t}) goto p{target}; "
        elif op in (40, 41, 43):  # SB, SH, SW
            width = {40: 1, 41: 2, 43: 4}[op]
            mask = (1 << (width * 8)) - 1
            c = f"if (!ps1_write(host, {addr}, {width}, {t} & UINT32_C({mask}))) return -1; "
        elif op in (36, 37, 35):  # LBU, LHU, LW
            nop_slot(i)  # PS1 has a load delay.
            next_i += 1
            width = {36: 1, 37: 2, 35: 4}[op]
            c = f"if (!ps1_read(host, {addr}, {width}, &value)) return -1; "
            if rt == 31:
                raise ValueError("entry modifies the return address")
            if rt:
                c += f"{t} = value; "
        elif op in (9, 12, 13, 15) and (op != 15 or rs == 0):
            if rt == 31:
                raise ValueError("entry modifies the return address")
            if rt:
                e = {9: addr, 12: f"{r} & UINT32_C({imm})",
                     13: f"{r} | UINT32_C({imm})", 15: f"UINT32_C({imm << 16})"}[op]
                c = f"{t} = {e}; "
        else:
            raise ValueError(f"unsupported PS1 operation at entry+{4*i:#x}")
        emitted[i] = c + f"goto p{next_i};"
        pending.append(next_i)
    return "\n".join([
        "#include <stdint.h>",
        "int ps1_read(void *, uint32_t, unsigned, uint32_t *);",
        "int ps1_write(void *, uint32_t, unsigned, uint32_t);",
        "int ps1_frame(void *host) {",
        "    uint32_t r[32] = {0}, value; (void)r; (void)value; (void)host;",
        "    goto p0;",
        *(f"p{i}: {emitted[i]}" for i in sorted(emitted)),
        "}", "",
    ])
