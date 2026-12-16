"""Static Z80 control-flow inventory. No machine state or instruction execution."""
from __future__ import annotations

from collections import deque
import hashlib
import json
from pathlib import Path
import re

from .arcade import ADDRESS_SPACE


def _base_width(op):
    x, y, z = op >> 6, op >> 3 & 7, op & 7
    if x == 0:
        if z == 0 and y >= 2 or z == 6:
            return 2
        if z == 1 and y % 2 == 0 or z == 2 and y >= 4:
            return 3
    elif x == 3:
        if z in (2, 4) or op in (0xC3, 0xCD):
            return 3
        if op in (0xD3, 0xDB) or z == 6:
            return 2
    return 1


def _index_width(op, index_halves):
    # Redundant/prefix-ignored forms are intentionally left unresolved.
    # The reviewed opt-in family addresses separately the high and low
    # halves of IX/IY; only their lengths are accepted, not semantics.
    if index_halves:
        x, y, z = op >> 6, op >> 3 & 7, op & 7
        if op in (0x26, 0x2E):
            return 3
        if (op in (0x24, 0x25, 0x2C, 0x2D) or x == 2 and z in (4, 5)
                or x == 1 and 6 not in (y, z) and (y in (4, 5) or z in (4, 5))):
            return 2
    if op in (0x21, 0x22, 0x2A, 0x36, 0xCB):
        return 4
    if op in (0x34, 0x35, 0x46, 0x4E, 0x56, 0x5E, 0x66, 0x6E, 0x7E) or (
        0x70 <= op <= 0x77 and op != 0x76
    ) or (0x80 <= op < 0xC0 and op & 7 == 6):
        return 3
    if op in (0x09, 0x19, 0x23, 0x29, 0x2B, 0x39, 0xE1, 0xE3, 0xE5, 0xE9, 0xF9):
        return 2
    return None


def _ed_width(op):
    if op & 0xC7 == 0x43:
        return 4
    if 0x40 <= op <= 0x7F and (op & 7 in (0, 1, 2) and op not in (0x70, 0x71)
                              or op in (0x44, 0x45, 0x46, 0x47, 0x4D, 0x4F, 0x56,
                                        0x57, 0x5E, 0x5F, 0x67, 0x6F)):
        return 2
    if op in range(0xA0, 0xBC) and op & 0x07 < 4:
        return 2
    return None


def _instruction(memory, mapped, pc, index_halves):
    def read(offset):
        address = (pc + offset) & 0xFFFF
        if not mapped[address]:
            raise ValueError("instruction crosses into unmapped bytes")
        return memory[address]

    op = read(0)
    sub = None
    if op in (0xCB, 0xDD, 0xED, 0xFD):
        sub = read(1)
        n = 2 if op == 0xCB else (_ed_width(sub) if op == 0xED else _index_width(sub, index_halves))
        if n is None:
            raise ValueError("undocumented or redundant opcode prefix")
        if op == 0xCB and 0x30 <= sub <= 0x37 or op in (0xDD, 0xFD) and sub == 0xCB and (
            read(3) & 7 != 6 or 0x30 <= read(3) <= 0x37
        ):
            raise ValueError("undocumented bit-operation opcode")
    else:
        n = _base_width(op)
    data = bytes(read(i) for i in range(n))
    fall = (pc + n) & 0xFFFF
    edges = [("next", fall)]
    unresolved = None
    if op in (0x18, 0x10, 0x20, 0x28, 0x30, 0x38):
        target = (fall + int.from_bytes(data[1:2], "little", signed=True)) & 0xFFFF
        edges = [("jump" if op == 0x18 else "branch", target)]
        if op != 0x18:
            edges.append(("next", fall))
    elif op in (0xC3, 0xCD) or op >= 0xC0 and op & 7 in (2, 4):
        is_call = op == 0xCD or op & 7 == 4
        edges = [("call" if is_call else "jump" if op == 0xC3 else "branch",
                  int.from_bytes(data[1:3], "little"))]
        if op != 0xC3:
            edges.append(("next", fall))
    elif op >= 0xC0 and op & 7 == 7:
        edges = [("restart", op & 0x38), ("next", fall)]
    elif op == 0xE9 or op in (0xDD, 0xFD) and sub == 0xE9:
        edges, unresolved = [], "register-indirect jump"
    elif op == 0xC9 or op == 0xED and sub in (0x45, 0x4D):
        edges = []
    elif op >= 0xC0 and op & 7 == 0:
        unresolved = "conditional stack return"
    elif op == 0x76:
        edges, unresolved = [], "halt resumes through hardware interrupt"
    elif op == 0xED and sub in (0xB0, 0xB1, 0xB2, 0xB3, 0xB8, 0xB9, 0xBA, 0xBB):
        edges.append(("repeat", pc))
    return data, edges, unresolved


