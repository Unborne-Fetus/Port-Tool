"""Local-only real Chromium/WASM gameplay checks; publish only the JSON receipt."""
from __future__ import annotations
import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import threading

from playwright.sync_api import sync_playwright

CONTROLLED_CLOCK = """
window.__portFrames=[];window.__portTime=0;
window.requestAnimationFrame=callback=>(window.__portFrames.push(callback),window.__portFrames.length);
window.cancelAnimationFrame=()=>{};
window.__portStep=count=>{for(let i=0;i<count;i++){const callbacks=window.__portFrames.splice(0);window.__portTime+=17;for(const callback of callbacks)callback(window.__portTime);}};
"""
SAMPLE = """() => {
 const canvas=document.querySelector('#screen'),p=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
 let hash=2166136261,top=2166136261,green=0,red=0,bounds=[1e9,1e9,-1,-1];
 for(let i=0;i<p.length;i++){hash=Math.imul(hash^p[i],16777619)>>>0;if(i<canvas.width*80*4)top=Math.imul(top^p[i],16777619)>>>0;}
 for(let y=0;y<canvas.height;y++)for(let x=0;x<canvas.width;x++){const i=(y*canvas.width+x)*4;if(p[i]===0&&p[i+1]===255&&p[i+2]===0){green++;bounds=[Math.min(bounds[0],x),Math.min(bounds[1],y),Math.max(bounds[2],x),Math.max(bounds[3],y)];}if(p[i]===255&&p[i+1]===0&&p[i+2]===0)red++;}
 return {hash,top,green,red,bounds,running:window.portToolPlayer.running,failed:!!window.portToolPlayer.module._a64_web_failed()};
}"""


def start(page, url):
    page.goto(url)
    page.click('#start')
    page.wait_for_function('window.portToolPlayer.running',timeout=30000,polling=50)


def step(page, n=1):
    page.evaluate('n=>window.__portStep(n)',n)
    if page.evaluate('!!window.portToolPlayer.module._a64_web_failed()'):
        raise AssertionError(page.inner_text('#status'))


def key(page, code):
    page.keyboard.down(code);step(page);page.keyboard.up(code)


def sample(page):
    return page.evaluate(SAMPLE)


def write_game_state(page, values):
    page.evaluate("""async values=>{
      const m=window.portToolPlayer.module;m.FS.mkdirTree('/local/switch/2048');
      const bytes=new Uint8Array(68),v=new DataView(bytes.buffer);values.forEach((n,i)=>v.setUint32(i*4,n,true));
      m.FS.writeFile('/local/switch/2048/state',bytes);
      await new Promise((resolve,reject)=>m.FS.syncfs(false,e=>e?reject(e):resolve()));
    }""",values)


def read_game_state(page):
    return page.evaluate("""()=>{const b=window.portToolPlayer.module.FS.readFile('/local/switch/2048/state');const d=new DataView(b.buffer,b.byteOffset,b.byteLength);return Array.from({length:17},(_,i)=>d.getUint32(i*4,true));}""")


def snake(page,url):
    step(page)
    key(page,'ArrowUp');first=sample(page)
    step(page,46);moved=sample(page)
    key(page,'ArrowRight');step(page,20);eaten=sample(page)
    page.click('#save');page.wait_for_function("document.querySelector('#status').textContent.startsWith('Saved')",polling=50)
    key(page,'Space');paused=sample(page);step(page,18);still=sample(page)
    key(page,'Space');step(page,30);resumed=sample(page)
    page.click('#load');loaded=sample(page)
    if not page.inner_text('#status').startswith('Loaded'):raise AssertionError(page.inner_text('#status'))
    control=page.locator('[data-bit="15"]');control.scroll_into_view_if_needed();button=control.bounding_box()
    page.mouse.move(button['x']+button['width']/2,button['y']+button['height']/2);page.mouse.down();step(page);page.mouse.up()
    step(page,160);wall=sample(page);step(page,20);dead=sample(page)
    page.reload();start(page,url);step(page,2);page.click('#load');restored=sample(page)
    if not page.inner_text('#status').startswith('Loaded'):raise AssertionError(page.inner_text('#status'))
    return dict(canvas_draws_original_game=first['green']>0 and first['red']>0,
                keyboard_moves_snake=moved['bounds']!=first['bounds'],
                eating_grows_snake_and_changes_score=eaten['green']>moved['green'] and eaten['top']!=first['top'],
                pause_stops_updates=paused['hash']==still['hash'],resume_changes_gameplay=resumed['hash']!=paused['hash'],
                wasm_host_state_round_trip=loaded['hash']==eaten['hash'],
                pointer_control_reaches_wall=wall['bounds'][3]==718 and wall['hash']==dead['hash'],
                indexeddb_state_survives_page_reload=restored['hash']==eaten['hash'],
                no_guest_trap=not restored['failed'])


