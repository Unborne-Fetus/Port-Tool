"""Build and qualify a reviewed PC Engine HuCard using an audited static SDK."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

SDK_BASE = "a223161edb5f90c8441f024d1a3dd130e6811592"
SDK_TREE = "71311da8727759fa54c468ace92db55fe37c722f"
SDK_RUNTIME = "957dba4964129ea04eedafa654d6cab43fa9db9118ac9df34d236ab84485c452"
MAX_HUCARD = 0x400000


def _sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _invoke(args, cwd, timeout=30):
    completed = subprocess.run(args,cwd=cwd,timeout=timeout,text=True,capture_output=True)
    if completed.returncode:
        raise ValueError(f"{args[0]} failed ({completed.returncode}): {completed.stderr[-2000:]}")
    return completed.stdout.strip()


def _sdk_revision(sdk):
    rev = _invoke(["git","rev-parse","HEAD"],sdk)
    tree = _invoke(["git","rev-parse","HEAD^{tree}"],sdk)
    if tree != SDK_TREE or not re.fullmatch(r"[0-9a-f]{40}",rev):
        raise ValueError("SDK must match the audited native-only patch tree")
    parent = _invoke(["git","rev-parse","HEAD^"],sdk)
    if parent != SDK_BASE:
        raise ValueError("SDK must directly extend the pinned upstream revision")
    return rev


def _verified_inputs(rom, digest, seeds, ranges, steps):
    if not re.fullmatch(r"[0-9a-f]{64}",digest) or not rom.is_file():
        raise ValueError("Expected an explicit reviewed lowercase HuCard SHA-256")
    size=rom.stat().st_size
    if not 8192 <= size <= MAX_HUCARD or size % 8192:
        raise ValueError("Only headerless, bank-aligned base HuCards are supported")
    if seeds.stat().st_size > 1024*1024:
        raise ValueError("Seed JSON exceeds 1 MiB")
    body=seeds.read_bytes()
    recipe=json.loads(body)
    if (not isinstance(recipe,dict) or recipe.get("format")!="pce-declared-roots-1"
            or recipe.get("image")!={"sha256":digest,"profile":"base","header":"none","encoding":"linear"}
            or recipe.get("execution_evidence") is not False):
        raise ValueError("Expected source-bound numeric base HuCard static roots")
    if not 1 <= len(ranges) <= 32 or any(
            len(r)!=2 or any(type(v) is not int for v in r)
            or r[0]<0 or r[1]<1 or r[0]+r[1]>size for r in ranges):
        raise ValueError("Supply 1–32 bounded reviewed decoded-ROM ranges")
    if type(steps) is not int or not 1 <= steps <= 100000:
        raise ValueError("Verification instruction limit must be between 1 and 100000")
    if _sha(rom)!=digest:
        raise ValueError("HuCard SHA-256 does not match the reviewed input")
    return body


def _verify_receipt(receipt):
    work=receipt.get("work",{})
    result=receipt.get("result",{})
    if not isinstance(work,dict) or not isinstance(result,dict):
        raise ValueError("Native-only proof failed: invalid counters")
    inputs=receipt.get("input_hashes_unchanged")
    if not isinstance(inputs,dict) or inputs.get("cartridge") is not True or not all(v is True for v in inputs.values()):
        raise ValueError("Native-only proof failed: input hashes were not all reverified")
    native=work.get("native")
    counters=(receipt.get("exit_code"),native,work.get("total"),work.get("interpreted"),result.get("guard_misses"))
    if (any(type(v) is not int for v in counters)
            or receipt.get("qualified") is not True or receipt.get("exit_code")!=0
            or receipt.get("timed_out") is not False
            or not all(receipt.get(k) is True for k in (
                "tool_source_unchanged","build_outputs_unchanged"))
            or type(native) is not int or native<=0 or work.get("total")!=native
            or work.get("interpreted")!=0 or result.get("guard_misses")!=0):
        raise ValueError("Native-only proof failed: missing evidence, guard miss, or interpreted work")
    return native


def build_pce_static(source, digest, seed_file, sdk, output, ranges, *, steps=100, python=None):
    """Create a local native consumer and run bounded, fail-closed headless QA."""
    rom,seeds,sdk,output=(Path(p).resolve() for p in (source,seed_file,sdk,output))
    body=_verified_inputs(rom,digest,seeds,ranges,steps)
    rev=_sdk_revision(sdk)
    python=python or ("python" if getattr(sys,"frozen",False) else sys.executable)
    python=shutil.which(python)
    if not python:
        raise ValueError("Configure a trusted external Python with --python")
    output.mkdir()
    pinned=output/"sdk"
    _invoke(["git","clone","--quiet","--local","--no-hardlinks","--no-checkout",str(sdk),str(pinned)],output)
    _invoke(["git","-c","core.autocrlf=false","checkout","--quiet","--detach",rev],pinned)
    if _sdk_revision(pinned)!=rev or _sha(pinned/"runtime/src/runtime.cpp")!=SDK_RUNTIME:
        raise ValueError("Clean SDK checkout does not contain the verified interpreter-free runtime")
    seed_copy=output/"seeds.json"
    seed_copy.write_bytes(body)
    discovery=output/"discovery"
    py=[python,"-m","pcerecomp"]
    cmd=py+["discover-roots",str(seed_copy),"--image",str(rom),"--call-depth","4",
            "--limit","10000","--context-limit","128","--out",str(discovery)]
    for offset,length in ranges:
        cmd += ["--rom-range",f"{offset:#x}:{length:#x}"]
    _invoke(cmd,pinned,60)
    _invoke(py+["verify-discovery",str(discovery),"--image",str(rom)],pinned,60)
    spec=output/"prepare.toml"
    spec.write_text(f"""schema=1
