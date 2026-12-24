from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import subprocess
from .analysis import capabilities
from .projects import Workspace
from .operations import perform, run_task, verify_build
from .formats import extract_member
from .runtime import stage_runtime
from .arcade import assemble_z80
from .z80 import inspect_z80
from .z80c import emit_z80
from .z80board import emit_z80_board
from .snes import normalize_proven_mirrors
from .neogeo import inspect_fixed_program
from .genesis import recover_genesis
from .segacd import inspect_segacd, extract_segacd
from .sega8 import build_sega8
from .switch_arm64 import recover as recover_switch, build as build_switch


def _word_table(value):
    try:
        address, count = value.split(":")
        return int(address,0),int(count,0)
    except ValueError:
        raise argparse.ArgumentTypeError("expected address:count, for example 0x96:32") from None


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    parser=argparse.ArgumentParser(description="Port Tool — game-independent recovery, build and ChatGPT handoff")
    parser.add_argument("--workspace",type=Path,help="Local project workspace")
    commands=parser.add_subparsers(dest="command")
    p=commands.add_parser("analyze");p.add_argument("input",type=Path);p.add_argument("--name")
    commands.add_parser("list");commands.add_parser("capabilities")
    for name in ("recover","audit","assets","report"):
        p=commands.add_parser(name);p.add_argument("project_id")
    p=commands.add_parser("handoff");p.add_argument("project_id");p.add_argument("--issue",type=Path);p.add_argument("--output",type=Path)
    p=commands.add_parser("build");p.add_argument("project_id");p.add_argument("--target",choices=["native","web","cpu"],default="native")
    p=commands.add_parser("import-web-port",help="Attach a separately built, source-linked local browser port");p.add_argument("project_id");p.add_argument("directory",type=Path)
    p=commands.add_parser("preview-web-port",help="Serve a verified imported browser port on loopback only");p.add_argument("project_id");p.add_argument("--build-id",required=True);p.add_argument("--port",type=int,default=0)
    p=commands.add_parser("verify-build");p.add_argument("project_id");p.add_argument("--build-id")
    p=commands.add_parser("stage-runtime");p.add_argument("project_id");p.add_argument("output",type=Path)
    p=commands.add_parser("configure");p.add_argument("project_id");p.add_argument("file",type=Path)
    p=commands.add_parser("run-task");p.add_argument("project_id");p.add_argument("task",type=Path)
    p=commands.add_parser("exchange-export");p.add_argument("project_id");p.add_argument("--issue",type=Path);p.add_argument("--message",default="");p.add_argument("--file",action="append",type=Path,default=[]);p.add_argument("--output",type=Path,required=True)
    p=commands.add_parser("review-import");p.add_argument("project_id");p.add_argument("packet",type=Path)
    p=commands.add_parser("reviews");p.add_argument("project_id")
    p=commands.add_parser("extract");p.add_argument("archive",type=Path);p.add_argument("member");p.add_argument("output",type=Path)
    p=commands.add_parser("segacd-boot");p.add_argument("input",type=Path);p.add_argument("--layout",choices=["auto","cue","iso2048","raw2352"],default="auto")
    p.add_argument("--output",type=Path);p.add_argument("--sha256")
    p=commands.add_parser("recover-genesis");p.add_argument("input",type=Path);p.add_argument("output",type=Path);p.add_argument("--compiler",type=Path,required=True);p.add_argument("--profile",type=Path,required=True);p.add_argument("--sha256",required=True)
    p=commands.add_parser("inspect-neogeo-program");p.add_argument("archive",type=Path);p.add_argument("recipe",type=Path)
    p=commands.add_parser("build-sega8");p.add_argument("input",type=Path);p.add_argument("output",type=Path);p.add_argument("--sha256",required=True);p.add_argument("--compiler",required=True);p.add_argument("--target",choices=["native","web"],default="web")
    p.add_argument("--entry",action="append",type=lambda v:int(v,0));p.add_argument("--halt-resume",action="append",type=lambda v:int(v,0));p.add_argument("--sdl-include",type=Path);p.add_argument("--sdl-library",type=Path);p.add_argument("--sdl-runtime",type=Path)
    p=commands.add_parser("normalize-snes-mirrors");p.add_argument("input",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("assemble-z80");p.add_argument("archive",type=Path);p.add_argument("layout",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("inspect-z80");p.add_argument("directory",type=Path);p.add_argument("cpu");p.add_argument("--entry",type=lambda value:int(value,0),action="append",required=True);p.add_argument("--index-halves",action="store_true");p.add_argument("--word-table",type=_word_table,action="append");p.add_argument("--halt-resume",type=lambda value:int(value,0),action="append")
    p=commands.add_parser("emit-z80-startup");p.add_argument("directory",type=Path);p.add_argument("cpu");p.add_argument("output",type=Path);p.add_argument("--entry",type=lambda value:int(value,0),action="append",required=True);p.add_argument("--index-halves",action="store_true");p.add_argument("--word-table",type=_word_table,action="append");p.add_argument("--halt-resume",type=lambda value:int(value,0),action="append")
    p=commands.add_parser("emit-z80-board");p.add_argument("directory",type=Path);p.add_argument("recipe",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("inspect-switch");p.add_argument("input",type=Path);p.add_argument("--symbols",type=Path,required=True);p.add_argument("--entry",action="append",default=[])
    p=commands.add_parser("recompile-switch");p.add_argument("input",type=Path);p.add_argument("--symbols",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--entry",action="append",default=[])
    for command in ('inspect-switch','recompile-switch'):
        parser_for_command=commands.choices[command]
        parser_for_command.add_argument('--program',help='Select an exact package Program member when ambiguous')
        parser_for_command.add_argument('--nca-tool',type=Path,help='Existing local hactool-compatible executable')
        parser_for_command.add_argument('--keyset',type=Path,help='Local keyset file, never exported or printed')
        parser_for_command.add_argument('--romfs',type=Path,help='Standalone NRO/NSO read-only asset image')
    p=commands.add_parser('port-switch',help='Recover and build a supported local NRO/NSO/NSP/XCI program')
    p.add_argument('input',type=Path);p.add_argument('output',type=Path);p.add_argument('--symbols',type=Path,required=True)
    p.add_argument('--target',choices=['windows','headless','web'],default='windows');p.add_argument('--compiler')
    p.add_argument('--entry',action='append',default=[]);p.add_argument('--program');p.add_argument('--nca-tool',type=Path);p.add_argument('--keyset',type=Path);p.add_argument('--romfs',type=Path)
    p=commands.add_parser('list-switch',help='List local NSP/XCI member names and sizes for program selection')
    p.add_argument('input',type=Path)
    p=commands.add_parser("build-switch");p.add_argument("directory",type=Path);p.add_argument("--target",choices=["windows","headless","web"],default="windows");p.add_argument("--compiler")
    p=commands.add_parser("port-gb",help="Statically port a local 32 KiB DMG cartridge")
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--target",choices=["windows","web","headless","library"],default="windows")
    p.add_argument("--profile",type=Path,help="Override optional hash-bound code roots")
    p.add_argument("--compiler")
    p=commands.add_parser('console-status',help='Show implemented operations and remaining work for major consoles through 2013')
    p.add_argument('--through',type=int,choices=[2006,2013],default=2013)
    p=commands.add_parser('inspect-console',help='Validate a local input for an explicitly selected console')
    p.add_argument('input',type=Path);p.add_argument('--platform',required=True);p.add_argument('--profile',type=Path)
    p=commands.add_parser('port-console',help='Build a reviewed fixed Atari or BIOS-free ColecoVision cartridge')
    p.add_argument('input',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--profile',type=Path,required=True);p.add_argument('--sha256',required=True)
    p.add_argument('--target',choices=['windows','web','headless','library'],default='windows');p.add_argument('--compiler')
    p=commands.add_parser("recompile-homebrew");p.add_argument("input",type=Path);p.add_argument("output",type=Path);p.add_argument("--sha256",required=True);p.add_argument("--profile",type=Path,required=True)
    p=commands.add_parser("build-homebrew");p.add_argument("directory",type=Path);p.add_argument("--target",choices=["windows","headless","web","library"],default="windows");p.add_argument("--compiler")
    for name in ("recover-gb-startup", "recover-ps1-leaf", "build-snes-bootstrap", "build-gba-mode3", "recover-ps1-frame"):
        p=commands.add_parser(name);p.add_argument("input",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("build-gb-web");p.add_argument("input",type=Path);p.add_argument("output",type=Path);p.add_argument("--compiler",default="zig")
    for name in ("recover-psp-entry", "recover-ps2-entry", "recover-sh2-leaf"):
        p=commands.add_parser(name);p.add_argument("input",type=Path);p.add_argument("output",type=Path)
        if name=="recover-sh2-leaf":p.add_argument("--entry",type=lambda v:int(v,0),required=True)
    p=commands.add_parser("inspect-dreamcast-elf");p.add_argument("input",type=Path);p.add_argument("--output",type=Path)
    p=commands.add_parser("diagnose-gba-startup");p.add_argument("input",type=Path);p.add_argument("--grant-rom-read",type=_word_table,action="append",default=[]);p.add_argument("--node",default="node")
    p=commands.add_parser("build-pce-static");p.add_argument("input",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--sdk",type=Path,required=True);p.add_argument("--seeds",type=Path,required=True);p.add_argument("--sha256",required=True);p.add_argument("--rom-range",type=_word_table,action="append",required=True);p.add_argument("--steps",type=int,default=100);p.add_argument("--python")
    p=commands.add_parser("serve");p.add_argument("--port",type=int,default=0);p.add_argument("--no-open",action="store_true")
    args=parser.parse_args(argv);log=lambda line:print(line,file=sys.stderr,flush=True)
    try:
        if args.command=="capabilities":result=capabilities()
        elif args.command=='console-status':
            from .consoles2013 import coverage as console_coverage
            result=dict(schema='porttool.console-status/1',cutoff_year=args.through,xbox_excluded=True,
                        all_requested_complete=False,platforms=console_coverage(args.through))
        elif args.command=='inspect-console':
            from .consoles2013 import inspect_console
            profile=json.loads(args.profile.read_text(encoding='utf-8')) if args.profile else None
            result=inspect_console(args.input,args.platform,profile)
        elif args.command=='port-console':
            from .pre2007 import PLAYERS,coverage as console_coverage
            from .homebrew import recover,build
            profile=json.loads(args.profile.read_text(encoding='utf-8'))
            if not isinstance(profile,dict) or profile.get('platform') not in PLAYERS:
                rows={row['id']:row for row in console_coverage()}
                raise ValueError(rows.get(profile.get('platform') if isinstance(profile,dict) else None,{}).get('evidence','Select an implemented Atari or ColecoVision cartridge backend'))
            recovery=recover(args.input,args.output,args.sha256,profile)
            result=dict(recovery=recovery,build=build(args.output,args.target,args.compiler))
        elif args.command=="extract":result={"output":str(extract_member(args.archive,args.member,args.output))}
        elif args.command=="segacd-boot":
            if (args.output is None)!=(args.sha256 is None):
                raise ValueError("Extraction requires both --output and the reviewed --sha256")
            result=inspect_segacd(args.input,args.layout) if args.output is None else extract_segacd(args.input,args.output,args.sha256,args.layout)
        elif args.command=="recover-genesis":result=recover_genesis(args.input,args.sha256,args.compiler,args.profile,args.output,log)
        elif args.command=="inspect-neogeo-program":result=inspect_fixed_program(args.archive,args.recipe)
        elif args.command=="build-sega8":result=build_sega8(args.input,args.sha256,args.output,args.target,args.compiler,entries=args.entry or [0],halt_resumes=args.halt_resume or [],sdl_include=args.sdl_include,sdl_library=args.sdl_library,sdl_runtime=args.sdl_runtime,log=log)
        elif args.command=="normalize-snes-mirrors":result=normalize_proven_mirrors(args.input,args.output)
        elif args.command=="assemble-z80":result=assemble_z80(args.archive,args.layout,args.output)
        elif args.command=="inspect-z80":result=inspect_z80(args.directory,args.cpu,args.entry,index_halves=args.index_halves,word_tables=args.word_table,halt_resumes=args.halt_resume)
        elif args.command=="emit-z80-board":result=emit_z80_board(args.directory,args.recipe,args.output)
        elif args.command=="emit-z80-startup":result=emit_z80(args.directory,args.cpu,args.entry,args.output,index_halves=args.index_halves,word_tables=args.word_table,halt_resumes=args.halt_resume)
        elif args.command=="inspect-switch":result=recover_switch(args.input,args.symbols,entries=args.entry,romfs=args.romfs,program=args.program,nca_tool=args.nca_tool,keyset=args.keyset)
        elif args.command=="recompile-switch":result=recover_switch(args.input,args.symbols,args.output,entries=args.entry,romfs=args.romfs,program=args.program,nca_tool=args.nca_tool,keyset=args.keyset)
        elif args.command=='port-switch':
            recovery=recover_switch(args.input,args.symbols,args.output,entries=args.entry,romfs=args.romfs,program=args.program,nca_tool=args.nca_tool,keyset=args.keyset)
            result=dict(recovery=recovery,build=build_switch(args.output,args.target,args.compiler))
        elif args.command=='list-switch':
            from .switch_package import inventory
            result=inventory(args.input)
        elif args.command=="build-switch":result=build_switch(args.directory,args.target,args.compiler)
        elif args.command=="port-gb":
            from .gb_static import local_recipe
            from .homebrew import recover,build
            profile=json.loads(args.profile.read_text(encoding='utf-8')) if args.profile else None
            recipe=local_recipe(args.input,profile)
            recovery=recover(args.input,args.output,recipe['sha256'],recipe['profile'])
            result=dict(recovery=recovery,build=build(args.output,args.target,args.compiler))
        elif args.command=="recompile-homebrew":
            from .homebrew import recover
            result=recover(args.input,args.output,args.sha256,json.loads(args.profile.read_text(encoding='utf-8')))
        elif args.command=="build-homebrew":
            from .homebrew import build
            result=build(args.directory,args.target,args.compiler)
        elif args.command=="recover-gb-startup":
            from .sm83static import emit_startup
            with args.input.open("rb") as f:
                source,result=emit_startup(f.read(32769))
            with args.output.open("x",encoding="utf-8",newline="\n") as f:
                f.write(source)
        elif args.command in ("recover-ps1-leaf","recover-ps1-frame"):
            from .sony_retro import recover_ps1_leaf_c
            from .ps1_frame import recover_ps1_frame_c
            from hashlib import sha256
            with args.input.open("rb") as f:
                data=f.read(8 * 1024 * 1024 + 1)
            if len(data)>8 * 1024 * 1024:
                raise ValueError("PS1 leaf proof accepts images up to 8 MiB")
            frame=args.command=="recover-ps1-frame"
            source=(recover_ps1_frame_c if frame else recover_ps1_leaf_c)(data)
            with args.output.open("x",encoding="utf-8",newline="\n") as f:
                f.write(source)
            result={"source_sha256":sha256(data).hexdigest(),"scope":"bounded PS1 MMIO callback" if frame else "bounded PS1 arithmetic leaf","gameplay_verified":False}
        elif args.command=="build-gb-web":
            from .sm83web import build_browser
            result=build_browser(args.input,args.output,args.compiler)
        elif args.command=="build-gba-mode3":
            from .arm7frame import build_web
            result=build_web(args.input,args.output)
        elif args.command=="build-snes-bootstrap":
            from .snes_static import build_snes_static
            result=build_snes_static(args.input,args.output)
        elif args.command in ("recover-psp-entry","recover-ps2-entry"):
            from .psp_fixed import recover_psp_fixed_entry_c
            from .ps2_r5900 import recover_r5900_entry_c
            from hashlib import sha256
            with args.input.open("rb") as f:
                data=f.read(8 * 1024 * 1024 + 1)
            if len(data)>8 * 1024 * 1024:
                raise ValueError("Sony fixed-entry recovery is bounded to 8 MiB")
            psp=args.command=="recover-psp-entry"
            source=(recover_psp_fixed_entry_c if psp else recover_r5900_entry_c)(data)
            with args.output.open("x",encoding="utf-8",newline="\n") as f:
                f.write(source)
            result={"source_sha256":sha256(data).hexdigest(),"scope":"bounded fixed Allegrex ELF entry" if psp else "bounded fixed R5900 ELF entry","gameplay_verified":False}
        elif args.command=="recover-sh2-leaf":
            from .sh2 import MAX_IMAGE, emit_leaf
            with args.input.open("rb") as f:
                data=f.read(MAX_IMAGE+1)
            source,result=emit_leaf(data,args.entry)
            with args.output.open("x",encoding="utf-8",newline="\n") as f:
                f.write(source)
        elif args.command=="inspect-dreamcast-elf":
            from .dreamcast import MAX_ELF, load_elf, recover_elf_leaf
            with args.input.open("rb") as f:
                data=f.read(MAX_ELF+1)
            if args.output:
                source,result=recover_elf_leaf(data)
                with args.output.open("x",encoding="utf-8",newline="\n") as f:
                    f.write(source)
            else:
                _,_,result=load_elf(data)
        elif args.command=="diagnose-gba-startup":
            from .arm7frame import diagnose_startup
            result=diagnose_startup(args.input,args.grant_rom_read,args.node)
        elif args.command=="build-pce-static":
            from .pce_static import build_pce_static
            result=build_pce_static(args.input,args.sha256,args.seeds,args.sdk,args.out,args.rom_range,steps=args.steps,python=args.python)
        else:
            workspace=Workspace(args.workspace)
            if args.command in (None,"serve"):
                from .server import serve
                serve(workspace,getattr(args,"port",0),not getattr(args,"no_open",False));return 0
            if args.command=="analyze":result=workspace.create(args.input,args.name,log).report()
            elif args.command=="list":result=workspace.list()
            else:
                project=workspace.get(args.project_id)
                if args.command=="configure":
                    project.configure(json.loads(args.file.read_text(encoding="utf-8")));result={"configured":True}
                elif args.command=="report":result=project.report()
                elif args.command=="verify-build":result=verify_build(project,args.build_id)
                elif args.command=="import-web-port":
                    from .web_port import import_web_port
                    result=import_web_port(project,args.directory)
                elif args.command=="preview-web-port":
                    from .web_port import preview_server
                    with preview_server(project,args.build_id,args.port) as server:
                        print(f"http://127.0.0.1:{server.server_port}/",flush=True)
                        try:server.serve_forever()
                        except KeyboardInterrupt:pass
                    return 0
                elif args.command=="stage-runtime":
                    runtime=project.settings().get("runtime",{})
                    if not runtime.get("source_dir"):
                        raise ValueError("Configure a trusted runtime.source_dir first")
                    result=stage_runtime(project,Path(runtime["source_dir"]),runtime.get("recovery_overlay"),args.output,runtime.get("recovery_adapter"))
                elif args.command=="handoff":
                    from .handoff import packet
                    result=packet(project,json.loads(args.issue.read_text(encoding="utf-8")) if args.issue else None)
                    if args.output:
                        from .projects import write_json
                        write_json(args.output,result);result={"handoff":str(args.output.resolve())}
                elif args.command=="run-task":result=run_task(project,json.loads(args.task.read_text(encoding="utf-8")),log)
                elif args.command=="exchange-export":
                    from .exchange import make_outgoing,read_file
                    from .projects import write_json
                    result=make_outgoing(project,json.loads(args.issue.read_text(encoding="utf-8")) if args.issue else None,[{"author":"user","text":args.message}] if args.message else [],[read_file(f) for f in args.file]);write_json(args.output,result);result={"exchange":str(args.output.resolve())}
                elif args.command=="review-import":
                    from .exchange import import_review
                    if args.packet.stat().st_size>5*1024*1024:raise ValueError("Return packet exceeds 5 MiB")
                    result=import_review(project,json.loads(args.packet.read_text(encoding="utf-8")))
                elif args.command=="reviews":
                    from .exchange import reviews
                    result=reviews(project)
                else:result=perform(project,args.command,{"target":getattr(args,"target","native")},log)
        print(json.dumps(result,indent=2,ensure_ascii=False));return 0
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        print(f"Port Tool: {error}",file=sys.stderr);return 1
