"""Windows 底层工具：DPI、窗口/控件枚举、窗口激活、按钮点击消息。

只依赖 Python 标准库 ctypes，不向任何网络服务发送数据。
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsWindowEnabled.argtypes = [wintypes.HWND]
user32.IsWindowEnabled.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetCurrentThread.restype = wintypes.HANDLE
kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
kernel32.SetThreadPriority.restype = wintypes.BOOL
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

winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
winmm.timeBeginPeriod.restype = wintypes.UINT
winmm.timeEndPeriod.argtypes = [wintypes.UINT]
winmm.timeEndPeriod.restype = wintypes.UINT

BM_CLICK = 0x00F5
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
VK_RETURN = 0x0D
VK_B = 0x42
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def set_dpi_awareness() -> None:
    """必须在创建 Tk 窗口之前调用，保证窗口坐标是物理像素。"""
    try:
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


def _process_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(2048)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


_PROCESS_NAME_CACHE: dict[int, str] = {}


def process_name(pid: int) -> str:
    if pid not in _PROCESS_NAME_CACHE:
        _PROCESS_NAME_CACHE[pid] = os.path.basename(_process_path(pid)).lower()
    return _PROCESS_NAME_CACHE[pid]


def _window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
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
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return WindowInfo(
        hwnd=hwnd,
        pid=int(pid.value),
        process=process_name(int(pid.value)),
        title=_window_text(hwnd),
        cls=_class_name(hwnd),
        left=rect.left,
        top=rect.top,
        right=rect.right,
        bottom=rect.bottom,
        visible=bool(user32.IsWindowVisible(hwnd)),
    )


def enum_windows() -> list[WindowInfo]:
    out: list[WindowInfo] = []

    def callback(hwnd, _lparam):
        info = window_info(int(hwnd))
        if info is not None:
            out.append(info)
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return out


def enum_child_windows(parent: int) -> list[WindowInfo]:
    out: list[WindowInfo] = []

    def callback(hwnd, _lparam):
        info = window_info(int(hwnd))
        if info is not None:
            out.append(info)
        return True

    user32.EnumChildWindows(int(parent), WNDENUMPROC(callback), 0)
    return out


def find_windows(process: str = "", visible_only: bool = True) -> list[WindowInfo]:
    process = process.lower()
    result = []
    for win in enum_windows():
        if visible_only and not win.visible:
            continue
        if win.width < 40 or win.height < 30:
            continue
        if process and win.process != process:
            continue
        result.append(win)
    return result


def find_confirm_button(dialog_hwnd: int) -> WindowInfo | None:
    """确认窗里的「是(&Y)」是标准 Button 子控件，直接找它。"""
    children = enum_child_windows(dialog_hwnd)

    def is_button(win: WindowInfo) -> bool:
        return (
            win.visible
            and "button" in win.cls.lower()
            and bool(user32.IsWindowEnabled(win.hwnd))
        )

    for child in children:
        if is_button(child) and "是" in child.title:
            return child
    for child in children:
        if is_button(child) and "&Y" in child.title.upper():
            return child
    return None


def send_button_click(button_hwnd: int) -> tuple[int, int]:
    """向标准 Button 投递 BM_CLICK（PostMessage，非阻塞）。

    用 PostMessage 而不是 SendMessage：如果按钮回调里弹了模态对话框，
    SendMessage 会一直阻塞到用户手动关掉，重试逻辑就永远轮不到执行。
    """
    import time

    t0 = time.time_ns()
    user32.PostMessageW(int(button_hwnd), BM_CLICK, 0, 0)
    t1 = time.time_ns()
    return t0, t1


def send_key_message(hwnd: int, vk: int) -> None:
    """向窗口投递一次按键消息（用于回车/快捷键兜底）。"""
    scan = user32.MapVirtualKeyW(vk, 0)
    down = 1 | ((scan & 0xFF) << 16)
    up = down | (1 << 30) | (1 << 31)
    user32.PostMessageW(int(hwnd), WM_KEYDOWN, vk, down)
    user32.PostMessageW(int(hwnd), WM_KEYUP, vk, up)


def find_button(parent_hwnd: int, substrings: tuple[str, ...]) -> WindowInfo | None:
    for child in enum_child_windows(parent_hwnd):
        if not child.visible or "button" not in child.cls.lower():
            continue
        if not user32.IsWindowEnabled(child.hwnd):
            continue
        text = child.title.replace("&", "")
        if any(s in text for s in substrings):
            return child
    return None


def find_confirm_dialog(process: str = "xiadan.exe") -> tuple[WindowInfo, WindowInfo] | None:
    """查找「委托确认」窗口和其中的「是(&Y)」按钮。"""
    candidates = []
    for win in find_windows(process):
        if not (280 <= win.width <= 650 and 220 <= win.height <= 600):
            continue
        button = find_confirm_button(win.hwnd)
        if button is not None:
            candidates.append((win, button))
    if not candidates:
        return None
    fg = foreground_hwnd_fast()
    for win, button in candidates:
        if root_hwnd(win.hwnd) == root_hwnd(fg):
            return win, button
    return min(candidates, key=lambda item: abs(item[0].width - 360) + abs(item[0].height - 300))


def find_not_trading_popup(processes: tuple[str, ...] | None = None) -> tuple[WindowInfo, WindowInfo | None] | None:
    """检测「当前时间不在交易时间片内」提示框。

    扫描所有可见顶层窗口（不限定进程），匹配窗口标题或任意子控件文本里的失败关键字，
    再找到「确定」按钮。这样即使提示框属于别的进程、或文本控件类名不是 Static 也能命中。
    """
    keywords = ("提交失败", "交易时间片", "不在交易时间", "不允许委托", "交易时段", "非交易时间")
    allowed = {p.lower() for p in processes} if processes else None
    for win in enum_windows():
        if not win.visible:
            continue
        if win.width < 100 or win.height < 80:
            continue
        if allowed and win.process not in allowed:
            continue
        parts = [win.title]
        parts.extend(child.title for child in enum_child_windows(win.hwnd) if child.title)
        joined = "\n".join(parts)
        if not any(key in joined for key in keywords):
            continue
        ok_btn = find_button(win.hwnd, ("确定", "回车", "OK"))
        return win, ok_btn
    return None


def find_buy_button(process: str = "xiadan.exe") -> tuple[WindowInfo, WindowInfo] | None:
    """查找下单窗里的「买入[B]」按钮。"""
    candidates = []
    for win in find_windows(process):
        button = find_button(win.hwnd, ("买入",))
        if button is not None:
            candidates.append((win, button))
    if not candidates:
        return None
    fg = foreground_hwnd_fast()
    for win, button in candidates:
        if root_hwnd(win.hwnd) == root_hwnd(fg):
            return win, button
    return min(candidates, key=lambda item: item[0].area)


def root_hwnd(hwnd: int) -> int:
    root = int(user32.GetAncestor(int(hwnd), 2))  # GA_ROOT
    return root or int(hwnd)


def foreground_hwnd_fast() -> int:
    return int(user32.GetForegroundWindow())


def activate_window(hwnd: int) -> bool:
    """把窗口切到前台；不发送鼠标/键盘事件。"""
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
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        if attached_cur:
            user32.AttachThreadInput(cur_tid, target_tid, False)


def set_thread_high_priority() -> None:
    try:
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 2)  # THREAD_PRIORITY_HIGHEST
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
