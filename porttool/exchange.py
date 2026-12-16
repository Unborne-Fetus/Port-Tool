"""Explicit two-way message/text-file packets. Incoming files are review-only."""
from datetime import datetime, timezone
from pathlib import PurePosixPath, Path
import hashlib
import json
import re
import uuid
import os
import tempfile
import shutil
from .projects import write_json
from .handoff import packet, redact

SCHEMA="porttool.exchange/1"
MAX_FILE=256*1024
MAX_TOTAL=2*1024*1024
EXTENSIONS={".c",".h",".cpp",".hpp",".cc",".cxx",".m",".mm",".s",".asm",".ld",".lds",".cmake",".py",".js",".mjs",".cjs",".ts",".tsx",".jsx",".html",".css",".json",".toml",".ini",".yaml",".yml",".md",".txt",".diff",".patch",".rst",".mak"}
SECRETS=re.compile(r"(?i)\b(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16})\b|-----BEGIN [^-]*PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9._~+/=-]{12,}|https?://[^\s/@]+:[^\s/@]+@")
ASSIGNMENT=re.compile(r'''(?i)["']?(?:api[_-]?key|access[_-]?token|password|secret|client[_-]?secret|authorization)["']?\s*[:=]\s*["']([^"'\n]{8,})["']''')


def safe_path(value):
    if not isinstance(value,str) or not value or len(value)>500 or any(ord(c)<32 for c in value) or any(c in value for c in '\\:<>"|?*'):
        raise ValueError("Use a relative source/patch filename without special path characters")
    p=PurePosixPath(value)
    if p.is_absolute() or any(s in ("..", ".") for s in value.split("/")) or any(not s for s in value.split("/")):
        raise ValueError("File references must be safe relative paths")
    name=p.name.lower()
    if any(s.startswith(".") and s not in (".gitignore",".gitattributes",".clang-format",".github") for s in p.parts):
        raise ValueError("Hidden settings and credential files cannot be exchanged")
    if name in ("credentials","credentials.json","secrets.json","tokens.json","id_rsa","id_ed25519","project.local.json"):
        raise ValueError("Credential and local settings files stay local")
    if p.suffix.lower() not in EXTENSIONS and name not in ("cmakelists.txt","makefile",".gitignore",".gitattributes",".clang-format"):
        raise ValueError("Only selected text source, documentation, and patch files can be exchanged")
    if p.suffix.lower() in (".json",".txt",".ini",".yaml",".yml") and re.search(r"(?:^|[_ .-])(?:save|saves|memorycard|sram|eeprom)(?:[_ .-]|$)",name):
        raise ValueError("Save data stays local")
    return str(p)


def check_text(content):
    if not isinstance(content,str) or "\0" in content:raise ValueError("Selected files must be UTF-8 text without binary data")
    if re.search(r'(?m)^\s*(?:/\*|<!--)\s*PORTTOOL_PRIVATE_GAME_DATA\b',content):raise ValueError('Generated sources and players containing local game data stay local. Select handwritten source or a metadata receipt.')
    if len(content.encode("utf-8"))>MAX_FILE:raise ValueError("Select text files or snippets up to 256 KiB each")
    if SECRETS.search(content):raise ValueError("A selected file appears to contain a credential. Keep it local or provide a redacted snippet.")
    if re.search(r"#session=[A-Za-z0-9_-]{16,}",content):raise ValueError("Local session credentials stay local")
    for match in ASSIGNMENT.finditer(content):
        value=match.group(1)
        if not re.search(r"(?i)(redacted|example|placeholder|your[_ -]|process\.env|os\.environ|\$\{|<)",value):
            raise ValueError("A selected file appears to contain a literal credential. Keep it local or redact the snippet.")
    return content


def validate_files(files):
    if not isinstance(files,list) or len(files)>8:raise ValueError("Choose at most eight text files")
    out=[];seen=set();total=0
    for item in files:
        if not isinstance(item,dict) or set(item)!={"path","content","sha256"}:raise ValueError("Each selected file needs a path, UTF-8 content and SHA-256")
        path=safe_path(item["path"]);folded=path.casefold()
        if folded in seen:raise ValueError("Duplicate file reference")
        seen.add(folded);content=check_text(item["content"]);data=content.encode("utf-8");total+=len(data)
        if hashlib.sha256(data).hexdigest()!=item["sha256"]:raise ValueError("Selected file content does not match its checksum")
        out.append({"path":path,"content":content,"sha256":item["sha256"]})
    if total>MAX_TOTAL:raise ValueError("Selected text files exceed the 2 MiB packet limit")
    return out


