"""定时点击「委托确认」窗口里的「是(&Y)」按钮。

该按钮是标准 Win32 Button（id=6，文本「是(&Y)」），直接发送
BM_CLICK 即可，不依赖前台窗口、鼠标位置或输入法。
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime

import winutil
from timing import fmt_datetime, wait_until


@dataclass
class ScheduleConfig:
    target_ns: int
    dialog_hwnd: int
    button_hwnd: int
    confirm_pid: int = 0
    log_dir: str = "logs"


class Scheduler(threading.Thread):
    def __init__(self, cfg: ScheduleConfig, events: queue.Queue):
        super().__init__(name="confirm-click-scheduler", daemon=True)
        self.cfg = cfg
        self.events = events
        self.abort_event = threading.Event()
        self._log_path = ""
        self._log_lock = threading.Lock()

    def emit(self, kind: str, **data) -> None:
        data["type"] = kind
        self.events.put(data)

    def log(self, text: str, level: str = "info") -> None:
        line = f"{fmt_datetime()}  {text}"
        self.emit("log", level=level, text=line)
        try:
            with self._log_lock:
                with open(self._log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                    f.flush()
        except Exception:
            pass

    def _init_log(self) -> None:
        os.makedirs(self.cfg.log_dir, exist_ok=True)
        name = "run-" + datetime.now().strftime("%Y%m%d") + ".log"
        self._log_path = os.path.join(self.cfg.log_dir, name)

    def _button_ok(self) -> bool:
        button = winutil.window_info(self.cfg.button_hwnd)
        if button is None or not button.visible:
            return False
        if "button" not in button.cls.lower():
            return False
        if not winutil.user32.IsWindowEnabled(button.hwnd):
            return False
        if "是" not in button.title and "&Y" not in button.title.upper():
            return False
        if int(winutil.user32.GetParent(button.hwnd)) != int(self.cfg.dialog_hwnd):
            return False
        dialog = winutil.window_info(self.cfg.dialog_hwnd)
        if dialog is None or not dialog.visible:
            return False
        if self.cfg.confirm_pid and dialog.pid != self.cfg.confirm_pid:
            return False
        return True

    def _describe(self) -> str:
        button = winutil.window_info(self.cfg.button_hwnd)
        dialog = winutil.window_info(self.cfg.dialog_hwnd)
        if button is None or dialog is None:
            return "窗口已关闭"
        return (
            f"dialog=0x{dialog.hwnd:X} ({dialog.process}, pid={dialog.pid}, "
            f"{dialog.width}×{dialog.height})，button=0x{button.hwnd:X} {button.title!r}"
        )

    def _ensure_foreground(self) -> bool:
        info = winutil.window_info(self.cfg.dialog_hwnd)
        if info is None:
            return False
        if winutil.root_hwnd(winutil.foreground_hwnd_fast()) == winutil.root_hwnd(info.hwnd):
            return True
        self.log("委托确认框不在前台，执行一次置前", "warn")
        winutil.activate_window(info.hwnd)
        end = time.perf_counter() + 0.12
        while time.perf_counter() < end:
            if self.abort_event.is_set():
                return False
            time.sleep(0.005)
        ok = winutil.root_hwnd(winutil.foreground_hwnd_fast()) == winutil.root_hwnd(info.hwnd)
        self.log("确认框已在窗口前列" if ok else "置前未成功，仍可直接点击按钮", "warn" if not ok else "info")
        return ok

    def cancel(self) -> None:
        self.abort_event.set()

    def run(self) -> None:
        self._init_log()
        winutil.begin_timer_resolution()
        winutil.set_thread_high_priority()
        try:
            sys.setswitchinterval(0.001)
        except Exception:
            pass
        try:
            self._run()
        except Exception as exc:
            self.log(f"异常：{exc}\n{traceback.format_exc()}", "error")
            self.emit("done", ok=False, message=f"异常：{exc}")
        finally:
            winutil.end_timer_resolution()

    def _run(self) -> None:
        cfg = self.cfg
        target = cfg.target_ns
        if target - time.time_ns() < 700_000_000:
            self.log("目标时间距现在不足 0.7 秒，已取消", "error")
            self.emit("done", ok=False, message="目标时间太近")
            return
        if not self._button_ok():
            self.log("启动时找不到「是(&Y)」按钮，任务取消", "error")
            self.emit("done", ok=False, message="未找到是(Y)按钮")
            return

        perf_target = time.perf_counter_ns() + (target - time.time_ns())
        self.log(
            f"已启动：目标 {fmt_datetime(target)}，{self._describe()}，"
            f"距离 {(target-time.time_ns())/1e9:.3f}s"
        )
        self.emit("state", state="waiting", text="等待目标时间")

        # 预检两次，防止窗口中途关闭或按钮被替换
        for seconds_before in (3.0, 1.8):
            at = perf_target - int(seconds_before * 1e9)
            if at > time.perf_counter_ns():
                if not wait_until(at, self.abort_event):
                    return self._aborted()
            if self._button_ok():
                self.log(f"预检通过：{self._describe()}")
                break
        else:
            self.log("未找到「是(&Y)」按钮，任务取消", "error")
            self.emit("done", ok=False, message="未找到是(Y)按钮")
            return

        # 按 Y/点击之前，确认框必须是前台窗口；不是就置前一次
        self._ensure_foreground()

        # 到点前再确认一次控件仍然存在
        at = perf_target - 350_000_000
        if at > time.perf_counter_ns():
            if not wait_until(at, self.abort_event):
                return self._aborted()
        if not self._button_ok():
            self.log("到点前「是(&Y)」按钮已失效，任务取消", "error")
            self.emit("done", ok=False, message="是(Y)按钮已失效")
            return
        self._ensure_foreground()
        self.emit("state", state="firing", text="已锁定按钮，等待到点")

        if not wait_until(perf_target, self.abort_event, spin_ns=5_000_000):
            return self._aborted()
        if self.abort_event.is_set():
            return self._aborted()

        late_ms = (time.perf_counter_ns() - perf_target) / 1e6
        if late_ms > 80:
            self.log(f"唤醒时已晚于目标 {late_ms:.0f}ms，已取消点击", "error")
            self.emit("done", ok=False, message=f"触发超时 {late_ms:.0f}ms")
            return
        if not self._button_ok():
            self.log("点击前「是(&Y)」按钮已失效，已取消", "error")
            self.emit("done", ok=False, message="是(Y)按钮已失效")
            return

        t0, t1 = winutil.send_button_click(self.cfg.button_hwnd)
        err = (t0 - target) / 1e6
        self.log(
            f"到点点击「是(&Y)」：计划 {fmt_datetime(target)}，发送 {fmt_datetime(t0)}，"
            f"偏差 {err:+.2f}ms，BM_CLICK 返回耗时 {(t1-t0)/1e6:.2f}ms",
            "ok",
        )
        self.emit("fired", target_ns=target, actual_ns=t0, err_ms=err)
        self.emit("done", ok=True, message="已按时点击是(Y)")

    def _aborted(self) -> None:
        self.log("已停止/取消，未点击按钮", "warn")
        self.emit("done", ok=False, message="已取消")
