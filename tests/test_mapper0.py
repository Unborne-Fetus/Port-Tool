import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

from porttool.mapper0 import Mapper0Error,read_mapper0_cart


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Mapper0Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.zip=Path(self.temp.name)/"cart.zip"
        self.prg,self.chr,self.bios=bytes([0x02])*32768,bytes([0x34])*8192,b"synthetic"
        self.profile={"schema":"porttool.mapper0-chips/1",
                      "cart_sha256":digest(self.prg+self.chr),
                      "runtime_sha256":dict.fromkeys(("compiler","runtime","map","native_routines"),"0"*64),
                      "chips":[{"member":n,"role":r,"size":len(data),"sha256":digest(data)} for n,r,data in
                               [("u1","prg",self.prg),("u2","chr",self.chr),("u3","cabinet",self.bios)]]}
        self.archive([("u1",self.prg),("u2",self.chr),("u3",self.bios)])

    def archive(self, data):
        with zipfile.ZipFile(self.zip,"w") as archive:
            for name,payload in data:
                archive.writestr(name,payload)

    def test_exact_verified_chip_order(self):
        cart,checked=read_mapper0_cart(self.zip,self.profile)
        self.assertEqual(cart,self.prg+self.chr)
        self.assertEqual(len(checked),3)
        self.assertNotIn(self.bios, cart)

    def test_changed_chip_refused(self):
        self.archive([("u1",self.prg),("u2",self.chr),("u3",b"bad-bytes")])
        with self.assertRaisesRegex(Mapper0Error,"SHA-256 mismatch"):
            read_mapper0_cart(self.zip,self.profile)

    def test_case_ambiguous_member_refused(self):
        self.archive([("u1",self.prg),("U1",self.prg),("u2",self.chr),("u3",self.bios)])
        with self.assertRaisesRegex(Mapper0Error,"ambiguous"):
            read_mapper0_cart(self.zip,self.profile)

    def test_profile_path_traversal_refused(self):
        self.profile["chips"][0]["member"]="../u1"
        with self.assertRaisesRegex(Mapper0Error,"safe ZIP basenames"):
            read_mapper0_cart(self.zip,self.profile)

    def test_standard_build_dispatch_and_integrity_receipt(self):
        import sys
        from unittest.mock import patch
        from porttool.operations import perform, verify_build
        from porttool.projects import Workspace
        project=Workspace(Path(self.temp.name)/"work").create(self.zip)
        project.configure({"tools":{"node":sys.executable},
                           "runtime":{"source_dir":self.temp.name,"mapper0":{"profile":self.profile}}})

        def compile_local(archive, profile, runtime, target_path, target, log, **kwargs):
            self.assertTrue(archive.samefile(self.zip))
            self.assertEqual(profile,self.profile)
            self.assertEqual(target,"web")
            self.assertEqual(kwargs["node"],str(Path(sys.executable).resolve()))
            target_path.mkdir()
            (target_path/"game.wasm").write_bytes(b"synthetic")
            return {"files":["game.wasm"],"scope":"game-only"}

        with patch("porttool.mapper0.build_mapper0",side_effect=compile_local):
            result=perform(project,"build",{"target":"web"})
        self.assertEqual(result["backend"],"mapper0-static")
        self.assertEqual(result["state"],"compiled")
        self.assertFalse(result["gameplay_verified"])
        self.assertEqual(result["runtime_scope"],"game-only")
        self.assertEqual(verify_build(project)["artifact_count"],1)
        (project.root/result["artifacts"][0]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"changed since compilation"):
            verify_build(project)
