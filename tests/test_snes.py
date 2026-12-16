import tempfile
import unittest
from pathlib import Path
from porttool.formats import probe

class SnesProbeTests(unittest.TestCase):
    def identify(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"input.bin"
            path.write_bytes(data)
            return probe(path)

    def test_declared_lorom_with_copier_header(self):
        bank=bytearray(0x8000)
        bank[0x10]=0x78
        bank[0x7fc0:0x7fc4]=b"TEST"
        bank[0x7fd5]=0x20
        bank[0x7fdc:0x7fe0]=bytes.fromhex("cb ed 34 12")
        bank[0x7ffc:0x7ffe]=b"\x10\x80"
        result=self.identify(bytes(512)+bank)
        self.assertEqual(result.architecture,"65c816")
        self.assertEqual(result.entry,0x8010)
        self.assertEqual(result.metadata["mapping"],"LoROM")
        self.assertEqual(result.metadata["reset_candidates"][0]["file_offset"],0x210)

    def test_mirrored_blank_headers_preserve_ambiguity(self):
        bank=bytearray(0x8000)
        bank[0x10:0x13]=b"\x78\x18\xfb"
        bank[0x7ffc:0x7ffe]=b"\x10\x80"
        result=self.identify(bank + bank)
        self.assertEqual(result.metadata["mapping"],"undetermined")
        self.assertEqual([x["file_offset"] for x in result.metadata["reset_candidates"]],[0x10,0x8010])
        self.assertEqual(result.metadata["duplicated_32k_bank_pairs"],1)
        repeated=self.identify(bank * 4)
        self.assertEqual(repeated.metadata["identical_image_half_bytes"],0x10000)
        bank2=bank.copy();bank2[0x4000]=0xAB
        self.assertEqual(self.identify(bank + bank2).format,"unknown")
        self.assertEqual(self.identify(bytes(0x10000)).format,"unknown")

    def test_declared_hirom(self):
        rom=bytearray(0x10000)
        rom[0x8010]=0x78
        rom[0xffc0:0xffc4]=b"TEST"
        rom[0xffd5]=0x21
        rom[0xffdc:0xffe0]=bytes.fromhex("cb ed 34 12")
        rom[0xfffc:0xfffe]=b"\x10\x80"
        self.assertEqual(self.identify(rom).metadata["mapping"],"HiROM")

    def test_explicit_mirror_normalization_preserves_source_and_validates_all_banks(self):
        from hashlib import sha256
        from porttool.formats import FormatError
        from porttool.snes import normalize_proven_mirrors
        bank=bytearray(0x8000)
        bank[0x10:0x13]=b"\x78\x18\xfb"
        bank[0x7ffc:0x7ffe]=b"\x10\x80"
        original=bank * 128
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/"source"
            destination=Path(folder)/"ready"
            source.write_bytes(original)
            receipt=normalize_proven_mirrors(source,destination)
            self.assertEqual(source.read_bytes(),original)
            self.assertEqual(receipt["output_sha256"],sha256(bank*32).hexdigest())
            self.assertFalse(receipt["gameplay_verified"])
            with self.assertRaises(FileExistsError):
                normalize_proven_mirrors(source,destination)
            changed=original.copy()
            changed[0x18000]=changed[0x218000]=1
            source.write_bytes(changed)
            missing=Path(folder)/"not-created"
            with self.assertRaisesRegex(FormatError,"every bank"):
                normalize_proven_mirrors(source,missing)
            self.assertFalse(missing.exists())
