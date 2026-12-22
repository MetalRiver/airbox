"""原生文件能力：Windows 文件剪贴板（CF_HDROP）与真实 OLE 拖拽桥接。

- set_file_clipboard(paths): 写入 CF_HDROP + Preferred DropEffect=COPY，资源管理器可直接粘贴（复制）。
- drag_file(path): 等鼠标按住并移动超过阈值后，从当前 Python 线程启动 DoDragDrop(CF_HDROP, COPY)，
  把真实文件交给系统拖放目标。只允许复制，原件不会被移动；未达到阈值则返回 dragged=False（视为普通点击）。
"""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import threading
import time
import uuid

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)

CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
DROPEFFECT_COPY = 0x1
DROPEFFECT_MOVE = 0x2
S_OK = 0
E_NOTIMPL = -2147467263          # 0x80004001
E_NOINTERFACE = -2147467262      # 0x80004002
DV_E_FORMATETC = -2147221340     # 0x80040064
OLE_E_ADVISENOTSUPPORTED = -2147221501  # 0x80040003
DRAGDROP_S_DROP = 0x00040100
DRAGDROP_S_CANCEL = 0x00040101
DRAGDROP_S_USEDEFAULTCURSORS = 0x00040102
TYMED_HGLOBAL = 1
DVASPECT_CONTENT = 1
ADVFDATA_GET = 1
MK_LBUTTON = 0x0001
VK_LBUTTON = 0x01

k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
k32.GlobalUnlock.restype = wt.BOOL
k32.GlobalFree.argtypes = [ctypes.c_void_p]
k32.GlobalFree.restype = ctypes.c_void_p
u32.OpenClipboard.argtypes = [ctypes.c_void_p]
u32.OpenClipboard.restype = wt.BOOL
u32.EmptyClipboard.restype = wt.BOOL
u32.CloseClipboard.restype = wt.BOOL
u32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
u32.SetClipboardData.restype = ctypes.c_void_p
u32.GetClipboardData.argtypes = [wt.UINT]
u32.GetClipboardData.restype = ctypes.c_void_p
u32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
u32.RegisterClipboardFormatW.restype = wt.UINT
u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
u32.GetAsyncKeyState.restype = ctypes.c_short

CF_DROPEFFECT = u32.RegisterClipboardFormatW("Preferred DropEffect")

_DBG_PATH = os.environ.get("AIRBOX_DRAG_DEBUG", "")


def _dbg(msg):
    if _DBG_PATH:
        try:
            with open(_DBG_PATH, "a", encoding="utf-8") as fh:
                fh.write("%.3f %s\n" % (time.time() % 1000, msg))
        except OSError:
            pass



def _hglobal(data: bytes):
    h = k32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(data))
    if not h:
        raise MemoryError("GlobalAlloc failed")
    ptr = k32.GlobalLock(h)
    if not ptr:
        k32.GlobalFree(h)
        raise MemoryError("GlobalLock failed")
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(h)
    return h


def _build_hdrop(paths):
    # DROPFILES: DWORD pFiles; POINT pt; BOOL fNC; BOOL fWide  => 20 bytes
    payload = ("\0".join(paths) + "\0\0").encode("utf-16-le")
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + payload


def _open_clipboard_retry(tries=20, delay=0.03):
    for _ in range(tries):
        if u32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def set_file_clipboard(paths):
    """把若干文件的真实路径写入系统剪贴板（CF_HDROP，效果=复制）。"""
    paths = [os.path.abspath(p) for p in (paths or [])]
    if not paths or not all(os.path.isfile(p) for p in paths):
        return {"ok": False, "error": "文件不存在，无法复制"}
    if not _open_clipboard_retry():
        return {"ok": False, "error": "剪贴板被其他程序占用，请重试"}
    try:
        u32.EmptyClipboard()
        hdrop = _hglobal(_build_hdrop(paths))
        if not u32.SetClipboardData(CF_HDROP, hdrop):
            k32.GlobalFree(hdrop)
            return {"ok": False, "error": "写入文件剪贴板失败"}
        heffect = _hglobal(struct.pack("<I", DROPEFFECT_COPY))
        if not u32.SetClipboardData(CF_DROPEFFECT, heffect):
            k32.GlobalFree(heffect)
        return {"ok": True, "count": len(paths)}
    finally:
        u32.CloseClipboard()


