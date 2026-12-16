"""Explicit, source-bound exceptions to the N64 recovery map."""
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
