"""各 provider 共用的模型请求自动重试参数。

只负责「等多久、最多几次、网关建议等多久」以及 retry_start / retry_end 观测事件整理；
可重试分类的单一权威在 ``errors.py`` 的 ``_retryable_hint`` / ``_anthropic_retryable_hint``，
provider 只透传其结构化结论。重试只发生在向调用方产出首个内容事件之前，
并受回合共享的模型恢复预算约束。
"""
from __future__ import annotations

import math
import os
import re
import time
from collections.abc import Iterator, Mapping
from datetime import datetime, timezone

from boss_harness.models.types import StreamEvent

#: 单次退避的上限（秒）。
MAX_RETRY_DELAY_SECONDS = 8.0
DEFAULT_RETRY_ATTEMPTS = 3
DEFAULT_RETRY_BASE_MS = 500
_MIN_RETRY_ATTEMPTS = 1
_MAX_RETRY_ATTEMPTS = 10
#: 退避基数的上限：无 Retry-After 时 ``retry_delay`` 已把单次等待封顶 8 秒，更大的基数行为完全相同；
#: 不设上界时，超出浮点范围的十进制整数会让 ``base_ms / 1000.0`` 抛 OverflowError。
_MAX_RETRY_BASE_MS = 8000

#: 网关头与环境变量可被外部改写。``int()`` / ``float()`` 的接受集合随 Unicode 版本
#: 扩大（3.14 的 Unicode 16.0 新增 Garay 等十进制数字，``int("\U00010D44") == 4``），
#: 同一文本不能在版本间得出不同结论；先按 ASCII 文法固定，再做范围与有限性检查。
_ASCII_INT = re.compile(r"[+-]?[0-9]+\Z")
_ASCII_FLOAT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_HTTP_DATE_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}
_DAYS_PATTERN = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
_LONG_DAYS_PATTERN = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_MONTHS_PATTERN = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
_IMF_FIXDATE = re.compile(
    rf"{_DAYS_PATTERN}, (?P<day>[0-9]{{2}}) (?P<month>{_MONTHS_PATTERN}) "
    r"(?P<year>[0-9]{4}) (?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):"
    r"(?P<second>[0-9]{2}) GMT"
)
_RFC850_DATE = re.compile(
    rf"{_LONG_DAYS_PATTERN}, (?P<day>[0-9]{{2}})-(?P<month>{_MONTHS_PATTERN})-"
    r"(?P<year>[0-9]{2}) (?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):"
    r"(?P<second>[0-9]{2}) GMT"
)
_ASCTIME_DATE = re.compile(
    rf"{_DAYS_PATTERN} (?P<month>{_MONTHS_PATTERN}) (?P<day> [0-9]|[0-9]{{2}}) "
    r"(?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):(?P<second>[0-9]{2}) "
    r"(?P<year>[0-9]{4})"
)


def retry_settings_from_environment(
    environ: Mapping[str, str] | None = None,
) -> tuple[int, float, bool]:
    """返回 (重试次数, 基础退避秒, 显式值是否原样生效)。

    正常启动与自检共用这一解析：未设置、为空或只有空白按默认且视为有效；不是整数时回退
    默认值，越界或负数收敛到边界。后两种情况第三项为 False，供启动自检提示，
    但启动行为与旧实现一致，不额外失败。
    """
    source = os.environ if environ is None else environ
    adjusted = False

    raw_attempts = source.get("BOSS_HARNESS_RETRY_ATTEMPTS")
    if raw_attempts is None or not raw_attempts.strip():
        attempts = DEFAULT_RETRY_ATTEMPTS
    else:
        try:
            if _ASCII_INT.fullmatch(raw_attempts.strip()) is None:
                raise ValueError
            attempts = int(raw_attempts)
        except ValueError:
            attempts = DEFAULT_RETRY_ATTEMPTS
            adjusted = True
        else:
            bounded = max(_MIN_RETRY_ATTEMPTS, min(attempts, _MAX_RETRY_ATTEMPTS))
            adjusted = adjusted or bounded != attempts
            attempts = bounded

    raw_base_ms = source.get("BOSS_HARNESS_RETRY_BASE_MS")
    if raw_base_ms is None or not raw_base_ms.strip():
        base_ms = DEFAULT_RETRY_BASE_MS
    else:
        try:
            if _ASCII_INT.fullmatch(raw_base_ms.strip()) is None:
                raise ValueError
            base_ms = int(raw_base_ms)
        except ValueError:
            base_ms = DEFAULT_RETRY_BASE_MS
            adjusted = True
        else:
            bounded = max(0, min(base_ms, _MAX_RETRY_BASE_MS))
            adjusted = adjusted or bounded != base_ms
            base_ms = bounded

    return attempts, base_ms / 1000.0, adjusted


