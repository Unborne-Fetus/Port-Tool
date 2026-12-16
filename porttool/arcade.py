"""Local assembly of explicitly identified Z80 arcade program chips."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import zlib
from zipfile import BadZipFile, ZipFile

from .formats import safe_member

SCHEMA = "porttool.arcade-z80-layout/1"
ADDRESS_SPACE = 0x10000


def _layout(path):
    with Path(path).open("rb") as data:
        raw = data.read(64 * 1024 + 1)
    if len(raw) > 64 * 1024:
        raise ValueError("Arcade layout is larger than 64 KiB")
    layout = json.loads(raw)
    if not isinstance(layout, dict) or set(layout) != {"schema", "chips"} or layout["schema"] != SCHEMA:
        raise ValueError("Select an explicit arcade Z80 chip layout")
    chips = layout["chips"]
    if not isinstance(chips, list) or not 1 <= len(chips) <= 64:
        raise ValueError("Arcade layout requires between 1 and 64 program chips")
    cpus = {}
    names = set()
    for chip in chips:
        basic = {"cpu", "member", "address", "size"}
        if not isinstance(chip, dict) or set(chip) not in (basic | {"sha256"}, basic | {"sha1", "crc32"}):
            raise ValueError("Each chip requires CPU, member, address, size, and SHA-256 or catalog SHA-1 plus CRC32")
        cpu, member = chip["cpu"], chip["member"]
        if not isinstance(cpu, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,15}", cpu):
            raise ValueError("Invalid arcade CPU name")
        if (not isinstance(member, str) or len(member) > 255 or
                any(ord(c) < 32 for c in member) or safe_member(member).as_posix() != member):
            raise ValueError("Invalid arcade chip filename")
        if member in names:
            raise ValueError("Duplicate chip name in arcade layout")
        names.add(member)
        for key, width in (("sha256", 64), ("sha1", 40), ("crc32", 8)):
            if key in chip and (not isinstance(chip[key], str) or
                                not re.fullmatch(rf"[a-f0-9]{{{width}}}", chip[key])):
                raise ValueError(f"Invalid arcade chip {key} digest")
        start, size = chip["address"], chip["size"]
        if (type(start) is not int or type(size) is not int or
                start < 0 or size < 1 or start + size > ADDRESS_SPACE):
            raise ValueError("Chip is outside the 16-bit Z80 address space")
        ranges = cpus.setdefault(cpu, [])
        if any(start < hi and lo < start + size for lo, hi in ranges):
            raise ValueError(f"Overlapping chip addresses for CPU {cpu}")
        ranges.append((start, start + size))
    if len(cpus) > 8:
        raise ValueError("Arcade layout contains more than eight CPU maps")
    return chips, cpus


def assemble_z80(archive: Path, layout: Path, output: Path) -> dict:
    """Verify mapped chips before writing a new set of independent CPU address spaces."""
    chips, cpus = _layout(layout)
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a new arcade output directory")
    memory = {cpu: bytearray(b"\xff" * ADDRESS_SPACE) for cpu in cpus}
    wanted = {chip["member"] for chip in chips}
    verified = []
    try:
        with ZipFile(archive) as z:
            if len(z.infolist()) > 200000:
                raise ValueError("Arcade archive contains too many members")
            available = {}
            for info in z.infolist():
                if info.filename not in wanted:
                    continue
                if info.filename in available:
                    raise ValueError(f"Duplicate verified member in the archive: {info.filename}")
                available[info.filename] = info
            for chip in chips:
                name = chip["member"]
                info = available.get(name)
                if info is None:
                    raise ValueError(f"Missing arcade program chip: {name}")
                unix_type = stat.S_IFMT(info.external_attr >> 16)
                if info.is_dir() or unix_type not in (0, stat.S_IFREG) or info.flag_bits & 1:
                    raise ValueError(f"Not a plain program chip: {name}")
                size = chip["size"]
                if info.file_size != size:
                    raise ValueError(f"Arcade program chip size does not match: {name}")
                with z.open(info) as f:
                    data = f.read(size + 1)
                digest = hashlib.sha256(data).hexdigest()
                if "sha256" in chip:
                    matches = digest == chip["sha256"]
                else:
                    # Legacy catalog identity, not an authentication mechanism.
                    matches = (hashlib.sha1(data, usedforsecurity=False).hexdigest() == chip["sha1"]
                               and f"{zlib.crc32(data):08x}" == chip["crc32"])
                if len(data) != size or not matches:
                    raise ValueError(f"Arcade program chip does not match reviewed revision: {name}")
                verified.append({"cpu": chip["cpu"], "member": name, "address": chip["address"],
                                 "size": size, "sha256": digest})
                address = chip["address"]
                memory[chip["cpu"]][address:address + size] = data
    except (BadZipFile, NotImplementedError, RuntimeError) as ex:
        raise ValueError(f"Invalid or unsupported arcade ZIP: {ex}") from None
    receipt = {
        "schema": "porttool.arcade-z80-map/1", "architecture": "z80",
        "chips_verified": len(chips), "chips": verified, "empty_byte": 255,
        "states": {"assembled": True, "recovered": False, "compiled": False, "gameplay_verified": False},
        "cpus": [{"cpu": cpu, "output": f"cpu-{cpu}.bin",
                  "sha256": hashlib.sha256(memory[cpu]).hexdigest(),
                  "mapped_ranges": [list(bounds) for bounds in sorted(cpus[cpu])]} for cpu in sorted(cpus)],
    }
    output.mkdir(exist_ok=False)
    try:
        for cpu, data in memory.items():
            with (output / f"cpu-{cpu}.bin").open("xb") as f:
                f.write(data)
        (output / "chip-map.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    except OSError:
        shutil.rmtree(output)
        raise
    return receipt