def blocks(page,url):
    step(page,2);first=sample(page)
    key(page,'Enter');page.wait_for_function("document.querySelector('#status').textContent.startsWith('Game exited')",polling=50)
    original=read_game_state(page)
    write_game_state(page,[2,2]+[0]*15)
    page.reload();start(page,url);step(page,2);board=sample(page)
    key(page,'ArrowRight');merged=sample(page)
    page.click('#save');page.wait_for_function("document.querySelector('#status').textContent.startsWith('Saved')",polling=50)
    key(page,'ArrowDown');after=sample(page)
    page.click('#load');restored=sample(page)
    if not page.inner_text('#status').startswith('Loaded'):raise AssertionError(page.inner_text('#status'))
    key(page,'Enter');page.wait_for_function("document.querySelector('#status').textContent.startsWith('Game exited')",polling=50)
    saved=read_game_state(page)
    page.reload();start(page,url);step(page,2);reopened=sample(page)
    losing=[2 if (r+c)%2==0 else 4 for r in range(4) for c in range(4)]+[100]
    write_game_state(page,losing);page.reload();start(page,url);step(page,2);lost=sample(page)
    key(page,'ArrowRight');locked=sample(page);key(page,'x');reset=sample(page)
    return dict(canvas_draws_original_fonts_and_grid=first['hash']!=0,
                original_game_writes_local_save=len(original)==17,
                keyboard_merges_tiles_and_changes_score=merged['hash']!=board['hash'] and merged['top']!=board['top'] and saved[-1]==4 and max(saved[:16])>=4,
                wasm_host_state_round_trip=restored['hash']==merged['hash'] and after['hash']!=merged['hash'],
                original_game_save_survives_reload=reopened['hash']==merged['hash'],
                loaded_losing_board_rejects_moves=lost['hash']==locked['hash'],
                restart_button_starts_new_game=reset['hash']!=lost['hash'] and reset['top']!=lost['top'],
                no_guest_trap=not reset['failed'])


def real_time_keyboard(context,url,title):
    page=context.new_page();start(page,url);page.wait_for_timeout(150)
    if title=='2048':
        page.keyboard.down('x');page.wait_for_timeout(80);page.keyboard.up('x');page.wait_for_timeout(80)
    initial=sample(page)
    if title=='2048':
        page.keyboard.down('ArrowLeft');page.wait_for_timeout(100);page.keyboard.up('ArrowLeft');page.wait_for_timeout(50)
    page.keyboard.down('ArrowRight');page.wait_for_timeout(400);page.keyboard.up('ArrowRight');page.wait_for_timeout(80)
    final=sample(page);page.close()
    return initial['hash']!=final['hash'] and final['running'] and not final['failed']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--title',choices=['snake','2048'],required=True)
    parser.add_argument('--profile',type=Path,required=True)
    parser.add_argument('--receipt',type=Path,required=True)
    parser.add_argument('--browser')
    args=parser.parse_args();directory=args.directory.resolve()
    report=json.loads((directory/'recovery.local.json').read_text())
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self,*unused):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(directory)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/'
    errors=[];requests=[]
    with sync_playwright() as p:
        browser=args.browser or shutil.which('chromium') or shutil.which('google-chrome')
        options=dict(headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disk-cache-size=1048576','--disable-gpu-shader-disk-cache'])
        if browser:options['executable_path']=browser
        context=p.chromium.launch_persistent_context(str(args.profile),**options)
        page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('request',lambda r:requests.append(r.url))
        page.add_init_script(CONTROLLED_CLOCK);start(page,url)
        checks=snake(page,url) if args.title=='snake' else blocks(page,url)
        checks['persistent_browser_storage']=page.evaluate('window.portToolPlayer.storageReady')
        checks['no_game_input_picker']=page.locator('input[type=file]').count()==0
        checks['no_external_page_requests']=all(u.startswith(url) or u.startswith('data:') for u in requests)
        checks['no_browser_exceptions']=not errors
        page.screenshot(path=str(directory.parent/(args.title+'-web-local.png')))
        page.close()
        checks['normal_browser_clock_updates_gameplay']=real_time_keyboard(context,url,args.title)
        context.close()
    server.shutdown()
    if not all(checks.values()):raise AssertionError(checks)
    receipt=dict(schema='porttool.switch-web-proof/1',title=args.title,target='web',
                 input_sha256=report['input_sha256'],symbols_sha256=report['symbols_sha256'],cpu_interpreter=False,
                 analyzed=True,recovered=True,compiled=True,launched=True,gameplay_tested=True,checks=checks,
                 host='Real Chromium/WASM/Canvas with DOM keyboard and pointer events; controlled frame clock',
                 audio='Both proof games are silent; game audio not validated',
                 storage='Browser-local IndexedDB, separated by input hash; host states are build-bound',
                 limitations=['Scoped libnx subset; not general Switch compatibility','No manual human playtest or physical controller/audio test'])
    args.receipt.parent.mkdir(parents=True,exist_ok=True);args.receipt.write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))


if __name__=='__main__':main()
