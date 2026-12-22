"""文件来源、索引、字面搜索与实时版本通知。

数据分层：
- 用户数据：sources（关联来源）、pins（置顶文件夹）——只在用户明确操作时变更。
- 派生索引：files（文件元数据 + 非敏感文本内容）——可随时清空重建。
"""
import os
import posixpath
import re
import sqlite3
import zlib
import stat
import threading
import time
from pathlib import Path

from . import config, tags

_write_lock = threading.RLock()
_rev_cond = threading.Condition()
_revision = 0

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS source_projects(root TEXT PRIMARY KEY, project TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
    root       TEXT PRIMARY KEY,
    real_root  TEXT NOT NULL,
    name       TEXT NOT NULL,
    tool       TEXT NOT NULL DEFAULT 'custom',
    basis      TEXT NOT NULL DEFAULT '',
    paused     INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'ok',
    status_msg TEXT NOT NULL DEFAULT '',
    added_at   REAL,
    last_scan  REAL
);
CREATE TABLE IF NOT EXISTS pins (
    path     TEXT PRIMARY KEY,
    added_at REAL
);
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    real_path   TEXT NOT NULL UNIQUE,
    path        TEXT NOT NULL,
    name        TEXT NOT NULL,
    ext         TEXT,
    category    TEXT,
    size        INTEGER,
    mtime       REAL,
    root        TEXT,
    rel_dir     TEXT NOT NULL DEFAULT '',
    rel_path    TEXT NOT NULL DEFAULT '',
    source_name TEXT,
    source_tool TEXT,
    pinned      INTEGER NOT NULL DEFAULT 0,
    hidden      INTEGER NOT NULL DEFAULT 0,
    sensitive   INTEGER NOT NULL DEFAULT 0,
    tags        TEXT,
    summary     TEXT,
    content     TEXT,
    indexed_at  REAL
);
CREATE TRIGGER IF NOT EXISTS remove_project AFTER DELETE ON sources
BEGIN DELETE FROM source_projects WHERE root=OLD.root; END;
CREATE INDEX IF NOT EXISTS idx_recent ON files(hidden,pinned DESC,mtime DESC,name,id);
CREATE INDEX IF NOT EXISTS idx_dirs ON files(hidden,root,rel_dir);
CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime DESC);
CREATE INDEX IF NOT EXISTS idx_files_root ON files(root);
CREATE INDEX IF NOT EXISTS idx_files_rel ON files(rel_path);
CREATE INDEX IF NOT EXISTS idx_files_cat ON files(category);
"""

# 明显的下载中间文件 / 系统缓存：默认折叠，不删除
_TEMP_RE = re.compile(
    r"(\.crdownload|\.part|\.partial|\.download|\.tmp|\.temp|\.opdownload)$"
    r"|^~\$|^~wrs|^\.~lock\.|^(thumbs\.db|desktop\.ini|\.ds_store)$",
    re.IGNORECASE,
)

# 凭据类文件：只记录元数据，不读取正文、不写入全文
_SENSITIVE_RE = re.compile(
    r"(^\.env(\.|$)|\.env$|\.pem$|\.key$|\.p12$|\.pfx$|\.jks$|\.keystore$"
    r"|\.kdbx$|\.ppk$|^id_(rsa|dsa|ecdsa|ed25519)|^\.netrc$|^\.npmrc$"
    r"|^\.pypirc$|^\.git-credentials$|^credentials|credential|^secrets?\.|"
    r"^auth\.json$|token.*\.json$)",
    re.IGNORECASE,
)

# 双击默认只定位、不直接执行的脚本 / 可执行文件 / 快捷方式
_RISKY_EXTS = {
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp", ".mst", ".scr", ".cpl",
    ".reg", ".lnk", ".url", ".website", ".hta", ".pif", ".gadget",
    ".application", ".appref-ms", ".jar", ".py", ".pyw", ".ahk", ".inf",
    ".msc", ".dll", ".sys", ".sh", ".bash", ".pl", ".rb", ".php",
    ".settingcontent-ms", ".library-ms", ".searchconnector-ms",
}


def _pack_text(content):
    if len(content) < 256:
        return content
    raw = content.encode("utf-8")
    packed = zlib.compress(raw, 1)
    return packed if len(packed) < len(raw) * 0.9 else content


def _unpack_text(value):
    if not isinstance(value, bytes):
        return value or ""
    try:
        return zlib.decompressobj().decompress(value, 160000).decode("utf-8")
    except (ValueError, zlib.error):
        return ""


def compact_index():
    """只改写派生正文，不访问来源文件。分批提交以限制临时空间。"""
    with _write_lock:
        conn = get_conn()
        try:
            cursor = 0
            while True:
                rows = conn.execute("SELECT id,content FROM files WHERE id>? AND typeof(content)='text' "
                                    "AND length(content)>=256 ORDER BY id LIMIT 64", (cursor,)).fetchall()
                if not rows:
                    break
                cursor = rows[-1]["id"]
                with conn:
                    for row in rows:
                        packed = _pack_text(row["content"])
                        if isinstance(packed, bytes):
                            conn.execute("UPDATE files SET content=? WHERE id=?", (packed,row["id"]))
            conn.execute("VACUUM")
        finally:
            conn.close()
    return config.DB_PATH.stat().st_size


def _contains_ci(hay, needle):
    if not needle:
        return 1
    return 1 if str(needle).casefold() in _unpack_text(hay).casefold() else 0


def get_conn():
    conn = sqlite3.connect(str(config.DB_PATH), timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    conn.create_function("contains_ci", 2, _contains_ci)
    return conn


# ---------------------------------------------------------------- 版本通知
def revision():
    return _revision


def _bump():
    global _revision
    with _rev_cond:
        _revision += 1
        _rev_cond.notify_all()


def wait_revision(rev, timeout=15.0):
    with _rev_cond:
        if _revision != rev:
            return _revision
        _rev_cond.wait(timeout)
        return _revision


# ---------------------------------------------------------------- 初始化 / 迁移
def init_db():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    old = False
    if config.DB_PATH.exists():
        try:
            c0 = sqlite3.connect(str(config.DB_PATH), timeout=5)
            cols = [r[1] for r in c0.execute("PRAGMA table_info(files)").fetchall()]
            c0.close()
            if cols and "rel_path" not in cols:
                old = True
        except sqlite3.Error:
            old = True
    conn = get_conn()
    try:
        if old:
            # 旧库含全量正文索引（含凭据），整体丢弃并安全擦除，随后重建
            conn.execute("PRAGMA secure_delete=ON")
            conn.executescript("DROP TABLE IF EXISTS files_fts; DROP TABLE IF EXISTS files;")
            conn.commit()
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('schema_version','2')")
        conn.commit()
    finally:
        conn.close()
    if old:
        c2 = sqlite3.connect(str(config.DB_PATH), timeout=20)
        try:
            c2.execute("VACUUM")
        finally:
            c2.close()
    try:
        c3 = sqlite3.connect(str(config.DB_PATH), timeout=20)
        c3.execute("PRAGMA journal_mode=WAL")
        c3.close()
    except sqlite3.Error:
        pass
    return old


# ---------------------------------------------------------------- 路径工具
def norm_dir(p):
    p = str(p or "").strip().strip('"').strip("'")
    if not p:
        return ""
    p = os.path.abspath(os.path.expanduser(p))
    if len(p) > 3:
        p = p.rstrip("\\/")
    return p


def _normcase(p):
    return os.path.normcase(os.path.normpath(p))


def _is_under(child, parent):
    c = _normcase(child)
    pa = _normcase(parent).rstrip("\\/")
    return c == pa or c.startswith(pa + os.sep)


def is_risky_ext(ext):
    return (ext or "").lower() in _RISKY_EXTS


def is_sensitive_name(name):
    return bool(_SENSITIVE_RE.search(name or ""))


def is_hidden_temp(name):
    return bool(_TEMP_RE.search(name or ""))


def _is_link_dir(path):
    try:
        if os.path.islink(path):
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(path):
            return True
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except OSError:
        return True


def _app_real():
    return _normcase(str(config.APP_DIR.resolve()))


# ---------------------------------------------------------------- 来源管理
PENDING_TOOLS = ("existing", "legacy")
_VISIBLE = "root NOT IN (SELECT root FROM sources WHERE tool IN ('existing','legacy'))"


DIRECT = 'airbox::'
DIRECT_EXT = frozenset(('.txt .md .pdf .ppt .pptx .doc .docx .xls .xlsx .csv .tsv .json .png .jpg .jpeg .webp .gif .svg .bmp .ico .zip .7z .mp3 .mp4 .mov .wav .webm .html .css .py .js .ts .tsx .jsx .xml .rtf .odt .odp .ods .avif .srt .m4a .flac .psd .fig .epub').split())


def enable_qwen_watch(folder):
    from .discover import qwen_folders
    if folder not in set(qwen_folders()):raise ValueError()
    root=DIRECT+"qwen"
    with _write_lock:
        conn=get_conn()
        try:
            with conn:
                conn.execute("INSERT OR IGNORE INTO sources(root,real_root,name,tool,basis,added_at) VALUES(?,?,?,?,?,?)",
                             (root,root,"千问","qwen","千问默认目录 · 仅监听新增文件",time.time()))
                conn.execute("UPDATE sources SET paused=0,basis=? WHERE root=?",("千问默认目录 · 仅监听新增文件",root))
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",("incoming:"+root,str(folder)))
                conn.execute("DELETE FROM meta WHERE key=?",("blocked:"+root,))
        finally:conn.close()
    _bump()


def watch_sources():
    sources=list_sources()
    for s in sources:
        if s["root"]!=DIRECT+"qwen" or s["paused"]:continue
        conn=get_conn()
        try:
            row=conn.execute("SELECT value FROM meta WHERE key=?",("incoming:"+s["root"],)).fetchone()
        finally:conn.close()
        if row:
            from .discover import qwen_folders
            if Path(row[0]) in set(qwen_folders()):s["real_root"]=row[0]
    return sources


def deliver(tool, paths):
    from . import discover
    if tool not in discover.AI_KEYS or not isinstance(paths,list) or not 1 <= len(paths) <= 32:
        return False
    cfg = config.load_config()
    root = DIRECT + tool
    batch = {}
    for path in paths:
        if not isinstance(path,str) or not re.match(r'^[a-zA-Z]:[\\/]',path) or ':' in path[2:] or '\0' in path:
            return False
        p = Path(os.path.normpath(path))
        if (p.suffix.lower() not in DIRECT_EXT or is_risky_ext(p.suffix) or
                is_sensitive_name(p.name) or is_hidden_temp(p.name) or not discover._safe_folder(p, zcode_output=tool=="zcode", minimax_output=tool=="minimax") or
                any(x.casefold() in {e.casefold() for e in cfg["exclude_dirs"]} for x in p.parts) or
                not p.is_file() or p.stat().st_nlink != 1 or abs(time.time()-p.stat().st_mtime)>3600):
            return False
        real = os.path.realpath(p)
        batch[_normcase(real)] = real
    with _write_lock:
        conn = get_conn()
        try:
            with conn:
                if conn.execute("SELECT 1 FROM meta WHERE key=?",('blocked:'+root,)).fetchone():
                    return False
                conn.execute("INSERT OR IGNORE INTO sources(root,real_root,name,tool,basis,added_at) VALUES (?,?,?,?,?,?)",
                             (root,root,discover.TOOL_LABELS[tool],tool,'仅接收工具交付的单个文件，不扫描父目录',time.time()))
                src = dict(conn.execute("SELECT * FROM sources WHERE root=?",(root,)).fetchone())
                if src["paused"]:
                    return False
                for real in batch.values():
                    _upsert(conn,src,cfg,real,os.path.basename(real),_load_pins(conn))
                    if not conn.execute("SELECT 1 FROM files WHERE real_path=? AND root=?",(real,root)).fetchone():
                        raise ValueError('delivery failed')
        finally:
            conn.close()
    _bump()
    return True


def list_sources(include_pending=False):
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT s.*, (SELECT project FROM source_projects WHERE root=s.root) AS project, (SELECT COUNT(*) FROM files f WHERE f.root = s.root) AS file_count
               FROM sources s ORDER BY s.added_at ASC"""
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d["tool"] in PENDING_TOOLS and not include_pending:
            continue
        status, msg = d["status"], d["status_msg"]
        if d["paused"]:
            status, msg = "paused", "已暂停自动监听与扫描"
        elif not d["root"].startswith(DIRECT) and not os.path.isdir(d["real_root"]):
            status, msg = "offline", "目录当前不可访问（离线或已被移除）"
        elif status == "offline":
            status, msg = "ok", ""
        out.append({
            "direct": d["root"].startswith(DIRECT), "root": d["root"], "real_root": d["real_root"], "name": d["name"],
            "project": d["project"] or "", "tool": d["tool"], "basis": d["basis"], "paused": bool(d["paused"]),
            "status": status, "status_msg": msg, "added_at": d["added_at"],
            "last_scan": d["last_scan"], "file_count": d["file_count"] or 0,
        })
    return out


