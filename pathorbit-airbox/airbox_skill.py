"""WorkBuddy bridge. No application imports requiring pystray or Pillow."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

BASE = Path(__file__).resolve().parent
BINDING = BASE / "airbox.local.json"


def launcher():
    if BINDING.is_file():
        link = json.loads(BINDING.read_text(encoding="utf-8"))
        name=link.get("launcher","启动空投箱.bat")
        if name not in ("start.bat","启动空投箱.bat"):return None
        path = Path(link["root"]) / name
        if not path.is_absolute() or not path.is_file():
            return None
        if hashlib.sha256(path.read_bytes()).hexdigest() != link["sha256"]:
            return None
        return path
    for name in ("启动空投箱.bat", "start.bat"):
        if (BASE / name).is_file():
            return BASE / name
    return None


def inspect_tools(suggest=False):
    from airbox import discover
    candidates = discover.detect_candidates() if suggest else []
    tools = discover.detect_tools(candidates)
    if suggest:
        for item in tools:
            kinds = [c.get("kind") for c in candidates if c["tool"]==item["tool"]]
            item["save_locations"] = kinds.count("save")
            item["task_roots"] = kinds.count("tasks")
            item["workspaces"] = kinds.count("workspace")
            item["leads_only"] = kinds.count("name") + kinds.count("dialog")
            item["candidates"] = len(kinds)-item["leads_only"]
            item["action"] = ("核对保存目录或工作区，可能混有输入文件" if item["candidates"]
                              else "未核实保存位置。有明确项目时使用 prepare 送入面板")
    result = {"tools": tools, "changed": False}
    if suggest:
        result["shared_downloads"] = any(c["tool"] == "downloads" for c in candidates)
    return result


def bridge(path):
    if not os.environ.get("AIRBOX_DATA_DIR", "").strip():
        os.environ["AIRBOX_DATA_DIR"] = str(path.parent / "data")
    from airbox import windowctl
    return windowctl


def open_panel():
    path = launcher()
    if not path:
        return {"status": "launcher_unavailable"}
    ctl = bridge(path)
    sent = bool(ctl.endpoint(wake=True))
    if not sent:
        os.startfile(str(path))
    for _ in range(60):
        time.sleep(.2)
        if not sent:
            sent = bool(ctl.endpoint(wake=True))
        if sent:
            state = ctl.bridge_status()
            if state["visible"] and state["foreground"]:
                return dict(state, status="shown")
    return dict(ctl.bridge_status(), status="requested")


def prepare(tool, workspace):
    path = launcher()
    if not path:
        return {"status":"launcher_unavailable"}
    ctl = bridge(path)
    from airbox import discover
    folder = os.path.abspath(workspace or os.getcwd())
    if (not tool or Path(folder) in (BASE, path.parent) or
            not discover.skill_candidate(tool,folder)):
        return {"status":"rejected","changed":False}
    if not ctl.endpoint():
        result = open_panel()
        if not ctl.endpoint():
            return dict(result, changed=False)
    status = ctl.propose(tool,folder)
    return {"tool":tool, "status":status, "changed":False}


def deliver(tool, files):
    path = launcher()
    if not path:
        return {"status":"launcher_unavailable"}
    ctl = bridge(path)
    if not ctl.endpoint():
        open_panel()
    return {"status":ctl.propose(tool,files)}



def inventory():
    from airbox.discover import detect_tools
    items=detect_tools([],full=True)
    for item in items:
        k=item['tool']
        item['mode']='missing' if '目标缺失' in item['basis'] else 'automatic' if k in ('codex','zcode') else 'service' if k in ('minimax','codebuddy') else 'watch' if k=='qwen' else 'guided' if k in ('workbuddy','doubao','deepseek') else 'unverified'
    return {'tools':items,'changed':False,'status':'review','bound':BINDING.exists(),
            'python_ok':sys.version_info >= (3,9)}

def provision():
    """Keep the runtime and local data independent of the skill manager's cache."""
    import shutil,subprocess,tempfile
    if BINDING.exists() or (BASE/'启动空投箱.bat').exists():
        path=launcher()
        if not path:raise ValueError('binding')
        return path.parent
    parent=Path(os.environ['LOCALAPPDATA'])/'Airbox'
    dest=parent/'desktop'
    files=['start.bat','airbox_skill.py','airbox_mcp.py','connect.py','connect.bat','requirements.txt','README.md']
    files += ['airbox/'+n+'.py' for n in ('__init__','config','discover','dragdrop','indexer','main','server','tags','watcher','windowctl')]
    files += ['web/'+n for n in ('index.html','style.css','app.js','airbox.ico')]
    parent.mkdir(exist_ok=True,parents=True)
    if dest.exists():
        if not all((dest/f).read_bytes()==(BASE/f).read_bytes() for f in files):
            raise ValueError('existing_install_differs')
    else:
        with tempfile.TemporaryDirectory(dir=parent) as folder:
            stage=Path(folder)/'desktop'
            for f in files:
                (stage/f).parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(BASE/f,stage/f)
            stage.rename(dest)
    link=dict(root=str(dest),launcher='start.bat',sha256=hashlib.sha256((dest/'start.bat').read_bytes()).hexdigest())
    with BINDING.open('x',encoding='utf8') as out:json.dump(link,out)
    return dest

