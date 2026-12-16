import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from porttool.ps1_frame import recover_ps1_frame_c


def executable(words):
    header = bytearray(2048)
    header[:8] = b"PS-X EXE"
    struct.pack_into("<4I", header, 16, 0x80010000, 0, 0x80010000, 4 * len(words))
    return header + struct.pack("<" + "I" * len(words), *words)


def ins(op, rs, rt, imm):
    return op << 26 | rs << 21 | rt << 16 | (imm & 65535)


def authored():
    # Read a digital controller's active-low Right bit through actual JOY MMIO,
    # then emit a GP0 monochrome variable-size rectangle of the selected color.
    words = [ins(15, 0, 8, 0x1f80), ins(9, 0, 9, 3), ins(41, 8, 9, 0x104a)]
    for idx, cmd in enumerate((1, 0x42, 0, 0, 0)):
        words += [ins(9, 0, 9, cmd), ins(40, 8, 9, 0x1040),
                  ins(36, 8, 10 if idx == 3 else 9, 0x1040), 0]
    words += [ins(41, 8, 0, 0x104a), ins(12, 10, 10, 0x20),
              ins(15, 0, 11, 0x6000), ins(13, 11, 11, 0x00f8),
              ins(5, 10, 0, 2), 0, ins(15, 0, 11, 0x60f8),
              ins(43, 8, 11, 0x1810), ins(15, 0, 11, 3), ins(13, 11, 11, 4),
              ins(43, 8, 11, 0x1810), ins(15, 0, 11, 2), ins(13, 11, 11, 3),
              ins(43, 8, 11, 0x1810), 0x03e00008, 0]
    return executable(words)


class PS1FrameTests(unittest.TestCase):
    def test_rejects_unsupported_paths(self):
        for words in ([ins(36, 0, 9, 0), ins(9, 0, 9, 1), 0x03e00008, 0],
                      [ins(4, 0, 0, -1), 0], [0xffffffff]):
            with self.assertRaises(ValueError):
                recover_ps1_frame_c(executable(words))

    @unittest.skipUnless(shutil.which("cc"), "requires native C compiler")
    def test_authored_psx_input_changes_framebuffer(self):
        src = recover_ps1_frame_c(authored())
        self.assertNotIn("switch", src)
        host = Path(__file__).with_name("ps1_demo_host.c").read_text()
        main = """
#include <stdio.h>
int main(int argc, char **argv) {
    struct ps1_demo s = {0};
    (void)argv;
    s.buttons = argc == 2 ? 0xffdf : 0xffff;
    if (ps1_frame(&s) || s.gp0_phase || s.selected) return 1;
    unsigned painted = 0;
    for (int y = 0; y < 16; y++)
        for (int x = 0; x < 16; x++)
            painted += s.pixel[y][x] != 0;
    printf("%u %06x %06x\\n", painted, s.pixel[3][4], s.pixel[2][4]);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path, binpath = Path(tmp) / "proof.c", Path(tmp) / "proof"
            path.write_text(src + host + main)
            subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", str(path), "-o", str(binpath)], check=True)
            self.assertEqual(subprocess.check_output([str(binpath)], text=True), "6 0000f8 000000\n")
            self.assertEqual(subprocess.check_output([str(binpath), "Right"], text=True), "6 f80000 000000\n")
