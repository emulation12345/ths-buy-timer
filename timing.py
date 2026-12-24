"""毫秒级等待与时间格式化。"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta

# 北京时间自检得到的内部偏移：校准时间 = 本机 time.time_ns() + offset。
# 只影响本工具，不修改 Windows 系统时钟。
_OFFSET_NS = 0
_OFFSET_LOCK = threading.Lock()


def set_clock_offset_ns(offset_ns: int) -> None:
    global _OFFSET_NS
    with _OFFSET_LOCK:
        _OFFSET_NS = int(offset_ns)


def get_clock_offset_ns() -> int:
    with _OFFSET_LOCK:
        return _OFFSET_NS


def now_ns() -> int:
    """当前的北京时间（epoch ns，已应用启动自检得到的偏移）。"""
    return time.time_ns() + get_clock_offset_ns()


def fmt_clock(ns: int | None = None) -> str:
    if ns is None:
        ns = now_ns()
    dt = datetime.fromtimestamp(ns / 1e9)
    return dt.strftime("%H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def fmt_datetime(ns: int | None = None) -> str:
    if ns is None:
        ns = now_ns()
    dt = datetime.fromtimestamp(ns / 1e9)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def fmt_delta(ns: int) -> str:
    sign = "-" if ns < 0 else ""
    ns = abs(int(ns))
    total_ms = ns // 1_000_000
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    m = (total_s // 60) % 60
    h = total_s // 3600
    return f"{sign}{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


_TARGET_RE = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})(?:[.,](\d{1,3}))?\s*$")


def parse_target(text: str) -> tuple[int, int, int, int] | None:
    """解析 HH:MM:SS.mmm，返回 (h, m, s, ms)。"""
    m = _TARGET_RE.match(text or "")
    if not m:
        return None
    h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
    frac = m.group(4) or "0"
    ms = int(frac.ljust(3, "0"))
    if not (0 <= h <= 23 and 0 <= mi <= 59 and 0 <= s <= 59 and 0 <= ms <= 999):
        return None
    return h, mi, s, ms


def target_epoch_ns(text: str, now_ns: int | None = None) -> int | None:
    """把“今天 HH:MM:SS.mmm”转换为 epoch ns；目标已过则返回 None。"""
    parsed = parse_target(text)
    if parsed is None:
        return None
    if now_ns is None:
        now_ns = globals()["now_ns"]()
    h, mi, s, ms = parsed
    now = datetime.fromtimestamp(now_ns / 1e9)
    dt = now.replace(hour=h, minute=mi, second=s, microsecond=ms * 1000)
    target = int(dt.timestamp() * 1e9)
    if target <= now_ns:
        return None
    return target


def next_whole_minute_text(now: datetime | None = None) -> str:
    now = now or datetime.fromtimestamp(globals()["now_ns"]() / 1e9)
    nxt = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
    return nxt.strftime("%H:%M:%S.000")


def wait_until(target_ns: int, abort: threading.Event, spin_ns: int = 2_000_000) -> bool:
    """等待 perf_counter_ns 目标值；返回 False 表示被取消。

    前段用短睡，最后 2ms 忙等，避免 Windows 默认定时器粒度带来的 15ms 误差。
    """
    while True:
        if abort.is_set():
            return False
        rem = target_ns - time.perf_counter_ns()
        if rem <= 0:
            return True
        if rem > 60_000_000:
            time.sleep(min(0.03, (rem - 20_000_000) / 1e9))
        elif rem > 8_000_000:
            time.sleep(0.001)
        elif rem > spin_ns:
            time.sleep(0.0003)
        # 最后 2ms 纯自旋


def wait_event_or_timeout(abort: threading.Event, seconds: float) -> bool:
    """可取消的 sleep；返回 False 表示取消。"""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if abort.wait(0.01):
            return False
    return not abort.is_set()
