"""Conservative Dreamcast SH-4 ELF recovery; not a disc or runtime loader.

ELF SH4 tag: Renesas GNUSH toolchain manual, section 15. Dreamcast RAM
addresses: KallistiOS Dreamcast linker setup. Integer opcodes/branch/delay
semantics are shared with the SH-2 leaf subset (Renesas SH-4 Software Manual,
REJ09B0318); the executable itself stores its instruction words little-endian.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from struct import Struct

from .sh2 import MAX_IMAGE, emit_leaf

_HEADER = Struct("<16sHHIIIIIHHHHHH")
_PROGRAM = Struct("<IIIIIIII")
MAX_ELF = 32 * 1024 * 1024
RAM_START = 0x8C010000
RAM_END = 0x8D000000


def load_elf(data: bytes) -> tuple[bytes, int, dict]:
    """Verify fixed-address, static SH4 program headers and locate the entry."""
    if not _HEADER.size <= len(data) <= MAX_ELF:
        raise ValueError("Dreamcast ELF is truncated or oversized")
    ident, kind, machine, version, entry, table, _, flags, size, entsize, count, *_ = _HEADER.unpack_from(data)
    if ident[:7] != b"\x7fELF\x01\x01\x01" or kind != 2 or machine != 42 or version != 1 or flags != 9:
        raise ValueError("Expected a static little-endian ELF32 executable marked SH-4")
    if size != _HEADER.size or entsize != _PROGRAM.size or not 1 <= count <= 32:
        raise ValueError("Invalid Dreamcast ELF program header table")
    end = table + count * entsize
    if table < size or end > len(data):
        raise ValueError("Truncated Dreamcast ELF program header table")
    segments = []
    for i in range(count):
        ptype, off, addr, phys, filesz, memsz, perms, align = _PROGRAM.unpack_from(data, table + i * entsize)
        if ptype == 0:
            continue
        if ptype != 1:
            raise ValueError("Unsupported Dreamcast ELF segment type (no dynamic loader)")
        if (phys not in (0, addr) or not memsz or filesz > memsz or off + filesz > len(data)
                or not RAM_START <= addr < addr + memsz <= RAM_END
                or perms & ~7 or not perms & 4 or (perms & 3) == 3):
            raise ValueError("Dreamcast ELF LOAD has invalid RAM range, size or permissions")
        if align > 1 and (align & (align - 1) or (addr - off) % align):
            raise ValueError("Dreamcast ELF LOAD alignment is invalid")
        if any(left < addr + memsz and addr < right for left, right, *_ in segments):
            raise ValueError("Dreamcast ELF LOAD ranges overlap")
        segments.append((addr, addr + memsz, off, filesz, perms))
    if entry % 2:
        raise ValueError("Dreamcast ELF entry must be instruction aligned")
    for addr, _, off, filesz, perms in segments:
        if perms & 1 and addr <= entry and entry + 2 <= addr + filesz:
            if off % 2 or addr % 2 or filesz % 2 or filesz > MAX_IMAGE:
                raise ValueError("Dreamcast ELF entry segment exceeds the supported leaf range")
            return data[off:off + filesz], entry - addr, {
                "platform": "dreamcast", "architecture": "sh4", "stage": "verified-elf-entry",
                "entry_address": entry, "segment_address": addr, "file_backed_bytes": filesz,
                "elf_sha256": hashlib.sha256(data).hexdigest(), "playable": False,
                "limits": ["No Dreamcast BIOS, GD-ROM, PowerVR, AICA, or OS/runtime services"],
            }
    raise ValueError("Dreamcast ELF entry is not in a file-backed executable LOAD")


def recover_elf_leaf(data: bytes) -> tuple[str, dict]:
    segment, entry, report = load_elf(data)
    # Convert each instruction-sized word for the shared static integer decoder.
    # The segment is never installed as data memory or executed as guest code.
    normalized = bytearray(len(segment))
    normalized[0::2], normalized[1::2] = segment[1::2], segment[0::2]
    code, leaf = emit_leaf(bytes(normalized), entry)
    return code.replace("porttool_sh2_leaf", "porttool_dreamcast_sh4_leaf"), {
        **report, "stage": "static-sh4-leaf-source", "instructions": leaf["instructions"],
        "nop_delay_slots": leaf["nop_delay_slots"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Inspect a static Dreamcast SH-4 ELF or recover its integer leaf entry")
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path, help="Write reviewed leaf C to a new file")
    args = parser.parse_args(argv)
    try:
        with args.image.open("rb") as source:
            data = source.read(MAX_ELF + 1)
        if args.output is None:
            _, _, report = load_elf(data)
        else:
            code, report = recover_elf_leaf(data)
            with args.output.open("x", encoding="utf-8") as result:
                result.write(code)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Port Tool Dreamcast: {error}\n")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
