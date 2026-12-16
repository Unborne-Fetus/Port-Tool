import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from porttool.formats import FormatError, probe
from porttool.switch_container import probe_switch_container


def directory(magic, members):
    names = b""
    rows = b""
    data = b""
    for name, content in members:
        rows += struct.pack("<QQII", len(data), len(content), len(names), 0)
        if magic == b"HFS0":
            rows += bytes(40)
        names += name.encode() + b"\0"
        data += content
    table = struct.pack("<4sIII", magic, len(members), len(names), 0) + rows + names
    return table + data, len(table)


def make_xci(children):
    root, size = directory(b"HFS0", children)
    header = bytearray(0x200)
    header[0x100:0x104] = b"HEAD"
    struct.pack_into("<QQ", header, 0x130, len(header), size)
    return header + root


class SwitchContainerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.nsp = directory(b"PFS0", [("unit-test.nca", b"dummy"), ("test-only.tik", b"fake")])[0]
        self.partition = directory(b"HFS0", [("unit-test.nca", b"dummy"), ("fixture.nro", b"not an nro")])[0]

    def test_nsp_catalog_never_reads_member_payload(self):
        reads = []
        header_size = len(self.nsp) - 9
        def read(off, size):
            reads.append((off, size))
            self.assertLessEqual(off + size, header_size)
            return self.nsp[off:off + size]
        kind, catalog = probe_switch_container(read, len(self.nsp), self.nsp[:16])
        self.assertEqual(kind, "switch-nsp")
        self.assertEqual(catalog["member_types"], {"nca": 1, "entitlement": 1})
        self.assertFalse(catalog["playable"])
        self.assertFalse(catalog["content_opened"])
        self.assertEqual(len(reads), 3)

    def test_xci_catalog_keeps_partitions_bounded_and_classifies_labels_only(self):
        path = self.root / "extension-does-not-identify-it"
        path.write_bytes(make_xci([("secure", self.partition)]))
        image = probe(path)
        self.assertEqual(image.format, "switch-xci")
        self.assertEqual(image.architecture, "unknown")
        self.assertEqual(image.metadata["partitions"]["secure"]["member_types"],
                         {"nca": 1, "nro_named_member": 1})
        self.assertFalse(image.segments)
        self.assertFalse(image.assets)

    def test_nsp_bounds_reject_overlap_overflow_and_bad_name(self):
        for off, value, message in [
            (40, 0, "overlap"), (40, 2**64 - 1, "exceeds"),
            (4, 100000, "excessive"), (32, 2**31, "name"),
        ]:
            sample = bytearray(self.nsp)
            struct.pack_into("<Q" if off == 40 else "<I", sample, off, value)
            path = self.root / "bad.nsp"
            path.write_bytes(sample)
            with self.subTest(message=message), self.assertRaisesRegex(FormatError, message):
                probe(path)

    def test_xci_bounds_reject_incorrect_root_size_and_truncated_partition(self):
        xci = make_xci([("secure", self.partition)])
        struct.pack_into("<Q", xci, 0x138, 16)
        path = self.root / "bad.xci"
        path.write_bytes(xci)
        with self.assertRaisesRegex(FormatError, "declared region"):
            probe(path)
        path.write_bytes(make_xci([("secure", self.partition[:-1])]))
        with self.assertRaisesRegex(FormatError, "exceeds"):
            probe(path)

    def test_rejects_duplicate_unsafe_and_invalid_utf8_member_names(self):
        for names in (["A.nca", "a.NCA"], ["../game.nca"], ["evil\u007f"]):
            path = self.root / "bad.nsp"
            path.write_bytes(directory(b"PFS0", [(name, b"x") for name in names])[0])
            with self.subTest(names=names), self.assertRaises(FormatError):
                probe(path)
        path = self.root / "bad-encoding.nsp"
        path.write_bytes(directory(b"PFS0", [("okay", b"x")])[0].replace(b"okay", b"\xffkay"))
        with self.assertRaises(FormatError):
            probe(path)

    def test_cli_analyzes_and_early_rejects_recovery_and_build(self):
        sample = self.root / "fixture.nsp"
        sample.write_bytes(self.nsp)
        args = [sys.executable, "-m", "porttool", "--workspace", str(self.root / "work")]
        run = subprocess.run(args + ["analyze", str(sample)], capture_output=True, text=True, check=True)
        report = json.loads(run.stdout)
        self.assertEqual(report["image"]["format"], "switch-nsp")
        self.assertEqual(report["blockers"][0]["id"], "switch-container-only")
        self.assertEqual(report["stages"][2]["state"], "blocked")
        for action in ("recover", "build"):
            result = subprocess.run(args + [action, report["id"]], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cannot be recompiled or built", result.stderr)
