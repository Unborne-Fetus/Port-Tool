"""Ahead-of-time SM83 startup subset for fixed 32 KiB GB/GBC cartridges."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def emit_startup(rom: bytes) -> tuple[str, dict]:
    """Return a fixed C control-flow graph, never a guest opcode loop."""
    if len(rom) != 32768 or rom[0x147:0x149] != b"\0\0":
        raise ValueError("Expected a fixed 32 KiB ROM-only GB/GBC cartridge")
    checksum = 0
    for byte in rom[0x134:0x14d]:
        checksum = (checksum-byte-1) & 255
    if checksum != rom[0x14d]:
        raise ValueError("GB/GBC header checksum mismatch")
    code = {}
    spans = {}
    todo = [0x100]

    def allowed(pc):
        return 0x100 <= pc < 0x104 or 0x150 <= pc < len(rom)

    def add(pc):
        if not allowed(pc):
            raise ValueError(f"Direct target outside fixed program space: {pc:#06x}")
        if pc not in code:
            todo.append(pc)
        return f"L_{pc:04x}"

    while todo:
        pc = todo.pop()
        if pc in code:
            continue
        if pc in spans:
            raise ValueError(f"Direct target enters an operand at {pc:#06x}")
        op = rom[pc]
        body = ""
        length = 1
        if op == 0:
            pass
        elif op == 0x76:
            code[pc] = "return 0;"
            spans[pc] = pc
            continue
        elif op in (0x3e, 0xe0, 0xf0, 0xfe, 0xe6, 0xf6, 0xee, 0xc6):
            length = 2
        elif op in (0xc3, 0xca, 0xc2, 0xea, 0xfa):
            length = 3
        elif op in (0x18, 0x20, 0x28):
            length = 2
        else:
            raise ValueError(f"Unsupported SM83 instruction {op:#04x} at {pc:#06x}")
        if any(not allowed(i) or i in spans for i in range(pc, pc+length)):
            raise ValueError(f"Instruction crosses reserved space or overlaps at {pc:#06x}")
        for i in range(pc, pc+length):
            spans[i] = pc
        next_pc = pc+length
        if op in (0xc3, 0xca, 0xc2, 0x18, 0x20, 0x28):
            target = (int.from_bytes(rom[pc+1:pc+3], "little") if length == 3
                      else next_pc + int.from_bytes(rom[pc+1:pc+2], "little", signed=True))
            jump = f"goto {add(target)};"
            if op in (0xc3, 0x18):
                code[pc] = jump
                continue
            condition = "z" if op in (0xca, 0x28) else "!z"
            body = f"if ({condition}) {{ {jump} }} "
        elif op == 0x3e:
            body = f"a = {rom[pc+1]}; "
        elif op in (0xe0, 0xf0, 0xea, 0xfa):
            address = (0xff00+rom[pc+1] if length == 2
                       else int.from_bytes(rom[pc+1:pc+3], "little"))
            body = (f"a = read8(ctx, {address}); " if op in (0xf0, 0xfa)
                    else f"write8(ctx, {address}, a); ")
        elif op == 0xfe:
            body = f"z = (a == {rom[pc+1]}); "
        elif op in (0xe6, 0xf6, 0xee, 0xc6):
            operator = {0xe6:"&", 0xf6:"|", 0xee:"^", 0xc6:"+"}[op]
            body = f"a = (uint8_t)(a {operator} {rom[pc+1]}); z = (a == 0); "
        code[pc] = body + f"goto {add(next_pc)};"

    body = "\n".join(f"L_{pc:04x}: if (!budget) return 1; --budget; {stmt}"
                     for pc, stmt in sorted(code.items()))
    source = (
        "#include <stdint.h>\n"
        "int porttool_sm83_startup(void *ctx, uint8_t (*read8)(void *, uint16_t),\n"
        "    void (*write8)(void *, uint16_t, uint8_t), unsigned budget) {\n"
        "    uint8_t a = 0, z = 0;\n"
        "    (void)ctx; (void)read8; (void)write8; (void)a; (void)z;\n"
        "    goto L_0100;\n" + body + "\n}\n"
    )
    return source, {"source_sha256": hashlib.sha256(rom).hexdigest(), "instructions":len(code),
                    "gameplay_verified":False, "scope":"static ROM-only startup; host supplies memory and peripherals"}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args(argv)
    try:
        with args.rom.open("rb") as f:
            source, receipt=emit_startup(f.read(32769))
        with args.output.open("x",encoding="utf-8",newline="\n") as f:
            f.write(source)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Port Tool: {exc}\n")
    print(json.dumps(receipt))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