def read_file_clipboard():
    """调试/测试用：读取剪贴板里的 CF_HDROP 路径列表。"""
    if not u32.OpenClipboard(None):
        return None
    try:
        h = u32.GetClipboardData(CF_HDROP)
        if not h:
            return []
        shell32 = ctypes.WinDLL("shell32")
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wt.UINT, wt.LPWSTR, wt.UINT]
        shell32.DragQueryFileW.restype = wt.UINT
        count = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        out = []
        for i in range(count):
            n = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(n + 1)
            shell32.DragQueryFileW(h, i, buf, n + 1)
            out.append(buf.value)
        return out
    finally:
        u32.CloseClipboard()


# ====================================================================== OLE 拖拽
class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    # GUID 在内存中的前三个字段是小端，必须用 bytes_le 生成
    raw = uuid.UUID(text).bytes_le
    g = GUID()
    ctypes.memmove(ctypes.byref(g), raw, 16)
    return g, raw


GUID_IUnknown, B_IUnknown = _guid("00000000-0000-0000-C000-000000000046")
GUID_IDataObject, B_IDataObject = _guid("0000010E-0000-0000-C000-000000000046")
GUID_IDropSource, B_IDropSource = _guid("00000121-0000-0000-C000-000000000046")
GUID_IEnumFORMATETC, B_IEnumFORMATETC = _guid("00000103-0000-0000-C000-000000000046")


class FORMATETC(ctypes.Structure):
    _fields_ = [("cfFormat", ctypes.c_uint16), ("ptd", ctypes.c_void_p),
                ("dwAspect", ctypes.c_uint32), ("lindex", ctypes.c_int32),
                ("tymed", ctypes.c_uint32)]


class STGMEDIUM(ctypes.Structure):
    _fields_ = [("tymed", ctypes.c_uint32), ("hGlobal", ctypes.c_void_p),
                ("pUnkForRelease", ctypes.c_void_p)]


class _ComObj(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.c_void_p)]


HRESULT = ctypes.c_int32
ULONG = ctypes.c_uint32
P = ctypes.c_void_p
REGISTRY = {}
_REG_LOCK = threading.Lock()


def _reg(obj):
    with _REG_LOCK:
        REGISTRY[obj._addr] = obj


def _unreg(obj):
    with _REG_LOCK:
        REGISTRY.pop(obj._addr, None)


def _mk_vtable(funcs):
    arr = (ctypes.c_void_p * len(funcs))(*[ctypes.cast(f, ctypes.c_void_p) for f in funcs])
    return arr


class _Unknown:
    """极简 COM 对象基类（引用计数 + vtable）。"""

    def __init__(self, iid_bytes_list):
        self._ref = 1
        self._iids = iid_bytes_list
        self._cbs = []      # 保持回调引用
        self._vtbl = None
        self._obj = _ComObj()
        self._addr = ctypes.addressof(self._obj)
        self.ptr = ctypes.cast(ctypes.byref(self._obj), P)

    def _qi(self, this, riid, ppv):
        if not ppv:
            return E_NOINTERFACE
        try:
            raw = ctypes.string_at(riid, 16)
        except Exception:
            raw = b""
        if raw in self._iids:
            ctypes.cast(ppv, ctypes.POINTER(P))[0] = this
            self._addref()
            return S_OK
        ctypes.cast(ppv, ctypes.POINTER(P))[0] = None
        return E_NOINTERFACE

    def _addref(self):
        self._ref += 1
        _dbg("data.AddRef -> %s" % self._ref)
        return self._ref

    def _release(self):
        self._ref -= 1
        _dbg("data.Release -> %s" % self._ref)
        return self._ref


