from pathlib import Path
import tempfile
import unittest
from porttool.powerpc import CACHE, lower_static_gekko, stage_support


class StaticGekkoTests(unittest.TestCase):
    def test_lowering_preserves_semantics_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"chunk.c"
            words = [0x7C6802A6, 0x7C6803A6, 0x7C0018AC, 0x00000000, 0x7C2018AC, 0x7C0018AD]
            path.write_text("".join(f"    ppc_fallback_instruction(ctx, 0x{w:08X}u, 0x{0x80003140+i*4:08X}u);\n" for i, w in enumerate(words)))
            sites = lower_static_gekko(Path(tmp))
            text = path.read_text()
            self.assertEqual([x["cycles"] for x in sites], [1, 2, 5])
            self.assertIn("ctx->gpr[3] = ppc_mfspr(ctx, 8, 0x80003140u);", text)
            self.assertIn("ppc_mtspr(ctx, 8, ctx->gpr[3], 0x80003144u);", text)
            self.assertIn("PPC_CACHE_DCBF, 0u + ctx->gpr[3]", text)
            self.assertIn("if (!ctx->exception) ctx->pc = 0x8000314Cu;", text)
            self.assertEqual(text.count("ppc_fallback_instruction"), 3)
            self.assertEqual(lower_static_gekko(Path(tmp)), [])

    def test_explicit_runtime_stages_only_expected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"input"
            (source/"cpu").mkdir(parents=True)
            (source/"common").mkdir()
            (source/"cpu/cpu.c").write_text("test")
            (source/"common/types.h").write_text("test")
            (source/"cpu/cpu.h").write_text("invalid")
            (source/"credential.txt").write_text("never copy")
            dest = Path(tmp)/"staged"
            with self.assertRaisesRegex(ValueError, "SPR and cache"):
                stage_support(str(source), dest)
            (source/"cpu/cpu.h").write_text("ppc_mfspr ppc_mtspr ppc_cache_control "+" ".join(x[0] for x in CACHE.values()))
            stage_support(str(source), dest)
            self.assertEqual((dest/"cpu/cpu.c").read_text(), "test")
            self.assertFalse((dest/"credential.txt").exists())
