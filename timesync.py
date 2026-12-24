"""启动时的北京时间自检与自动校准。

只调整本工具内部的时间偏移（time.time_ns() + offset），不修改 Windows 系统时钟，
也不需要管理员权限。优先用 SNTP（毫秒级、取往返延迟最短的样本），失败时回退到
HTTP 毫秒时间接口。返回的 offset 含义：北京时间 - 本机时间。
"""

from __future__ import annotations

import json
import socket
import struct
import time
import urllib.request
from dataclasses import dataclass

import timing

NTP_DELTA = 2208988800  # 1900-01-01 到 1970-01-01 的秒数
NTP_SERVERS = ("ntp.aliyun.com", "ntp.tencent.com", "cn.pool.ntp.org")
HTTP_TIME_URL = "http://f.m.suning.com/api/ct.do"
MAX_ABS_OFFSET_NS = 12 * 3600 * 1_000_000_000  # 超过 12 小时视为异常数据


@dataclass
class TimeSyncResult:
    ok: bool
    offset_ms: float = 0.0
    source: str = ""
    rtt_ms: float = 0.0
    detail: str = ""
    checked_at_ns: int = 0


def _ntp_to_ns(sec: int, frac: int) -> int:
    return (sec - NTP_DELTA) * 1_000_000_000 + ((frac * 1_000_000_000) >> 32)


def _ntp_sample(host: str, timeout: float = 0.9) -> tuple[int, int] | None:
    """返回 (offset_ns, delay_ns)，offset = 服务器 - 本机。"""
    try:
        infos = socket.getaddrinfo(host, 123, socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return None
    if not infos:
        return None
    ip = infos[0][4][0]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    packet = b"\x1b" + b"\x00" * 47  # LI=0, VN=3, Mode=3 (client)
    t1 = time.time_ns()
    try:
        sock.sendto(packet, (ip, 123))
        data, _addr = sock.recvfrom(48)
        t4 = time.time_ns()
    except OSError:
        return None
    finally:
        sock.close()
    if len(data) < 48:
        return None
    leap = (data[0] >> 6) & 0x03
    mode = data[0] & 0x07
    stratum = data[1]
    if leap == 3 or mode != 4 or stratum == 0 or stratum >= 16:
        return None
    sec2, frac2 = struct.unpack("!II", data[32:40])  # 服务器接收时间 t2
    sec3, frac3 = struct.unpack("!II", data[40:48])  # 服务器发送时间 t3
    t2 = _ntp_to_ns(sec2, frac2)
    t3 = _ntp_to_ns(sec3, frac3)
    if t2 <= 0 or t3 <= 0:
        return None
    delay = (t4 - t1) - (t3 - t2)
    if delay < -20_000_000 or delay > 2_000_000_000:
        return None
    offset = ((t2 - t1) + (t3 - t4)) // 2
    return offset, delay


def _http_sample(timeout: float = 2.5) -> tuple[int, int] | None:
    """苏宁 HTTP 毫秒时间接口；返回 (offset_ns, rtt_ns)。"""
    req = urllib.request.Request(
        HTTP_TIME_URL,
        headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache", "Connection": "close"},
    )
    t1 = time.time_ns()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2048)
        t4 = time.time_ns()
    except Exception:
        return None
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        server_ms = int(data["currentTime"])
    except Exception:
        return None
    if server_ms <= 0:
        return None
    offset = server_ms * 1_000_000 - (t1 + t4) // 2
    return offset, t4 - t1


def sync_and_apply() -> TimeSyncResult:
    """查询北京时间并立即应用内部校准偏移。"""
    checked_at = time.time_ns()
    samples: list[tuple[int, int, str]] = []  # (rtt, offset, source)

    for host in NTP_SERVERS:
        sample = _ntp_sample(host, timeout=0.9)
        if sample is not None:
            offset, delay = sample
            samples.append((max(delay, 0), offset, f"NTP {host}"))
        if len(samples) >= 2:
            break

    if samples:
        samples.sort(key=lambda x: x[0])
        # 多个样本互相核对：若离散超过 1 秒，只保留最接近中位数且 RTT 最短的
        offsets = sorted(s[1] for s in samples)
        median = offsets[len(offsets) // 2]
        close = [s for s in samples if abs(s[1] - median) <= 1_000_000_000]
        chosen = min(close, key=lambda x: x[0]) if close else samples[0]
        rtt_ns, offset_ns, source = chosen
        detail = f"{len(samples)} 个样本"
    else:
        http_samples: list[tuple[int, int]] = []
        for _ in range(2):
            sample = _http_sample(timeout=2.5)
            if sample is not None:
                http_samples.append(sample)
        if not http_samples:
            return TimeSyncResult(
                ok=False,
                detail="NTP 与 HTTP 时间源均不可用（请检查网络或防火墙）",
                checked_at_ns=checked_at,
            )
        http_samples.sort(key=lambda x: x[0])
        offset_ns, rtt_ns = http_samples[0]
        source = "苏宁 HTTP 毫秒接口"
        detail = f"{len(http_samples)} 个样本"

    if abs(offset_ns) > MAX_ABS_OFFSET_NS:
        return TimeSyncResult(
            ok=False,
            offset_ms=offset_ns / 1e6,
            source=source,
            rtt_ms=rtt_ns / 1e6,
            detail="校准偏差超过 12 小时，疑似时间源异常，已拒绝",
            checked_at_ns=checked_at,
        )

    timing.set_clock_offset_ns(offset_ns)
    return TimeSyncResult(
        ok=True,
        offset_ms=offset_ns / 1e6,
        source=source,
        rtt_ms=max(rtt_ns, 0) / 1e6,
        detail=detail,
        checked_at_ns=checked_at,
    )


def describe_offset(offset_ms: float) -> str:
    """offset = 北京时间 - 本机时间。"""
    if abs(offset_ms) < 1:
        return "本机时间与北京时间一致"
    if offset_ms < 0:
        return f"本机时钟偏快 {abs(offset_ms):.0f}ms，已自动校准"
    return f"本机时钟偏慢 {offset_ms:.0f}ms，已自动校准"
