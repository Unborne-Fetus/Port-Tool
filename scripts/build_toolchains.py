"""Build the pinned architecture tools; stage only compilers and their support files."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def run(args):
    subprocess.run([str(a) for a in args],check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache",type=Path,default=ROOT/".cache/toolchains")
    p.add_argument("--output",type=Path,default=ROOT/"toolchains")
    p.add_argument("--only",choices=["dolrecomp","n64recomp"])
    p.add_argument("--dolrecomp-source",type=Path)
    p.add_argument("--n64recomp-source",type=Path)
    a=p.parse_args();pins=json.loads((ROOT/"toolchains.lock.json").read_text());out=a.output.resolve()
    (out/"bin").mkdir(parents=True,exist_ok=True);(out/"licenses").mkdir(exist_ok=True)
    manifest={}
    for name,pin in pins.items():
        if a.only and a.only!=name:continue
        src=getattr(a,name+"_source") or a.cache/name
        if not src.exists():
            src.mkdir(parents=True);run(["git","-C",src,"init"]);run(["git","-C",src,"remote","add","origin",pin["repository"]])
            run(["git","-C",src,"fetch","--depth","1","origin",pin["revision"]]);run(["git","-C",src,"checkout","--detach","FETCH_HEAD"])
        actual=subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()
        if actual!=pin["revision"]:raise SystemExit(f"{name} checkout is not the pinned revision; choose a clean cache or source checkout")
        run(["git","-C",src,"submodule","update","--init","--recursive","--depth","1"])
        build=src/"build-porttool";run(["cmake","-S",src,"-B",build,"-DCMAKE_BUILD_TYPE=Release","-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"])
        targets=[(pin["target"], "dolrecomp" if name=="dolrecomp" else "N64Recomp")]
        if name=="n64recomp":
            targets.append(("RSPRecomp", "RSPRecomp"))
        run(["cmake","--build",build,"--target",*(target for target,_ in targets),"--config","Release","--parallel","2"])
        installed={}
        for _,stem in targets:
            binary=stem + (".exe" if os.name=="nt" else "")
            candidates=[f for f in build.rglob(binary) if f.is_file()]
            if len(candidates)!=1:raise SystemExit(f"Expected one compiled {binary}, found {len(candidates)}")
            dest=out/"bin"/binary;shutil.copy2(candidates[0],dest)
            installed[stem]={"revision":actual,"repository":pin["repository"],"binary":binary,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}
        primary=targets[0][1]
        manifest[name]=installed.pop(primary)
        manifest.update(installed)
        shutil.copy2(src/"LICENSE",out/"licenses"/(name+"-LICENSE.txt"))
        for directory in (src/"lib",src/"extern"):
            if directory.is_dir():
                for pattern in ("LICENSE*","COPYING*","NOTICE*"):
                    for notice in directory.rglob(pattern):
                        if notice.is_file() and ".git" not in notice.parts and notice.stat().st_size<200000:
                            target=out/"licenses"/name/notice.relative_to(src);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(notice,target)
        if name=="dolrecomp":
            support=out/"runtime/dolrecomp"
            for relative in ("cpu/cpu.c","cpu/cpu.h","common/types.h"):
                target=support/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src/"src"/relative,target)
            shutil.copy2(src/"LICENSE",support/"LICENSE.txt")
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    shutil.copy2(ROOT/"toolchains.lock.json",out/"toolchains.lock.json")

if __name__=="__main__":main()
