"""Windows: düşük seviye hook ile dinler, SendInput ile uygular."""
import ctypes as C
import struct
import time
from ctypes import wintypes as W

u = C.WinDLL("user32", use_last_error=True)
k = C.WinDLL("kernel32", use_last_error=True)
ULONG_PTR = C.c_size_t
LRESULT = C.c_ssize_t
HOOKPROC = C.WINFUNCTYPE(LRESULT, C.c_int, W.WPARAM, W.LPARAM)


class MSLL(C.Structure):
    _fields_ = [("pt", W.POINT), ("data", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", ULONG_PTR)]


class KBDLL(C.Structure):
    _fields_ = [("vk", W.DWORD), ("scan", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", ULONG_PTR)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", ULONG_PTR)]


class KEYBDINPUT(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", ULONG_PTR)]


class _U(C.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _U)]


u.SetWindowsHookExW.argtypes = [C.c_int, HOOKPROC, W.HINSTANCE, W.DWORD]
u.SetWindowsHookExW.restype = W.HHOOK
u.CallNextHookEx.argtypes = [W.HHOOK, C.c_int, W.WPARAM, W.LPARAM]
u.CallNextHookEx.restype = LRESULT
u.UnhookWindowsHookEx.argtypes = [W.HHOOK]
u.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
u.GetCursorPos.argtypes = [C.POINTER(W.POINT)]
u.PeekMessageW.argtypes = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
u.MsgWaitForMultipleObjects.argtypes = [W.DWORD, C.c_void_p, W.BOOL, W.DWORD, W.DWORD]
k.GetModuleHandleW.argtypes = [W.LPCWSTR]
k.GetModuleHandleW.restype = W.HMODULE

sh = C.WinDLL("shell32", use_last_error=True)
sh.DragQueryFileW.argtypes = [C.c_void_p, W.UINT, W.LPWSTR, W.UINT]
sh.DragQueryFileW.restype = W.UINT
u.GetClipboardSequenceNumber.restype = W.DWORD
u.OpenClipboard.argtypes = [W.HWND]
u.GetClipboardData.argtypes = [W.UINT]
u.GetClipboardData.restype = C.c_void_p
u.SetClipboardData.argtypes = [W.UINT, C.c_void_p]
u.SetClipboardData.restype = C.c_void_p
u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int,
                              C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
u.CreateWindowExW.restype = W.HWND
u.DestroyWindow.argtypes = [W.HWND]
k.GlobalAlloc.argtypes = [W.UINT, C.c_size_t]
k.GlobalAlloc.restype = C.c_void_p
k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [C.c_void_p]
k.GlobalLock.restype = C.c_void_p
CF_HDROP = 15


def open_clipboard(hwnd=None):
    for _ in range(20):          # başka program kısa süre kilitlemiş olabilir
        if u.OpenClipboard(hwnd):
            return True
        time.sleep(0.02)
    return False


def dropfiles(paths):
    """DROPFILES başlığı (20 bayt, geniş karakter) + çift NUL ile biten yollar."""
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(paths) + "\0\0").encode("utf-16-le")


BUTTON_MSG = {0x201: (0, True), 0x202: (0, False), 0x204: (1, True), 0x205: (1, False),
              0x207: (2, True), 0x208: (2, False)}
BUTTON_FLAG = {(0, True): 0x2, (0, False): 0x4, (1, True): 0x8, (1, False): 0x10,
               (2, True): 0x20, (2, False): 0x40}
XBUTTON_DOWN, XBUTTON_UP = 0x20B, 0x20C


class Backend:
    name = "windows"

    def __init__(self):
        try:
            u.SetProcessDpiAwarenessContext.argtypes = [C.c_void_p]
            u.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        except AttributeError:
            u.SetProcessDPIAware()
        self.park = None

    @staticmethod
    def allowed(prompt=False):
        return True

    def bounds(self):
        x, y, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        return x, y, x + w, y + h

    def warp(self, x, y):
        u.SetCursorPos(int(x), int(y))

    def set_capture(self, on):
        if on:      # imleci ana ekranın ortasında beklet; hareket farkı buradan ölçülür
            self.park = (u.GetSystemMetrics(0) // 2, u.GetSystemMetrics(1) // 2)
            self.warp(*self.park)
        else:
            self.park = None

    # --- pano
    def clip_seq(self):
        return u.GetClipboardSequenceNumber()

    def clip_files(self):
        if not u.IsClipboardFormatAvailable(CF_HDROP) or not open_clipboard():
            return []
        try:
            h = u.GetClipboardData(CF_HDROP)
            out = []
            for i in range(sh.DragQueryFileW(h, 0xFFFFFFFF, None, 0) if h else 0):
                buf = C.create_unicode_buffer(sh.DragQueryFileW(h, i, None, 0) + 1)
                sh.DragQueryFileW(h, i, buf, len(buf))
                out.append(buf.value)
            return out
        finally:
            u.CloseClipboard()

    def clip_set_files(self, paths):
        data = dropfiles(paths)
        hwnd = u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        try:
            if not open_clipboard(hwnd):
                return
            try:
                u.EmptyClipboard()
                h = k.GlobalAlloc(0x2, len(data))
                C.memmove(k.GlobalLock(h), data, len(data))
                k.GlobalUnlock(h)
                if not u.SetClipboardData(CF_HDROP, h):
                    k.GlobalFree(h)
            finally:
                u.CloseClipboard()
        finally:
            u.DestroyWindow(hwnd)

    # --- uygula
    def _mouse(self, flags, data=0):
        i = INPUT(type=0)
        i.u.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
        u.SendInput(1, C.byref(i), C.sizeof(INPUT))

    def inject_move(self, x, y, _button):
        self.warp(x, y)

    def inject_button(self, n, down):
        if n < 3:
            self._mouse(BUTTON_FLAG[n, down])
        else:
            self._mouse(0x80 if down else 0x100, n - 2)

    def inject_scroll(self, dx, dy):
        if dy:
            self._mouse(0x800, dy)
        if dx:
            self._mouse(0x1000, dx)

    def inject_key(self, code, down):
        flags = 0x8 | (0 if down else 0x2) | (0x1 if code & 0xE000 else 0)
        i = INPUT(type=1)
        i.u.ki = KEYBDINPUT(0, code & 0xFF, flags, 0, 0)
        u.SendInput(1, C.byref(i), C.sizeof(INPUT))

    # --- dinle
    def run(self, core):
        def mouse(n, wp, lp):
            if n == 0:
                e = C.cast(lp, C.POINTER(MSLL)).contents
                if not e.flags & 1 and self._mouse_event(core, wp, e):
                    return 1
            return u.CallNextHookEx(None, n, wp, lp)

        def keyboard(n, wp, lp):
            if n == 0:
                e = C.cast(lp, C.POINTER(KBDLL)).contents
                if not e.flags & 0x10:
                    if e.scan > 0xFF:                  # AltGr'nin ürettiği sahte Ctrl
                        if core.capturing:
                            return 1
                    else:
                        code = e.scan | (0xE000 if e.flags & 1 else 0)
                        if core.on_key(code, not e.flags & 0x80):
                            return 1
            return u.CallNextHookEx(None, n, wp, lp)

        self._procs = HOOKPROC(mouse), HOOKPROC(keyboard)      # GC silmesin
        mod = k.GetModuleHandleW(None)
        hooks = [u.SetWindowsHookExW(i, f, mod, 0) for i, f in zip((14, 13), self._procs)]
        if not all(hooks):
            raise C.WinError(C.get_last_error())
        msg = W.MSG()
        try:
            while True:
                u.MsgWaitForMultipleObjects(0, None, False, 200, 0x04FF)
                while u.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                    pass
        finally:
            for h in hooks:
                u.UnhookWindowsHookEx(h)

    def _mouse_event(self, core, wp, e):
        if wp == 0x200:
            park = self.park
            if park:
                dx, dy = e.pt.x - park[0], e.pt.y - park[1]
            else:
                dx = dy = 0
            return core.on_move(dx, dy, e.pt.x, e.pt.y)
        if wp in BUTTON_MSG:
            return core.on_button(*BUTTON_MSG[wp])
        hi = C.c_short(e.data >> 16).value
        if wp in (XBUTTON_DOWN, XBUTTON_UP):
            return core.on_button(hi + 2, wp == XBUTTON_DOWN)
        if wp == 0x20A:
            return core.on_scroll(0, hi)
        if wp == 0x20E:
            return core.on_scroll(hi, 0)
        return False
