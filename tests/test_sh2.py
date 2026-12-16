import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from porttool.sh2 import emit_leaf

# ADD #-1,R0; CMP/EQ R1,R0; BF +1; MOV #-128,R0; RTS; NOP.
# The success branch returns -128, and the other branch exercises wraparound.
PROGRAM = bytes.fromhex("70ff 3010 8b00 e080 000b 0009")


class SH2Tests(unittest.TestCase):
    def test_successful_static_source_contains_no_opcode_dispatch(self):
        code, metadata = emit_leaf(PROGRAM)
        self.assertIn("if (!*t) goto loc_0008", code)
        self.assertNotIn("switch", code)
        self.assertEqual(metadata["stage"], "static-leaf-source")
        self.assertFalse(metadata["playable"])

    def test_fail_closed_on_unsupported_flow(self):
        for image, message in [
            ("a000 0009", "Unsupported"),
            ("8bfe 000b 0009", "backward"),
            ("000b e001", "delay slot"),
            ("8b01 000b 0009 0009", "leaves image"),
            ("8b00 000b 0009", "delay slot"),
        ]:
            with self.subTest(image=image), self.assertRaisesRegex(ValueError, message):
                emit_leaf(bytes.fromhex(image))

    @unittest.skipUnless(shutil.which("cc"), "native C compiler unavailable")
    def test_entry_point_compiles_and_executes_both_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image, source, test, exe = (folder / p for p in ("leaf.bin", "leaf.c", "test.c", "test"))
            image.write_bytes(PROGRAM)
            run = subprocess.run([sys.executable, "-m", "porttool.sh2", str(image),
                                  str(source), "--entry", "0"], capture_output=True, text=True, check=True)
            self.assertFalse(json.loads(run.stdout)["playable"])
            test.write_text(
                "#include <stdint.h>\n"
                "uint32_t porttool_sh2_leaf(uint32_t r[16], uint8_t *t);\n"
                "int main(void) { uint32_t r[16]={5,4}; uint8_t t=0;\n"
                "if(porttool_sh2_leaf(r,&t)!=UINT32_C(4294967168) || t!=1) return 1;\n"
                "r[0]=0; return porttool_sh2_leaf(r,&t)==UINT32_MAX && t==0 ? 0 : 2; }\n",
                encoding="utf-8",
            )
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(source),
                            str(test), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
