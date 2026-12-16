from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from porttool.arcade import assemble_z80
from porttool.z80 import inspect_z80


class Z80FlowTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.out = self.root / "maps"

    def load(self, chips):
        layout = self.root / "layout.json"
        archive = self.root / "board.zip"
        defs = []
        with ZipFile(archive, "w") as z:
            for address, code in chips.items():
                name = f"chip-{address:x}"
                data = bytes.fromhex(code)
                defs.append({"cpu": "main", "member": name, "address": address,
                             "size": len(data), "sha256": sha256(data).hexdigest()})
                z.writestr(name, data)
        layout.write_text(json.dumps({"schema": "porttool.arcade-z80-layout/1", "chips": defs}))
        assemble_z80(archive, layout, self.out)

    def test_actual_cli_recovers_static_paths_without_running_code(self):
        # LD A,n; JR NZ,skip; CALL routine; JP (HL); ...
        self.load({0: "3e11 2004 cd1000 00 e9", 16: "dd210020 ed430020 c9"})
        run = subprocess.run([sys.executable, "-m", "porttool", "inspect-z80",
                              str(self.out), "main", "--entry", "0x0"],
                             capture_output=True, text=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual([0,2,4,7,8,16,20,24], [n["address"] for n in result["instructions"]])
        by_address = {n["address"]: n for n in result["instructions"]}
        self.assertEqual([{"kind":"branch","address":8},{"kind":"next","address":4}],
                         by_address[2]["edges"])
        self.assertEqual([{"kind":"call","address":16},{"kind":"next","address":7}],
                         by_address[4]["edges"])
        self.assertEqual(4, by_address[16]["size"])
        self.assertEqual(4, by_address[20]["size"])
        self.assertEqual([{"address": 8, "reason": "register-indirect jump"}], result["unresolved"])
        self.assertFalse(result["compiled"])
        self.assertFalse(result["gameplay_verified"])

    def test_signed_wrap_interrupt_exit_and_unmapped_edge_are_explicit(self):
        self.load({0: "c39000", 16: "ed4d", 65534: "18fe"})
        result = inspect_z80(self.out, "main", [0, 16, 65534])
        self.assertEqual([{"address":144,"reason":"target outside mapped ROM chips"}],
                         result["unresolved"])
        self.assertEqual([{"kind":"jump","address":65534}], result["instructions"][-1]["edges"])
        self.assertEqual([], result["instructions"][1]["edges"])
        self.assertTrue(inspect_z80(self.out, "main", [0], 1)["limit_reached"])

    def test_conflicting_targets_and_unreviewed_prefix_are_not_guessed(self):
        self.load({0:"c30100", 32:"fd00", 48:"ed"})
        r = inspect_z80(self.out, "main", [0,32,48])
        self.assertCountEqual([{"address":1,"reason":"target within another instruction"},
                               {"address":32,"reason":"undocumented or redundant opcode prefix"},
                               {"address":48,"reason":"instruction crosses into unmapped bytes"}],r["unresolved"])
        (self.out/"cpu-main.bin").write_bytes(b"\xff" * 65536)
        with self.assertRaisesRegex(ValueError,"assembly receipt"):
            inspect_z80(self.out,"main",[0])

    def test_opt_in_index_halves_are_separate_from_redundant_prefixes(self):
        self.load({0:"dd6f fd2e07 dd85 dd00"})
        baseline = inspect_z80(self.out, "main", [0])
        self.assertEqual(0, baseline["instruction_count"])
        trained = inspect_z80(self.out, "main", [0], index_halves=True)
        self.assertEqual([(0,2),(2,3),(5,2)], [(n["address"],n["size"]) for n in trained["instructions"]])
        self.assertEqual([{"address":7,"reason":"undocumented or redundant opcode prefix"}],trained["unresolved"])

    def test_reviewed_little_endian_word_table_adds_separate_entries(self):
        self.load({0:"e9",16:"c9",32:"76",64:"100020001000",80:"f0ff"})
        r=inspect_z80(self.out,"main",[0],word_tables=[(64,3)])
        self.assertEqual([16,32,16],r["reviewed_tables"][0]["entries"])
        self.assertEqual([0,16,32],[i["address"] for i in r["instructions"]])
        with self.assertRaisesRegex(ValueError,"points outside"):
            inspect_z80(self.out,"main",[0],word_tables=[(80,1)])
        with self.assertRaisesRegex(ValueError,"table is outside"):
            inspect_z80(self.out,"main",[0],word_tables=[(64,128)])


    def test_reviewed_halt_resume_is_static_but_requires_real_interrupt(self):
        self.load({0:"76 3e42 c9",8:"3e76 c9",16:"76"})
        stock=inspect_z80(self.out,"main",[0,8])
        self.assertIn({"address":0,"reason":"halt resumes through hardware interrupt"},stock["unresolved"])
        reviewed=inspect_z80(self.out,"main",[0,8],halt_resumes=[0])
        self.assertEqual([{"kind":"interrupt-resume","address":1}],reviewed["instructions"][0]["edges"])
        self.assertEqual([0,1,3,8,10],[n["address"] for n in reviewed["instructions"]])
        self.assertEqual([0],reviewed["reviewed_halt_resumes"])
        self.assertFalse(reviewed["gameplay_verified"])
        for bad in ([16],[2],[False],[0,0]):
            with self.assertRaisesRegex(ValueError,"mapped HALT"):
                inspect_z80(self.out,"main",[0,8],halt_resumes=bad)
        with self.assertRaisesRegex(ValueError,"instruction boundary"):
            inspect_z80(self.out,"main",[0,8],halt_resumes=[9])
