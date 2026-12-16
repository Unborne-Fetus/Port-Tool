"""Browser regression proof for the six pre-existing original homebrew demos.

Only original fixture sources are read. All generated games, screenshots and
browser profiles stay in explicitly chosen private scratch. Receipts are small
metadata records, with no blanket console compatibility claim.
"""
import argparse
import functools
import hashlib
import http.server
import json
from pathlib import Path
import shutil
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from test_sm83web import authored_chase
from test_arm7frame import authored_rom
from test_snes_static import movement_fixture
from sega8_fixture import controller_game
from porttool.sm83web import build_browser
from porttool.arm7frame import build_web
from porttool.snes_static import build_snes_static
from porttool.sega8 import build_sega8


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scratch',type=Path,required=True);parser.add_argument('--receipts',type=Path,required=True)
    parser.add_argument('--compiler',required=True);parser.add_argument('--chromium');args=parser.parse_args()
    scratch=args.scratch.resolve();receipts=args.receipts.resolve()
    if scratch.is_relative_to(ROOT) or ROOT.is_relative_to(scratch) or scratch.exists():raise ValueError('Choose a new private scratch directory outside the repository')
    scratch.mkdir(parents=True);receipts.mkdir(parents=True,exist_ok=True)
    handler=functools.partial(QuietHandler,directory=str(scratch));server=http.server.ThreadingHTTPServer(('127.0.0.1',0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{server.server_port}'
    browser_profile=scratch/'browser-profile'
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            context=pw.chromium.launch_persistent_context(str(browser_profile),executable_path=args.chromium,headless=True,args=['--no-sandbox'])
            for platform in ('gb','gbc','gba','snes','sms','game-gear'):
                directory=scratch/platform;directory.mkdir();source=directory/'authored.input';out=directory/'player'
                data=bytes(authored_chase(platform=='gbc') if platform in ('gb','gbc') else authored_rom() if platform=='gba' else movement_fixture() if platform=='snes' else controller_game(platform=='game-gear'))
                source.write_bytes(data)
                if platform in ('gb','gbc'):out.mkdir();build_browser(source,out/'index.html',args.compiler)
                elif platform=='gba':out.mkdir();build_web(source,out/'index.html')
                elif platform=='snes':build_snes_static(source,out)
                else:build_sega8(source,hashlib.sha256(data).hexdigest(),out,'web',args.compiler)
                page=context.new_page();errors=[];requests=[];page.on('pageerror',lambda error:errors.append(str(error)));page.on('request',lambda req:requests.append(req.url))
                page.add_init_script('''
window.__frames=[];window.__time=performance.now();window.__audioQueued=0;
window.requestAnimationFrame=fn=>{window.__frames.push(fn);return window.__frames.length;};
window.__advance=n=>{for(let i=0;i<n;i++){window.__time=Math.max(window.__time,performance.now())+18;const callbacks=window.__frames;window.__frames=[];for(const callback of callbacks)callback(window.__time);}};
if(window.AudioContext){const Base=window.AudioContext;window.AudioContext=class extends Base{createBufferSource(){const s=super.createBufferSource(),start=s.start.bind(s);s.start=(...args)=>{start(...args);window.__audioQueued++;};return s;}};}
''')
                page.goto(origin+'/'+platform+'/player/index.html')
                if platform in ('sms','game-gear'):page.wait_for_function('document.querySelector("button").disabled===false',polling=50);page.click('button')
                page.wait_for_function('__frames.length>0',polling=50)
                def advance(n=1):page.evaluate('__advance',n)
                def pixel(x,y):return page.evaluate('([x,y])=>Array.from(document.querySelector("canvas").getContext("2d").getImageData(x,y,1,1).data).slice(0,3)',[x,y])
                advance(3)
                if platform in ('gb','gbc'):
                    player=[0,255,0] if platform=='gbc' else [170]*3;assert pixel(72,64)==player
                    page.keyboard.down('ArrowRight');advance();page.keyboard.up('ArrowRight');assert pixel(120,64)==player and pixel(72,64)==[255]*3
                    page.keyboard.down('ArrowLeft');advance();page.keyboard.up('ArrowLeft');assert pixel(24,64)==player
                elif platform=='gba':
                    assert pixel(20,80)==[0,255,0] and pixel(34,80)==[255,0,0]
                    page.keyboard.down('ArrowRight');advance();page.keyboard.up('ArrowRight');assert pixel(21,80)==[0,255,0] and pixel(20,80)==[0,0,0]
                    page.keyboard.down('ArrowRight');advance(13);page.keyboard.up('ArrowRight');assert pixel(34,80)==[255,255,0]
                elif platform=='snes':
                    assert pixel(19,91)==[255]*3 and pixel(51,91)==[0,0,255]
                    page.keyboard.down('ArrowRight');advance();page.keyboard.up('ArrowRight');assert pixel(20,91)==[255]*3 and pixel(16,91)==[0,0,0]
                    page.keyboard.down('ArrowRight');advance(34);page.keyboard.up('ArrowRight');assert pixel(0,0)==[0,255,0]
                else:
                    dx=48 if platform=='game-gear' else 0;dy=24 if platform=='game-gear' else 0
                    assert pixel(80-dx,96-dy)==[255,0,0] and pixel(160-dx,96-dy)==[0,255,0]
                    page.keyboard.down('ArrowRight');advance(6);page.keyboard.up('ArrowRight');assert pixel(80-dx,96-dy)==[0,0,0]
                    page.keyboard.down('ArrowRight');advance(26);page.keyboard.up('ArrowRight');assert pixel(160-dx,96-dy)==[0,0,255]
                    assert page.evaluate('__audioQueued')>0
                assert not errors,errors;assert all(url.startswith(origin+'/') for url in requests)
                page.screenshot(path=str(directory/'private-screen.png'))
                receipt=dict(schema='porttool.console-proof/1',platform=platform,target='web',input_sha256=hashlib.sha256(data).hexdigest(),
                             input_provenance='Existing original authored fixture',analyzed=True,recovered=True,compiled=True,launched=True,gameplay_tested=True,
                             cpu_interpreter=False,general_console_compatibility=False,windows='Not verified by this browser check',
                             checks={'actual_canvas_rendered':True,'keyboard_changes_guest_behavior':True,'guest_goal_or_directional_tile_outcome':True,'no_external_requests':True},
                             audio='Guest PSG through real WebAudio queue' if platform in ('sms','game-gear') else 'Not provided by this demo',
                             saves='Not provided by this demo player',physical_audio_listened=False,
                             repro=['python scripts/verify_existing_players.py --compiler WASM_CLANG --scratch NEW_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY'])
                (receipts/f'web-{platform}.json').write_text(json.dumps(receipt,indent=2)+'\n');print(platform,'browser regression verified',flush=True);page.close()
            context.close()
    finally:server.shutdown();server.server_close();shutil.rmtree(browser_profile,ignore_errors=True)


if __name__=='__main__':main()