def retry_settings() -> tuple[int, float]:
    """重试次数与基础退避；可用 BOSS_HARNESS_RETRY_ATTEMPTS / _BASE_MS 覆盖。"""
    attempts, base_delay, _ = retry_settings_from_environment()
    return attempts, base_delay


def retry_delay(base_delay: float, attempt: int, retry_after: float | None) -> float | None:
    """退避时长：Retry-After 是最小等待时间，超过本地上限时返回 None 停止自动重试。"""
    if retry_after is not None:
        if retry_after > MAX_RETRY_DELAY_SECONDS:
            return None
        return max(0.0, retry_after)
    return min(base_delay * (2 ** (attempt - 1)), MAX_RETRY_DELAY_SECONDS)


def _http_date_timestamp(text: str, current: datetime) -> datetime | None:
    rfc850 = False
    match = _IMF_FIXDATE.fullmatch(text)
    if match is None:
        match = _ASCTIME_DATE.fullmatch(text)
    if match is None:
        match = _RFC850_DATE.fullmatch(text)
        rfc850 = match is not None
    if match is None:
        return None
    if rfc850:
        year = current.year - current.year % 100 + int(match["year"])
        candidate = (year, _HTTP_DATE_MONTHS[match["month"]], int(match["day"]),
                     int(match["hour"]), int(match["minute"]), int(match["second"]))
        now_key = (current.year, current.month, current.day, current.hour,
                   current.minute, current.second)
        if candidate > (current.year + 50, *now_key[1:]):
            year -= 100
    else:
        year = int(match["year"])
    try:
        return datetime(
            year,
            _HTTP_DATE_MONTHS[match["month"]],
            int(match["day"]),
            int(match["hour"]),
            int(match["minute"]),
            int(match["second"]),
            tzinfo=timezone.utc,
        )
    except (ValueError, OverflowError):
        return None


def _http_date_seconds(text: str, now: float) -> float | None:
    """把 HTTP-date 换算为等待秒数；接受纪元秒 ``now`` 便于测试注入。

    绝对日期只能对照墙钟理解，故调用方默认传入 ``time.time()``；若系统时钟倒退，
    目标时间可能落在当前时刻之前，这里以 ``max(0.0, ...)`` 夹成 0 秒（已知行为）。
    """
    try:
        if not math.isfinite(now):
            return None
        current = datetime.fromtimestamp(now, timezone.utc)
    except (OverflowError, OSError, TypeError, ValueError):
        return None
    target = _http_date_timestamp(text, current)
    if target is None:
        return None
    return max(0.0, (target - current).total_seconds())


