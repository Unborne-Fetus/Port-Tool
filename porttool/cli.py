from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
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
from .genesis import recover_genesis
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
    p=commands.add_parser("verify-build");p.add_argument("project_id");p.add_argument("--build-id")
    p=commands.add_parser("stage-runtime");p.add_argument("project_id");p.add_argument("output",type=Path)
    p=commands.add_parser("configure");p.add_argument("project_id");p.add_argument("file",type=Path)
    p=commands.add_parser("run-task");p.add_argument("project_id");p.add_argument("task",type=Path)
    p=commands.add_parser("exchange-export");p.add_argument("project_id");p.add_argument("--issue",type=Path);p.add_argument("--message",default="");p.add_argument("--file",action="append",type=Path,default=[]);p.add_argument("--output",type=Path,required=True)
    p=commands.add_parser("review-import");p.add_argument("project_id");p.add_argument("packet",type=Path)
    p=commands.add_parser("reviews");p.add_argument("project_id")
    p=commands.add_parser("extract");p.add_argument("archive",type=Path);p.add_argument("member");p.add_argument("output",type=Path)
    p=commands.add_parser("recover-genesis");p.add_argument("input",type=Path);p.add_argument("output",type=Path);p.add_argument("--compiler",type=Path,required=True);p.add_argument("--profile",type=Path,required=True);p.add_argument("--sha256",required=True)
    p=commands.add_parser("normalize-snes-mirrors");p.add_argument("input",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("assemble-z80");p.add_argument("archive",type=Path);p.add_argument("layout",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("inspect-z80");p.add_argument("directory",type=Path);p.add_argument("cpu");p.add_argument("--entry",type=lambda value:int(value,0),action="append",required=True);p.add_argument("--index-halves",action="store_true");p.add_argument("--word-table",type=_word_table,action="append");p.add_argument("--halt-resume",type=lambda value:int(value,0),action="append")
    p=commands.add_parser("emit-z80-startup");p.add_argument("directory",type=Path);p.add_argument("cpu");p.add_argument("output",type=Path);p.add_argument("--entry",type=lambda value:int(value,0),action="append",required=True);p.add_argument("--index-halves",action="store_true");p.add_argument("--word-table",type=_word_table,action="append");p.add_argument("--halt-resume",type=lambda value:int(value,0),action="append")
    p=commands.add_parser("emit-z80-board");p.add_argument("directory",type=Path);p.add_argument("recipe",type=Path);p.add_argument("output",type=Path)
    p=commands.add_parser("inspect-switch");p.add_argument("input",type=Path);p.add_argument("--symbols",type=Path,required=True);p.add_argument("--entry",action="append",default=[])
    p=commands.add_parser("recompile-switch");p.add_argument("input",type=Path);p.add_argument("--symbols",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--entry",action="append",default=[])
    p=commands.add_parser("build-switch");p.add_argument("directory",type=Path);p.add_argument("--target",choices=["windows","headless","web"],default="windows");p.add_argument("--compiler")
    p=commands.add_parser("serve");p.add_argument("--port",type=int,default=0);p.add_argument("--no-open",action="store_true")
    args=parser.parse_args(argv);log=lambda line:print(line,file=sys.stderr,flush=True)
    try:
        if args.command=="capabilities":result=capabilities()
        elif args.command=="extract":result={"output":str(extract_member(args.archive,args.member,args.output))}
        elif args.command=="recover-genesis":result=recover_genesis(args.input,args.sha256,args.compiler,args.profile,args.output,log)
        elif args.command=="normalize-snes-mirrors":result=normalize_proven_mirrors(args.input,args.output)
        elif args.command=="assemble-z80":result=assemble_z80(args.archive,args.layout,args.output)
        elif args.command=="inspect-z80":result=inspect_z80(args.directory,args.cpu,args.entry,index_halves=args.index_halves,word_tables=args.word_table,halt_resumes=args.halt_resume)
        elif args.command=="emit-z80-board":result=emit_z80_board(args.directory,args.recipe,args.output)
        elif args.command=="emit-z80-startup":result=emit_z80(args.directory,args.cpu,args.entry,args.output,index_halves=args.index_halves,word_tables=args.word_table,halt_resumes=args.halt_resume)
        elif args.command=="inspect-switch":result=recover_switch(args.input,args.symbols,entries=args.entry)
        elif args.command=="recompile-switch":result=recover_switch(args.input,args.symbols,args.output,entries=args.entry)
        elif args.command=="build-switch":result=build_switch(args.directory,args.target,args.compiler)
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
    except (OSError,ValueError,RuntimeError) as error:
        print(f"Port Tool: {error}",file=sys.stderr);return 1