def get_source(root):
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM sources WHERE root=?", (root,)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def add_source(root, name="", tool="custom", basis="手动添加"):
    root = norm_dir(root)
    if not root:
        return {"ok": False, "error": "路径为空"}
    if not os.path.isdir(root):
        return {"ok": False, "error": "目录不存在或不可访问"}
    real = os.path.realpath(root)
    if not name:
        name = os.path.basename(root.rstrip("\\/")) or root
    with _write_lock:
        conn = get_conn()
        try:
            rows = conn.execute("SELECT * FROM sources").fetchall()
            for r in rows:
                if _normcase(r["real_root"]) == _normcase(real):
                    return {"ok": True, "duplicate": True, "source": dict(r)}
            conn.execute(
                "INSERT INTO sources(root,real_root,name,tool,basis,paused,status,added_at) VALUES(?,?,?,?,?,0,'ok',?)",
                (root, real, name, tool or "custom", basis or "", time.time()),
            )
            conn.commit()
            r = conn.execute("SELECT * FROM sources WHERE root=?", (root,)).fetchone()
        finally:
            conn.close()
    _bump()
    return {"ok": True, "duplicate": False, "source": dict(r)}


def classify_source(root, tool, project):
    with _write_lock:
        conn = get_conn()
        try:
            with conn:
                row = conn.execute("SELECT tool FROM sources WHERE root=?", (root,)).fetchone()
                if not row:
                    return False
                if tool != row["tool"]:
                    conn.execute("UPDATE sources SET tool=?, basis='手动指定工具' WHERE root=?", (tool, root))
                    conn.execute("UPDATE files SET source_tool=? WHERE root=?", (tool, root))
                conn.execute("INSERT OR REPLACE INTO source_projects(root,project) VALUES(?,?)", (root, project))
        finally:
            conn.close()
    _bump()
    return True


