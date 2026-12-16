from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

from porttool.snes_static import translate

def original_fixture():
    rom=bytearray(32768)
    # Turn on backdrop, enter loop, choose blue with A, red without A.
    code=bytes.fromhex("78 A9 0F 8D 00 21 9C 21 21 AD 18 42 29 80 F0 0D "
                       "A9 00 8D 22 21 A9 7C 8D 22 21 4C 27 80 "
                       "A9 1F 8D 22 21 A9 00 8D 22 21 CB 4C 06 80")
    rom[:len(code)]=code
    rom[0x7fd5]=0x20;rom[0x7ffc:0x7ffe]=b"\x00\x80"
    return rom

class SnesStaticTest(unittest.TestCase):
    def test_rejects_unsupported_reachable_opcode(self):
        rom=original_fixture();rom[0]=0x02
        with self.assertRaisesRegex(ValueError,"Unsupported or truncated"):
            translate(rom)

    def test_rejects_jump_into_operand(self):
        rom=original_fixture();rom[1:4]=b"\x4c\x01\x80"
        with self.assertRaisesRegex(ValueError,"No reachable WAI"):
            translate(rom)

    @unittest.skipUnless(shutil.which("node"),"Node is required for emitted web source")
    def test_real_cli_and_generated_program(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/"fixture.sfc";dest=root/"web"
            src.write_bytes(original_fixture())
            r=subprocess.run([sys.executable,"-m","porttool","build-snes-bootstrap",src,dest],
                             check=True,capture_output=True,text=True)
            self.assertFalse(json.loads(r.stdout)["gameplay_verified"])
            self.assertTrue((dest/"index.html").is_file())
            run="import {makeMachine} from './game.mjs';const m=makeMachine();console.log(JSON.stringify([m.frame(),m.frame(128),m.frame()]));"
            r=subprocess.run(["node","--input-type=module","-e",run],cwd=dest,
                             check=True,capture_output=True,text=True)
            self.assertEqual(json.loads(r.stdout),[[255,0,0],[0,0,255],[255,0,0]])

def movement_fixture():
    """Original 65C816 code: steer a white ship to the blue goal."""
    rom=original_fixture()
    rom[:0x7000]=bytes(0x7000)
    out=bytearray()
    targets={}
    branches=[]

    def emit(*args):
        out.extend(args)
    def label(name):
        targets[name]=len(out)
    def branch(op,name):
        branches.append((len(out)+1,name))
        emit(op,0)
    def store(reg,value):
        emit(0xa9,value,0x8d,reg&255,reg>>8)
    def color(i,value):
        store(0x2121,i)
        store(0x2122,value&255)
        store(0x2122,value>>8)
    def sprite(i, x, y, attr):
        store(0x2102,i*2)
        for v in (x,y,0,attr):
            store(0x2104,v)

    emit(0x78)
    store(0x2100,15)
    store(0x212c,16)
    color(0,0)
    color(129,0x7fff)
    color(145,0x7c00)
    store(0x2115,0x80)
    store(0x2116,0)
    store(0x2117,0)
    for row in (0x18,0x3c,0x7e,0xff,0xff,0x7e,0x3c,0x18):
        store(0x2118,row)
        store(0x2119,0)
    sprite(0,16,88,0)
    sprite(1,48,88,2)
    store(0,16)
    label("loop")
    emit(0xad,0,0,0xc9,48)
    branch(0xf0,"finish")
    emit(0xad,0x19,0x42,0x29,1)
    branch(0xf0,"left")
    emit(0xee,0,0)
    branch(0xd0,"draw")
    label("left")
    emit(0xad,0,0,0xc9,0)
    branch(0xf0,"draw")
    emit(0xad,0x19,0x42,0x29,2)
    branch(0xf0,"draw")
    emit(0xce,0,0)
    label("draw")
    store(0x2102,0)
    emit(0xad,0,0,0x8d,4,0x21)
    store(0x2104,88)
    emit(0xcb,0x4c,targets["loop"]&255,0x80+(targets["loop"]>>8))
    label("finish")
    color(0,0x3e0)
    label("done")
    emit(0xcb,0x4c,targets["done"]&255,0x80+(targets["done"]>>8))
    for field,target in branches:
        distance=targets[target]-field-1
        assert -128<=distance<=127
        out[field]=distance&255
    rom[:len(out)]=out
    return rom


@unittest.skipUnless(shutil.which("node"),"Node is required for emitted web source")
class SnesStaticMovementTest(unittest.TestCase):
    def test_vram_sprite_and_rom_authored_movement_and_goal(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/"fixture.sfc";dest=root/"web"
            src.write_bytes(movement_fixture())
            subprocess.run([sys.executable,"-m","porttool","build-snes-bootstrap",src,dest],
                           check=True,capture_output=True)
            code="""import {makeMachine} from './game.mjs';
const m=makeMachine();let idle=m.frame(),[ship,target]=m.sprites();
m.frame(512);let left=m.sprite().x;m.frame(256);let right=m.sprite().x;
for(let i=0;i<32;i++)m.frame(256);let win=m.frame();
console.log(JSON.stringify({idle,ship:ship.x,target:target.x,shape:ship.pixels.filter(Boolean).length,
  color:target.pixels.find(Boolean),left,right,finish:m.sprite().x,win}));"""
            r=subprocess.run(["node","--input-type=module","-e",code],cwd=dest,check=True,capture_output=True,text=True)
            self.assertEqual(json.loads(r.stdout),dict(idle=[0,0,0],ship=16,target=48,shape=40,
                color=[0,0,255],left=15,right=16,finish=48,win=[0,255,0]))
