"""Package unchanged homebrew as unsigned plaintext NSP/XCI, recover and play.

This verifies the package-to-static-player path, not retail decryption, Nintendo
signature validity, installation, Horizon, NVN or multi-module compatibility.
Only explicitly allowed metadata is written to the public receipt directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from porttool.switch_nso import pack_nso
from porttool.switch_arm64 import recover,build
from switch_package_fixture import package
from verify_switch_homebrew import SNAKE,BLOCKS,clone_source,compile_switch,snake_gameplay,blocks_gameplay,windows_keyboard,save_gameplay
from switch_sdk import fetch


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--title',choices=['snake','2048'],required=True)
    parser.add_argument('--kind',choices=['nsp','xci'],required=True)
    parser.add_argument('--target',choices=['windows','headless','web'],required=True)
    parser.add_argument('--scratch',type=Path,required=True);parser.add_argument('--receipt',type=Path,required=True)
    parser.add_argument('--sdk',type=Path);parser.add_argument('--symbols',type=Path)
    parser.add_argument('--compiler');parser.add_argument('--browser')
    parser.add_argument('--encrypted',action='store_true',help='Use fresh test-only keys and an explicitly fetched Windows extractor')
    args=parser.parse_args();scratch=args.scratch.resolve()
    if scratch.is_relative_to(ROOT) or ROOT.is_relative_to(scratch) or args.receipt.resolve().is_relative_to(scratch):
        raise ValueError('Keep private game scratch outside the checkout and separate from metadata receipts')
    scratch.mkdir(parents=True,exist_ok=True);recipe=SNAKE if args.title=='snake' else BLOCKS
    if args.symbols:elf=args.symbols
    else:
        source=scratch/'upstream';clone_source(recipe,source);sdk=fetch(args.sdk or scratch.parent/'sdk')
        _,elf=compile_switch(source,sdk,scratch/'input')
    module=pack_nso(elf,scratch/'main.nso',compressed=True)
    keyset=scratch/'ephemeral-test.keys' if args.encrypted else None
    tool=None
    if args.encrypted:
        if os.name!='nt':raise ValueError('The hermetic encrypted test currently requires Windows')
        from fetch_test_hactool import fetch as fetch_hactool
        tool=fetch_hactool(scratch/'test-extractor')
    distribution=scratch/('private.'+args.kind);distribution.write_bytes(package(module.read_bytes(),args.kind,keyset=keyset))
    port=scratch/'port';recovery=recover(distribution,elf,port,nca_tool=tool,keyset=keyset)
    # Headless development checks run before web. A Windows target exercises
    # real EXEs and the existing keyboard/GDI checker.
    native='windows' if args.target=='windows' else 'headless'
    build(port,native,'clang' if os.name=='nt' else 'cc')
    checks,summary=snake_gameplay(port) if args.title=='snake' else blocks_gameplay(port)
    saves=save_gameplay(port) if args.title=='snake' else {'save_kind':'Original 68-byte game save, including process restart'}
    keyboard=windows_keyboard(port) if args.target=='windows' else {}
    browser_checks=None
    if args.target=='web':
        build(port,'web',args.compiler or 'emcc')
        local=scratch/'web-proof.local.json'
        command=[sys.executable,str(ROOT/'scripts/verify_switch_web.py'),str(port),'--title',args.title,
                 '--profile',str(scratch/'browser-profile'),'--receipt',str(local)]
        if args.browser:command+=['--browser',args.browser]
        subprocess.run(command,check=True,stdout=subprocess.DEVNULL)
        browser_checks=json.loads(local.read_text())
        # Keep only the browser verifier's boolean check results. Input paths,
        # screenshots, browser profiles and the original receipt stay local.
        browser_checks={key:value for key,value in browser_checks.items() if key in ('checks','gameplay_tested','target','cpu_interpreter')}
    receipt=dict(schema='porttool.switch-package-proof/1',title=args.title,kind=args.kind,target=args.target,
                 input_sha256=recovery['input_sha256'],module_sha256=recovery['module_sha256'],symbols_sha256=recovery['symbols_sha256'],
                 upstream=recipe if not args.symbols else None,input_source_pin_verified=not bool(args.symbols),
                 package_fixture=True,package_signatures_authenticated=False,encrypted_content_tested=args.encrypted,
                 encryption_keys='Fresh ephemeral test keys only' if args.encrypted else 'No keys used',
                 analyzed=True,recovered=True,compiled=True,launched=True,gameplay_tested=True,cpu_interpreter=False,
                 general_switch_compatibility=False,checks=checks,saves=saves,keyboard=keyboard,browser=browser_checks,
                 limitation='Unsigned plaintext container generated locally from unchanged homebrew. Headless is a development check. No retail title, decryption or GPU/OS compatibility claim.')
    args.receipt.parent.mkdir(parents=True,exist_ok=True);args.receipt.write_text(json.dumps(receipt,indent=2)+'\n')
    print(args.title,args.kind,args.target,'gameplay checks passed',flush=True)


if __name__=='__main__':main()
