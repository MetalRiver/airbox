"""Win32 窗口控制：查找 / 唤起 / 隐藏空投箱面板窗口；全局热键线程。"""
import ctypes
import ctypes.wintypes as wt
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PANEL_TITLE = "空投箱"

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000
WM_CLOSE = 0x0010
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312

SW_HIDE = 0
SW_SHOW = 5
SW_SHOWNA = 8
SW_RESTORE = 9

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

ENUM_PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.EnumChildWindows.argtypes = [wt.HWND, ENUM_PROC, wt.LPARAM]
user32.EnumChildWindows.restype = wt.BOOL
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
kernel32.GetCurrentThreadId.restype = wt.DWORD
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]


def _all_windows():
    result = []

    def cb(hwnd, lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        result.append((hwnd, buf.value, cls.value))
        return True

    user32.EnumWindows(ENUM_PROC(cb), 0)
    return result


# One wake event per data directory, one non-secret title stamp per server.
import hashlib
import mmap
import os
import secrets
import socket
import struct
from . import config

_stamp = secrets.randbits(48) or 1
_channel = None
_wake = None
kernel32.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
kernel32.OpenEventW.restype = wt.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]


def _key():
    path = os.path.normcase(os.path.realpath(config.DATA_DIR))
    return "Local\\AirboxWake_" + hashlib.sha256(path.encode()).hexdigest()[:24]


def panel_title(stamp=None):
    # Zero-width suffix distinguishes authenticated app windows without exposing a token.
    return PANEL_TITLE + ''.join('\u200b' if ch == '0' else '\u200c'
                                 for ch in format(stamp or _stamp, '048b'))


# Session-local mailbox. The only accepted action is proposing a directory for review.
_mail = None
_MAIL_SIZE = 32768


def propose(tool, folder):
    import json
    stamp = endpoint()
    if not stamp:
        return 'offline'
    payload = json.dumps([tool, folder], ensure_ascii=False).encode()
    if len(payload) >= _MAIL_SIZE - 1:
        return 'rejected'
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.ReleaseMutex.argtypes = [wt.HANDLE]
    lock = kernel32.CreateMutexW(None, False, _key()+'_send')
    if not lock:
        return 'busy'
    try:
        if kernel32.WaitForSingleObject(lock, 3000) not in (0,128):
            return 'busy'
        try:
            with mmap.mmap(-1, _MAIL_SIZE, tagname=_key()+'_offer_'+str(stamp)) as mail:
                if mail[0] not in b'RAEDF':
                    return 'unavailable'
                mail[1:] = payload.ljust(_MAIL_SIZE-1,b'\0')
                mail[0] = ord('P')
                endpoint(wake=True)
                for _ in range(100):
                    time.sleep(.05)
                    result = {70:'delivered',65:'pending_review',69:'rejected',68:'already_added'}.get(mail[0])
                    if result:
                        return result
                return 'unconfirmed'
        finally:
            kernel32.ReleaseMutex(lock)
    finally:
        kernel32.CloseHandle(lock)


def _receive():
    import json
    from . import server
    if _mail[0] != ord('P'):
        return
    status = 'E'
    try:
        tool, path = json.loads(_mail[1:].rstrip(b'\0'))
        if isinstance(path,list):
            from . import indexer
            status = 'F' if indexer.deliver(tool,path) else 'E'
        else:
            status = server.offer_folder(tool,path)
    except Exception:
        pass
    finally:
        _mail[1:] = bytes(_MAIL_SIZE-1)
        _mail[0] = ord(status)
    return status


