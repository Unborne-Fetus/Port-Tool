from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import warnings
from zlib import crc32
from zipfile import ZIP_DEFLATED, ZipFile

from porttool.arcade import assemble_z80


class ArcadeAssemblyTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.archive, self.layout, self.out = (root / name for name in ("set.zip", "map.json", "maps"))
        self.payload = {"a": bytes.fromhex("3e42 c30000"), "b": bytes.fromhex("af76"),
                        "c": bytes.fromhex("00 1801 f3 76")}
        self.chips = [{"cpu": cpu, "member": key, "address": addr, "size": len(self.payload[key]),
                       "sha256": sha256(self.payload[key]).hexdigest()}
                      for key, cpu, addr in (("a","main",0), ("b","main",16), ("c","aux",0))]
        self.write_layout()
        self.write_archive()

    def write_layout(self):
        self.layout.write_text(json.dumps({"schema": "porttool.arcade-z80-layout/1", "chips": self.chips}))

    def write_archive(self):
        with ZipFile(self.archive, "w", compression=ZIP_DEFLATED) as z:
            for key, payload in self.payload.items():
                z.writestr(key, payload)
            z.writestr("../unselected-never-extracted", b"outside")

    def test_load_distinct_cpu_address_spaces_and_preserve_gaps(self):
        run = subprocess.run([sys.executable, "-m", "porttool", "assemble-z80",
                              str(self.archive), str(self.layout), str(self.out)],
                             capture_output=True, text=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(result, json.loads((self.out / "chip-map.json").read_text()))
        self.assertFalse(result["states"]["gameplay_verified"])
        self.assertEqual(3, result["chips_verified"])
        self.assertEqual([[0, 5], [16, 18]], result["cpus"][1]["mapped_ranges"])
        main = (self.out / "cpu-main.bin").read_bytes()
        self.assertEqual(65536, len(main))
        self.assertEqual(self.payload["a"] + b"\xff" * 11 + self.payload["b"], main[:18])
        self.assertEqual(self.payload["c"], (self.out / "cpu-aux.bin").read_bytes()[:5])
        self.assertEqual({"cpu-main.bin", "cpu-aux.bin", "chip-map.json"}, {p.name for p in self.out.iterdir()})
        with self.assertRaisesRegex(ValueError, "new arcade"):
            assemble_z80(self.archive, self.layout, self.out)

    def test_legacy_catalog_pair_is_checked_and_records_sha256(self):
        self.chips[0].pop("sha256")
        self.chips[0].update(sha1=sha1(self.payload["a"]).hexdigest(), crc32="00000000")
        self.write_layout()
        with self.assertRaisesRegex(ValueError, "reviewed revision"):
            assemble_z80(self.archive, self.layout, self.out)
        self.chips[0]["crc32"] = f'{crc32(self.payload["a"]):08x}'
        self.write_layout()
        result = assemble_z80(self.archive, self.layout, self.out)
        self.assertEqual(sha256(self.payload["a"]).hexdigest(), result["chips"][0]["sha256"])

    def test_wrong_revision_missing_chip_and_non_zip_never_write_output(self):
        self.payload["c"] = b"wrong"
        self.write_archive()
        with self.assertRaisesRegex(ValueError, "reviewed revision"):
            assemble_z80(self.archive, self.layout, self.out)
        del self.payload["c"]
        self.write_archive()
        with self.assertRaisesRegex(ValueError, "Missing arcade program"):
            assemble_z80(self.archive, self.layout, self.out)
        self.archive.write_text("<html>download unavailable</html>")
        with self.assertRaisesRegex(ValueError, "Invalid or unsupported arcade ZIP"):
            assemble_z80(self.archive, self.layout, self.out)
        self.assertFalse(self.out.exists())

    def test_duplicate_program_and_overlapping_ranges_fail_closed(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with ZipFile(self.archive, "a") as z:
                z.writestr("c", self.payload["c"])
        with self.assertRaisesRegex(ValueError, "Duplicate verified member"):
            assemble_z80(self.archive, self.layout, self.out)
        self.chips[1]["address"] = 1
        self.write_layout()
        with self.assertRaisesRegex(ValueError, "Overlapping chip"):
            assemble_z80(self.archive, self.layout, self.out)
        self.assertFalse(self.out.exists())
