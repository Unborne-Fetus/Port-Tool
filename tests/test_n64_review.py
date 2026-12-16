from pathlib import Path
import tempfile
import unittest

from porttool.n64 import reviewed_exclusions


class N64ReviewedExclusionsTests(unittest.TestCase):
    def test_reviewed_symbols_tied_to_source_and_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"symbols.toml"
            path.write_text('[[section]]\nfunctions = [{name="specimen"}]\n')
            digest = "a" * 64
            good = {"source_sha256": digest, "symbols": {"specimen": "Host reports unsupported operation"}}
            self.assertEqual(reviewed_exclusions(good, digest, path), good["symbols"])
            self.assertEqual(reviewed_exclusions(None, digest, path), {})
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                reviewed_exclusions(good, "f" * 64, path)
            with self.assertRaisesRegex(ValueError, "symbol map"):
                reviewed_exclusions({**good, "symbols": {"unrelated": "Reason"}}, digest, path)
            with self.assertRaisesRegex(ValueError, "justification"):
                reviewed_exclusions({**good, "symbols": {"specimen": " "}}, digest, path)
