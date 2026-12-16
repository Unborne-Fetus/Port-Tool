from __future__ import annotations
import json
import os
from pathlib import Path
import re
import tempfile
from .analysis import analyze, handoff


def default_workspace():
    base=Path(os.environ.get("LOCALAPPDATA",Path.home()/".local/share"))
    return base/"PortTool"/"projects"


def write_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".porttool-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(value,f,indent=2,ensure_ascii=False);f.write("\n");f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


class Project:
    def __init__(self, root):
        self.root=Path(root).resolve()
        self.settings_path=self.root/"project.local.json"
        self.report_path=self.root/"report.porttool.json"

    def settings(self): return json.loads(self.settings_path.read_text(encoding="utf-8"))
    def report(self): return json.loads(self.report_path.read_text(encoding="utf-8"))
    def save(self, report):
        write_json(self.report_path,report)
        (self.root/"handoff.md").write_text(handoff(report),encoding="utf-8")

    def configure(self, values):
        settings=self.settings()
        for key in ("tools","runtime","symbols_file","platform"):
            if key in values: settings[key]=values[key]
        if not isinstance(settings.get("tools",{}),dict) or not isinstance(settings.get("runtime",{}),dict):
            raise ValueError("Tools and runtime settings must be objects")
        write_json(self.settings_path,settings)
        return settings


class Workspace:
    def __init__(self, root=None):
        self.root=Path(root or default_workspace()).resolve();self.root.mkdir(parents=True,exist_ok=True)

    def get(self, project_id):
        if not re.fullmatch(r"[a-f0-9]{24}",str(project_id)): raise ValueError("Invalid project ID")
        project=Project(self.root/project_id)
        if not project.settings_path.is_file(): raise ValueError("Project does not exist in this workspace")
        return project

    def create(self, source, name=None, log=lambda _:None):
        report=analyze(source,name=name,log=log);project=Project(self.root/report["id"])
        project.root.mkdir(parents=True,exist_ok=True)
        if project.report_path.exists():
            previous=project.report()
            for key in ("recovery","builds","receipts"): report[key]=previous.get(key,report[key])
        source_path=str(Path(source).resolve())
        if project.settings_path.exists():
            settings=project.settings()
            # An explicit import of the same bytes repairs a moved input without
            # losing project configuration or previously verified output receipts.
            if settings.get("source_path") != source_path:
                settings["source_path"]=source_path
                write_json(project.settings_path,settings)
        else:
            write_json(project.settings_path,{"schema":"porttool.local-project/1","id":report["id"],"source_path":source_path,"tools":{},"runtime":{},"symbols_file":"","platform":"auto"})
        project.save(report);return project

    def list(self):
        result=[]
        for path in self.root.glob("*/report.porttool.json"):
            try:
                r=json.loads(path.read_text(encoding="utf-8"))
                result.append({"id":r["id"],"name":r["name"],"source_sha256":r["source"]["sha256"],"format":r["image"]["format"],"architecture":r["image"]["architecture"],"created_at":r["created_at"],"recovered":bool(r.get("recovery")),"blockers":sum(b["status"]=="open" for b in r["blockers"])})
            except (OSError,ValueError,KeyError): continue
        return sorted(result,key=lambda r:r["created_at"],reverse=True)
