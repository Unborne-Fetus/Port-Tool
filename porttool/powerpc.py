"""Bounded static lowering of fixed Gekko SPR/cache instructions."""
from pathlib import Path
import re
import shutil

# Only replace an entire statement in the pinned compiler's generated format.
STATEMENT = re.compile(
    r"^([ \t]*)ppc_fallback_instruction\(ctx, 0x([0-9a-f]{8})u, "
    r"0x([0-9a-f]{8})u\);[ \t]*$", re.I | re.M
)
CACHE = {54: ("PPC_CACHE_DCBST", 5), 86: ("PPC_CACHE_DCBF", 5),
         470: ("PPC_CACHE_DCBI", 5), 982: ("PPC_CACHE_ICBI", 4)}
REQUIRED = ("cpu/cpu.c", "cpu/cpu.h", "common/types.h")


def stage_support(value, destination: Path) -> None:
    """Stage only the expected source files from an explicitly selected local runtime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("PowerPC support must be a local source directory")
    source = Path(value).expanduser().resolve()
    if not all((source / entry).is_file() for entry in REQUIRED):
        raise ValueError("PowerPC support needs cpu/cpu.c, cpu/cpu.h, and common/types.h")
    header = (source / "cpu/cpu.h").read_text(encoding="utf-8")
    symbols = ("ppc_mfspr", "ppc_mtspr", "ppc_cache_control", *(name for name, _ in CACHE.values()))
    if any(not re.search(r"\b" + name + r"\b", header) for name in symbols):
        raise ValueError("PowerPC support must declare the SPR and cache helpers")
    for entry in (*REQUIRED, "LICENSE", "LICENSE.txt"):
        item = source / entry
        if item.is_file():
            target = destination / entry
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def lower_static_gekko(directory: Path) -> list[dict]:
    sites = []

    def lower(match):
        indent, raw_hex, pc_hex = match.groups()
        raw, pc = int(raw_hex, 16), int(pc_hex, 16)
        if raw >> 26 != 31 or raw & 1 or pc & 3 or pc > 0xfffffff8:
            return match.group()
        xo, reg = (raw >> 1) & 1023, (raw >> 21) & 31
        cia = f"0x{pc:08X}u"
        spr = ((raw >> 16) & 31) | ((raw >> 6) & 992)
        if xo == 339:
            statement, cycles = f"ctx->gpr[{reg}] = ppc_mfspr(ctx, {spr}, {cia});", 1
        elif xo == 467:
            statement, cycles = f"ppc_mtspr(ctx, {spr}, ctx->gpr[{reg}], {cia});", 2
        elif xo in CACHE and reg == 0:
            operation, cycles = CACHE[xo]
            ra, rb = (raw >> 16) & 31, (raw >> 11) & 31
            base = f"ctx->gpr[{ra}]" if ra else "0u"
            statement = f"ppc_cache_control(ctx, {operation}, {base} + ctx->gpr[{rb}], {cia});"
        else:
            return match.group()
        sites.append({"pc": cia, "expected_word": f"0x{raw:08X}u", "cycles": cycles})
        return "\n".join(indent + line for line in (
            statement, f"ctx->downcount -= {cycles};",
            f"if (!ctx->exception) ctx->pc = 0x{pc + 4:08X}u;"))

    for path in sorted(directory.rglob("*.c")):
        original = path.read_text(encoding="utf-8")
        result = STATEMENT.sub(lower, original)
        if result != original:
            path.write_text(result, encoding="utf-8", newline="\n")
    return sites
