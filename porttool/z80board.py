"""Emit namespaced C for a verified multi-CPU board without shipping chip bytes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil

from .z80c import _ABI_TYPES, emit_z80

SCHEMA = "porttool.arcade-z80-board/1"


def _read_recipe(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Select a regular local Z80 board recipe")
    with path.open("rb") as f:
        raw = f.read(65537)
    if len(raw) > 65536:
        raise ValueError("Z80 board recipe exceeds 64 KiB")
    doc = json.loads(raw)
    if not isinstance(doc, dict) or set(doc) != {"schema", "cpus"} or doc["schema"] != SCHEMA:
        raise ValueError("Select an explicit Z80 board recipe")
    cpus = doc["cpus"]
    if not isinstance(cpus, list) or not 1 <= len(cpus) <= 8:
        raise ValueError("Z80 board recipe needs 1 to 8 CPUs")
    used = set()
    valid_keys = {"cpu", "image_sha256", "entries", "index_halves", "word_tables"}
    for value in cpus:
        if not isinstance(value, dict) or set(value) not in (valid_keys,valid_keys|{"halt_resumes"}):
            raise ValueError("Board CPUs require name, image SHA-256, entries, index_halves and word_tables")
        name, digest = value["cpu"], value["image_sha256"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,15}", name):
            raise ValueError("Invalid Z80 board CPU name")
        symbol = name.replace("-", "_")
        if symbol in used:
            raise ValueError("Duplicate or conflicting Z80 board CPU names")
        used.add(symbol)
        if (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or type(value["index_halves"]) is not bool or not isinstance(value["entries"], list)
                or not isinstance(value["word_tables"], list)
                or "halt_resumes" in value and not isinstance(value["halt_resumes"], list)):
            raise ValueError("Invalid Z80 board CPU digest, entries, index-halves toggle or word tables")
    return raw, sorted(cpus, key=lambda c: c["cpu"])


def emit_z80_board(directory: Path, recipe: Path, output: Path) -> dict:
    """Emit an ABI header and independent translation units for a trusted host adapter."""
    raw, cpus = _read_recipe(recipe)
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a new Z80 board output directory")
    output.mkdir(exist_ok=False)
    manifest = {"schema": "porttool.arcade-z80-board-c/1",
                "recipe_sha256": hashlib.sha256(raw).hexdigest(),
                "complete": False, "compiled": False, "gameplay_verified": False,
                "cpus": []}
    declarations = ["#ifndef PORTTOOL_Z80_BOARD_H\n#define PORTTOOL_Z80_BOARD_H\n", _ABI_TYPES,
                    "#ifdef __cplusplus\nextern \"C\" {\n#endif\n"]
    try:
        for cpu in cpus:
            name = cpu["cpu"]
            prefix = "porttool_board_" + name.replace("-", "_")
            filename = f"cpu-{name}.c"
            path = output / filename
            result = emit_z80(directory, name, cpu["entries"], path, index_halves=cpu["index_halves"],
                              word_tables=cpu["word_tables"], halt_resumes=cpu.get("halt_resumes"), board_prefix=prefix,
                              expected_sha256=cpu["image_sha256"])
            manifest["cpus"].append({**result, "file": filename, "symbol_prefix": prefix,
                                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            declarations.append(f"int {prefix}_run(PortToolZ80 *, unsigned, void *, PortToolZ80Read, PortToolZ80Write);\n"
                                f"int {prefix}_interrupt(PortToolZ80 *, unsigned, void *, PortToolZ80Write);\n")
        declarations.append("#ifdef __cplusplus\n}\n#endif\n#endif\n")
        header = "".join(declarations).encode("utf-8")
        (output / "z80-board.h").write_bytes(header)
        manifest["header_sha256"] = hashlib.sha256(header).hexdigest()
        (output / "z80-board.json").write_bytes((json.dumps(manifest, indent=2, sort_keys=True)+"\n").encode("utf-8"))
    except BaseException:
        shutil.rmtree(output)
        raise
    return manifest
