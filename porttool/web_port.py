"""Attach a separately source-built WebAssembly port to its local input project."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import shutil
import uuid

from .formats import sha256
from .operations import _record_compiled, verify_source

# Deliberately no executables, archives, ROMs, saves, or commands. These assets
# are copied for local use only, never into the desktop API or Site handoff.
SUFFIXES = {'.html', '.css', '.js', '.mjs', '.wasm', '.png', '.webp', '.ico', '.svg', '.bin', '.woff', '.woff2', '.webmanifest', '.txt'}
FILE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}")
HASH = re.compile(r"[0-9a-f]{64}")
RESERVED = {"CON", "AUX", "PRN", "NUL"} | {f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)}


def _path(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 240:
        raise ValueError("Invalid relative browser asset path")
    parts = value.split("/")
    if any(not FILE.fullmatch(part) or part.endswith(".") or part.split(".")[0].upper() in RESERVED for part in parts):
        raise ValueError("Unsafe relative browser asset path")
    return Path(*parts)


def _regular(root, path):
    for part in path.parts:
        root = root / part
        if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
            raise ValueError("Browser port references must not traverse links")
    if not root.is_file():
        raise ValueError(f"Missing browser port file: {path}")
    return root


def _decode_manifest(data):
    def no_duplicates(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError("Browser port manifest repeats a field or filename")
            out[key] = value
        return out

    return json.loads(data, object_pairs_hook=no_duplicates)


def import_web_port(project, directory):
    """Copy an explicit manifest and record artifact integrity, without executing code."""
    verify_source(project)
    report = project.report()
    directory = Path(directory).resolve(strict=True)
    manifest = _regular(directory, Path("porttool-web.json"))
    with manifest.open("rb") as handle:
        data = handle.read(65_537)
    if len(data) > 65_536:
        raise ValueError("Browser port manifest exceeds 64 KiB")
    spec = _decode_manifest(data)
    expected = {"schema", "source_sha256", "format", "entry", "files"}
    if not isinstance(spec, dict) or set(spec) != expected or spec["schema"] != "porttool.web-port/1":
        raise ValueError("Expected a porttool.web-port/1 manifest")
    if spec["source_sha256"] != report["source"]["sha256"] or spec["format"] != report["image"]["format"]:
        raise ValueError("This browser port does not match the project's local input")
    if spec["entry"] != "index.html" or not isinstance(spec["files"], dict) or not 2 <= len(spec["files"]) <= 128:
        raise ValueError("Expected index.html and a bounded list of browser artifacts")
    if spec["entry"] not in spec["files"] or not any(name.endswith(".wasm") for name in spec["files"]):
        raise ValueError("The asset list must include the entry HTML and WebAssembly")
    builds = project.root / "builds"
    builds.mkdir(exist_ok=True)
    stage = builds / ("web-" + uuid.uuid4().hex[:10])
    with TemporaryDirectory(prefix="import-web-", dir=builds) as work:
        output = Path(work) / "output"
        seen = set()
        total = 0
        paths = []
        for relative, digest in sorted(spec["files"].items()):
            path = _path(relative)
            if path.suffix not in SUFFIXES or relative.lower() in seen:
                raise ValueError("Duplicate or unsupported browser artifact type")
            seen.add(relative.lower())
            file = _regular(directory, path)
            if not isinstance(digest, str) or not HASH.fullmatch(digest):
                raise ValueError("Every browser asset needs a SHA-256 digest")
            target = output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with file.open("rb") as src, target.open("xb") as dest:
                while chunk := src.read(1024 * 1024):
                    total += len(chunk)
                    if total > 128 * 1024 * 1024:
                        raise ValueError("Browser artifacts exceed a combined 128 MiB")
                    dest.write(chunk)
            if not target.stat().st_size or sha256(target) != digest:
                raise ValueError(f"Browser port asset checksum mismatch: {relative}")
            if path.suffix == ".wasm":
                with target.open("rb") as wasm:
                    if wasm.read(8) != b"\x00asm\x01\x00\x00\x00":
                        raise ValueError(f"Invalid WebAssembly module header: {relative}")
            paths.append(path)
        Path(work).rename(stage)
    try:
        return _record_compiled(project, report, stage, "web", [stage / "output" / path for path in paths],
                                state="imported", backend="external-webassembly-build", entry="index.html",
                                source_sha256=spec["source_sha256"])
    except Exception:
        shutil.rmtree(stage)
        raise


def import_web_port_zip(project, archive):
    """Read only the declared local player files; reject ambiguous or protected packages."""
    from zipfile import BadZipFile, ZipFile
    manifest_name = "porttool-web.json"
    with TemporaryDirectory(prefix="porttool-web-package-") as temporary:
        root = Path(temporary)
        try:
            with ZipFile(archive) as bundle:
                entries = bundle.infolist()
                if len(entries) > 256:
                    raise ValueError("Browser ZIP lists too many entries")
                manifest_rows = [e for e in entries if e.filename in (manifest_name, "player/" + manifest_name)]
                if len(manifest_rows) != 1:
                    raise ValueError("Choose a browser build ZIP with one explicit Port Tool manifest")
                manifest = manifest_rows[0]
                if manifest.flag_bits & 1 or not 1 <= manifest.file_size <= 65_536:
                    raise ValueError("The browser ZIP manifest must be unencrypted and no larger than 64 KiB")
                content = bundle.read(manifest)
                spec = _decode_manifest(content)
                if not isinstance(spec, dict) or not isinstance(spec.get("files"), dict) or not 2 <= len(spec["files"]) <= 128:
                    raise ValueError("Expected a bounded manifest in the browser ZIP")
                report = project.report()
                if spec.get("source_sha256") != report["source"]["sha256"] or spec.get("format") != report["image"]["format"]:
                    raise ValueError("This browser port does not match the project's local input")
                prefix = manifest.filename.removesuffix(manifest_name)
                by_name = {}
                for entry in entries:
                    key = entry.filename.lower()
                    if key in by_name:
                        raise ValueError("The browser ZIP contains ambiguous entry names")
                    by_name[key] = entry
                total = 0
                for relative in sorted(spec["files"]):
                    path = _path(relative)
                    if path.suffix not in SUFFIXES:
                        raise ValueError("The browser ZIP contains an unsupported declared asset")
                    entry = by_name.get((prefix + relative).lower())
                    if not entry or entry.filename != prefix + relative or entry.is_dir() or entry.flag_bits & 1:
                        raise ValueError(f"Missing or protected browser ZIP asset: {relative}")
                    if entry.external_attr >> 16 & 0o170000 == 0o120000:
                        raise ValueError("Browser ZIP assets must not be symbolic links")
                    total += entry.file_size
                    if total > 128 * 1024 * 1024:
                        raise ValueError("Browser ZIP assets exceed a combined 128 MiB")
                    target = root / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(entry) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output, 1024 * 1024)
                (root / manifest_name).write_bytes(content)
        except (BadZipFile, RuntimeError) as error:
            raise ValueError("The browser ZIP could not be read") from error
        return import_web_port(project, root)


def preview_server(project, build_id, port):
    """Serve recorded assets on an isolated loopback origin; no workspace routes."""
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import unquote, urlsplit
    from .operations import verify_build

    verified = verify_build(project, build_id)
    record = next(item for item in project.report()["builds"] if item["id"] == verified["id"])
    if record.get("backend") != "external-webassembly-build" or record.get("entry") != "index.html":
        raise ValueError("Choose a browser build added with import-web-port")
    root = project.root / "builds" / record["id"] / "output"
    allowed = {"/" + (project.root / item["path"]).relative_to(root).as_posix() for item in record["artifacts"]}

    class Preview(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                          ".wasm": "application/wasm", ".mjs": "text/javascript",
                          ".webmanifest": "application/manifest+json",
                          ".woff": "font/woff", ".woff2": "font/woff2"}
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def send_head(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send_error(403)
                return None
            route = unquote(urlsplit(self.path).path)
            if route == "/":
                route = "/index.html"
            if route not in allowed:
                self.send_error(404)
                return None
            self.path = route
            return super().send_head()

        def end_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            super().end_headers()

    return ThreadingHTTPServer(("127.0.0.1", port), Preview)