def setup(selected,confirmed):
    import subprocess
    from airbox.discover import AI_KEYS
    selected=list(dict.fromkeys(selected or []))
    if not confirmed or not selected or any(k not in AI_KEYS for k in selected):
        return {'status':'unconfirmed','changed':False}
    dest=provision()
    exe=dest/'.venv/Scripts/python.exe'
    def run(*cmd):
        return subprocess.run(cmd,cwd=dest,capture_output=True,timeout=180,creationflags=subprocess.CREATE_NO_WINDOW).returncode
    if not exe.exists() and run(sys.executable,'-m','venv','.venv'):
        return {'status':'failed','step':'python'}
    if run(str(exe),'-c','import PIL,pystray'):
        if run(str(exe),'-m','pip','install','--disable-pip-version-check','-r','requirements.txt') or run(str(exe),'-c','import PIL,pystray'):
            return {'status':'failed','step':'dependencies'}
    import connect
    connect.BASE=dest
    report={}
    for key in selected:
        if key in ('codex','zcode','minimax','codebuddy'):
            try:
                connect.install(key,Path.home())
                report[key]='service_needs_test' if key in ('minimax','codebuddy') else 'configured_needs_test'
            except Exception:
                report[key]='check_existing_settings'
        else:
            report[key]='watch_consent_required' if key=='qwen' else 'client_setup_required' if key in ('workbuddy','doubao','deepseek') else 'unverified'
    save_selection(dest,selected)
    panel=open_panel()
    return {'status':'configured' if panel.get('backend_ready') else 'check_panel','tools':report,'panel':panel}

def save_selection(dest,selected):
    import tempfile
    path=dest/'airbox.selection.json'
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=dest,delete=False) as out:
        json.dump({'selected':selected},out)
    os.replace(out.name,path)



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("tools", "suggest", "status", "open", "prepare", "deliver", "connect", "inventory", "setup", "select", "qwen-watch"))
    parser.add_argument("--tool")
    parser.add_argument("--workspace")
    parser.add_argument("--files",nargs="+")
    parser.add_argument("--selected",nargs="+")
    parser.add_argument("--confirmed",action="store_true")
    args = parser.parse_args()
    try:
        if BINDING.is_file() and args.action not in ("inventory","tools","suggest"):
            target=launcher()
            if not target: raise ValueError("binding")
            os.environ.setdefault("AIRBOX_DATA_DIR",str(target.parent/"data"))
        if args.action == "qwen-watch":
            from airbox import discover,indexer
            choices=list(discover.qwen_folders())
            result={"status":"unconfirmed","count":len(choices)}
            if args.confirmed and len(choices)==1 and launcher():
                bridge(launcher())
                indexer.init_db()
                indexer.enable_qwen_watch(choices[0])
                result={"status":"restart_required","count":1}
        elif args.action == "inventory":
            result=inventory()
        elif args.action == "setup":
            result=setup(args.selected,args.confirmed)
        elif args.action == "select":
            from airbox.discover import AI_KEYS
            if not args.confirmed or not args.selected or set(args.selected)-AI_KEYS:
                result={"status":"unconfirmed","changed":False}
            else:
                save_selection(launcher().parent,list(dict.fromkeys(args.selected)))
                result={"status":"selected","count":len(set(args.selected))}
        elif args.action in ("tools", "suggest"):
            result = inspect_tools(args.action == "suggest")
        elif args.action == "deliver":
            result = deliver(args.tool,args.files or [])
        elif args.action == "connect":
            from connect import spec
            result={"mcpServers":{"airbox":dict(spec(args.tool or "workbuddy"),type="stdio")}}
        elif args.action == "prepare":
            result = prepare(args.tool,args.workspace)
        elif args.action == "status":
            path = launcher()
            result = {"bound": BINDING.is_file(), "launcher_ready": bool(path)}
            if path:
                result.update(bridge(path).bridge_status())
        else:
            result = open_panel()
    except Exception as exc:
        result = {"error": type(exc).__name__, "status": "failed"}
    print(json.dumps(result, ensure_ascii=True))
    return int(result.get("status") in ("failed", "launcher_unavailable","unavailable","offline","unconfirmed","busy","rejected"))


if __name__ == "__main__":
    sys.exit(main())

