"""Original ARM64 PCM ABI probe. This is never reported as game gameplay."""
from __future__ import annotations
import argparse
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from porttool.switch_arm64 import recover,build
from switch_sdk import fetch
from verify_switch_homebrew import compile_switch


def expected_checksum():
    pcm=b''.join(struct.pack('<h',8192 if n&32 else -8192) for n in range(2048))
    h=2166136261
    for byte in pcm:h=((h^byte)*16777619)&0xffffffff
    return h


def web_run(port,browser):
    from playwright.sync_api import sync_playwright
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self,*unused):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(port)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            options=dict(headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
            browser=browser or shutil.which('chromium') or shutil.which('google-chrome')
            if browser:options['executable_path']=browser
            session=p.chromium.launch(**options);page=session.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/');page.click('#start')
            page.wait_for_function("window.portToolPlayer.module && document.querySelector('#status').textContent.startsWith('Game exited')",timeout=15000)
            result=page.evaluate("JSON.parse(window.portToolPlayer.module.ccall('a64_web_diagnostics','string',[],[]))")
            session.close();return result
    finally:server.shutdown()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scratch',type=Path,required=True)
    parser.add_argument('--sdk',type=Path)
    parser.add_argument('--nro',type=Path)
    parser.add_argument('--symbols',type=Path)
    parser.add_argument('--target',choices=['windows','web','headless'],required=True)
    parser.add_argument('--receipt',type=Path,required=True)
    parser.add_argument('--browser')
    args=parser.parse_args();scratch=args.scratch.resolve();scratch.mkdir(parents=True,exist_ok=True)
    if args.nro and args.symbols:nro,elf=args.nro,args.symbols
    else:
        sdk=fetch(args.sdk or scratch/'sdk');source=scratch/'probe';(source/'source').mkdir(parents=True,exist_ok=True)
        shutil.copyfile(Path(__file__).resolve().parents[1]/'tests/switch_pcm.s',source/'source/main.s')
        nro,elf=compile_switch(source,sdk,scratch/'input')
    port=scratch/'port';recovery=recover(nro,elf,port)
    compiler='emcc' if args.target=='web' else ('clang' if os.name=='nt' else 'cc')
    build(port,args.target,compiler)
    if args.target=='web':result=web_run(port,args.browser)
    else:
        process=subprocess.run([str(port/('game.exe' if args.target=='windows' else 'game')),'--frames','1','--fast','--data-dir',str(scratch/'local-data')],check=True,capture_output=True,text=True,timeout=20)
        result=json.loads(process.stdout.strip().splitlines()[-1]);result['failed']=result['status']=='failed'
    checks=dict(recovered_arm64_generates_expected_pcm=result['audio_checksum']==expected_checksum(),
                pcm_reaches_host_adapter=result['audio_calls']==1 and result['audio_buffers']==1,
                guest_buffer_release_round_trip=not result['failed'])
    if result['audio_device']:checks['endpoint_accepts_pcm']=result['audio_bytes']==4096
    if not all(checks.values()):raise AssertionError(checks)
    receipt=dict(schema='porttool.switch-pcm-proof/1',target=args.target,synthetic_probe=True,
                 analyzed=True,recovered=True,compiled=True,launched=True,gameplay_tested=False,
                 cpu_interpreter=False,input_sha256=recovery['input_sha256'],checks=checks,
                 endpoint_available=result['audio_device'],endpoint_bytes=result['audio_bytes'],
                 physical_listening_tested=False,
                 limitation='Adapter probe only. Neither proof game uses sound; physical playback is not verified.')
    args.receipt.parent.mkdir(parents=True,exist_ok=True);args.receipt.write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))


if __name__=='__main__':main()
