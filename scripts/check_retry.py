#!/usr/bin/env python3
"""核对模型重试的退避上限、环境解析与观测事件边界。

retry.py 只决定「等多久、最多几次」：环境变量去空白后按 ASCII 十进制解析并在 1–10 与
0–8000 基数内收敛；网关 Retry-After 是最小等待时间，超过本机 8 秒上限时返回 None 停止
自动重试，未超限则按该值等待；数值头之外也解析标准 HTTP-date（IMF-fixdate、RFC 850 与
asctime），过去或当前夹到 0，超过 8 秒同样停止；非 ASCII 数字、非有限值与负数视为无效并
回退指数退避；观测事件只带次数、毫秒与错误说明，retry_end 在首个非错误事件补成功、
在错误事件补失败。
任一放宽都会让等待无界或让观测事件与真实尝试次数不符，因此静态固定，并用
行为对照核对解析、退避与事件补发。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/retry.py"
USER_GUIDE = "docs/USER_GUIDE.md"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.models.retry import (  # noqa: E402
    MAX_RETRY_DELAY_SECONDS,
    _MAX_RETRY_BASE_MS,
    retry_aborted_before_attempt,
    retry_aborted_before_attempt_event,
    retry_after_seconds,
    retry_delay,
    retry_failure_message,
    retry_settings_from_environment,
    retry_start_event,
    with_retry_outcome,
)
from boss_harness.models.types import StreamEvent  # noqa: E402

CONSTANT_FRAGMENTS = (
    "MAX_RETRY_DELAY_SECONDS = 8.0\n",
    "DEFAULT_RETRY_ATTEMPTS = 3\n",
    "DEFAULT_RETRY_BASE_MS = 500\n",
    "_MIN_RETRY_ATTEMPTS = 1\n",
    "_MAX_RETRY_ATTEMPTS = 10\n",
    "_MAX_RETRY_BASE_MS = 8000\n",
    "_ASCII_INT = re.compile(",
    "_ASCII_FLOAT = re.compile(",
    "_HTTP_DATE_MONTHS = {",
    "_IMF_FIXDATE = re.compile(",
    "_RFC850_DATE = re.compile(",
    "_ASCTIME_DATE = re.compile(",
)
ENV_FRAGMENTS = (
    "def retry_settings_from_environment(",
    "source = os.environ if environ is None else environ",
    "adjusted = False",
    'raw_attempts = source.get("BOSS_HARNESS_RETRY_ATTEMPTS")',
    "if raw_attempts is None or not raw_attempts.strip():",
    "attempts = DEFAULT_RETRY_ATTEMPTS",
    "if _ASCII_INT.fullmatch(raw_attempts.strip()) is None:",
    "attempts = int(raw_attempts)",
    "except ValueError:",
    "adjusted = True",
    "bounded = max(_MIN_RETRY_ATTEMPTS, min(attempts, _MAX_RETRY_ATTEMPTS))",
    "adjusted = adjusted or bounded != attempts",
    'raw_base_ms = source.get("BOSS_HARNESS_RETRY_BASE_MS")',
    "if _ASCII_INT.fullmatch(raw_base_ms.strip()) is None:",
    "bounded = max(0, min(base_ms, _MAX_RETRY_BASE_MS))",
    "return attempts, base_ms / 1000.0, adjusted",
    "def retry_settings() -> tuple[int, float]:",
    "attempts, base_delay, _ = retry_settings_from_environment()",
    "return attempts, base_delay",
)
DELAY_FRAGMENTS = (
    "def retry_delay(base_delay: float, attempt: int, retry_after: float | None) -> float | None:",
    "if retry_after is not None:",
    "if retry_after > MAX_RETRY_DELAY_SECONDS:",
    "return None",
    "return max(0.0, retry_after)",
    "return min(base_delay * (2 ** (attempt - 1)), MAX_RETRY_DELAY_SECONDS)",
)
HEADER_FRAGMENTS = (
    "def retry_after_seconds(exc: object, *, now: float | None = None) -> float | None:",
    'headers = getattr(exc, "response", None)',
    'headers = getattr(headers, "headers", None)',
    "if headers is None:",
    'for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):',
    "raw = headers.get(name)",
    "if not raw:",
    "continue",
    "text = str(raw).strip()",
    "if _ASCII_FLOAT.fullmatch(text) is None:",
    'if name == "retry-after":',
    "seconds = _http_date_seconds(text, time.time() if now is None else now)",
    "if seconds is not None:",
    "return seconds",
    "seconds = float(text) * scale",
    "if not math.isfinite(seconds) or seconds < 0:",
    "return seconds",
    "except ValueError:",
    "return None",
)
HTTP_DATE_FRAGMENTS = (
    "def _http_date_timestamp(text: str, current: datetime) -> datetime | None:",
    "match = _IMF_FIXDATE.fullmatch(text)",
    "match = _ASCTIME_DATE.fullmatch(text)",
    "match = _RFC850_DATE.fullmatch(text)",
    "if candidate > (current.year + 50, *now_key[1:]):",
    "year -= 100",
    "tzinfo=timezone.utc,",
    "except (ValueError, OverflowError):",
    "def _http_date_seconds(text: str, now: float) -> float | None:",
    "if not math.isfinite(now):",
    "current = datetime.fromtimestamp(now, timezone.utc)",
    "return max(0.0, (target - current).total_seconds())",
)
EVENT_FRAGMENTS = (
    "def retry_start_event(next_attempt: int, attempts: int, delay: float, message: str) -> StreamEvent:",
    'return StreamEvent(type="retry_start", attempt=next_attempt, max_attempts=attempts,',
    'delay_ms=max(0, int(round(delay * 1000))), error=message or "模型请求失败")',
    "def retry_aborted_before_attempt_event(attempt: int) -> StreamEvent:",
    'return StreamEvent(type="retry_end", attempt=attempt, reason="aborted",',
    'error=f"已在退避等待中停止，第 {attempt} 次尝试未发起")',
    "def retry_aborted_before_attempt(event: StreamEvent) -> bool:",
    'return (event.type == "retry_end" and type(event.attempt) is int and event.attempt > 0',
    'and event.reason == "aborted"',
    'and event.error == f"已在退避等待中停止，第 {event.attempt} 次尝试未发起")',
    "def with_retry_outcome(events: Iterator[StreamEvent]) -> Iterator[StreamEvent]:",
    "yield from _retry_outcome(events)",
    'close = getattr(events, "close", None)',
    "if callable(close):",
    "close()",
    "def _retry_outcome(events: Iterator[StreamEvent]) -> Iterator[StreamEvent]:",
    "pending = 0",
    "pending_error = \"\"",
    'if event.type == "retry_start":',
    "pending = event.attempt",
    "pending_error = event.error",
    'elif event.type == "retry_end":',
    "pending = 0",
    "pending_error = \"\"",
    "elif pending:",
    'failed = event.type == "error"',
    "yield StreamEvent(",
    'type="retry_end", attempt=pending,',
    'reason=(event.reason or "error") if failed else "success",',
    "error=retry_failure_message(pending, pending_error, event.error) if failed else \"\",",
    "pending = 0",
    "pending_error = \"\"",
    "yield event",
)
MODULE_DOC_FRAGMENTS = (
    "可重试分类的单一权威在 ``errors.py`` 的 ``_retryable_hint`` / ``_anthropic_retryable_hint``，",
    "provider 只透传其结构化结论。",
    "绝对日期只能对照墙钟理解，故调用方默认传入 ``time.time()``；若系统时钟倒退，",
    "这里以 ``max(0.0, ...)`` 夹成 0 秒（已知行为）。",
    "HTTP-date 是绝对时间，分支使用墙钟",
    "会被夹成 0 秒，不与「Retry-After 是最小等待时间」的契约一致，这是已知行为。",
    "def retry_failure_message(attempt: int, previous_error: str, current_error: str) -> str:",
)
DOC_FRAGMENTS = (
    (USER_GUIDE, "最多尝试次数，含首次；设为 `1` 即不自动重试"),
    (USER_GUIDE, "未设置、为空或只有空白时使用默认值；不是 ASCII 十进制整数时使用默认值；超出范围时收敛到 1 或 10"),
    (USER_GUIDE, "自动重试的退避基数（毫秒），每次重试翻倍"),
    (USER_GUIDE, "负数按 0 处理"),
    (USER_GUIDE, "超过 8000 按 8000 处理"),
    (USER_GUIDE, "`Retry-After` 是最小等待时间，不是建议值"),
    (USER_GUIDE, "超过本机 8 秒上限时不再等待或自动重试"),
    (USER_GUIDE, "不消耗回合内共享的模型恢复预算"),
    (USER_GUIDE, "服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试"),
    (USER_GUIDE, "不拼接原始头值"),
    (USER_GUIDE, "没有 `Retry-After` 或该头非法时仍按指数退避并封顶 8 秒"),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"模型重试行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _summary(events) -> list[tuple[str, int, str, str]]:
    return [(event.type, event.attempt, event.reason, event.error) for event in events]


class _Response:
    def __init__(self, headers) -> None:
        self.headers = headers


class _Error:
    def __init__(self, headers=None) -> None:
        if headers is not None:
            self.response = _Response(headers)


_NOW = datetime(2026, 12, 18, 14, 49, 34, tzinfo=timezone.utc).timestamp()


def _http_date(offset: int) -> str:
    return formatdate(_NOW + offset, usegmt=True)


class _Source:
    def __init__(self, events) -> None:
        self._events = list(events)
        self.closed = False

    def __iter__(self):
        return iter(self._events)

    def close(self) -> None:
        self.closed = True


def _behavior_checks() -> int:
    checked = 0
    # 环境解析：未设置与空白取默认，边界原样，越界与非整数收敛并标记。
    checked += _expect_value(retry_settings_from_environment({}), (3, 0.5, False), "未设置")
    checked += _expect_value(
        retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": "  "}),
        (3, 0.5, False), "空白次数")
    checked += _expect_value(
        retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": "5"}), (5, 0.5, False),
        "有效次数")
    checked += _expect_value(
        retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": "1"}), (1, 0.5, False),
        "次数下限")
    checked += _expect_value(
        retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": "10"}), (10, 0.5, False),
        "次数上限")
    for raw, expected in (("0", (1, 0.5, True)), ("99", (10, 0.5, True)),
                          ("abc", (3, 0.5, True)), ("3.5", (3, 0.5, True))):
        checked += _expect_value(
            retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": raw}), expected,
            f"次数收敛 {raw}")
    for raw, expected in (("250", (3, 0.25, False)), ("0", (3, 0.0, False)),
                          ("-100", (3, 0.0, True)), ("abc", (3, 0.5, True)),
                          ("8000", (3, 8.0, False)), ("8001", (3, 8.0, True)),
                          ("9" * 400, (3, 8.0, True)), ("-" + "9" * 400, (3, 0.0, True))):
        checked += _expect_value(
            retry_settings_from_environment({"BOSS_HARNESS_RETRY_BASE_MS": raw}), expected,
            f"基数解析 {raw[:8]}")
    checked += _expect_value(
        retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": "5",
                                         "BOSS_HARNESS_RETRY_BASE_MS": "-1"}),
        (5, 0.0, True), "两项独立")

    # 退避：指数增长与 8 秒封顶；Retry-After 未超限时按值（负值归零），超限返回 None。
    checked += _expect_value(retry_delay(0.5, 1, None), 0.5, "首次退避")
    checked += _expect_value(retry_delay(0.5, 3, None), 2.0, "指数退避")
    checked += _expect_value(retry_delay(0.5, 10, None), 8.0, "指数封顶")
    checked += _expect_value(retry_delay(0.5, 1, 2.0), 2.0, "网关优先")
    checked += _expect_value(retry_delay(0.5, 1, 0.0), 0.0, "网关零")
    checked += _expect_value(retry_delay(0.5, 1, 7.999), 7.999, "网关上限内")
    checked += _expect_value(retry_delay(0.5, 1, 8.0), 8.0, "网关上限")
    checked += _expect_value(retry_delay(0.5, 1, 8.001), None, "网关超限边界")
    checked += _expect_value(retry_delay(0.5, 1, 60.0), None, "网关超限停止")
    checked += _expect_value(retry_delay(0.5, 1, -5.0), 0.0, "网关负数")
    checked += _expect_value(retry_delay(0.0, 5, None), 0.0, "零基数")

    # 网关头：毫秒优先于秒，空值与非法值跳过，缺失返回 None。
    checked += _expect_value(retry_after_seconds(object()), None, "无响应对象")
    checked += _expect_value(retry_after_seconds(_Error()), None, "无响应字段")
    checked += _expect_value(retry_after_seconds(_Error({})), None, "无响应头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after-ms": "1500"})), 1.5,
                             "毫秒头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": "2"})), 2.0, "秒头")
    checked += _expect_value(
        retry_after_seconds(_Error({"retry-after-ms": "500", "retry-after": "2"})), 0.5,
        "毫秒优先")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": ""})), None, "空头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": "abc"})), None, "非法头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": " 2 "})), 2.0, "头去空白")
    # 非有限值与负数无效：不得变成 0 毫秒立即重试或 8 秒封顶，统一回退指数退避。
    for raw in ("NaN", "nan", "inf", "-inf", "-5", "1e309", " Infinity "):
        checked += _expect_value(retry_after_seconds(_Error({"retry-after": raw})), None,
                                 f"无效秒头 {raw}")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after-ms": "NaN"})), None,
                             "无效毫秒头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": "0"})), 0.0, "零秒头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": "2.5"})), 2.5,
                             "小数秒头")
    checked += _expect_value(retry_after_seconds(_Error({"retry-after": "1e300"})), 1e300,
                             "有限大值")
    # Unicode 16.0 新增的十进制数字（如 U+10D44）在 3.14 的 int/float 上可解析；
    # 网关头与重试环境变量只接受 ASCII 文法，超集输入在五个版本上一致视为无效。
    for exotic in ("\U00010D44", "４"):
        checked += _expect_value(retry_after_seconds(_Error({"retry-after": exotic})), None,
                                 f"非 ASCII 秒头 {exotic!r}")
        checked += _expect_value(
            retry_settings_from_environment({"BOSS_HARNESS_RETRY_ATTEMPTS": exotic}),
            (3, 0.5, True), f"非 ASCII 次数 {exotic!r}")
        checked += _expect_value(
            retry_settings_from_environment({"BOSS_HARNESS_RETRY_BASE_MS": exotic}),
            (3, 0.5, True), f"非 ASCII 基数 {exotic!r}")

    # HTTP-date：严格按 UTC 计算；过去与当前夹到 0，8 秒内精确，超过 8 秒交给 retry_delay 停止。
    for label, offset, expected_seconds, expected_delay in (
        ("过去", -1, 0.0, 0.0),
        ("当前", 0, 0.0, 0.0),
        ("上限内", 7, 7.0, 7.0),
        ("8 秒边界", 8, 8.0, 8.0),
        ("超过上限", 9, 9.0, None),
        ("远期", 33026, 33026.0, None),
    ):
        raw = _http_date(offset)
        seconds = retry_after_seconds(_Error({"retry-after": raw}), now=_NOW)
        checked += _expect_value(seconds, expected_seconds, f"HTTP-date {label}")
        checked += _expect_value(retry_delay(0.5, 1, seconds), expected_delay,
                                 f"HTTP-date {label} 退避")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "  " + _http_date(8) + "  "}), now=_NOW
        ),
        8.0, "HTTP-date 去首尾空白")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "Friday, 18-Dec-26 14:49:42 GMT"}), now=_NOW
        ),
        8.0, "RFC 850 日期")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "Saturday, 18-Dec-76 14:49:42 GMT"}), now=_NOW
        ),
        0.0, "RFC 850 超过 50 年归入过去")
    far_future_now = datetime(2099, 6, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp()
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "Friday, 01-Jan-00 00:00:00 GMT"}), now=far_future_now
        ),
        0.0, "RFC 850 已过去的两位年份不得推入未来")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "Fri Dec 18 14:49:42 2026"}), now=_NOW
        ),
        8.0, "asctime 日期")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after": "Fri Dec  4 14:49:42 2026"}),
            now=datetime(2026, 12, 4, 14, 49, 34, tzinfo=timezone.utc).timestamp(),
        ),
        8.0, "asctime 空格补位日期")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after-ms": "abc", "retry-after": _http_date(8)}), now=_NOW
        ),
        8.0, "非法毫秒头回退 HTTP-date")
    checked += _expect_value(
        retry_after_seconds(
            _Error({"retry-after-ms": "1500", "retry-after": _http_date(9)}), now=_NOW
        ),
        1.5, "毫秒头优先于 HTTP-date")
    for raw in (
        "Fri, 18 Dec 2026 14:49:42 UTC",
        "Fri, 18 Dec 2026 14:49:42 +0000",
        "Fri, 18 Dec 2026 14:49:42",
        "fri, 18 Dec 2026 14:49:42 GMT",
        "Fri, 18 dec 2026 14:49:42 GMT",
        "Fri, 18 Dec 2026 14:49:42 gmt",
        "Fri,  18 Dec 2026 14:49:42 GMT",
        "Fri, 31 Feb 2026 14:49:42 GMT",
        "Fri, 18 Dec 2026 24:00:00 GMT",
        "Fri, 18 Dec 2026 14:60:00 GMT",
        "Fri, 18 Dec 2026 14:49:42 GMT extra",
        "Fri, 18 Dec 0000 14:49:42 GMT",
        "Fri, １８ Dec 2026 14:49:42 GMT",
        "Friday, 18-Dec-26 14:49:42 UTC",
        "Fri Dec 18 14:49:42 2026 GMT",
    ):
        checked += _expect_value(
            retry_after_seconds(_Error({"retry-after": raw}), now=_NOW), None,
            f"非法 HTTP-date {raw}")
    checked += _expect_value(
        retry_delay(
            0.5, 1,
            retry_after_seconds(
                _Error({"retry-after": "Fri, 31 Feb 2026 14:49:42 GMT"}), now=_NOW
            ),
        ),
        0.5, "畸形 HTTP-date 回退指数退避")
    far_seconds = retry_after_seconds(
        _Error({"retry-after": "Fri, 31 Dec 9999 23:59:59 GMT"}), now=_NOW
    )
    checked += _expect_value(far_seconds is not None and far_seconds > 8, True,
                             "HTTP-date 远期不溢出")
    checked += _expect_value(retry_delay(0.5, 1, far_seconds), None,
                             "HTTP-date 远期停止自动重试")

    # 观测事件：次数、毫秒取整与错误说明，取消事件说明未发起的尝试。
    start = retry_start_event(2, 3, 0.75, "")
    checked += _expect_value((start.type, start.attempt, start.max_attempts, start.delay_ms,
                              start.error), ("retry_start", 2, 3, 750, "模型请求失败"),
                             "开始事件")
    checked += _expect_value(retry_start_event(1, 3, -1.0, "boom").delay_ms, 0, "负延迟归零")
    checked += _expect_value(retry_start_event(1, 3, 0.001, "boom").error, "boom", "错误说明")
    aborted = retry_aborted_before_attempt_event(2)
    checked += _expect_value((aborted.type, aborted.attempt, aborted.reason,
                              "第 2 次" in aborted.error), ("retry_end", 2, "aborted", True),
                             "取消事件")
    checked += _expect_value(retry_aborted_before_attempt(aborted), True, "取消事件识别")
    for label, event in (
        ("非 retry_end", StreamEvent(type="error", attempt=2, reason="aborted",
                                     error=aborted.error)),
        ("非 aborted", StreamEvent(type="retry_end", attempt=2, reason="error",
                                   error=aborted.error)),
        ("说明不符", StreamEvent(type="retry_end", attempt=2, reason="aborted",
                                 error="已在退避等待中停止，第 2 次尝试已发起")),
        ("零次", StreamEvent(type="retry_end", attempt=0, reason="aborted",
                             error="已在退避等待中停止，第 0 次尝试未发起")),
        ("布尔次数", StreamEvent(type="retry_end", attempt=True, reason="aborted",
                                 error="已在退避等待中停止，第 True 次尝试未发起")),
        ("文本次数", StreamEvent(type="retry_end", attempt="2", reason="aborted",
                                 error="已在退避等待中停止，第 2 次尝试未发起")),
    ):
        checked += _expect_value(retry_aborted_before_attempt(event), False, label)

    # 补发：成功补 success，错误补失败原因并透传，已有 retry_end 不重复补发。
    success = [retry_start_event(1, 3, 0.5, "boom"), StreamEvent(type="text", text="hi")]
    checked += _expect_value(
        _summary(with_retry_outcome(iter(success))),
        [("retry_start", 1, "", "boom"), ("retry_end", 1, "success", ""),
         ("text", 0, "", "")], "成功补发")
    failure = [retry_start_event(2, 3, 0.5, "boom"),
               StreamEvent(type="error", reason="rate_limit", error="限流")]
    checked += _expect_value(
        _summary(with_retry_outcome(iter(failure))),
        [("retry_start", 2, "", "boom"),
         ("retry_end", 2, "rate_limit", retry_failure_message(2, "boom", "限流")),
         ("error", 0, "rate_limit", "限流")], "失败补发")
    cancelling = [retry_start_event(1, 3, 0.5, "boom"), StreamEvent(type="error", error="取消")]
    checked += _expect_value(_summary(with_retry_outcome(iter(cancelling)))[1][2:],
                             ("error", retry_failure_message(1, "boom", "取消")), "失败原因兜底")
    checked += _expect_value(retry_failure_message(0, "boom", "异常"), "异常", "无尝试不拼接")
    checked += _expect_value(retry_failure_message(2, "", "异常"), "异常", "无上次失败不拼接")
    checked += _expect_value(
        retry_failure_message(2, "boom", ""),
        "第 2 次重试（上次失败：boom）", "退避阶段异常收尾")
    checked += _expect_value(
        "第 2 次重试" in retry_failure_message(2, "boom", "异常")
        and "上次失败：boom" in retry_failure_message(2, "boom", "异常")
        and "终止原因：异常" in retry_failure_message(2, "boom", "异常"),
        True, "尝试、上次失败与终止原因关联")
    existing = [retry_start_event(1, 3, 0.5, "boom"), retry_aborted_before_attempt_event(1)]
    checked += _expect_value(
        _summary(with_retry_outcome(iter(existing))),
        [("retry_start", 1, "", "boom"),
         ("retry_end", 1, "aborted", "已在退避等待中停止，第 1 次尝试未发起")],
        "不重复补发")
    checked += _expect_value(
        _summary(with_retry_outcome(iter([StreamEvent(type="text", text="hi")]))),
        [("text", 0, "", "")], "无重试流")
    chained = [retry_start_event(1, 3, 0.5, "a"), retry_start_event(2, 3, 0.5, "b"),
               StreamEvent(type="text", text="hi")]
    checked += _expect_value(_summary(with_retry_outcome(iter(chained)))[1][1], 2,
                             "连续开始取后者")

    # 来源关闭：正常耗尽与提前关闭都传播到底层迭代器。
    source = _Source([StreamEvent(type="text", text="hi")])
    list(with_retry_outcome(source))
    checked += _expect_value(source.closed, True, "完成后关闭")
    source = _Source([StreamEvent(type="text", text="hi")])
    iterator = with_retry_outcome(source)
    next(iterator)
    iterator.close()
    checked += _expect_value(source.closed, True, "提前关闭传播")
    return checked


def check_retry() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(ENV_FRAGMENTS, module, MODULE)
    checked += _expect(DELAY_FRAGMENTS, module, MODULE)
    checked += _expect(HEADER_FRAGMENTS, module, MODULE)
    checked += _expect(HTTP_DATE_FRAGMENTS, module, MODULE)
    checked += _expect(EVENT_FRAGMENTS, module, MODULE)
    checked += _expect(MODULE_DOC_FRAGMENTS, module, MODULE)
    # 环境解析：空白默认 → 整数 → 范围收敛 → 基数 → 返回生效值。
    checked += _ordered(
        (
            "if raw_attempts is None or not raw_attempts.strip():",
            "attempts = int(raw_attempts)",
            "bounded = max(_MIN_RETRY_ATTEMPTS, min(attempts, _MAX_RETRY_ATTEMPTS))",
            "bounded = max(0, min(base_ms, _MAX_RETRY_BASE_MS))",
            "return attempts, base_ms / 1000.0, adjusted",
        ),
        module,
        MODULE,
    )
    # 次数与基数两处解析失败都必须标记 adjusted，供启动自检提示。
    if module.count("adjusted = True") != 2:
        raise ValueError(f"{MODULE} 的次数与基数解析失败都必须标记 adjusted")
    checked += 1
    # 待补尝试次数：循环前归零、retry_end 清零、补发后清零，共三处。
    if module.count("pending = 0") != 3:
        raise ValueError(f"{MODULE} 的待补尝试次数必须在循环前、retry_end 与补发后归零")
    checked += 1
    # 退避：Retry-After 超过本地上限时停止，否则按值（负值归零）；无头指数退避封顶。
    checked += _ordered(
        (
            "if retry_after is not None:",
            "if retry_after > MAX_RETRY_DELAY_SECONDS:",
            "return None",
            "return max(0.0, retry_after)",
            "return min(base_delay * (2 ** (attempt - 1)), MAX_RETRY_DELAY_SECONDS)",
        ),
        module,
        MODULE,
    )
    # 响应头：ms 优先于秒 → 跳过空值 → 非 ASCII 数字与 HTTP-date 分流 → 解析失败继续 →
    # 非有限或负数继续 → 无值返回 None。
    checked += _ordered(
        (
            'for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):',
            "raw = headers.get(name)",
            "if not raw:",
            "text = str(raw).strip()",
            "if _ASCII_FLOAT.fullmatch(text) is None:",
            'if name == "retry-after":',
            "seconds = _http_date_seconds(text, time.time() if now is None else now)",
            "                if seconds is not None:\n                    return seconds\n            continue\n        try:",
            "seconds = float(text) * scale",
            "except ValueError:\n            continue",
            "if not math.isfinite(seconds) or seconds < 0:",
            "        return seconds\n    return None",
        ),
        module,
        MODULE,
    )
    # HTTP-date：三种标准格式 → UTC 构造 → 两位年份规则 → 过去/当前归零 → 远期保留由 retry_delay 停止。
    checked += _ordered(
        (
            "def _http_date_timestamp(text: str, current: datetime) -> datetime | None:",
            "match = _IMF_FIXDATE.fullmatch(text)",
            "match = _ASCTIME_DATE.fullmatch(text)",
            "match = _RFC850_DATE.fullmatch(text)",
            "if candidate > (current.year + 50, *now_key[1:]):",
            "year -= 100",
            "tzinfo=timezone.utc,",
            "except (ValueError, OverflowError):",
            "def _http_date_seconds(text: str, now: float) -> float | None:",
            "if not math.isfinite(now):",
            "current = datetime.fromtimestamp(now, timezone.utc)",
            "return max(0.0, (target - current).total_seconds())",
        ),
        module,
        MODULE,
    )
    # 观测：start 记录尝试 → end 清零 → 首个其它事件补终态 → 原事件继续透传。
    checked += _ordered(
        (
            'if event.type == "retry_start":',
            'elif event.type == "retry_end":',
            "elif pending:",
            "yield event",
        ),
        module,
        MODULE,
    )
    # 反向断言：模块只计算时长，不睡眠；事件不夹带内容字段。
    # 非有限网关头依赖 math.isfinite，缺少导入会让 nan / inf 重新进入夹取。
    if "import math\n" not in module:
        raise ValueError(f"{MODULE} 必须导入 math 以拒绝非有限网关头")
    checked += 1
    if "from datetime import datetime, timezone\n" not in module:
        raise ValueError(f"{MODULE} 必须用 UTC datetime 解析 HTTP-date")
    checked += 1
    if "time.sleep(" in module:
        raise ValueError(f"{MODULE} 只计算退避时长，不得在模块内睡眠")
    if "headers[" in module:
        raise ValueError(f"{MODULE} 必须用 get 读取响应头")
    if 'type="retry_start", content' in module:
        raise ValueError(f"{MODULE} 的观测事件不得携带内容")
    if "min(retry_after, MAX_RETRY_DELAY_SECONDS)" in module:
        raise ValueError(f"{MODULE} 不得把超长 Retry-After 夹到本机等待上限后重试")
    checked += 1
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    # 基数上界必须与单次退避封顶一致：超出它的基数行为完全相同，
    # 也不能让超出浮点范围的整数进入除法。
    checked += _expect_value(int(MAX_RETRY_DELAY_SECONDS * 1000), _MAX_RETRY_BASE_MS,
                             "基数上界")
    return checked + 1 + _behavior_checks()


def main() -> int:
    try:
        checked = check_retry()
    except (ValueError, OSError) as error:
        print(f"模型重试核对失败，{error}", file=sys.stderr)
        return 2
    print(f"模型重试一致：{checked} 项退避、解析与观测校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