class _EnumFormatEtc(_Unknown):
    def __init__(self, formats):
        self._formats = formats
        self._idx = 0
        super().__init__([B_IUnknown, B_IEnumFORMATETC])
        funcs = [
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(lambda this, riid, ppv: (_dbg("enum.QI"), self._qi(this, riid, ppv))[1]),
            ctypes.CFUNCTYPE(ULONG, P)(lambda this: self._addref()),
            ctypes.CFUNCTYPE(ULONG, P)(lambda this: self._release()),
            ctypes.CFUNCTYPE(HRESULT, P, ULONG, P, P)(self._next),
            ctypes.CFUNCTYPE(HRESULT, P, ULONG)(self._skip),
            ctypes.CFUNCTYPE(HRESULT, P)(lambda this: (_dbg("enum.Reset"), setattr(self, "_idx", 0))[0] or S_OK),
            ctypes.CFUNCTYPE(HRESULT, P, P)(self._clone),
        ]
        self._cbs = funcs
        self._vtbl = _mk_vtable(funcs)
        self._obj.lpVtbl = ctypes.cast(self._vtbl, P)
        _reg(self)

    def _next(self, this, celt, rgelt, pceltFetched):
        _dbg("enum.Next celt=%s" % celt)
        if not rgelt:
            return 1
        n = 0
        arr = ctypes.cast(rgelt, ctypes.POINTER(FORMATETC))
        while n < celt and self._idx < len(self._formats):
            arr[n] = self._formats[self._idx]
            self._idx += 1
            n += 1
        if pceltFetched:
            ctypes.cast(pceltFetched, ctypes.POINTER(ULONG))[0] = n
        return S_OK if n == celt else 1  # S_FALSE

    def _skip(self, this, celt):
        _dbg("enum.Skip %s" % celt)
        self._idx = min(len(self._formats), self._idx + celt)
        return S_OK

    def _clone(self, this, ppv):
        _dbg("enum.Clone")
        if not ppv:
            return E_NOINTERFACE
        clone = _EnumFormatEtc(self._formats)
        clone._idx = self._idx
        ctypes.cast(ppv, ctypes.POINTER(P))[0] = clone.ptr
        return S_OK


class _FileDataObject:
    """实现 IDataObject：只提供 CF_HDROP 与 Preferred DropEffect(COPY)。"""

    def __init__(self, paths):
        self._paths = [os.path.abspath(p) for p in paths]
        self._ref = 1
        self._cbs = []
        self._obj = _ComObj()
        self._addr = ctypes.addressof(self._obj)
        self.ptr = ctypes.cast(ctypes.byref(self._obj), P)
        self._formats = [
            FORMATETC(CF_HDROP, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL),
            FORMATETC(CF_DROPEFFECT, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL),
        ]
        funcs = [
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(self._qi),
            ctypes.CFUNCTYPE(ULONG, P)(self._addref),
            ctypes.CFUNCTYPE(ULONG, P)(self._release),
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(self._get_data),
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(self._get_data_here),
            ctypes.CFUNCTYPE(HRESULT, P, P)(self._query_get_data),
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(self._get_canonical),
            ctypes.CFUNCTYPE(HRESULT, P, P, P, ctypes.c_int)(self._set_data),
            ctypes.CFUNCTYPE(HRESULT, P, ctypes.c_uint32, P)(self._enum_formats),
            ctypes.CFUNCTYPE(HRESULT, P, P, ctypes.c_uint32, P, P)(self._dadvise),
            ctypes.CFUNCTYPE(HRESULT, P, ctypes.c_uint32)(self._dunadvise),
            ctypes.CFUNCTYPE(HRESULT, P, P)(self._enum_dadvise),
        ]
        self._cbs = funcs
        self._vtbl = _mk_vtable(funcs)
        self._obj.lpVtbl = ctypes.cast(self._vtbl, P)
        _reg(self)

    def _qi(self, this, riid, ppv):
        if not ppv:
            return E_NOINTERFACE
        raw = ctypes.string_at(riid, 16)
        _dbg("data.QI " + raw.hex())
        if raw in (B_IUnknown, B_IDataObject):
            ctypes.cast(ppv, ctypes.POINTER(P))[0] = this
            self._addref()
            return S_OK
        ctypes.cast(ppv, ctypes.POINTER(P))[0] = None
        return E_NOINTERFACE

    def _addref(self, this=None):
        self._ref += 1
        return self._ref

    def _release(self, this=None):
        self._ref -= 1
        return self._ref

    def _supported(self, pfmt):
        if not pfmt:
            return None
        fmt = ctypes.cast(pfmt, ctypes.POINTER(FORMATETC)).contents
        cf = fmt.cfFormat
        if cf == CF_HDROP:
            return "hdrop"
        if cf == CF_DROPEFFECT:
            return "effect"
        return None

    def _get_data(self, this, pfmt, pmedium):
        kind = self._supported(pfmt)
        _dbg("data.GetData kind=%s" % kind)
        if not kind:
            return DV_E_FORMATETC
        fmt = ctypes.cast(pfmt, ctypes.POINTER(FORMATETC)).contents
        if not (fmt.tymed & TYMED_HGLOBAL):
            return DV_E_FORMATETC
        medium = ctypes.cast(pmedium, ctypes.POINTER(STGMEDIUM)).contents
        medium.tymed = TYMED_HGLOBAL
        medium.pUnkForRelease = None
        if kind == "hdrop":
            medium.hGlobal = _hglobal(_build_hdrop(self._paths))
        else:
            medium.hGlobal = _hglobal(struct.pack("<I", DROPEFFECT_COPY))
        return S_OK

    def _get_data_here(self, this, pfmt, pmedium):
        _dbg("data.GetDataHere")
        return E_NOTIMPL

    def _query_get_data(self, this, pfmt):
        k = self._supported(pfmt)
        _dbg("data.QueryGetData kind=%s" % k)
        return S_OK if k else DV_E_FORMATETC

    def _get_canonical(self, this, pfmt, pout):
        _dbg("data.GetCanonical")
        return E_NOTIMPL

    def _set_data(self, this, pfmt, pmedium, release):
        _dbg("data.SetData")
        return E_NOTIMPL

    def _enum_formats(self, this, direction, ppenum):
        _dbg("data.EnumFormatEtc dir=%s" % direction)
        if not ppenum:
            return E_NOTIMPL
        enum = _EnumFormatEtc(self._formats)
        ctypes.cast(ppenum, ctypes.POINTER(P))[0] = enum.ptr
        return S_OK

    def _dadvise(self, this, pfmt, advf, sink, pconn):
        _dbg("data.DAdvise")
        return OLE_E_ADVISENOTSUPPORTED

    def _dunadvise(self, this, conn):
        _dbg("data.DUnadvise")
        return OLE_E_ADVISENOTSUPPORTED

    def _enum_dadvise(self, this, pp):
        _dbg("data.EnumDAdvise")
        return OLE_E_ADVISENOTSUPPORTED


