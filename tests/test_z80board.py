"""Verified board recipe emission and independent CPU ABI linking."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from porttool.arcade import assemble_z80
from porttool.z80board import emit_z80_board

EMCC = os.environ.get("PORTTOOL_EMCC") or shutil.which("emcc")


class Z80BoardTests(unittest.TestCase):
    def mapped_board(self, root):
        programs = {"main-cpu": bytes.fromhex("310090 3e19 320090 fb 76 3e42 76")
                    +bytes(0x66-13)+bytes.fromhex("ed45"),
                    "sound": bytes.fromhex("c30001")+bytes(0x100-3)+bytes.fromhex("3a0090 c602 76")}
        chip_list = []
        with ZipFile(root / "set.zip", "w") as z:
            for name, data in programs.items():
                z.writestr(name, data)
                chip_list.append(dict(cpu=name, member=name, size=len(data), address=0,
                                      sha256=hashlib.sha256(data).hexdigest()))
        (root / "layout.json").write_text(json.dumps(dict(schema="porttool.arcade-z80-layout/1", chips=chip_list)))
        receipt = assemble_z80(root / "set.zip", root / "layout.json", root / "maps")
        return {"schema": "porttool.arcade-z80-board/1", "cpus": [
            dict(cpu=cpu["cpu"], image_sha256=cpu["sha256"],
                 entries=[0,0x66] if cpu["cpu"]=="main-cpu" else [0], index_halves=False, word_tables=[],
                 **({"halt_resumes":[9]} if cpu["cpu"]=="main-cpu" else {}))
            for cpu in reversed(receipt["cpus"])
        ]}

    def test_wrong_revision_and_name_collision_do_not_leave_output(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            recipe = self.mapped_board(root)
            recipe["cpus"][0]["image_sha256"] = "0" * 64  # Second CPU, after first source emitted.
            path = root / "recipe.json"
            path.write_text(json.dumps(recipe))
            with self.assertRaisesRegex(ValueError, "recipe revision"):
                emit_z80_board(root / "maps", path, root / "generated")
            self.assertFalse((root / "generated").exists())
            recipe["cpus"][0]["cpu"] = "main_cpu"
            path.write_text(json.dumps(recipe))
            with self.assertRaisesRegex(ValueError, "conflicting"):
                emit_z80_board(root / "maps", path, root / "generated")
            self.assertFalse((root / "generated").exists())

    def write_host_harness(self, generated):
        (generated / "host.c").write_text('''
#include "z80-board.h"
#include <assert.h>
static uint8_t data,stack[2];
static uint8_t read8(void *host, uint16_t addr) {
    if(addr>=0x8ffe && addr<0x9000)return stack[addr-0x8ffe];
    assert(addr==0x9000); return *(uint8_t *)host;
}
static void write8(void *host, uint16_t addr, uint8_t v) {
    if(addr>=0x8ffe && addr<0x9000){stack[addr-0x8ffe]=v;return;}
    assert(addr==0x9000); *(uint8_t *)host=v;
}
int main(void) {
    PortToolZ80 main_cpu={0}, sound_cpu={0};
    assert(porttool_board_main_cpu_run(&main_cpu, 5, &data, read8, write8)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(data==0x19 && main_cpu.a==0x19 && sound_cpu.a==0);
    assert(porttool_board_sound_run(&sound_cpu, 4, &data, read8, write8)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(main_cpu.a==0x19 && sound_cpu.a==0x1b);
    assert(main_cpu.halted && main_cpu.pc==10 && main_cpu.ei_delay==0);
    assert(porttool_board_main_cpu_interrupt(&main_cpu,1,&data,write8)==1);
    assert(porttool_board_main_cpu_run(&main_cpu,3,&data,read8,write8)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(main_cpu.a==0x42 && main_cpu.sp==0x9000 && sound_cpu.a==0x1b);
    sound_cpu.halted=0;sound_cpu.pc=0x1f0;
    assert(porttool_board_sound_run(&sound_cpu,1,&data,read8,write8)==PORTTOOL_Z80_UNSUPPORTED);
    return 0;
}
''')
    @unittest.skipUnless(shutil.which("cc") or shutil.which("clang"), "A C compiler is required")
    def test_two_compiled_processors_share_host_bus_but_not_registers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "recipe.json"
            cfg.write_text(json.dumps(self.mapped_board(root)))
            generated = root / "generated"
            process = subprocess.run([sys.executable, "-m", "porttool", "emit-z80-board", str(root / "maps"),
                                      str(cfg), str(generated)], capture_output=True, text=True, check=True)
            result = json.loads(process.stdout)
            self.assertEqual(["cpu-main-cpu.c", "cpu-sound.c"], [cpu["file"] for cpu in result["cpus"]])
            self.assertFalse(result["compiled"])
            self.assertFalse(result["gameplay_verified"])
            self.assertEqual(result, emit_z80_board(root / "maps", cfg, root / "repeat"))
            self.assertEqual(result["header_sha256"], hashlib.sha256((generated / "z80-board.h").read_bytes()).hexdigest())
            self.assertEqual({"cpu-main-cpu.c", "cpu-sound.c", "z80-board.h", "z80-board.json"},
                             {path.name for path in generated.iterdir()})
            self.write_host_harness(generated)
            exe = root / ("board.exe" if sys.platform == "win32" else "board")
            subprocess.run([shutil.which("cc") or shutil.which("clang"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(generated / "host.c"), *(str(generated / c["file"]) for c in result["cpus"]),
                            "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, cwd=root)


    @unittest.skipUnless(EMCC and shutil.which("node"), "Activated Emscripten and Node are required")
    def test_paged_board_links_and_runs_in_webassembly(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "recipe.json"
            cfg.write_text(json.dumps(self.mapped_board(root)))
            generated = root / "generated"
            result = emit_z80_board(root / "maps", cfg, generated)
            self.assertTrue(all(cpu["dispatch_page_bytes"] == 256 for cpu in result["cpus"]))
            self.write_host_harness(generated)
            js = root / "board-probe.js"
            subprocess.run([EMCC, "-O1", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-sENVIRONMENT=node", "-sEXIT_RUNTIME=1", "-sWASM_ASYNC_COMPILATION=0",
                            str(generated / "host.c"), *(str(generated / c["file"]) for c in result["cpus"]),
                            "-o", str(js)], check=True, cwd=root)
            self.assertEqual((root / "board-probe.wasm").read_bytes()[:4], b"\0asm")
            subprocess.run([shutil.which("node"), str(js)], check=True, cwd=root)
