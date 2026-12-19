"""候选来源发现：只读本机明确的工作区配置字段与系统下载目录。

原则：
- 不扫全盘，不读取凭据 / 登录态文件，只读白名单配置文件里的路径字段。
- 安装记录不证明输出位置；只有明确证据才标注 WorkBuddy / ZCode / Claude。
- 其他一律归入“公共下载”或由用户“自定义”添加。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
from pathlib import Path

from . import indexer

TOOL_LABELS = {
    "codex": "Codex",
    "doubao": "豆包",
    "workbuddy": "WorkBuddy",
    "zcode": "ZCode",
    "claude": "Claude",
    "downloads": "公共下载",
    "custom": "自定义",
    "cursor":"Cursor", "chatgpt":"ChatGPT", "trae":"Trae", "windsurf":"Windsurf",
}


EXTRA_NAMES = {
  "qwen": [
    "千问",
    "通义千问",
    "Qwen",
    "Qianwen"
  ],
  "codebuddy": [
    "CodeBuddy",
    "CodeBuddy CN",
    "CodeBuddy IDE"
  ],
  "qoder": [
    "Qoder",
    "Qoder CN"
  ],
  "minimax": [
    "MiniMax Code",
    "MiniMax",
    "MiniMax Agent"
  ],
  "comate": [
    "Comate",
    "Baidu Comate"
  ],
  "autoclaw": [
    "AutoClaw",
    "Auto Claw"
  ],
  "deepseek": [
    "DeepSeek Harness"
  ],
  "copilot": [
    "Copilot",
    "Microsoft Copilot"
  ],
  "catpaw": [
    "CatPaw"
  ],
  "bettbox": [
    "Bettbox"
  ],
  "foxwrite": [
    "FoxWrite"
  ],
  "openpencil": [
    "OpenPencil"
  ],
  "quark": [
    "夸克",
    "Quark"
  ],
  "aistudio": [
    "AI图片工作台"
  ],
  "voicestudio": [
    "VoiceStudio"
  ],
  "yuanbao": [
    "腾讯元宝",
    "元宝",
    "Yuanbao"
  ],
  "kimi": [
    "Kimi",
    "Kimi Code"
  ],
  "gemini": [
    "Gemini",
    "Google Gemini"
  ],
  "grok": [
    "Grok"
  ],
  "ollama": [
    "Ollama"
  ],
  "lmstudio": [
    "LM Studio"
  ],
  "cherry": [
    "Cherry Studio"
  ],
  "kiro": [
    "Kiro"
  ],
  "opencode": [
    "OpenCode"
  ],
  "antigravity": [
    "Antigravity",
    "Google Antigravity"
  ],
  "openclaw": [
    "OpenClaw"
  ],
  "coze": [
    "Coze",
    "扣子"
  ],
  "ima": [
    "ima",
    "ima.copilot"
  ],
  "comfyui": [
    "ComfyUI"
  ],
  "jimeng": [
    "即梦",
    "即梦AI"
  ],
  "tabbit": [
    "Tabbit"
  ],
  "lingguang": [
    "灵光"
  ],
  "tongyi": [
    "通义灵码",
    "Lingma"
  ],
  "monica": [
    "Monica"
  ],
  "chatbox": [
    "Chatbox",
    "Chatbox AI"
  ],
  "zhipu": [
    "智谱清言"
  ],
  "perplexity": [
    "Perplexity"
  ]
}
TOOL_LABELS.update({k:v[0] for k,v in EXTRA_NAMES.items()})
AI_KEYS = frozenset(TOOL_LABELS) - {"downloads","custom"}


def _downloads_dir():
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                        ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]
        fid = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wt.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_int32
        out = ctypes.c_void_p()
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out))
        if hr == 0 and out.value:
            p = ctypes.wstring_at(out.value)
            ole32.CoTaskMemFree(out)
            if p and os.path.isdir(p):
                return p
    except Exception:
        pass
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    p = os.path.join(home, "Downloads")
    return p if os.path.isdir(p) else ""


def _home():
    return os.environ.get("USERPROFILE") or os.path.expanduser("~")


def _appdata():
    return os.environ.get("APPDATA") or os.path.join(_home(), "AppData", "Roaming")


def _json_safe(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


_PRIORITY = {"dialog":0, "name":1, "workspace":2, "tasks":3, "save":4, "shared":5}


def _add_path(out, path, tool, basis, kind="workspace"):
    if not isinstance(path, str):
        return
    p = path.strip().strip('"')
    if not p or not os.path.isabs(p):
        return
    p = indexer.norm_dir(p)
    if not p or (tool not in ("downloads","custom") and not _safe_folder(p)) or not os.path.isdir(p):
        return
    key = indexer._normcase(os.path.realpath(p))
    if tool in ("downloads","custom"):
        kind = "shared"
    if key in out:
        prev = out[key]
        old = prev["kind"]
        if old == "shared" or (old == "dialog" and kind == "dialog" and prev["tool"] == tool):
            return
        if prev["tool"] != tool and (old == kind or min(_PRIORITY[old], _PRIORITY[kind]) >= 2):
            prev.update(tool="custom", name=os.path.basename(p), tool_label="自定义",
                        kind="shared", basis="多个工具使用同一目录 · 请核对归属")
            return
        if _PRIORITY[old] >= _PRIORITY[kind]:
            return
    label = TOOL_LABELS.get(tool, tool)
    base = os.path.basename(p.rstrip("\\/")) or p
    out[key] = {
        "path": p, "kind": kind, "name": "公共下载" if tool=="downloads" else (label if label.casefold()==base.casefold() else f"{label} · {base}"),
        "tool": tool, "tool_label": label, "basis": basis, "exists": True,
    }


def _workbuddy_tasks(out):
    # Inspect one level of likely task containers, never open a task or a document.
    import itertools
    roots = {Path(_home())/"WorkBuddy", _documents()/"WorkBuddy"}
    for item in list(out.values()):
        if item["tool"] == "workbuddy" and item["kind"] in ("workspace", "save"):
            roots.add(Path(item["path"]))
    for root in roots:
        if not _safe_folder(root):
            continue
        try:
            with os.scandir(root) as entries:
                n = sum(1 for e in itertools.islice(entries, 512)
                        if re.fullmatch(r"20\d\d-\d\d-\d\d-\d\d-\d\d-\d\d", e.name)
                        and e.is_dir(follow_symlinks=False) and not indexer._is_link_dir(e.path))
        except OSError:
            continue
        if n:
            _add_path(out, str(root), "workbuddy",
                      f"发现 {n} 个时间格式的任务子目录 · 选择后也会收录其中的素材及今后新增子目录", "tasks")


def _detect_workbuddy(out):
    # 明确工作区配置：workspace-display-names.json 的 workspaces 键（路径 -> 显示名）
    home = _home()
    for rel, basis in [
        (os.path.join(".workbuddy", "workspace-display-names.json"), "本机 WorkBuddy 工作区配置文件"),
        (os.path.join(".workbuddy", "recent-workspaces.json"), "本机 WorkBuddy 最近工作区配置"),
    ]:
        d = _json_safe(os.path.join(home, rel))
        if not isinstance(d, dict):
            continue
        ws = d.get("workspaces")
        if isinstance(ws, dict):
            for k, v in ws.items():
                if os.path.isabs(str(k)):
                    _add_path(out, k, "workbuddy", basis)
                elif isinstance(v, str) and os.path.isabs(v):
                    _add_path(out, v, "workbuddy", basis)
        elif isinstance(ws, list):
            for item in ws:
                if isinstance(item, str):
                    _add_path(out, item, "workbuddy", basis)
                elif isinstance(item, dict):
                    _add_path(out, item.get("path"), "workbuddy", basis)


def _detect_zcode(out):
    home = _home()
    # 只读明确配置里的工作区字段，不碰 credentials 等凭据文件
    for rel in (os.path.join(".zcode", "cli", "config.json"), os.path.join(".zcode", "v2", "config.json")):
        d = _json_safe(os.path.join(home, rel))
        if not isinstance(d, dict):
            continue
        for key in ("workspace", "workspaces", "recentWorkspace", "recentWorkspaces",
                    "lastWorkspace", "lastWorkspaces", "projectPaths"):
            v = d.get(key)
            if isinstance(v, str):
                _add_path(out, v, "zcode", "本机 ZCode 配置中的工作区字段")
            elif isinstance(v, list):
                for item in v[:20]:
                    if isinstance(item, str):
                        _add_path(out, item, "zcode", "本机 ZCode 配置中的工作区字段")
                    elif isinstance(item, dict):
                        _add_path(out, item.get("path"), "zcode", "本机 ZCode 配置中的工作区字段")
            elif isinstance(v, dict):
                for k, sub in list(v.items())[:20]:
                    if os.path.isabs(str(k)):
                        _add_path(out, k, "zcode", "本机 ZCode 配置中的工作区字段")
                    elif isinstance(sub, dict):
                        _add_path(out, sub.get("path"), "zcode", "本机 ZCode 配置中的工作区字段")


def _detect_claude(out):
    home = _home()
    # Claude Code：~/.claude.json 的 projects 键就是项目目录；只取键名
    p = os.path.join(home, ".claude.json")
    if os.path.isfile(p):
        try:
            # 文件可能较大且含会话，只解析顶层 projects 的键；过大的文件直接跳过
            if os.path.getsize(p) > 4 * 1024 * 1024:
                return
            # 只解析顶层 projects 的键
            with open(p, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            projects = d.get("projects") if isinstance(d, dict) else None
            if isinstance(projects, dict):
                for k in list(projects.keys())[:30]:
                    if os.path.isabs(str(k)):
                        _add_path(out, k, "claude", "本机 Claude Code 配置（~/.claude.json）中的项目目录")
        except Exception:
            pass


def _dialog_locations():
    """Windows common file dialogs record one last visited folder per executable."""
    import winreg
    names = {k + '.exe':k for k in ('workbuddy','zcode','codex','doubao','claude','chatgpt','trae','cursor','windsurf')}
    names['豆包.exe'] = 'doubao'
    get_path = ctypes.WinDLL("shell32").SHGetPathFromIDListW
    get_path.argtypes = [ctypes.c_void_p, wt.LPWSTR]
    key = r'Software\Microsoft\Windows\CurrentVersion\Explorer\ComDlg32\LastVisitedPidlMRU'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as reg:
            for i in range(min(256,winreg.QueryInfoKey(reg)[1])):
                name, raw, kind = winreg.EnumValue(reg,i)
                if not name.isdigit() or kind != winreg.REG_BINARY or len(raw)>65535:
                    continue
                end = next((i for i in range(0,min(len(raw)-1,128),2) if raw[i:i+2]==b'\0\0'),None)
                if not end:
                    continue
                tool = names.get(raw[:end].decode('utf-16le','replace').casefold())
                if not tool:
                    continue
                pidl = raw[end+2:]
                pos = 0
                while pos+2 <= len(pidl):
                    size = int.from_bytes(pidl[pos:pos+2],'little')
                    if size < 2:
                        break
                    pos += size
                if not pos or pidl[pos:pos+2] != b'\0\0':
                    continue
                buf = ctypes.create_unicode_buffer(32768)
                if get_path(ctypes.create_string_buffer(pidl),buf):
                    yield tool, Path(buf.value)
    except OSError:
        return



def _detect_dialogs(out):
    for tool, folder in _dialog_locations():
        if _safe_folder(folder) and folder.is_dir():
            _add_path(out, str(folder), tool, "Windows 文件对话框 · 最近打开或保存的位置，可能是输入目录", "dialog")


def detect_candidates(existing_roots=None):
    """返回候选目录列表（已存在、去重、按工具+路径排序）。仅检查路径和任务目录特征，不打开工作区文件。"""
    existing = set()
    for r in existing_roots or []:
        try:
            existing.add(indexer._normcase(os.path.realpath(r)))
        except Exception:
            pass
    out = {}
    dl = _downloads_dir()
    if dl:
        _add_path(out, dl, "downloads", "系统下载目录 · 可能包含多个应用的文件")
    _add_path(out, str(Path(_home()) / "Doubao" / "chats"), "doubao",
              "豆包本地工作任务目录 · 包含历史任务及素材。仅接收新成品时无需勾选", "tasks")
    for fn in (_detect_codex, _detect_workbuddy, _detect_zcode, _detect_claude, _extra_locations, _workbuddy_tasks, _detect_dialogs):
        try:
            fn(out)
        except Exception:
            pass

    items = list(out.values())
    filtered = []
    for it in items:
        try:
            key = indexer._normcase(os.path.realpath(it["path"]))
        except Exception:
            key = indexer._normcase(it["path"])
        if key in existing:
            it = dict(it, already_added=True)
        filtered.append(it)
    order = {"workbuddy": 0, "zcode": 1, "claude": 2, "downloads": 3}
    filtered.sort(key=lambda x: (-_PRIORITY.get(x["kind"],0) if x["kind"]!="shared" else 1, order.get(x["tool"], 9), x["path"].casefold()))
    return filtered

def _documents():
    try:
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            return Path(buf.value)
    except Exception:
        pass
    return Path(_home()) / "Documents"


def qwen_folders():
    # Only identify the documented layout observed on this machine. Never enumerate files.
    import itertools
    bases = [_documents()]
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        drive = chr(65+i)+":\\"
        if mask & (1<<i) and ctypes.windll.kernel32.GetDriveTypeW(drive)==3:
            bases.append(Path(drive)/"Documents")
    for base in dict.fromkeys(bases):
        parent = base/"qwen-agent"
        if not _safe_folder(parent):continue
        try:
            with os.scandir(parent) as rows:
                for row in itertools.islice(rows,128):
                    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}",row.name):continue
                    folder=Path(row.path)/"default"
                    if _safe_folder(folder) and folder.is_dir():yield folder
        except OSError:continue


def _detect_codex(out):
    _add_path(out, str(_documents() / "Codex"), "codex", "文档中的 Codex 同名目录，请核对用途", "name")


def _safe_folder(path, *, zcode_output=False, minimax_output=False):
    from . import config
    p = Path(os.path.normpath(path))
    if not p.is_absolute() or not re.fullmatch('[a-zA-Z]:', p.drive):
        return False
    if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) != 3:
        return False
    if p in (Path(p.anchor), Path(_home()), _documents(), Path(_home())/'Desktop') or len(p.parts)<3 and p.name.lower() in ("users","programdata"):
        return False
    parts = p.parts
    if minimax_output:
        sessions = Path(_home()) / ".minimax" / "sessions"
        if sessions in p.parents:
            rel = p.relative_to(sessions)
            if (len(rel.parts) >= 3 and rel.parts[1].casefold() == "workspace"
                    and re.fullmatch(r"mvs_[0-9a-f]{32}", rel.parts[0], re.I)):
                parts = sessions.parent.parent.parts + rel.parts
    if zcode_output:
        workspace = Path(_home()) / ".zcode" / "workspace"
        if workspace in p.parents:
            rel = p.relative_to(workspace)
            if len(rel.parts) >= 2 and re.fullmatch(r"draft-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", rel.parts[0], re.I):
                # Only skip this single hidden component. Reparse checks still cover every ancestor.
                parts = workspace.parent.parent.parts + rel.parts
    if any(part.startswith('.') or part.lower() in ('appdata','node_modules','windows',
            'program files','program files (x86)','__pycache__') for part in parts):
        return False
    if any(root in (p, *p.parents) for root in (config.APP_DIR, config.DATA_DIR)):
        return False
    return not any(indexer._is_link_dir(str(x)) for x in (p,*p.parents) if x != Path(p.anchor))


def skill_candidate(tool, raw):
    if tool not in TOOL_LABELS or tool in ('custom','downloads') or not isinstance(raw,str):
        return None
    if not _safe_folder(raw):
        return None
    folder = Path(os.path.normpath(raw))
    if not folder.is_dir() or folder == Path(_downloads_dir()):
        return None
    out = {}
    _add_path(out, str(folder), tool, "AI 助手提供的项目目录 · 请核对后确认")
    return next(iter(out.values()), None)


def _extra_locations(out):
    from urllib.parse import urlsplit, unquote
    bases = [_documents(), Path(_home()) / 'Desktop']
    dl = _downloads_dir()
    if dl:
        bases.append(Path(dl))
    for tool, aliases in [('workbuddy', ('WorkBuddy','WorkBuddy Projects')),
                          ('doubao', ('豆包','Doubao','豆包下载')),
                          ('zcode', ('ZCode','ZCode Projects'))]:
        for base in bases:
            for name in aliases:
                p = base / name
                if _safe_folder(p):
                    _add_path(out, str(p), tool, '工具同名文件夹 · 请核对实际用途', 'name')
        for rel in ('User/globalStorage/storage.json', 'User/settings.json',
                    'settings.json', 'public_config.json'):
            p = Path(_appdata()) / aliases[0 if tool != 'doubao' else 1] / rel
            try:
                if p.stat().st_size > 2**21:
                    continue
                obj = _json_safe(p)
                if not isinstance(obj, dict):
                    continue
                for section in [obj] + [obj.get(k) for k in ('settings','preferences','general','download')]:
                    if not isinstance(section,dict):
                        continue
                    for key in ('downloadPath','downloadDir','outputPath','savePath','defaultDownloadPath',
                                'downloadDirectory','outputDirectory','saveDirectory','default_directory'):
                        if key == 'default_directory' and section is not obj.get('download'):
                            continue
                        value = section.get(key)
                        if isinstance(value,str) and _safe_folder(value):
                            _add_path(out, value, tool, '应用设置中的保存或下载位置 · 可能包含其他文件', 'save')
                values = [obj.get(k) for k in ('workspacePath','lastWorkspace','defaultWorkspacePath',
                          'defaultWorkspaceDir','workspaceStoragePath')]
                for arr in (obj.get('recentWorkspaces'), obj.get('workspaces'),
                            (obj.get('profileAssociations') or {}).get('workspaces')
                            if isinstance(obj.get('profileAssociations'),dict) else None):
                    if isinstance(arr, (list, dict)):
                        values.extend(list(arr)[:24])
                for val in values:
                    if isinstance(val, dict):
                        val = val.get('folderUri') or val.get('path')
                    if not isinstance(val, str):
                        continue
                    if val.startswith('file:///'):
                        val = unquote(urlsplit(val).path[1:])
                    if _safe_folder(val):
                        _add_path(out, val, tool, '应用记录中的工作区 · 可能同时包含素材与产物')
            except (OSError,ValueError):
                continue


def _local_target(b):
    # Parse only local LinkInfo. Never execute, resolve or follow a shell link.
    def u(i):
        return int.from_bytes(b[i:i+4], 'little')
    if u(0) != 76 or not u(20) & 2:
        return ''
    start = 76 + (2 + int.from_bytes(b[76:78], 'little') if u(20)&1 else 0)
    if not u(start+8)&1 or not 28 <= u(start+4) <= u(start) <= len(b)-start:
        return ''
    wide = u(start+4) >= 36 and u(start+28)
    off = wide or u(start+16)
    if not u(start+4) <= off < u(start):
        return ''
    raw = b[start+off:start+u(start)]
    if wide:
        return raw[:len(raw)//2*2].decode('utf-16le','replace').split('\0')[0]
    return raw.split(b'\0')[0].decode('mbcs','replace')


def recent_folders():
    """Only on explicit request. Return folder paths, never shortcut or document names."""
    import heapq
    out = {}
    root = Path(_appdata())/'Microsoft/Windows/Recent'
    try:
        with os.scandir(root) as entries:
            links = heapq.nlargest(60, ((e.stat(follow_symlinks=False).st_mtime, e.path)
                for e in entries if e.name.lower().endswith('.lnk') and e.is_file(follow_symlinks=False)))
    except OSError:
        return []
    for _, link in links:
        try:
            with open(link, 'rb') as fh:
                path = _local_target(fh.read(65536))
            if not path or not _safe_folder(path):
                continue
            target = Path(path)
            if target.suffix.lower() in ('.lnk','.exe','.msi','.url','.cmd','.bat'):
                continue
            folder = target if target.is_dir() else target.parent
            if _safe_folder(folder) and folder.is_dir():
                _add_path(out, str(folder), 'custom', 'Windows 最近使用 · 工具归属待确认')
            if len(out) >= 12:
                break
        except (OSError,ValueError):
            continue
    return list(out.values())


def _matches_product(label, names):
    # Windows 卸载项常带版本号、架构或用户范围。拒绝仅前缀相同的其他软件。
    return any(re.fullmatch(re.escape(name) + r"(?:\s+(?:版本\s*)?v?\d+(?:\.\d+){0,5})?(?:\s*\([^)]*\))*",
                            label.strip(), re.IGNORECASE) for name in names)


def _shortcuts():
    for base in (_appdata(), os.getenv("PROGRAMDATA")):
        if not base:
            continue
        root = Path(base) / "Microsoft/Windows/Start Menu/Programs"
        try:
            with os.scandir(root) as entries:
                for e in entries:
                    if e.name.lower().endswith(".lnk") and e.is_file(follow_symlinks=False):
                        yield e.name[:-4]
                    elif e.is_dir(follow_symlinks=False) and not indexer._is_link_dir(e.path):
                        try:
                            with os.scandir(e.path) as nested:
                                for sub in nested:
                                    if sub.name.lower().endswith(".lnk") and sub.is_file(follow_symlinks=False):
                                        yield sub.name[:-4]
                        except OSError:
                            continue
        except OSError:
            continue


def detect_tools(items, *, full=False):
    """安装线索只用于展示工具和选择入口，不授权目录访问。"""
    import shutil
    import winreg
    names = {
        "codex": ("Codex", "OpenAI Codex"), "claude": ("Claude", "Claude Code"),
        "doubao": ("豆包", "Doubao"),
        "zcode": ("ZCode", "Z Code"), "workbuddy": ("WorkBuddy",),
        "cursor": ("Cursor",), "chatgpt": ("ChatGPT", "OpenAI ChatGPT"),
        "trae": ("Trae", "Trae CN"), "windsurf": ("Windsurf",),
    }
    names.update(EXTRA_NAMES)
    found = {}
    for item in items:
        if item["tool"] in names:
            found[item["tool"]] = "发现候选目录"
    for shortcut in _shortcuts():
        for key, labels in names.items():
            if _matches_product(shortcut, labels):
                found[key] = "发现开始菜单快捷方式"
    for key in names:
        if key in {"ima","cherry","minimax","aistudio","deepseek","quark","copilot"}:
            continue
        if any(shutil.which(key + ext) for ext in (".exe", ".cmd")):
            found[key] = "发现本机程序"
    local = Path(os.getenv("LOCALAPPDATA") or Path(_home()) / "AppData/Local")
    for key, labels in names.items():
        if any((local / "Programs" / label / (label + ".exe")).is_file() for label in labels):
            found[key] = "发现本机程序"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for branch in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                       r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                with winreg.OpenKey(hive, branch) as base:
                    for n in range(winreg.QueryInfoKey(base)[0]):
                        try:
                            with winreg.OpenKey(base,winreg.EnumKey(base,n)) as sub:
                                label = str(winreg.QueryValueEx(sub,"DisplayName")[0]).casefold()
                            for key, labels in names.items():
                                if _matches_product(label, labels):
                                    found[key] = "发现安装记录"
                        except OSError:
                            continue
            except OSError:
                continue
    # Microsoft Store 的应用可能没有桌面版卸载项。
    try:
        with os.scandir(local / "Packages") as packages:
            for entry in packages:
                for key in ("codex","chatgpt"):
                    if entry.name.casefold().startswith("openai."+key+"_"):
                        found.setdefault(key, "发现应用目录")
    except OSError:
        pass
    # Include packaged Start apps without reading shortcut targets or user documents.
    if full:
        _start_apps(found,names)
        _verify_shortcuts(found,names)
    return [{"tool": k, "label": labels[0], "basis": found[k]} for k, labels in names.items() if k in found]


def _verify_shortcuts(found,names):
    import subprocess
    # Report only known app IDs. Never execute a shortcut, resolve network targets or print paths.
    aliases={label.casefold():key for key,labels in names.items() for label in labels if key in found}
    try:
        shell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        command=r"""
        $app=New-Object -ComObject WScript.Shell
        $list=([Console]::In.ReadToEnd()|ConvertFrom-Json)
        foreach($dir in @($env:APPDATA,$env:PROGRAMDATA)){
          Get-ChildItem "$dir/Microsoft/Windows/Start Menu/Programs" -Filter '*.lnk' -Depth 1 -ErrorAction SilentlyContinue|ForEach-Object {
            $key=$list.psobject.Properties[$_.BaseName].Value
            if($key){
              $exe=$app.CreateShortcut($_.FullName).TargetPath
              if($exe -match '^[A-Za-z]:\\.+\.exe$' -and [IO.DriveInfo]::new($exe.Substring(0,3)).DriveType -eq 'Fixed'){
                "$key "+[int][IO.File]::Exists($exe)
              }
            }
          }
        }"""
        result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-Command',command],
                              input=json.dumps(aliases).encode(),capture_output=True,timeout=6,creationflags=subprocess.CREATE_NO_WINDOW)
        rows=result.stdout.decode("ascii","ignore").splitlines()
        for key in found:
            if key+" 1" in rows:found[key]="快捷方式目标已核实"
            elif key+" 0" in rows and found[key]!="发现本机程序":found[key]="快捷方式目标缺失，需核对安装"
    except (OSError,KeyError,subprocess.TimeoutExpired):pass


def _start_apps(found,names):
    try:
        import subprocess
        shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(shell), "-NoProfile","-NonInteractive","-Command",
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); Get-StartApps | ForEach-Object Name"],
            capture_output=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
        apps={x.strip().casefold() for x in result.stdout.decode("utf8","ignore").splitlines()}
        for key, aliases in names.items():
            label=next((a for a in aliases if a.casefold() in apps),None)
            if label:
                found.setdefault(key,"开始菜单应用")
                names[key]=(label,)
    except (OSError,KeyError,subprocess.TimeoutExpired):
        pass


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="仅报告已知工具名称和检测依据，不读取工作区配置")
    parser.add_argument("--tools", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps({"tools": detect_tools([])}, ensure_ascii=True))


