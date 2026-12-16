import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

from porttool.analysis import analyze
from porttool.formats import FormatError, probe


class GenesisTest(unittest.TestCase):
    def source(self, reset=0x200, header=b"SEGA MEGA DRIVE ", sp=0):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path=Path(directory.name)/"unrelated.rom"
        image=bytearray(0x800)
        struct.pack_into(">II",image,0,sp,reset)
        image[0x100:0x110]=header
        image[0x150:0x154]=b"TEST"
        struct.pack_into(">II",image,0x1a0,0,0x7ff)
        image[0x1f0:0x1f3]=b"JUE"
        image[0x200:0x212]=bytes.fromhex("61024e714eb90000030860024ef900000400")
        path.write_bytes(image)
        return path

    def test_detect_raw_header_vector_without_extension_or_stack(self):
        image=probe(self.source())
        self.assertEqual((image.format,image.architecture,image.platform),("genesis-rom","m68k","genesis"))
        self.assertEqual(image.entry,0x200)
        self.assertEqual(image.metadata["initial_stack"],0)
        self.assertEqual(image.metadata["region"],"JUE")
        self.assertEqual(image.segments[0].offset,0x200)

    def test_reject_invalid_reset_or_out_of_bounds(self):
        for reset in (0x101,0x201,0x800):
            with self.subTest(reset=reset), self.assertRaises(FormatError):
                probe(self.source(reset))

    def test_do_not_classify_32x_as_plain_genesis(self):
        self.assertNotEqual(probe(self.source(header=b"SEGA 32X        ")).format,"genesis-rom")

    @unittest.skipUnless(importlib.util.find_spec("capstone"),"Capstone not installed")
    def test_decode_direct_68000_branches_and_absolute_calls(self):
        info=analyze(self.source())
        edges={(e["from"],e["to"],e["kind"]) for e in info["analysis"]["edges"]}
        self.assertIn((0x200,0x204,"call"),edges)
        self.assertIn((0x204,0x308,"call"),edges)
        self.assertIn((0x20a,0x20e,"branch"),edges)
        self.assertIn((0x20c,0x400,"branch"),edges)
