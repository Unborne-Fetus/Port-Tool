"""Compare native and Chromium output from one local, reviewed input.

No game or browser data leaves this machine. The comparison measures input
response and determinism, never infers a win or whole-game playability.
"""
import argparse
import ctypes
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from porttool.homebrew import build, recover

# A repeatable sequence with a period of idle input at the start.
KEYS = [('Enter', 8), ('z', 1), ('ArrowRight', 16), ('ArrowLeft', 32),
        ('ArrowUp', 64), ('ArrowDown', 128)]


def replay(active):
    for i in range(600):
        yield KEYS[(i//20)%6] if active and i>=90 and i%20<=10 else (None, 0)


def native_run(lib, active):
    if not lib.pt_init():
        raise RuntimeError('Native initialization failed')
    hashes = []
    for _, buttons in replay(active):
        if not lib.pt_step(buttons, 0, 0, 0):
            raise RuntimeError(f'Frame {len(hashes)}: {lib.pt_error().decode()}')
        hashes.append(lib.pt_hash())
    return hashes


def check(source, recipe, output, compiler, chromium=None, native=None):
    from playwright.sync_api import sync_playwright
    report = recover(source, output, recipe['sha256'], recipe['profile'])
    native_build = build(output, 'library', native)
    web_build = build(output, 'web', compiler)
    lib = ctypes.CDLL(str(output / native_build['artifact']))
    lib.pt_hash.restype = ctypes.c_uint32
    lib.pt_error.restype = ctypes.c_char_p
    idle = native_run(lib, False)
    expected = native_run(lib, True)
    changed = sum(a != b for a,b in zip(idle, expected))
    if not changed or idle[:90] != expected[:90]:
        raise ValueError('No repeatable visible input response')
    with TemporaryDirectory() as profile, sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(profile, executable_path=chromium)
        try:
            page = browser.new_page()
            # Inject the standalone document on a synthetic origin. No file
            # permissions, local server or external network requests required.
            url = 'http://localhost/index.html'
            external = []
            def route(request):
                if request.request.url == url:
                    request.fulfill(path=output/'index.html',content_type='text/html')
                else:
                    external.append(request.request.url)
                    request.abort()
            page.route('**/*',route)
            page.goto(url)
            page.evaluate('portToolPlayer.pause()')
            page.click('#start')
            page.wait_for_function('portToolPlayer.running',timeout=10000)
            previous = None
            for i,(key,_) in enumerate(replay(True)):
                if previous != key:
                    if previous: page.keyboard.up(previous)
                    if key: page.keyboard.down(key)
                    previous = key
                actual = page.evaluate('''() => {
                    portToolPlayer.step();
                    return portToolPlayer.module.pt_hash() >>> 0;
                }''')
                if actual != expected[i]:
                    raise ValueError(f'Native/browser frame mismatch at {i}')
                if i in (89, 200, 399, 599):
                    canvas_hash = page.evaluate('''() => {
                        const c = document.querySelector('canvas');
                        const pixels = c.getContext("2d").getImageData(0,0,c.width,c.height).data;
                        let h=2166136261;
                        for(const b of pixels) h=Math.imul(h^b,16777619);
                        return h>>>0;
                    }''')
                    if actual != canvas_hash: raise ValueError('Canvas mismatch')
                    page.locator('canvas').screenshot(path=output/f'private-{i}.png')
                if i == 399:
                    page.click('#save')
                    page.wait_for_function('document.querySelector("#status").textContent.startsWith("Saved locally")')
            page.click('#load')
            page.wait_for_function('document.querySelector("#status").textContent.startsWith("Loaded local")')
            if page.evaluate('portToolPlayer.module.pt_hash() >>> 0') != expected[399]:
                raise ValueError('Snapshot did not restore the saved frame')
            if external: raise ValueError('Unexpected external request')
        finally:
            browser.close()
    return dict(input_sha256=report['input_sha256'],instructions=report['processors'][0]['instructions'],
                native_library=True,web_wasm=True,matched_frames=len(expected),
                frames_different_from_idle=changed,distinct_frames=len(set(expected)),
                canvas_checks=4,snapshot_restored=True,full_game_verified=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--recipe',type=Path,help='Override with JSON containing sha256 and profile')
    parser.add_argument('output',type=Path)
    parser.add_argument('--compiler',required=True,help='Wasm Clang')
    parser.add_argument('--native')
    parser.add_argument('--chromium')
    args=parser.parse_args()
    if args.output.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error('Keep generated game data outside this repository')
    from porttool.gb_static import local_recipe
    recipe=json.loads(args.recipe.read_text()) if args.recipe else local_recipe(args.source)
    print(json.dumps(check(args.source,recipe,args.output.resolve(),
                           args.compiler,args.chromium,args.native),indent=2))
