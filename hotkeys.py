"""全局热键：Ctrl+Alt+B 武装，Ctrl+Alt+Q 急停。"""

from __future__ import annotations

import ctypes
import queue
import threading

from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_B = 0x42
VK_Q = 0x51


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class HotkeyListener(threading.Thread):
    def __init__(self, events: queue.Queue):
        super().__init__(name="hotkey-listener", daemon=True)
        self.events = events
        self.ready = threading.Event()
        self._tid = 0
        self._ok = False

    def run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        mods = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        ok_b = bool(user32.RegisterHotKey(None, 1, mods, VK_B))
        ok_q = bool(user32.RegisterHotKey(None, 2, mods, VK_Q))
        self._ok = ok_b and ok_q
        self.ready.set()
        if not self._ok:
            self.events.put(
                {
                    "type": "hotkey_error",
                    "text": f"全局热键注册失败（B={ok_b}, Q={ok_q}），仍可使用界面按钮",
                }
            )
            return
        try:
            msg = MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                if msg.message == WM_HOTKEY:
                    action = "arm" if msg.wParam == 1 else "stop"
                    self.events.put({"type": "hotkey", "action": action})
        finally:
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