def _pick_source(real_path, sources):
    best = None
    for s in sources:
        if s["tool"] in PENDING_TOOLS:
            continue
        if _is_under(real_path, s["real_root"]):
            if best is None or len(s["real_root"]) > len(best["real_root"]):
                best = s
    return best


def _rel_of(real_path, src_real_root):
    if src_real_root.startswith(DIRECT):
        return os.path.basename(real_path)
    try:
        rel = os.path.relpath(real_path, src_real_root)
    except ValueError:
        return None
    if rel.startswith(".."):
        return None
    rel = rel.replace("\\", "/")
    return rel


def _assign_owner(conn, file_id, real_path, src):
    rel = _rel_of(real_path, src["real_root"])
    if rel is None:
        return False
    rel_dir = posixpath.dirname(rel)
    conn.execute(
        "UPDATE files SET root=?, source_name=?, source_tool=?, rel_path=?, rel_dir=? WHERE id=?",
        (src["root"], src["name"], src["tool"], rel, rel_dir, file_id),
    )
    return True


def remove_source(root):
    with _write_lock:
        conn = get_conn()
        try:
            row = conn.execute("SELECT * FROM sources WHERE root=?", (root,)).fetchone()
            if not row:
                return {"ok": False, "error": "来源不存在"}
            is_last = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] <= 1
            if root.startswith(DIRECT):
                conn.execute("DELETE FROM meta WHERE key=?",("incoming:"+root,))
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",("blocked:"+root,"1"))
            conn.execute("DELETE FROM sources WHERE root=?", (root,))
            cleared = 0
            if is_last:
                # 移除最后一个来源：撤销派生索引、监听与访问（原件不动；置顶等用户数据保留）
                cleared = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
                conn.execute("DELETE FROM files")
                removed = reassigned = 0
                left = 0
            else:
                remaining = [dict(r) for r in conn.execute("SELECT * FROM sources").fetchall()]
                files = conn.execute("SELECT id, real_path FROM files WHERE root=?", (root,)).fetchall()
                removed = reassigned = 0
                for f in files:
                    owner = _pick_source(f["real_path"], remaining)
                    if owner and _assign_owner(conn, f["id"], f["real_path"], owner):
                        reassigned += 1
                    else:
                        conn.execute("DELETE FROM files WHERE id=?", (f["id"],))
                        removed += 1
                left = len(remaining)
            conn.commit()
        finally:
            conn.close()
    _bump()
    return {"ok": True, "removed_files": removed, "reassigned": reassigned,
            "cleared_files": cleared, "sources_left": left}


