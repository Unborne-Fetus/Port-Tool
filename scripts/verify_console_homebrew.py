"""Opt-in Windows/web proofs; retain only bounded metadata outside scratch.

Original test source is in tests/portable_fixture.py. Generated inputs, ports,
private traces, browser storage and saves must never be uploaded as artifacts.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from portable_fixture import homebrew_fixture
from porttool.homebrew import recover,build

PLATFORMS=('nds','genesis','sega-cd','sega-32x','saturn','dreamcast','ps1','ps2','psp','pce','neogeo')
AUDIO={'nds','genesis','sega-cd','sega-32x','psp','pce'}


def until(predicate,timeout=10):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        result=predicate()
        if result:return result
        time.sleep(.025)
    raise AssertionError('Timed out waiting for gameplay verification')


def windows(port,platform,scratch):
    from ctypes import wintypes as w
    user=ctypes.WinDLL('user32',use_last_error=True);gdi=ctypes.WinDLL('gdi32',use_last_error=True)
    user.FindWindowW.argtypes=[w.LPCWSTR,w.LPCWSTR];user.FindWindowW.restype=w.HWND
    user.PostMessageW.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
    user.GetClientRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)]
    user.GetDC.argtypes=[w.HWND];user.GetDC.restype=w.HDC
    user.ReleaseDC.argtypes=[w.HWND,w.HDC]
    gdi.GetPixel.argtypes=[w.HDC,ctypes.c_int,ctypes.c_int];gdi.GetPixel.restype=w.DWORD
    trace=scratch/'window.jsonl';state=scratch/'local.ptstate'
    process=subprocess.Popen([str(port/'game.exe'),'--frames','500','--trace',str(trace),'--state',str(state)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def rows():
        if not trace.exists():return []
        result=[]
        for line in trace.read_text().splitlines():
            try:result.append(json.loads(line))
            except json.JSONDecodeError:pass
        return result
    def press(window,key,duration=.07):
        user.PostMessageW(window,0x100,key,0);time.sleep(duration);user.PostMessageW(window,0x101,key,0)
    def stable():
        data=rows()
        return data[-1]['hash'] if len(data)>4 and len({r['hash'] for r in data[-4:]})==1 else None
    try:
        window=until(lambda:user.FindWindowW('PortToolHomebrew',None) if len(rows())>=5 else None)
        initial=until(stable)
        press(window,0x27)
        until(lambda:stable() if stable() is not None and stable()!=initial else None)
        rect=w.RECT();assert user.GetClientRect(window,ctypes.byref(rect))
        width=480 if platform=='psp' else 256 if platform in ('nds','pce') else 320
        height=384 if platform=='nds' else 272 if platform=='psp' else 240 if platform in ('ps1','ps2','dreamcast') else 224
        dc=user.GetDC(window)
        colors=[gdi.GetPixel(dc,int((x+.5)*rect.right/width),int(99.5*rect.bottom/height))&0xffffff for x in range(16,73)]
        user.ReleaseDC(window,dc)
        assert any(c in (0x00ff00,0x00ffff) for c in colors),'GDI client did not show the guest player'
        saved=until(stable);press(window,0x74,.025);until(lambda:state.exists())  # F5
        press(window,0x27)
        if until(stable)==saved:  # A tile demo can already be at the right bound.
            press(window,0x25)
        until(lambda:stable() if stable() is not None and stable()!=saved else None)
        press(window,0x78,.025)  # F9
        until(lambda:stable()==saved)
        touch=False
        if platform=='nds':
            x=int(120.5*rect.right/256);y=int((192+40.5)*rect.bottom/384);lp=x|(y<<16)
            user.PostMessageW(window,0x201,1,lp);time.sleep(.09);user.PostMessageW(window,0x202,0,lp);time.sleep(.06)
            touched=[r for r in rows() if r['touch_down'] and r['touch_pixel']==0xffffff];assert touched,'ARM7 touch did not change the guest bitmap'
            point=touched[-1];px=int((point['touch_x']+.5)*rect.right/256);py=int((192+point['touch_y']+.5)*rect.bottom/384)
            dc=user.GetDC(window);touch=any((gdi.GetPixel(dc,px+dx,py+dy)&0xffffff)==0xffffff for dx in range(-2,3) for dy in range(-2,3));user.ReleaseDC(window,dc);assert touch,'Guest touch point not found near its scaled GDI position'
        user.PostMessageW(window,0x10,0,0)
        stdout,stderr=process.communicate(timeout=15)
        if process.returncode:raise AssertionError(stderr)
        summary=json.loads(stdout.strip().splitlines()[-1]);assert summary['ok'] and summary['presented']>5 and summary['keyboard_events']>=2
        assert summary['file_saves']==summary['file_loads']==1
        data=rows()
        if platform in AUDIO:assert any(r['audio_samples'] and r['audio_hash']!=2166136261 for r in data)
        return dict(native_exe_launched=True,keyboard_changes_guest_gameplay=True,gdi_client_contains_guest_pixels=True,
                    file_snapshot_restores_frame=True,ds_touch=touch if platform=='nds' else 'not applicable',
                    pcm_produced=platform in AUDIO,audio_device_opened=summary['audio_available'],audio_buffers_queued=summary['audio_queued'],
                    physical_audio_listened=False)
    finally:
        if process.poll() is None:process.kill();process.communicate()
        state.unlink(missing_ok=True)


def browser(port,platform,scratch,chromium,url=None):
    from playwright.sync_api import sync_playwright
    profile=scratch/'browser-profile';profile.mkdir()
    try:
        with sync_playwright() as pw:
            context=pw.chromium.launch_persistent_context(str(profile),executable_path=chromium,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=context.new_page();errors=[];requests=[];page.on('pageerror',lambda error:errors.append(str(error)));page.on('request',lambda req:requests.append(req.url))
            def start():
                page.click('#start');page.wait_for_function('window.portToolPlayer?.running||/^(Could not start|Game stopped):/.test(document.querySelector("#status").textContent)',polling=50)
                assert page.evaluate('portToolPlayer.running'),page.locator('#status').inner_text()
                page.evaluate('portToolPlayer.pause()');page.evaluate('portToolPlayer.step()')
            def pixel(x,y):return page.evaluate('([x,y])=>Array.from(document.querySelector("canvas").getContext("2d").getImageData(x,y,1,1).data).slice(0,3)',[x,y])
            def advance(n=1):page.evaluate('(n)=>{for(let i=0;i<n;i++)portToolPlayer.step()}',n)
            navigation=url or (port/'index.html').as_uri()
            page.goto(navigation);start();initial=page.evaluate('portToolPlayer.module.pt_hash()')
            assert pixel(16,96)==[0,255,0] and pixel(64,96)==[255,0,0]
            page.click('#save');page.wait_for_function('document.querySelector("#status").textContent==="Saved locally in this browser."')
            delta=8 if platform in ('neogeo','pce') else 1
            page.keyboard.down('ArrowRight');advance();page.keyboard.up('ArrowRight')
            assert pixel(16,96)==[0,0,0] and pixel(16+delta,96)==[0,255,0]
            page.keyboard.down('ArrowRight');advance(48//delta-1);page.keyboard.up('ArrowRight')
            if platform=='sega-cd':advance()
            assert pixel(64,96)==[255,255,0]
            if platform=='nds':
                box=page.locator('canvas').bounding_box();page.mouse.move(box['x']+120.5*box['width']/256,box['y']+232.5*box['height']/384);page.mouse.down();advance();page.mouse.up();assert pixel(120,232)==[255,255,255]
            audio=page.evaluate('portToolPlayer.audioBuffers')
            if platform in AUDIO:assert audio>0
            page.screenshot(path=str(scratch/'private-screen.png'))
            page.click('#load');page.wait_for_function('document.querySelector("#status").textContent==="Loaded local state."')
            assert page.evaluate('portToolPlayer.module.pt_hash()')==initial
            page.reload();start();page.keyboard.down('ArrowRight');advance();page.keyboard.up('ArrowRight');assert page.evaluate('portToolPlayer.module.pt_hash()')!=initial
            page.click('#load');page.wait_for_function('document.querySelector("#status").textContent==="Loaded local state."');assert page.evaluate('portToolPlayer.module.pt_hash()')==initial
            assert not errors,errors
            assert all(request==navigation or request==navigation.rsplit('/',1)[0]+'/favicon.ico' for request in requests),requests
            context.close()
            return dict(single_file_player_launched=True,file_scheme_opened=url is None,no_rom_picker_or_external_requests=True,canvas_matches_guest_graphics=True,
                        keyboard_moves_guest_player=True,guest_goal_changes_color=True,indexeddb_snapshot_survives_reload=True,
                        ds_touch_draws_from_arm7_adc=platform=='nds',web_audio_buffers_queued=audio,physical_audio_listened=False)
    finally:shutil.rmtree(profile,ignore_errors=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',choices=['windows','web'],required=True);parser.add_argument('--scratch',type=Path,required=True)
    parser.add_argument('--receipts',type=Path,required=True);parser.add_argument('--compiler');parser.add_argument('--chromium')
    parser.add_argument('--http',action='store_true',help='Use loopback HTTP for browsers whose managed policy blocks file URLs; CI defaults to direct file URLs')
    parser.add_argument('--platform',choices=PLATFORMS,action='append')
    args=parser.parse_args();scratch=args.scratch.resolve();receipts=args.receipts.resolve()
    if scratch.is_relative_to(ROOT) or ROOT.is_relative_to(scratch) or receipts.is_relative_to(scratch):raise ValueError('Keep game scratch separate from repository and metadata receipts')
    scratch.mkdir(parents=True,exist_ok=True);receipts.mkdir(parents=True,exist_ok=True)
    origin=None
    if args.http:
        import atexit,functools,http.server,threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(scratch)))
        threading.Thread(target=server.serve_forever,daemon=True).start();atexit.register(server.server_close);origin=f'http://127.0.0.1:{server.server_port}'
    for platform in args.platform or PLATFORMS:
        local=scratch/platform
        if local.exists():raise ValueError('Use a new proof scratch directory')
        local.mkdir();data,profile=homebrew_fixture(platform);source=local/'authored.input';source.write_bytes(data);port=local/'port'
        (local/'reviewed-profile.json').write_text(json.dumps(profile,indent=2)+'\n')
        recovery=recover(source,port,hashlib.sha256(data).hexdigest(),profile);result=build(port,args.target,args.compiler)
        checks=windows(port,platform,local) if args.target=='windows' else browser(port,platform,local,args.chromium,origin+f'/{platform}/port/index.html' if origin else None)
        if platform not in AUDIO:audio='Fixture is silent; console audio remains unverified'
        elif args.target=='web':audio='Guest PCM/PSG produced and real WebAudio buffers queued; physical sound not listened to'
        elif checks['audio_device_opened'] and checks['audio_buffers_queued']:
            audio='Guest PCM/PSG produced and WinMM buffers queued; physical sound not listened to'
        else:audio='Guest PCM/PSG produced; no Windows audio device opened, so WinMM playback remains unverified'
        receipt=dict(schema='porttool.console-proof/1',platform=platform,target=args.target,
                     input_sha256=recovery['input_sha256'],build_id=result['build_id'],artifact_sha256=result['sha256'],
                     input_provenance='Original assembly; Genesis runs a reset-entry cartridge loop, others use the documented entry/ABI context. Physical console boot not tested',
                     classification='SDK/firmware ABI integration fixture' if platform in ('ps2','psp') else 'bounded guest-entry gameplay proof' if platform in ('nds','genesis') else 'bounded guest gameplay callback proof',
                     cpu_interpreter=False,analyzed=True,recovered=True,compiled=True,launched=True,gameplay_tested=True,
                     general_console_compatibility=False,boot_environment=False,checks=checks,scope=recovery['scope'],limits=recovery['limits'],
                     saves='Build-bound local host snapshot; not a console save file',
                     audio=audio,
                     repro=[f'python scripts/verify_console_homebrew.py --target {args.target} --platform {platform} --scratch NEW_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY'+(' --compiler WASM_CLANG' if args.target=='web' else ' --compiler clang'),
                            'The verifier generates the original fixture and reviewed profile from tests/portable_fixture.py in private scratch',
                            'recompile-homebrew LOCAL_INPUT NEW_PRIVATE_PORT --sha256 REVIEWED_SHA --profile LOCAL_PROFILE.json',
                            f'build-homebrew NEW_PRIVATE_PORT --target {args.target}',
                            'Start player, move Right from x=16 to x=64; expect yellow goal; save, move, load, expect original frame'])
        (receipts/f'{args.target}-{platform}.json').write_text(json.dumps(receipt,indent=2)+'\n');print(platform,args.target,'verified',flush=True)


if __name__=='__main__':main()
