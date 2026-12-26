"""Loopback-only desktop UI. Per-launch token, bounded requests, no remote shell."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import mimetypes
import re
import secrets
import shutil
import threading
import uuid
import webbrowser
from urllib.parse import urlparse, parse_qs
from .analysis import capabilities
from .operations import perform, resource_root, run_task, verify_build, verify_source
from .handoff import packet, template
from .projects import write_json
from .formats import extract_member, safe_member
from datetime import datetime, timezone
from .exchange import make_outgoing, import_review, reviews, review_file
from .web_port import import_web_port_zip, preview_server


def check_import_size(root, size):
    if not 1 <= size <= 32 * 1024**3:
        raise ValueError("Select a file between 1 byte and 32 GiB")
    if size + 64 * 1024**2 > shutil.disk_usage(root).free:
        raise ValueError("Insufficient workspace space for this copy plus 64 MiB. "
                         "Free space or use the CLI to analyze in place.")


def make_server(workspace, port=0):
    token=secrets.token_urlsafe(32);jobs={};lock=threading.RLock()
    previews = {}
    port_file = workspace.root / ".browser-preview-ports.json"

    def launch_preview(project, build_id):
        if not isinstance(build_id, str):
            raise ValueError("Select a browser build")
        project_id = project.report()["id"]
        with lock:
            running = previews.get(project_id)
            if running:
                if running[0] != build_id:
                    raise ValueError("An earlier build is previewing for this project. Restart Port Tool before switching builds so the old tab can finish safely.")
                return {"url": f"http://127.0.0.1:{running[1].server_port}/"}
            if len(previews) >= 16:
                raise ValueError("Too many local previews. Restart Port Tool to close existing previews.")
            ports = json.loads(port_file.read_text(encoding="utf-8")) if port_file.is_file() else {}
            port = ports.get(project_id)
            if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
                raise ValueError("The stored preview port for this project is invalid")
            if port is None:
                # Distinct persistent browser origins keep local game saves separate.
                used = set(ports.values())
                for candidate in range(8100, 8356):
                    if candidate in used:
                        continue
                    try:
                        local = preview_server(project, build_id, candidate)
                    except OSError:
                        continue
                    break
                else:
                    raise ValueError("No local preview port is available")
                ports[project_id] = local.server_port
                try:
                    write_json(port_file, ports)
                except Exception:
                    local.server_close()
                    raise
            else:
                try:
                    local = preview_server(project, build_id, port)
                except OSError as error:
                    raise ValueError(f"Saved preview port {port} is already in use. Close the other local server to keep this project's browser saves.") from error
            previews[project_id] = (build_id, local)
            threading.Thread(target=local.serve_forever, daemon=True).start()
            return {"url": f"http://127.0.0.1:{local.server_port}/"}

    def receive_preview_zip(handler, project):
        n = int(handler.headers.get("Content-Length", "0"))
        if not 1 <= n <= 128 * 1024 * 1024:
            raise ValueError("Select a browser build ZIP no larger than 128 MiB")
        with TemporaryDirectory(prefix="porttool-incoming-browser-") as temporary:
            package = Path(temporary) / "incoming.zip"
            with package.open("xb") as dest:
                remaining = n
                while remaining:
                    chunk = handler.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError("The browser ZIP transfer was incomplete")
                    dest.write(chunk)
                    remaining -= len(chunk)
            with lock:
                if any(j["state"] == "running" and j["project_id"] == project.report()["id"] for j in jobs.values()):
                    raise ValueError("Wait for the current project action before importing a browser build")
                return import_web_port_zip(project, package)

    def import_archive_member(project, options, log):
        if not isinstance(options,dict) or set(options)!={"member"} or not isinstance(options["member"],str):
            raise ValueError("Select one exact archive member")
        member=options["member"]
        name=safe_member(member).name
        source,_=verify_source(project)
        report=project.report()
        image=report["image"]
        matches=[asset for asset in image["assets"] if asset["path"]==member]
        if (image["format"] not in ("zip","7z") or len(matches)!=1
                or not 0<matches[0]["size"]<=512*1024**2):
            raise ValueError("Select one listed file of at most 512 MiB from the verified archive")
        suffix=Path(name).suffix.lower()
        ext=suffix if re.fullmatch(r"\.[a-z0-9]{1,8}",suffix) else ".bin"
        dest=workspace.root/".inputs"/uuid.uuid4().hex/("archive-member"+ext)
        log("Extracting the single selected member locally.")
        extract_member(source,member,dest)
        try:
            child=workspace.create(dest,name,log)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        result=child.report()
        result["derived_from"]={"project_id":report["id"],"source_sha256":report["source"]["sha256"],"member":member}
        child.save(result)
        return {"project_id":result["id"]}

    def start(project, action, options=None, task=None):
        with lock:
            if any(j["state"]=="running" and j.get("project_id")==project.report()["id"] for j in jobs.values()):raise ValueError("This project already has a running action")
            jid=uuid.uuid4().hex;job={"id":jid,"project_id":project.report()["id"],"kind":action,"state":"running","log":[]};jobs[jid]=job
        def work():
            project.root.joinpath("logs").mkdir(exist_ok=True)
            with (project.root/"logs"/(jid+".log")).open("w",encoding="utf-8") as output:
                def log(line):
                    output.write(line+"\n");output.flush()
                    with lock:job["log"]=(job["log"]+[line])[-300:]
                try:
                    if task is not None:
                        result=run_task(project,task,log)
                    elif action=="archive-member":
                        result=import_archive_member(project,options,log)
                    elif action=="verify-build":
                        result=verify_build(project,(options or {}).get("build_id"))
                        log(f'Build files checked: {result["artifact_count"]}. Gameplay was not checked.')
                    else:
                        result=perform(project,action,options,log)
                    with lock:job.update(state="succeeded",result=result)
                except Exception as error:
                    log(str(error))
                    with lock:job.update(state="failed",error=str(error))
        threading.Thread(target=work,daemon=True).start();return job

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def send(self,data,status=200,typ="application/json; charset=utf-8",attachment=None):
            if not isinstance(data,(bytes,str)):data=json.dumps(data,ensure_ascii=False)
            if isinstance(data,str):data=data.encode("utf-8")
            self.send_response(status);self.send_header("Content-Type",typ);self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            if attachment:self.send_header("Content-Disposition",f'attachment; filename="{attachment}"')
            self.end_headers();self.wfile.write(data)
        def allowed(self):
            expected=f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host")!=expected:return False
            if self.headers.get("Origin") not in (None,"http://"+expected):return False
            return secrets.compare_digest(self.headers.get("X-Port-Tool-Token",""),token)
        def read_json(self):
            n=int(self.headers.get("Content-Length","0"))
            if n<1 or n>5*1024*1024:raise ValueError("Request must be between 1 byte and 5 MiB")
            return json.loads(self.rfile.read(n))
        def do_GET(self):
            try:
                path=urlparse(self.path).path
                if not path.startswith("/api/"):
                    asset={"/":("web/index.html","text/html; charset=utf-8"),"/app.js":("web/app.js","text/javascript; charset=utf-8"),"/style.css":("web/style.css","text/css; charset=utf-8"),"/exchange.mjs":("site/web/exchange.mjs","text/javascript; charset=utf-8"),"/handoff.mjs":("site/web/handoff.mjs","text/javascript; charset=utf-8")}.get(path)
                    if not asset:return self.send({"error":"Not found"},404)
                    return self.send((resource_root()/asset[0]).read_bytes(),typ=asset[1])
                if not self.allowed():return self.send({"error":"Open the session URL printed by Port Tool. This local session requires its launch token."},401)
                parts=path.strip("/").split("/")
                if path=="/api/info":return self.send({"mode":"local","capabilities":capabilities(),"workspace":str(workspace.root)})
                if path=="/api/projects":return self.send({"projects":workspace.list()})
                if path=="/api/jobs":
                    with lock:return self.send({"jobs":list(jobs.values())})
                if len(parts)>=3 and parts[1]=="projects":
                    project=workspace.get(parts[2])
                    if len(parts)==3:return self.send({"report":project.report(),"settings":project.settings(),"notes":[],"tasks":[]})
                    if parts[3]=="handoff":return self.send((project.root/"handoff.md").read_bytes(),typ="text/markdown; charset=utf-8",attachment="porttool-handoff.md")
                    if parts[3]=="handoff-template":return self.send(template(project))
                    if parts[3]=="report":return self.send(project.report(),attachment="report.porttool.json")
                    if parts[3]=="reviews":
                        if len(parts)==4:return self.send({"reviews":reviews(project)})
                        if len(parts)==7 and parts[5]=="files":
                            f=review_file(project,parts[4],int(parts[6]));suffix=Path(f["path"]).suffix
                            return self.send(f["content"],typ="text/plain; charset=utf-8",attachment="review-file-"+parts[6]+suffix)
                return self.send({"error":"Not found"},404)
            except (OSError,ValueError,KeyError) as error:self.send({"error":str(error)},400)
        def do_POST(self):
            if not self.allowed():return self.send({"error":"Invalid local session or origin"},401)
            try:
                url=urlparse(self.path);parts=url.path.strip("/").split("/")
                if url.path=="/api/input":
                    query=parse_qs(url.query);name=Path(query.get("filename",["input.bin"])[0]).name
                    n=int(self.headers.get("Content-Length","0"))
                    check_import_size(workspace.root, n)
                    inbox=workspace.root/".inputs"/uuid.uuid4().hex;inbox.mkdir(parents=True)
                    dest=inbox/name
                    try:
                        with dest.open("xb") as output:
                            remaining=n
                            while remaining:
                                chunk=self.rfile.read(min(remaining,1024*1024))
                                if not chunk:raise ValueError("Upload ended before the file was complete")
                                output.write(chunk);remaining-=len(chunk)
                        project=workspace.create(dest,query.get("name",[None])[0])
                    except BaseException:
                        shutil.rmtree(inbox, ignore_errors=True)
                        raise
                    # Once committed, a disconnected client must not lose the project input.
                    report=project.report()
                    return self.send({"project_id":report["id"], "format":report["image"]["format"]},201)
                if len(parts)==4 and parts[1]=="projects" and parts[3]=="web-port":
                    return self.send(receive_preview_zip(self, workspace.get(parts[2])),201)
                body=self.read_json()
                if len(parts)>=3 and parts[1]=="projects":
                    project=workspace.get(parts[2])
                    if parts[3:]==["web-preview"]:
                        if not isinstance(body,dict) or set(body)!={"build_id"}:
                            raise ValueError("Select one recorded browser build")
                        return self.send(launch_preview(project,body["build_id"]))
                    if parts[3:]==["settings"]:
                        with lock:
                            if any(j["state"]=="running" and j.get("project_id")==parts[2] for j in jobs.values()):raise ValueError("Wait for the active action before changing its settings")
                            project.configure(body)
                        return self.send({"configured":True})
                    if parts[3:]==["action"]:return self.send(start(project,body.get("kind"),body.get("parameters",{})),202)
                    if parts[3:]==["task"]:return self.send(start(project,body.get("kind"),task=body),202)
                    if parts[3:]==["handoff-bundle"]:return self.send(packet(project,body),attachment="handoff.porttool.json")
                    if parts[3:]==["exchange"]:
                        if set(body)-{"handoff","messages","files"}:raise ValueError("Exchange accepts handoff fields, messages and selected text files only")
                        return self.send(make_outgoing(project,body.get("handoff"),body.get("messages"),body.get("files")),attachment="exchange.porttool.json")
                    if parts[3:]==["review"]:return self.send(import_review(project,body),201)
                return self.send({"error":"Not found"},404)
            except (OSError,ValueError,KeyError,TypeError) as error:self.send({"error":str(error)},400)
    class DesktopServer(ThreadingHTTPServer):
        def server_close(self):
            with lock:
                local_servers = [item[1] for item in previews.values()]
                previews.clear()
            for local in local_servers:
                local.shutdown()
                local.server_close()
            super().server_close()
    server=DesktopServer(("127.0.0.1",port),Handler)
    server.session_token=token
    return server


def serve(workspace,port=0,open_browser=True):
    server=make_server(workspace,port);url=f"http://127.0.0.1:{server.server_port}/#session={server.session_token}"
    print("Port Tool is running on this computer. Close this process to stop it.",flush=True)
    print(url,flush=True)
    if open_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
