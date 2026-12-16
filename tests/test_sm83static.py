import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from porttool.sm83static import emit_startup


def fixture(color=False):
    rom = bytearray(32768)
    rom[0x100:0x104] = b"\0\xc3\x50\x01"
    rom[0x143] = 0x80 if color else 0
    rom[0x14d] = (-sum(rom[0x134:0x14d])-25) & 255
    # Poll a host input byte, write one of two distinct outputs, halt.
    start = bytes.fromhex("F0 00 E6 01 28 04 3E 52 18 02 3E 27 EA 00 C0 76")
    rom[0x150:0x150+len(start)] = start
    return rom


class StaticSM83Tests(unittest.TestCase):
    def test_rejects_bad_header_mapper_unresolved_instruction_and_operand_targets(self):
        for addr, value, reason in ((0x14d, 0, "checksum"),
                                    (0x147, 1, "ROM-only"),
                                    (0x150, 0xcb, "Unsupported"),
                                    (0x155, 0xfd, "operand")):
            with self.subTest(addr=addr):
                rom = fixture()
                rom[addr] = value
                with self.assertRaisesRegex(ValueError, reason):
                    emit_startup(rom)

    def test_direct_loop_enforces_budget_in_generated_source(self):
        rom=fixture()
        rom[0x150:0x152]=b"\x18\xfe"
        c, receipt=emit_startup(rom)
        self.assertEqual(receipt["instructions"],3)
        self.assertIn("L_0150: if (!budget) return 1;",c)
        self.assertIn("goto L_0150;",c)

    @unittest.skipUnless(shutil.which("gcc") or shutil.which("clang") or shutil.which("cc"),
                         "C compiler required")
    def test_cli_generates_and_executes_native_mono_and_color(self):
        cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for color in (False, True):
                with self.subTest(color=color):
                    rom, generated = root/f"synthetic-{color}.gb", root/f"code-{color}.c"
                    rom.write_bytes(fixture(color))
                    p=subprocess.run([sys.executable, "-m", "porttool.sm83static", str(rom), str(generated)],
                                     capture_output=True,text=True,check=True)
                    self.assertFalse(json.loads(p.stdout)["gameplay_verified"])
                    harness=root/"main.c"
                    harness.write_text("""
#include <stdint.h>
#include <assert.h>
int porttool_sm83_startup(void *, uint8_t (*)(void *,uint16_t),
                         void (*)(void *,uint16_t,uint8_t),unsigned);
typedef struct {uint8_t before, after;} State;
static uint8_t rd(void* p, uint16_t addr) {assert(addr==0xff00); return ((State*)p)->before;}
static void wr(void* p, uint16_t addr, uint8_t v) {assert(addr==0xc000); ((State*)p)->after=v;}
int main(void){
    State s={1,0};
    assert(porttool_sm83_startup(&s,rd,wr,0)==1);
    assert(porttool_sm83_startup(&s,rd,wr,16)==0 && s.after==0x52);
    s.before=0;
    assert(porttool_sm83_startup(&s,rd,wr,16)==0 && s.after==0x27);
    return 0;
}
""", encoding="utf-8")
                    exe=root/("test.exe" if os.name=="nt" else "test")
                    subprocess.run([cc,"-std=c11","-Wall","-Wextra","-Werror",str(generated),
                                    str(harness),"-o",str(exe)],check=True)
                    subprocess.run([str(exe)],check=True)
