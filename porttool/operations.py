"""Typed local actions. Reports and downloaded tasks cannot supply shell commands."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
from .analysis import analyze
from .formats import canonical_n64, sha256, safe_member
from .projects import write_json
from .powerpc import lower_static_gekko, stage_support
from .runtime import stage_runtime
from .n64 import reviewed_exclusions, reviewed_static_options, rsp_recompile_config


def resource_root():
    root=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))
    installed=Path(sys.prefix)/"share/porttool"
    return installed if not (root/"web").is_dir() and (installed/"web").is_dir() else root


def find_tool(name, settings):
    configured=settings.get("tools",{}).get(name)
    if configured:
        path=Path(configured).expanduser().resolve()
        if not path.is_file(): raise ValueError(f"Configured {name} was not found: {path}")
        return str(path)
    suffix=".exe" if os.name=="nt" else ""
    for root in [resource_root()/"toolchains/bin",Path(sys.executable).parent/"toolchains/bin"]:
        path=root/(name+suffix)
        if path.is_file(): return str(path)
    path=shutil.which(name)
    if path: return path
    raise ValueError(f"{name} is not installed. Use the bundled Windows package or configure its executable under Tools.")


def run(args, cwd, log, env_overrides=None):
    log("Command: "+json.dumps([str(a) for a in args]))
    with subprocess.Popen([str(a) for a in args],cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",shell=False,
                          env=(os.environ | env_overrides) if env_overrides else None,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0) as process:
        for line in process.stdout: log(line.rstrip())
        if process.wait(): raise RuntimeError(f"Command failed with exit code {process.returncode}. See the action log.")


def verify_source(project):
    settings=project.settings();source=Path(settings["source_path"])
    if sha256(source)!=project.report()["source"]["sha256"]: raise ValueError("The source changed. Analyze it as a new input before running this action.")
    return source,settings


def _copy_range(source,dest,offset,size):
    with Path(source).open("rb") as f,Path(dest).open("xb") as out:
        f.seek(offset);remaining=size
        while remaining:
            data=f.read(min(remaining,1024*1024))
            if not data: raise ValueError("Source ended during extraction")
            out.write(data);remaining-=len(data)


def _dol_input(source, report, directory):
    image=report["image"]
    if image["format"]=="dol": return source
    if image["format"]!="gamecube-disc": raise ValueError("DolRecomp recovery currently accepts a DOL or an uncompressed GameCube disc")
    base=image["metadata"]["dol_offset"]
    end=max(s["offset"]+s["size"] for s in image["segments"] if s["size"])
    dest=directory/"main.dol";_copy_range(source,dest,base,end-base);return dest


def _audit(directory):
    cfiles=list(directory.rglob("*.c"));fallbacks=[];smc=[]
    for path in cfiles:
        text=path.read_text(encoding="utf-8",errors="replace")
        for number,line in enumerate(text.splitlines(),1):
            if re.search(r"\b(?:ppc_fallback_instruction|ppc_exec_fallback|cpu_ppc_exec_fallback|RECOMP_FUNC_NOT_FOUND)\s*\(",line):
                fallbacks.append({"file":str(path.relative_to(directory)),"line":number,"code":line.strip()[:300]})
    for path in directory.glob("*_rsp.cpp"):
        for number,line in enumerate(path.read_text(encoding="utf-8",errors="replace").splitlines(),1):
            if re.search(r"\breturn\s+RspExitReason::Unsupported\b",line):
                fallbacks.append({"file":str(path.relative_to(directory)),"line":number,"code":line.strip()[:300]})
    for path in directory.rglob("*smc*.txt"):
        smc+=path.read_text(encoding="utf-8",errors="replace").splitlines()[:1000]
    audit={"c_files":len(cfiles),"fallback_sites":len(fallbacks),"sites":fallbacks[:2000],"self_modifying_code_notes":smc[:1000],
           "scope":"Generated-source audit. No CPU interpreter is supplied. Runtime hooks and executable coverage still require review."}
    write_json(directory/"porttool-audit.json",audit);return audit


def _powerpc_partition(image, runtime):
    """Choose deterministic compilation units without changing any guest addresses."""
    if "powerpc_chunk_instructions" in runtime:
        size=runtime["powerpc_chunk_instructions"]
        if type(size) is not int or not 128 <= size <= 4096:
            raise ValueError("runtime.powerpc_chunk_instructions must be an integer from 128 to 4096")
        return size, "configured"
    text_bytes=sum(segment["size"] for segment in image["segments"] if segment["executable"])
    # Large executables otherwise create oversized C functions that can exhaust
    # host compiler memory even at modest optimization. Only split code units.
    return (512 if text_bytes >= 1024 * 1024 else 4096), "automatic"


def recover(project, options, log):
    source,settings=verify_source(project);report=project.report();image=report["image"]
    if report["image"]["format"] in ("switch-nsp", "switch-xci") and not settings.get('symbols_file'):
        from .switch_container import LIMIT
        raise ValueError(LIMIT)
    run_id=uuid.uuid4().hex[:12];stage=project.root/"recovery"/run_id;stage.mkdir(parents=True)
    fmt=image["format"]; lowered=[]; exclusions={}; powerpc_chunk=None; rsp_programs=[]; n64_options={}
    if fmt in ("dol","gamecube-disc"):
        powerpc_chunk, partition_source=_powerpc_partition(image,settings.get("runtime",{}))
        log(f"PowerPC C partition: {powerpc_chunk} guest instructions ({partition_source})")
        tool=find_tool("dolrecomp",settings);input_file=_dol_input(source,report,stage)
        cpu="broadway" if settings.get("platform")=="wii" else "gekko"
        run([tool,"--gamecube","--cpu",cpu,"--game-id",image["metadata"].get("disc_id","PORT00"),"-j2",str(input_file),str(stage/"output")],stage,log,
            {"DOLRECOMP_C_CHUNK_INSTRUCTIONS":str(powerpc_chunk)})
        generated=stage/"output"/"generated"
        if not generated.exists(): generated=stage/"output"
        runtime=resource_root()/"toolchains/runtime/dolrecomp"
        ppc_support=settings.get("runtime",{}).get("powerpc_support")
        if ppc_support:
            if cpu!="gekko":
                raise ValueError("Static support is currently verified only for GameCube/Gekko")
            stage_support(ppc_support,stage/"support")
            lowered=lower_static_gekko(generated)
            write_json(stage/"static-lowering.json",{"sites":lowered})
            log(f"Statically lowered {len(lowered)} fixed PowerPC instructions")
        elif runtime.is_dir():
            shutil.copytree(runtime,stage/"support",dirs_exist_ok=True)
        backend="dolrecomp"
    elif fmt in ("switch-nsp","switch-xci") or fmt in ("switch-nro","switch-nso") and image["architecture"]=="aarch64":
        from .switch_arm64 import recover as recover_switch
        symbol=settings.get("symbols_file", "")
        if not symbol or not Path(symbol).expanduser().is_file():
            raise ValueError("Select the matching unstripped AArch64 ELF in Symbols. Switch recovery needs verified function boundaries.")
        generated=stage/"output"
        package=settings.get('runtime',{}).get('switch_package',{})
        if not isinstance(package,dict) or set(package)-{'program','nca_tool','keyset'} or any(not isinstance(value,str) for value in package.values()):
            raise ValueError('Switch package options accept local program, extractor and keyset path strings')
        switch_report=recover_switch(source,Path(symbol).expanduser(),generated,**package)
        backend="arm64-static-c"
        log(f"Recovered {len(switch_report['functions'])} ARM64 functions with {len(switch_report['imports'])} explicit libnx/C ABI imports")
    elif fmt=="n64-rom" or fmt.startswith("elf") and image["architecture"]=="mips":
        if fmt!="n64-rom" and settings.get("platform")!="n64":
            raise ValueError("A MIPS ELF does not identify a console. Set platform to n64 only for an N64-compatible executable.")
        tool=find_tool("N64Recomp",settings);generated=stage/"output"
        per_file=settings.get("runtime",{}).get("n64_functions_per_file",50)
        if type(per_file) is not int or not 1<=per_file<=128:
            raise ValueError("runtime.n64_functions_per_file must be an integer from 1 to 128")
        config=f"[input]\nfunctions_per_output_file = {per_file}\noutput_func_path = "+json.dumps(str(generated))+"\n"
        if fmt=="n64-rom":
            symbol=Path(settings.get("symbols_file", "")).expanduser()
            if not settings.get("symbols_file") or not symbol.is_file(): raise ValueError("Provide a reviewed function/symbol TOML in project settings. The ROM header does not supply function boundaries.")
            exclusions=reviewed_exclusions(settings.get("runtime",{}).get("n64_reviewed_exclusions"),
                                           report["source"]["sha256"],symbol)
            n64_options=reviewed_static_options(settings.get("runtime",{}).get("n64_static"),
                                                report["source"]["sha256"],source.stat().st_size)
            canonical=stage/"input.z64"
            with source.open("rb") as src,canonical.open("xb") as dest:
                for chunk in iter(lambda:src.read(1024*1024),b""):dest.write(canonical_n64(chunk,image["metadata"]["byte_order"]))
            config+="entrypoint = "+hex(image["entry"])+"\nrom_file_path = "+json.dumps(str(canonical))+"\nsymbols_file_path = "+json.dumps(str(symbol.resolve()))+"\n"
        else: config+="elf_path = "+json.dumps(str(source))+"\n"
        if n64_options.get("use_absolute_symbols"):
            config+="use_absolute_symbols = true\n"
        if exclusions:
            config+="\n[patches]\nignored = "+json.dumps(list(exclusions))+"\n"
            log(f"{len(exclusions)} reviewed N64 symbols excluded from translation; runtime must verify their handling")
        conf=stage/"recompile.toml";conf.write_text(config,encoding="utf-8");run([tool,str(conf)],stage,log);backend="n64recomp"
        for spec in n64_options.get("rsp", []):
            name=spec["function"]
            output=generated/f"{name}_rsp.cpp"
            if output.exists():
                raise ValueError("Reviewed RSP output collides with recovered CPU source")
            rsp_config=stage/f"{name}_rsp.toml"
            rsp_config.write_text(rsp_recompile_config(canonical,output,spec),encoding="utf-8")
            run([find_tool("RSPRecomp",settings),str(rsp_config)],stage,log)
            if not output.is_file() or output.is_symlink() or output.stat().st_size == 0:
                raise RuntimeError("RSPRecomp did not produce the reviewed static source")
            rsp_programs.append({"function":name,"artifact":output.name,
                                 "text_offset":spec["text_offset"],"text_size":spec["text_size"]})
    else:
        raise ValueError("This input has analysis support but no C recovery backend yet. Extract its executable or implement an architecture backend; no emulator fallback will be used.")
    audit=_audit(generated)
    if not audit["c_files"]: raise RuntimeError("The recompiler did not produce C source")
    files=[{"path":p.relative_to(project.root).as_posix(),"size":p.stat().st_size,"sha256":sha256(p)} for p in generated.rglob("*") if p.is_file()]
    write_json(stage/"files.json",files)
    report["recovery"]={"backend":backend,"directory":generated.relative_to(project.root).as_posix(),"run_id":run_id,"c_files":audit["c_files"],"fallback_sites":audit["fallback_sites"],"manifest":(stage/"files.json").relative_to(project.root).as_posix(),"artifact_count":len(files),"playable":False}
    if backend=="arm64-static-c":
        report["recovery"].update(abi=switch_report["abi"],symbols_sha256=switch_report["symbols_sha256"],
                                  indirect_transfers=len(switch_report["indirect_transfers"]),
                                  scope="Experimental integer ARM64 and linear framebuffer libnx subset; gameplay remains unverified for this input")
        for blocker in report["blockers"]:
            if blocker["id"] in ('function-map','switch-container-only'):
                blocker.update(status="resolved",detail="The matching ELF load bytes and function symbols were verified against the selected Switch executable.")
        report['recovery']['romfs']=switch_report.get('romfs',{})
        if 'package' in switch_report:
            report['recovery']['package']=switch_report['package']
            report['blockers'].append(dict(id='switch-runtime-coverage',title='Verify the selected program against the libnx runtime subset',
                detail='Package import does not implement retail Horizon services, NVN/deko3d, threads or additional executable modules.',status='open',severity='blocking'))
    if rsp_programs:
        report["recovery"]["static_rsp_programs"]=rsp_programs
    if powerpc_chunk is not None:
        report["recovery"]["powerpc_chunk_instructions"]=powerpc_chunk
        report["recovery"]["powerpc_chunk_source"]=partition_source
    if lowered:
        report["recovery"]["static_sites_lowered"]=len(lowered)
        report["recovery"]["static_lowering_manifest"]=str((stage/"static-lowering.json").relative_to(project.root))
    report["stages"][2]["state"]="complete"
    report["blockers"]=[b for b in report["blockers"] if b["id"] not in {"cpu-lowering","n64-exclusions"}]
    if exclusions:
        report["recovery"]["reviewed_exclusions"]=exclusions
        report["blockers"].insert(0,{"id":"n64-exclusions","title":"Verify excluded N64 symbols in the host",
            "detail":f"{len(exclusions)} reviewed symbols were not translated. Provide native host services or verify they are outside the exercised paths.",
            "status":"open","severity":"blocking"})
    if audit["fallback_sites"]:
        report["blockers"].insert(0,{"id":"cpu-lowering","title":"Resolve generated CPU fallback sites","detail":f"The source audit found {audit['fallback_sites']} sites. Implement static semantics or host services and audit again. No interpreter fallback is enabled.","status":"open","severity":"blocking"})
    project.save(report);return report["recovery"]


def runtime_cmake_options(runtime, target):
    switches = runtime.get(target + "_options", {})
    if (not isinstance(switches, dict) or len(switches) > 32
            or any(not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", key)
                   or key.startswith("CMAKE_") or type(value) is not bool
                   for key, value in switches.items())):
        raise ValueError("Runtime build options must be named CMake project booleans")
    return [f"-D{key}:BOOL={'ON' if value else 'OFF'}" for key, value in sorted(switches.items())]


def _record_compiled(project, report, stage, target, output, **details):
    if not output:
        raise RuntimeError("The compiler did not produce the declared target")
    record={"id":stage.name,"target":target,"state":"compiled","gameplay_verified":False,"created_at":datetime.now(timezone.utc).isoformat(),
            "artifacts":[{"path":p.relative_to(project.root).as_posix(),"sha256":sha256(p),"size":p.stat().st_size} for p in output],
            **details}
    write_json(stage/"result.json",record);report["builds"].append(record);project.save(report);return record


def _build_mapper0(project, report, settings, source, stage, target, log):
    from .mapper0 import build_mapper0
    runtime=settings["runtime"]; layout=runtime["mapper0"]
    if report["image"]["format"]!="zip" or target not in ("native","web"):
        raise ValueError("The reviewed mapper-0 adapter builds ZIP game-chip sets for native or web")
    if (not isinstance(layout,dict) or set(layout)-{"profile","sdl_include","sdl_library","sdl_runtime"}
            or not isinstance(layout.get("profile"),dict) or not isinstance(runtime.get("source_dir"),str)
            or not runtime["source_dir"]):
        raise ValueError("Configure a trusted runtime.source_dir and runtime.mapper0.profile before building")
    if not all(isinstance(layout.get(key,""),str) for key in ("sdl_include","sdl_library","sdl_runtime")):
        raise ValueError("SDL2 include and library settings must be paths")
    result=build_mapper0(source,layout["profile"],runtime["source_dir"],stage/"output",target,log,
                         node=find_tool("node",settings),cc=find_tool("cc",settings) if target=="native" else "cc",
                         sdl_include=layout.get("sdl_include"),sdl_library=layout.get("sdl_library"),
                         sdl_runtime=layout.get("sdl_runtime"))
    for blocker in report["blockers"]:
        if blocker["id"] in ("executable-layout","recovery-backend"):
            blocker["status"]="resolved"
            blocker["detail"]="The reviewed mapper-0 game chips were verified and statically compiled. Cabinet BIOS behavior is out of scope."
    return _record_compiled(project,report,stage,target,[stage/"output"/name for name in result["files"]],
                            backend="mapper0-static",runtime_scope=result["scope"])


def build(project, options, log):
    source,settings=verify_source(project);report=project.report();target=options.get("target","native")
    if report["image"]["format"] in ("switch-nsp", "switch-xci") and (report.get('recovery') or {}).get('backend')!='arm64-static-c':
        from .switch_container import LIMIT
        raise ValueError(LIMIT)
    if target not in ("native","web","cpu"): raise ValueError("Target must be native, web, or cpu")
    stage=project.root/"builds"/(target+"-"+uuid.uuid4().hex[:10]);stage.mkdir(parents=True)
    if "mapper0" in settings.get("runtime",{}):
        return _build_mapper0(project,report,settings,source,stage,target,log)
    if (report.get("recovery") or {}).get("backend")=="arm64-static-c":
        return _build_switch(project,report,settings,stage,target,log)
    toolchain_args=[];runtime_args=[]
    if target=="cpu":
        recovery=report.get("recovery")
        if not recovery or recovery["backend"]!="dolrecomp": raise ValueError("Recover PowerPC C first, or attach a full runtime project to build this architecture")
        generated=project.root/recovery["directory"];support=project.root/"recovery"/recovery["run_id"]/"support"
        if not (support/"cpu/cpu.c").is_file(): raise ValueError("CPU support headers are missing. Use the complete package or run scripts/build_toolchains.py.")
        src=stage/"source";src.mkdir()
        text='cmake_minimum_required(VERSION 3.20)\nproject(PortToolCPU C)\nset(CMAKE_C_STANDARD 11)\n'
        text+='file(GLOB_RECURSE GAME_SOURCES CONFIGURE_DEPENDS '+json.dumps(generated.as_posix()+"/*.c")+')\n'
        text+='add_library(recovered_cpu STATIC ${GAME_SOURCES} '+json.dumps((support/"cpu/cpu.c").as_posix())+')\n'
        text+='target_include_directories(recovered_cpu PUBLIC '+json.dumps(generated.as_posix())+' '+json.dumps(support.as_posix())+')\n'
        (src/"CMakeLists.txt").write_text(text,encoding="utf-8");build_target="recovered_cpu";artifacts=[]
    else:
        runtime=settings.get("runtime",{});src=Path(runtime.get("source_dir", ""))
        if not runtime.get("source_dir") or not (src/"CMakeLists.txt").is_file():
            raise ValueError("Attach a CMake runtime project in Build settings. Recovered CPU code alone is not a playable Windows/web port.")
        runtime_args=runtime_cmake_options(runtime,target)
        src=src.resolve()
        if runtime.get("recovery_adapter") is not None and not runtime.get("recovery_overlay"):
            raise ValueError("A runtime adapter requires a generated-source overlay")
        if runtime.get("recovery_overlay"):
            template=src
            src=stage/"runtime-source"
            stage_runtime(project,template,runtime["recovery_overlay"],src,runtime.get("recovery_adapter"))
        build_target=runtime.get(target+"_target","");artifacts=runtime.get(target+"_artifacts",[])
        if not isinstance(artifacts,list) or not artifacts: raise ValueError("List the target's output files relative to its build directory before building")
        for path in artifacts: safe_member(path)
        if target=="web":
            emcmake=Path(find_tool("emcmake",settings))
            toolchain=emcmake.parent/"cmake/Modules/Platform/Emscripten.cmake"
            if not toolchain.is_file():raise ValueError("The configured emcmake path must belong to an installed, activated Emscripten SDK")
            toolchain_args=["-DCMAKE_TOOLCHAIN_FILE="+str(toolchain)]
    build_dir=stage/"output"
    cmake=find_tool("cmake",settings)
    run([cmake,"-S",str(src),"-B",str(build_dir),"-DCMAKE_BUILD_TYPE=Release"]+toolchain_args+runtime_args,stage,log)
    command=[cmake,"--build",str(build_dir),"--config","Release","--parallel","2"]
    if build_target: command += ["--target",build_target]
    run(command,stage,log)
    if target=="cpu":
        output=[p for p in build_dir.rglob("*") if p.is_file() and p.suffix in (".a",".lib")]
    else:
        output=[build_dir/p for p in artifacts]
        if any(not p.is_file() for p in output): raise RuntimeError("Build completed, but a declared output artifact is missing")
    return _record_compiled(project,report,stage,target,output)


def _build_switch(project,report,settings,stage,target,log):
    from .switch_arm64 import build as build_switch
    from .runtime import _regular_inside
    if target=="cpu" or target=="native" and os.name!="nt":
        raise ValueError("The Switch native target currently requires Windows. Use build-switch --target headless for Linux development checks.")
    recovery=report["recovery"];root=project.root
    prefix=safe_member(recovery["directory"])
    manifest=json.loads(_regular_inside(root,recovery["manifest"]).read_text(encoding="utf-8"))
    output=stage/"output";output.mkdir()
    for entry in manifest:
        relative=safe_member(entry["path"])
        if not relative.is_relative_to(prefix):
            raise ValueError("Switch recovery manifest points outside its recovered directory")
        path=_regular_inside(root,entry["path"])
        if path.stat().st_size!=entry["size"] or sha256(path)!=entry["sha256"]:
            raise ValueError("Switch generated files changed. Recover again, or use build-switch for an explicitly edited local port directory.")
        destination=output/str(relative.relative_to(prefix));destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,destination)
    tool="emcc" if target=="web" else "cc"
    compiler=(shutil.which("clang") if target=="native" and not settings.get("tools",{}).get("cc") else None) or find_tool(tool,settings)
    result=build_switch(output,"web" if target=="web" else "windows",compiler)
    log("Compiled static ARM64 game and libnx host subset. Gameplay validation is separate.")
    names=["index.html","player.js","build-id.js","game.js","game.wasm"] if target=="web" else [Path(result["output"]).name]
    return _record_compiled(project,report,stage,target,[output/name for name in names],backend="arm64-static-c",
                            runtime_scope=recovery["scope"])


def verify_build(project, build_id=None):
    """Verify local files against an existing build receipt, without running them."""
    builds=project.report().get("builds",[])
    record=next((item for item in reversed(builds)
                 if build_id is None or item["id"]==build_id),None)
    if record is None:
        raise ValueError("No matching build receipt. Build this project first.")
    identifier=record["id"]
    if not re.fullmatch(r"(native|web|cpu)-[a-f0-9]{10}",identifier):
        raise ValueError("Invalid build receipt identifier")
    prefix=safe_member(f"builds/{identifier}/output")
    artifacts=record["artifacts"]
    if not artifacts:
        raise ValueError("The build receipt lists no output files")
    for artifact in artifacts:
        relative=safe_member(artifact["path"])
        if relative==prefix or not relative.is_relative_to(prefix):
            raise ValueError("A build receipt points outside its own output directory")
        path=project.root
        for part in relative.parts:
            path=path/part
            if path.is_symlink():
                raise ValueError(f"Build output is linked instead of local: {relative}")
        if not path.is_file():
            raise ValueError(f"Build output is missing: {relative}")
        if path.stat().st_size!=artifact["size"] or sha256(path)!=artifact["sha256"]:
            raise ValueError(f"Build output changed since compilation: {relative}")
    return {"id":identifier,"target":record["target"],"state":"artifacts_verified",
            "artifact_count":len(artifacts),"gameplay_verified":False}


def export_assets(project, options, log):
    source,_=verify_source(project);report=project.report();assets=report["image"].get("assets",[])
    if report["image"]["format"]!="gamecube-disc": raise ValueError("Direct asset extraction currently requires an uncompressed GameCube disc; executable sections remain available in the code map")
    root=project.root/"assets"/uuid.uuid4().hex[:12];root.mkdir(parents=True);manifest=[]
    for entry in assets:
        rel=safe_member(entry["path"]);dest=root/str(rel);dest.parent.mkdir(parents=True,exist_ok=True)
        _copy_range(source,dest,entry["offset"],entry["size"])
        manifest.append({"path":entry["path"],"size":entry["size"],"sha256":sha256(dest)})
    write_json(root/"porttool-assets.json",manifest);log(f"Extracted {len(manifest)} files")
    return {"directory":str(root.relative_to(project.root)),"files":len(manifest)}


def _perform(project, action, options=None, log=lambda _:None):
    options=options or {}
    if action=="analyze":
        source,_=verify_source(project);old=project.report();fresh=analyze(source,old["name"],log=log)
        for key in ("recovery","builds","receipts"):fresh[key]=old.get(key,fresh[key])
        project.save(fresh);return {"analyzed":True,"project_id":fresh["id"]}
    if action=="recover":return recover(project,options,log)
    if action=="build":return build(project,options,log)
    if action=="assets":return export_assets(project,options,log)
    if action=="audit":
        report=project.report();r=report.get("recovery")
        if not r: raise ValueError("Recover source before auditing it")
        result=_audit(project.root/r["directory"])
        r["fallback_sites"]=result["fallback_sites"];r["c_files"]=result["c_files"]
        blocker=next((b for b in report["blockers"] if b["id"]=="cpu-lowering"),None)
        if blocker:
            blocker["status"]="open" if result["fallback_sites"] else "resolved"
            blocker["detail"]=f"Latest source audit found {result['fallback_sites']} generic CPU fallback sites. Native service hooks and runtime behavior still require validation."
        elif result["fallback_sites"]:
            report["blockers"].insert(0,{"id":"cpu-lowering","title":"Resolve generated CPU fallback sites","detail":f"Latest audit found {result['fallback_sites']} unresolved sites; no interpreter fallback is supplied.","status":"open","severity":"blocking"})
        project.save(report);return result
    raise ValueError("Unsupported local task kind")


def perform(project, action, options=None, log=lambda _:None):
    try:
        result=_perform(project,action,options,log)
        state={"kind":action,"state":"succeeded","created_at":datetime.now(timezone.utc).isoformat()}
        if action=="build":state["target"]=(options or {}).get("target","native")
    except Exception as error:
        report=project.report();state={"kind":action,"state":"failed","error":str(error),"created_at":datetime.now(timezone.utc).isoformat()}
        if action=="build":state["target"]=(options or {}).get("target","native")
        report["last_action"]=state;project.save(report)
        raise
    report=project.report();report["last_action"]=state;project.save(report)
    return result


def run_task(project, task, log=lambda _:None):
    report=project.report()
    if task.get("schema")!="porttool.task/1" or task.get("project_id")!=report["id"] or task.get("source_sha256")!=report["source"]["sha256"]:
        raise ValueError("This task does not match the project's ID and source checksum")
    kind=task.get("kind");params=task.get("parameters",{})
    if not isinstance(params,dict) or set(params)-{"target"}: raise ValueError("A downloaded task may select only a typed action and build target; local tool/runtime settings stay under local control")
    try:
        result=perform(project,kind,params,log);state="succeeded";error=None
    except Exception as exc:
        result=None;state="failed";error=str(exc)
    receipt={"task_id":task.get("id"),"source_sha256":report["source"]["sha256"],"kind":kind,"state":state,"result":result,"error":error,"created_at":datetime.now(timezone.utc).isoformat()}
    report=project.report();report.setdefault("receipts",[]).append(receipt);project.save(report)
    if error:raise RuntimeError(error)
    return receipt
