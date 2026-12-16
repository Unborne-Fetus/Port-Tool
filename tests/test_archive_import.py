import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile

from porttool.projects import Workspace
from porttool.server import make_server
from test_gba import fixture


class ArchiveImportTests(unittest.TestCase):
    def test_selected_zip_member_analyzed_without_handling_other_members(self):
        with tempfile.TemporaryDirectory() as directory:
            temp=Path(directory)
            archive=temp/"unknown.zip"
            rom=bytes(fixture())
            with zipfile.ZipFile(archive,"w") as output:
                output.writestr("nested/game.gba",rom)
                output.writestr("ignored.txt","not imported")
            archive_digest=hashlib.sha256(archive.read_bytes()).hexdigest()
            workspace=Workspace(temp/"projects")
            project=workspace.create(archive)
            with make_server(workspace) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    base=f"http://127.0.0.1:{server.server_port}"
                    headers={"X-Port-Tool-Token":server.session_token,"Content-Type":"application/json"}
                    endpoint=f"{base}/api/projects/{project.report()['id']}/action"
                    body=json.dumps({"kind":"archive-member","parameters":{"member":"nested/game.gba"}}).encode()
                    with urllib.request.urlopen(urllib.request.Request(endpoint,body,headers)) as response:
                        job_id=json.load(response)["id"]
                    for _ in range(100):
                        with urllib.request.urlopen(urllib.request.Request(base+"/api/jobs",headers=headers)) as response:
                            job=next(item for item in json.load(response)["jobs"] if item["id"]==job_id)
                        if job["state"]!="running":
                            break
                        time.sleep(.02)
                    self.assertEqual(job["state"],"succeeded",job)
                    child=workspace.get(job["result"]["project_id"])
                    report=child.report()
                    self.assertEqual(report["image"]["format"],"gba-rom")
                    self.assertEqual(report["source"]["sha256"],hashlib.sha256(rom).hexdigest())
                    self.assertEqual(report["derived_from"]["source_sha256"],archive_digest)
                    self.assertEqual(Path(child.settings()["source_path"]).read_bytes(),rom)
                    self.assertEqual(len(list((workspace.root/".inputs").glob("*/*"))),1)
                    self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),archive_digest)
                finally:
                    server.shutdown()
                    worker.join()
