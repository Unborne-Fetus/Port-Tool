import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from porttool.psp_fixed import load_psp_fixed_elf, recover_psp_fixed_entry_c


def op(code, rs, rt, imm):
    return code << 26 | rs << 21 | rt << 16 | (imm & 65535)


def elf(words):
    data = bytearray(0x200)
    data[:7] = b"\x7fELF\x01\x01\x01"
    struct.pack_into("<HHIIIIIHHHHHH", data, 16, 2, 8, 1, 0x08800000, 52, 0,
                     0x00a20000, 52, 32, 2, 0, 0, 0)
    struct.pack_into("<8I", data, 52, 1, 0x100, 0x08800000, 0, 4*len(words), 4*len(words), 5, 0x100)
    struct.pack_into("<8I", data, 84, 1, 0x180, 0x08801000, 0, 4, 8, 6, 0x80)
    struct.pack_into("<" + "I"*len(words), data, 0x100, *words)
    data[0x180:0x184] = b"\x12\x34\x56\x78"
    return data


def fixture():
    # Load ELF initialized data, add one, set BSS, extract eight bits from the resulting word.
    ext = 31 << 26 | 9 << 21 | 2 << 16 | 7 << 11 | 16 << 6
    return elf([op(15, 0, 8, 0x0880), op(13, 8, 8, 0x1000), op(35, 8, 9, 0),
                op(9, 9, 9, 1), op(43, 8, 9, 4), ext, 0x03e00008, 0])


class PSPFixedTests(unittest.TestCase):
    def test_loader_fail_closed(self):
        valid = fixture()
        entry, segments = load_psp_fixed_elf(valid)
        self.assertEqual((entry, segments[1][1]), (0x08800000, 8))
        for offset, invalid in [(16, 0xffa0), (24, 0x08801000), (88, 0x10000),
                                (92, 0x08800000), (108, 7), (112, 0x10000)]:
            bad = bytearray(valid)
            struct.pack_into("<H" if offset == 16 else "<I", bad, offset, invalid)
            with self.assertRaises(ValueError):
                load_psp_fixed_elf(bad)

    def test_compiler_rejects_syscalls_and_unsafe_memory(self):
        for words in ([0xc], [op(35, 8, 9, 0)], [op(15, 0, 8, 0x0880), op(43, 8, 0, 0)]):
            with self.assertRaises(ValueError):
                recover_psp_fixed_entry_c(elf(words))

    @unittest.skipUnless(shutil.which("cc"), "requires a native C compiler")
    def test_authored_elf_reads_initialized_data_writes_bss_and_executes_ext(self):
        source = recover_psp_fixed_entry_c(fixture())
        self.assertNotIn("switch", source)
        check = """
int main(void) {
    if (psp_data_1[4] || psp_data_1[7]) return 1;
    if (porttool_psp_entry() != 0x56) return 2;
    return psp_data_1[4] != 0x13 || psp_data_1[5] != 0x34 ||
           psp_data_1[6] != 0x56 || psp_data_1[7] != 0x78;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path, executable = Path(tmp) / "proof.c", Path(tmp) / "proof"
            path.write_text(source + check)
            subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", str(path), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)