def start_bridge(port, callback):
    global _channel, _wake, _mail
    _mail = mmap.mmap(-1,_MAIL_SIZE,tagname=_key()+'_offer_'+str(_stamp))
    _mail[0] = ord('R')
    _channel = mmap.mmap(-1, 16, tagname=_key()+'_meta')
    _channel[:] = struct.pack('<QQ', _stamp, port)
    _wake = kernel32.CreateEventW(None, False, False, _key())
    if not _wake:
        raise ctypes.WinError()
    # Keep UI activation (which can block while Windows changes desktop)
    # independent of local receipts. Coalesce repeated open requests.
    pending = threading.Event()
    def activate():
        while True:
            pending.wait()
            pending.clear()
            try:
                callback()
            except Exception:
                continue
    threading.Thread(target=activate,daemon=True,name="airbox-activate").start()
    def listen():
        while kernel32.WaitForSingleObject(_wake, 0xffffffff) == 0:
            try:
                if _receive() not in ("F","E"):
                    pending.set()
            except Exception:
                if _mail[0] == ord("P"):
                    _mail[0] = ord("E")
    threading.Thread(target=listen, daemon=True, name="airbox-wake").start()


def endpoint(wake=False):
    handle = kernel32.OpenEventW(2, False, _key())
    if not handle:
        return None
    try:
        with mmap.mmap(-1, 16, tagname=_key()+'_meta', access=mmap.ACCESS_READ) as meta:
            stamp, port = struct.unpack('<QQ', meta[:])
        if not stamp or not 0 < port <= 65535:
            return None
        with socket.create_connection(('127.0.0.1', port), timeout=.35):
            if wake and not kernel32.SetEvent(handle):
                return None
        return stamp
    except OSError:
        return None
    finally:
        kernel32.CloseHandle(handle)


def _edge_app(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    proc = kernel32.OpenProcess(0x1000, False, pid.value)
    if not proc:
        return False
    try:
        # ProcessCommandLineInformation, available on Windows 10/11.
        query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
        query.argtypes = [wt.HANDLE, wt.ULONG, ctypes.c_void_p, wt.ULONG, ctypes.c_void_p]
        buf = ctypes.create_string_buffer(65536 + 32)
        if query(proc, 60, buf, len(buf), None) != 0:
            return False
        length = ctypes.c_ushort.from_buffer(buf).value
        offset = ctypes.sizeof(ctypes.c_void_p) * 2
        cmd = buf.raw[offset:offset+length].decode('utf-16le', 'replace').lower()
        return ('msedge.exe' in cmd and '--headless' not in cmd
                and '--app=http://127.0.0.1:' in cmd)
    finally:
        kernel32.CloseHandle(proc)


def find_panel(stamp=None):
    expected = panel_title(stamp)
    for hwnd, title, cls in _all_windows():
        if title == expected and cls.startswith("Chrome_WidgetWin") and _edge_app(hwnd):
            return hwnd
    return None


def visible(hwnd):
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = wt.HANDLE
    return bool(user32.MonitorFromWindow(hwnd, 0))


def bridge_status():
    stamp = endpoint()
    hwnd = find_panel(stamp) if stamp else None
    return dict(backend_ready=bool(stamp), window_found=bool(hwnd), visible=visible(hwnd),
                foreground=bool(hwnd and user32.GetForegroundWindow() == hwnd))


def _force_foreground(hwnd):
    # Never join another process's input queue. A frozen Edge renderer must
    # not block the tray or the global shortcut thread.
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS)
    if user32.GetForegroundWindow() != hwnd:
        user32.SetForegroundWindow(hwnd)
    return user32.GetForegroundWindow() == hwnd


_panel_icons = {}


def _apply_icons(hwnd):
    # 句柄在本进程生命周期内复用，避免每次唤起都重新分配。
    from . import config
    # Windows 11 支持原生标题栏着色，旧系统保留系统外观。
    try:
        attr = ctypes.WinDLL("dwmapi").DwmSetWindowAttribute
        attr.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        for key, value in ((35, 0xF5F7F7), (36, 0x252726)):
            color = wt.DWORD(value)
            attr(hwnd, key, ctypes.byref(color), ctypes.sizeof(color))
    except (OSError, AttributeError):
        pass
    path = str(config.APP_DIR / "web" / "airbox.ico")
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = wt.HANDLE
    user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                                         wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
    for kind, metric in ((0,49), (1,11)):
        size = user32.GetSystemMetrics(metric) or (32 if kind else 16)
        if size not in _panel_icons:
            handle = user32.LoadImageW(None, path, 1, size, size, 0x10)
            if handle:
                _panel_icons[size] = handle
        if size in _panel_icons:
            user32.SendMessageTimeoutW(hwnd, 0x80, kind, _panel_icons[size], 2, 100, None)


