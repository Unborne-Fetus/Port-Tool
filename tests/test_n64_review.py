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


class N64StaticOptionsTests(unittest.TestCase):
    def test_renders_only_source_bound_aligned_programs(self):
        from copy import deepcopy
        import tomllib
        from porttool.n64 import reviewed_static_options, rsp_recompile_config
        digest = "b" * 64
        spec = {"text_offset": 4096, "text_address": 0x04001080, "text_size": 64,
                "function": "audio_1", "targets": [0x1080, 0x1088]}
        plan = {"source_sha256": digest, "use_absolute_symbols": True, "rsp": [spec]}
        self.assertEqual(reviewed_static_options(plan, digest, 8192), plan)
        self.assertEqual(reviewed_static_options(None, digest, 8192), {})
        document = tomllib.loads(rsp_recompile_config(Path("test input.z64"), Path("test output.cpp"), spec))
        self.assertEqual(document, {
            "rom_file_path": "test input.z64", "output_file_path": "test output.cpp",
            "output_function_name": "audio_1", "text_offset": 4096, "text_size": 64,
            "text_address": 0x04001080, "extra_indirect_branch_targets": [0x1080, 0x1088],
        })
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            reviewed_static_options(plan, "c" * 64, 8192)
        with self.assertRaisesRegex(ValueError, "boolean"):
            reviewed_static_options({**plan, "use_absolute_symbols": 1}, digest, 8192)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            reviewed_static_options({**plan, "rsp": [spec, {**spec, "function": "Audio_1"}]}, digest, 8192)
        for key, val in (("function", "../escape"), ("text_size", 65),
                         ("text_offset", 8192), ("text_address", 0x04000000),
                         ("targets", [0x1081]), ("targets", [0x1080, 0x1080]),
                         ("targets", [0x10c0]), ("output_file_path", "/tmp/no")):
            with self.subTest(key=key, val=val), self.assertRaises(ValueError):
                bad = deepcopy(plan)
                bad["rsp"][0][key] = val
                reviewed_static_options(bad, digest, 8192)
