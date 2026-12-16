"""Strict, local Genesis 68000 recovery via a separately trusted compiler/profile.

Recovery is never a runner. Failed/partial emitted C is not staged as usable,
and no 68000 or Z80 interpreter is invoked here.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile

from .formats import probe, sha256


class GenesisRecoveryError(ValueError):
    pass


def _single(lines, pattern):
    hits = [match.group(1) for line in lines if (match := re.search(pattern,line))]
    return int(hits[0]) if len(hits) == 1 else None


def _facts(lines, dispatch_lines):
    """Summarize diagnostics without copying ROM text or local paths."""
    return {
        "unsupported_events": _single(lines,r"^[ \t]*TOTAL[ \t]+(\d+)[ \t]*$"),
        "unresolved_jump_sites": _single(lines,r"^\[FunctionFinder\] Jump-table discovery:.*?\bunresolved=(\d+)\b"),
        "unresolved_interior_sites": _single(dispatch_lines,r"^#\s+INTERIOR_UNRESOLVED\s+(\d+)\s"),
        "unresolved_external_sites": _single(dispatch_lines,r"^#\s+external_unresolved\s+(\d+)\s"),
        "unsupported_dispatch_sites": _single(dispatch_lines,r"^#\s+unsupported\s+(\d+)\s"),
        "candidate_functions": _single(lines,r"^\[Codegen\] Final function count after boundary splitting: (\d+)\b"),
        "completed_codegen": sum(line == "[GenesisRecomp] Done. Output:" for line in lines) == 1,
    }


def recover_genesis(source, expected_sha256, compiler, reviewed_profile, output, log=None, timeout=300):
    """Run only strict static recovery. On rejection, retain bounded facts, not C.

    The compiler executable and standalone profile tree must be explicitly
    selected by the user/operator as trusted local tooling. The exact ROM
    digest binds the reviewed profile to the intended input.
    """
    path = Path(source).resolve(strict=True)
    tool = Path(compiler).resolve(strict=True)
    profile = Path(reviewed_profile).resolve(strict=True)
    target = Path(output).absolute()
    if not isinstance(expected_sha256,str) or not re.fullmatch("[0-9a-f]{64}",expected_sha256):
        raise GenesisRecoveryError("A reviewed Genesis ROM SHA-256 is required.")
    if not path.is_file() or sha256(path)!=expected_sha256 or probe(path).format!="genesis-rom":
        raise GenesisRecoveryError("Genesis ROM format or reviewed SHA-256 did not match.")
    if not tool.is_file() or not profile.is_file() or profile.suffix.lower()!=".toml":
        raise GenesisRecoveryError("Trusted local GenesisRecomp and reviewed TOML profile are required.")
    if target.exists() or target.is_symlink():
        raise GenesisRecoveryError("Choose a new Genesis recovery directory.")
    target.parent.mkdir(parents=True,exist_ok=True)
    report={"source_sha256":expected_sha256,"architecture":"m68k","cpu_interpreter":False,
            "scope":"68000 source only; Z80, VDP, input, audio and gameplay require independent validation."}
    with tempfile.TemporaryDirectory(prefix=".genesis-",dir=target.parent) as temp:
        stage=Path(temp)
        generated=stage/"generated"
        generated.mkdir()
        try:
            with tempfile.TemporaryFile(mode="w+b",dir=stage) as stream:
                completed=subprocess.run([str(tool),str(path),"--game",str(profile),
                    "--output-dir",str(generated),"--fail-on-unsupported"],cwd=profile.parent,
                    stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,check=False,timeout=timeout)
                stream.seek(0,2); total=stream.tell()
                stream.seek(max(0,total-256*1024))
                returned=stream.read().decode("utf-8","replace")
        except OSError as exc:
            raise GenesisRecoveryError("Could not start the configured Genesis static compiler.") from exc
        except subprocess.TimeoutExpired as exc:
            raise GenesisRecoveryError("Genesis static recovery exceeded its time limit.") from exc
        emitted=list(generated.iterdir()) if generated.is_dir() and not generated.is_symlink() else []
        output_safe=bool(emitted) and all(not f.is_symlink() and f.is_file() and f.stat().st_nlink==1 for f in emitted)
        audits=[f for f in emitted if re.fullmatch(r"[A-Za-z0-9_-]+_dispatch_audit\.log",f.name)]
        dispatch_lines=[]
        prefix=""
        if output_safe and len(audits)==1:
            prefix=audits[0].name.removesuffix("_dispatch_audit.log")
            with audits[0].open("r",encoding="utf-8",errors="replace") as audit_input:
                dispatch_lines=audit_input.read(65536).splitlines()[:22]
        expected={prefix+"_decls.h",prefix+"_cycles.c",prefix+"_layout.c",prefix+"_dispatch.c"}
        parts=sorted(f.name for f in emitted if re.fullmatch(re.escape(prefix)+r"_part[0-9]+\.c",f.name))
        code_shape=bool(prefix and parts and expected.issubset({f.name for f in emitted}))
        facts=_facts(returned.splitlines(),dispatch_lines)
        report.update(facts,exit_code=completed.returncode,
                      emitted_c_parts=sum(f.suffix==".c" for f in emitted),
                      output_shape_valid=bool(output_safe and code_shape))
        if log:
            # Raw paths/content stay in process output; don't echo them to portable receipts.
            log("Genesis static recovery: "+json.dumps(report,sort_keys=True))
        stage_audit=stage/"audit.json"
        stage_audit.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        if target.exists() or target.is_symlink():
            raise GenesisRecoveryError("Genesis recovery destination became occupied.")
        gate_fields=("unsupported_events","unresolved_jump_sites","unresolved_interior_sites",
                     "unresolved_external_sites","unsupported_dispatch_sites")
        if (completed.returncode or not report["output_shape_valid"] or not facts["completed_codegen"] or
                not facts["candidate_functions"] or any(facts[key]!=0 for key in gate_fields)):
            target.mkdir()
            stage_audit.rename(target/"porttool-genesis-audit.json")
            raise GenesisRecoveryError("Genesis static recovery did not satisfy the reviewed no-fallback gate; see the local audit.")
        accepted=expected | set(parts)
        for f in emitted:
            if f.name not in accepted:
                f.unlink()
        report["generated_c_files"]=sorted(f for f in accepted if f.endswith(".c"))
        report["status"]="recovered-source-only"
        (generated/"porttool-genesis-audit.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        generated.rename(target)
    return report
