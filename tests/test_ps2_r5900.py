import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from porttool.ps2_r5900 import load_r5900_fixed_entry, recover_r5900_entry_c

RET = [0x03e00008, 0]


def image(words, flags=0x00920000, entry=0x00100000, perms=5):
    out = bytearray(128)
    out[:7] = b"\x7fELF\x01\x01\x01"
    struct.pack_into("<HHIIIIIHHHHHH", out, 16, 2, 8, 1, entry, 52, 0, flags,
                     52, 32, 1, 0, 0, 0)
    size = len(words) * 4
    struct.pack_into("<8I", out, 52, 1, len(out), 0x00100000, 0, size, size, perms, 4)
    return out + struct.pack("<" + "I"*len(words), *words)


class R5900ProofTests(unittest.TestCase):
    def test_loader_rejects_wrong_machine_flags_mappings_and_entry(self):
        valid = image([0x34020001] + RET)
        self.assertEqual(load_r5900_fixed_entry(valid)[:2], (0x00100000, 0x00100000))
        for payload in (image(RET, flags=0x00a20000), image(RET, entry=0x00100008),
                        image(RET, perms=7), valid[:-1]):
            with self.assertRaises(ValueError):
                load_r5900_fixed_entry(payload)

    def test_compiler_rejects_traps_vector_ra_and_non_nop_delay(self):
        for words in ([0x20020001] + RET, [0x4a000000] + RET, [0x341f0001] + RET,
                      [0x34020001, 0x03e00008, 0x34020002], [0x64420001] + RET):
            with self.assertRaises(ValueError):
                recover_r5900_entry_c(image(words))

    @unittest.skipUnless(shutil.which("cc"), "requires a native C compiler")
    def test_real_native_run_observes_64_bit_and_sign_extension(self):
        cases = [
            ([0x34020001, (2<<16)|(2<<11)|(8<<6)|0x3c, 0x6442ffff], 0xffffffffff),
            ([0x3c028000, 0x6442ffff], 0xffffffff7fffffff),
            ([0x3c028000, 0x2442ffff], 0x7fffffff),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path, exe = Path(tmp) / "proof.c", Path(tmp) / "proof"
            for words, expected in cases:
                source = recover_r5900_entry_c(image(words + RET))
                self.assertNotIn("switch", source)
                path.write_text(source + f"int main(void) {{ return porttool_r5900_leaf() != UINT64_C({expected}); }}")
                subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", str(path), "-o", str(exe)], check=True)
                subprocess.run([str(exe)], check=True)
