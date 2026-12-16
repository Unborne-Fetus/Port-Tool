"""Explicit Neo Geo fixed 68000 P-ROM window reconstruction (no BIOS or runtime)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import zipfile

FIXED_WINDOW = 0x100000


def load_fixed_program(archive: Path, recipe: dict) -> tuple[bytes, dict]:
    if not isinstance(recipe, dict) or set(recipe) != {"schema", "loads", "entry"} or recipe["schema"] != "neogeo-p-fixed-v1":
        raise ValueError("Expected a reviewed neogeo-p-fixed-v1 recipe")
    loads, entry = recipe["loads"], recipe["entry"]
    if not isinstance(loads, list) or not 1 <= len(loads) <= 32:
        raise ValueError("Expected 1–32 P-ROM loads")
    if entry is not None and (type(entry) is not int or not 0x80 <= entry <= FIXED_WINDOW - 2 or entry % 2):
        raise ValueError("Reviewed entry must be word-aligned outside the vector area")
    spans = []
    seen = set()
    with zipfile.ZipFile(archive) as zf:
        for load in loads:
            if not isinstance(load, dict) or set(load) != {"member", "sha256", "offset", "size", "encoding"}:
                raise ValueError("Invalid P-ROM load")
            name, digest = load["member"], load["sha256"]
            start, size, encoding = load["offset"], load["size"], load["encoding"]
            if not isinstance(name, str) or not name or "/" in name or "\\" in name or ":" in name or name in {".", ".."} or name in seen:
                raise ValueError("Member must be a unique flat ZIP entry name")
            seen.add(name)
            if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Expected a lowercase SHA-256 for each P-ROM member")
            if (type(start) is not int or type(size) is not int or start < 0 or size <= 0
                    or start % 2 or size % 2 or start + size > FIXED_WINDOW):
                raise ValueError("Load must be word-aligned and fit the fixed P-ROM window")
            if encoding not in ("big-endian", "word-swapped"):
                raise ValueError("Unsupported P-ROM byte order")
            matches = [info for info in zf.infolist() if info.filename == name]
            if len(matches) != 1 or matches[0].file_size != size or matches[0].is_dir():
                raise ValueError("P-ROM member missing, ambiguous, or wrong size")
            if any(start < end and left < start + size for left, end, _ in spans):
                raise ValueError("Overlapping P-ROM loads")
            with zf.open(matches[0]) as stream:
                raw = stream.read(size + 1)
            if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("P-ROM member did not match the reviewed SHA-256")
            if encoding == "word-swapped":
                ordered = bytearray(size)
                ordered[0::2], ordered[1::2] = raw[1::2], raw[0::2]
                raw = bytes(ordered)
            spans.append((start, start + size, raw))

    cursor = 0
    parts = []
    for start, end, data in sorted(spans):
        if start != cursor:
            raise ValueError("Fixed P-ROM loads must cover a contiguous range from zero")
        parts.append(data)
        cursor = end
    if cursor < 0x82 or (entry is not None and entry + 2 > cursor):
        raise ValueError("Insufficient P-ROM bytes for the vector area or reviewed entry")
    image = b"".join(parts)
    return image, {
        "platform": "neo-geo",
        "architecture": "m68000",
        "stage": "verified-fixed-program-image",
        "bytes": len(image),
        "sha256": hashlib.sha256(image).hexdigest(),
        "reviewed_entry": entry,
        "playable": False,
        "limits": ["No BIOS, cartridge vector switching, banked/protected program, graphics, audio or runtime"],
    }


def inspect_fixed_program(archive: Path, recipe_path: Path) -> dict:
    with recipe_path.open("rb") as stream:
        raw = stream.read(32 * 1024 + 1)
    if len(raw) > 32 * 1024:
        raise ValueError("P-ROM recipe exceeds 32 KiB")
    try:
        return load_fixed_program(archive, json.loads(raw))[1]
    except zipfile.BadZipFile as error:
        raise ValueError("Invalid Neo Geo program ZIP") from error
