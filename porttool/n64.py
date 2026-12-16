"""Explicit, source-bound exceptions to the N64 recovery map."""
import json
import re
import tomllib
from pathlib import Path


def reviewed_exclusions(config, source_digest, symbols_path: Path) -> dict[str, str]:
    if config is None:
        return {}
    if not isinstance(config, dict) or set(config) != {"source_sha256", "symbols"}:
        raise ValueError("N64 exclusions must specify the exact source SHA-256 and reviewed symbols")
    if config["source_sha256"] != source_digest:
        raise ValueError("N64 exclusions do not match this source SHA-256")
    entries = config["symbols"]
    if not isinstance(entries, dict) or not 1 <= len(entries) <= 128:
        raise ValueError("Supply between 1 and 128 reviewed N64 exclusions")
    manifest = tomllib.loads(symbols_path.read_text(encoding="utf-8"))
    known = {function["name"] for section in manifest.get("section", [])
             for function in section.get("functions", [])}
    for symbol, reason in entries.items():
        if not re.fullmatch(r"[A-Za-z0-9_.$]+", symbol) or symbol not in known:
            raise ValueError(f"N64 exclusion is not in the reviewed symbol map: {symbol}")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300 or any(ord(c) < 32 for c in reason):
            raise ValueError(f"Provide a short, single-line justification for N64 exclusion: {symbol}")
    return entries

def reviewed_static_options(config, source_digest, rom_size):
    """Check typed N64 generation options tied to the exact cartridge bytes."""
    if config is None:
        return {}
    if (not isinstance(config, dict)
            or set(config) - {"source_sha256", "use_absolute_symbols", "rsp"}
            or config.get("source_sha256") != source_digest):
        raise ValueError("N64 static options must match this source SHA-256")
    if type(config.get("use_absolute_symbols", False)) is not bool:
        raise ValueError("N64 use_absolute_symbols must be boolean")
    specs = config.get("rsp", [])
    if not isinstance(specs, list) or len(specs) > 8:
        raise ValueError("Supply at most eight reviewed RSP programs")
    names = set()
    for spec in specs:
        if (not isinstance(spec, dict) or set(spec) != {
                "text_offset", "text_size", "text_address", "function", "targets"}):
            raise ValueError("Invalid reviewed RSP program fields")
        offset, size, address = (spec[key] for key in ("text_offset", "text_size", "text_address"))
        if (any(type(v) is not int or v % 4 for v in (offset, size, address))
                or not 0 <= offset < offset + size <= rom_size
                or not 0x04001000 <= address < address + size <= 0x04002000):
            raise ValueError("Reviewed RSP text must be aligned and within ROM and IMEM")
        name = spec["function"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) or name.lower() in names:
            raise ValueError("Invalid or duplicate RSP output function name")
        names.add(name.lower())
        targets = spec["targets"]
        start = address & 0x1fff
        if (not isinstance(targets, list) or len(targets) > 1024
                or any(type(v) is not int or v % 4 or not start <= v < start + size for v in targets)
                or len(set(targets)) != len(targets)):
            raise ValueError("Reviewed RSP indirect targets must be unique aligned offsets within text")
    return config


def rsp_recompile_config(source, output, spec):
    """Emit only the reviewed RSPRecomp config fields; never accept commands."""
    return (
        "rom_file_path = " + json.dumps(str(source)) + "\n"
        "output_file_path = " + json.dumps(str(output)) + "\n"
        "output_function_name = " + json.dumps(spec["function"]) + "\n"
        "text_offset = " + hex(spec["text_offset"]) + "\n"
        "text_size = " + hex(spec["text_size"]) + "\n"
        "text_address = " + hex(spec["text_address"]) + "\n"
        "extra_indirect_branch_targets = " + json.dumps(spec["targets"]) + "\n"
    )