def set_source_paused(root, paused):
    with _write_lock:
        conn = get_conn()
        try:
            row = conn.execute("SELECT * FROM sources WHERE root=?", (root,)).fetchone()
            if not row:
                return {"ok": False, "error": "来源不存在"}
            conn.execute(
                "UPDATE sources SET paused=?, status=?, status_msg=? WHERE root=?",
                (1 if paused else 0, "paused" if paused else "ok",
                 "已暂停自动监听与扫描" if paused else "", root),
            )
            conn.commit()
        finally:
            conn.close()
    _bump()
    return {"ok": True, "paused": bool(paused)}


def update_source_status(root, status, msg=""):
    with _write_lock:
        conn = get_conn()
        try:
            conn.execute("UPDATE sources SET status=?, status_msg=? WHERE root=?", (status, msg, root))
            conn.commit()
        finally:
            conn.close()
    _bump()


def clear_derived():
    """清空派生索引，保留来源与置顶（用户数据）。"""
    with _write_lock:
        conn = get_conn()
        try:
            n = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            conn.execute("DELETE FROM files WHERE root NOT LIKE 'airbox::%'")
            conn.commit()
        finally:
            conn.close()
    _bump()
    return n


# ---------------------------------------------------------------- 置顶（用户数据，独立于索引）
def _load_pins(conn):
    return [r["path"] for r in conn.execute("SELECT path FROM pins").fetchall()]


