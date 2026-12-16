import importlib.util
from pathlib import Path
import tempfile
import unittest

from porttool.formats import extract_member, probe
from porttool.sevenzip import MAGIC, SevenZipError


@unittest.skipUnless(importlib.util.find_spec("py7zr"), "Optional archives dependency")
class SevenZipTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "renamed-input.bin"

    def pack(self, entries):
        import py7zr
        with py7zr.SevenZipFile(self.archive, "w") as archive:
            for name, data in entries:
                archive.writestr(data, name)

    def test_inventories_binary_and_extracts_only_selected_nested_member(self):
        self.pack([("nested/cart.gba", b"private-test-bytes"), ("other.txt", b"not extracted")])
        self.assertEqual(self.archive.read_bytes()[:len(MAGIC)], MAGIC)
        image = probe(self.archive)
        self.assertEqual(image.format, "7z")
        self.assertEqual({entry["path"] for entry in image.assets}, {"nested/cart.gba", "other.txt"})
        target = self.root / "custom" / "cart.bin"
        self.assertEqual(extract_member(self.archive, "nested/cart.gba", target), target)
        self.assertEqual(target.read_bytes(), b"private-test-bytes")
        self.assertFalse((target.parent / "other.txt").exists())

    def test_existing_file_and_unsafe_or_ambiguous_names_are_rejected(self):
        self.pack([("game.bin", b"first"), ("Game.bin", b"second"), ("clean.bin", b"third")])
        target = self.root / "keep.bin"
        target.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "safe"):
            extract_member(self.archive, "../clean.bin", target)
        with self.assertRaisesRegex(SevenZipError, "unambiguous"):
            extract_member(self.archive, "game.bin", target)
        with self.assertRaisesRegex(SevenZipError, "already exists"):
            extract_member(self.archive, "clean.bin", target)
        self.assertEqual(target.read_bytes(), b"existing")

    def test_bad_archive_refused_without_output(self):
        self.archive.write_bytes(MAGIC + b"truncated")
        target = self.root / "must-not-exist.bin"
        with self.assertRaises(ValueError):
            extract_member(self.archive, "game.bin", target)
        self.assertFalse(target.exists())
