"""Stage a trusted local runtime with verified generated sources, never in place."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

from .formats import safe_member, sha256

SOURCE_EXTENSIONS = {".c", ".cc", ".cpp", ".h", ".hpp", ".inc"}
SKIP_NAMES = {".git", ".hg", ".svn", ".env", ".venv", "__pycache__", "node_modules",
              "CMakeCache.txt", "CMakeFiles"}


def _regular_inside(root: Path, relative: str) -> Path:
    path = root
    for part in safe_member(relative).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Recovery path contains a symlink: {relative}")
    if not path.is_file():
        raise ValueError(f"Missing generated file: {relative}")
    return path


def stage_runtime(project, template: Path, overlay: str, output: Path) -> dict:
    """Copy runtime sources to a new directory and replace its generated subtree."""
    if not isinstance(overlay, str) or not overlay:
        raise ValueError("runtime.recovery_overlay must be a relative generated-source directory")
    target = safe_member(overlay)
    raw_template = Path(template).expanduser()
    template = raw_template.resolve()
    if raw_template.is_symlink() or not (template / "CMakeLists.txt").is_file():
        raise ValueError("Select a trusted runtime directory containing CMakeLists.txt")
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(template):
        raise ValueError("Choose a new output directory outside the runtime template")

    root = project.root
    report = project.report()
    recovery = report.get("recovery")
    if not recovery:
        raise ValueError("Recover game code before staging a runtime")
    if recovery.get("fallback_sites", 0):
        raise ValueError("Resolve generated CPU fallback sites before staging a runtime")
    generated = safe_member(recovery["directory"])
    manifest = json.loads(_regular_inside(root, recovery["manifest"]).read_text(encoding="utf-8"))
    substitutions = {}
    for entry in manifest:
        full = safe_member(entry["path"])
        if not full.is_relative_to(generated) or full.suffix.lower() not in SOURCE_EXTENSIONS:
            continue
        relative = full.relative_to(generated)
        source = _regular_inside(root, entry["path"])
        if relative in substitutions or source.stat().st_size != entry["size"] or sha256(source) != entry["sha256"]:
            raise ValueError(f"Generated recovery does not match its manifest: {relative}")
        substitutions[relative] = (source, entry["sha256"])
    if not any(path.suffix.lower() in {".c", ".cc", ".cpp"} for path in substitutions):
        raise ValueError("The recovery manifest has no C or C++ sources")

    def ignore(directory, names):
        base = Path(directory)
        relative = base.relative_to(template)
        ignored = set()
        for name in names:
            path = base / name
            if (name in SKIP_NAMES or name.startswith(".env.") or path.is_symlink()
                    or not (path.is_file() or path.is_dir()) or (*relative.parts, name) == target.parts):
                ignored.add(name)
        return ignored

    output.mkdir(exist_ok=False)
    try:
        shutil.copytree(template, output, ignore=ignore, dirs_exist_ok=True)
        destination = output.joinpath(*target.parts)
        count = 0
        for relative, (source, expected_sha) in substitutions.items():
            file = destination.joinpath(*relative.parts)
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, file)
            if sha256(file) != expected_sha:
                raise ValueError(f"Generated file changed during staging: {relative}")
            count += 1
        receipt = {"source_sha256": report["source"]["sha256"],
                   "recovery_run_id": recovery["run_id"], "overlay": str(target),
                   "files": count, "compiled": False, "gameplay_verified": False}
        (output / "porttool-runtime.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        return receipt
    except (OSError, ValueError):
        if output.is_dir():
            shutil.rmtree(output)
        raise
