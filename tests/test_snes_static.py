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
            r=subprocess.run([sys.executable,"-m","porttool.snes_static",src,dest],
                             check=True,capture_output=True,text=True)
            self.assertFalse(json.loads(r.stdout)["gameplay_verified"])
            self.assertTrue((dest/"index.html").is_file())
            run="import {makeMachine} from './game.mjs';const m=makeMachine();console.log(JSON.stringify([m.frame(),m.frame(128),m.frame()]));"
            r=subprocess.run(["node","--input-type=module","-e",run],cwd=dest,
                             check=True,capture_output=True,text=True)
            self.assertEqual(json.loads(r.stdout),[[255,0,0],[0,0,255],[255,0,0]])