format="pce-consumer-prepare-1"
name="port-tool-native-hucard"
[module]
kind="discovery"
path="discovery/discovery.json"
partition_layout="stable"
[boot]
mode="hucard-reset"
profile="base"
header="none"
encoding="linear"
[cartridge]
path={json.dumps(rom.as_posix(),ensure_ascii=False)}
sha256="{digest}"
[runtime]
tier="native"
video="snapshot"
audio="off"
cd_unknown_status="fault"
joypad=2
region="usa"
multitap="off"
[limits]
steps={steps}
ticks=10000000
wall_seconds=30
""",encoding="utf-8")
    consumer=output/"consumer"
    _invoke(py+["prepare-project",str(spec),"--out",str(consumer)],pinned,100)
    descriptor=consumer/"project.toml"
    build=output/"build"
    py=[python,"-m","pcerecomp.project"]
    _invoke(py+["verify",str(descriptor)],pinned,60)
    _invoke(py+["build",str(descriptor),"--build-dir",str(build),"--generator","Ninja"],pinned,300)
    receipt_path=output/"upstream-run.json"
    _invoke(py+["run",str(descriptor),"--build-dir",str(build),"--receipt",str(receipt_path)],pinned,60)
    receipt=json.loads(receipt_path.read_text(encoding="utf-8"))
    native=_verify_receipt(receipt)
    if _sha(rom)!=digest:
        raise ValueError("HuCard changed during the operation")
    result={"scope":"bounded headless native-only HuCard verification","gameplay_verified":False,
            "backend":"pcerecomp-static","source_sha256":digest,"sdk_tree":SDK_TREE,
            "native_instructions":native,"interpreted_instructions":0,"guard_misses":0,
            "binary_sha256":receipt["binary_sha256"],"upstream_receipt_sha256":_sha(receipt_path)}
    (output/"receipt.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    return result


def _range(value):
    try:
        a,b=value.split(":");return int(a,0),int(b,0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Expected OFFSET:LENGTH") from error


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("--sha256",required=True)
    p.add_argument("--seeds",type=Path,required=True)
    p.add_argument("--sdk",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--rom-range",type=_range,action="append",required=True)
    p.add_argument("--steps",type=int,default=100)
    p.add_argument("--python")
    a=p.parse_args()
    try:
        print(json.dumps(build_pce_static(a.input,a.sha256,a.seeds,a.sdk,a.out,a.rom_range,steps=a.steps,python=a.python),indent=2))
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        p.exit(1,f"{error}\n")


if __name__=="__main__":
    main()
