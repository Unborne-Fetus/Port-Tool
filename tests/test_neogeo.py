import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from porttool.neogeo import load_fixed_program


class NeoGeoProgramTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.archive = self.folder / "unlabeled.zip"
        self.header = bytes(0x80)
        self.code = bytes.fromhex("70014e75")
        swapped = bytes.fromhex("0170754e")
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("a", self.header)
            archive.writestr("b", swapped)
        self.recipe = {
            "schema": "neogeo-p-fixed-v1", "entry": 0x80,
            "loads": [
                {"member": "a", "sha256": hashlib.sha256(self.header).hexdigest(),
                 "offset": 0, "size": 0x80, "encoding": "big-endian"},
                {"member": "b", "sha256": hashlib.sha256(swapped).hexdigest(),
                 "offset": 0x80, "size": 4, "encoding": "word-swapped"},
            ],
        }

    def test_reconstructs_big_endian_code_and_cli_reports_only_verified_stage(self):
        self.recipe["loads"].reverse()
        image, result = load_fixed_program(self.archive, self.recipe)
        self.assertEqual(image, self.header + self.code)
        self.assertEqual(result["reviewed_entry"], 0x80)
        self.assertEqual(result["sha256"], hashlib.sha256(image).hexdigest())
        path = self.folder / "recipe.json"
        path.write_text(json.dumps(self.recipe), encoding="utf-8")
        run = subprocess.run([sys.executable, "-m", "porttool", "inspect-neogeo-program",
                              str(self.archive), str(path)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), result)
        self.assertFalse(result["playable"])

    def test_fails_closed_without_exact_hash(self):
        self.recipe["loads"][0]["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            load_fixed_program(self.archive, self.recipe)

    def test_rejects_banked_or_overlapping_or_sparse_load(self):
        for address, message in [(0x100000, "fixed"), (0x40, "Overlapping"), (0x84, "contiguous")]:
            self.recipe["loads"][1]["offset"] = address
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, message):
                load_fixed_program(self.archive, self.recipe)

    def test_rejects_outside_entry(self):
        self.recipe["entry"] = 0x84
        with self.assertRaisesRegex(ValueError, "reviewed entry"):
            load_fixed_program(self.archive, self.recipe)
