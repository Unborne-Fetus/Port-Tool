import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path

from porttool.formats import FormatError, probe


def fixture():
    h = bytearray(512)
    struct.pack_into("<I", h, 0, 0xea00002e)
    h[4:12] = bytes.fromhex("24ffae51699aa221")
    h[0xac:0xb0] = b"TEST"
    h[0xb2] = 0x96
    h[0xbd] = (-0x19-sum(h[0xa0:0xbd])) & 255
    return h


class GbaProbeTest(unittest.TestCase):
    def parse(self, data):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "renamed.bin"
            p.write_bytes(data)
            return probe(p)

    def test_valid_header_and_cautious_boot_map(self):
        image = self.parse(fixture())
        self.assertEqual((image.format, image.architecture, image.entry),
                         ("gba-rom", "arm", 0x08000000))
        self.assertEqual(image.metadata["reset_target"], 0x080000c0)
        self.assertEqual([(s.offset, s.size) for s in image.segments if s.executable], [(0, 4)])

    def test_invalid_checksum_and_branch_rejected(self):
        h = fixture()
        h[0xbd] ^= 1
        with self.assertRaisesRegex(FormatError, "checksum"):
            self.parse(h)
        h = fixture()
        struct.pack_into("<I", h, 0, 0xea000800)
        with self.assertRaisesRegex(FormatError, "outside"):
            self.parse(h)

    def test_missing_signature_not_recognized(self):
        h = fixture()
        h[4] ^= 1
        self.assertNotEqual(self.parse(h).format, "gba-rom")


@unittest.skipUnless(importlib.util.find_spec("capstone"), "Capstone not installed")
class GbaResetGraphTest(unittest.TestCase):
    def graph(self, data):
        from porttool.analysis import analyze
        with tempfile.TemporaryDirectory() as directory:
            rom=Path(directory)/"seed.bin"
            rom.write_bytes(data)
            return analyze(rom)["analysis"]["static_reset"]

    def test_adjacent_checked_pc_literal_identifies_thumb_target(self):
        data=fixture()
        struct.pack_into("<III",data,0xc0,0xe59f3000,0xe12fff13,0x08000101)
        struct.pack_into("<H",data,0x100,0x4770)
        graph=self.graph(data)
        self.assertEqual(graph["instructions"],{"arm":2,"thumb":1})
        self.assertEqual(graph["edges"],[{"from":0x080000c4,"to":0x08000100,
                                        "mode":"thumb","kind":"ROM literal and BX"}])
        self.assertEqual(graph["unresolved"],[])

    def test_unresolved_register_exchange_does_not_sweep_cartridge_data(self):
        data=fixture()
        struct.pack_into("<I",data,0xc0,0xe12fff12)
        graph=self.graph(data)
        self.assertEqual(graph["instructions"],{"arm":1,"thumb":0})
        self.assertIn("unresolved",graph["unresolved"][0]["reason"])
        self.assertEqual(graph["edges"],[])


    def test_arm_link_sequence_records_continuation_and_thumb_entry(self):
        data=fixture()
        struct.pack_into("<IIII",data,0xc0,0xe59f3008,0xe1a0e00f,0xe12fff13,0xe12fff1e)
        struct.pack_into("<I",data,0xd0,0x08000101)
        struct.pack_into("<H",data,0x100,0x4770)
        graph=self.graph(data)
        self.assertEqual(graph["instructions"],{"arm":4,"thumb":1})
        self.assertEqual([(e["to"],e["mode"]) for e in graph["edges"]],
                         [(0x08000100,"thumb"),(0x080000cc,"arm")])