def _pinned_of(real_path, pins):
    for pin in pins:
        if pin and _is_under(real_path, pin):
            return True
    return False


def list_pins():
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute("SELECT path, added_at FROM pins ORDER BY added_at ASC").fetchall()]
    finally:
        conn.close()


def add_pin(path):
    path = norm_dir(path)
    if not path:
        return {"ok": False, "error": "路径为空"}
    if not os.path.isdir(path):
        return {"ok": False, "error": "文件夹不存在"}
    path = os.path.realpath(path)
    with _write_lock:
        conn = get_conn()
        try:
            conn.execute("INSERT OR IGNORE INTO pins(path, added_at) VALUES(?,?)", (path, time.time()))
            conn.commit()
        finally:
            conn.close()
    recompute_pins()
    return {"ok": True}


def remove_pin(path):
    path = norm_dir(path)
    with _write_lock:
        conn = get_conn()
        try:
            conn.execute("DELETE FROM pins WHERE path=? OR path=?", (path, os.path.realpath(path) if path else ""))
            conn.commit()
        finally:
            conn.close()
    recompute_pins()
    return {"ok": True}


def recompute_pins():
    with _write_lock:
        conn = get_conn()
        try:
            pins = _load_pins(conn)
            rows = conn.execute("SELECT id, real_path, path, pinned FROM files").fetchall()
            changed = 0
            for r in rows:
                want = 1 if (_pinned_of(r["real_path"], pins) or _pinned_of(r["path"], pins)) else 0
                if want != r["pinned"]:
                    conn.execute("UPDATE files SET pinned=? WHERE id=?", (want, r["id"]))
                    changed += 1
            conn.commit()
        finally:
            conn.close()
    if changed:
        _bump()
    return changed


def migrate_legacy_roots():
    """把 v1 配置里的 watch_roots / pinned_folders 迁移到 sources / pins 表。"""
    cfg = config.load_config()
    changed_cfg = False
    legacy_roots = cfg.get("watch_roots") or []
    legacy_pins = cfg.get("pinned_folders") or []
    conn = get_conn()
    try:
        src_count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        pin_count = conn.execute("SELECT COUNT(*) FROM pins").fetchone()[0]
    finally:
        conn.close()
    migrated = False
    if legacy_roots:
        for r in legacy_roots:
            rr = norm_dir(r)
            if rr and os.path.isdir(rr):
                add_source(rr, name=os.path.basename(rr.rstrip("\\/")) or rr,
                           tool="existing", basis="升级前已关联的目录")
                migrated = True
        cfg["watch_roots"] = []
        cfg["setup_done"] = True
        changed_cfg = True
    if legacy_pins and pin_count == 0:
        for p in legacy_pins:
            pp = norm_dir(p)
            if pp and os.path.isdir(pp):
                with _write_lock:
                    c = get_conn()
                    try:
                        c.execute("INSERT OR IGNORE INTO pins(path, added_at) VALUES(?,?)", (pp, time.time()))
                        c.commit()
                    finally:
                        c.close()
        cfg["pinned_folders"] = []
        changed_cfg = True
    if changed_cfg:
        save = dict(cfg)
        save.pop("_", None)
        config.save_config(save)
    if legacy_roots and not migrated and src_count == 0:
        # 旧目录已不存在：不保留失效来源，但仍认为已完成初始设置
        pass
    return {"migrated": migrated, "legacy_roots": len(legacy_roots)}


# ---------------------------------------------------------------- 索引
def _read_content(full_path, ext, cfg, sensitive):
    if sensitive:
        return ""
    if ext.lower() not in set(e.lower() for e in cfg.get("text_exts", [])):
        return ""
    try:
        if os.path.getsize(full_path) > int(cfg.get("max_text_size_kb", 512)) * 1024:
            return ""
        with open(full_path, "rb") as fh:
            raw = fh.read(1024 * 1024)
        return raw.decode("utf-8", errors="ignore")[:40000]
    except OSError:
        return ""


