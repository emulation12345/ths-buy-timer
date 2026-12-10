"""Windows 底层工具：DPI、截屏、窗口、鼠标输入。

只依赖 ctypes / Pillow / numpy，不向任何网络服务发送数据。
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass

import numpy as np
from PIL import ImageGrab

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm", use_last_error=True)

# ---------------------------------------------------------------- 基础类型 / API

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUT(ctypes.Structure):
    class _INPUT(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    _anonymous_ = ("_input",)
    _fields_ = [("type", wintypes.DWORD), ("_input", _INPUT)]


user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowEnabled.argtypes = [wintypes.HWND]
user32.IsWindowEnabled.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
kernel32.SetThreadPriority.restype = wintypes.BOOL
kernel32.GetCurrentThread.restype = wintypes.HANDLE
winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
winmm.timeBeginPeriod.restype = wintypes.UINT
winmm.timeEndPeriod.argtypes = [wintypes.UINT]
winmm.timeEndPeriod.restype = wintypes.UINT
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
BM_CLICK = 0x00F5
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008


def set_dpi_awareness() -> None:
    """必须在创建 Tk 窗口之前调用，保证截屏/鼠标坐标都是物理像素。"""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen_rect() -> tuple[int, int, int, int]:
    """返回虚拟桌面的 (x, y, width, height)，坐标可为负。"""
    gsm = user32.GetSystemMetrics
    x = gsm(76)   # SM_XVIRTUALSCREEN
    y = gsm(77)   # SM_YVIRTUALSCREEN
    w = gsm(78)   # SM_CXVIRTUALSCREEN
    h = gsm(79)   # SM_CYVIRTUALSCREEN
    if w <= 0 or h <= 0:
        w, h = gsm(0), gsm(1)
        x = y = 0
    return x, y, w, h


def grab_screen() -> tuple[np.ndarray, int, int]:
    """截取整个虚拟桌面，返回 BGR ndarray 和左上角屏幕坐标。"""
    x, y, w, h = virtual_screen_rect()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    rgb = np.asarray(img.convert("RGB"))
    bgr = rgb[:, :, ::-1].copy()
    return bgr, x, y


def grab_region(x: int, y: int, w: int, h: int) -> np.ndarray:
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    rgb = np.asarray(img.convert("RGB"))
    return rgb[:, :, ::-1].copy()


def cursor_pos() -> tuple[int, int]:
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def set_cursor_pos(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))


def _process_path(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        size = wintypes.DWORD(2048)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


_PROCESS_NAME_CACHE: dict[int, str] = {}


def process_name(pid: int) -> str:
    if pid not in _PROCESS_NAME_CACHE:
        _PROCESS_NAME_CACHE[pid] = os.path.basename(_process_path(pid)).lower()
    return _PROCESS_NAME_CACHE[pid]


def _window_text(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    process: str
    title: str
    cls: str
    left: int
    top: int
    right: int
    bottom: int
    visible: bool

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def area(self) -> int:
        return self.width * self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def window_info(hwnd: int) -> WindowInfo | None:
    hwnd = int(hwnd)
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return WindowInfo(
        hwnd=hwnd,
        pid=int(pid.value),
        process=process_name(int(pid.value)),
        title=_window_text(hwnd),
        cls=_class_name(hwnd),
        left=r.left,
        top=r.top,
        right=r.right,
        bottom=r.bottom,
        visible=bool(user32.IsWindowVisible(hwnd)),
    )


def enum_child_windows(parent: int) -> list[WindowInfo]:
    out: list[WindowInfo] = []

    def cb(hwnd, _lparam):
        info = window_info(int(hwnd))
        if info is not None:
            out.append(info)
        return True

    user32.EnumChildWindows(int(parent), WNDENUMPROC(cb), 0)
    return out


def find_confirm_button(dialog_hwnd: int) -> WindowInfo | None:
    """确认窗里的「是(&Y)」是标准 Button 子控件，直接找它。"""
    children = enum_child_windows(dialog_hwnd)

    def is_button(w: WindowInfo) -> bool:
        return (
            w.visible
            and "button" in w.cls.lower()
            and bool(user32.IsWindowEnabled(w.hwnd))
        )

    for child in children:
        if is_button(child) and "是" in child.title:
            return child
    for child in children:
        if is_button(child) and "&Y" in child.title.upper():
            return child
    return None


def send_button_click(button_hwnd: int) -> tuple[int, int]:
    """向标准 Button 发送 BM_CLICK，不依赖前台窗口、鼠标位置和输入法。"""
    t0 = time.time_ns()
    user32.SendMessageW(int(button_hwnd), BM_CLICK, 0, 0)
    t1 = time.time_ns()
    return t0, t1


def enum_windows() -> list[WindowInfo]:
    out: list[WindowInfo] = []

    def cb(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        r = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        out.append(
            WindowInfo(
                hwnd=int(hwnd),
                pid=int(pid.value),
                process=process_name(int(pid.value)),
                title=_window_text(hwnd),
                cls=_class_name(hwnd),
                left=r.left,
                top=r.top,
                right=r.right,
                bottom=r.bottom,
                visible=bool(user32.IsWindowVisible(hwnd)),
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def find_windows(process: str = "", visible_only: bool = True) -> list[WindowInfo]:
    process = process.lower()
    wins = []
    for win in enum_windows():
        if visible_only and not win.visible:
            continue
        if win.width < 40 or win.height < 30:
            continue
        if process and win.process != process:
            continue
        wins.append(win)
    return wins


def window_at(x: int, y: int, process: str = "") -> WindowInfo | None:
    """返回包含指定屏幕坐标的最小可见顶层窗口。"""
    candidates = [w for w in find_windows(process) if w.contains(x, y)]
    if not candidates:
        return None
    return min(candidates, key=lambda w: w.area)


def foreground_window() -> WindowInfo | None:
    hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return None
    for win in enum_windows():
        if win.hwnd == hwnd:
            return win
    return None


def activate_window(hwnd: int) -> bool:
    """尽最大努力把窗口切到前台（用于确认弹窗）。"""
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    fg = int(user32.GetForegroundWindow())
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    cur_tid = kernel32.GetCurrentThreadId()
    attached_fg = attached_cur = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid:
            attached_cur = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        return ok
    finally:
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        if attached_cur:
            user32.AttachThreadInput(cur_tid, target_tid, False)


def send_key(vk: int) -> tuple[int, int]:
    """向当前前台窗口发送一次按键。返回 (按下前, 抬起后) 时间戳。"""
    KEYEVENTF_KEYUP = 0x0002
    down = INPUT()
    down.type = 1  # INPUT_KEYBOARD
    down.ki.wVk = vk
    down.ki.wScan = 0
    down.ki.dwFlags = 0
    down.ki.time = 0
    down.ki.dwExtraInfo = None

    up = INPUT()
    up.type = 1
    up.ki.wVk = vk
    up.ki.wScan = 0
    up.ki.dwFlags = KEYEVENTF_KEYUP
    up.ki.time = 0
    up.ki.dwExtraInfo = None

    arr = (INPUT * 2)(down, up)
    t0 = time.time_ns()
    sent = user32.SendInput(2, arr, ctypes.sizeof(INPUT))
    t1 = time.time_ns()
    if sent != 2:
        raise ctypes.WinError(ctypes.get_last_error())
    return t0, t1


def send_left_click(x: int, y: int) -> tuple[int, int]:
    """在鼠标当前位置左键单击（调用方应提前把鼠标放好）。

    不在触发瞬间调用 SetCursorPos，避免多产生一个鼠标移动消息而拖慢点击。
    返回 (按下前, 抬起后) 的 time_ns 时间戳。
    """
    down = INPUT()
    down.type = 0  # INPUT_MOUSE
    down.mi.dx = 0
    down.mi.dy = 0
    down.mi.mouseData = 0
    down.mi.dwFlags = MOUSEEVENTF_LEFTDOWN
    down.mi.time = 0
    down.mi.dwExtraInfo = None

    up = INPUT()
    up.type = 0
    up.mi.dx = 0
    up.mi.dy = 0
    up.mi.mouseData = 0
    up.mi.dwFlags = MOUSEEVENTF_LEFTUP
    up.mi.time = 0
    up.mi.dwExtraInfo = None

    arr = (INPUT * 2)(down, up)
    t0 = time.time_ns()
    sent = user32.SendInput(2, arr, ctypes.sizeof(INPUT))
    t1 = time.time_ns()
    if sent != 2:
        raise ctypes.WinError(ctypes.get_last_error())
    return t0, t1


def process_of_foreground() -> str:
    win = foreground_window()
    return win.process if win else ""


def root_hwnd(hwnd: int) -> int:
    root = int(user32.GetAncestor(int(hwnd), 2))  # GA_ROOT
    return root or int(hwnd)


def point_hwnd(x: int, y: int) -> int:
    return int(user32.WindowFromPoint(POINT(int(x), int(y))))


def is_topmost(hwnd: int) -> bool:
    try:
        style = user32.GetWindowLongPtrW(int(hwnd), GWL_EXSTYLE)
        return bool(style & WS_EX_TOPMOST)
    except Exception:
        return False


def force_topmost(hwnd: int) -> bool:
    """临时把目标窗抬到最上层（用于它被其他窗口盖住时）。"""
    return bool(
        user32.SetWindowPos(
            int(hwnd),
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
        )
    )


def restore_topmost(hwnd: int) -> bool:
    return bool(
        user32.SetWindowPos(
            int(hwnd),
            HWND_NOTOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
        )
    )


def point_cover(x: int, y: int, target_hwnd: int) -> dict | None:
    """返回挡在点击点上的窗口信息；tooltip 视为可穿透，不算遮挡。"""
    hit = point_hwnd(x, y)
    if not hit:
        return None
    if root_hwnd(hit) == root_hwnd(target_hwnd):
        return None
    root = root_hwnd(hit)
    cls = _class_name(root)
    if "tooltip" in cls.lower():
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hit, ctypes.byref(pid))
    return {
        "hwnd": hit,
        "root": root,
        "class": cls,
        "process": process_name(int(pid.value)),
        "title": _window_text(root),
    }


def point_belongs_to_window(x: int, y: int, hwnd: int) -> bool:
    """屏幕上该点最上层的窗口，是否属于目标顶层窗口（含其子控件）。"""
    hit = point_hwnd(x, y)
    if not hit:
        return False
    return root_hwnd(hit) == root_hwnd(hwnd)


def foreground_hwnd_fast() -> int:
    return int(user32.GetForegroundWindow())


def point_process(x: int, y: int) -> str:
    """返回屏幕坐标处最上层窗口的进程名。"""
    hwnd = point_hwnd(x, y)
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return process_name(int(pid.value))


def foreground_process_fast() -> str:
    """不枚举全部窗口，用于触发瞬间的快速前台校验（<0.2ms）。"""
    hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return process_name(int(pid.value))


def set_thread_high_priority() -> None:
    try:
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 2)  # HIGHEST
    except Exception:
        pass


def begin_timer_resolution() -> None:
    try:
        winmm.timeBeginPeriod(1)
    except Exception:
        pass


def end_timer_resolution() -> None:
    try:
        winmm.timeEndPeriod(1)
    except Exception:
        pass
