import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from porttool.arm7frame import static_arm


def authored_rom():
    rom = bytearray(512)
    rom[4:12] = bytes.fromhex("24ffae51699aa221")
    rom[0xa0:0xac] = b"PIXEL CHASE "
    rom[0xac:0xb0] = b"TEST"
    rom[0xb2] = 0x96
    rom[0xbd] = (-0x19-sum(rom[0xa0:0xbd])) & 255
    def emit(at, ins):
        struct.pack_into("<I", rom, at, ins)
    def branch(at, target, condition=14):
        emit(at, (condition<<28)|0xa000000|(((target-at-8)//4)&0xffffff))
    def load(at, rd, pool):
        emit(at, 0xe59f0000|rd<<12|(pool-at-8))

    branch(0, 0xc0)
    load(0xc0,0,0x160)  # Mode3 pixel (20,80), then moves left/right.
    load(0xc4,1,0x164)  # DISPCNT
    load(0xc8,3,0x168)  # KEYINPUT
    load(0xcc,4,0x16c)  # Mode 3 / BG2
    emit(0xd0,0xe1c140b0)  # STRH r4,[r1]
    load(0xd4,6,0x170)  # green
    load(0xd8,7,0x174)  # target pixel
    emit(0xdc,0xe3a0801f)  # MOV r8,#red
    emit(0xe0,0xe1c780b0)  # STRH r8,[r7]
    emit(0xe4,0xe3a02000)  # MOV r2,#0 relative x
    emit(0xe8,0xe3a05000)  # MOV r5,#0 erase color
    emit(0xec,0xe1c060b0)  # draw current position
    emit(0xf0,0xef050000)  # yield at VBlank
    emit(0xf4,0xe1d390b0)  # LDRH r9,[r3]
    emit(0xf8,0xe3190010)  # TST r9,#RIGHT, active low
    branch(0xfc,0x114,0)
    emit(0x100,0xe3190020) # TST r9,#LEFT
    branch(0x104,0xec,1)
    emit(0x108,0xe3520000) # CMP r2,#0
    branch(0x10c,0xec,0)
    branch(0x110,0x148)
    emit(0x114,0xe352000e) # CMP r2,#14
    branch(0x118,0xec,0)
    emit(0x11c,0xe1c050b0) # erase previous dot
    emit(0x120,0xe2800002)
    emit(0x124,0xe2822001)
    emit(0x128,0xe352000e)
    branch(0x12c,0x140,0)
    branch(0x130,0xec)
    load(0x140,6,0x178)
    branch(0x144,0xec)
    emit(0x148,0xe1c050b0)
    emit(0x14c,0xe2400002)
    emit(0x150,0xe2422001)
    branch(0x154,0xec)
    start=0x06000000+2*(80*240+20)
    for i, value in enumerate((start,0x04000000,0x04000130,0x403,0x03e0,start+28,0x03ff)):
        emit(0x160+4*i,value)
    return rom


class Arm7FrameTests(unittest.TestCase):
    def test_bounds_and_unsupported_instruction_fail_closed(self):
        rom=authored_rom()
        struct.pack_into("<I",rom,0xc0,0xe12fff10)
        with self.assertRaisesRegex(ValueError,"Unsupported"):
            static_arm(rom)
        rom=authored_rom()
        struct.pack_into("<I",rom,0xc0,0xeaffffcf)
        with self.assertRaisesRegex(ValueError,"leaves ROM"):
            static_arm(rom)

    @unittest.skipUnless(shutil.which("node"),"Node required")
    def test_cli_build_then_run_generated_browser_program(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            rom, output=root/"chase.gba",root/"index.html"
            rom.write_bytes(authored_rom())
            result=subprocess.run([sys.executable,"-m","porttool","build-gba-mode3",str(rom),str(output)],
                                  capture_output=True,text=True,check=True)
            self.assertFalse(json.loads(result.stdout)["gameplay_verified"])
            game=output.read_text(encoding="utf-8").split("<script>",1)[1].split("</script>",1)[0]
            validate="""
const callbacks={};
global.addEventListener=(type,callback)=>callbacks[type]=callback;
global.requestAnimationFrame=()=>{};
const data=new Uint8ClampedArray(240*160*4);
global.document={querySelector:()=>({getContext:()=>({createImageData:()=>({data}),
 putImageData:()=>{}})}),getElementById:()=>({})};
const assert=require('node:assert/strict');
"""
            validate+=game+"""
const origin=80*240+20;
tick();render();assert.equal(frame[origin],0x3e0);assert.equal(frame[origin+14],31);
callbacks.keydown({key:'ArrowRight',preventDefault(){}});
tick();assert.equal(frame[origin],0);assert.equal(frame[origin+1],0x3e0);
callbacks.keyup({key:'ArrowRight'});tick();assert.equal(frame[origin+1],0x3e0);
callbacks.keydown({key:'ArrowLeft',preventDefault(){}});tick();callbacks.keyup({key:'ArrowLeft'});
assert.equal(frame[origin],0x3e0);assert.equal(frame[origin+1],0);
callbacks.keydown({key:'ArrowRight',preventDefault(){}});
for(let i=0;i<14;i++)tick();
assert.equal(frame[origin+14],0x3ff);tick();render();
assert.equal(frame[origin+14],0x3ff);
assert.deepEqual([...pixels.data.slice((origin+14)*4,(origin+14)*4+4)],[255,255,0,255]);
"""
            script=root/"run.cjs"
            script.write_text(validate,encoding="utf-8")
            subprocess.run(["node",str(script)],check=True)

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_diagnostic_banked_stack_rom_grants_and_explicit_bx_boundary(self):
        rom=authored_rom()
        words={
            0xc0:0xe3a00012, 0xc4:0xe129f000, 0xc8:0xe59fd070, # IRQ SP
            0xcc:0xe3a0001f, 0xd0:0xe129f000, 0xd4:0xe59fd068, # system SP
            0xd8:0xe59f0068, 0xdc:0xe3a01403, 0xe0:0xe4902004, # ROM load
            0xe4:0xe4812004, 0xe8:0xe3a03403, 0xec:0xe4934000, # IWRAM store/load
            0xf0:0xe1540002, 0xf4:0x1a000004,                  # mismatch branch
            0xf8:0xe3a00012, 0xfc:0xe129f000,                  # reselect IRQ stack
            0x100:0xe3a07041, 0x104:0xe12fff17,                # odd target is explicit stop
            0x10c:0xe3a07045, 0x110:0xe12fff17,
            0x140:0x03007f00, 0x144:0x03007fa0, 0x148:0x08000180, 0x180:0x12345678,
        }
        for address,word in words.items():
            struct.pack_into("<I",rom,address,word)
        from porttool.arm7frame import diagnose_startup
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"startup.gba"
            path.write_bytes(rom)
            denied=diagnose_startup(path,[])
            self.assertEqual(denied["boundary"],"runtime-limit")
            self.assertIn("outside reviewed grants",denied["message"])
            receipt=diagnose_startup(path,[(0x08000180,0x08000184)])
            self.assertEqual((receipt["boundary"],receipt["target"]),("indirect-bx",0x41))
            self.assertEqual((receipt["cpu_mode"],receipt["sp"]),(0x12,0x03007f00))
            self.assertEqual((receipt["rom_reads"],receipt["ram_writes"]),(1,1))
            self.assertFalse(receipt["gameplay_verified"])
