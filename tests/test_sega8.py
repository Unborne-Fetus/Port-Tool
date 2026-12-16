from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from porttool.sega8 import build_sega8
from sega8_fixture import controller_game


class Sega8BuildTest(unittest.TestCase):
    def setUp(self):
        self.workspace=TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root=Path(self.workspace.name)
    def write(self,contents,name="game.bin"):
        p=self.root/name;p.write_bytes(contents);return p

    def test_unreviewed_digest_stops_before_tool_execution(self):
        source=self.write(controller_game())
        with self.assertRaisesRegex(ValueError,"reviewed SHA-256"):
            build_sega8(source,"a"*64,self.root/"out","web","missing-compiler")
        self.assertFalse((self.root/"out").exists())

    def test_unsupported_control_flow_does_not_publish_partial_build(self):
        cc=shutil.which("cc")
        if not cc:
            self.skipTest("C executable unavailable")
        data=bytearray(controller_game())
        data[0]=0xe9 # JP (HL), no verified targets.
        path=self.write(data)
        with self.assertRaisesRegex(ValueError,"Strict Sega 8-bit flow"):
            build_sega8(path,sha256(data).hexdigest(),self.root/"out","web",cc)
        self.assertFalse((self.root/"out").exists())

    @unittest.skipUnless(os.getenv("PORTTOOL_SEGA8_WASM") and shutil.which("node"),"Set PORTTOOL_SEGA8_WASM to an installed Zig or WASM Clang")
    def test_both_roms_move_and_reach_goal_in_generated_wasm(self):
        compiler=os.environ["PORTTOOL_SEGA8_WASM"]
        for gg in (False,True):
            mode="gg" if gg else "sms"
            with self.subTest(platform=mode):
                path=self.write(controller_game(gg),mode+".bin")
                digest=sha256(path.read_bytes()).hexdigest()
                output=self.root/mode
                process=subprocess.run([sys.executable,"-m","porttool","build-sega8",str(path),str(output),
                        "--sha256",digest,"--target","web","--compiler",compiler],check=True,
                        capture_output=True,text=True)
                receipt=json.loads(process.stdout)
                self.assertFalse(receipt["cpu_interpreter"])
                self.assertGreater(receipt["translated_sites"],200)
                self.assertFalse(receipt["gameplay_verified"])
                subprocess.run(["node",str(Path(__file__).resolve().with_name("sega8_wasm.cjs")),
                    str(output/"game.wasm"),mode],check=True)


if __name__=="__main__":
    unittest.main()