class _DropSource:
    """实现 IDropSource：仅允许 COPY；松开左键 = 放下，按 Esc = 取消。"""

    def __init__(self):
        self._ref = 1
        self._cbs = []
        self._obj = _ComObj()
        self._addr = ctypes.addressof(self._obj)
        self.ptr = ctypes.cast(ctypes.byref(self._obj), P)
        funcs = [
            ctypes.CFUNCTYPE(HRESULT, P, P, P)(self._qi),
            ctypes.CFUNCTYPE(ULONG, P)(self._addref),
            ctypes.CFUNCTYPE(ULONG, P)(self._release),
            ctypes.CFUNCTYPE(HRESULT, P, ctypes.c_int, ctypes.c_uint32)(self._query_continue),
            ctypes.CFUNCTYPE(HRESULT, P, ctypes.c_uint32)(self._give_feedback),
        ]
        self._cbs = funcs
        self._vtbl = _mk_vtable(funcs)
        self._obj.lpVtbl = ctypes.cast(self._vtbl, P)
        _reg(self)

    def _qi(self, this, riid, ppv):
        if not ppv:
            return E_NOINTERFACE
        raw = ctypes.string_at(riid, 16)
        _dbg("src.QI " + raw.hex())
        if raw in (B_IUnknown, B_IDropSource):
            ctypes.cast(ppv, ctypes.POINTER(P))[0] = this
            self._addref()
            return S_OK
        ctypes.cast(ppv, ctypes.POINTER(P))[0] = None
        return E_NOINTERFACE

    def _addref(self, this=None):
        self._ref += 1
        _dbg("src.AddRef -> %s" % self._ref)
        return self._ref

    def _release(self, this=None):
        self._ref -= 1
        _dbg("src.Release -> %s" % self._ref)
        return self._ref

    def _query_continue(self, this, esc, keystate):
        _dbg("src.QueryContinue esc=%s keys=%s" % (esc, keystate))
        if esc:
            return DRAGDROP_S_CANCEL
        if not (keystate & MK_LBUTTON):
            return DRAGDROP_S_DROP
        return S_OK

    def _give_feedback(self, this, effect):
        _dbg("src.GiveFeedback eff=%s" % effect)
        return DRAGDROP_S_USEDEFAULTCURSORS


ole32.OleInitialize.argtypes = [ctypes.c_void_p]
ole32.OleInitialize.restype = HRESULT
ole32.OleUninitialize.restype = None
ole32.DoDragDrop.argtypes = [P, P, wt.DWORD, ctypes.POINTER(wt.DWORD)]
ole32.DoDragDrop.restype = HRESULT


