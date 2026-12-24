#!/usr/bin/env python3
"""同花顺 / 独立下单程序「委托确认」毫秒定时点击。

流程：打开委托确认窗 -> 检测窗口 -> 输入时间 -> 启动。
到点直接向窗口里的「是(&Y)」按钮发送 BM_CLICK。
"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path

import winutil
from hotkeys import HotkeyListener
from scheduler import ScheduleConfig, Scheduler
from timing import next_whole_minute_text, now_ns, parse_target, target_epoch_ns
from timesync import TimeSyncResult, describe_offset, sync_and_apply

BASE = Path(__file__).resolve().parent
LOG_DIR = BASE / "logs"
CONFIG_PATH = BASE / "config.json"

BG = "#0d151d"
CARD = "#16212b"
CARD2 = "#1d2b38"
FG = "#e8f0f7"
MUTED = "#8fa6ba"
ACCENT = "#22c55e"
ACCENT_DARK = "#15803d"
RED = "#ef4444"
RED_DARK = "#991b1b"
AMBER = "#f59e0b"
BLUE = "#38bdf8"
BORDER = "#2b3b4b"
FONT = "Microsoft YaHei UI"
MONO = "Consolas"
DEFAULT_HISTORY = ["09:25:00.000", "09:30:00.000"]


def load_config() -> dict:
    cfg = {"target": ""}
    try:
        if CONFIG_PATH.is_file():
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f) or {})
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_confirm_window() -> winutil.WindowInfo | None:
    """查找「委托确认」窗口。

    实测该窗口属于 xiadan.exe，类名 #32770，窗口文字为空，
    尺寸约 360×300，所以按进程 + 类名 + 尺寸识别，而不是按标题。
    """
    all_wins = winutil.find_windows()
    candidates = [
        w
        for w in all_wins
        if w.process == "xiadan.exe"
        and w.cls == "#32770"
        and 280 <= w.width <= 650
        and 220 <= w.height <= 600
    ]
    if not candidates:
        candidates = [
            w
            for w in all_wins
            if w.cls == "#32770"
            and "委托确认" in w.title
            and 280 <= w.width <= 650
            and 220 <= w.height <= 600
        ]
    if not candidates:
        return None
    fg = winutil.foreground_hwnd_fast()
    for w in candidates:
        if winutil.root_hwnd(w.hwnd) == winutil.root_hwnd(fg):
            return w
    # 确认框基准尺寸 360×300；取最接近的，避免选到旁边的小面板
    return min(candidates, key=lambda w: abs(w.width - 360) + abs(w.height - 300))


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.history = self._normalize_history(self.cfg.get("history"))
        self.events: queue.Queue = queue.Queue()
        self.scheduler: Scheduler | None = None
        self.target_ns: int | None = None
        self.countdown_state = "idle"   # idle | running | zero
        self.confirm_info: winutil.WindowInfo | None = None
        self.confirm_button: winutil.WindowInfo | None = None
        self.time_ready = False
        self._closing = False

        self._setup_window()
        self._build_ui()
        self._set_status("就绪", "idle")

        self.hotkeys = HotkeyListener(self.events)
        self.hotkeys.start()

        self.root.after(10, self._tick)
        self.root.after(30, self._poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------ window / UI
    def _setup_window(self) -> None:
        self.root.title("同花顺 · 毫秒定时确认")
        self.root.configure(bg=BG)
        screen_w = self.root.winfo_screenwidth()
        x = max(0, screen_w - 920)
        self.root.geometry(f"900x760+{x}+20")
        self.root.minsize(840, 700)
        try:
            self.root.tk.call("tk", "scaling", 1.0)
        except Exception:
            pass

    def _label(self, parent, text="", size=10, fg=FG, bg=None, bold=False, font=None, **kw):
        return tk.Label(
            parent,
            text=text,
            font=font or (FONT, size, "bold" if bold else "normal"),
            fg=fg,
            bg=bg if bg is not None else parent.cget("bg"),
            **kw,
        )

    def _card(self, parent) -> tk.Frame:
        return tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)

    def _button(self, parent, text, command, bg=CARD2, fg=FG, size=10, bold=False):
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=fg,
            disabledforeground="#5f7285",
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            cursor="hand2",
            font=(FONT, size, "bold" if bold else "normal"),
            highlightthickness=0,
        )

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=16, pady=12)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        left = tk.Frame(header, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self._label(left, "同花顺 · 毫秒定时确认", 16, bold=True).pack(anchor="w")
        self.status_label = tk.Label(
            header,
            text="就绪",
            font=(FONT, 10, "bold"),
            fg="#dbeafe",
            bg="#334155",
            padx=14,
            pady=6,
        )
        self.status_label.pack(side="right", padx=(12, 0))

        # 时钟
        clock_card = self._card(outer)
        clock_card.pack(fill="x", pady=(12, 10))
        clock_left = tk.Frame(clock_card, bg=CARD)
        clock_left.pack(side="left", fill="both", expand=True, padx=16, pady=10)
        self.clock_var = tk.StringVar(value="--:--:--.---")
        self.date_var = tk.StringVar(value="")
        self._label(clock_left, "", font=(MONO, 40, "bold"), textvariable=self.clock_var).pack(anchor="w")
        self._label(clock_left, "", size=11, fg="#a9bccd", textvariable=self.date_var).pack(anchor="w", pady=(1, 2))
        self.time_status_var = tk.StringVar(value="时间自检中…")
        self.time_status_label = self._label(
            clock_left, "", size=9, fg=AMBER, textvariable=self.time_status_var
        )
        self.time_status_label.pack(anchor="w")

        clock_right = tk.Frame(clock_card, bg=CARD)
        clock_right.pack(side="right", fill="y", padx=16, pady=10)
        self._label(clock_right, "距目标（秒）", 9, fg=MUTED).pack(anchor="e")
        self.countdown_var = tk.StringVar(value="--")
        self.countdown_label = self._label(
            clock_right, "", font=(MONO, 24, "bold"), fg=BLUE, textvariable=self.countdown_var
        )
        self.countdown_label.pack(anchor="e")
        self.target_hint_var = tk.StringVar(value="尚未设定目标")
        self._label(clock_right, "", size=9, fg=MUTED, textvariable=self.target_hint_var).pack(anchor="e", pady=(4, 0))

        # 目标时间
        settings = self._card(outer)
        settings.pack(fill="x", pady=(0, 10))
        pad = tk.Frame(settings, bg=CARD)
        pad.pack(fill="x", padx=16, pady=12)

        row_target = tk.Frame(pad, bg=CARD)
        row_target.pack(fill="x")
        self._label(row_target, "目标时间", 10, fg=MUTED, width=8, anchor="w").pack(side="left")
        saved_target = str(self.cfg.get("target") or "")
        if not saved_target or target_epoch_ns(saved_target, now_ns()) is None:
            saved_target = next_whole_minute_text()
        self.target_var = tk.StringVar(value=saved_target)
        self.target_entry = tk.Entry(
            row_target,
            textvariable=self.target_var,
            width=13,
            font=(MONO, 16, "bold"),
            bg="#0a1118",
            fg="#fde68a",
            insertbackground=FG,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=AMBER,
        )
        self.target_entry.pack(side="left", ipady=4, padx=(0, 8))
        self.target_entry.bind("<Return>", lambda _e: self._apply_target())
        self.rounded_now_btn = self._button(
            row_target,
            "当前时间取整",
            self._rounded_now,
            bg=CARD2,
            fg="#dbeafe",
            size=12,
            bold=True,
        )
        self.rounded_now_btn.pack(side="left", padx=(8, 0))
        self.history_save_btn = self._button(
            row_target,
            "存为历史",
            self._save_history,
            bg=CARD2,
            fg="#dbeafe",
            size=12,
            bold=True,
        )
        self.history_save_btn.pack(side="left", padx=(8, 0))

        history_row = tk.Frame(pad, bg=CARD)
        history_row.pack(fill="x", pady=(10, 0))
        self._label(history_row, "历史", 10, fg=MUTED, width=8, anchor="w").pack(side="left")
        self.history_frame = tk.Frame(history_row, bg=CARD)
        self.history_frame.pack(side="left", fill="x", expand=True)
        self.history_buttons = []
        self._render_history()

        # 操作
        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(0, 10))
        actions.columnconfigure(0, weight=3, uniform="action")
        actions.columnconfigure(1, weight=1, uniform="action")
        self.toggle_btn = self._button(
            actions, "▶  启动  ·  Ctrl+Alt+B", self._toggle_run, bg=ACCENT_DARK, fg="white", size=12, bold=True
        )
        self.toggle_btn.grid(row=0, column=0, sticky="ew", padx=(0, 10), ipady=6)
        self.detect_btn = self._button(
            actions, "检测窗口", self.detect_window, bg=CARD2, fg="#dbeafe", size=11, bold=True
        )
        self.detect_btn.grid(row=0, column=1, sticky="ew", ipady=6)

        # 确认窗状态
        win_card = self._card(outer)
        win_card.pack(fill="x", pady=(0, 10))
        winpad = tk.Frame(win_card, bg=CARD)
        winpad.pack(fill="x", padx=16, pady=10)
        self._label(winpad, "委托确认窗", 10, fg=MUTED, bold=True).pack(side="left")
        self.window_state_var = tk.StringVar(value="未检测")
        self._label(winpad, "", size=10, fg=AMBER, textvariable=self.window_state_var).pack(side="left", padx=(12, 0))
        self._label(winpad, "到点点击：是(&Y)", 10, fg=BLUE, bold=True).pack(side="right")

        # 日志
        log_card = self._card(outer)
        log_card.pack(fill="both", expand=True)
        log_head = tk.Frame(log_card, bg=CARD)
        log_head.pack(fill="x", padx=12, pady=(8, 0))
        self._label(log_head, "运行日志", 9, fg=MUTED, bold=True).pack(side="left")
        self._button(log_head, "清空", self._clear_log, bg=CARD, fg=MUTED, size=8).pack(side="right")
        self.log_text = tk.Text(
            log_card,
            height=9,
            bg="#0a1118",
            fg="#c7d5e2",
            insertbackground=FG,
            relief="flat",
            font=(MONO, 12),
            padx=8,
            pady=6,
            wrap="word",
            state="disabled",
        )
        self.log_text.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.log_text.tag_configure("warn", foreground=AMBER)
        self.log_text.tag_configure("error", foreground="#fca5a5")
        self.log_text.tag_configure("ok", foreground="#86efac")

        footer = self._label(
            outer,
            "时间：启动时自动按北京时间校准（不改系统时钟） · 到点操作：直接向「是(&Y)」按钮发送点击消息",
            8,
            fg="#5f7285",
        )
        footer.pack(fill="x", pady=(6, 0))

    # ------------------------------------------------------------ tick / status
    def _tick(self) -> None:
        if self._closing:
            return
        now = now_ns()
        dt = datetime.fromtimestamp(now / 1e9)
        self.clock_var.set(dt.strftime("%H:%M:%S.") + f"{dt.microsecond // 1000:03d}")
        weekday = "一二三四五六日"[dt.weekday()]
        self.date_var.set(dt.strftime("%Y-%m-%d") + f"  周{weekday}")
        if self.countdown_state == "idle":
            self.countdown_var.set("--")
            self.countdown_label.configure(fg=BLUE)
            self.target_hint_var.set("启动后显示剩余秒数" if self.target_ns else "尚未设定目标")
        elif self.countdown_state == "zero":
            self.countdown_var.set("0.000 秒")
            self.countdown_label.configure(fg=RED)
            if self.target_ns:
                tgt = datetime.fromtimestamp(self.target_ns / 1e9)
                self.target_hint_var.set("目标 " + tgt.strftime("%H:%M:%S.") + f"{tgt.microsecond // 1000:03d}")
            else:
                self.target_hint_var.set("已清零")
        else:
            rem = (self.target_ns - now) if self.target_ns else 0
            if rem <= 0:
                self.countdown_var.set("0.000 秒")
                self.countdown_label.configure(fg=RED)
            else:
                self.countdown_var.set(f"{rem/1e9:.3f} 秒")
                self.countdown_label.configure(fg=RED if rem <= 10_000_000_000 else BLUE)
            if self.target_ns:
                tgt = datetime.fromtimestamp(self.target_ns / 1e9)
                self.target_hint_var.set("目标 " + tgt.strftime("%H:%M:%S.") + f"{tgt.microsecond // 1000:03d}")
        self.root.after(10, self._tick)

    def _set_status(self, text: str, kind: str = "idle") -> None:
        colors = {
            "idle": ("#334155", "#dbeafe"),
            "waiting": ("#92400e", "#fef3c7"),
            "checking": ("#075985", "#e0f2fe"),
            "firing": ("#991b1b", "#fee2e2"),
            "done": ("#166534", "#dcfce7"),
            "error": ("#7f1d1d", "#fecaca"),
        }
        bg, fg = colors.get(kind, colors["idle"])
        self.status_label.configure(text=text, bg=bg, fg=fg)

    # ------------------------------------------------------------ time sync
    def start_time_sync(self) -> None:
        """启动时在后台查询北京时间并校准内部时钟；不阻塞窗口显示。"""
        self.time_ready = False
        self.time_status_var.set("时间自检中…")
        self.time_status_label.configure(fg=AMBER)
        self.toggle_btn.configure(state="disabled")
        self._set_status("时间自检中…", "checking")
        threading.Thread(target=self._time_sync_worker, name="beijing-time-sync", daemon=True).start()

    def _time_sync_worker(self) -> None:
        try:
            result = sync_and_apply()
        except Exception as exc:  # 网络/解析异常都不能阻止程序启动
            result = TimeSyncResult(
                ok=False,
                detail=f"自检异常：{exc}",
                checked_at_ns=now_ns(),
            )
        self.events.put({"type": "timesync", "result": result})

    def _on_time_result(self, result: TimeSyncResult) -> None:
        self.time_ready = True
        self.toggle_btn.configure(state="normal")
        if result.ok:
            desc = describe_offset(result.offset_ms)
            self.time_status_var.set(f"{desc} · {result.source}")
            self.time_status_label.configure(fg="#86efac")
            self._append_log(
                f"北京时间自检：{desc}（北京时间 - 本机 = {result.offset_ms:+.0f}ms；"
                f"{result.source}；往返 {result.rtt_ms:.0f}ms；{result.detail}）",
                "ok",
            )
            if self.status_label.cget("text") == "时间自检中…":
                self._set_status("就绪", "idle")
        else:
            self.time_status_var.set("时间自检失败 · 暂用本机时钟（可重启重试）")
            self.time_status_label.configure(fg="#fca5a5")
            self._append_log(f"北京时间自检失败：{result.detail}；暂用本机时钟。", "error")
            self._set_status("校时失败 · 用本机时间", "error")

    def _append_log(self, text: str, level: str = "info") -> None:
        self.log_text.configure(state="normal")
        tag = level if level in ("warn", "error", "ok") else ""
        self.log_text.insert("end", text + "\n", tag)
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 500:
            self.log_text.delete("1.0", f"{lines - 400}.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------ target / window
    def _save_cfg(self) -> None:
        self.cfg["target"] = self.target_var.get().strip()
        save_config(self.cfg)

    def _normalize_history(self, raw) -> list[str]:
        if not isinstance(raw, list):
            return list(DEFAULT_HISTORY)
        out: list[str] = []
        for item in raw:
            parsed = parse_target(str(item))
            if parsed is None:
                continue
            h, m, s, ms = parsed
            text = f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
            if text not in out:
                out.append(text)
        return out[:5]

    def _rounded_now(self) -> None:
        now = datetime.fromtimestamp(now_ns() / 1e9)
        text = now.strftime("%H:%M:%S.000")
        self.target_var.set(text)
        self.target_ns = None
        self.countdown_state = "idle"
        self._append_log(
            f"已填入当前整秒 {text}（不含毫秒）；启动前请手动加 1～2 秒。",
            "warn",
        )
        self._set_status("已取整当前时间", "idle")

    def _render_history(self) -> None:
        for child in self.history_frame.winfo_children():
            child.destroy()
        self.history_buttons = []
        if not self.history:
            self._label(self.history_frame, "暂无历史（输入时间后可存为历史）", 9, fg=MUTED).pack(side="left")
            return
        for text in self.history:
            item = tk.Frame(self.history_frame, bg=CARD)
            item.pack(side="left", padx=(0, 6))
            btn = self._button(
                item,
                text,
                lambda t=text: self._apply_history(t),
                bg=CARD2,
                fg="#dbeafe",
                size=10,
            )
            btn.pack(side="left")
            del_btn = tk.Button(
                item,
                text="×",
                command=lambda t=text: self._delete_history(t),
                bg=CARD2,
                fg="#fca5a5",
                activebackground="#3f1d1d",
                activeforeground=RED,
                relief="flat",
                bd=0,
                padx=4,
                pady=3,
                cursor="hand2",
                font=(FONT, 10, "bold"),
                highlightthickness=0,
            )
            del_btn.pack(side="left", padx=(2, 0))
            self.history_buttons.append(btn)
            self.history_buttons.append(del_btn)

    def _apply_history(self, text: str) -> None:
        self.target_var.set(text)
        self._apply_target()

    def _save_history(self) -> None:
        parsed = parse_target(self.target_var.get().strip())
        if parsed is None:
            self._append_log("当前目标格式无效，不能存为历史。", "error")
            return
        h, m, s, ms = parsed
        text = f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
        if text in self.history:
            self.history.remove(text)
        self.history.insert(0, text)
        self.history = self.history[:5]
        self.cfg["history"] = self.history
        save_config(self.cfg)
        self._render_history()
        self._append_log(f"已把 {text} 存入历史，之后可直接点击跳转。", "ok")

    def _delete_history(self, text: str) -> None:
        if text not in self.history:
            return
        self.history.remove(text)
        self.cfg["history"] = self.history
        save_config(self.cfg)
        self._render_history()
        self._append_log(f"已删除历史 {text}。", "warn")

    def _apply_target(self) -> bool:
        text = self.target_var.get().strip()
        if parse_target(text) is None:
            self._append_log("目标时间格式无效，应为 HH:MM:SS.mmm，例如 09:30:00.000", "error")
            self._set_status("目标格式错误", "error")
            return False
        now = now_ns()
        target = target_epoch_ns(text, now)
        if target is None:
            self._append_log(f"目标 {text} 今天已经过去，请重新设定。", "error")
            self._set_status("目标已过", "error")
            return False
        if target - now < 800_000_000:
            self._append_log("目标距现在不足 0.8 秒，请至少提前 1 秒设定。", "error")
            self._set_status("目标太近", "error")
            return False
        self.target_ns = target
        self.countdown_state = "idle"
        self.cfg["target"] = text
        save_config(self.cfg)
        self._append_log(f"已设定目标：{text}（今天）距离 {(target-now)/1e9:.3f}s", "ok")
        self._set_status("目标已设定", "idle")
        return True

    def _find_and_log_window(self) -> winutil.WindowInfo | None:
        info = find_confirm_window()
        if info is None:
            self.confirm_info = None
            self.confirm_button = None
            self.window_state_var.set("未找到（请先打开委托确认窗）")
            self._append_log("未找到 xiadan.exe 的「委托确认」窗口。", "error")
            self._set_status("未找到确认窗", "error")
            return None
        button = winutil.find_confirm_button(info.hwnd)
        if button is None:
            self.confirm_info = info
            self.confirm_button = None
            self.window_state_var.set("✓ 找到确认窗，但没找到「是(&Y)」按钮")
            self._append_log("找到确认窗，但无法定位「是(&Y)」按钮。", "error")
            self._set_status("未找到是(Y)", "error")
            return None
        self.confirm_info = info
        self.confirm_button = button
        self.window_state_var.set(
            f"✓ 0x{info.hwnd:X} · {info.process} · 按钮 {button.title!r}"
        )
        self._append_log(
            f"找到确认窗 0x{info.hwnd:X}（{info.process}, pid={info.pid}, "
            f"{info.width}×{info.height}），按钮 0x{button.hwnd:X} {button.title!r}",
            "ok",
        )
        self._set_status("已找到确认按钮", "done")
        return info

    def detect_window(self) -> bool:
        if self.scheduler and self.scheduler.is_alive():
            self._append_log("任务运行中不能检测，请先停止。", "warn")
            self._set_status("任务运行中", "waiting")
            return False
        self._set_status("检测中…", "checking")
        self.root.update_idletasks()
        return self._find_and_log_window() is not None

    # ------------------------------------------------------------ start / stop
    def arm(self) -> None:
        if self.scheduler and self.scheduler.is_alive():
            return
        if not self.time_ready:
            self._append_log("正在与北京时间对时，请稍候再启动。", "warn")
            self._set_status("时间自检中", "checking")
            return
        if not self._apply_target():
            return
        target = self.target_ns
        if target is None:
            return
        if target - now_ns() < 1_500_000_000:
            self._append_log("距离目标不足 1.5 秒，请重新设定。", "error")
            self._set_status("目标太近", "error")
            return
        info = find_confirm_window()
        if info is None:
            self._append_log("未找到「委托确认」窗口，请先打开确认弹窗。", "error")
            self.window_state_var.set("未找到（请先打开委托确认窗）")
            self._set_status("未找到确认窗", "error")
            return
        button = winutil.find_confirm_button(info.hwnd)
        if button is None:
            self._append_log("确认窗里没有找到「是(&Y)」按钮，无法启动。", "error")
            self.window_state_var.set("未找到「是(&Y)」按钮")
            self._set_status("未找到是(Y)", "error")
            return
        self.confirm_info = info
        self.confirm_button = button
        self.window_state_var.set(f"✓ 0x{info.hwnd:X} · {info.process} · 按钮 {button.title!r}")
        self._save_cfg()
        cfg = ScheduleConfig(
            target_ns=target,
            dialog_hwnd=info.hwnd,
            button_hwnd=button.hwnd,
            confirm_pid=info.pid,
            target_process=info.process,
            log_dir=str(LOG_DIR),
        )
        self.scheduler = Scheduler(cfg, self.events)
        self.countdown_state = "running"
        self._set_controls_enabled(False)
        self._update_toggle(True)
        self._set_status("已启动 · 等待", "waiting")
        self._append_log(
            "已启动：确认窗 0x%X / 按钮 0x%X，目标 %s，到点点击「是(&Y)」" % (
                info.hwnd,
                button.hwnd,
                datetime.fromtimestamp(target / 1e9).strftime("%H:%M:%S.%f")[:-3],
            ),
            "ok",
        )
        self.scheduler.start()

    def _toggle_run(self) -> None:
        if self.scheduler and self.scheduler.is_alive():
            self.stop()
        else:
            self.arm()

    def _update_toggle(self, running: bool) -> None:
        if running:
            self.toggle_btn.configure(
                text="■  停止  ·  再点一次取消",
                bg=RED_DARK,
                activebackground=RED_DARK,
            )
        else:
            self.toggle_btn.configure(
                text="▶  启动  ·  Ctrl+Alt+B",
                bg=ACCENT_DARK,
                activebackground=ACCENT_DARK,
            )

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        # 启动/停止始终可点：运行中再点一次就是停止
        self.toggle_btn.configure(state="normal")
        self.detect_btn.configure(state=state)
        self.target_entry.configure(state=state)
        self.rounded_now_btn.configure(state=state)
        self.history_save_btn.configure(state=state)
        for w in self.history_buttons:
            w.configure(state=state)

    def stop(self) -> None:
        if self.scheduler and self.scheduler.is_alive():
            self._append_log("停止：正在取消任务…", "warn")
            self._set_status("停止中…", "error")
            self.scheduler.cancel()
        else:
            self._set_status("就绪", "idle")

    # ------------------------------------------------------------ events
    def _poll_events(self) -> None:
        if self._closing:
            return
        try:
            while True:
                self._handle_event(self.events.get_nowait())
        except queue.Empty:
            pass
        self.root.after(30, self._poll_events)

    def _handle_event(self, ev: dict) -> None:
        typ = ev.get("type")
        if typ == "log":
            self._append_log(ev.get("text", ""), ev.get("level", "info"))
        elif typ == "state":
            kind = {"waiting": "waiting", "firing": "firing", "retrying": "checking", "done": "done"}.get(
                ev.get("state"), "waiting"
            )
            self._set_status(ev.get("text", ""), kind)
        elif typ == "fired":
            self._set_status(f"已按 Y {ev.get('err_ms', 0.0):+.2f}ms", "done")
        elif typ == "timesync":
            self._on_time_result(ev.get("result"))
        elif typ == "hotkey":
            if ev.get("action") == "arm":
                self.arm()
            elif ev.get("action") == "stop":
                self.stop()
        elif typ == "hotkey_error":
            self._append_log(ev.get("text", ""), "warn")
        elif typ == "done":
            self._on_scheduler_done(bool(ev.get("ok")), ev.get("message", ""))
        elif typ == "error":
            self._append_log(ev.get("text", ""), "error")

    def _on_scheduler_done(self, ok: bool, message: str) -> None:
        self.scheduler = None
        self.countdown_state = "zero"
        self._set_controls_enabled(True)
        self._update_toggle(False)
        self._set_status(("完成" if ok else "未执行") + (f" · {message}" if message else ""), "done" if ok else "error")

    # ------------------------------------------------------------ close
    def _silent_confirm(self, title: str, message: str) -> bool:
        """无声音的确认框（不使用系统 messagebox）。"""
        top = tk.Toplevel(self.root)
        top.title(title)
        top.configure(bg=BG)
        top.resizable(False, False)
        top.transient(self.root)
        result = {"ok": False}

        body = tk.Frame(top, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=18)
        self._label(body, "⚠", 22, fg=AMBER).pack(anchor="w")
        self._label(body, message, 10, fg=FG, wraplength=360, justify="left").pack(anchor="w", pady=(8, 16))
        row = tk.Frame(body, bg=BG)
        row.pack(anchor="e")

        def close(value: bool) -> None:
            result["ok"] = value
            top.destroy()

        self._button(row, "返回", lambda: close(False), bg=CARD2, fg=FG, size=10).pack(side="left", padx=(0, 8))
        self._button(row, "退出", lambda: close(True), bg=RED_DARK, fg="white", size=10, bold=True).pack(side="left")
        top.protocol("WM_DELETE_WINDOW", lambda: close(False))
        top.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - top.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - top.winfo_height()) // 2
        top.geometry(f"+{max(0, x)}+{max(0, y)}")
        top.grab_set()
        top.focus_force()
        top.wait_window()
        return result["ok"]

    def _on_close(self) -> None:
        if self.scheduler and self.scheduler.is_alive():
            if not self._silent_confirm("任务运行中", "定时任务还在等待，退出会取消任务。确定退出？"):
                return
            self.scheduler.cancel()
            time.sleep(0.05)
        self._closing = True
        self._save_cfg()
        try:
            self.hotkeys.stop()
        except Exception:
            pass
        self.root.destroy()


def main() -> int:
    winutil.set_dpi_awareness()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    app = App(root)
    app._append_log("启动完成。请先打开委托确认窗，点“检测窗口”，输入时间后直接启动。", "ok")
    app._append_log(f"日志目录：{LOG_DIR}")
    app.start_time_sync()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
