"""Exercise new original console fixtures and publish metadata only.

These are bounded hardware integration tests, not commercial compatibility
claims. Run Windows first, then compare native and browser frames.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
sys.path.insert(0,str(ROOT))
from atari_fixture import fixture as atari_fixture
from coleco_fixture import fixture as coleco_fixture
from porttool.homebrew import recover,build
from porttool.pre2007 import PLAYERS,coverage
from check_cartridge import check


def until(predicate):
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        result=predicate()
        if result:return result
        time.sleep(.025)
    raise AssertionError('Native presentation/input/snapshot verification timed out')


def windows(source,profile,output,compiler):
    from ctypes import wintypes as w
    recover(source,output,hashlib.sha256(source.read_bytes()).hexdigest(),profile)
    native=build(output,'library',compiler)
    lib=ctypes.CDLL(str(output/native['artifact']));lib.pt_hash.restype=ctypes.c_uint32;lib.pt_error.restype=ctypes.c_char_p
    try:
        assert lib.pt_init()
        for _ in range(90):assert lib.pt_step(0,0,0,0),lib.pt_error()
        expected=lib.pt_hash()
    finally:
        import _ctypes
        _ctypes.FreeLibrary(lib._handle)
    result=build(output,'windows',compiler)
    user=ctypes.WinDLL('user32',use_last_error=True);gdi=ctypes.WinDLL('gdi32',use_last_error=True)
    user.FindWindowW.argtypes=[w.LPCWSTR,w.LPCWSTR];user.FindWindowW.restype=w.HWND
    user.PostMessageW.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
    user.GetClientRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)]
    user.GetDC.argtypes=[w.HWND];user.GetDC.restype=w.HDC
    user.ReleaseDC.argtypes=[w.HWND,w.HDC]
    gdi.GetPixel.argtypes=[w.HDC,ctypes.c_int,ctypes.c_int];gdi.GetPixel.restype=w.DWORD
    trace=output/'private-window.jsonl';state=output/'private.ptstate'
    process=subprocess.Popen([str(output/result['artifact']),'--frames','900','--trace',str(trace),'--state',str(state)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def rows():
        result=[]
        if trace.exists():
            for line in trace.read_text().splitlines():
                try:result.append(json.loads(line))
                except json.JSONDecodeError:pass
        return result
    def press(window,key,duration=.08):
        user.PostMessageW(window,0x100,key,0);time.sleep(duration);user.PostMessageW(window,0x101,key,0)
    window=None
    try:
        window=until(lambda:user.FindWindowW('PortToolHomebrew',None))
        until(lambda:len(rows())>=20 and all(r['hash']==expected for r in rows()[-4:]))
        rect=w.RECT();assert user.GetClientRect(window,ctypes.byref(rect))
        dc=user.GetDC(window)
        try:
            # Sample the actual scaled client image, including the fixture's
            # marker row. Trace hashes alone cannot prove GDI presentation.
            samples=[gdi.GetPixel(dc,int((x+.5)*rect.right/320),int((y+.5)*rect.bottom/192)) for y in (48,96,100,144) for x in range(0,320,2)]
            assert any(c!=0xffffffff and c&0xffffff for c in samples),'No guest graphics observed in GDI client'
        finally:user.ReleaseDC(window,dc)
        press(window,0x74,.025);until(state.exists)
        # The 2600 fixture changes the visible position only every eight
        # guest input updates. Keep the key held until the response is
        # observed, rather than assuming a short timed pulse spans them.
        user.PostMessageW(window,0x100,0x27,0)
        try:until(lambda:any(r['buttons']&16 and r['hash']!=expected for r in rows()[-12:]))
        finally:user.PostMessageW(window,0x101,0x27,0)
        count=len(rows());press(window,0x78,.025)
        until(lambda:len(rows())>=count+5 and all(r['hash']==expected for r in rows()[-4:]))
        user.PostMessageW(window,0x10,0,0)
        stdout,stderr=process.communicate(timeout=10)
        assert process.returncode==0,stderr
        summary=json.loads(stdout)
        assert summary['presented']>0 and summary['keyboard_events']>=6
        assert summary['file_saves']==1 and summary['file_loads']==1
        return dict(compiled_executable_launched=True,gdi_pixels_observed=True,
                    window_trace_matches_native=True,posted_keyboard_changes_guest=True,
                    file_snapshot_restored=True,presented_frames=summary['presented'])
    finally:
        if process.poll() is None:
            if window:user.PostMessageW(window,0x10,0,0)
            try:process.communicate(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.communicate()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',choices=['windows','web'],required=True)
    parser.add_argument('--scratch',type=Path,required=True);parser.add_argument('--receipts',type=Path,required=True)
    parser.add_argument('--compiler',required=True);parser.add_argument('--native');parser.add_argument('--chromium')
    args=parser.parse_args();scratch=args.scratch.resolve();receipts=args.receipts.resolve()
    if scratch.is_relative_to(ROOT) or ROOT.is_relative_to(scratch) or receipts.is_relative_to(scratch):
        raise ValueError('Keep private game scratch outside the checkout and separate from metadata')
    scratch.mkdir(parents=True,exist_ok=True);receipts.mkdir(parents=True,exist_ok=True)
    (receipts/'requested-platforms.json').write_text(json.dumps(dict(cutoff_year=2006,all_requested_complete=False,platforms=coverage()),indent=2)+'\n')
    for platform in sorted(PLAYERS):
        with tempfile.TemporaryDirectory(dir=scratch) as temporary:
            root=Path(temporary);data,profile=coleco_fixture() if platform=='colecovision' else atari_fixture(platform)
            source=root/'private.input';source.write_bytes(data);recipe={'sha256':hashlib.sha256(data).hexdigest(),'profile':profile}
            checks=(windows(source,profile,root/'port',args.compiler) if args.target=='windows' else
                    check(source,recipe,root/'port',args.compiler,args.chromium,args.native))
            receipt=dict(schema='porttool.pre2007-fixture-proof/1',platform=platform,target=args.target,
                         fixture='Original generated hardware integration fixture',input_sha256=recipe['sha256'],
                         independent_title=False,cpu_interpreter=False,full_game_verified=False,
                         general_console_compatibility=False,checks=checks,
                         repro=f'python scripts/verify_pre2007.py --target {args.target} --scratch NEW_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY --compiler TRUSTED_COMPILER')
            (receipts/f'{args.target}-{platform}.json').write_text(json.dumps(receipt,indent=2)+'\n')
            print(platform,args.target,'passed',flush=True)


if __name__=='__main__':main()
