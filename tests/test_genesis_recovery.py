import hashlib
import json
import os
import unittest
import test_genesis as fixtures
from porttool.genesis import GenesisRecoveryError, recover_genesis


class GenesisRecoveryTest(unittest.TestCase):
    source=fixtures.GenesisTest.source

    @unittest.skipIf(os.name=="nt","Uses POSIX synthetic executable fixture")
    def test_strict_recovery_keeps_only_audit_on_rejected_code(self):
        source=self.source()
        root=source.parent
        executable=root/"strict-fixture"
        executable.write_text("""#!/bin/sh
[ "$6" = --fail-on-unsupported ] || exit 100
printf '// rejected partial code\n' > "$5/generated.c"
printf '# INTERIOR_UNRESOLVED 1 (test)\n# external_unresolved 0 (test)\n# unsupported 0 (test)\n' > "$5/fixture_dispatch_audit.log"
printf '   TOTAL 9\n[FunctionFinder] Jump-table discovery: unresolved=73\n'
exit 2
""")
        executable.chmod(0o700)
        config=root/"reviewed.toml"
        config.write_text("[game]\n")
        output=root/"recovery"
        with self.assertRaisesRegex(GenesisRecoveryError,"no-fallback gate"):
            recover_genesis(source,hashlib.sha256(source.read_bytes()).hexdigest(),executable,config,output)
        self.assertEqual([file.name for file in output.iterdir()],["porttool-genesis-audit.json"])
        audit=json.loads((output/"porttool-genesis-audit.json").read_text())
        self.assertEqual((audit["unsupported_events"],audit["unresolved_jump_sites"],audit["unresolved_interior_sites"]),(9,73,1))


    @unittest.skipIf(os.name=="nt","Uses POSIX synthetic executable fixture")
    def test_missing_markers_and_symlink_fail_closed(self):
        source=self.source()
        root=source.parent
        config=root/"ok.toml"
        config.write_text("[game]\n")
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        for tag,extra,last in [
            ("no-markers","",""),
            ("symlink",'ln -s "$1" "$5/unexpected"','printf "  TOTAL 0\\n"'),
        ]:
            with self.subTest(tag=tag):
                exe=root/("tool-"+tag)
                exe.write_text("""#!/bin/sh
for f in decls.h cycles.c layout.c dispatch.c part00.c; do
  printf '// fixture\n' > "$5/fixture_$f"
done
printf '# INTERIOR_UNRESOLVED 0 (test)\n# external_unresolved 0 (test)\n# unsupported 0 (test)\n' > "$5/fixture_dispatch_audit.log"
printf '[GenesisRecomp] Done. Output:\n[FunctionFinder] Jump-table discovery: unresolved=0\n[Codegen] Final function count after boundary splitting: 1\n'
"""+extra+"\n"+last+"\nexit 0\n")
                exe.chmod(0o700)
                with self.assertRaisesRegex(GenesisRecoveryError,"no-fallback gate"):
                    recover_genesis(source,digest,exe,config,root/("out-"+tag))
                self.assertEqual([f.name for f in (root/("out-"+tag)).iterdir()],["porttool-genesis-audit.json"])
