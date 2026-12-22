"""空投箱 · AI 文件中转 —— 常驻托盘 + 全局热键 + Edge 应用窗口面板 + 实时监听。"""
import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pystray
from PIL import Image

from . import config, indexer, server, watcher, windowctl

_state = {
    "stop": threading.Event(),
    "edge_proc": None,
    "hotkey": None,
    "icon": None,
    "scan_event": threading.Event(),
    "scan_flags": {"rebuild": False},
    "edge_launching": False,
    "mutex": None,
    "scan_running": threading.Lock(),
}
_watchers = watcher.WatcherManager()


def make_icon():
    with Image.open(config.APP_DIR / "web" / "airbox.ico") as img:
        return img.ico.getimage((32, 32)).convert("RGBA")


def tray_label(item=None):
    return "打开空投箱"


def find_edge():
    env = os.environ
    cands = []
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if base:
            cands.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for c in cands:
        if c.is_file():
            return str(c)
    return shutil.which("msedge") or ""


def _update_tray_title():
    icon = _state.get("icon")
    if icon is None:
        return
    try:
        icon.title = "空投箱"
        icon.update_menu()
    except Exception:
        pass


_launch_lock = threading.Lock()


def toggle_panel():
    with _launch_lock:
        hwnd = windowctl.find_panel()
        if windowctl.visible(hwnd) and windowctl.user32.GetForegroundWindow() == hwnd:
            return windowctl.hide_panel()
        return _open_panel()


def open_panel():
    with _launch_lock:
        return _open_panel()


def _open_panel():
    """唤起面板：已存在（含隐藏到托盘）则置前；否则启动 Edge 应用窗口。"""
    if windowctl.show_panel():
        return True
    if windowctl.find_panel():
        # An existing but slow window is not permission to launch duplicates.
        return False
    if _state["edge_launching"]:
        return False
    edge = find_edge()
    if not edge:
        return False
    _state["edge_launching"] = True
    try:
        cfg = config.load_config()
        port = server.PORT
        url = "http://127.0.0.1:%d/?t=%s" % (port, server.SESSION_TOKEN)
        user_data = config.DATA_DIR / "edge_profile"
        args = [
            edge,
            "--app=" + url,
            "--user-data-dir=" + str(user_data),
            "--window-size=1200,760",
            "--window-position=120,90",
            "--disable-features=TranslateUI",
            "--disk-cache-size=16777216",
            "--media-cache-size=8388608",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        dbg = os.environ.get("AIRBOX_DEBUG_PORT", "").strip()
        if dbg.isdigit():
            args += ["--remote-debugging-port=" + dbg, "--remote-allow-origins=*"]
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _state["edge_proc"] = proc

        def show_when_ready():
            try:
                for _ in range(50):
                    if _state["stop"].is_set() or windowctl.show_panel():
                        return
                    time.sleep(0.3)
            finally:
                _state["edge_launching"] = False

        threading.Thread(target=show_when_ready, daemon=True, name="airbox-edge-wait").start()
    except Exception:
        _state["edge_launching"] = False
        raise
    return True


def run_index(rebuild=False):
    if _state["scan_running"].acquire(blocking=False) is False:
        _state["scan_flags"]["rebuild"] = _state["scan_flags"]["rebuild"] or rebuild
        _state["scan_event"].set()
        return
    try:
        if rebuild:
            indexer.clear_derived()
        cfg = config.load_config()
        exclude = set(cfg.get("exclude_dirs", []))
        # 清理派生缓存目录（不存在则忽略）
        cache_dir = config.DATA_DIR / "derived"
        if rebuild and cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)
        result = indexer.index_all()
        _watchers.sync(indexer.watch_sources())
        return result
    except Exception as e:
        print("[index error]", type(e).__name__, flush=True)
    finally:
        _state["scan_running"].release()


def request_scan(rebuild=False, delay=0.03):
    if rebuild:
        _state["scan_flags"]["rebuild"] = True
    if delay > 0:
        time.sleep(delay)
    _state["scan_event"].set()


def scan_worker():
    while not _state["stop"].is_set():
        if not _state["scan_event"].wait(1.0):
            continue
        time.sleep(0.04)
        _state["scan_event"].clear()
        rebuild = _state["scan_flags"].pop("rebuild", False)
        _state["scan_flags"]["rebuild"] = False
        run_index(rebuild)


def auto_index_loop():
    last = time.time()
    while not _state["stop"].is_set():
        interval = 60
        try:
            interval = max(5, int(config.load_config().get("index_interval_sec", 60)))
        except Exception:
            pass
        if time.time() - last >= interval:
            last = time.time()
            run_index(False)
        _state["stop"].wait(1.0)