def inspect_z80(directory: Path, cpu: str, entries: list[int], instruction_limit: int = 8192,
                *, index_halves: bool = False, word_tables: list[tuple[int,int]] | None = None,
                halt_resumes: list[int] | None = None) -> dict:
    """Map reachable instruction sites from reviewed entries in one verified image."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,15}", cpu):
        raise ValueError("Invalid CPU name")
    if (not 1 <= len(entries) <= 32 or any(type(pc) is not int or not 0 <= pc < ADDRESS_SPACE for pc in entries)
            or type(instruction_limit) is not int or not 1 <= instruction_limit <= ADDRESS_SPACE):
        raise ValueError("Supply 1 to 32 reviewed 16-bit entries and a bounded instruction limit")
    receipt = directory / "chip-map.json"
    if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 64 * 1024:
        raise ValueError("Chip map manifest is not a bounded regular receipt")
    declared = json.loads(receipt.read_text(encoding="utf-8"))
    if not isinstance(declared, dict) or declared.get("schema") != "porttool.arcade-z80-map/1":
        raise ValueError("Select a chip map created by assemble-z80")
    image = directory / f"cpu-{cpu}.bin"
    if image.is_symlink() or not image.is_file() or image.stat().st_size != ADDRESS_SPACE:
        raise ValueError("Chip map CPU image must be a regular 64 KiB file")
    memory = image.read_bytes()
    cpus = declared.get("cpus")
    if not isinstance(cpus, list) or any(not isinstance(item, dict) for item in cpus):
        raise ValueError("Chip map contains an invalid CPU list")
    entry = [data for data in cpus if data.get("cpu") == cpu]
    if len(entry) != 1 or hashlib.sha256(memory).hexdigest() != entry[0].get("sha256"):
        raise ValueError("Chip map CPU image does not match its assembly receipt")
    mapped = bytearray(ADDRESS_SPACE)
    ranges = entry[0].get("mapped_ranges")
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 64:
        raise ValueError("Chip map contains an invalid range list")
    for bounds in ranges:
        if not isinstance(bounds, list) or len(bounds) != 2 or any(type(v) is not int for v in bounds):
            raise ValueError("Chip map contains an invalid range")
        lo, hi = bounds
        if not 0 <= lo < hi <= ADDRESS_SPACE or any(mapped[lo:hi]):
            raise ValueError("Chip map contains an out-of-bounds or overlapping range")
        mapped[lo:hi] = b"\1" * (hi - lo)
    if not all(mapped[pc] for pc in entries):
        raise ValueError("An entry point is outside the mapped program chips")

    tables = word_tables or []
    if not isinstance(tables, list) or len(tables)>8:
        raise ValueError("Supply at most eight reviewed word tables")
    declared_tables = []
    all_entries = list(entries)
    for table in tables:
        if (not isinstance(table, (list, tuple)) or len(table)!=2
                or any(type(value) is not int for value in table)):
            raise ValueError("A reviewed word table needs integer address and length")
        base,count=table
        end=base+2*count
        if base<0 or not 1<=count<=128 or end>ADDRESS_SPACE or not all(mapped[base:end]):
            raise ValueError("Reviewed word table is outside mapped program chips or exceeds 128 entries")
        targets=[int.from_bytes(memory[i:i+2],"little") for i in range(base,end,2)]
        if not all(mapped[pc] for pc in targets):
            raise ValueError("Reviewed word table points outside mapped program chips")
        all_entries.extend(targets)
        declared_tables.append({"address":base,"count":count,"entries":targets})
    resumable = [] if halt_resumes is None else halt_resumes
    if (not isinstance(resumable, list) or len(resumable)>16 or any(
            type(pc) is not int or not 0<=pc<ADDRESS_SPACE or not mapped[pc] or memory[pc]!=0x76
            or not mapped[(pc+1)&0xffff] for pc in resumable)
            or len(set(resumable))!=len(resumable)):
        raise ValueError("Reviewed HALT sites require a mapped HALT opcode followed by mapped ROM")
    observed_resumes=set()
    pending, attempted, owners, nodes, issues = deque(dict.fromkeys(all_entries)), set(), {}, [], []
    while pending and len(attempted) < instruction_limit:
        pc = pending.popleft()
        if pc in attempted:
            continue
        attempted.add(pc)
        if not mapped[pc]:
            issues.append({"address": pc, "reason": "target outside mapped ROM chips"})
            continue
        if pc in owners:
            issues.append({"address": pc, "reason": "target within another instruction"})
            continue
        try:
            data, edges, unresolved = _instruction(memory, mapped, pc, index_halves)
        except ValueError as error:
            issues.append({"address": pc, "reason": str(error)})
            continue
        occupied = [(pc + i) & 0xFFFF for i in range(len(data))]
        if any(address in owners for address in occupied):
            issues.append({"address": pc, "reason": "decode overlaps another instruction"})
            continue
        if pc in resumable and data == b"\x76":
            observed_resumes.add(pc)
            edges.append(("interrupt-resume", (pc+1)&0xffff))
            unresolved = None
        owners.update((address, pc) for address in occupied)
        nodes.append({"address": pc, "size": len(data),
                      "edges": [{"kind": kind, "address": target} for kind, target in edges]})
        if unresolved:
            issues.append({"address": pc, "reason": unresolved})
        pending.extend(target for _, target in edges if target not in attempted)
    if set(resumable)-observed_resumes:
        raise ValueError("Reviewed HALT is not a reachable instruction boundary")
    return {"schema": "porttool.arcade-z80-flow/1", "cpu": cpu, "entry_points": entries,
            "reviewed_tables": declared_tables, "reviewed_halt_resumes": sorted(observed_resumes),
            "instruction_count": len(nodes), "mapped_bytes": sum(mapped),
            "index_halves": index_halves, "image_sha256": entry[0]["sha256"],
            "reached_bytes": len(owners), "limit_reached": any(pc not in attempted for pc in pending),
            "instructions": sorted(nodes, key=lambda n: n["address"]), "unresolved": issues,
            "recovered": False, "compiled": False, "gameplay_verified": False}