def _iter_files_under(base, exclude):
    """遍历目录（不跟随符号链接 / Junction），产出文件完整路径与文件名。"""
    app_real = _app_real()
    stack = [base]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    name = e.name
                    if name in exclude:
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if name.startswith("."):
                                continue
                            if _is_link_dir(e.path):
                                continue
                            if _is_under(e.path, app_real):
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            if e.is_symlink():
                                continue
                            if _is_under(e.path, app_real):
                                continue
                            yield e.path, name
                    except OSError:
                        continue
        except OSError:
            continue


def _upsert(conn, src, cfg, real_path, name, pins):
    try:
        st = os.stat(real_path)
    except OSError:
        return "skipped"
    if not stat.S_ISREG(st.st_mode):
        return "skipped"
    rel = _rel_of(real_path, src["real_root"])
    if rel is None:
        return "skipped"
    rel_dir = posixpath.dirname(rel)
    ext = os.path.splitext(name)[1].lower()
    hidden = 1 if is_hidden_temp(name) else 0
    sensitive = 1 if is_sensitive_name(name) else 0
    pinned = 1 if _pinned_of(real_path, pins) else 0
    row = conn.execute("SELECT id, mtime, size, root, source_name, pinned, hidden, sensitive FROM files WHERE real_path=?",
                       (real_path,)).fetchone()
    if row and row["root"].startswith(DIRECT) and not src["root"].startswith(DIRECT):
        return "skipped"
    if row and row["root"] == src["root"] and row["source_name"] == src["name"] \
            and row["mtime"] == st.st_mtime and row["size"] == st.st_size \
            and row["pinned"] == pinned and row["hidden"] == hidden and row["sensitive"] == sensitive:
        return "skipped"
    content = _read_content(real_path, ext, cfg, sensitive)
    category = tags.detect_category(ext)
    tags_list, summary = tags.make_meta(name, rel_dir or "", ext, content)
    import json as _json
    tags_str = _json.dumps(tags_list, ensure_ascii=False)
    now = time.time()
    conn.execute(
        """INSERT INTO files(real_path,path,name,ext,category,size,mtime,root,rel_dir,rel_path,
                             source_name,source_tool,pinned,hidden,sensitive,tags,summary,content,indexed_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(real_path) DO UPDATE SET
             path=excluded.path, name=excluded.name, ext=excluded.ext, category=excluded.category,
             size=excluded.size, mtime=excluded.mtime, root=excluded.root, rel_dir=excluded.rel_dir,
             rel_path=excluded.rel_path, source_name=excluded.source_name, source_tool=excluded.source_tool,
             pinned=excluded.pinned, hidden=excluded.hidden, sensitive=excluded.sensitive,
             tags=excluded.tags, summary=excluded.summary, content=excluded.content, indexed_at=excluded.indexed_at""",
        (real_path, real_path, name, ext, category, st.st_size, st.st_mtime, src["root"], rel_dir, rel,
         src["name"], src["tool"], pinned, hidden, sensitive, tags_str, summary, _pack_text(content), now),
    )
    return "updated" if row else "added"


def index_all(progress=None):
    """增量扫描所有来源。"""
    t0 = time.time()
    cfg = config.load_config()
    init_db()
    exclude = set(cfg.get("exclude_dirs", []))
    added = updated = skipped = removed = 0
    with _write_lock:
        conn = get_conn()
        try:
            sources = [dict(r) for r in conn.execute("SELECT * FROM sources").fetchall()]
            pins = _load_pins(conn)
            for src in sources:
                if src["tool"] in PENDING_TOOLS:
                    continue
                if src["paused"]:
                    conn.execute("UPDATE sources SET status='paused', status_msg=? WHERE root=?",
                                 ("已暂停自动监听与扫描", src["root"]))
                    continue
                if src["root"].startswith(DIRECT):
                    for item in conn.execute("SELECT id,real_path FROM files WHERE root=?", (src["root"],)).fetchall():
                        if not os.path.isfile(item["real_path"]):
                            conn.execute("DELETE FROM files WHERE id=?", (item["id"],))
                            removed += 1
                    continue
                real_root = src["real_root"]
                if not os.path.isdir(real_root):
                    conn.execute("UPDATE sources SET status='offline', status_msg=? WHERE root=?",
                                 ("目录当前不可访问（离线或已被移除）", src["root"]))
                    continue
                seen = set()
                try:
                    for full, name in _iter_files_under(real_root, exclude):
                        real_path = os.path.realpath(full)
                        if not _is_under(real_path, real_root):
                            continue
                        owner = _pick_source(real_path, sources)
                        if owner is not src:
                            continue
                        seen.add(_normcase(real_path))
                        res = _upsert(conn, owner, cfg, real_path, name, pins)
                        if res == "added":
                            added += 1
                        elif res == "updated":
                            updated += 1
                        else:
                            skipped += 1
                        if progress and res != "skipped" and (added + updated) and (added + updated) % 500 == 0:
                            progress(added + updated)
                    for r in conn.execute("SELECT id, real_path FROM files WHERE root=?", (src["root"],)):
                        if _normcase(r["real_path"]) not in seen:
                            conn.execute("DELETE FROM files WHERE id=?", (r["id"],))
                            removed += 1
                    conn.execute("UPDATE sources SET status='ok', status_msg='', last_scan=? WHERE root=?",
                                 (time.time(), src["root"]))
                except Exception as e:  # 扫描失败：区分离线
                    conn.execute("UPDATE sources SET status='error', status_msg=? WHERE root=?",
                                 (str(e)[:200], src["root"]))
            if not sources:
                removed += conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
                conn.execute("DELETE FROM files")
            conn.commit()
        finally:
            conn.close()
        if added or updated or removed:
            _bump()
    return {"added": added, "updated": updated, "removed": removed, "skipped": skipped,
            "elapsed": round(time.time() - t0, 3), "revision": revision()}


