"""Static recovery of explicitly selected, big-endian SH-2 leaf routines.

Encoding reference: Renesas SH-1/SH-2/SH-DSP Software Manual (REJ09B0171).
This deliberately does not model memory, the PR register, or board hardware.
"""
from __future__ import annotations

import argparse
from collections import deque
import json
from pathlib import Path

MAX_IMAGE = 128 * 1024
MAX_WORDS = 4096


def signed8(value: int) -> int:
    raw = value & 255
    return raw if raw < 128 else raw - 256


def emit_leaf(image: bytes, entry: int = 0) -> tuple[str, dict]:
    """Translate reachable forward-only control flow; fail before emission on gaps."""
    if not 2 <= len(image) <= MAX_IMAGE or len(image) % 2:
        raise ValueError("SH-2 image must contain 2–131072 bytes of aligned words")
    if type(entry) is not int or entry < 0 or entry % 2 or entry + 2 > len(image):
        raise ValueError("SH-2 entry must be an aligned byte offset in the image")

    def read(pc: int) -> int:
        if pc < 0 or pc + 2 > len(image):
            raise ValueError(f"SH-2 control flow leaves image at {pc:#x}")
        return int.from_bytes(image[pc:pc + 2], "big")

    pending = deque([entry])
    blocks: dict[int, str] = {}
    delays: set[int] = set()
    returns = 0
    while pending:
        pc = pending.popleft()
        if pc in delays:
            raise ValueError(f"SH-2 control flow enters a delay slot at {pc:#x}")
        if pc in blocks:
            continue
        if len(blocks) >= MAX_WORDS:
            raise ValueError("SH-2 reachable instruction budget exceeded")
        op = read(pc)
        n, m = (op >> 8) & 15, (op >> 4) & 15
        target = pc + 2
        if op == 0x000B:
            if read(target) != 0x0009 or target in blocks:
                raise ValueError("SH-2 RTS requires an unshared NOP delay slot")
            delays.add(target)
            blocks[pc] = "return r[0];"
            returns += 1
            continue
        if op >> 8 in (0x89, 0x8B):
            branch = pc + 4 + 2 * signed8(op)
            if branch <= pc:
                raise ValueError("SH-2 backward control flow is not supported")
            condition = "*t" if op >> 8 == 0x89 else "!*t"
            blocks[pc] = f"if ({condition}) goto loc_{branch:04x}; goto loc_{target:04x};"
            pending.extend((target, branch))
            continue
        if op >> 12 == 0xE:
            statement = f"r[{n}] = (uint32_t)({signed8(op)});"
        elif op >> 12 == 0x7:
            statement = f"r[{n}] += (uint32_t)({signed8(op)});"
        elif op & 0xF00F == 0x6003:
            statement = f"r[{n}] = r[{m}];"
        elif op & 0xF00F == 0x300C:
            statement = f"r[{n}] += r[{m}];"
        elif op & 0xF00F == 0x3000:
            statement = f"*t = (uint8_t)(r[{n}] == r[{m}]);"
        elif op == 0x0009:
            statement = ""
        else:
            raise ValueError(f"Unsupported SH-2 instruction at {pc:#x}: {op:#06x}")
        blocks[pc] = f"{statement} goto loc_{target:04x};"
        pending.append(target)
    if not returns:
        raise ValueError("SH-2 leaf has no verified return")
    lines = ["#include <stdint.h>", "",
             "uint32_t porttool_sh2_leaf(uint32_t r[16], uint8_t *t) {",
             "    *t &= 1u;", f"    goto loc_{entry:04x};"]
    for pc, body in sorted(blocks.items()):
        lines.append(f"loc_{pc:04x}: {body}")
    lines.extend(("}", ""))
    return "\n".join(lines), {
        "architecture": "sh2", "stage": "static-leaf-source", "entry": entry,
        "instructions": len(blocks), "nop_delay_slots": len(delays),
        "playable": False,
        "limits": ["No 32X or Saturn board I/O, shared-memory/dual-CPU execution, cartridge or disc boot",
                   "No SH-4 support or interpreter fallback"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Recover an explicitly selected SH-2 leaf routine")
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--entry", type=lambda value: int(value, 0), required=True)
    args = parser.parse_args(argv)
    try:
        with args.image.open("rb") as source:
            image = source.read(MAX_IMAGE + 1)
        code, report = emit_leaf(image, args.entry)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(code)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Port Tool SH-2: {error}\n")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