def show_panel():
    hwnd = find_panel()
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, SW_RESTORE)
    else:
        user32.ShowWindowAsync(hwnd, SW_SHOW)
    for _ in range(15):
        if not user32.IsIconic(hwnd) and user32.IsWindowVisible(hwnd):
            break
        time.sleep(.01)
    if not visible(hwnd) and not user32.IsIconic(hwnd):
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 60, 60, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS)
    _force_foreground(hwnd)
    _apply_icons(hwnd)
    return visible(hwnd)


def set_topmost(hwnd, topmost=True):
    if not hwnd:
        return
    insert = HWND_TOPMOST if topmost else HWND_NOTOPMOST
    user32.SetWindowPos(hwnd, insert, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)


def hide_panel():
    """收起：隐藏到托盘（不退出，不占任务栏）。"""
    hwnd = find_panel()
    if hwnd:
        user32.ShowWindowAsync(hwnd, 6)  # SW_MINIMIZE hands focus back before hiding
        user32.ShowWindowAsync(hwnd, SW_HIDE)
        for _ in range(12):
            if not user32.IsWindowVisible(hwnd):
                break
            time.sleep(.01)
        return True
    return False


minimize_panel = hide_panel


def close_panel():
    hwnd = find_panel()
    if hwnd:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def is_panel_open():
    hwnd = find_panel()
    return visible(hwnd)


def focus_panel():
    return show_panel()


# ---------------------------------------------------------------- 全局热键
KEY_MAP = {
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def parse_hotkey(combo):
    mods = 0
    vk = None
    for part in combo.lower().replace(" ", "").split("+"):
        part = part.strip("<>")
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part == "alt":
            mods |= MOD_ALT
        elif part in ("win", "super"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isascii() and part.isalnum():
            vk = ord(part.upper())
        elif part.isdigit():
            return 0, None
        else:
            vk = KEY_MAP.get(part)
    return mods | MOD_NOREPEAT, vk


class HotkeyThread:
    """独立线程注册全局热键并阻塞等待消息；冲突时报告状态并保留托盘入口。"""

    def __init__(self, combo, callback):
        self.combo = combo
        self.callback = callback
        self.status = {"ok": False, "requested": combo, "active": "", "fallback": False,
                       "text": "尚未注册"}
        self._tid = None
        self._ready = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="airbox-hotkey")
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self.status

    def _run(self):
        self._tid = kernel32.GetCurrentThreadId()
        mods, vk = parse_hotkey(self.combo)
        active_combo = None
        if vk is not None and user32.RegisterHotKey(None, 1, mods, vk):
            active_combo = self.combo
        else:
            fb_mods, fb_vk = parse_hotkey("ctrl+shift+s")
            if self.combo != "ctrl+shift+s" and user32.RegisterHotKey(None, 1, fb_mods, fb_vk):
                active_combo = "ctrl+shift+s"
                self.status = {"ok": True, "requested": self.combo, "active": active_combo,
                               "fallback": True,
                               "text": "原热键被占用，已临时使用 Ctrl+Shift+S；托盘图标始终可用"}
        if active_combo and not self.status["fallback"]:
            self.status = {"ok": True, "requested": self.combo, "active": active_combo,
                           "fallback": False, "text": "全局热键已注册"}
        elif not active_combo:
            self.status = {"ok": False, "requested": self.combo, "active": "", "fallback": False,
                           "text": "全局热键被占用，请用托盘图标打开或更换快捷键"}
        self._ready.set()
        msg = wt.MSG()
        try:
            while True:
                r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == 1:
                    try:
                        self.callback()
                    except Exception:
                        pass
                else:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if active_combo:
                user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=1.5)
        self._tid = None
