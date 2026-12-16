import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
import zipfile
from porttool.formats import probe, FormatError, canonical_n64, extract_member, sha256
from porttool.analysis import analyze
from porttool.projects import Workspace
from porttool.operations import perform, run_task
from porttool.handoff import packet, template
from porttool.server import make_server
from fixtures import dol,n64,elf64,pe64,disc


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def file(self,name,data):
        p=self.root/name;p.write_bytes(data);return p

    def test_formats_and_n64_orders(self):
        for order in ("z64","v64","n64"):
            path=self.file(order,n64(order));image=probe(path)
            self.assertEqual(image.entry,0x80000400);self.assertEqual(image.metadata["byte_order"],order)
            self.assertEqual(canonical_n64(path.read_bytes(),order),n64())
        self.assertEqual(probe(self.file("a.elf",elf64())).architecture,"x86_64")
        self.assertEqual(probe(self.file("a.exe",pe64())).entry,0x140001000)
        self.assertEqual(probe(self.file("a.dol",dol())).entry,0x80003100)
        self.assertEqual(probe(self.file("unknown",b"ordinary file")).format,"unknown")

    def test_disc_asset_inventory_and_extraction(self):
        path=self.file("disc.gcm",disc());image=probe(path)
        self.assertEqual(image.assets,[{"path":"data.bin","offset":0x900,"size":4}])
        p=Workspace(self.root/"work").create(path)
        out=perform(p,"assets");self.assertEqual((p.root/out["directory"]/"data.bin").read_bytes(),b"TEST")

    def test_truncated_and_malformed_containers(self):
        for name,data in [("elf",b"\x7fELF"),("pe",b"MZ"),("rom",bytes.fromhex("80371240"))]:
            with self.assertRaises(FormatError):probe(self.file(name,data))
        bad=bytearray(elf64());struct.pack_into("<Q",bad,64+8,0xffffff00)
        with self.assertRaises(FormatError):probe(self.file("badelf",bad))
        bad=bytearray(disc());struct.pack_into(">I",bad,0x800+8,9999999)
        with self.assertRaises(FormatError):probe(self.file("baddisc",bad))

    def test_archive_traversal_and_overwrite_are_rejected(self):
        path=self.root/"input.zip"
        with zipfile.ZipFile(path,"w") as z:z.writestr("../escape",b"BAD");z.writestr("good/test.dol",dol())
        with self.assertRaises(FormatError):extract_member(path,"../escape",self.root/"bad")
        out=extract_member(path,"good/test.dol",self.root/"extract.dol")
        self.assertEqual(probe(out).format,"dol")
        with self.assertRaises(FormatError):extract_member(path,"good/test.dol",out)

    def test_handoff_is_allowlisted_and_has_one_issue(self):
        p=Workspace(self.root/"work").create(self.file("source.dol",dol()))
        p.configure({"tools":{"secret":"PASSWORD_LOCAL"}})
        report=p.report();report["analysis"]["strings"]=[{"value":"ROM_LOCAL_ONLY"}];report["saves"]="SAVE_LOCAL_ONLY";p.save(report)
        values=template(p);values["issue_observed"]='api_key=sk-abcdefghijklmnopqrstuv and "quoted text"'
        out=packet(p,values);serialized=json.dumps(out)
        for secret in ("PASSWORD_LOCAL","ROM_LOCAL_ONLY","SAVE_LOCAL_ONLY","sk-abcdefghijklmnopqrstuv"):
            self.assertNotIn(secret,serialized)
        self.assertEqual(out["schema"],"porttool.handoff/1");self.assertIn("[REDACTED]",serialized)
        self.assertEqual(set(out["known_issue"]),{"title","observed","expected"});self.assertTrue(out["repro_steps"]);self.assertTrue(out["test_steps"])
        self.assertTrue(all(v is False for v in out["local_only"].values()))
        values["rom"]=b"raw bytes"
        with self.assertRaises(ValueError):packet(p,values)

    def test_failed_build_is_recorded_and_source_changes_block_actions(self):
        source=self.file("source.dol",dol());p=Workspace(self.root/"work").create(source)
        p.configure({"tools":{"cmake":shutil.which("cmake") or "/missing"}})
        with self.assertRaises(ValueError):perform(p,"build",{"target":"native"})
        out=packet(p);self.assertEqual(out["build_status"]["last_action"]["state"],"failed")
        source.write_bytes(dol(value=99))
        with self.assertRaisesRegex(ValueError,"source changed"):perform(p,"assets")

    def test_runtime_build_options_are_local_and_target_specific(self):
        from porttool.operations import runtime_cmake_options
        settings = {"web_options": {"ENABLE_VIDEO": True, "BUILD_TESTING": False}}
        self.assertEqual(runtime_cmake_options(settings, "web"),
                         ["-DBUILD_TESTING:BOOL=OFF", "-DENABLE_VIDEO:BOOL=ON"])
        self.assertEqual(runtime_cmake_options(settings, "native"), [])
        for bad in ({"CMAKE_TOOLCHAIN_FILE": True}, {"ENABLE_VIDEO": "ON"}, {"BUILD=BAD": True}):
            with self.assertRaises(ValueError):
                runtime_cmake_options({"web_options": bad}, "web")

    def test_explicit_reimport_repairs_moved_source_without_discarding_project_state(self):
        work=Workspace(self.root/"work")
        original=self.file("disc.gcm",disc())
        project=work.create(original)
        project.configure({"runtime":{"source_dir":"local-runtime"}})
        report=project.report()
        report["receipts"].append({"kind":"recover","state":"complete"})
        project.save(report)
        moved=original.rename(self.root/"moved.gcm")

        different=work.create(self.file("different.gcm",disc() + b"DIFFERENT"))
        self.assertNotEqual(different.root,project.root)
        self.assertEqual(project.settings()["source_path"],str(original.resolve()))

        imported=work.create(moved)
        self.assertEqual(imported.root,project.root)
        self.assertEqual(imported.settings()["source_path"],str(moved.resolve()))
        self.assertEqual(imported.settings()["runtime"],{"source_dir":"local-runtime"})
        self.assertEqual(imported.report()["receipts"],report["receipts"])
        result=perform(imported,"assets")
        self.assertEqual((imported.root/result["directory"]/"data.bin").read_bytes(),b"TEST")

    def test_task_cannot_supply_arbitrary_commands_or_a_different_input(self):
        p=Workspace(self.root/"work").create(self.file("source.dol",dol()));r=p.report()
        task={"schema":"porttool.task/1","project_id":r["id"],"source_sha256":r["source"]["sha256"],"kind":"analyze","parameters":{"shell":"bad"}}
        with self.assertRaises(ValueError):run_task(p,task)
        task["parameters"]={};task["source_sha256"]="0"*64
        with self.assertRaises(ValueError):run_task(p,task)

    def test_loopback_upload_and_handoff_round_trip(self):
        work=Workspace(self.root/"work");server=make_server(work)
        threading.Thread(target=server.serve_forever,daemon=True).start();base=f"http://127.0.0.1:{server.server_port}"
        def req(path,body=None,token=True,headers=None):
            h={"X-Port-Tool-Token":server.session_token} if token else {}
            h.update(headers or {})
            if isinstance(body,dict):body=json.dumps(body).encode();h["Content-Type"]="application/json"
            return urllib.request.urlopen(urllib.request.Request(base+path,data=body,headers=h),timeout=20)
        try:
            with self.assertRaises(urllib.error.HTTPError) as error:req("/api/projects",token=False)
            self.assertEqual(error.exception.code,401)
            with self.assertRaises(urllib.error.HTTPError):req("/api/info",headers={"Origin":"https://other.example"})
            out=json.load(req("/api/input?filename=source.dol",dol()));pid=out["project_id"]
            values=json.load(req(f"/api/projects/{pid}/handoff-template"))
            out=json.load(req(f"/api/projects/{pid}/handoff-bundle",values));self.assertEqual(out["schema"],"porttool.handoff/1")
            self.assertEqual(len(json.load(req("/api/projects"))["projects"]),1)
        finally:server.shutdown();server.server_close()

    def test_loopback_verifies_specific_build_without_changing_history(self):
        work=Workspace(self.root/"work")
        project=work.create(self.file("source.dol",dol()))
        build_id="native-0123456789"
        file=project.root/"builds"/build_id/"output"/"fixture.txt"
        file.parent.mkdir(parents=True);file.write_text("original")
        report=project.report()
        report["builds"].append({"id":build_id,"target":"native","state":"compiled",
            "artifacts":[{"path":file.relative_to(project.root).as_posix(),
                          "size":file.stat().st_size,"sha256":sha256(file)}]})
        project.save(report)
        server=make_server(work)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base=f"http://127.0.0.1:{server.server_port}"
        def req(path,body=None):
            data=None if body is None else json.dumps(body).encode()
            request=urllib.request.Request(base+path,data=data,headers={
                "X-Port-Tool-Token":server.session_token,"Content-Type":"application/json"})
            with urllib.request.urlopen(request,timeout=10) as response:
                return json.load(response)
        def check():
            job=req(f"/api/projects/{project.root.name}/action",
                    {"kind":"verify-build","parameters":{"build_id":build_id}})
            for _ in range(50):
                got=next(x for x in req("/api/jobs")["jobs"] if x["id"]==job["id"])
                if got["state"]!="running":return got
                time.sleep(0.02)
            self.fail("Local artifact verification did not finish")
        try:
            verified=check()
            self.assertEqual(verified["result"]["state"],"artifacts_verified")
            self.assertFalse(verified["result"]["gameplay_verified"])
            self.assertEqual(project.report(),report)
            file.write_text("replaced")
            failed=check()
            self.assertEqual(failed["state"],"failed")
            self.assertIn("changed since compilation",failed["error"])
            self.assertEqual(project.report(),report)
        finally:server.shutdown();server.server_close()


if __name__=="__main__":unittest.main()