# ---------------------------------------------------------------- 拖拽接收消息的隐藏窗口
# DoDragDrop 的模态循环只处理“调用线程”的消息队列；没有属于本线程的窗口并 SetCapture 时，
# 鼠标移动/松开会被其他窗口的线程接收，拖拽永远等不到 QueryContinueDrag。
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
k32.GetModuleHandleW.restype = wt.HMODULE
u32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
u32.RegisterClassW.restype = wt.ATOM
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p]
u32.CreateWindowExW.restype = wt.HWND
u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.SetCapture.argtypes = [wt.HWND]
u32.SetCapture.restype = wt.HWND
u32.ReleaseCapture.restype = wt.BOOL
u32.DestroyWindow.argtypes = [wt.HWND]
u32.DestroyWindow.restype = wt.BOOL
u32.GetCapture.restype = wt.HWND
u32.GetForegroundWindow.restype = wt.HWND
u32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.c_void_p]
u32.GetWindowThreadProcessId.restype = wt.DWORD
u32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
u32.AttachThreadInput.restype = wt.BOOL
k32.GetCurrentThreadId.restype = wt.DWORD

_SINK_CLASS = "AirboxDragSink"
_SINK_PROC = WNDPROC(lambda hwnd, msg, wp, lp: u32.DefWindowProcW(hwnd, msg, wp, lp))
_SINK_REGISTERED = False


def _make_drag_sink():
    """在当前线程创建隐藏窗口并捕获鼠标，让 DoDragDrop 收到鼠标消息。"""
    global _SINK_REGISTERED
    hinst = k32.GetModuleHandleW(None)
    if not _SINK_REGISTERED:
        wc = _WNDCLASSW()
        wc.lpfnWndProc = _SINK_PROC
        wc.hInstance = hinst
        wc.lpszClassName = _SINK_CLASS
        u32.RegisterClassW(ctypes.byref(wc))
        _SINK_REGISTERED = True
    hwnd = u32.CreateWindowExW(0, _SINK_CLASS, "", 0, 0, 0, 2, 2, None, None, hinst, None)
    return hwnd


def _cursor_pos():
    pt = wt.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def wait_drag_threshold(timeout=0.9, dist=6):
    """在鼠标按下状态下等待移动超过阈值；若先松开则视为普通点击。"""
    x0, y0 = _cursor_pos()
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not (u32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
            return False
        x, y = _cursor_pos()
        if abs(x - x0) + abs(y - y0) >= dist:
            return True
        time.sleep(0.01)
    return False


def drag_file(path, moved=False):
    """阻塞执行一次原生拖拽。返回 {dragged, dropped, effect}。"""
    paths = path if isinstance(path, list) else [path]
    if not paths or not all(os.path.isfile(p) for p in paths):
        return {"dragged": False, "error": "文件不存在"}
    if not moved and not wait_drag_threshold():
        return {"dragged": False, "dropped": False, "reason": "click"}
    # 给浏览器手势收尾留一点时间，再启动 OLE 拖拽循环
    if not (u32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
        return {"dragged": False, "reason": "released"}
    hr_init = ole32.OleInitialize(None)
    did_init = hr_init in (S_OK, 1)  # S_OK / S_FALSE
    try:
        data_obj = _FileDataObject(paths)
        drop_src = _DropSource()
        effect = wt.DWORD(DROPEFFECT_COPY)
        sink = _make_drag_sink()
        # 后台线程直接 SetCapture 通常无效：先附加到前台线程输入队列
        fg = u32.GetForegroundWindow()
        cur_tid = k32.GetCurrentThreadId()
        fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            try:
                attached = bool(u32.AttachThreadInput(cur_tid, fg_tid, True))
            except Exception:
                attached = False
        if sink:
            u32.SetCapture(sink)
        _dbg("DoDragDrop begin sink=%s attached=%s capture=%s" % (bool(sink), attached, u32.GetCapture() == sink))
        try:
            hr = ole32.DoDragDrop(data_obj.ptr, drop_src.ptr, DROPEFFECT_COPY, ctypes.byref(effect))
        finally:
            if sink:
                if u32.GetCapture() == sink:
                    u32.ReleaseCapture()
            if attached:
                try:
                    u32.AttachThreadInput(cur_tid, fg_tid, False)
                except Exception:
                    pass
            if sink:
                u32.DestroyWindow(sink)
        _dbg("DoDragDrop end hr=%s" % hr)
        dropped = hr == DRAGDROP_S_DROP and effect.value == DROPEFFECT_COPY
        return {"dragged": True, "dropped": bool(dropped), "effect": int(effect.value),
                "hr": int(hr), "cancelled": hr == DRAGDROP_S_CANCEL}
    finally:
        if did_init:
            ole32.OleUninitialize()