def retry_after_seconds(exc: object, *, now: float | None = None) -> float | None:
    """读 SDK 状态错误上的 Retry-After / Retry-After-Ms 头；支持非负秒数与 HTTP-date。

    数值秒数用相对时长，不依赖系统时钟。HTTP-date 是绝对时间，分支使用墙钟
    ``time.time()``（仅供测试通过 ``now`` 注入纪元秒基准）；系统时钟倒退时等待
    会被夹成 0 秒，不与「Retry-After 是最小等待时间」的契约一致，这是已知行为。
    """
    headers = getattr(exc, "response", None)
    headers = getattr(headers, "headers", None)
    if headers is None:
        return None
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        raw = headers.get(name)
        if not raw:
            continue
        text = str(raw).strip()
        if _ASCII_FLOAT.fullmatch(text) is None:
            if name == "retry-after":
                seconds = _http_date_seconds(text, time.time() if now is None else now)
                if seconds is not None:
                    return seconds
            continue
        try:
            seconds = float(text) * scale
        except ValueError:
            continue
        # 网关头可被上游或代理改写：``float`` 接受 ``nan`` / ``inf`` / ``1e309``，
        # 非有限值会让 ``min`` / ``max`` 的夹取顺序失真，负数则被夹成 0——两者都会
        # 变成 0 毫秒或封顶等待。统一视为无效，回退指数退避。
        if not math.isfinite(seconds) or seconds < 0:
            continue
        return seconds
    return None


def retry_start_event(next_attempt: int, attempts: int, delay: float, message: str) -> StreamEvent:
    """退避等待开始前发给调用方的观测事件；不携带任何内容，也不改变重试判定。"""
    return StreamEvent(type="retry_start", attempt=next_attempt, max_attempts=attempts,
                       delay_ms=max(0, int(round(delay * 1000))), error=message or "模型请求失败")


def retry_aborted_before_attempt_event(attempt: int) -> StreamEvent:
    """退避等待中被取消：本段重试以取消收尾，即将发起的那次尝试并未发出。"""
    return StreamEvent(type="retry_end", attempt=attempt, reason="aborted",
                       error=f"已在退避等待中停止，第 {attempt} 次尝试未发起")


def retry_aborted_before_attempt(event: StreamEvent) -> bool:
    """识别「退避中取消、下一次尝试尚未发起」的固定收尾事件。"""
    return (event.type == "retry_end" and type(event.attempt) is int and event.attempt > 0
            and event.reason == "aborted"
            and event.error == f"已在退避等待中停止，第 {event.attempt} 次尝试未发起")


def retry_failure_message(attempt: int, previous_error: str, current_error: str) -> str:
    """把 retry_start 的尝试序号、上次失败原因与终止异常整理为一条可审计说明。"""
    previous = (previous_error or "").strip()
    current = (current_error or "").strip()
    if attempt <= 0 or not previous:
        return current
    prefix = f"第 {attempt} 次重试（上次失败：{previous}）"
    return f"{prefix}，终止原因：{current}" if current else prefix


def with_retry_outcome(events: Iterator[StreamEvent]) -> Iterator[StreamEvent]:
    """在一段已发过 retry_start 的流里补一条 retry_end。

    首个非错误事件即视为重试成功；错误事件（含取消）先补失败的 retry_end 再原样转出。
    补发时带上最近一次 retry_start 的 attempt，并把其失败说明与终止原因合并进
    ``retry_end.error``（成功时保持空串）。provider 已自行产出 retry_end（如退避中取消）
    时不再重复补发。没有发生重试的流不会多出任何事件；调用方提前关闭流时这里无法再产出
    事件，由回合执行器负责收尾。
    """
    try:
        yield from _retry_outcome(events)
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()


def _retry_outcome(events: Iterator[StreamEvent]) -> Iterator[StreamEvent]:
    pending = 0
    pending_error = ""
    for event in events:
        if event.type == "retry_start":
            pending = event.attempt
            pending_error = event.error
        elif event.type == "retry_end":
            pending = 0
            pending_error = ""
        elif pending:
            failed = event.type == "error"
            yield StreamEvent(
                type="retry_end", attempt=pending,
                reason=(event.reason or "error") if failed else "success",
                error=retry_failure_message(pending, pending_error, event.error) if failed else "",
            )
            pending = 0
            pending_error = ""
        yield event
