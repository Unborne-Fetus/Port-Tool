import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from porttool.dreamcast import load_elf, recover_elf_leaf, RAM_START


def fixture(*, entry=RAM_START + 2, addr=RAM_START, flags=9, ptype=1, perms=5, code=None):
    # Little-endian words: unvisited trap, MOV #42,R0; RTS; NOP.
    code = bytes.fromhex("00c32ae00b000900") if code is None else code
    ident = b"\x7fELF\x01\x01\x01" + bytes(9)
    header = struct.pack("<16sHHIIIIIHHHHHH", ident, 2, 42, 1, entry, 52, 0, flags, 52, 32, 1, 0, 0, 0)
    segment = struct.pack("<IIIIIIII", ptype, 84, addr, addr, len(code), len(code), perms, 2)
    return header + segment + code


class DreamcastTests(unittest.TestCase):
    def test_load_nonzero_entry_preserves_address(self):
        _, offset, report = load_elf(fixture())
        self.assertEqual(offset, 2)
        self.assertEqual(report["entry_address"], RAM_START + 2)
        self.assertFalse(report["playable"])

    def test_fail_closed(self):
        for params in (
            {"flags": 2}, {"addr": 0x0C010000}, {"ptype": 3}, {"perms": 4},
            {"perms": 7}, {"entry": RAM_START + 1}, {"entry": RAM_START + 8},
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                load_elf(fixture(**params))
        with self.assertRaisesRegex(ValueError, "Unsupported SH-2 instruction"):
            recover_elf_leaf(fixture(entry=RAM_START))

    @unittest.skipUnless(shutil.which("cc"), "native C compiler unavailable")
    def test_cli_recovers_and_runs_native(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image, c, harness, exe = (root / n for n in ("test.elf", "leaf.c", "test.c", "test"))
            image.write_bytes(fixture())
            run = subprocess.run([sys.executable, "-m", "porttool.dreamcast", str(image),
                                  "--output", str(c)], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(run.stdout)["stage"], "static-sh4-leaf-source")
            harness.write_text("#include <stdint.h>\n"
                               "uint32_t porttool_dreamcast_sh4_leaf(uint32_t r[16], uint8_t *t);\n"
                               "int main(void){uint32_t r[16]={0};uint8_t t=0;"
                               "return porttool_dreamcast_sh4_leaf(r,&t)!=42;}\n")
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(c), str(harness), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