def _excluded_rel(real_path, src_real_root, exclude):
    rel = _rel_of(real_path, src_real_root)
    if rel is None:
        return True
    parts = rel.split("/")
    if any(p in exclude for p in parts) or any(p.startswith(".") for p in parts[:-1]):
        return True
    if _is_under(real_path, _app_real()):
        return True
    return False


def process_paths(root, paths):
    """监听线程回调：处理某来源下发生变化的路径（增/改/删/目录重命名）。"""
    cfg = config.load_config()
    exclude = set(cfg.get("exclude_dirs", []))
    changed = 0
    with _write_lock:
        conn = get_conn()
        try:
            sources = [dict(r) for r in conn.execute("SELECT * FROM sources").fetchall()]
            src = next((s for s in sources if s["root"] == root), None)
            if not src or src["paused"] or src["tool"] in PENDING_TOOLS:
                return 0
            pins = _load_pins(conn)
            for p in paths:
                p = os.path.realpath(p)
                owner = _pick_source(p, sources)
                if not owner or owner["paused"] or not _is_under(p, src["real_root"]):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    cur = conn.execute("DELETE FROM files WHERE real_path = ? COLLATE NOCASE", (p,))
                    if cur.rowcount:
                        changed += cur.rowcount
                    # 可能被删除的是目录：清理其下所有记录
                    cur = conn.execute(
                        "DELETE FROM files WHERE real_path LIKE ? ESCAPE '\\'",
                        (p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "\\%",),
                    )
                    if cur.rowcount:
                        changed += cur.rowcount
                    continue
                if not _is_under(p, src["real_root"]):
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if _excluded_rel(p, owner["real_root"], exclude):
                        continue
                    for full, name in _iter_files_under(p, exclude):
                        rp = os.path.realpath(full)
                        if not _is_under(rp, src["real_root"]):
                            continue
                        owner = _pick_source(rp, sources)
                        if not owner or owner["paused"]:
                            continue
                        if _upsert(conn, owner, cfg, rp, name, pins) in ("added", "updated"):
                            changed += 1
                elif stat.S_ISREG(st.st_mode):
                    if _excluded_rel(p, src["real_root"], exclude):
                        continue
                    name = os.path.basename(p)
                    if _upsert(conn, owner, cfg, p, name, pins) in ("added", "updated"):
                        changed += 1
            conn.commit()
        finally:
            conn.close()
        if changed:
            _bump()
    return changed


# ---------------------------------------------------------------- 搜索
def _where_core(q, category, folder, show_all, fields="all", pinned=None, root=None, tool=None, project=None, hidden_only=False):
    where, params = [_VISIBLE], []
    if not show_all:
        where.append("hidden = 1" if hidden_only else "hidden = 0")
    if pinned in ("1", "0"):
        where.append("pinned = ?")
        params.append(1 if pinned == "1" else 0)
    if tool:
        where.append("root IN (SELECT root FROM sources WHERE tool=?)")
        params.append(tool)
    if project:
        where.append("root IN (SELECT root FROM source_projects WHERE project=?)")
        params.append(project)
    if category:
        where.append("category = ?")
        params.append(category)
    if root:
        where.append("root = ?")
        params.append(root)
    if folder is not None and folder != "":
        if folder == ".":
            folder = ""
        where.append("rel_dir = ?")
        params.append(folder)
    if q:
        if fields == "path":
            where.append("(contains_ci(name, ?) OR contains_ci(rel_path, ?))")
            params += [q, q]
        else:
            where.append("(contains_ci(name, ?) OR contains_ci(rel_path, ?) OR contains_ci(tags, ?)"
                         " OR contains_ci(summary, ?) OR contains_ci(content, ?))")
            params += [q, q, q, q, q]
    return (" WHERE " + " AND ".join(where)) if where else "", params