def on_sources_changed():
    try:
        _watchers.sync(indexer.watch_sources())
    except Exception:
        pass
    threading.Thread(target=request_scan, kwargs={"delay": 0.02}, daemon=True).start()


def on_config_changed(cfg):
    hk = _state.get("hotkey")
    if hk and cfg.get("hotkey") and cfg["hotkey"] != hk.combo:
        hk.stop()
        new_hk = windowctl.HotkeyThread(cfg["hotkey"], toggle_panel)
        new_hk.start()
        _state["hotkey"] = new_hk
        _update_tray_title()


def on_reindex(rebuild=False):
    threading.Thread(target=request_scan, kwargs={"rebuild": bool(rebuild), "delay": 0.01}, daemon=True).start()


def build_tray():
    icon = _state.get("icon")

    def on_exit(icon_, item):
        _state["stop"].set()
        try:
            if _state.get("hotkey"):
                _state["hotkey"].stop()
        except Exception:
            pass
        try:
            _watchers.stop_all()
        except Exception:
            pass
        try:
            windowctl.close_panel()
        except Exception:
            pass
        try:
            icon_.stop()
        except Exception:
            pass
        os._exit(0)

    menu = pystray.Menu(
        pystray.MenuItem(tray_label, lambda icon_, item: open_panel(), default=True),
        pystray.MenuItem("收起到托盘", lambda icon_, item: windowctl.hide_panel()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("重新索引", lambda icon_, item: on_reindex(False)),
        pystray.MenuItem("清空并重建索引", lambda icon_, item: on_reindex(True)),
        pystray.MenuItem("打开数据目录", lambda icon_, item: subprocess.Popen(["explorer", str(config.DATA_DIR)])),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", on_exit),
    )
    return pystray.Icon("AirboxLocal", make_icon(), "空投箱", menu)


def _mutex_name():
    key = hashlib.sha1(indexer._normcase(str(config.DATA_DIR)).encode("utf-8")).hexdigest()[:16]
    return "Local\\Airbox_Single_" + key


def acquire_single_instance():
    """同一数据目录只允许一个实例；重复启动则唤起已有面板。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    ctypes.set_last_error(0)
    mutex = kernel32.CreateMutexW(None, False, _mutex_name())
    err = ctypes.get_last_error()
    if not mutex:
        return True
    if err == 183:  # ERROR_ALREADY_EXISTS
        windowctl.endpoint(wake=True)
        return False
    _state["mutex"] = mutex  # 保持句柄存活
    return True


def main():
    if not acquire_single_instance():
        return
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    indexer.init_db()
    indexer.migrate_legacy_roots()
    cfg = config.load_config()

    http_server, port = server.start_server(int(os.environ.get("AIRBOX_PORT", "0") or 0))
    server.set_hook("sources_changed", on_sources_changed)
    server.set_hook("reindex", on_reindex)
    server.set_hook("hide", lambda: windowctl.hide_panel())
    server.set_hook("config_changed", on_config_changed)
    server.set_hook("hotkey_status", lambda: (_state["hotkey"].status if _state.get("hotkey") else
                                              {"ok": False, "text": "未注册"}))
    _watchers.set_overflow_callback(lambda: run_index(False))

    icon = build_tray()
    _state["icon"] = icon
    threading.Thread(target=icon.run, daemon=True, name="airbox-tray").start()
    threading.Thread(target=scan_worker, daemon=True, name="airbox-scan").start()
    threading.Thread(target=auto_index_loop, daemon=True, name="airbox-auto").start()

    hk = windowctl.HotkeyThread(cfg.get("hotkey", "ctrl+shift+space"), toggle_panel)
    hk.start()
    _state["hotkey"] = hk
    _update_tray_title()

    # 启动时先同步监听，再做首轮索引
    _watchers.sync(indexer.watch_sources())
    if cfg.get("auto_index_on_start", True):
        request_scan(delay=0.05)
    windowctl.start_bridge(port, open_panel)
    review = not cfg.get("source_reviewed") and any(
        s["tool"] in indexer.PENDING_TOOLS for s in indexer.list_sources(True))
    if review or not cfg.get("tray_only") or not cfg.get("setup_done"):
        open_panel()

    try:
        while not _state["stop"].wait(1.0):
            pass
    except KeyboardInterrupt:
        _state["stop"].set()
    finally:
        try:
            hk.stop()
        except Exception:
            pass
        try:
            _watchers.stop_all()
        except Exception:
            pass
        try:
            http_server.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()
