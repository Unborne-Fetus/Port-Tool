import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZipFile

from porttool.formats import probe
from porttool.nds import crc16
from porttool.operations import verify_build
from porttool.projects import Workspace
from porttool.web_port import import_web_port, import_web_port_zip, preview_server
from fixtures import dol


class BrowserPort(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source = root / "source.dol"
        self.source.write_bytes(dol())
        self.project = Workspace(root / "workspace").create(self.source)
        self.browser = root / "browser"
        self.browser.mkdir()
        (self.browser / "index.html").write_text("<!doctype html><title>Fixture</title>", encoding="utf-8")
        (self.browser / "game.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        report = self.project.report()
        self.spec = dict(schema="porttool.web-port/1", source_sha256=report["source"]["sha256"],
                         format="dol", entry="index.html", files={})
        self.sync()

    def sync(self):
        self.spec["files"] = {name: hashlib.sha256((self.browser / name).read_bytes()).hexdigest()
                              for name in ("index.html", "game.wasm")}
        self.write()

    def write(self):
        (self.browser / "porttool-web.json").write_text(json.dumps(self.spec), encoding="utf-8")

    def test_import_and_verify_then_tamper(self):
        result = import_web_port(self.project, self.browser)
        self.assertEqual(result["state"], "imported")
        self.assertFalse(result["gameplay_verified"])
        self.assertEqual(result["entry"], "index.html")
        self.assertEqual(verify_build(self.project)["artifact_count"], 2)
        (self.project.root / result["artifacts"][0]["path"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "changed"):
            verify_build(self.project)

    def test_preview_only_serves_verified_assets(self):
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.request import urlopen
        result = import_web_port(self.project, self.browser)
        with preview_server(self.project, result["id"], 0) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/") as response:
                    self.assertIn(b"Fixture", response.read())
                with urlopen(base + "/game.wasm") as response:
                    self.assertEqual(response.headers.get_content_type(), "application/wasm")
                for route in ("/../result.json", "/api/projects", "/porttool-web.json"):
                    with self.subTest(route=route), self.assertRaises(HTTPError) as rejected:
                        urlopen(base + route).close()
                    self.assertEqual(rejected.exception.code, 404)
            finally:
                server.shutdown()
                worker.join()

    def test_import_preserves_ui_fonts_and_manifest(self):
        assets = {"face.woff2": b"woff2", "app.webmanifest": b"{}", "LICENSE.txt": b"MIT"}
        for name, data in assets.items():
            (self.browser / name).write_bytes(data)
            self.spec["files"][name] = hashlib.sha256(data).hexdigest()
        self.write()
        result = import_web_port(self.project, self.browser)
        self.assertEqual(len(result["artifacts"]), 5)

    def package(self, *, prefix="player/", extra=None):
        out = io.BytesIO()
        with ZipFile(out, "w") as zipfile:
            for name in ("porttool-web.json", "index.html", "game.wasm"):
                zipfile.writestr(prefix + name, (self.browser / name).read_bytes())
            zipfile.writestr("README.txt", "ignored")
            if extra:
                zipfile.writestr(*extra)
        return out.getvalue()

    def test_import_package_only_copies_declared_player_files(self):
        result = import_web_port_zip(self.project, io.BytesIO(self.package(extra=("player/unlisted.nds", b"not part of the build"))))
        self.assertEqual(result["state"], "imported")
        self.assertEqual(len(result["artifacts"]), 2)
        self.assertNotIn("unlisted.nds", str(result))

    def test_package_rejects_two_manifests_and_path_traversal(self):
        with self.assertRaisesRegex(ValueError, "one explicit"):
            import_web_port_zip(self.project, io.BytesIO(self.package(extra=("porttool-web.json", b"{}"))))
        self.spec["files"]["../bad.js"] = "a" * 64
        self.write()
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            import_web_port_zip(self.project, io.BytesIO(self.package()))
        self.assertFalse(self.project.report()["builds"])

    def test_desktop_upload_and_stable_isolated_preview(self):
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        from porttool.server import make_server

        workspace = Workspace(self.project.root.parent)
        server = make_server(workspace)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/projects/{self.project.report()['id']}"
        def post(route, payload, authorized=True):
            headers = {"X-Port-Tool-Token": server.session_token} if authorized else {}
            return json.load(urlopen(Request(url + route, data=payload, headers=headers), timeout=10))
        try:
            with self.assertRaises(HTTPError) as denied:
                post("/web-port", self.package(), authorized=False)
            self.assertEqual(denied.exception.code, 401)
            build = post("/web-port", self.package())
            self.assertEqual(build["backend"], "external-webassembly-build")
            params = json.dumps({"build_id": build["id"]}).encode()
            result = post("/web-preview", params)
            self.assertEqual(post("/web-preview", params), result)
            self.assertNotIn(str(server.server_port), result["url"])
            self.assertTrue((workspace.root / ".browser-preview-ports.json").is_file())
            with urlopen(result["url"], timeout=5) as response:
                self.assertIn(b"Fixture", response.read())
            with self.assertRaises(HTTPError) as other_api:
                urlopen(result["url"] + "api/projects", timeout=5).close()
            self.assertEqual(other_api.exception.code, 404)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_wrong_source(self):
        self.spec["source_sha256"] = "a" * 64
        self.write()
        with self.assertRaisesRegex(ValueError, "does not match"):
            import_web_port(self.project, self.browser)
        self.assertFalse(self.project.report()["builds"])

    def test_extra_and_tampered_file(self):
        (self.browser / "game.wasm").write_bytes(b"not a module")
        with self.assertRaisesRegex(ValueError, "checksum"):
            import_web_port(self.project, self.browser)
        self.sync()
        with self.assertRaisesRegex(ValueError, "module header"):
            import_web_port(self.project, self.browser)

    def test_bad_paths(self):
        for name in ("../game.js", "x//a.js", "CON.js", "other.sav", "other.nds", "Game.wasm"):
            with self.subTest(name=name):
                self.sync()
                self.spec["files"][name] = "a" * 64
                self.write()
                with self.assertRaises(ValueError):
                    import_web_port(self.project, self.browser)

    def test_unlisted_files_are_not_copied(self):
        (self.browser / "mine.sav").write_bytes(b"private")
        result = import_web_port(self.project, self.browser)
        self.assertEqual(len(result["artifacts"]), 2)


class NintendoDsHeader(unittest.TestCase):
    def test_large_and_dsi_metadata_only_and_crc(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "fixture.nds"
            for size, unit in ((128 << 20, 0), (2 << 20, 2)):
                with self.subTest(size=size, unit=unit):
                    header = bytearray(0x200)
                    header[0x0c:0x10] = b"TEST"
                    header[0x12] = unit
                    header[0x1e] = 1
                    struct.pack_into("<4I", header, 0x20, 0x4000, 0x02000000, 0x02000000, 0x100)
                    struct.pack_into("<4I", header, 0x30, 0x5000, 0x03800000, 0x03800000, 0x100)
                    struct.pack_into("<H", header, 0x15e, crc16(header[:0x15e]))
                    with p.open("wb") as f:
                        f.write(header)
                        f.truncate(size)
                    image = probe(p)
                    self.assertEqual(image.format, "nds-cartridge")
                    self.assertEqual(image.metadata["unit_code"], unit)
                    self.assertEqual(image.metadata["revision"], 1)
                    self.assertFalse(image.segments)
                    with p.open("r+b") as f:
                        f.write(b"!")
                    with self.assertRaisesRegex(ValueError, "CRC16"):
                        probe(p)