def search(query="", category=None, folder=None, sort="mtime", limit=60, offset=0, show_all=False, fields="all", pinned=None, root=None, tool=None, project=None, compact=False):
    """字面包含搜索：参数化 contains_ci，先去重（real_path 唯一）再分页。

    pinned: None=全部；"1"=只置顶；"0"=排除置顶（供置顶折叠分组与主列表分开取）。
    """
    q = (query or "").strip()
    try:
        limit = max(1, min(int(limit), 300))
    except (TypeError, ValueError):
        limit = 60
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    conn = get_conn()
    try:
        conn.execute("BEGIN")
        wsql, params = _where_core(q, category, folder, bool(show_all), fields, pinned, root, tool, project)
        if q:
            # 只对每条正文执行一次匹配。分页与计数复用当前连接上的行号。
            conn.execute("CREATE TEMP TABLE hits(id INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO hits SELECT id FROM files" + wsql, params)
            total = conn.execute("SELECT count(*) FROM hits").fetchone()[0]
        else:
            total = conn.execute("SELECT COUNT(*) FROM files" + wsql, params).fetchone()[0]
        hidden_count = 0
        if not show_all:
            w2, p2 = _where_core(q, category, folder, False, fields, pinned, root, tool, project, hidden_only=True)
            hidden_count = conn.execute("SELECT COUNT(*) FROM files" + w2, p2).fetchone()[0]
        order = {
            "mtime": "pinned DESC, mtime DESC, name ASC",
            "size": "pinned DESC, size DESC, mtime DESC",
            "name": "pinned DESC, name ASC, mtime DESC",
        }.get(sort, "pinned DESC, mtime DESC, name ASC")
        if q:
            wsql, params = " WHERE id IN (SELECT id FROM hits)", []
        columns = "id,path,name,ext,category,size,mtime,root,rel_dir,rel_path,pinned"
        if not compact:
            columns += ",real_path,source_name,source_tool,hidden,sensitive,tags,summary"
        rows = conn.execute(
            "SELECT " + columns + " FROM files" + wsql + " ORDER BY " + order + ", id LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            if not compact:
                d["folder"] = d["rel_dir"] or "根目录"
                d["tags"] = d["tags"] or "[]"
            items.append(d)
        return {
            "items": items, "total": total, "offset": offset, "limit": limit,
            "has_more": offset + len(items) < total, "hidden_count": hidden_count,
            "query": q, "revision": revision(),
        }
    finally:
        conn.close()


def list_folders(root=None):
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT root,rel_dir, COUNT(*) n FROM files WHERE hidden=0 AND " + _VISIBLE
            + (" AND root=?" if root else "")
            + " GROUP BY root,rel_dir ORDER BY n DESC,root,rel_dir", (root,) if root else ()
        ).fetchall()
        return [{"root": r["root"], "folder": r["rel_dir"] or ".", "label": r["rel_dir"] or "根目录", "count": r["n"]} for r in rows]
    finally:
        conn.close()


def stats():
    conn = get_conn()
    try:
        total, hidden, size, latest = conn.execute(
            "SELECT count(*)-coalesce(sum(hidden),0),coalesce(sum(hidden),0),"
            "coalesce(sum(CASE WHEN hidden=0 THEN size END),0),max(indexed_at) FROM files WHERE " + _VISIBLE
        ).fetchone()
        by_cat = conn.execute(
            "SELECT category, COUNT(*) n FROM files WHERE hidden=0 AND " + _VISIBLE + " GROUP BY category ORDER BY n DESC"
        ).fetchall()
        src_n = conn.execute("SELECT COUNT(*) FROM sources WHERE " + _VISIBLE).fetchone()[0]
        return {
            "total": total, "hidden": hidden, "size": size,
            "categories": [{"category": r["category"], "count": r["n"]} for r in by_cat],
            "indexed_at": latest, "sources": src_n, "revision": revision(),
        }
    finally:
        conn.close()


def get_file(path):
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM files WHERE real_path = ?", (path,)).fetchone()
        if not r:
            r = conn.execute("SELECT * FROM files WHERE real_path = ? COLLATE NOCASE", (path,)).fetchone()
        return dict(dict(r), content=_unpack_text(r["content"])) if r else None
    finally:
        conn.close()
