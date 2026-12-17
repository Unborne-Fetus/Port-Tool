"""Bounded directory-only Switch distribution container reader.

Layout references: hactool pfs0.h, hfs0.h and xci.h. This reader does not
authenticate a package, verify NCA encryption, open content or extract files.
"""
from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath
import struct

MAX_ENTRIES = 4096
MAX_NAMES = 1024 * 1024
MAX_PARTITIONS = 8
LIMIT = ("A container catalog alone cannot be recompiled or built. Configure the "
         "matching symbol-bearing ELF and select a supported homebrew program. "
         "Plaintext Program NCA/ExeFS can be imported locally. Encrypted content "
         "requires a configured local extractor and keyset. Retail Horizon/GPU "
         "runtime compatibility remains unimplemented.")


def _catalog(read, lower, upper, magic, expected_header=None, limit=MAX_ENTRIES):
    if lower < 0 or upper - lower < 16:
        raise ValueError("Truncated Switch container directory")
    signature, count, strings, reserved = struct.unpack("<4sIII", read(lower, 16))
    if signature != magic or reserved or count > limit or strings > MAX_NAMES:
        raise ValueError("Invalid or excessive Switch container directory")
    entry_size = 24 if magic == b"PFS0" else 64
    directory_size = 16 + count * entry_size + strings
    if directory_size > upper - lower or expected_header not in (None, directory_size):
        raise ValueError("Switch container directory extends beyond its declared region")
    directory = read(lower + 16, count * entry_size)
    names = read(lower + 16 + len(directory), strings)
    data = lower + directory_size
    entries = []
    seen = set()
    for i in range(count):
        off, size, nameoff, field = struct.unpack_from("<QQII", directory, i * entry_size)
        if (magic == b"PFS0" and field) or (magic == b"HFS0" and field > size):
            raise ValueError("Invalid Switch container entry metadata")
        end = names.find(b"\x00", nameoff, min(strings, nameoff + 256)) if nameoff < strings else -1
        if end <= nameoff:
            raise ValueError("Invalid Switch container member name")
        name = names[nameoff:end].decode("utf-8", "strict")
        key = name.casefold()
        if (any(ord(char) < 32 or ord(char) == 127 for char in name)
                or any(char in name for char in ("/", "\\", ":"))
                or name in (".", "..") or key in seen):
            raise ValueError("Unsafe or duplicate Switch container member name")
        seen.add(key)
        if off + size > upper - data:
            raise ValueError("Switch container member exceeds its declared region")
        entries.append((name, data + off, size))
    ranges = sorted((offset, offset + size) for _, offset, size in entries if size)
    if any(a[1] > b[0] for a, b in zip(ranges, ranges[1:])):
        raise ValueError("Switch container member extents overlap")
    return entries


def _summary(entries):
    categories = Counter()
    for name, _, _ in entries:
        ext = PurePosixPath(name).suffix.casefold()
        category = {".nca": "nca", ".tik": "entitlement", ".cert": "entitlement",
                    ".nro": "nro_named_member", ".elf": "elf_named_member"}.get(ext, "other")
        categories[category] += 1
    return {"members": len(entries), "member_types": dict(sorted(categories.items()))}


def probe_switch_container(read, file_size, prefix):
    if prefix.startswith(b"PFS0"):
        catalog = _summary(_catalog(read, 0, file_size, b"PFS0"))
        return "switch-nsp", _report(catalog)
    if prefix[0x100:0x104] == b"HEAD":
        if len(prefix) < 0x140:
            raise ValueError("Truncated Switch XCI header")
        offset, size = struct.unpack_from("<QQ", prefix, 0x130)
        if not 0x200 <= offset <= file_size - 16 or not 16 <= size <= file_size - offset:
            raise ValueError("Switch XCI root directory is outside the image")
        partitions = _catalog(read, offset, file_size, b"HFS0", size, MAX_PARTITIONS)
        if not partitions:
            raise ValueError("Switch XCI root has no partitions")
        summaries = {}
        total = Counter()
        members = 0
        for name, base, length in partitions:
            if name not in ("update", "normal", "secure", "logo"):
                raise ValueError("Unsupported Switch XCI partition name")
            catalog = _summary(_catalog(read, base, base + length, b"HFS0"))
            summaries[name] = catalog
            total.update(catalog["member_types"])
            members += catalog["members"]
        return "switch-xci", _report({"members": members, "member_types": dict(sorted(total.items())),
                                        "partitions": summaries})
    return None


def _report(catalog):
    return {**catalog, "stage": "container-catalog", "executable_load_map": False,
            "content_opened": False, "playable": False,
            "contains_nca_entries": bool(catalog["member_types"].get("nca")),
            "integrity": "Directory bounds checked; no signature or content authentication"}