def read_file(path,reference=None):
    path=Path(path)
    if path.stat().st_size>MAX_FILE:raise ValueError("Select a text file or snippet up to 256 KiB")
    content=path.read_bytes().decode("utf-8")
    ref=safe_path(reference or path.name);check_text(content)
    return {"path":ref,"content":content,"sha256":hashlib.sha256(content.encode("utf-8")).hexdigest()}


def validate_messages(messages):
    if not isinstance(messages,list) or len(messages)>20:raise ValueError("Use at most twenty messages")
    out=[]
    for m in messages:
        if not isinstance(m,dict) or set(m)!={"author","text"} or m["author"] not in ("user","assistant","codebot","note") or not isinstance(m["text"],str) or not m["text"].strip() or len(m["text"])>16000:
            raise ValueError("Messages need an author and nonempty text up to 16,000 characters")
        out.append({"author":m["author"],"text":redact(m["text"])})
    return out


def make_outgoing(project,values=None,messages=None,files=None):
    r=project.report()
    result={"schema":SCHEMA,"id":uuid.uuid4().hex,"direction":"to-site","project_id":r["id"],"source_sha256":r["source"]["sha256"],"created_at":datetime.now(timezone.utc).isoformat(),
            "handoff":packet(project,values),"messages":validate_messages(messages or []),"files":validate_files(files or []),
            "policy":{"roms_included":False,"saves_included":False,"credentials_included":False,"selected_text_only":True,"review_only":True}}
    folder=project.root/"exchange/outbox";folder.mkdir(parents=True,exist_ok=True);write_json(folder/(result["id"]+".json"),result)
    return result


def import_review(project,body):
    r=project.report();allowed={"schema","id","direction","project_id","source_sha256","created_at","handoff","messages","files","policy"}
    if not isinstance(body,dict) or set(body)!=allowed or body.get("schema")!=SCHEMA or body.get("direction")!="to-local":raise ValueError("Import a Port Tool return packet, addressed to the local review inbox")
    if not isinstance(body["id"],str) or not re.fullmatch(r"[a-f0-9]{32}",body["id"]):raise ValueError("Invalid review packet ID")
    if not isinstance(body["created_at"],str) or len(body["created_at"])>100:raise ValueError("Invalid review timestamp")
    if body["project_id"]!=r["id"] or body["source_sha256"]!=r["source"]["sha256"]:raise ValueError("Reply belongs to a different project or source version")
    expected={"roms_included":False,"saves_included":False,"credentials_included":False,"selected_text_only":True,"review_only":True}
    if body["policy"]!=expected or body["handoff"] is not None:raise ValueError("Returned files must be explicitly review-only")
    messages=validate_messages(body["messages"]);files=validate_files(body["files"])
    if not messages and not files:raise ValueError("The return packet contains no messages or selected files")
    root=project.root/"exchange/inbox"/body["id"]
    if root.exists():raise ValueError("This review packet has already been imported")
    root.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=".pending-",dir=root.parent))
    safe={**body,"messages":messages,"files":files}
    # Never write to the supplied project path, execute a patch, or invoke Git.
    try:
        for i,item in enumerate(files):
            target=staging/"files"/str(i)/PurePosixPath(item["path"]).name;target.parent.mkdir(parents=True);target.write_bytes(item["content"].encode("utf-8"))
        write_json(staging/"packet.json",safe)
        (staging/"REVIEW_ONLY.md").write_text("# Review only\n\nThese are returned messages and selected text files. No patch has been applied and no file has been executed. The project source is unchanged. Review each diff and its proposed tests before doing any separate engineering work.\n",encoding="utf-8")
        os.rename(staging,root)
    except BaseException:
        shutil.rmtree(staging,ignore_errors=True);raise
    return {"id":body["id"],"messages":messages,"files":[{"index":i,"path":f["path"],"sha256":f["sha256"],"size":len(f["content"].encode("utf-8"))} for i,f in enumerate(files)],"review_only":True,"directory":str(root)}


def reviews(project):
    out=[]
    for path in sorted((project.root/"exchange/inbox").glob("*/packet.json"),reverse=True):
        if not re.fullmatch(r"[a-f0-9]{32}",path.parent.name):continue
        p=json.loads(path.read_text(encoding="utf-8"));out.append({"id":p["id"],"messages":p["messages"],"files":[{"index":i,"path":f["path"],"sha256":f["sha256"],"size":len(f["content"].encode("utf-8"))} for i,f in enumerate(p["files"])],"review_only":True})
    return out


def review_file(project,review_id,index):
    if not re.fullmatch(r"[a-f0-9]{32}",review_id):raise ValueError("Invalid review ID")
    root=project.root/"exchange/inbox"/review_id
    p=json.loads((root/"packet.json").read_text(encoding="utf-8"))
    if not isinstance(index,int) or index<0 or index>=len(p["files"]):raise ValueError("Invalid file index")
    return p["files"][index]
