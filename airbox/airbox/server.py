"""本地 HTTP 服务：只监听 127.0.0.1；Host / Origin / 会话校验；路径授权校验；文件预览与操作。"""
import json
import mimetypes
import os
import secrets
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config, discover, dragdrop, indexer

WEB_DIR = config.APP_DIR / "web"
_thumbnail_slot = threading.Semaphore(1)
SESSION_TOKEN = secrets.token_urlsafe(24)
PORT = 0
_HOOKS = {}

SEC_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
PAGE_CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
            "frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'")
RAW_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

STATIC_FILES = {
    "/favicon.ico": ("airbox.ico", "image/x-icon"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}

HTML_EXTS = {".html", ".htm", ".xhtml", ".shtml", ".mht", ".mhtml"}


_offers = {}
_offer_version = 0
_offer_lock = threading.Lock()


def offer_folder(tool, path):
    global _offer_version
    item = discover.skill_candidate(tool, path)
    if not item:
        return 'E'
    key = indexer._normcase(item["path"])
    if any(indexer._normcase(s["real_root"]) == key for s in indexer.list_sources()):
        return 'D'
    with _offer_lock:
        if key in _offers and _offers[key]["tool"] != tool:
            return 'E'
        if len(_offers) >= 32 and key not in _offers:
            return 'E'
        _offers[key] = dict(item, assisted=True)
        _offer_version += 1
    indexer._bump()
    return 'A'


def set_hook(name, fn):
    _HOOKS[name] = fn


def _hook(name, *args):
    fn = _HOOKS.get(name)
    if fn:
        try:
            return fn(*args)
        except Exception:
            return None
    return None


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def resolve_authorized(raw_path, must_be_file=True, sources=None):
    """校验路径属于当前已关联来源，并解析链接 / Junction 后的最终真实路径。"""
    if not raw_path or "\x00" in raw_path:
        raise ApiError(400, "缺少路径")
    p = raw_path.strip().strip('"')
    if not p or not os.path.isabs(p):
        raise ApiError(400, "需要绝对路径")
    real = os.path.realpath(p)
    if sources is None:
        sources = indexer.list_sources()
    owner = None
    for s in sources:
        if indexer._is_under(real, s["real_root"]):
            if owner is None or len(s["real_root"]) > len(owner["real_root"]):
                owner = s
    if owner is None:
        # Delivery grants access only to this exact file, never its siblings.
        rec = indexer.get_file(real)
        if rec and rec["root"].startswith(indexer.DIRECT) and os.path.isfile(real):
            owner = next((s for s in sources if s["root"] == rec["root"]),None)
        if owner is None:
            raise ApiError(403, "路径不在已关联的目录内")
    rel = indexer._rel_of(real, owner["real_root"])
    if rel is None:
        raise ApiError(403, "路径不在已关联的目录内")
    cfg = config.load_config()
    exclude = set(cfg.get("exclude_dirs", []))
    parts = [x for x in rel.split("/") if x]
    if any(part in exclude for part in parts) or any(part.startswith(".") for part in parts[:-1]):
        raise ApiError(403, "路径位于排除目录内")
    if indexer._is_under(real, str(config.APP_DIR.resolve())):
        raise ApiError(403, "拒绝访问空投箱自身目录")
    if must_be_file and not os.path.isfile(real):
        raise ApiError(404, "文件不存在或已被移动")
    return real, owner


def file_version(real):
    try:
        st = os.stat(real)
    except OSError:
        raise ApiError(409, "文件已不可用，请刷新后重试")
    return [str(st.st_dev), str(st.st_ino), str(st.st_mtime_ns), st.st_size]


def transfer_paths(body):
    values = body.get("paths", [body.get("path")])
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise ApiError(400, "每次可中转 1 到 100 个文件")
    sources = indexer.list_sources()
    versions = body.get("versions")
    if versions is not None and (not isinstance(versions, list) or len(versions) != len(values)):
        raise ApiError(400, "请重新加入中转文件")
    paths = {}
    for n, value in enumerate(values, 1):
        if not isinstance(value, str):
            raise ApiError(400, "文件引用无效")
        try:
            real, _ = resolve_authorized(value, sources=sources)
        except ApiError as exc:
            err = ApiError(exc.status, "第 %d 项不可用，请检查来源或移除该项后重试" % n)
            err.item = n-1
            raise err
        if versions is not None and file_version(real) != versions[n-1]:
            err = ApiError(409, "第 %d 项已变化，整批未交付。请移除标记项，核对后重新加入" % n)
            err.item = n-1
            raise err
        paths.setdefault(os.path.normcase(real), real)
    return list(paths.values())


def _parse_cookie(header):
    out = {}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AirboxLocal"
    sys_version = ""

    # ------------------------------------------------------------ 响应工具
    def _common_headers(self):
        for k, v in SEC_HEADERS.items():
            self.send_header(k, v)
        self.send_header("Cache-Control", "no-store")

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _bytes(self, data, mime, csp=None, extra=None):
        self.send_response(200)
        self._common_headers()
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if csp:
            self.send_header("Content-Security-Policy", csp)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            raise ApiError(400, "非法请求体")
        if length <= 0:
            return {}
        if length > 1024 * 1024:
            raise ApiError(413, "请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ApiError(400, "请求体不是合法 JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是对象")
        return data

    # ------------------------------------------------------------ 校验
    def _host_ok(self):
        host = (self.headers.get("Host") or "").strip().lower()
        return host in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT)

    def _allowed_origin(self, origin):
        return origin.rstrip("/") in ("http://127.0.0.1:%d" % PORT, "http://localhost:%d" % PORT)

    def _session_token(self):
        tok = self.headers.get("X-Airbox-Session") or ""
        if not tok:
            tok = _parse_cookie(self.headers.get("Cookie")).get("airbox_sid", "")
        return tok

    def _require_api(self, post=False):
        if not self._host_ok():
            raise ApiError(403, "Host 校验失败")
        origin = self.headers.get("Origin")
        if origin and not self._allowed_origin(origin):
            raise ApiError(403, "来源校验失败")
        if post:
            if (self.headers.get("X-Airbox-Session") or "") != SESSION_TOKEN:
                raise ApiError(403, "会话校验失败")
            sfs = (self.headers.get("Sec-Fetch-Site") or "").lower()
            if sfs and sfs not in ("same-origin", "none"):
                raise ApiError(403, "跨站请求被拒绝")
        if self._session_token() != SESSION_TOKEN:
            raise ApiError(401, "未授权：请通过托盘或全局热键打开空投箱")

    # ------------------------------------------------------------ GET
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if not self._host_ok():
                raise ApiError(403, "Host 校验失败")
            if path in STATIC_FILES:
                return self._serve_static(path, qs)
            if path.startswith("/api/"):
                self._require_api(post=False)
                return self._api_get(path, qs)
            raise ApiError(404, "未找到")
        except ApiError as e:
            return self._json({"ok": False, "error": e.message}, status=e.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                return self._json({"ok": False, "error": "服务内部错误: %s" % str(e)[:200]}, status=500)
            except Exception:
                pass

    def _serve_static(self, path, qs):
        name, mime = STATIC_FILES[path]
        target = WEB_DIR / name
        if not target.is_file():
            raise ApiError(404, "缺少前端文件")
        extra = {}
        csp = PAGE_CSP if name.endswith(".html") else None
        tok = qs.get("t", [""])[0]
        if name.endswith(".html") and tok and secrets.compare_digest(tok, SESSION_TOKEN):
            extra["Set-Cookie"] = "airbox_sid=%s; Path=/; HttpOnly; SameSite=Strict" % SESSION_TOKEN
        body = target.read_bytes()
        if name.endswith(".html") and (extra or self._session_token() == SESSION_TOKEN):
            from . import windowctl
            body = body.replace(windowctl.PANEL_TITLE.encode(), windowctl.panel_title().encode(), 1)
        return self._bytes(body, mime, csp=csp, extra=extra)

    def _api_get(self, path, qs):
        if path == "/api/ping":
            return self._json({"ok": True, "app": "空投箱"})
        if path == "/api/state":
            cfg = config.load_config()
            sources = indexer.list_sources(include_pending=True)
            pending = [s for s in sources if s["tool"] in indexer.PENDING_TOOLS]
            return self._json({
                "ok": True,
                "config": {
                    "hotkey": cfg.get("hotkey", "ctrl+shift+space"),
                    "index_interval_sec": cfg.get("index_interval_sec", 60),
                    "setup_done": bool(cfg.get("setup_done", False)),
                    "tray_only": bool(cfg.get("tray_only", False)),
                    "db_size": config.DB_PATH.stat().st_size,
                },
                "sources": [s for s in sources if s["tool"] not in indexer.PENDING_TOOLS],
                "pending": pending,
                "review": bool(pending and not cfg.get("source_reviewed")),
                "pins": indexer.list_pins(),
                "revision": indexer.revision(),
                "offers": _offer_version,
                "hotkey_status": _hook("hotkey_status") or {"ok": True, "text": "已注册"},
                "limits": {"max_limit": 300, "default_limit": 60},
            })
        if path == "/api/search":
            q = qs.get("q", [""])[0]
            category = qs.get("category", [""])[0] or None
            folder = qs.get("folder", [None])[0]
            sort = qs.get("sort", ["mtime"])[0]
            show_all = qs.get("show_all", ["0"])[0] in ("1", "true", "yes")
            try:
                limit = int(qs.get("limit", ["60"])[0])
                offset = int(qs.get("offset", ["0"])[0])
            except ValueError:
                raise ApiError(400, "分页参数非法")
            fields = qs.get("fields", ["all"])[0] or "all"
            if fields not in ("all", "path"):
                raise ApiError(400, "fields 参数非法")
            pinned = qs.get("pinned", [""])[0]
            if pinned not in ("", "0", "1"):
                raise ApiError(400, "pinned 参数非法")
            res = indexer.search(q, category, folder, sort, limit, offset, show_all, fields,
                                 pinned=(pinned or None), root=qs.get("root", [None])[0],
                                 tool=qs.get("tool", [None])[0], project=qs.get("project", [None])[0],
                                 compact=qs.get("compact", [""])[0] == "1")
            return self._json(res)
        if path == "/api/folders":
            return self._json({"ok": True, "items": indexer.list_folders(qs.get("root", [None])[0])})
        if path == "/api/stats":
            return self._json(indexer.stats())
        if path == "/api/revision":
            return self._json({"revision": indexer.revision()})
        if path == "/api/wait":
            try:
                rev = int(qs.get("rev", ["-1"])[0])
                timeout = float(qs.get("timeout", ["15"])[0])
            except ValueError:
                raise ApiError(400, "参数非法")
            timeout = max(0.2, min(timeout, 20.0))
            r = indexer.revision() if str(_offer_version) != qs.get("offers",[str(_offer_version)])[0] else indexer.wait_revision(rev, timeout)
            return self._json({"revision": r, "offers": _offer_version})
        if path == "/api/offers":
            with _offer_lock:
                batch = list(_offers.values())
                version = _offer_version
            return self._json({"items":batch, "version":version})
        if path == "/api/recent-folders":
            return self._json({"ok": True, "items": discover.recent_folders()})
        if path == "/api/candidates":
            roots = [s["root"] for s in indexer.list_sources()]
            items = discover.detect_candidates(roots)
            with _offer_lock:
                live = {indexer._normcase(s["real_root"]) for s in indexer.list_sources()}
                offers = {k:v for k,v in _offers.items() if k not in live}
            items = list(offers.values()) + [c for c in items if indexer._normcase(c["path"]) not in offers]
            return self._json({"ok": True, "items": items, "tools": discover.detect_tools(items)})
        if path == "/api/preview":
            raw = qs.get("path", [""])[0]
            return self._json(self._preview(raw))
        if path == "/api/thumbnail":
            real, _ = resolve_authorized(qs.get("path", [""])[0])
            if indexer.is_sensitive_name(os.path.basename(real)):
                raise ApiError(403, "此文件不可预览")
            import io
            from PIL import Image, ImageOps
            with _thumbnail_slot:
                try:
                    with Image.open(real, formats=["JPEG", "PNG", "WEBP", "BMP"]) as im:
                        if im.width * im.height > 24000000:
                            raise ApiError(413, "图片过大")
                        side = {"tile": 360, "icon": 96}.get(qs.get("size", [""])[0], 1280)
                        im.thumbnail((side, side))
                        buf = io.BytesIO()
                        ImageOps.exif_transpose(im).save(buf, "PNG")
                except (OSError, ValueError, Image.DecompressionBombError):
                    raise ApiError(400, "无法生成预览")
            return self._bytes(buf.getvalue(), "image/png", csp=RAW_CSP)
        if path == "/api/raw":
            raw = qs.get("path", [""])[0]
            return self._serve_raw(raw)
        raise ApiError(404, "未找到接口")

    # ------------------------------------------------------------ POST
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if not path.startswith("/api/"):
                raise ApiError(404, "未找到")
            self._require_api(post=True)
            ctype = (self.headers.get("Content-Type") or "").lower()
            if not ctype.startswith("application/json"):
                raise ApiError(415, "需要 application/json")
            body = self._body()
            return self._api_post(path, body)
        except ApiError as e:
            return self._json({"ok": False, "error": e.message, "item": getattr(e, "item", None)}, status=e.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                return self._json({"ok": False, "error": "服务内部错误: %s" % str(e)[:200]}, status=500)
            except Exception:
                pass

    def _api_post(self, path, body):
        if path == "/api/offers/dismiss":
            with _offer_lock:
                for root in body.get("paths",[])[:32]:
                    if isinstance(root,str):
                        _offers.pop(indexer._normcase(root),None)
            return self._json({"ok": True})
        if path == "/api/collect":
            real, _ = resolve_authorized(str(body.get("path") or ""))
            version = file_version(real)
            if version[3] != body.get("size") or abs(int(version[2])/1e9 - (body.get("mtime") or 0)) > 0.000001:
                raise ApiError(409, "文件刚刚更新，请等待列表刷新再加入")
            return self._json({"ok": True, "version": version})
        if path == "/api/sources/classify":
            root = str(body.get("root") or "")
            tool = str(body.get("tool") or "").strip()
            project = str(body.get("project") or "").strip()
            if root.startswith(indexer.DIRECT):
                raise ApiError(400,"直收工具归属不可更改")
            if tool in indexer.PENDING_TOOLS or not tool or len(tool) > 30 or len(project) > 60:
                raise ApiError(400, "请检查工具名和项目名")
            if not indexer.classify_source(root, tool, project):
                raise ApiError(404, "来源已移除")
            _hook("sources_changed")
            return self._json({"ok": True})

        if path == "/api/sources/add":
            root = str(body.get("path") or "")
            name = str(body.get("name") or "").strip()[:80]
            tool = str(body.get("tool") or "custom")[:30]
            basis = str(body.get("basis") or "手动添加")[:200]
            if indexer._is_under(indexer.norm_dir(root), str(config.APP_DIR.resolve())) or \
                    indexer._normcase(indexer.norm_dir(root)) == indexer._app_real():
                raise ApiError(400, "不能把空投箱自身目录设为来源")
            if tool in indexer.PENDING_TOOLS:
                raise ApiError(400, "请选择归属工具")
            res = indexer.add_source(root, name=name, tool=tool, basis=basis)
            old = res.get("source", {})
            if res.get("duplicate") and old.get("tool") in indexer.PENDING_TOOLS:
                project = next((s["project"] for s in indexer.list_sources(True) if s["root"] == old["root"]), "")
                indexer.classify_source(old["root"], tool, project)
                res = {"ok": True, "duplicate": False}
            if not res.get("ok"):
                raise ApiError(400, res.get("error", "添加失败"))
            with _offer_lock:
                _offers.pop(indexer._normcase(root), None)
            _hook("sources_changed")
            return self._json(res)

        if path == "/api/sources/remove":
            root = str(body.get("root") or "")
            res = indexer.remove_source(root)
            if not res.get("ok"):
                raise ApiError(404, res.get("error", "移除失败"))
            _hook("sources_changed")
            return self._json(res)

        if path == "/api/sources/pause":
            root = str(body.get("root") or "")
            paused = bool(body.get("paused", True))
            res = indexer.set_source_paused(root, paused)
            if not res.get("ok"):
                raise ApiError(404, res.get("error", "操作失败"))
            _hook("sources_changed")
            return self._json(res)

        if path == "/api/pins/add":
            res = indexer.add_pin(str(body.get("path") or ""))
            if not res.get("ok"):
                raise ApiError(400, res.get("error", "添加失败"))
            return self._json(res)

        if path == "/api/pins/remove":
            res = indexer.remove_pin(str(body.get("path") or ""))
            return self._json(res)

        if path == "/api/config":
            return self._save_config(body)

        if path == "/api/compact":
            try:
                return self._json({"ok": True, "bytes": indexer.compact_index()})
            except Exception:
                raise ApiError(503, "整理未完成，请检查剩余空间或稍后重试")
        if path == "/api/reindex":
            rebuild = bool(body.get("rebuild", False))
            _hook("reindex", rebuild)
            return self._json({"ok": True, "queued": True})

        if path == "/api/open":
            real, _ = resolve_authorized(str(body.get("path") or ""))
            ext = os.path.splitext(real)[1].lower()
            if indexer.is_risky_ext(ext):
                self._locate(real)
                return self._json({"ok": True, "action": "located",
                                   "message": "脚本 / 可执行文件 / 快捷方式默认只定位，未直接运行"})
            try:
                os.startfile(real)  # noqa: S606
            except OSError as e:
                raise ApiError(400, "打开失败：%s" % str(e)[:120])
            return self._json({"ok": True, "action": "opened", "message": "已用系统默认程序打开"})

        if path == "/api/locate":
            real, _ = resolve_authorized(str(body.get("path") or ""))
            self._locate(real)
            return self._json({"ok": True, "message": "已在资源管理器中定位"})

        if path == "/api/copy_file":
            res = dragdrop.set_file_clipboard(transfer_paths(body))
            if not res.get("ok"):
                raise ApiError(400, res.get("error", "复制失败"))
            return self._json({"ok": True, "message": "已复制文件，可在资源管理器粘贴"})

        if path == "/api/drag_start":
            res = dragdrop.drag_file(transfer_paths(body), moved=body.get("moved") is True)
            if res.get("error"):
                raise ApiError(400, res["error"])
            return self._json(dict(res, ok=True))

        if path == "/api/pick_folder":
            p = self._pick_folder()
            return self._json({"ok": True, "path": p} if p else {"ok": False, "cancelled": True})

        if path == "/api/hide":
            _hook("hide")
            return self._json({"ok": True})

        raise ApiError(404, "未找到接口")

    def _save_config(self, body):
        cfg = config.load_config()
        changed = False
        if body.get("source_reviewed") is True:
            cfg["source_reviewed"] = True
            changed = True
        if "tray_only" in body:
            cfg["tray_only"] = bool(body["tray_only"])
            changed = True
        if "setup_done" in body:
            cfg["setup_done"] = bool(body["setup_done"])
            changed = True
        if "hotkey" in body:
            hk = str(body["hotkey"]).strip().lower()
            if not _valid_hotkey(hk):
                raise ApiError(400, "快捷键格式无效，例如 ctrl+shift+space")
            cfg["hotkey"] = hk
            changed = True
        if "index_interval_sec" in body:
            try:
                iv = int(body["index_interval_sec"])
            except (TypeError, ValueError):
                raise ApiError(400, "间隔必须是整数")
            if iv < 5 or iv > 3600:
                raise ApiError(400, "间隔需在 5–3600 秒之间")
            cfg["index_interval_sec"] = iv
            changed = True
        if changed:
            config.save_config(cfg)
            _hook("config_changed", cfg)
        return self._json({"ok": True, "config": {
            "hotkey": cfg.get("hotkey"), "index_interval_sec": cfg.get("index_interval_sec"),
            "setup_done": cfg.get("setup_done"), "tray_only": bool(cfg.get("tray_only", False)),
            "db_size": config.DB_PATH.stat().st_size,
        }, "hotkey_status": _hook("hotkey_status") or {}})

    def _locate(self, real):
        try:
            subprocess.Popen(["explorer", "/select,", real])
        except OSError as e:
            raise ApiError(400, "无法打开资源管理器：%s" % str(e)[:120])

    def _pick_folder(self):
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.wm_attributes("-topmost", True)
            except Exception:
                pass
            folder = filedialog.askdirectory(title="选择要关联的文件夹")
            root.destroy()
            return folder or ""
        except Exception as e:
            raise ApiError(500, "无法打开文件夹选择框：%s" % str(e)[:120])

    # ------------------------------------------------------------ 预览与原始文件
    def _file_meta(self, real):
        st = os.stat(real)
        rec = indexer.get_file(real) or {}
        ext = os.path.splitext(real)[1].lower()
        return {
            "name": os.path.basename(real), "ext": ext, "size": st.st_size, "mtime": st.st_mtime,
            "category": rec.get("category") or "other",
            "source_name": rec.get("source_name") or "", "rel_dir": rec.get("rel_dir") or "",
            "tags": rec.get("tags") or "[]", "summary": rec.get("summary") or "",
        }

    def _preview(self, raw):
        real, _ = resolve_authorized(raw)
        cfg = config.load_config()
        meta = self._file_meta(real)
        ext = meta["ext"]
        sensitive = indexer.is_sensitive_name(meta["name"])
        risky = indexer.is_risky_ext(ext)
        result = {
            "ok": True, "path": real, "html": False, "sensitive": sensitive, "risky": risky,
            "type": "binary", "content": "",
        }
        result.update(meta)
        if sensitive:
            result["type"] = "blocked"
            result["message"] = "凭据类文件：为保护隐私，不读取也不展示正文"
            return result
        cat = meta["category"]
        text_exts = set(e.lower() for e in cfg.get("text_exts", [])) | {".md", ".markdown", ".rst", ".txt"}
        if ext in text_exts or ext in {".html", ".htm"}:
            cap = int(cfg.get("preview_max_chars", 20000))
            try:
                with open(real, "r", encoding="utf-8", errors="ignore") as fh:
                    text = fh.read(cap + 1)
                    result["content"] = text[:cap]
                    result["truncated"] = len(text) > cap
            except OSError as e:
                result["content"] = "[读取失败] %s" % e
            result["type"] = "text"
            result["html"] = ext in HTML_EXTS
        elif cat == "image":
            result["type"] = "image"
            if ext in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
                from PIL import Image
                try:
                    with Image.open(real, formats=["JPEG", "PNG", "WEBP", "BMP"]) as im:
                        result["dimensions"] = [im.width, im.height]
                        result["thumbnail"] = max(im.size) > 1280
                except (OSError, ValueError, Image.DecompressionBombError):
                    result.update(type="blocked", message="图片过大或格式异常，请用本机应用打开")
        elif ext == ".pdf":
            result["type"] = "pdf"
        elif cat == "media":
            result["type"] = "media"
        return result

    def _serve_raw(self, raw):
        real, _ = resolve_authorized(raw)
        name = os.path.basename(real)
        ext = os.path.splitext(name)[1].lower()
        try:
            size = os.path.getsize(real)
            fh = open(real, "rb")
        except OSError:
            raise ApiError(404, "文件不存在")
        with fh:
            if ext in HTML_EXTS:
                mime, inline = "text/plain; charset=utf-8", True
            elif ext == ".svg":
                mime, inline = "image/svg+xml", True
            elif ext == ".pdf":
                mime, inline = "application/pdf", True
            else:
                guess = mimetypes.guess_type(name)[0] or "application/octet-stream"
                if guess.startswith("text/"):
                    mime, inline = "text/plain; charset=utf-8", True
                elif guess.startswith("image/") or guess.startswith("video/") or guess.startswith("audio/"):
                    mime, inline = guess, True
                else:
                    mime, inline = "application/octet-stream", False
            start, end = 0, size - 1
            status = 200
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                try:
                    rng = range_hdr[6:].split(",")[0].strip()
                    a, b = rng.split("-", 1)
                    if a == "":
                        start = max(0, size - int(b))
                        end = size - 1
                    else:
                        start = int(a)
                        end = min(size - 1, int(b)) if b else size - 1
                    if start > end or start < 0:
                        raise ValueError
                    status = 206
                except ValueError:
                    status = 200
                    start, end = 0, size - 1
            length = max(0, end - start + 1)
            quoted = urllib.parse.quote(name)
            disp = "inline" if inline else "attachment"
            self.send_response(status)
            self._common_headers()
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Disposition", "%s; filename*=UTF-8''%s" % (disp, quoted))
            self.send_header("Content-Security-Policy", RAW_CSP)
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            try:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def do_OPTIONS(self):
        self.send_response(405)
        self.send_header("Allow", "GET, POST")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def _valid_hotkey(hk):
    parts = [p.strip() for p in hk.split("+") if p.strip()]
    if not parts:
        return False
    mods = {"ctrl", "control", "shift", "alt", "win"}
    if len(parts)<2 or not all(p in mods for p in parts[:-1]) or len(set(parts)) != len(parts):
        return False
    key = parts[-1]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return True
    return key in {"space", "enter", "tab", "esc", "f1", "f2", "f3", "f4", "f5", "f6", "f7",
                   "f8", "f9", "f10", "f11", "f12"}


def start_server(port=0):
    """启动本地服务，返回 (server, port)。"""
    global PORT
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.allow_reuse_address = True
    env_port = os.environ.get("AIRBOX_PORT", "").strip()
    if env_port.isdigit():
        port = int(env_port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True, name="airbox-http").start()
    return srv, PORT
