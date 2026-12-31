#!/usr/bin/env python3
"""核对 OpenAI Responses 适配器的流式边界。

`models/openai_responses.py` 把内部消息翻译成 Responses 的 input 条目、把上游
事件映射成 StreamEvent 与 Usage，并决定哪些失败可以自动重试。这里固定
终态原因映射、增量事件集合、可重试状态与流内错误判定、工具调用身份与
参数解析、用量不伪造、以及「已向调用方产出内容后不再重试」的门槛。
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import redirect_stderr
from datetime import datetime, timezone
from email.utils import formatdate
import io
from pathlib import Path
import sys
import threading
import time
import types
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

try:
    import openai  # noqa: F401
except ModuleNotFoundError as error:
    if error.name != "openai":
        raise
    # Source build 不安装第三方 SDK：解析辅助函数在导入期不使用 SDK 运行时属性。
    stub = types.ModuleType("openai")
    stub.APIError = type("APIError", (Exception,), {})
    stub.APIStatusError = type("APIStatusError", (Exception,), {})
    stub.APIConnectionError = type("APIConnectionError", (Exception,), {})
    stub.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = stub

from boss_harness.models import openai_responses  # noqa: E402
from boss_harness.models.openai_responses import (  # noqa: E402
    OpenAIResponsesProvider,
    _error_message,
    _message_text,
    _output_index,
    _parse_arguments,
    _reasoning_text,
    _stop_reason,
    _stream_error_retryable,
    _usage_from_response,
    prompt_cache_key_for,
)
from boss_harness.models.output_budget import ResponseTextBudget  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.secret import Secret  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    ModelErrorInfo,
    ModelRecoveryBudget,
    ModelRequest,
    ModelTaskContext,
    Usage,
    UserMessage,
    _TOKEN_COUNT_OVERFLOW,
)

MODULE = "harness/src/boss_harness/models/openai_responses.py"
_RETRY_AFTER_SUFFIX = "服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试"
_SECRET = "sk-test-retry-after-secret"
_NOW = datetime(2026, 12, 18, 14, 49, 34, tzinfo=timezone.utc).timestamp()


def _http_date(offset: int) -> str:
    return formatdate(_NOW + offset, usegmt=True)

CONSTANT_FRAGMENTS = (
    "_STOP_REASONS = {",
    '"completed": "stop",',
    '"in_progress": "stop",',
    '"queued": "stop",',
    '"incomplete": "length",',
    '"failed": "error",',
    '"cancelled": "error",',
    '_TEXT_DELTA_EVENTS = ("response.output_text.delta", "response.refusal.delta")',
    '_THINKING_DELTA_EVENTS = ("response.reasoning_summary_text.delta", "response.reasoning_text.delta")',
    "from boss_harness.models.errors import (\n    RETRYABLE_STATUSES,\n    SDK_TRANSPORT_ERRORS,\n    failure_message,\n    openai_error_info,\n)",
    "_RETRYABLE_STATUS = RETRYABLE_STATUSES",
    '_TRANSIENT_ERROR_MARKERS = ("service_unavailable", "server_error", "overloaded", "temporarily")',
    'raise ValueError(f"非法 JSON 常量: {value}")',
    'haystack = f"{code} {detail}".lower()',
    "return any(marker in haystack for marker in _TRANSIENT_ERROR_MARKERS)",
    "if error_info is not None:",
    'if error_info.code == "CONTEXT_OVERFLOW":\n            return False',
    "if error_info.retryable is not None:\n            return error_info.retryable is True",
    "return _looks_transient(code, detail)",
)
INPUT_FRAGMENTS = (
    "if isinstance(message, ToolResultsMessage):",
    '"type": "function_call_output",',
    '"call_id": result.tool_call_id,',
    '"output": result.content,',
    '{"role": "assistant", "content": [{"type": "output_text", "text": block.text}]}',
    '"type": "function_call",',
    '"call_id": block.id,',
    '"name": block.name,',
    '"arguments": json.dumps(dict(block.arguments), ensure_ascii=False),',
    "# ThinkingBlock 不回放：没有可回传的 encrypted_content。",
    'items.append({"role": "user", "content": message.text})',
)
USAGE_FRAGMENTS = (
    'usage = getattr(response, "usage", None)',
    "if usage is None:\n        return None",
    "if input_tokens is None or output_tokens is None:\n        return None",
    'cache_read=(token_count(getattr(details, "cached_tokens", None)) or 0) if details is not None else 0,',
    'cache_write=(token_count(getattr(details, "cache_write_tokens", None)) or 0) if details is not None else 0,',
    '(token_count(getattr(output_details, "reasoning_tokens", None)) or 0)',
    "if output_details is not None\n        else None,",
)
STOP_ORDER = (
    'status == "completed"',
    '("tool_use" if has_tool_calls else "stop"), ""',
    'status == "incomplete"',
    'reason == "max_output_tokens"',
    'return "length", ""',
    'return "error", f"响应未完成（{reason or \'原因未知\'}）"',
    'status in ("failed", "cancelled")',
    'return "error", f"响应状态 {status}"',
    'status in ("in_progress", "queued")',
    'return "error", "响应状态未识别"',
)
OUTPUT_INDEX_FRAGMENTS = (
    "def _output_index(event: object) -> int:",
    'index = getattr(event, "output_index", None)',
    "if isinstance(index, bool) or not isinstance(index, int) or index < 0:",
    'raise ValueError("输出项索引无效")',
    "return index",
    "_INDEXED_EVENT_KINDS = frozenset({",
    'index = _output_index(event) if kind in _INDEXED_EVENT_KINDS else 0',
    "if not authoritative.startswith(previous):",
    'raise ValueError("工具调用参数权威值与已发增量不一致")',
)
CACHE_REQUEST_FRAGMENTS = (
    "import hashlib",
    "def prompt_cache_key_for(task_context: object | None) -> str | None:",
    "if not isinstance(thread_id, str) or not thread_id:\n        return None",
    'digest = hashlib.sha256(thread_id.encode("utf-8", "surrogatepass")).hexdigest()[:32]',
    'return f"boss-harness-{digest}"',
    "self.prompt_cache_ttl = config.prompt_cache_ttl",
    "self.prompt_cache_key = config.prompt_cache_key",
    "if self.prompt_cache_ttl is not None:",
    'kwargs["prompt_cache_options"] = {"ttl": self.prompt_cache_ttl}',
    "if self.prompt_cache_key:",
    "cache_key = prompt_cache_key_for(request.task_context)",
    'kwargs["prompt_cache_key"] = cache_key',
)
REQUEST_FRAGMENTS = (
    'id = "openai"',
    'raise ValueError("openai provider 需要 bearer 凭据（~/.codex/config.toml 或 BOSS_HARNESS_OPENAI_API_KEY）")',
    "self._max_attempts, self._retry_base_delay = retry_settings()",
    '"store": False,',
    '"max_output_tokens": request.max_tokens,',
    '"type": "function",',
    'kwargs["tool_choice"] = "auto"',
    'kwargs["parallel_tool_calls"] = True',
    'kwargs["reasoning"] = {"effort": request.effort}',
    "self._abort_requested = True",
    "self._abort_event.set()",
    "stop = cancel if callable(cancel) else close",
    "if callable(stop):",
    "    def stream(self, request: ModelRequest) -> Iterator[StreamEvent]:\n"
    "        # 在返回惰性流之前初始化取消状态，避免首次 next() 吞掉已到达的取消。\n"
    "        self._abort_requested = False\n"
    "        self._abort_event.clear()\n"
    "        # retry_end 要看到取消归一化之后的终态，所以包在最外层。\n"
    "        return with_retry_outcome(self._normalized_stream(request))",
    'if event.type == "error" and self._abort_requested:',
    "event = replace(",
    'event, reason="aborted", error="请求已取消", error_info=None',
    "finally:\n            events.close()",
    "for attempt in range(1, attempts + 1):",
    "if retryable and not emitted and attempt < attempts:",
    "emitted = True",
    "if isinstance(active, AsyncStreamPump) and not active.worker_done:",
    "；后台清理未确认，已停止自动重试",
    "request.recovery_budget.reserve_retry(self._abort_event)",
    "；共享模型恢复次数已用尽，已停止自动重试",
    "delay = self._retry_delay(attempt, retry_after)",
    "if delay is None:",
    "；服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试",
    "yield retry_start_event(attempt + 1, attempts, delay, self._redact(retry_message or \"\"))",
    "if self._abort_event.wait(delay):",
    "yield retry_aborted_before_attempt_event(attempt + 1)",
    "finally:\n            if reservation is not None:\n                reservation.release()\n            self._active_stream = None",
    "def _retry_delay(self, attempt: int, retry_after: float | None) -> float | None:",
    "async with openai.AsyncOpenAI(api_key=self._secret, base_url=self.base_url,",
    "timeout=30.0, max_retries=0",
    "stream = await client.responses.create(**kwargs, stream=True)",
    "pump = AsyncStreamPump(produce, timeout=self._request_timeout_seconds,",
    "stall_timeout=self._stream_stall_timeout,",
    'name="openai-response-stream"',
    "if not all(identity[1:]):",
    'raise ValueError("工具调用缺少 call_id 或工具名")',
    'if len(identity[1]) > 256 or len(identity[2]) > 256:\n                raise ValueError("工具调用标识或名称超过长度上限")',
    'if len(identity[1]) > 256 or len(identity[2]) > 256:\n                                raise ValueError("工具调用初始项标识或名称超过长度上限")',
    'raise ValueError("工具调用标识或名称超过长度上限")',
    "if expected is None or expected[1:] != actual[1:]:",
    'raise ValueError("工具调用身份与初始输出项不一致")',
    'raise ValueError("工具参数事件缺少输出项标识")',
    "terminal_indexes: set[int] | None = None",
)
PARSE_FRAGMENTS = (
    'if raw is None or raw == "":\n        return {}',
    "text = raw.strip()\n    if not text:\n        return None",
    "parsed = json.loads(text, parse_constant=_reject_json_constant)",
    "except (TypeError, ValueError, RecursionError):\n        return None",
    "return parsed if isinstance(parsed, dict) else None",
    'error = body.get("error")',
    'if isinstance(error, dict) and error.get("message"):\n            return str(error["message"])',
    'return str(getattr(exc, "message", "") or exc)',
)
TEXT_FRAGMENTS = (
    'summary = getattr(item, "summary", None) or []',
    'size += budget.size(text, MAX_RESPONSE_TEXT_BYTES - size)',
    'budget.ensure_size(("thinking", index), size + (2 * max(0, len(parts))))',
    'return budget.reconcile_parts(("thinking", index), parts, separator="\\n\\n") if budget else "\\n\\n".join(parts)',
    'text = getattr(part, "text", None)',
    'text = getattr(part, "refusal", None)',
    'size += budget.size(str(text), MAX_RESPONSE_TEXT_BYTES - size)',
    'budget.ensure_size(("text", index), size)',
    'return budget.reconcile_parts(("text", index), parts) if budget else "".join(parts)',
)
BRANCH_FRAGMENTS = (
    'input_tokens = token_count(getattr(usage, "input_tokens", None))',
    'output_tokens = token_count(getattr(usage, "output_tokens", None))',
    'if not parts:\n        for part in getattr(item, "content", None) or []:',
    'if text is None:\n            text = getattr(part, "refusal", None)',
    "if isinstance(body, dict):",
    'if body.get("message"):\n            return str(body["message"])',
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


def _expect_value(actual: object, expected: object, label: str) -> None:
    if actual != expected:
        raise ValueError(f"{label}：期望 {expected!r}，实际 {actual!r}")


def _model_error(**kwargs: object) -> ModelErrorInfo:
    return ModelErrorInfo(provider="openai", source="stream_error", **kwargs)


class _FakeAPIError(Exception):
    def __init__(self, message: str, *, body: object | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.body = body
        if isinstance(body, dict):
            raw_code = body.get("code")
            self.code = str(raw_code) if raw_code is not None else None
            raw_type = body.get("type")
            self.type = raw_type if isinstance(raw_type, str) else None
        else:
            self.code = None
            self.type = None


class _FakeAPIStatusError(_FakeAPIError):
    def __init__(self, message: str, *, status_code: int = 429, body=None,
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(message, body=body)
        self.status_code = status_code
        self.response = SimpleNamespace(headers=headers) if headers is not None else None


class _FakeAPIConnectionError(_FakeAPIError):
    pass


class _FakeResponseStream:
    def __init__(self, events: list[object]) -> None:
        self.events = list(events)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.events:
            raise StopAsyncIteration
        value = self.events.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value


class _FakeResponses:
    def __init__(self, holder: dict) -> None:
        self.holder = holder

    async def create(self, **kwargs):
        self.holder["requests"] = self.holder.get("requests", 0) + 1
        outcomes = self.holder["outcomes"]
        outcome = outcomes[min(self.holder["requests"] - 1, len(outcomes) - 1)]
        if isinstance(outcome, BaseException):
            raise outcome
        return _FakeResponseStream(outcome)


class _FakeOpenAIClient:
    def __init__(self, holder: dict) -> None:
        self.responses = _FakeResponses(holder)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeAsyncOpenAI:
    holder: dict = {}

    def __new__(cls, **kwargs):
        return _FakeOpenAIClient(cls.holder)


class _TrackingBudget(ModelRecoveryBudget):
    def __init__(self, retries: int = 3) -> None:
        super().__init__(retries)
        self.reserve_calls = 0

    def reserve_retry(self, cancel_event=None):
        self.reserve_calls += 1
        return super().reserve_retry(cancel_event)


def _completed_events() -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            type="response.completed",
            response=SimpleNamespace(status="completed", output=[], usage=None),
        )
    ]


def _text_response_events(text: str = "正常") -> list[SimpleNamespace]:
    message = SimpleNamespace(type="message", id="m1", content=[SimpleNamespace(text=text)])
    return [
        SimpleNamespace(
            type="response.output_item.added",
            output_index=0,
            item=SimpleNamespace(type="message", id="m1", content=[]),
        ),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta=text),
        SimpleNamespace(
            type="response.completed",
            response=SimpleNamespace(status="completed", output=[message], usage=None),
        ),
    ]


def _rate_limit_error(headers: dict[str, str] | None = None) -> _FakeAPIStatusError:
    message = f"rate limited {_SECRET}"
    return _FakeAPIStatusError(
        message,
        status_code=429,
        body={"error": {"type": "rate_limit_exceeded", "message": message}},
        headers=headers,
    )


def _stream_api_error(body: object, message: str | None = None) -> _FakeAPIError:
    if message is None:
        message = (body.get("message") if isinstance(body, dict) else None) or "stream error"
    return _FakeAPIError(message, body=body)


def _run_retry_stream(outcomes: list[object], *, retries: int = 3, attempts: int = 3,
                      wait: Callable[[OpenAIResponsesProvider, float | None], bool] | None = None) -> tuple:
    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(outcomes=outcomes, requests=0)
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    provider._max_attempts = attempts
    provider._retry_base_delay = 0.5
    waits: list[float | None] = []

    def no_wait(timeout: float | None = None) -> bool:
        waits.append(timeout)
        return False if wait is None else wait(provider, timeout)

    provider._abort_event.wait = no_wait
    budget = _TrackingBudget(retries)
    request = ModelRequest(
        model="m1", system="sys", messages=(UserMessage("hi"),), recovery_budget=budget
    )
    with redirect_stderr(io.StringIO()):
        events = list(provider.stream(request))
    return events, _FakeAsyncOpenAI.holder["requests"], budget, waits


def _stream_api_error_behavior_checks() -> int:
    checked = 0
    events, requests, budget, waits = _run_retry_stream([
        [_stream_api_error({
            "code": "server_error",
            "type": "service_unavailable_error",
            "message": f"temporarily overloaded {_SECRET}",
        })],
        _completed_events(),
    ])
    starts = [event for event in events if event.type == "retry_start"]
    ends = [event for event in events if event.type == "retry_end"]
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "done"],
                  "流内 APIError 自动重试事件序列")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (2, [0.5], 2, 1), "流内 APIError 自动重试与恢复预算")
    _expect_value(
        (len(starts), starts[0].attempt if starts else -1,
         starts[0].max_attempts if starts else -1,
         starts[0].delay_ms if starts else -1,
         starts[0].error if starts else "", starts[0].error_info if starts else "missing",
         len(ends), ends[0].attempt if ends else -1,
         ends[0].reason if ends else "", ends[0].error if ends else "missing"),
        (1, 2, 3, 500, "模型服务暂时不可用，稍后自动重试", None,
         1, 2, "success", ""),
        "流内 APIError 重试事件字段与脱敏",
    )
    checked += 3

    # HTTP 529 与 Anthropic 侧一致按瞬时重试；公开诊断仍保持 retryable=None。
    events, requests, budget, waits = _run_retry_stream([
        [_FakeAPIStatusError("overloaded", status_code=529, body={}), ],
        _completed_events(),
    ])
    error = events[-1]
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "done"],
                  "HTTP 529 自动重试事件序列")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (2, [0.5], 2, 1), "HTTP 529 自动重试与恢复预算")
    checked += 2

    events, requests, budget, waits = _run_retry_stream([
        [_FakeAPIStatusError("overloaded", status_code=529, body={}), ],
        [_FakeAPIStatusError("overloaded", status_code=529, body={}), ],
    ], attempts=2)
    error = events[-1]
    info = error.error_info
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "error"],
                  "HTTP 529 重试耗尽事件序列")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (2, [0.5], 2, 1), "HTTP 529 重试耗尽仍消耗一次预算")
    _expect_value(
        (error.reason, error.error, error.error_info.status_code if info else None,
         info.retryable if info is not None else "missing"),
        ("error", "接口错误 529", 529, None),
        "HTTP 529 重试耗尽终态且诊断保持未知",
    )
    checked += 3

    events, requests, budget, waits = _run_retry_stream([
        [_stream_api_error({"code": "server_error", "message": f"overloaded {_SECRET}"})],
        [_stream_api_error({"code": "server_error", "message": f"overloaded {_SECRET}"})],
    ], attempts=2)
    error = events[-1]
    info = error.error_info
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "error"],
                  "流内 APIError 重试耗尽事件序列")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (2, [0.5], 2, 1), "流内 APIError 重试耗尽仍消耗一次预算")
    _expect_value(
        (error.reason, error.error,
         info.source if info else None, info.status_code if info else None,
         info.provider_code if info else None,
         any(_SECRET in event.error for event in events)),
        ("error", "模型服务暂时不可用，稍后自动重试",
         "stream_error", 200, "server_error", False),
        "流内 APIError 重试耗尽终态与脱敏",
    )
    checked += 3

    for label, body, expected_code, expected_retryable, expected_message in (
        ("无结论错误", {"code": "invalid_request_error", "message": f"bad request {_SECRET}"},
         None, None, "模型流返回错误"),
        ("配额耗尽", {"code": "insufficient_quota", "message": f"quota exhausted {_SECRET}"},
         None, False, "模型配额已用尽，请检查账单或更换模型"),
        ("上下文溢出", {"code": "context_length_exceeded", "message": "context too long"},
         "CONTEXT_OVERFLOW", None, "模型上下文窗口已超出"),
    ):
        events, requests, budget, waits = _run_retry_stream([
            [_stream_api_error(body)], _completed_events()])
        error = events[-1]
        info = error.error_info
        _expect_value(
            ([event.type for event in events], requests, waits,
             budget.remaining, budget.reserve_calls),
            (["start", "error"], 1, [], 3, 0),
            f"流内 APIError {label}不重试不耗预算",
        )
        _expect_value(
            (error.reason, info.provider if info else None, info.source if info else None,
             info.status_code if info else None, info.code if info else None,
             info.retryable if info is not None else "missing"),
            ("error", "openai", "stream_error", 200, expected_code, expected_retryable),
            f"流内 APIError {label}结构化诊断",
        )
        _expect_value(
            (_SECRET in error.error, error.error == expected_message),
            (False, True), f"流内 APIError {label}固定标签不回显原文",
        )
        checked += 3

    events, requests, budget, waits = _run_retry_stream([
        [SimpleNamespace(type="response.output_text.delta", output_index=0, delta="部分"),
         _stream_api_error({"code": "server_error", "message": f"overloaded {_SECRET}"})],
        _completed_events(),
    ])
    error = events[-1]
    info = error.error_info
    _expect_value([event.type for event in events], ["start", "text_delta", "error"],
                  "流内 APIError 已产出内容后不再重试")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (1, [], 3, 0), "流内 APIError 已产出内容后不等待不耗预算")
    _expect_value(
        (error.reason, info is not None, info.source if info else None,
         info.retryable if info else None, _SECRET in error.error),
        ("error", True, "stream_error", True, False),
        "流内 APIError 已产出内容后保留结构化错误",
    )
    checked += 3

    events, requests, budget, waits = _run_retry_stream([
        [_stream_api_error({"code": "server_error", "message": f"overloaded {_SECRET}"})],
        _completed_events(),
    ], retries=0)
    error = events[-1]
    info = error.error_info
    _expect_value([event.type for event in events], ["start", "error"],
                  "流内 APIError 恢复预算耗尽不发出重试事件")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (1, [], 0, 1), "流内 APIError 恢复预算耗尽停止")
    _expect_value(
        (error.error.endswith("共享模型恢复次数已用尽，已停止自动重试"),
         info.retryable if info else "missing", _SECRET in error.error),
        (True, False, False), "流内 APIError 恢复预算耗尽终态契约",
    )
    checked += 3

    def cancel_during_wait(provider: OpenAIResponsesProvider, timeout: float | None) -> bool:
        provider.request_abort()
        return True

    events, requests, budget, waits = _run_retry_stream([
        [_stream_api_error({"code": "server_error", "message": f"overloaded {_SECRET}"})],
        _completed_events(),
    ], wait=cancel_during_wait)
    starts = [event for event in events if event.type == "retry_start"]
    ends = [event for event in events if event.type == "retry_end"]
    error = events[-1]
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "error"],
                  "流内 APIError 退避期取消事件序列")
    _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                  (1, [0.5], 3, 1), "流内 APIError 退避期取消退还预算")
    _expect_value(
        (starts[0].attempt if starts else -1,
         starts[0].max_attempts if starts else -1,
         starts[0].delay_ms if starts else -1,
         starts[0].error if starts else "",
         ends[0].attempt if ends else -1,
         ends[0].reason if ends else "",
         error.reason, error.error, error.error_info,
         any(_SECRET in event.error for event in events)),
        (2, 3, 500, "模型服务暂时不可用，稍后自动重试",
         2, "aborted", "aborted", "请求已取消", None, False),
        "流内 APIError 退避期取消字段与脱敏",
    )
    checked += 3
    return checked


def _lazy_abort_behavior_checks() -> int:
    checked = 0
    request = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),))

    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(
        outcomes=[_text_response_events(), _text_response_events()], requests=0
    )
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    stream = provider.stream(request)
    provider.request_abort()
    events = list(stream)
    error = events[-1]
    _expect_value(
        [event.type for event in events], ["start", "error"],
        "首次迭代前取消事件序列",
    )
    checked += 1
    _expect_value(
        (_FakeAsyncOpenAI.holder["requests"], error.reason, error.error,
         any(event.type == "done" or event.type.startswith(("text_", "thinking_", "toolcall_"))
             for event in events)),
        (0, "aborted", "请求已取消", False),
        "首次迭代前取消不发起请求且不产出正文或 done",
    )
    checked += 1
    _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (True, True),
        "首次迭代不清除已到达的取消状态",
    )
    checked += 1

    reused = provider.stream(request)
    _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (False, False),
        "新流初始化取消状态",
    )
    checked += 1
    recovered = list(reused)
    _expect_value(
        ([event.type for event in recovered], _FakeAsyncOpenAI.holder["requests"],
         recovered[-1].message.text() if recovered and recovered[-1].type == "done" else None),
        (["start", "text_start", "text_delta", "text_end", "done"], 1, "正常"),
        "取消后新流正常迭代",
    )
    checked += 1
    _FakeAsyncOpenAI.holder.update(outcomes=[_text_response_events(), _text_response_events()])
    early = provider.stream(request)
    next(early)
    early.close()
    _FakeAsyncOpenAI.holder.update(outcomes=[_text_response_events(), _text_response_events()])
    _FakeAsyncOpenAI.holder["requests"] = 0
    repeated = list(provider.stream(request))
    _expect_value(
        ([event.type for event in repeated], _FakeAsyncOpenAI.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 1),
        "提前关闭流后新流仍可复用",
    )
    checked += 1

    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(
        outcomes=[_text_response_events(), _text_response_events(), _text_response_events()],
        requests=0
    )
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    pending = provider.stream(request)
    provider.request_abort()
    pending.close()
    after_close = list(provider.stream(request))
    _expect_value(
        ([event.type for event in after_close], _FakeAsyncOpenAI.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 1),
        "关闭未迭代的已取消流后新流正常",
    )
    checked += 1

    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(
        outcomes=[_text_response_events(), _text_response_events()], requests=0
    )
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    partial = provider.stream(request)
    first = next(partial)
    second = next(partial)
    requests_before_close = _FakeAsyncOpenAI.holder["requests"]
    partial.close()
    _expect_value(
        (first.type, second.type, requests_before_close, provider._active_stream),
        ("start", "text_start", 1, None),
        "部分消费后关闭流清理活动句柄",
    )
    checked += 1
    after_partial_close = list(provider.stream(request))
    _expect_value(
        ([event.type for event in after_partial_close], _FakeAsyncOpenAI.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 2),
        "部分关闭后新流正常完成",
    )
    checked += 1

    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(outcomes=[
        _FakeAPIStatusError(
            "bad request",
            status_code=400,
            body={"error": {"type": "invalid_request_error", "message": "bad request"}},
        ),
        _text_response_events(),
    ], requests=0)
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    failed = list(provider.stream(request))
    error = failed[-1]
    _expect_value(
        ([event.type for event in failed], error.reason, _FakeAsyncOpenAI.holder["requests"]),
        (["start", "error"], "error", 1),
        "SDK 异常按既有错误事件收尾",
    )
    checked += 1
    after_error = list(provider.stream(request))
    _expect_value(
        ([event.type for event in after_error], _FakeAsyncOpenAI.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 2),
        "SDK 异常后新流正常完成",
    )
    checked += 1
    return checked


def _retry_budget_fixture(outcomes: list[object], *, retries: int = 3,
                          intercept_wait: bool = True) -> tuple:
    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(outcomes=outcomes, requests=0)
    provider = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    provider._max_attempts = 3
    provider._retry_base_delay = 0.5
    waits: list[float | None] = []

    def no_wait(timeout: float | None = None) -> bool:
        waits.append(timeout)
        return False

    if intercept_wait:
        provider._abort_event.wait = no_wait
    budget = _TrackingBudget(retries)
    request = ModelRequest(
        model="m1", system="sys", messages=(UserMessage("hi"),), recovery_budget=budget
    )
    return provider, budget, request, waits


def _retry_budget_checks() -> int:
    """退避中的关闭、取消、异常与正常提交都必须正确结算预算预留。"""
    checked = 0
    rate_limit = _rate_limit_error({"retry-after": "2"})

    # 1. 退避开始后关闭生成器（GeneratorExit）：未提交的预留必须归还，且不再发起请求。
    provider, budget, request, waits = _retry_budget_fixture([rate_limit, _completed_events()])
    with redirect_stderr(io.StringIO()):
        stream = provider.stream(request)
        seen: list[str] = []
        for event in stream:
            seen.append(event.type)
            if event.type == "retry_start":
                break
        _expect_value((seen, budget.remaining, budget._reserved),
                      (["start", "retry_start"], 2, 1), "退避关闭前预算已预留")
        stream.close()
    _expect_value((budget.remaining, budget._reserved), (3, 0), "退避关闭归还预算")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], waits), (1, []),
                  "退避关闭不再等待或重试")
    checked += 3

    # 2. 退避等待中被取消：归还预留并保留既有取消事件。
    provider, budget, request, waits = _retry_budget_fixture([rate_limit, _completed_events()])

    def aborting_wait(delay: float | None = None) -> bool:
        waits.append(delay)
        provider.request_abort()
        return True

    provider._abort_event.wait = aborting_wait
    with redirect_stderr(io.StringIO()):
        events = list(provider.stream(request))
    _expect_value(
        ([event.type for event in events], events[-1].reason, events[-1].error),
        (["start", "retry_start", "retry_end", "error"], "aborted", "请求已取消"),
        "退避取消事件",
    )
    _expect_value((budget.remaining, budget._reserved), (3, 0), "退避取消归还预算")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], waits), (1, [2.0]),
                  "退避取消不发起重试")
    checked += 3

    # 3. 退避等待抛出异常：异常继续传播，未提交的预留同样归还。
    provider, budget, request, waits = _retry_budget_fixture([rate_limit, _completed_events()])

    def failing_wait(delay: float | None = None) -> bool:
        waits.append(delay)
        raise RuntimeError("backoff probe")

    provider._abort_event.wait = failing_wait
    raised: RuntimeError | None = None
    with redirect_stderr(io.StringIO()):
        try:
            list(provider.stream(request))
        except RuntimeError as error:
            raised = error
    _expect_value(str(raised), "backoff probe", "退避异常继续传播")
    _expect_value((budget.remaining, budget._reserved), (3, 0), "退避异常归还预算")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], waits, provider._active_stream),
                  (1, [2.0], None), "退避异常不重试并清理状态")
    checked += 3

    # 4. 正常提交：下一次尝试发起前提交预留，成功后消耗一次预算且不归还。
    provider, budget, request, waits = _retry_budget_fixture([rate_limit, _completed_events()])
    with redirect_stderr(io.StringIO()):
        events = list(provider.stream(request))
    _expect_value(([event.type for event in events], events[-1].reason),
                  (["start", "retry_start", "retry_end", "done"], "stop"), "正常提交重试终态")
    _expect_value((budget.remaining, budget._reserved, budget.reserve_calls), (2, 0, 1),
                  "正常提交消耗一次预算")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], waits), (2, [2.0]),
                  "正常提交等待后重试一次")
    checked += 3

    # 5. 已提交的重试尝试在产出中再次被关闭时，不得归还已消耗的预算。
    delta = [SimpleNamespace(type="response.output_text.delta", output_index=0, delta="x")]
    provider, budget, request, _ = _retry_budget_fixture([rate_limit, delta])
    with redirect_stderr(io.StringIO()):
        stream = provider.stream(request)
        seen = []
        for event in stream:
            seen.append(event.type)
            if event.type == "text_delta":
                break
        _expect_value((seen, budget.remaining, budget._reserved),
                      (["start", "retry_start", "retry_end", "text_delta"], 2, 0),
                      "提交后的重试已消耗预算")
        stream.close()
    _expect_value((budget.remaining, budget._reserved), (2, 0),
                  "关闭已提交试次不归还预算")
    checked += 2

    # 6. 真实并发取消：后台线程阻塞在 Event.wait()，主线程 request_abort() 立即唤醒并退出。
    provider, budget, request, _ = _retry_budget_fixture(
        [_rate_limit_error({"retry-after": "3"}), _completed_events()],
        intercept_wait=False,
    )
    entered_wait = threading.Event()
    original_wait = provider._abort_event.wait
    events: list[object] = []
    errors: list[BaseException] = []

    def observed_wait(timeout: float | None = None) -> bool:
        entered_wait.set()
        return original_wait(timeout)

    provider._abort_event.wait = observed_wait

    def run_stream() -> None:
        try:
            events.extend(provider.stream(request))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    worker = threading.Thread(target=run_stream, name="check-openai-backoff-abort", daemon=True)
    with redirect_stderr(io.StringIO()):
        worker.start()
        try:
            if not entered_wait.wait(2.0):
                raise ValueError("OpenAI 退避并发取消未进入等待")
            time.sleep(0.02)
            _expect_value((worker.is_alive(), budget.remaining, budget._reserved),
                          (True, 2, 1), "OpenAI 退避并发取消等待前状态")
            provider.request_abort()
            worker.join(1.5)
        finally:
            if worker.is_alive():
                provider.request_abort()
            worker.join(2.0)
    _expect_value((worker.is_alive(), errors), (False, []), "OpenAI 退避并发取消线程退出")
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "error"],
                  "OpenAI 退避并发取消事件序列")
    _expect_value((budget.remaining, budget._reserved), (3, 0),
                  "OpenAI 退避并发取消归还预算")
    _expect_value(
        (_FakeAsyncOpenAI.holder["requests"],
         [event.attempt for event in events if event.type == "retry_end"],
         [event.reason for event in events if event.type == "retry_end"],
         events[-1].reason, events[-1].error, provider._active_stream),
        (1, [2], ["aborted"], "aborted", "请求已取消", None),
        "OpenAI 退避并发取消状态与终态",
    )
    checked += 5

    # 7. 取消与重试竞争：wait 返回 False，但取消标记已置位，不得提交预算或发起下一轮。
    provider, budget, request, waits = _retry_budget_fixture(
        [_rate_limit_error({"retry-after": "2"}), _completed_events()]
    )

    def cancel_but_report_timeout(delay: float | None = None) -> bool:
        waits.append(delay)
        provider.request_abort()
        return False

    provider._abort_event.wait = cancel_but_report_timeout
    with redirect_stderr(io.StringIO()):
        events = list(provider.stream(request))
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "error"],
                  "OpenAI 取消与重试竞争事件序列")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], budget.remaining,
                   budget._reserved, budget.reserve_calls, waits),
                  (1, 3, 0, 1, [2.0]),
                  "OpenAI 取消与重试竞争不提交不重试")
    _expect_value(
        (events[2].attempt, events[2].reason, events[3].reason,
         events[3].error, provider._active_stream),
        (2, "aborted", "aborted", "请求已取消", None),
        "OpenAI 取消与重试竞争收尾",
    )
    checked += 3

    # 8. 关闭后再次 request_abort / close：预算不重复变化，流保持终止且不发起请求。
    provider, budget, request, waits = _retry_budget_fixture(
        [_rate_limit_error({"retry-after": "2"}), _completed_events()]
    )
    with redirect_stderr(io.StringIO()):
        stream = provider.stream(request)
        seen = []
        for event in stream:
            seen.append(event.type)
            if event.type == "retry_start":
                break
        _expect_value((seen, budget.remaining, budget._reserved),
                      (["start", "retry_start"], 2, 1), "OpenAI 关闭前预算已预留")
        stream.close()
        stopped = False
        try:
            next(stream)
        except StopIteration:
            stopped = True
        _expect_value((stopped, budget.remaining, budget._reserved),
                      (True, 3, 0), "OpenAI 首次关闭归还预算且不可恢复")
        provider.request_abort()
        stream.close()
        stream.close()
    _expect_value((budget.remaining, budget._reserved,
                   _FakeAsyncOpenAI.holder["requests"], waits,
                   provider._active_stream),
                  (3, 0, 1, [], None), "OpenAI 迟到取消与重复关闭幂等")
    checked += 3

    # 9. 关闭退避流后复用同一恢复预算：剩余额度可完成一次正常重试并被消耗。
    provider, budget, request, waits = _retry_budget_fixture(
        [_rate_limit_error({"retry-after": "2"}), _completed_events()], retries=1
    )
    with redirect_stderr(io.StringIO()):
        stream = provider.stream(request)
        for event in stream:
            if event.type == "retry_start":
                break
        stream.close()
    _expect_value((budget.remaining, budget._reserved), (1, 0),
                  "OpenAI 关闭后额度已归还")
    _FakeAsyncOpenAI.holder.clear()
    _FakeAsyncOpenAI.holder.update(
        outcomes=[_rate_limit_error({"retry-after": "2"}), _completed_events()], requests=0
    )
    with redirect_stderr(io.StringIO()):
        events = list(provider.stream(request))
    _expect_value([event.type for event in events],
                  ["start", "retry_start", "retry_end", "done"],
                  "OpenAI 复用预算完成正常重试")
    _expect_value((_FakeAsyncOpenAI.holder["requests"], waits,
                   budget.remaining, budget._reserved, budget.reserve_calls),
                  (2, [2.0], 0, 0, 2),
                  "OpenAI 复用预算只消耗剩余一次")
    _expect_value(any(thread.is_alive() and thread.name == "openai-response-stream"
                      for thread in threading.enumerate()),
                  False, "OpenAI 退避关闭无残留流线程")
    checked += 4
    return checked


def _retry_behavior_checks() -> int:
    previous = openai_responses.openai
    openai_responses.openai = types.SimpleNamespace(
        AsyncOpenAI=_FakeAsyncOpenAI,
        APIError=_FakeAPIError,
        APIStatusError=_FakeAPIStatusError,
        APIConnectionError=_FakeAPIConnectionError,
    )
    checked = 0
    try:
        for label, headers, raw in (
            ("60", {"retry-after": "60"}, "60"),
            ("8.001", {"retry-after": "8.001"}, "8.001"),
            ("HTTP-date +9 秒", {"retry-after": _http_date(9)}, _http_date(9)),
            ("HTTP-date 远期", {"retry-after": _http_date(33026)}, _http_date(33026)),
        ):
            events, requests, budget, waits = _run_retry_stream(
                [_rate_limit_error(headers), _completed_events()]
            )
            types_seen = [event.type for event in events]
            error = events[-1]
            _expect_value(requests, 1, f"Retry-After {label} 请求次数")
            _expect_value(waits, [], f"Retry-After {label} 不等待")
            _expect_value(
                ("retry_start" in types_seen, "retry_end" in types_seen), (False, False),
                f"Retry-After {label} 重试事件",
            )
            _expect_value((budget.remaining, budget.reserve_calls), (3, 0),
                          f"Retry-After {label} 恢复预算")
            _expect_value(
                (error.type, error.error_info.retryable if error.error_info else None),
                ("error", False), f"Retry-After {label} 错误不可重试",
            )
            _expect_value(error.error.endswith(_RETRY_AFTER_SUFFIX), True,
                          f"Retry-After {label} 固定说明")
            _expect_value(raw not in error.error, True, f"Retry-After {label} 不回显原始头")
            _expect_value((_SECRET not in error.error, "<redacted>" not in error.error),
                          (True, True), f"Retry-After {label} 固定标签不回显原始头")
            checked += 8
        for label, headers, delay_ms in (
            ("0", {"retry-after": "0"}, 0),
            ("2", {"retry-after": "2"}, 2000),
            ("8.0", {"retry-after": "8.0"}, 8000),
            ("HTTP-date 过去", {"retry-after": _http_date(-1)}, 0),
            ("HTTP-date 当前", {"retry-after": _http_date(0)}, 0),
            ("HTTP-date 7 秒", {"retry-after": _http_date(7)}, 7000),
            ("HTTP-date 8 秒", {"retry-after": _http_date(8)}, 8000),
        ):
            events, requests, budget, waits = _run_retry_stream(
                [_rate_limit_error(headers), _completed_events()]
            )
            starts = [event for event in events if event.type == "retry_start"]
            ends = [event for event in events if event.type == "retry_end"]
            _expect_value(requests, 2, f"Retry-After {label} 重试请求")
            _expect_value(waits, [delay_ms / 1000.0], f"Retry-After {label} 等待")
            _expect_value((budget.remaining, budget.reserve_calls), (2, 1),
                          f"Retry-After {label} 恢复预算")
            _expect_value(
                (len(starts), starts[0].delay_ms if starts else -1,
                 ends[0].reason if ends else "", events[-1].type),
                (1, delay_ms, "success", "done"),
                f"Retry-After {label} 重试事件与终态",
            )
            checked += 4
        for label, headers in (
            ("缺失", {}),
            ("非法文本", {"retry-after": "abc"}),
            ("非有限值", {"retry-after": "NaN"}),
            ("非法毫秒头", {"retry-after-ms": "NaN", "retry-after": "invalid"}),
            ("畸形日期", {"retry-after": "Fri, 31 Feb 2026 14:49:42 GMT"}),
            ("日期时区非法", {"retry-after": _http_date(8).replace("GMT", "UTC")}),
            ("日期大小写非法", {"retry-after": _http_date(8).lower()}),
        ):
            events, requests, budget, waits = _run_retry_stream(
                [_rate_limit_error(headers), _completed_events()]
            )
            starts = [event for event in events if event.type == "retry_start"]
            _expect_value(requests, 2, f"Retry-After {label} 仍重试")
            _expect_value(waits, [0.5], f"Retry-After {label} 回退指数退避")
            _expect_value((budget.remaining, budget.reserve_calls), (2, 1),
                          f"Retry-After {label} 恢复预算")
            _expect_value((starts[0].delay_ms if starts else -1, events[-1].type),
                          (500, "done"), f"Retry-After {label} 重试事件")
            checked += 4
        events, requests, budget, waits = _run_retry_stream(
            [_rate_limit_error({"retry-after": "0"}), _completed_events()], retries=0
        )
        error = events[-1]
        _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                      (1, [], 0, 1), "恢复预算耗尽仍停止")
        _expect_value(
            ("retry_start" in [event.type for event in events],
             error.error.endswith("共享模型恢复次数已用尽，已停止自动重试")),
            (False, True), "恢复预算耗尽文案",
        )
        checked += 2
        checked += _stream_api_error_behavior_checks()
        checked += _lazy_abort_behavior_checks()
        checked += _retry_budget_checks()
        checked += _stream_structure_behavior_checks()
    finally:
        openai_responses.openai = previous
    return checked


def _stream_structure_behavior_checks() -> int:
    checked = 0
    for label, events in (
        ("缺失 output_index", [
            SimpleNamespace(type="response.output_text.delta", delta="x"),
        ]),
        ("非法 output_index", [
            SimpleNamespace(type="response.output_text.delta", output_index=True, delta="x"),
        ]),
    ):
        stream, requests, budget, waits = _run_retry_stream([events])
        error = stream[-1]
        _expect_value(
            (error.type, error.error if error.type == "error" else "", requests, waits,
             budget.reserve_calls),
            ("error", "模型流处理异常（ValueError）", 1, [], 0),
            f"{label} 失败关闭不重试",
        )
        checked += 1
    # 权威参数与已发增量不一致必须失败关闭，不能静默覆盖或补发。
    mismatch = [
        SimpleNamespace(
            type="response.output_item.added", output_index=0,
            item=SimpleNamespace(type="function_call", id="fc1", call_id="call1", name="tool"),
        ),
        SimpleNamespace(
            type="response.function_call_arguments.delta", output_index=0, item_id="fc1",
            delta="abc",
        ),
        SimpleNamespace(
            type="response.function_call_arguments.done", output_index=0, item_id="fc1",
            arguments="abx",
        ),
    ]
    stream, requests, budget, waits = _run_retry_stream([mismatch])
    error = stream[-1]
    _expect_value(
        (error.type, error.error if error.type == "error" else "", requests, waits,
         budget.reserve_calls),
        ("error", "模型流处理异常（ValueError）", 1, [], 0),
        "权威参数不以已发增量开头失败关闭",
    )
    checked += 1
    return checked


def _behavior_checks() -> int:
    checked = 0
    # 参数解析：空串与 None 是空对象；只有纯空白、非法常量与截断内容归为 None。
    for raw, expected in (
        (None, {}),
        ("", {}),
        ("   ", None),
        (' {"a": 1} ', {"a": 1}),
        ("[]", None),
        ("null", None),
        ("true", None),
        ("12", None),
        ('"s"', None),
        ('{"a": 1', None),
        ("NaN", None),
        ('{"a": NaN}', None),
        ("[" * 20000 + "]" * 20000, None),
    ):
        _expect_value(_parse_arguments(raw), expected, f"参数解析 {raw!r}")
        checked += 1
    # 终态原因：工具调用覆盖 completed/in_progress，incomplete 只有长度上限算 length。
    for response, has_tool_calls, expected in (
        (SimpleNamespace(status="completed"), False, ("stop", "")),
        (SimpleNamespace(status="completed"), True, ("tool_use", "")),
        (SimpleNamespace(status="incomplete", incomplete_details=SimpleNamespace(reason="max_output_tokens")), True, ("length", "")),
        (SimpleNamespace(status="incomplete", incomplete_details=SimpleNamespace(reason="content_filter")), False, ("error", "响应未完成（content_filter）")),
        (SimpleNamespace(status="incomplete"), False, ("error", "响应未完成（原因未知）")),
        (SimpleNamespace(status="failed", error=SimpleNamespace(message="upstream down")), False, ("error", "响应状态 failed")),
        (SimpleNamespace(status="failed"), False, ("error", "响应状态 failed")),
        (SimpleNamespace(status="cancelled", error=SimpleNamespace(message="cancelled by upstream")), False, ("error", "响应状态 cancelled")),
        (SimpleNamespace(status="in_progress"), True, ("tool_use", "")),
        (SimpleNamespace(status="queued"), False, ("stop", "")),
        (SimpleNamespace(status="weird"), True, ("error", "响应状态未识别")),
        (object(), False, ("error", "响应状态未识别")),
    ):
        _expect_value(_stop_reason(response, has_tool_calls), expected, f"终态原因 {response!r}")
        checked += 1
    # 输出项索引：只接受非 bool 的非负整数。
    for event, expected in (
        (SimpleNamespace(output_index=0), 0),
        (SimpleNamespace(output_index=3), 3),
    ):
        _expect_value(_output_index(event), expected, f"输出项索引 {event!r}")
        checked += 1
    for event in (
        SimpleNamespace(),
        SimpleNamespace(output_index=None),
        SimpleNamespace(output_index=True),
        SimpleNamespace(output_index="0"),
        SimpleNamespace(output_index=1.0),
        SimpleNamespace(output_index=-1),
    ):
        try:
            _output_index(event)
        except ValueError as error:
            _expect_value(str(error), "输出项索引无效", f"非法输出项索引 {event!r}")
            checked += 1
        else:
            raise ValueError(f"非法输出项索引未拒绝：{event!r}")
    # 用量：缺失或不完整的计数不伪造全零；明细缺失时缓存为 0、思考为 None。
    for response, expected in (
        (SimpleNamespace(), None),
        (SimpleNamespace(usage=None), None),
        (SimpleNamespace(usage=SimpleNamespace(input_tokens=5)), None),
        (SimpleNamespace(usage=SimpleNamespace(input_tokens=True, output_tokens=2)), None),
        (SimpleNamespace(usage=SimpleNamespace(input_tokens=5, output_tokens=2)), Usage(input=5, output=2)),
        (
            SimpleNamespace(usage=SimpleNamespace(input_tokens="12", output_tokens=" 3 ", input_tokens_details=None, output_tokens_details=None)),
            Usage(input=12, output=3),
        ),
        (
            SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=5,
                    output_tokens=2,
                    input_tokens_details=SimpleNamespace(cached_tokens=3, cache_write_tokens=1),
                    output_tokens_details=SimpleNamespace(reasoning_tokens=7),
                )
            ),
            Usage(input=5, output=2, cache_read=3, cache_write=1, reasoning=7),
        ),
        (
            SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=5,
                    output_tokens=2,
                    input_tokens_details=SimpleNamespace(),
                    output_tokens_details=SimpleNamespace(),
                )
            ),
            Usage(input=5, output=2, reasoning=0),
        ),
    ):
        _expect_value(_usage_from_response(response), expected, f"用量映射 {response!r}")
        checked += 1
    huge = "9" * 4301
    _expect_value(
        _usage_from_response(SimpleNamespace(
            usage=SimpleNamespace(input_tokens=huge, output_tokens="1",
                                  input_tokens_details=None, output_tokens_details=None))),
        Usage(input=_TOKEN_COUNT_OVERFLOW, output=1), "超长用量映射")
    _expect_value(
        _usage_from_response(SimpleNamespace(
            usage=SimpleNamespace(input_tokens="0" * 4301, output_tokens="1",
                                  input_tokens_details=None, output_tokens_details=None))),
        Usage(input=0, output=1), "超长前导零用量映射")
    _expect_value(
        _usage_from_response(SimpleNamespace(
            usage=SimpleNamespace(input_tokens="-" + huge, output_tokens="1",
                                  input_tokens_details=None, output_tokens_details=None))),
        Usage(input=-_TOKEN_COUNT_OVERFLOW, output=1), "超长负用量映射")
    _expect_value(
        _usage_from_response(SimpleNamespace(
            usage=SimpleNamespace(
                input_tokens=5, output_tokens=2,
                input_tokens_details=SimpleNamespace(cached_tokens=huge),
                output_tokens_details=SimpleNamespace(reasoning_tokens=huge),
            ))),
        Usage(input=5, output=2, cache_read=_TOKEN_COUNT_OVERFLOW,
              reasoning=_TOKEN_COUNT_OVERFLOW), "超长明细用量映射")
    checked += 4
    # 流内错误：上下文溢出与结构化结论优先，只有没有结论时才回退文本标记。
    for error_info, code, detail, expected in (
        (None, "server_error", "", True),
        (None, "", "SERVICE_UNAVAILABLE", True),
        (None, "", "temporarily unavailable", True),
        (None, "bad_request", "invalid", False),
        (_model_error(code="CONTEXT_OVERFLOW", retryable=True), "server_error", "overloaded", False),
        (_model_error(retryable=True), "", "bad", True),
        (_model_error(retryable=False), "server_error", "overloaded", False),
        (_model_error(retryable=None), "", "overloaded", True),
    ):
        _expect_value(_stream_error_retryable(error_info, code, detail), expected, f"重试判定 {code} {detail}")
        checked += 1
    # 思考文本：summary 优先，全部为空时才回退 content，片段以空行分隔。
    for item, expected in (
        (SimpleNamespace(summary=[SimpleNamespace(text="先想"), SimpleNamespace(text="再想")]), "先想\n\n再想"),
        (SimpleNamespace(summary=[SimpleNamespace(text=""), SimpleNamespace(text="有")]), "有"),
        (SimpleNamespace(summary=[], content=[SimpleNamespace(text="a"), SimpleNamespace(text="b")]), "a\n\nb"),
        (SimpleNamespace(summary=[SimpleNamespace(text="")], content=[SimpleNamespace(text="fallback")]), "fallback"),
        (SimpleNamespace(), ""),
        (SimpleNamespace(summary=[SimpleNamespace(text=None)]), ""),
    ):
        _expect_value(_reasoning_text(item), expected, f"思考文本 {item!r}")
        checked += 1
    budget = ResponseTextBudget()
    _expect_value(
        _reasoning_text(SimpleNamespace(summary=[SimpleNamespace(text="你好"), SimpleNamespace(text="世界")]), budget, 2),
        "你好\n\n世界",
        "思考文本预算拼接",
    )
    _expect_value((budget._item_bytes[("thinking", 2)], budget._response_bytes), (14, 14), "思考文本预算计量")
    checked += 2
    # 消息文本：output_text 优先，仅当 text 缺失时才用 refusal，片段直接相连。
    for item, expected in (
        (SimpleNamespace(content=[SimpleNamespace(text="foo"), SimpleNamespace(text="bar")]), "foobar"),
        (SimpleNamespace(content=[SimpleNamespace(text=None, refusal="拒绝")]), "拒绝"),
        (SimpleNamespace(content=[SimpleNamespace(text="", refusal="拒绝")]), ""),
        (SimpleNamespace(content=[SimpleNamespace(refusal="拒绝")]), "拒绝"),
        (SimpleNamespace(), ""),
    ):
        _expect_value(_message_text(item), expected, f"消息文本 {item!r}")
        checked += 1
    budget = ResponseTextBudget()
    _expect_value(
        _message_text(SimpleNamespace(content=[SimpleNamespace(text="你好"), SimpleNamespace(text="世界")]), budget, 1),
        "你好世界",
        "消息文本预算拼接",
    )
    _expect_value((budget._item_bytes[("text", 1)], budget._response_bytes), (12, 12), "消息文本预算计量")
    checked += 2
    # 错误消息：body.error.message → body.message → 异常 message → 异常字符串。
    missing = SimpleNamespace(body=None)
    for exc, expected in (
        (SimpleNamespace(body={"error": {"message": "boom"}}, message="fallback"), "boom"),
        (SimpleNamespace(body={"message": "plain"}, message="fallback"), "plain"),
        (SimpleNamespace(body={"error": {"code": "x"}}, message="fallback"), "fallback"),
        (SimpleNamespace(body={"error": {"message": ""}, "message": "outer"}, message="fallback"), "outer"),
        (SimpleNamespace(body="oops", message="fallback"), "fallback"),
        (missing, str(missing)),
    ):
        _expect_value(_error_message(exc), expected, f"错误消息 {exc!r}")
        checked += 1
    return checked


def _cache_request_checks() -> int:
    checked = 0
    base = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),))
    default = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET))
    )
    expected_default = {
        "model": "m1", "instructions": "sys",
        "input": [{"role": "user", "content": "hi"}],
        "store": False, "max_output_tokens": 64000,
    }
    _expect_value(default._request_kwargs(base), expected_default,
                  "默认请求体逐字节不变")
    checked += 1
    # 即使任务上下文带有线程标识，默认关闭也不能出现任何缓存路由参数。
    with_context = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),),
                                task_context=ModelTaskContext("turn", 0, thread_id="t-1"))
    _expect_value(default._request_kwargs(with_context), expected_default,
                  "默认请求体不因线程标识新增字段")
    checked += 1
    opt_in = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET),
                    prompt_cache_ttl="1h", prompt_cache_key=True)
    )
    kwargs = opt_in._request_kwargs(with_context)
    _expect_value(kwargs.get("prompt_cache_options"), {"ttl": "1h"},
                  "显式开启缓存时长写入请求")
    checked += 1
    key = kwargs.get("prompt_cache_key")
    _expect_value(isinstance(key, str) and key.startswith("boss-harness-") and len(key) <= 64
                  and "t-1" not in key, True, "缓存路由键按线程稳定派生且有界")
    checked += 1
    _expect_value(opt_in._request_kwargs(with_context).get("prompt_cache_key"), key,
                  "缓存路由键跨请求稳定")
    checked += 1
    other_context = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),),
                                 task_context=ModelTaskContext("turn", 0, thread_id="t-2"))
    _expect_value(opt_in._request_kwargs(other_context).get("prompt_cache_key") == key, False,
                  "不同线程使用不同缓存路由键")
    checked += 1
    key_only = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET),
                    prompt_cache_key=True)
    )
    _expect_value(set(key_only._request_kwargs(with_context)),
                  set(expected_default) | {"prompt_cache_key"},
                  "仅开启路由键时不附带时长")
    checked += 1
    ttl_only = OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(_SECRET),
                    prompt_cache_ttl="30m")
    )
    _expect_value(ttl_only._request_kwargs(with_context),
                  {**expected_default, "prompt_cache_options": {"ttl": "30m"}},
                  "仅开启时长时不附带路由键")
    checked += 1
    _expect_value(prompt_cache_key_for(None), None, "缺少任务上下文时不派生路由键")
    checked += 1
    _expect_value(prompt_cache_key_for(ModelTaskContext("turn", 0)), None,
                  "缺少线程标识时不派生路由键")
    checked += 1
    _expect_value(key_only._request_kwargs(base), expected_default,
                  "缺少线程标识时保持默认请求体")
    checked += 1
    return checked


def check_openai_responses() -> int:
    module = _read(MODULE)
    checked = 0
    for fragments in (CONSTANT_FRAGMENTS, INPUT_FRAGMENTS, USAGE_FRAGMENTS, CACHE_REQUEST_FRAGMENTS,
                      REQUEST_FRAGMENTS, PARSE_FRAGMENTS, TEXT_FRAGMENTS, BRANCH_FRAGMENTS):
        checked += _expect(fragments, module, MODULE)
    checked += _expect(OUTPUT_INDEX_FRAGMENTS, module, MODULE)
    # 终态映射必须按 completed → incomplete → failed/cancelled → in_progress/queued 收敛。
    checked += _ordered(STOP_ORDER, module, MODULE)
    # Retry-After 超限必须在预算预留前停止；清理未确认与预算耗尽仍先于 retry_start。
    checked += _ordered(
        (
            "；后台清理未确认，已停止自动重试",
            "delay = self._retry_delay(attempt, retry_after)",
            "if delay is None:",
            "；服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试",
            "request.recovery_budget.reserve_retry(self._abort_event)",
            "；共享模型恢复次数已用尽，已停止自动重试",
            "yield retry_start_event(attempt + 1, attempts, delay, self._redact(retry_message or \"\"))",
            "finally:\n            if reservation is not None:\n                reservation.release()\n            self._active_stream = None",
        ),
        module,
        MODULE,
    )
    checked += _behavior_checks()
    checked += _cache_request_checks()
    with patch("boss_harness.models.retry.time.time", return_value=_NOW):
        checked += _retry_behavior_checks()
    # 反向断言：流内错误必须先看结构化结论，不得整体吞掉异常。
    if "except Exception:" in module.split("def to_input_items")[0]:
        raise ValueError(f"{MODULE} 的流内错误判定不得吞掉全部异常")
    if "json.loads(raw" in module:
        raise ValueError(f"{MODULE} 的参数解析必须按空白与非法常量收敛")
    if '"encrypted_content":' in module:
        raise ValueError(f"{MODULE} 不得回放思考块的加密内容")
    return checked + 1


def main() -> int:
    try:
        checked = check_openai_responses()
    except ValueError as error:
        print(f"OpenAI Responses 适配器核对失败，{error}", file=sys.stderr)
        return 2
    print(f"OpenAI Responses 适配器一致：{checked} 项映射、重试、身份与解析防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
