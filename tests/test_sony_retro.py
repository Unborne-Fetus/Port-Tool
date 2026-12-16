import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from porttool.sony_retro import probe_sony_executable, recover_ps1_leaf_c


def psx(words, entry=0x80010000):
    header = bytearray(2048)
    header[:8] = b"PS-X EXE"
    struct.pack_into("<4I", header, 16, entry, 0, 0x80010000, 4 * len(words))
    return header + struct.pack("<" + "I" * len(words), *words)


def elf(kind, flags=0):
    data = bytearray(128)
    data[:7] = b"\x7fELF\x01\x01\x01"
    struct.pack_into("<HHIIIIIHHH", data, 16, kind, 8, 1, 0x1000, 52, 0, flags, 52, 32, 1)
    struct.pack_into("<8I", data, 52, 1, 124, 0x1000, 0, 4, 4, 5, 4)
    return bytes(data)


class SonyRetroTests(unittest.TestCase):
    def test_probes_bounds_and_discriminators(self):
        self.assertEqual(probe_sony_executable(elf(2, 0x00920000))["platform"], "ps2")
        self.assertIsNone(probe_sony_executable(elf(2)))
        self.assertFalse(probe_sony_executable(elf(2, 0x00920000)[:-1])["valid"])
        prx = elf(0xffa0)
        self.assertEqual(probe_sony_executable(prx)["platform"], "psp")
        pbp = b"\x00PBP" + struct.pack("<9I", 0x10000, *([40]*7), 40+len(prx)) + prx
        self.assertEqual(probe_sony_executable(pbp)["entry_file_offset"], 164)
        self.assertFalse(probe_sony_executable(pbp[:-1])["valid"])
        self.assertFalse(probe_sony_executable(psx([0], 0x80010004))["valid"])

    def test_reject_unknown_nontrivial_delay_slot_and_uninitialized(self):
        for words in ([0x8c020000, 0x03e00008, 0], [0x24020001, 0x03e00008, 0x24020002],
                      [0x24620001, 0x03e00008, 0], [0x24020001, 0x241f0000, 0x03e00008, 0]):
            with self.assertRaises(ValueError):
                recover_ps1_leaf_c(psx(words))

    @unittest.skipUnless(shutil.which("cc"), "requires native C compiler")
    def test_native_leaf_execution(self):
        source = recover_ps1_leaf_c(psx([0x3c021234, 0x34425678, 0x2442ffff, 0x03e00008, 0]))
        self.assertNotIn("switch", source)
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "proof.c", Path(tmp) / "proof"
            src.write_text(source + "int main(void) { return porttool_ps1_leaf() != 0x12345677; }")
            subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
