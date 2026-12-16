from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest

from porttool.formats import sha256
from porttool.runtime import stage_runtime


class RuntimeStagingTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.template = self.root / "template"
        self.overlay = "native/recompiled"
        old = self.template / self.overlay / "obsolete.c"
        old.parent.mkdir(parents=True)
        old.write_text("existing")
        (self.template / "CMakeLists.txt").write_text("project(Test)")
        (self.template / ".env").write_text("excluded")
        self.project_dir = self.root / "project"
        self.generated = self.project_dir / "run/code"
        self.code = self.generated / "chunks/example.c"
        self.code.parent.mkdir(parents=True)
        self.code.write_text("int answer(void) { return 42; }")
        self.manifest = self.project_dir / "run/files.json"
        self.manifest.write_text(json.dumps([{"path": "run/code/chunks/example.c",
            "size": self.code.stat().st_size, "sha256": sha256(self.code)}]))
        self.recovery = {"run_id": "run", "directory": "run/code",
                         "manifest": "run/files.json", "fallback_sites": 0}
        self.project = SimpleNamespace(root=self.project_dir, report=lambda:
            {"recovery": self.recovery, "source": {"sha256": "1" * 64}})
        self.out = self.root / "staged"

    def test_stage_skips_root_build_artifacts_not_nested_source(self):
        for folder in ("build/platform/upstream", "dist/web", "_build", ".cache/toolchains"):
            d=self.template/folder
            d.mkdir(parents=True)
            (d/"stale-program.wasm").write_bytes(b"stale")
        nested=self.template/"native/build"
        nested.mkdir(parents=True)
        (nested/"helper.c").write_text("int compiled_authored_source;")
        stage_runtime(self.project,self.template,self.overlay,self.out)
        for folder in ("build","dist","_build",".cache"):
            self.assertFalse((self.out/folder).exists(),folder)
            self.assertTrue((self.template/folder).exists(),folder)
        self.assertEqual((self.out/"native/build/helper.c").read_text(),"int compiled_authored_source;")

    def test_stage_replaces_only_generated_copy(self):
        receipt = stage_runtime(self.project, self.template, self.overlay, self.out)
        self.assertEqual(receipt["files"], 1)
        self.assertFalse(receipt["gameplay_verified"])
        self.assertEqual((self.out / self.overlay / "chunks/example.c").read_bytes(), self.code.read_bytes())
        self.assertFalse((self.out / self.overlay / "obsolete.c").exists())
        self.assertFalse((self.out / ".env").exists())
        self.assertTrue((self.template / self.overlay / "obsolete.c").is_file())

    def test_rejects_unresolved_and_edited_recovery(self):
        self.recovery["fallback_sites"] = 1
        with self.assertRaisesRegex(ValueError, "fallback"):
            stage_runtime(self.project, self.template, self.overlay, self.out)
        self.recovery["fallback_sites"] = 0
        self.code.write_text("tampered")
        with self.assertRaisesRegex(ValueError, "manifest"):
            stage_runtime(self.project, self.template, self.overlay, self.out)
        self.assertFalse(self.out.exists())

    def test_no_overlay_escape_or_overwrite(self):
        with self.assertRaises(ValueError):
            stage_runtime(self.project, self.template, "../other", self.out)
        with self.assertRaises(ValueError):
            stage_runtime(self.project, self.template, self.overlay, self.template)
        self.out.mkdir()
        (self.out / "preserve").touch()
        with self.assertRaises(ValueError):
            stage_runtime(self.project, self.template, self.overlay, self.out)
        self.assertTrue((self.out / "preserve").is_file())

    def test_hash_bound_adapter_stages_include_and_exact_replacement(self):
        self.code.write_bytes(b'#include "recomp.h"\r\nint answer(void) { return 42; }\r\n')
        original = self.generated / "recomp_overlays.inl"
        original.write_bytes(b"/* Generated interface. */\n")
        reviewed = self.template / self.overlay / "recomp_overlays.inl"
        reviewed.write_bytes(b"/* Reviewed host interface. */\n")
        self.manifest.write_text(json.dumps([{"path": p.relative_to(self.project_dir).as_posix(),
            "size": p.stat().st_size, "sha256": sha256(p)} for p in [self.code, original]]))
        adapter = {"source_sha256": "1" * 64,
                   "c_include": {"after": "recomp.h", "add": "funcs.h"},
                   "replacements": {"recomp_overlays.inl": {"recovered_sha256": sha256(original),
                                               "reviewed_sha256": sha256(reviewed)}}}
        for key, value in (("source_sha256", "2" * 64), ("unexpected_program", "run.sh")):
            with self.assertRaises(ValueError):
                stage_runtime(self.project, self.template, self.overlay, self.out,
                              dict(adapter, **{key: value}))
            self.assertFalse(self.out.exists())
        good = reviewed.read_bytes()
        reviewed.write_bytes(b"edited after review")
        with self.assertRaisesRegex(ValueError, "template bytes"):
            stage_runtime(self.project, self.template, self.overlay, self.out, adapter)
        self.assertFalse(self.out.exists())
        reviewed.write_bytes(good)
        receipt = stage_runtime(self.project, self.template, self.overlay, self.out, adapter)
        result = self.out / self.overlay / "chunks/example.c"
        self.assertEqual(result.read_bytes(), self.code.read_bytes().replace(
            b'#include "recomp.h"\r\n', b'#include "recomp.h"\r\n#include "funcs.h"\r\n'))
        self.assertEqual((self.out / self.overlay / "recomp_overlays.inl").read_bytes(), good)
        self.assertEqual(receipt["adapter"]["output_sha256"]["chunks/example.c"], sha256(result))
        self.assertEqual(original.read_bytes(), b"/* Generated interface. */\n")

    def test_adapter_refuses_missing_include_anchor(self):
        adapter = {"source_sha256": "1" * 64,
                   "c_include": {"after": "recomp.h", "add": "funcs.h"}}
        with self.assertRaisesRegex(ValueError, "exactly one"):
            stage_runtime(self.project, self.template, self.overlay, self.out, adapter)
        self.assertFalse(self.out.exists())
