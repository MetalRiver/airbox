"""实时文件监听：ReadDirectoryChangesW（每来源一个线程）+ 防抖合并 + 溢出回退全量校验。"""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time

from . import config, indexer

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

FILE_LIST_DIRECTORY = 0x0001
FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_SHARE_DELETE = 1, 2, 4
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000

NOTIFY_FILTER = 0x0001 | 0x0002 | 0x0008 | 0x0010  # 文件名 | 目录名 | 大小 | 最后写入

_k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
_k32.CreateFileW.restype = ctypes.c_void_p
_k32.ReadDirectoryChangesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, wt.BOOL, wt.DWORD,
                                       ctypes.POINTER(wt.DWORD), ctypes.c_void_p, ctypes.c_void_p]
_k32.ReadDirectoryChangesW.restype = wt.BOOL
_k32.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.CancelIoEx.restype = wt.BOOL
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.restype = wt.BOOL

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def _parse_events(buf, nbytes, root, incoming=False):
    out = []
    off = 0
    while off + 12 <= nbytes:
        next_off, action, name_len = ctypes.c_uint32.from_buffer_copy(buf[off:off + 4]).value, \
            ctypes.c_uint32.from_buffer_copy(buf[off + 4:off + 8]).value, \
            ctypes.c_uint32.from_buffer_copy(buf[off + 8:off + 12]).value
        name = buf[off + 12: off + 12 + name_len].decode("utf-16-le", "ignore")
        if name and (not incoming or (action in (1,5) and os.path.basename(name)==name)):
            out.append(os.path.join(root, name.replace("/", "\\")))
        if next_off == 0:
            break
        off += next_off
    return out


class _SourceWatcher:
    def __init__(self, root, real_root, on_paths, on_overflow, on_state):
        self.root = root
        self.real_root = real_root
        self.on_paths = on_paths
        self.on_overflow = on_overflow
        self.on_state = on_state
        self._stop = threading.Event()
        self._dirty = threading.Event()
        self._pending = set()
        self._plock = threading.Lock()
        self._handle = None
        self._reader = threading.Thread(target=self._read_loop, daemon=True, name="airbox-watch-read")
        self._worker = threading.Thread(target=self._work_loop, daemon=True, name="airbox-watch-work")

    def start(self):
        self._reader.start()
        self._worker.start()

    def stop(self):
        self._stop.set()
        self._dirty.set()
        h = self._handle
        if h:
            try:
                _k32.CancelIoEx(h, None)
            except Exception:
                pass
        try:
            if h:
                _k32.CloseHandle(h)
        except Exception:
            pass
        self._handle = None

    def _read_loop(self):
        h = _k32.CreateFileW(self.real_root, FILE_LIST_DIRECTORY,
                             FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                             None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)
        if not h or h == INVALID_HANDLE_VALUE:
            self.on_state(self.root, "error", "无法监听目录（可能已离线）")
            return
        self._handle = h
        self.on_state(self.root, "ok", "")
        app_real = indexer._normcase(str(config.APP_DIR.resolve()))
        buf = ctypes.create_string_buffer(64 * 1024)
        try:
            while not self._stop.is_set():
                nbytes = wt.DWORD(0)
                ok = _k32.ReadDirectoryChangesW(h, buf, len(buf), self.root != indexer.DIRECT+"qwen", NOTIFY_FILTER,
                                                ctypes.byref(nbytes), None, None)
                if not ok or self._stop.is_set():
                    break
                if nbytes.value == 0:
                    self.on_overflow(self.root)
                    continue
                paths = _parse_events(buf.raw, nbytes.value, self.real_root, self.root == indexer.DIRECT+"qwen")
                pending = []
                for p in paths:
                    if indexer._is_under(p, app_real):
                        continue
                    pending.append(p)
                if pending:
                    with self._plock:
                        self._pending.update(pending)
                    self._dirty.set()
        finally:
            if not self._stop.is_set():
                self.on_state(self.root, "offline", "目录监听中断（离线或已被移除）")

    def _work_loop(self):
        while not self._stop.is_set():
            if not self._dirty.wait(0.5):
                continue
            self._dirty.clear()
            time.sleep(0.15)  # 防抖：合并连续的写入事件
            with self._plock:
                batch = list(self._pending)
                self._pending.clear()
            # 每批只等待一次。仍在变化的文件留到下一轮，其他文件照常入库。
            def stamp(path):
                try:
                    st = os.stat(path, follow_symlinks=False)
                    return st.st_size, st.st_mtime_ns
                except OSError:
                    return None
            before = {p: stamp(p) for p in batch}
            if self._stop.wait(0.20):
                return
            unstable = {p for p in batch if before[p] != stamp(p)}
            with self._plock:
                self._pending.update(unstable)
                batch = [p for p in batch if p not in self._pending]
                if self._pending:
                    self._dirty.set()
            if batch and not self._stop.is_set():
                try:
                    self.on_paths(self.root, batch)
                except Exception:
                    pass


class WatcherManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._watchers = {}
        self._overflow_cb = None

    def set_overflow_callback(self, cb):
        self._overflow_cb = cb

    def _state(self, root, status, msg):
        try:
            if status in ("offline", "error"):
                indexer.update_source_status(root, status, msg)
        except Exception:
            pass

    def _paths(self, root, paths):
        try:
            if root == indexer.DIRECT+"qwen":
                with self._lock:
                    watcher=self._watchers.get(root)
                if watcher:
                    for path in paths:
                        if os.path.dirname(path)==watcher.real_root and os.path.isfile(path):
                            indexer.deliver("qwen",[path])
                return
            indexer.process_paths(root, paths)
        except Exception:
            pass

    def _overflow(self, root):
        if root == indexer.DIRECT+"qwen":return
        if self._overflow_cb:
            threading.Thread(target=self._overflow_cb, daemon=True).start()

    def sync(self, sources):
        """按当前来源列表启动/停止监听（暂停、离线、移除的来源不监听）。"""
        want = {}
        for s in sources:
            if s.get("paused"):
                continue
            if os.path.isdir(s["real_root"]):
                want[s["root"]] = s
        with self._lock:
            for root in list(self._watchers.keys()):
                w = self._watchers[root]
                if root not in want or w.real_root != want[root]["real_root"] or not w._reader.is_alive():
                    self._stop_watcher(w)
                    del self._watchers[root]
            for root, s in want.items():
                if root not in self._watchers:
                    w = _SourceWatcher(root, s["real_root"], self._paths, self._overflow, self._state)
                    self._watchers[root] = w
                    w.start()

    def _stop_watcher(self, w):
        # 停止线程并确保线程退出（最多等 1 秒）
        w.stop()
        for t in (w._reader, w._worker):
            t.join(timeout=1.0)

    def stop_all(self):
        with self._lock:
            for w in list(self._watchers.values()):
                self._stop_watcher(w)
            self._watchers.clear()

    def active_roots(self):
        with self._lock:
            return list(self._watchers.keys())
