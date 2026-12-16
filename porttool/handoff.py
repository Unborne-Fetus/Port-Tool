"""Allowlisted metadata handoff. Never copies game files, saves, credentials or logs."""
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import shlex
import subprocess
import os
import sys


def redact(text):
    text=str(text)
    text=re.sub(r"(?i)\b(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,})", "[REDACTED]", text)
    text=re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}",r"\1[REDACTED]",text)
    text=re.sub(r"(?i)(#session=)[A-Za-z0-9_-]{16,}",r"\1[REDACTED]",text)
    text=re.sub(r"(?im)((?:api[_-]?key|access[_-]?token|password|secret|authorization)\s*[:=]\s*)[^\s,;]+",r"\1[REDACTED]",text)
    text=re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----","[REDACTED PRIVATE KEY]",text,flags=re.S)
    return text


def _command(args):
    if os.name=="nt":return "& "+" ".join("'"+a.replace("'","''")+"'" for a in args)
    return shlex.join(args)


def template(project):
    r=project.report();root=str(project.root.parent)
    command=[str(Path(sys.executable).resolve())]+([] if getattr(sys,"frozen",False) else ["-m","porttool"])+["--workspace",root]
    cwd=Path(sys.executable).parent if getattr(sys,"frozen",False) else Path(__file__).resolve().parents[1]
    location="Set-Location -LiteralPath '"+str(cwd).replace("'","''")+"'" if os.name=="nt" else "cd -- "+shlex.quote(str(cwd))
    runtime=project.settings().get("runtime",{})
    missing=not runtime.get("source_dir")
    last=r.get("last_action",{});failed=last.get("state")=="failed"
    kind=last.get("kind","build") if failed else "build"
    target=last.get("target","native")
    build=_command(command+[kind,r["id"]]+(["--target",target] if kind=="build" else []))
    paths=[str(project.settings_path),str(project.report_path)]
    if r.get("recovery"):
        directory=project.root/r["recovery"]["directory"]
        paths += [str(p) for p in list(directory.rglob("*.c"))[:3]]
        paths.append(str(directory/"porttool-audit.json"))
    if runtime.get("source_dir"):paths.append(str(Path(runtime["source_dir"])/"CMakeLists.txt"))
    return {
        "issue_title":"Native build has no attached runtime" if missing and kind=="build" and target=="native" else ("Failed "+kind+" action" if failed else "Review the current native build result"),
        "issue_observed":last["error"] if failed and last.get("error") else ("No CMake runtime project is attached. The native build action reports: Attach a CMake runtime project in Build settings. Recovered CPU code alone is not a playable Windows/web port." if missing else "Replace this text with the exact observed failure or incorrect behavior before exporting."),
        "issue_expected":"The configured runtime should build a self-contained native game target, with the required graphics, audio, input and storage services." if kind=="build" and target=="native" else "The "+kind+" action should complete with the required inputs and toolchain, and record actual output artifacts without claiming untested gameplay.",
        "repro_steps":[location,build],
        "test_steps":[location,_command(command+["report",r["id"]])+"  # Current baseline: exits 0 and identifies this source hash",build+"  # After the runtime fix: must exit 0 and list real output artifacts; gameplay still needs separate verification"],
        "relevant_paths":paths,
    }


def packet(project, values=None):
    r=project.report();values=values or template(project)
    required=("issue_title","issue_observed","issue_expected","repro_steps","test_steps","relevant_paths")
    if set(values)-set(required):raise ValueError("Handoff accepts issue, path and step fields only")
    for key in required:
        value=values.get(key)
        if key.endswith("steps") or key=="relevant_paths":
            if not isinstance(value,list) or not value or len(value)>50 or any(not isinstance(s,str) or not s.strip() or len(s)>2000 for s in value):
                raise ValueError(f"Provide 1–50 nonempty text entries for {key}")
        elif not isinstance(value,str) or not value.strip() or len(value)>8000:
            raise ValueError(f"Provide nonempty text for {key}")
    builds=[]
    for b in r.get("builds",[])[-10:]:
        builds.append({"id":b["id"],"target":b["target"],"state":b["state"],"gameplay_verified":bool(b.get("gameplay_verified",False)),
                       "artifacts":[{"path":a["path"],"size":a["size"],"sha256":a["sha256"]} for a in b.get("artifacts",[])[:30]]})
    failures=r.get("last_action")
    last_action={k:failures[k] for k in ("kind","target","state","error","created_at") if k in failures} if failures else None
    recovery=r.get("recovery")
    result={"schema":"porttool.handoff/1","created_at":datetime.now(timezone.utc).isoformat(),
            "project":{"id":r["id"],"name":r["name"],"source_sha256":r["source"]["sha256"],"format":r["image"]["format"],"architecture":r["image"]["architecture"]},
            "build_status":{"recovery":{k:recovery[k] for k in ("backend","c_files","fallback_sites","directory")} if recovery else None,"builds":builds,"last_action":last_action},
            "known_issue":{"title":values["issue_title"],"observed":values["issue_observed"],"expected":values["issue_expected"]},
            "relevant_paths":values["relevant_paths"],"repro_steps":values["repro_steps"],"test_steps":values["test_steps"],
            "local_only":{"roms_included":False,"saves_included":False,"credentials_included":False,"file_contents_included":False}}
    # The packet is built field by field. Full reports, settings, sampled ROM
    # strings, absolute input paths, environment variables and logs are excluded.
    def scrub(value):
        if isinstance(value,str):return redact(value)
        if isinstance(value,list):return [scrub(v) for v in value]
        if isinstance(value,dict):return {k:scrub(v) for k,v in value.items()}
        return value
    result=scrub(result)
    if len(json.dumps(result).encode("utf-8"))>256*1024:raise ValueError("Handoff exceeds 256 KiB; shorten its issue and steps")
    return result
