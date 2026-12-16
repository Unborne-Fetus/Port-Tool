import base64
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


def authored_chase(color=False):
    rom=bytearray(32768)
    rom[0x100:0x104]=bytes.fromhex("00 c3 50 01")
    rom[0x134:0x13f]=b"TILE CHASE "
    rom[0x143]=0x80 if color else 0
    rom[0x14d]=(-sum(rom[0x134:0x14d])-25)&255
    # CGB colors: palette entry 0 white, 1 green, 2 red.
    code=bytearray()
    def write(a,v):
        code.extend((0x3e,v,0xea,a&255,a>>8))
    def jump(op,address):
        code.extend((op,address&255,address>>8))
    def pos():
        return 0x150+len(code)
    def patch(loc,target):
        code[loc-0x150+1:loc-0x150+3]=target.to_bytes(2,"little")
    write(0xff40,0x91)
    write(0xff47,0xe4)
    if color:
        write(0xff68,0x80)
        for v in (255,127,224,3,31,0):
            write(0xff69,v)
    write(0xff00,0x20)
    for y in range(8):
        write(0x8010+y*2,255);write(0x8011+y*2,0)
        write(0x8020+y*2,0);write(0x8021+y*2,255)
    left,middle,right=(0x9800+8*32+x for x in (3,9,15))
    write(left,0);write(middle,0);write(right,2)
    code.extend((0xf0,0x00,0xe6,0x01)) # right
    r=pos(); jump(0xca,0)
    code.extend((0xf0,0x00,0xe6,0x02)) # left
    l=pos(); jump(0xca,0)
    write(middle,1);code.append(0x76)
    patch(r,pos());write(right,1);code.append(0x76)
    patch(l,pos());write(left,1);code.append(0x76)
    rom[0x150:0x150+len(code)]=code
    return rom


@unittest.skipUnless(os.environ.get("PORTTOOL_SM83_WASM") or os.environ.get("PORTTOOL_ZIG") or shutil.which("zig"),"Zig or WASM Clang required")
@unittest.skipUnless(shutil.which("node"),"Node required")
class SM83WebTests(unittest.TestCase):
    def test_cli_packaged_wasm_uses_guest_writes_and_reads(self):
        zig=os.environ.get("PORTTOOL_SM83_WASM") or os.environ.get("PORTTOOL_ZIG") or shutil.which("zig")
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for color in (False,True):
                rom,html=root/f"chase-{color}.gb",root/f"chase-{color}.html"
                rom.write_bytes(authored_chase(color))
                subprocess.run([sys.executable,"-m","porttool","build-gb-web",str(rom),str(html),
                                "--compiler",zig],check=True,capture_output=True)
                match=re.search(r"atob\('([^']+)'\)",html.read_text(encoding="utf-8"))
                wasm=root/"frame.wasm"
                wasm.write_bytes(base64.b64decode(match.group(1),validate=True))
                js=root/"check.cjs"
                js.write_text("""
const fs=require('node:fs'), assert=require('node:assert/strict');
let key=15;const written=new Map();
const m=new WebAssembly.Module(fs.readFileSync(process.argv[2]));
const g=new WebAssembly.Instance(m,{gb:{read8:a=>{assert.equal(a,0xff00);return key;},
 write8:(a,v)=>written.set(a,v)}}).exports;
assert.equal(g.frame(),0);assert.equal(written.get(0x9909),1);assert.equal(written.get(0x990f),2);
key=14;assert.equal(g.frame(),0);assert.equal(written.get(0x9909),0);assert.equal(written.get(0x990f),1);
key=13;assert.equal(g.frame(),0);assert.equal(written.get(0x9903),1);assert.equal(written.get(0x990f),2);
assert.equal(written.has(0xff69), process.argv[3]==='True');
""",encoding="utf-8")
                subprocess.run(["node",str(js),str(wasm),str(color)],check=True)
