#!/usr/bin/env python3
"""核对 Anthropic Messages 流状态机的块索引、顺序、终止前提与错误收敛。

`AnthropicProvider._stream_once` 把官方 SDK 的事件流映射成 StreamEvent：
`message_start` 与 `message_delta` 必须各出现一次，`message_start` 先于内容块与停止事件，
`message_delta` 先于 `message_stop`；重复、缺失或乱序按协议错误失败关闭；
内容块索引必须是非负整数且按顺序开始，关闭事件只能针对尚未关闭的已开始块，
`message_stop` 前所有已开始块都必须关闭；`message_delta` 之后不得再出现内容块事件，
正常完成必须带有效的停止原因；增量类型必须匹配活动块；
thinking 签名的初始值与增量覆盖共享同一份续接预算；工具调用的 id/名称在落库前
必须可用，参数分片或初始快照只能二选一；`message_stop` 是终态前提，之后出现
任何事件都算协议错误；取消、总时限与 SDK 错误一律收敛成 `error` 事件。

这里用假的 `anthropic` 客户端驱动真实 `_stream_once`（不联网、不调用模型），
逐类验证文本、思考签名、加密思考、工具调用、用量与停止原因、协议错误、
预算超限、错误分类、请求路径、提示缓存断点、中途取消与总时限；同时静态固定关键
拒绝分支、事件顺序与异常分层顺序。提示缓存断点只加在回合请求上，并且排在思考块
续接用的前缀摘要之后：摘要、连接检查与没有任务上下文的请求保持原形状。
"""

from __future__ import annotations

import ast
import asyncio
from contextlib import redirect_stderr
from datetime import datetime, timezone
from email.utils import formatdate
import io
import json
import os
from pathlib import Path
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/anthropic_provider.py"
_RETRY_AFTER_SUFFIX = "服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试"
_SECRET = "sk-test-retry-after-secret"
_NOW = datetime(2026, 12, 18, 14, 49, 34, tzinfo=timezone.utc).timestamp()


def _http_date(offset: int) -> str:
    return formatdate(_NOW + offset, usegmt=True)


sys.path.insert(0, str(ROOT / "harness/src"))

# Source build 在安装依赖前运行本脚本：模块级导入 SDK，这里注入最小占位模块
# 让真实模块可导入，行为对照随后用完整假 SDK 替换。
try:
    import anthropic  # noqa: F401
except ModuleNotFoundError:
    _sdk_stub = types.ModuleType("anthropic")
    for _name in ("APIError", "APIStatusError", "APIConnectionError", "RateLimitError"):
        setattr(_sdk_stub, _name, type(_name, (Exception,), {}))
    _sdk_stub.Anthropic = type("Anthropic", (), {})
    _sdk_stub.AsyncAnthropic = type("AsyncAnthropic", (), {})
    _sdk_stub.omit = object()
    sys.modules["anthropic"] = _sdk_stub

from boss_harness.models import anthropic_provider, ModelConfig  # noqa: E402
from boss_harness.models.errors import SDK_TRANSPORT_ERRORS  # noqa: E402
from boss_harness.models.continuation import anthropic_prefix_digest  # noqa: E402
from boss_harness.models.secret import Secret  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage,
    ModelRecoveryBudget,
    ModelRequest,
    ModelTaskContext,
    ThinkingBlock,
    ToolCallBlock,
    ToolResultItem,
    ToolResultsMessage,
    ToolSpec,
    UserMessage,
    _TOKEN_COUNT_OVERFLOW,
)

RESET = (
    "        self._last_error_retryable = False",
    "        self._last_error_retry_after = None",
)
INDEX = (
    "def _content_block_index(event: object) -> int:",
    '    index = getattr(event, "index", None)',
    "    if isinstance(index, bool) or not isinstance(index, int) or index < 0:",
    '        raise ValueError("内容块索引无效")',
)
PRIVATE = (
    "        request_has_private = any(",
    "        def private_error_info(info):",
    "                    if request_has_private or signatures or redacted_data else info)",
)
ABORT = (
    "                if self._abort_requested:",
    '                    yield StreamEvent(type="error", reason="aborted", error="请求已取消")',
    "                    if self._abort_requested:",
)
LIFECYCLE = (
    "        saw_message_start = False",
    "        saw_message_delta = False",
    "        saw_message_stop = False",
)
MESSAGE_START = (
    '                    if kind == "message_start":',
    "                        if saw_message_start:",
    '                            raise ValueError("响应重复收到 message_start")',
    "                        if block_types or saw_message_delta:",
    '                            raise ValueError("message_start 晚于内容块或停止事件")',
    "                        saw_message_start = True",
    '                        message = getattr(event, "message", None)',
)
MESSAGE_STOP = (
    "                    if saw_message_stop:",
    '                        raise ValueError("message_stop 之后收到额外模型流事件")',
    "                    elif kind == \"message_stop\":",
    "                        if not saw_message_start:",
    '                            raise ValueError("message_stop 早于 message_start")',
    "                        if not saw_message_delta:",
    '                            raise ValueError("message_stop 早于 message_delta")',
    "                        saw_message_stop = True",
)
MESSAGE_DELTA = (
    '                    elif kind == "message_delta":',
    "                        if not saw_message_start:",
    '                            raise ValueError("message_delta 早于 message_start")',
    "                        if saw_message_delta:",
    '                            raise ValueError("响应重复收到 message_delta")',
    "                        saw_message_delta = True",
    '                        delta = getattr(event, "delta", None)',
    '                        stop_reason = getattr(delta, "stop_reason", None)',
)
START = (
    "                        if not saw_message_start:",
    '                            raise ValueError("内容块事件早于 message_start")',
    "                        if saw_message_delta:",
    '                            raise ValueError("message_delta 之后收到内容块事件")',
    "                        index = _content_block_index(event)",
    "                        if index in block_types:",
    '                            raise ValueError("响应重复使用内容块索引")',
    "                        if index != len(block_types):",
    '                            raise ValueError("响应内容块索引顺序异常")',
    "                        if closed_blocks != set(block_types):",
    '                            raise ValueError("上一个内容块尚未关闭")',
)
SIGNATURE_START = (
    '                            initial_signature = getattr(event.content_block, "signature", None)',
    "                                if not isinstance(initial_signature, str):",
    '                                    raise ValueError("思考初始签名无效")',
    "                                if (size > MAX_ANTHROPIC_SIGNATURE_BYTES",
    "                                        or signature_bytes + size > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):",
    '                                    raise ValueError("思考签名超过私有续接预算")',
    "                                signatures[index] = initial_signature",
)
REDACTED = (
    '                        elif block_type == "redacted_thinking":',
    "                            if not isinstance(data, str) or not data:",
    '                                raise ValueError("加密思考块无效")',
    "                            if (size > MAX_ANTHROPIC_SIGNATURE_BYTES",
    "                                    or signature_bytes + size > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):",
    '                                raise ValueError("加密思考块超过私有续接预算")',
)
FALLBACK_BLOCK = (
    '                            if block_type == "fallback":',
    '                            raise ValueError("当前内核不支持服务端 fallback 续接块")',
)
BLOCK_ALLOWLIST = (
    '                        block_type = getattr(getattr(event, "content_block", None), "type", "")',
    "                        if (not isinstance(block_type, str)",
    "                                or block_type not in _CONTENT_BLOCK_TYPES):",
    '                            raise ValueError("模型流包含不支持的内容块类型")',
    "                        block_types[index] = block_type",
)
DELTA_ALLOWLIST = (
    '                        delta_type = getattr(delta, "type", "")',
    "                        if (not isinstance(delta_type, str)",
    "                                or delta_type not in _CONTENT_DELTA_TYPES):",
    '                            raise ValueError("模型流包含不支持的增量类型")',
)
TOOL_START = (
    "                            if (not isinstance(call_id, str) or not call_id",
    "                                    or len(call_id) > 256 or call_id in tool_ids.values()):",
    '                                raise ValueError("工具调用标识无效或重复")',
    "                            if (not isinstance(call_name, str) or not call_name",
    "                                    or len(call_name) > 256):",
    '                                raise ValueError("工具调用名称无效")',
    "                            if initial not in (None, {}):",
    "                                if not isinstance(initial, dict):",
    '                                    raise ValueError("工具调用初始参数不是 JSON object")',
    "                                snapshot_only_tools.add(index)",
)
TEXT_DELTA = (
    '                            if block_types.get(index) != "text" or index in closed_blocks:',
    '                                raise ValueError("文本增量没有对应的活动文本块")',
    '                            yield StreamEvent(type="text_delta", content_index=index, delta=text)',
)
THINKING_DELTA = (
    '                            if block_types.get(index) != "thinking" or index in closed_blocks:',
    '                                raise ValueError("思考增量没有对应的活动思考块")',
    '                            yield StreamEvent(type="thinking_delta", content_index=index, delta=text)',
)
SIGNATURE_DELTA = (
    '                            if block_types.get(index) != "thinking" or index in closed_blocks:',
    '                                raise ValueError("思考签名增量没有唯一的活动 thinking block")',
    "                            if not isinstance(signature, str) or not signature:",
    '                                raise ValueError("思考签名增量无效")',
    "                            additional = max(0, size - signature_sizes.get(index, 0))",
    "                                    or signature_bytes + additional > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):",
    "                            signature_sizes[index] = max(size, signature_sizes.get(index, 0))",
)
INPUT_DELTA = (
    "                            if index not in started_tools or index in closed_tool_blocks:",
    '                                raise ValueError("工具参数增量没有对应的活动工具块")',
    "                            if index in snapshot_only_tools:",
    '                                raise ValueError("工具调用初始参数与增量来源冲突")',
    '                                type="toolcall_delta",',
)
STOP = (
    "                        if not saw_message_start:",
    '                            raise ValueError("内容块事件早于 message_start")',
    "                        if saw_message_delta:",
    '                            raise ValueError("message_delta 之后收到内容块事件")',
    "                        index = _content_block_index(event)",
    "                        if index not in block_types:",
    '                            raise ValueError("关闭事件没有对应的活动内容块")',
    "                        if index in closed_blocks:",
    '                            raise ValueError("响应重复关闭内容块")',
    '                                yield StreamEvent(type="thinking_end", content_index=index, text=joined)',
    '                                yield StreamEvent(type="text_end", content_index=index, text=joined)',
    '                                raise ValueError("内容块增量与块类型不一致")',
)
ENDING = (
    "                if not saw_message_stop:",
    '                    raise ValueError("模型流未正常结束")',
    "                if not saw_message_start:",
    '                    raise ValueError("模型流缺少 message_start")',
    '                if any(index not in closed_blocks and value != "tool_use"',
    "                       for index, value in block_types.items()):",
    '                    raise ValueError("模型流存在未关闭的内容块")',
    "                if (not saw_message_delta or not isinstance(stop_reason, str)",
    "                        or not stop_reason or stop_reason != stop_reason.strip()):",
    '                    raise ValueError("模型流缺少有效的停止原因")',
    '                stop_name = str(stop_reason or "")',
    '                if stop_name == "tool_use" and not started_tools:',
    '                    raise ValueError("工具调用停止原因没有对应的工具调用块")',
    "                terminal_usage = (",
    '                    if {"input_tokens", "output_tokens"} <= usage_seen else None',
    '                if stop_name == "model_context_window_exceeded":',
    '                    error_info = private_error_info(replace(',
    '                        anthropic_error_info(None, source="stream_error", status_code=200,',
    "                                             retryable=False),",
    '                        code="CONTEXT_OVERFLOW",',
    "                        provider_code=stop_name,",
    '                        error="模型上下文窗口已超出",',
    "                elif stop_name not in _STOP_REASONS:",
    '                            f"模型返回未识别的停止原因：{stop_name or \'缺失\'}"',
    "                elif started_tools and any(",
    "                        index not in signatures or index not in closed_blocks",
    '                        for index, value in block_types.items() if value == "thinking"):',
    '                    raise ValueError("工具响应缺少完整的 thinking 签名")',
)
TOOL_FINISH = (
    "            if index not in closed_tool_blocks:",
    '                    error=self._redact(f"工具调用参数流未完整结束：{tool_names.get(index) or \'unknown\'}"),\n'
    "                    message=terminal_error_message,",
    '            parsed = {} if raw == "" else _parse_tool_arguments(raw)',
    "            if parsed is None:",
    '                name = tool_names.get(index, "")',
    '                    error=self._redact(f"工具调用参数不是完整 JSON object：{name or \'unknown\'}"),\n'
    "                    message=terminal_error_message,",
)
USAGE = (
    "        terminal_usage: Usage | None = None",
    "        terminal_error_message = AssistantMessage(",
    '            blocks=(), stop_reason="error", usage=terminal_usage)',
    "        if stop_error is not None:",
    "            yield replace(stop_error, message=terminal_error_message)",
    "        mapped_stop_reason = _STOP_REASONS[stop_name]",
    "            usage=terminal_usage,",
    '        if stop_name == "refusal":',
    "                message=terminal_error_message,",
    '        yield StreamEvent(type="done", reason=mapped_stop_reason, message=message)',
)
DEADLINE = (
    "        except StreamDeadlineExceeded:",
    "                retryable = pump.worker_done",
    '                error=f"模型请求超过 {self._request_timeout_seconds} 秒总时限{detail}",',
    "        except StreamAborted:",
    "        except StreamPumpCapacityExceeded:",
)
STALL = (
    "        except StreamStalled as exc:",
    "                retryable = pump.worker_done",
    "                self._last_error_retryable = retryable",
    '                    anthropic_error_info(None, source="transport_error", retryable=retryable,',
    "                                         transport_error=exc))",
    '                detail = "" if retryable else "；后台清理未确认，已保留传输额度"',
    '                                  error=f"模型请求连续 {self._stream_stall_timeout} 秒无输出，判定为停滞{detail}",',
    "                                  error_info=error_info)",
    "            return",
)
ERRORS = (
    "        except anthropic.APIConnectionError as exc:",
    "            self._last_error_retryable = True",
    "        except SDK_TRANSPORT_ERRORS as exc:",
    '                None, source="transport_error", retryable=True, transport_error=exc))',
    "        except anthropic.RateLimitError as exc:",
    "        except anthropic.APIStatusError as exc:",
    '                source="stream_error" if exc.status_code == 200 else "http_error",',
    '                error=failure_message(error_info, fallback="模型连接失败"),',
    '                error=failure_message(error_info, fallback="模型请求被限流"),',
    '                error=failure_message(error_info, fallback="模型请求失败"),',
    '                    elif kind == "error":',
    '                            error=failure_message(error_info, fallback="模型流返回错误"),',
    "                        self._last_error_retryable = _status_retryable(error_info, 200)",
    "        except OutputBudgetExceeded as exc:",
    "        except Exception as exc:  # noqa: BLE001",
    '                error=f"模型流处理异常（{type(exc).__name__}）",',
)
REQUEST_PATH = (
    "                    if self.server_side_fallback:",
    "                        stream = await client.beta.messages.create(",
    "                            betas=[_FALLBACK_BETA],",
    '                            fallbacks="default",',
    "                        stream = await client.messages.create(**kwargs, stream=True,",
    "                    headers = {name: anthropic.omit for name in client.default_headers",
    '                        if name.lower() not in self._request_header_names',
    '                        and not name.lower().startswith("x-stainless-")',
    '                        and name.lower() != "user-agent"}',
)
EVENT_BRANCHES = (
    'kind == "message_start"',
    'kind == "message_delta"',
    'kind == "message_stop"',
    'kind == "content_block_start"',
    'kind == "content_block_delta"',
    'kind == "content_block_stop"',
)
FINISH_ORDER = (
    "                if not saw_message_stop:",
    "                if not saw_message_start:",
    '                if any(index not in closed_blocks and value != "tool_use"',
    "                if (not saw_message_delta or not isinstance(stop_reason, str)",
    '                stop_name = str(stop_reason or "")',
    '                if stop_name == "tool_use" and not started_tools:',
    "                terminal_usage = (",
    '                if stop_name == "model_context_window_exceeded":',
    "                elif stop_name not in _STOP_REASONS:",
    "                elif started_tools and any(",
    "        terminal_error_message = AssistantMessage(",
    "        if stop_error is not None:",
    "        tool_arguments: dict[int, dict[str, object]] = {}",
    "        blocks: list[object] = []",
    "        mapped_stop_reason = _STOP_REASONS[stop_name]",
    '        if stop_name == "refusal":',
    '        yield StreamEvent(type="done", reason=mapped_stop_reason, message=message)',
)
EXCEPTION_ORDER = (
    "        except StreamStalled as exc:",
    "        except StreamDeadlineExceeded:",
    "        except StreamAborted:",
    "        except StreamPumpCapacityExceeded:",
    "        except anthropic.APIConnectionError as exc:",
    "        except SDK_TRANSPORT_ERRORS as exc:",
    "        except anthropic.RateLimitError as exc:",
    "        except anthropic.APIStatusError as exc:",
    "        except OutputBudgetExceeded as exc:",
    "        except Exception as exc:  # noqa: BLE001",
)
# 四行既固定写法也固定先后：前缀摘要必须先于断点算完，断点只进入交给 SDK 的副本。
CACHE_ORDER = (
    '        prefix_digest = anthropic_prefix_digest(request.system, kwargs.get("tools"), kwargs["messages"])',
    "        task = request.task_context",
    '        if self.prompt_cache and task is not None and task.purpose == "turn":',
    "            kwargs = with_cache_breakpoints(kwargs, ttl=self.prompt_cache_ttl)",
)
LIFECYCLE_ORDER = (
    "        saw_message_start = False",
    "        saw_message_delta = False",
    "        saw_message_stop = False",
    '                    if kind == "message_start":',
    "                        if saw_message_start:",
    '                            raise ValueError("响应重复收到 message_start")',
    "                        if block_types or saw_message_delta:",
    '                            raise ValueError("message_start 晚于内容块或停止事件")',
    "                        saw_message_start = True",
    '                        message = getattr(event, "message", None)',
    '                    elif kind == "message_delta":',
    "                        if not saw_message_start:",
    '                            raise ValueError("message_delta 早于 message_start")',
    "                        if saw_message_delta:",
    '                            raise ValueError("响应重复收到 message_delta")',
    "                        saw_message_delta = True",
    '                        delta = getattr(event, "delta", None)',
    '                        stop_reason = getattr(delta, "stop_reason", None)',
    '                    elif kind == "message_stop":',
    "                        if not saw_message_start:",
    '                            raise ValueError("message_stop 早于 message_start")',
    "                        if not saw_message_delta:",
    '                            raise ValueError("message_stop 早于 message_delta")',
    "                        saw_message_stop = True",
    '                    elif kind == "content_block_start":',
    "                        if not saw_message_start:",
    '                            raise ValueError("内容块事件早于 message_start")',
    '                    elif kind == "content_block_delta":',
    "                        if not saw_message_start:",
    '                    elif kind == "content_block_stop":',
    "                        if not saw_message_start:",
)
PROBES = (
    ("reset", RESET),
    ("private", PRIVATE),
    ("abort", ABORT),
    ("lifecycle", LIFECYCLE),
    ("message_start", MESSAGE_START),
    ("message_stop", MESSAGE_STOP),
    ("message_delta", MESSAGE_DELTA),
    ("start", START),
    ("signature_start", SIGNATURE_START),
    ("redacted", REDACTED),
    ("block_allowlist", BLOCK_ALLOWLIST),
    ("fallback_block", FALLBACK_BLOCK),
    ("tool_start", TOOL_START),
    ("text_delta", TEXT_DELTA),
    ("thinking_delta", THINKING_DELTA),
    ("signature_delta", SIGNATURE_DELTA),
    ("delta_allowlist", DELTA_ALLOWLIST),
    ("input_delta", INPUT_DELTA),
    ("stop", STOP),
    ("ending", ENDING),
    ("tool_finish", TOOL_FINISH),
    ("usage", USAGE),
    ("deadline", DEADLINE),
    ("stall", STALL),
    ("errors", ERRORS),
    ("request_path", REQUEST_PATH),
)
STOP_REASONS = (
    '    "end_turn": "stop",',
    '    "stop_sequence": "stop",',
    '    "tool_use": "tool_use",',
    '    "max_tokens": "length",',
    '    "pause_turn": "stop",',
    '    "refusal": "error",',
    '    "model_context_window_exceeded": "error",',
)
CONTENT_TYPES = (
    "_CONTENT_BLOCK_TYPES = frozenset({",
    '    "text",',
    '    "thinking",',
    '    "redacted_thinking",',
    '    "tool_use",',
    "_CONTENT_DELTA_TYPES = frozenset({",
    '    "text_delta",',
    '    "thinking_delta",',
    '    "signature_delta",',
    '    "input_json_delta",',
)
STREAM_RETRY = (
    "        try:\n            for attempt in range(1, attempts + 1):",
    "        finally:\n            if reservation is not None:\n                reservation.release()",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _tree(relative: str) -> ast.Module:
    try:
        return ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "AnthropicProvider":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"anthropic_provider.py 缺少 AnthropicProvider.{name}")


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"Anthropic 流行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _FakeStream:
    def __init__(self, events: list, gate, gate_after: int) -> None:
        self.events = list(events)
        self.gate = gate
        self.gate_after = gate_after
        self.sent = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.gate is not None and self.sent >= self.gate_after:
            await self.gate.wait()
        if not self.events:
            raise StopAsyncIteration
        value = self.events.pop(0)
        self.sent += 1
        if isinstance(value, BaseException):
            raise value
        return value


class _FakeMessages:
    def __init__(self, holder: dict, label: str) -> None:
        self.holder = holder
        self.label = label

    async def create(self, **kwargs):
        self.holder["path"] = self.label
        self.holder["kwargs"] = kwargs
        self.holder["requests"] = self.holder.get("requests", 0) + 1
        batches = self.holder.get("batches")
        events = (self.holder["events"] if batches is None else
                  batches[min(self.holder["requests"] - 1, len(batches) - 1)])
        return _FakeStream(events, self.holder.get("gate"),
                           int(self.holder.get("gate_after", 0)))


class _FakeBeta:
    def __init__(self, holder: dict) -> None:
        self.messages = _FakeMessages(holder, "beta")


class _FakeAsyncAnthropic:
    holder: dict = {}

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.default_headers = {"x-api-key": "secret-header", "user-agent": "ua",
                                "x-stainless-arch": "arm64", "anthropic-version": "2023-06-01"}
        self.messages = _FakeMessages(type(self).holder, "messages")
        self.beta = _FakeBeta(type(self).holder)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeAnthropic:
    def __init__(self, **kwargs) -> None:
        self.base_url = "https://api.test"
        self.api_key = kwargs.get("api_key") or os.environ.get("ANTHROPIC_API_KEY") or ""
        self.auth_token = kwargs.get("auth_token") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or ""
        self.credentials = None
        self.default_headers = {"x-api-key": "secret-header", "user-agent": "ua",
                                "x-stainless-arch": "arm64", "anthropic-version": "2023-06-01"}
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _ApiError(Exception):
    pass


class _ApiStatusError(_ApiError):
    def __init__(self, message: str, *, status_code: int = 500, body=None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.body = body
        self.response = None


class _RateLimitError(_ApiError):
    def __init__(self, message: str, *, body=None, headers=None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = 429
        self.body = body
        self.response = SimpleNamespace(headers=headers) if headers is not None else None


class _ApiConnectionError(_ApiError):
    pass


class _TrackingBudget(ModelRecoveryBudget):
    def __init__(self, retries: int = 3) -> None:
        super().__init__(retries)
        self.reserve_calls = 0

    def reserve_retry(self, cancel_event=None):
        self.reserve_calls += 1
        return super().reserve_retry(cancel_event)


def _install_fake_sdk() -> None:
    anthropic_provider.anthropic = types.SimpleNamespace(
        Anthropic=_FakeAnthropic, AsyncAnthropic=_FakeAsyncAnthropic,
        APIStatusError=_ApiStatusError, RateLimitError=_RateLimitError,
        APIConnectionError=_ApiConnectionError, APIError=_ApiError, omit=object())


def _request(**overrides) -> ModelRequest:
    values = {"model": "m1", "system": "sys", "messages": (UserMessage("hi"),)}
    values.update(overrides)
    return ModelRequest(**values)


def _run(events: list, *, fallback: bool = False, abort: bool = False,
         gate=None, gate_after: int = 0, timeout: int = 120, stall: int = 120,
         request: ModelRequest | None = None, cache: bool | None = None,
         cache_ttl: str | None = None) -> tuple:
    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(events=events, gate=gate, gate_after=gate_after)
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        # 缺省不传开关，沿用配置默认值；只有显式关闭或开启保留时长的用例才传。
        options: dict[str, object] = {}
        if cache is not None:
            options["prompt_cache"] = cache
        if cache_ttl is not None:
            options["prompt_cache_ttl"] = cache_ttl
        provider = anthropic_provider.AnthropicProvider(
            ModelConfig(provider="anthropic", model="m1", api_key=Secret("k"),
                        server_side_fallback=fallback, request_timeout_seconds=timeout,
                        stream_stall_timeout=stall, **options))
        if abort:
            provider._abort_requested = True
        result = list(provider._stream_once(request or _request()))
    return provider, result


def _run_stream(batches: list[list[object]], *, retries: int = 3,
                attempts: int = 3) -> tuple:
    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(batches=batches, requests=0)
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        provider = anthropic_provider.AnthropicProvider(
            ModelConfig(provider="anthropic", model="m1", api_key=Secret(_SECRET)))
        provider._max_attempts = attempts
        provider._retry_base_delay = 0.5
        waits: list[float | None] = []

        def no_wait(timeout: float | None = None) -> bool:
            waits.append(timeout)
            return False

        provider._abort_event.wait = no_wait
        budget = _TrackingBudget(retries)
        with redirect_stderr(io.StringIO()):
            events = list(provider.stream(_request(recovery_budget=budget)))
    return events, _FakeAsyncAnthropic.holder["requests"], budget, waits


def _types(result: list) -> list[str]:
    return [event.type for event in result]


def _done(result: list):
    if not result or result[-1].type != "done":
        raise ValueError(f"Anthropic 流行为变化 缺少终态：{[event.type for event in result]}")
    return result[-1]


def _last_error(result: list):
    if not result or result[-1].type != "error":
        raise ValueError(f"Anthropic 流行为变化 缺少错误终态：{[event.type for event in result]}")
    return result[-1]


def _blocks(result: list) -> list[tuple]:
    return [(type(block).__name__,
             getattr(block, "text", None),
             getattr(block, "thinking", None),
             getattr(block, "signature", None),
             getattr(block, "redacted_data", None),
             dict(block.arguments) if hasattr(block, "arguments") else None)
            for block in _done(result).message.blocks]


def _message_start(input_tokens=None, output_tokens=None) -> SimpleNamespace:
    usage = (None if input_tokens is None and output_tokens is None else
             SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens))
    return SimpleNamespace(type="message_start", message=SimpleNamespace(usage=usage))


def _message_delta(stop_reason=None, input_tokens=None, output_tokens=None) -> SimpleNamespace:
    usage = (None if input_tokens is None and output_tokens is None else
             SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens))
    return SimpleNamespace(type="message_delta",
                           delta=SimpleNamespace(stop_reason=stop_reason), usage=usage)


def _block(index: int, block) -> SimpleNamespace:
    return SimpleNamespace(type="content_block_start", index=index, content_block=block)


def _delta(index: int, delta) -> SimpleNamespace:
    return SimpleNamespace(type="content_block_delta", index=index, delta=delta)


def _block_stop(index: int) -> SimpleNamespace:
    return SimpleNamespace(type="content_block_stop", index=index)


def _message_stop() -> SimpleNamespace:
    return SimpleNamespace(type="message_stop")


def _text(value: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="text", text=value)


def _thinking(value: str = "", signature=None) -> SimpleNamespace:
    return SimpleNamespace(type="thinking", thinking=value, signature=signature)


def _tool(call_id="c1", name="boss_search", initial=None) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=initial)


def _text_delta(value: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="text_delta", text=value)


def _thinking_delta(value: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="thinking_delta", thinking=value)


def _signature_delta(value: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="signature_delta", signature=value)


def _input_delta(value: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="input_json_delta", partial_json=value)


def _rate_limit_error(headers: dict[str, str] | None = None) -> _RateLimitError:
    message = f"限流 {_SECRET}"
    return _RateLimitError(
        message,
        body={"type": "error", "error": {"type": "rate_limit_error", "message": message}},
        headers=headers,
    )


def _success_events() -> list[SimpleNamespace]:
    return [_message_start(1), _message_delta("end_turn"), _message_stop()]


def _text_success_events() -> list[SimpleNamespace]:
    return [
        _message_start(1),
        _block(0, _text("正常")),
        _block_stop(0),
        _message_delta("end_turn"),
        _message_stop(),
    ]


def _new_provider() -> anthropic_provider.AnthropicProvider:
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        return anthropic_provider.AnthropicProvider(
            ModelConfig(provider="anthropic", model="m1", api_key=Secret("k"))
        )


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    body = _method(tree, source, "_stream_once")
    retry_stream = _method(tree, source, "_stream")
    checked = 0
    for fragment in INDEX:
        if fragment not in source:
            raise ValueError(f"anthropic_provider.py 的内容块索引校验缺少：{fragment}")
        checked += 1
    if body.count("index = _content_block_index(event)") != 3:
        raise ValueError("_stream_once 的三个内容块事件必须统一校验索引")
    checked += 1
    if body.count('raise ValueError("message_delta 之后收到内容块事件")') != 3:
        raise ValueError("_stream_once 的三个内容块事件都必须在 message_delta 之后拒绝")
    checked += 1
    if body.count('raise ValueError("内容块事件早于 message_start")') != 3:
        raise ValueError("_stream_once 的三个内容块事件都必须在 message_start 之后")
    checked += 1
    for name, fragments in PROBES:
        for fragment in fragments:
            if fragment not in body:
                raise ValueError(f"_stream_once 的 {name} 分支缺少：{fragment}")
            checked += 1
    for order in (CACHE_ORDER, LIFECYCLE_ORDER, EVENT_BRANCHES, FINISH_ORDER, EXCEPTION_ORDER):
        position = -1
        for fragment in order:
            index = body.find(fragment, position + 1)
            if index < 0:
                raise ValueError(f"_stream_once 的顺序缺少：{fragment}")
            position = index
            checked += 1
    for fragment in STOP_REASONS:
        if fragment not in source:
            raise ValueError(f"anthropic_provider.py 的停止原因映射缺少：{fragment}")
        checked += 1
    for fragment in CONTENT_TYPES:
        if fragment not in source:
            raise ValueError(f"anthropic_provider.py 的内容块或增量 allowlist 缺少：{fragment}")
        checked += 1
    for fragment in STREAM_RETRY:
        if fragment not in retry_stream:
            raise ValueError(f"_stream 的退避预算清理缺少：{fragment}")
        checked += 1
    return checked


def _text_checks() -> int:
    checked = 0
    result = _run([_message_start(5), _block(0, _text("你")), _delta(0, _text_delta("好")),
                   _block_stop(0), _message_delta("end_turn", output_tokens=2), _message_stop()])[1]
    checked += _expect_value(_types(result),
                             ["start", "text_start", "text_delta", "text_delta", "text_end", "done"],
                             "文本流事件顺序")
    checked += _expect_value([event.delta for event in result if event.type == "text_delta"],
                             ["你", "好"], "初始文本与增量")
    checked += _expect_value([event.text for event in result if event.type == "text_end"],
                             ["你好"], "文本完成事件")
    checked += _expect_value(_blocks(result), [("TextBlock", "你好", None, None, None, None)],
                             "文本终态块")
    checked += _expect_value(_done(result).message.stop_reason, "stop", "文本终态原因")
    checked += _expect_value((_done(result).message.usage.input, _done(result).message.usage.output),
                             (5, 2), "两次上报的用量合并")

    for reason, expected in (("max_tokens", "length"), ("pause_turn", "stop"),
                             ("stop_sequence", "stop")):
        result = _run([_message_start(1), _message_delta(reason), _message_stop()])[1]
        checked += _expect_value(_done(result).message.stop_reason, expected, f"停止原因 {reason}")

    result = _run([_message_start(), _block(0, _text("a")), _delta(0, _text_delta("b")),
                   _block_stop(0), _message_delta("end_turn"), _message_stop()])[1]
    checked += _expect_value(_done(result).message.usage, None, "未上报用量不伪造零")

    result = _run([_message_start(3), _block(0, _text("")), _block_stop(0),
                   _message_delta("end_turn"), _message_stop()])[1]
    checked += _expect_value(_blocks(result), [("TextBlock", "", None, None, None, None)],
                             "空文本块保留")
    checked += _expect_value(_types(result).count("text_end"), 0, "空文本不发完成事件")
    checked += _expect_value(_done(result).message.usage, None, "只上报输入时不产生用量")

    huge = "9" * 4301
    for label, events, expected in (
        ("超长输入用量",
         [_message_start(huge, "1"), _message_delta("end_turn"), _message_stop()],
         (_TOKEN_COUNT_OVERFLOW, 1)),
        ("超长前导零用量",
         [_message_start("0" * 4301, "1"), _message_delta("end_turn"), _message_stop()],
         (0, 1)),
        ("超长输出用量",
         [_message_start("1", None), _message_delta("end_turn", output_tokens=huge),
          _message_stop()],
         (1, _TOKEN_COUNT_OVERFLOW)),
        ("超长负用量",
         [_message_start("-" + huge, "1"), _message_delta("end_turn"), _message_stop()],
         (-_TOKEN_COUNT_OVERFLOW, 1)),
    ):
        result = _run(events)[1]
        checked += _expect_value(_types(result)[-1], "done", f"{label}仍完成")
        checked += _expect_value(
            (_done(result).message.usage.input, _done(result).message.usage.output),
            expected, f"{label}保留溢出哨兵")
        checked += _expect_value(
            json.loads(json.dumps({"output": _done(result).message.usage.output})),
            {"output": expected[1]}, f"{label}可序列化")
    return checked


def _thinking_checks() -> int:
    checked = 0
    result = _run([_message_start(1), _block(0, _thinking("想", "s1")),
                   _delta(0, _thinking_delta("更多")), _delta(0, _signature_delta("s1s2")),
                   _block_stop(0), _message_delta("end_turn", output_tokens=4), _message_stop()])[1]
    blocks = _blocks(result)
    checked += _expect_value(blocks[0][0], "ThinkingBlock", "思考终态块类型")
    checked += _expect_value(blocks[0][2], "想更多", "思考文本拼接")
    checked += _expect_value(blocks[0][3], "s1s2", "签名增量覆盖初始签名")
    checked += _expect_value([event.delta for event in result if event.type == "thinking_delta"],
                             ["想", "更多"], "思考增量事件")
    checked += _expect_value([event.text for event in result if event.type == "thinking_end"],
                             ["想更多"], "思考完成事件")
    checked += _expect_value(_done(result).message.blocks[0].prefix_digest is not None, True,
                             "思考块携带续接前缀摘要")

    result = _run([_message_start(1), _block(0, SimpleNamespace(type="redacted_thinking", data="cmVk")),
                   _block_stop(0), _message_delta("end_turn"), _message_stop()])[1]
    checked += _expect_value(_blocks(result),
                             [("ThinkingBlock", None, "", None, "cmVk", None)], "加密思考块")
    checked += _expect_value(_done(result).message.blocks[0].prefix_digest is not None, True,
                             "加密思考块携带续接前缀摘要")

    # 六个 16 KiB 签名正好用满 96 KiB 总量：同块重复上报同一签名只按差分计费，
    # 若把增量当绝对值，第六块的重复上报会越界。
    full = "x" * (16 * 1024)
    events = [_message_start(1)]
    for index in range(6):
        events.append(_block(index, _thinking("", full)))
        if index == 5:
            events.append(_delta(5, _signature_delta(full)))
        events.append(_block_stop(index))
    events += [_message_delta("end_turn"), _message_stop()]
    result = _run(events)[1]
    checked += _expect_value((_types(result)[-1], len(_done(result).message.blocks)),
                             ("done", 6), "签名总量按差分计费")
    return checked


def _call_checks() -> int:
    checked = 0
    result = _run([_message_start(1), _block(0, _tool()),
                   _delta(0, _input_delta('{"keyword"')), _delta(0, _input_delta(': "x"}')),
                   _block_stop(0), _message_delta("tool_use", output_tokens=6), _message_stop()])[1]
    checked += _expect_value([event.type for event in result],
                             ["start", "toolcall_start", "toolcall_delta", "toolcall_delta",
                              "toolcall_end", "done"], "工具调用事件顺序")
    checked += _expect_value([event.delta for event in result if event.type == "toolcall_delta"],
                             ['{"keyword"', ': "x"}'], "工具参数增量")
    checked += _expect_value(_blocks(result),
                             [("ToolCallBlock", None, None, None, None, {"keyword": "x"})],
                             "工具参数装配")
    checked += _expect_value(_done(result).message.stop_reason, "tool_use", "工具调用终态原因")
    end = [event for event in result if event.type == "toolcall_end"]
    checked += _expect_value((end[0].tool_call.id, end[0].tool_call.name), ("c1", "boss_search"),
                             "工具调用完成事件")

    result = _run([_message_start(1), _block(0, _tool(initial={"a": 1})), _block_stop(0),
                   _message_delta("tool_use"), _message_stop()])[1]
    checked += _expect_value(_blocks(result),
                             [("ToolCallBlock", None, None, None, None, {"a": 1})], "初始参数快照")
    checked += _expect_value(_types(result).count("toolcall_delta"), 0, "快照不产生参数增量")

    result = _run([_message_start(1), _block(0, _tool()), _block_stop(0),
                   _message_delta("tool_use"), _message_stop()])[1]
    checked += _expect_value(_blocks(result),
                             [("ToolCallBlock", None, None, None, None, {})], "无参数工具为空对象")

    result = _run([_message_start(1), _block(0, _tool()), _delta(0, _input_delta("{bad")),
                   _block_stop(0), _message_delta("tool_use"), _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(error.error, "工具调用参数不是完整 JSON object：boss_search",
                             "坏参数不产生终态消息")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "坏参数错误终态缺用量时不伪造",
    )

    result = _run([_message_start(100), _block(0, _tool()), _delta(0, _input_delta("{bad")),
                   _block_stop(0), _message_delta("tool_use", output_tokens=20), _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("error", (), 100, 20), "坏参数错误终态保留用量",
    )

    result = _run([_message_start(1), _block(0, _tool()), _message_delta("tool_use"),
                   _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(error.error, "工具调用参数流未完整结束：boss_search",
                             "未关闭的工具不产生终态消息")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "未关闭工具错误终态缺用量时不伪造",
    )

    result = _run([_message_start(100), _block(0, _tool()), _delta(0, _input_delta('{"x":1}')),
                   _message_delta("tool_use", output_tokens=20), _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("error", (), 100, 20), "未关闭工具错误终态保留用量",
    )
    return checked


def _terminal_checks() -> int:
    checked = 0
    result = _run([_message_start(1), _message_delta("refusal"), _message_stop()])[1]
    checked += _expect_value((_last_error(result).reason, _last_error(result).error),
                             ("error", "模型以安全原因拒绝"), "安全拒绝收敛为错误")
    checked += _expect_value("done" in _types(result), False, "安全拒绝不产生终态消息")
    error = _last_error(result)
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "安全拒绝缺用量时不伪造用量",
    )

    result = _run([_message_start(100), _message_delta("refusal", output_tokens=20),
                   _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value("done" in _types(result), False, "拒答带用量仍不产生 done")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("error", (), 100, 20), "拒答错误终态保留用量",
    )

    result = _run([_message_start(0), _message_delta("refusal", output_tokens=0),
                   _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.message.usage.input, error.message.usage.output),
        (0, 0), "拒答显式零用量不当作缺失",
    )

    result = _run([_message_start(1)], abort=True)[1]
    checked += _expect_value((_last_error(result).reason, _last_error(result).error),
                             ("aborted", "请求已取消"), "开始前取消")

    gate = asyncio.Event()
    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(
        events=[_message_start(1), _block(0, _text()), _delta(0, _text_delta("a"))],
        gate=gate, gate_after=3)
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        provider = anthropic_provider.AnthropicProvider(
            ModelConfig(provider="anthropic", model="m1", api_key=Secret("k")))
        seen = []
        for event in provider._stream_once(_request()):
            seen.append(event)
            if event.type == "text_delta":
                provider.request_abort()
                gate.set()
    checked += _expect_value((seen[-1].reason, seen[-1].error),
                             ("aborted", "请求已取消"), "中途取消")
    checked += _expect_value("done" in _types(seen), False, "中途取消不产生终态消息")

    started_provider, result = _run([_message_start(1)], gate=asyncio.Event(), gate_after=0,
                                    timeout=1)
    del started_provider
    checked += _expect_value(_last_error(result).reason, "error", "总时限错误原因")
    checked += _expect_value(_last_error(result).error.startswith("模型请求超过 1 秒总时限"), True,
                             "总时限错误文案")
    # 停滞与总时限分开：停滞先到报「连续 N 秒无输出」，诊断按传输错误保留 provider。
    stalled_provider, result = _run([_message_start(1)], gate=asyncio.Event(), gate_after=0,
                                    timeout=60, stall=1)
    checked += _expect_value(_last_error(result).reason, "error", "停滞错误原因")
    stalled_message = _last_error(result).error
    checked += _expect_value(stalled_message, "模型请求连续 1 秒无输出，判定为停滞", "停滞错误文案")
    checked += _expect_value(
        (stalled_provider._last_error_retryable, _last_error(result).error_info.provider,
         _last_error(result).error_info.source, _last_error(result).error_info.retryable),
        (True, "anthropic", "transport_error", True), "停滞诊断与重试标记")
    stalled_pump = stalled_provider._last_pump
    checked += _expect_value(stalled_pump is not None and stalled_pump.worker_done, True,
                             "停滞错误路径泵收尾")
    # 停滞先到但已请求取消：仍收敛为取消终态，不带停滞诊断。
    aborted_provider, result = _run([_message_start(1)], gate=asyncio.Event(), gate_after=0,
                                    timeout=60, stall=1, abort=True)
    checked += _expect_value(
        (_last_error(result).reason, _last_error(result).error),
        ("aborted", "请求已取消"), "停滞与取消竞争")
    checked += _expect_value(aborted_provider._last_error_retryable, False, "停滞取消不重试")
    aborted_pump = aborted_provider._last_pump
    checked += _expect_value(aborted_pump is not None and aborted_pump.worker_done, True,
                             "停滞取消错误路径泵收尾")
    provider, _ = _run([_ApiStatusError("过载", status_code=529,
                                        body={"type": "error", "error": {"type": "overloaded_error",
                                                                          "message": "过载"}})])
    checked += _expect_value(provider._last_error_retryable, True, "可重试状态标记")
    provider, _ = _run([_message_start(1), _message_delta("end_turn"), _message_stop()])
    checked += _expect_value(provider._last_error_retryable, False, "每次尝试重置重试标记")
    return checked


def _context_window_checks() -> int:
    checked = 0
    provider, result = _run([
        _message_start(1), _block(0, _text("你")), _delta(0, _text_delta("好")),
        _block_stop(0), _message_delta("model_context_window_exceeded", output_tokens=2),
        _message_stop(),
    ])
    error = _last_error(result)
    types_seen = _types(result)
    checked += _expect_value(
        (types_seen, "done" in types_seen, "toolcall_end" in types_seen),
        (["start", "text_start", "text_delta", "text_delta", "text_end", "error"],
         False, False),
        "上下文窗口超限文本路径终态",
    )
    checked += _expect_value(
        (error.reason, error.error, error.error_info.provider, error.error_info.source,
         error.error_info.code, error.error_info.provider_code, error.error_info.status_code,
         error.error_info.retryable),
        ("error", "模型上下文窗口已超出", "anthropic", "stream_error",
         "CONTEXT_OVERFLOW", "model_context_window_exceeded", 200, False),
        "上下文窗口超限文本路径错误分类",
    )
    checked += _expect_value(
        (provider._last_error_retryable, provider._last_error_retry_after),
        (False, None),
        "上下文窗口超限文本路径不可重试",
    )
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("error", (), 1, 2), "上下文窗口超限错误终态保留用量",
    )

    huge = "9" * 4301
    result = _run([
        _message_start("-" + huge),
        _message_delta("model_context_window_exceeded", output_tokens="1"),
        _message_stop(),
    ])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.message.usage.input, error.message.usage.output),
        (-_TOKEN_COUNT_OVERFLOW, 1), "上下文窗口超限保留异常用量哨兵",
    )

    provider, result = _run([
        _message_start(1), _block(0, _tool()), _delta(0, _input_delta('{"keyword":"x"}')),
        _block_stop(0), _message_delta("model_context_window_exceeded", output_tokens=6),
        _message_stop(),
    ])
    error = _last_error(result)
    types_seen = _types(result)
    checked += _expect_value(
        (types_seen, "done" in types_seen, "toolcall_end" in types_seen,
         any(event.tool_call is not None for event in result)),
        (["start", "toolcall_start", "toolcall_delta", "error"], False, False, False),
        "上下文窗口超限工具路径无执行终态",
    )
    checked += _expect_value(
        (error.error_info.code, error.error_info.provider_code,
         error.error_info.retryable, provider._last_error_retryable,
         provider._last_error_retry_after),
        ("CONTEXT_OVERFLOW", "model_context_window_exceeded", False, False, None),
        "上下文窗口超限工具路径错误分类",
    )

    provider, result = _run([
        _message_start(1), _block(0, _tool()), _delta(0, _input_delta('{"keyword":')),
        _block_stop(0), _message_delta("model_context_window_exceeded"), _message_stop(),
    ])
    checked += _expect_value(
        (_last_error(result).error, _last_error(result).error_info.code,
         "done" in _types(result), "toolcall_end" in _types(result)),
        ("模型上下文窗口已超出", "CONTEXT_OVERFLOW", False, False),
        "上下文窗口超限优先于截断工具参数错误",
    )

    events, requests, budget, waits = _run_stream([
        [_message_start(1), _message_delta("model_context_window_exceeded"), _message_stop()],
        _success_events(),
    ])
    error = events[-1]
    checked += _expect_value(
        (_types(events), requests, waits, budget.remaining, budget.reserve_calls,
         error.error_info.code, error.error_info.retryable),
        (["start", "error"], 1, [], 3, 0, "CONTEXT_OVERFLOW", False),
        "上下文窗口超限无输出仍不自动重试且不耗恢复预算",
    )

    private_history = (AssistantMessage((ThinkingBlock(thinking="t", signature="s"),)),
                       UserMessage("hi"))
    result = _run(
        [_message_start(1), _message_delta("model_context_window_exceeded"), _message_stop()],
        request=_request(messages=private_history),
    )[1]
    info = _last_error(result).error_info
    checked += _expect_value(
        (info.code, info.provider_code),
        ("CONTEXT_OVERFLOW", None),
        "私有续接保留超限分类并隐藏 provider code",
    )
    return checked


def _unknown_stop_checks() -> int:
    checked = 0
    for label, events, message in (
        ("未知停止原因",
         [_message_start(1), _message_delta("future_reason"), _message_stop()],
         "模型返回未识别的停止原因：future_reason"),
    ):
        provider, result = _run(events)
        error = _last_error(result)
        checked += _expect_value(
            (error.reason, error.error, error.error_info, "done" in _types(result),
             "toolcall_end" in _types(result), provider._last_error_retryable,
             provider._last_error_retry_after),
            ("error", message, None, False, False, False, None),
            label,
        )
        checked += _expect_value(
            (error.message.stop_reason, error.message.blocks, error.message.usage),
            ("error", (), None), f"{label}错误终态缺用量时不伪造",
        )

    provider, result = _run([
        _message_start(100), _message_delta("future_reason", output_tokens=20), _message_stop(),
    ])
    error = _last_error(result)
    checked += _expect_value(
        (error.error, error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("模型返回未识别的停止原因：future_reason", "error", (), 100, 20),
        "未知停止原因错误终态保留用量",
    )

    provider, result = _run([
        _message_start(1), _block(0, _tool()), _delta(0, _input_delta('{"x":1}')),
        _block_stop(0), _message_delta("future_reason"), _message_stop(),
    ])
    checked += _expect_value(
        (_last_error(result).error, "done" in _types(result),
         "toolcall_end" in _types(result),
         any(event.tool_call is not None for event in result),
         provider._last_error_retryable),
        ("模型返回未识别的停止原因：future_reason", False, False, False, False),
        "未知停止原因不产生可执行工具终态",
    )

    events, requests, budget, waits = _run_stream([
        [_message_start(1), _message_delta(f"future_{_SECRET}"), _message_stop()],
        _success_events(),
    ])
    error = events[-1]
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         "retry_start" in _types(events), "retry_end" in _types(events),
         _SECRET in error.error, "<redacted>" in error.error),
        (1, [], 3, 0, False, False, False, True),
        "未知停止原因脱敏且不自动重试",
    )
    return checked


def _error_checks() -> int:
    checked = 0
    result = _run([_ApiStatusError("过载", status_code=529,
                                   body={"type": "error", "error": {"type": "overloaded_error",
                                                                     "message": "过载"}})])[1]
    error = _last_error(result)
    checked += _expect_value(error.error, "模型服务暂时不可用，稍后自动重试", "529 错误文案")
    checked += _expect_value((error.error_info.provider_code, error.error_info.retryable),
                             ("overloaded_error", True), "529 诊断信息")
    checked += _expect_value(_types(result), ["start", "error"], "状态错误终止流")

    provider, result = _run([_ApiStatusError(f"过载 {_SECRET}", status_code=529, body={})])
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.provider, error.error_info.source,
         error.error_info.status_code, error.error_info.provider_code,
         error.error_info.retryable, error.error),
        (True, "anthropic", "http_error", 529, None, True,
         "模型服务暂时不可用，稍后自动重试"),
        "裸 529 公开诊断可重试",
    )
    checked += _expect_value(_SECRET in error.error, False, "529 不回显原始异常文本")

    for status, expected, retryable in ((400, "接口错误 400", False),
                                        (401, "模型服务认证失败，请检查凭据或权限", False),
                                        (402, "接口错误 402", None),
                                        (403, "模型服务认证失败，请检查凭据或权限", False)):
        provider, result = _run([_ApiStatusError(f"拒绝 {_SECRET}", status_code=status, body={})])
        error = _last_error(result)
        checked += _expect_value(
            (provider._last_error_retryable, error.error_info.status_code,
             error.error_info.retryable, error.error),
            (False, status, retryable, expected), f"{status} 不可重试",
        )

    provider, result = _run([_ApiStatusError(f"服务错误 {_SECRET}", status_code=500, body={})])
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.retryable, error.error),
        (True, True, "模型服务暂时不可用，稍后自动重试"), "500 诊断与重试一致",
    )

    result = _run([_RateLimitError(f"慢点 {_SECRET}", body={"type": "error",
                                                 "error": {"type": "rate_limit_error",
                                                           "message": f"慢点 {_SECRET}"}})])[1]
    error = _last_error(result)
    checked += _expect_value(error.error, "模型请求被限流，稍后自动重试", "限流错误文案")
    checked += _expect_value((error.error_info.retryable, _SECRET in error.error,
                              "<redacted>" in error.error),
                             (True, False, False), "限流可重试且不回显原文")

    provider, result = _run([_RateLimitError(f"慢点 {_SECRET}", body={})])
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.retryable, error.error),
        (True, None, "模型请求被限流，稍后自动重试"),
        "裸 429 诊断保持未知且仍沿用自动重试",
    )

    quota = _ApiStatusError(
        f"额度耗尽 {_SECRET}", status_code=429,
        body={"type": "error", "error": {"type": "insufficient_quota",
                                         "message": f"额度耗尽 {_SECRET}"}})
    provider, result = _run([quota])
    error = _last_error(result)
    checked += _expect_value(
        (error.error, error.error_info.provider_code, error.error_info.retryable,
         provider._last_error_retryable, _SECRET in error.error),
        ("模型配额已用尽，请检查账单或更换模型", "insufficient_quota", False, False, False),
        "配额耗尽与瞬时限流文案及重试判定区分",
    )

    result = _run([_ApiConnectionError(f"断线 {_SECRET}")])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.error, error.error_info.source, error.error_info.retryable,
         _SECRET in error.error),
        ("模型服务暂时不可用，稍后自动重试", "transport_error", True, False),
        "连接错误文案与可重试诊断",
    )

    if SDK_TRANSPORT_ERRORS:
        transport = type("ConnectError", (SDK_TRANSPORT_ERRORS[0],), {})(
            f"传输断线 {_SECRET}")
        result = _run([transport])[1]
        error = _last_error(result)
        checked += _expect_value(
            (error.error, error.error_info.source, error.error_info.retryable,
             error.error_info.transport_cause is not None,
             _SECRET in error.error),
            ("模型服务暂时不可用，稍后自动重试", "transport_error", True, True, False),
            "SDK 传输异常按可重试收敛",
        )

    stream_error = SimpleNamespace(
        type="error",
        error=SimpleNamespace(type="overloaded_error", message=f"上游过载 {_SECRET}"))
    provider, result = _run([stream_error])
    error = _last_error(result)
    checked += _expect_value(
        (error.reason, error.error, error.error_info.provider, error.error_info.source,
         error.error_info.status_code, error.error_info.provider_code,
         error.error_info.retryable, provider._last_error_retryable,
         provider._last_error_retry_after, _SECRET in error.error),
        ("error", "模型服务暂时不可用，稍后自动重试", "anthropic", "stream_error",
         200, "overloaded_error", True, True, None, False),
        "流内 error 事件收敛为可重试结构化错误",
    )

    events, requests, budget, waits = _run_stream([[stream_error], _success_events()])
    checked += _expect_value(
        (_types(events), requests, waits, budget.remaining, budget.reserve_calls),
        (["start", "retry_start", "retry_end", "done"], 2, [0.5], 2, 1),
        "流内 error 在输出前自动重试并恢复",
    )

    after_output = [SimpleNamespace(type="error",
                                    error=SimpleNamespace(type="overloaded_error",
                                                          message=f"上游过载 {_SECRET}"))]
    events, requests, budget, waits = _run_stream(
        [[_message_start(1), _block(0, _text()), _delta(0, _text_delta("已输出")),
          _block_stop(0), *after_output], _success_events()])
    error = events[-1]
    checked += _expect_value(
        (_types(events), requests, waits, budget.remaining, budget.reserve_calls,
         error.error, "retry_start" in _types(events)),
        (["start", "text_start", "text_delta", "text_end", "error"], 1, [], 3, 0,
         "模型服务暂时不可用，稍后自动重试", False),
        "流内 error 在输出后不自动重试",
    )

    provider, result = _run([stream_error], abort=True)
    checked += _expect_value(
        (_types(result), result[-1].reason), (["start", "error"], "aborted"),
        "取消请求仍归 aborted 而非流内错误",
    )

    result = _run([RuntimeError("随便")])[1]
    checked += _expect_value(_last_error(result).error, "模型流处理异常（RuntimeError）",
                             "未知异常收敛")

    result = _run([_message_start(1), _block(0, _text()),
                   _delta(0, _text_delta("x" * (1024 * 1024 + 1))), _block_stop(0),
                   _message_stop()])[1]
    checked += _expect_value(_last_error(result).error,
                             "模型文本与思考输出超过本地 UTF-8 字节上限", "文本预算超限")

    result = _run([_message_start(1), _block(0, _tool()),
                   _delta(0, _input_delta("x" * (1024 * 1024 + 1))), _block_stop(0),
                   _message_stop()])[1]
    checked += _expect_value(_last_error(result).error,
                             "工具参数入账（account）超过本地字节上限", "工具预算超限")
    return checked


def _request_checks() -> int:
    checked = 0
    _, result = _run([_message_start(1), _message_delta("end_turn"), _message_stop()])
    checked += _expect_value(result[-1].type, "done", "默认路径完成")
    holder = _FakeAsyncAnthropic.holder
    checked += _expect_value(holder["path"], "messages", "默认走 messages.create")
    kwargs = holder["kwargs"]
    checked += _expect_value((kwargs["model"], kwargs["system"], kwargs["stream"]),
                             ("m1", "sys", True), "请求基本字段")
    checked += _expect_value(kwargs["messages"], [{"role": "user", "content": "hi"}],
                             "消息翻译")
    headers = kwargs["extra_headers"]
    checked += _expect_value(("x-api-key" in headers, "x-stainless-arch" in headers,
                              "user-agent" in headers),
                             (True, False, False), "请求头过滤")

    _, result = _run([_message_start(1), _message_delta("end_turn"), _message_stop()],
                     fallback=True)
    checked += _expect_value(result[-1].type, "done", "fallback 路径完成")
    kwargs = _FakeAsyncAnthropic.holder["kwargs"]
    checked += _expect_value(_FakeAsyncAnthropic.holder["path"], "beta", "fallback 走 beta 接口")
    checked += _expect_value((kwargs["betas"], kwargs["fallbacks"]),
                             (["server-side-fallback-2026-07-01"], "default"), "fallback 参数")

    _, result = _run([_message_start(1), _message_delta("end_turn"), _message_stop()],
                     request=_request(tools=(ToolSpec(name="boss_search", description="搜索",
                                                      input_schema={"type": "object"}),),
                                      thinking={"type": "enabled", "budget_tokens": 1024},
                                      effort="high"))
    kwargs = _FakeAsyncAnthropic.holder["kwargs"]
    checked += _expect_value(result[-1].type, "done", "带工具请求完成")
    checked += _expect_value(kwargs["tools"][0]["name"], "boss_search", "工具定义传递")
    checked += _expect_value(kwargs["thinking"], {"type": "enabled", "budget_tokens": 1024},
                             "思考配置传递")
    checked += _expect_value(kwargs["output_config"], {"effort": "high"}, "effort 传递")
    return checked


def _cache_checks() -> int:
    checked = 0
    ephemeral = {"type": "ephemeral"}
    turn = ModelTaskContext(purpose="turn", request_index=0)
    plain = ("sys", [{"role": "user", "content": "hi"}])
    marked = ([{"type": "text", "text": "sys", "cache_control": ephemeral}],
              [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": ephemeral}]}])

    def captured(request: ModelRequest, events: list | None = None, **options) -> tuple:
        _, result = _run(events or [_message_start(1), _message_delta("end_turn"), _message_stop()],
                         request=request, **options)
        return dict(_FakeAsyncAnthropic.holder["kwargs"]), _done(result).message

    # 只有回合请求带断点：系统提示与末条 user 消息各一处；其余用途与关闭开关时保持原形状。
    turn_kwargs, _ = captured(_request(task_context=turn))
    checked += _expect_value((turn_kwargs["system"], turn_kwargs["messages"]), marked,
                             "回合请求在系统提示与末条消息各带一处断点")
    for label, purpose in (("摘要", "compaction"), ("连接检查", "connection_check")):
        kwargs, _ = captured(_request(task_context=ModelTaskContext(purpose=purpose, request_index=0)))
        checked += _expect_value((kwargs["system"], kwargs["messages"]), plain, f"{label}请求不带断点")
    kwargs, _ = captured(_request())
    checked += _expect_value((kwargs["system"], kwargs["messages"]), plain, "无任务上下文的请求不带断点")
    # 断点只写在内容块里：带断点的请求与不带断点的请求有同一组顶层参数。
    checked += _expect_value(sorted(turn_kwargs), sorted(kwargs), "断点不新增顶层参数")
    kwargs, _ = captured(_request(task_context=turn), cache=False)
    checked += _expect_value((kwargs["system"], kwargs["messages"]), plain, "关闭开关后回合请求不带断点")
    kwargs, _ = captured(_request(task_context=turn), fallback=True)
    checked += _expect_value(
        (_FakeAsyncAnthropic.holder["path"], kwargs["system"], kwargs["messages"]),
        ("beta", *marked), "beta 路径同样带断点")
    # 显式保留时长只进入断点，不新增顶层参数；非回合请求与关闭开关的请求仍保持原形状。
    ttl_ephemeral = {"type": "ephemeral", "ttl": "1h"}
    ttl_marked = ([{"type": "text", "text": "sys", "cache_control": ttl_ephemeral}],
                  [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": ttl_ephemeral}]}])
    ttl_kwargs, _ = captured(_request(task_context=turn), cache_ttl="1h")
    checked += _expect_value((ttl_kwargs["system"], ttl_kwargs["messages"]), ttl_marked,
                             "显式保留时长进入回合断点")
    checked += _expect_value(sorted(ttl_kwargs), sorted(turn_kwargs),
                             "保留时长不新增顶层参数")
    kwargs, _ = captured(_request(task_context=ModelTaskContext(purpose="compaction", request_index=0)),
                         cache_ttl="1h")
    checked += _expect_value((kwargs["system"], kwargs["messages"]), plain,
                             "非回合请求不带保留时长")
    kwargs, _ = captured(_request(task_context=turn), cache=False, cache_ttl="1h")
    checked += _expect_value((kwargs["system"], kwargs["messages"]), plain,
                             "关闭开关后显式保留时长不生效")

    # 工具回合：断点落在最后一个工具结果上；更早的消息、工具定义与回放的思考块保持原样。
    tools = [{"name": "boss_search", "description": "搜索", "input_schema": {"type": "object"}}]
    replayed = ThinkingBlock(thinking="t", signature="s",
                             prefix_digest=anthropic_prefix_digest("sys", tools, plain[1]))
    history = (UserMessage("hi"),
               AssistantMessage((replayed, ToolCallBlock("c1", "boss_search", {"q": 1}),
                                 ToolCallBlock("c2", "boss_search", {"q": 2}))),
               ToolResultsMessage((ToolResultItem("c1", "ok"), ToolResultItem("c2", "bad", True))))
    earlier = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [
            {"type": "thinking", "thinking": "t", "signature": "s"},
            {"type": "tool_use", "id": "c1", "name": "boss_search", "input": {"q": 1}},
            {"type": "tool_use", "id": "c2", "name": "boss_search", "input": {"q": 2}}]},
    ]
    first_result = {"type": "tool_result", "tool_use_id": "c1", "content": "ok"}
    last_result = {"type": "tool_result", "tool_use_id": "c2", "content": "bad", "is_error": True}
    request = _request(messages=history, task_context=turn,
                       tools=(ToolSpec(name="boss_search", description="搜索",
                                       input_schema={"type": "object"}),))
    thinking_events = [_message_start(1), _block(0, _thinking("想", "s1")), _block_stop(0),
                       _message_delta("end_turn"), _message_stop()]
    kwargs, message = captured(request, list(thinking_events))
    checked += _expect_value(
        kwargs["messages"],
        earlier + [{"role": "user", "content": [first_result, {**last_result, "cache_control": ephemeral}]}],
        "工具回合只标记最后一个工具结果")
    checked += _expect_value(kwargs["tools"], tools, "工具定义不带断点")
    # 续接：新思考块绑定的是不带断点的前缀，开关开闭得到同一个摘要，下一次请求才能回放。
    expected = anthropic_prefix_digest(
        "sys", tools, earlier + [{"role": "user", "content": [first_result, last_result]}])
    _, without = captured(request, list(thinking_events), cache=False)
    checked += _expect_value((message.blocks[0].prefix_digest, without.blocks[0].prefix_digest),
                             (expected, expected), "断点不进入思考块的前缀摘要")
    _, with_ttl = captured(request, list(thinking_events), cache_ttl="1h")
    checked += _expect_value(with_ttl.blocks[0].prefix_digest, expected,
                             "保留时长不进入思考块的前缀摘要")
    return checked


def _protocol_error_checks() -> int:
    checked = 0

    def fails(label: str, events: list) -> int:
        result = _run(events)[1]
        error = _last_error(result)
        return _expect_value((error.error, "done" in _types(result)),
                             ("模型流处理异常（ValueError）", False), label)

    checked += fails("重复内容块索引", [_message_start(1), _block(0, _text()), _block(0, _text()),
                                        _block_stop(0), _message_delta("end_turn"), _message_stop()])
    checked += fails("重复关闭内容块", [_message_start(1), _block(0, _text()),
                                        _block_stop(0), _block_stop(0),
                                        _message_delta("end_turn"), _message_stop()])
    checked += fails("文本增量错置到思考块", [_message_start(1), _block(0, _thinking()),
                                              _delta(0, _text_delta("x")), _block_stop(0),
                                              _message_delta("end_turn"), _message_stop()])
    checked += fails("无活动文本块", [_message_start(1), _delta(0, _text_delta("x")),
                                      _message_delta("end_turn"), _message_stop()])
    checked += fails("思考增量错置到文本块", [_message_start(1), _block(0, _text()),
                                              _delta(0, _thinking_delta("x")), _block_stop(0),
                                              _message_delta("end_turn"), _message_stop()])
    checked += fails("签名增量无活动思考块", [_message_start(1), _block(0, _text()),
                                              _delta(0, _signature_delta("s")), _block_stop(0),
                                              _message_delta("end_turn"), _message_stop()])
    checked += fails("空签名增量", [_message_start(1), _block(0, _thinking()),
                                    _delta(0, _signature_delta("")), _block_stop(0),
                                    _message_delta("end_turn"), _message_stop()])
    checked += fails("参数增量无活动工具块", [_message_start(1), _delta(0, _input_delta("x")),
                                              _message_delta("end_turn"), _message_stop()])
    checked += fails("快照与增量冲突", [_message_start(1), _block(0, _tool(initial={"a": 1})),
                                        _delta(0, _input_delta('{"a": 2}')), _block_stop(0),
                                        _message_delta("tool_use"), _message_stop()])
    checked += fails("加密思考块为空", [_message_start(1),
                                        _block(0, SimpleNamespace(type="redacted_thinking", data="")),
                                        _block_stop(0), _message_delta("end_turn"), _message_stop()])
    checked += fails("服务端 fallback 块", [_message_start(1),
                                            _block(0, SimpleNamespace(type="fallback")),
                                            _block_stop(0), _message_delta("end_turn"),
                                            _message_stop()])
    checked += fails("工具标识为空", [_message_start(1), _block(0, _tool(call_id="")),
                                      _block_stop(0), _message_delta("tool_use"), _message_stop()])
    checked += fails("工具标识重复", [_message_start(1), _block(0, _tool(call_id="c1")),
                                      _block_stop(0), _block(1, _tool(call_id="c1")),
                                      _block_stop(1), _message_delta("tool_use"), _message_stop()])
    checked += fails("工具名称为空", [_message_start(1), _block(0, _tool(name="")),
                                      _block_stop(0), _message_delta("tool_use"), _message_stop()])
    checked += fails("初始参数不是对象", [_message_start(1), _block(0, _tool(initial=[1, 2])),
                                          _block_stop(0), _message_delta("tool_use"), _message_stop()])
    checked += fails("初始签名超过预算",
                     [_message_start(1), _block(0, _thinking("", "x" * (16 * 1024 + 1))),
                      _block_stop(0), _message_delta("end_turn"), _message_stop()])
    checked += fails("加密思考块超过预算",
                     [_message_start(1), _block(0, SimpleNamespace(type="redacted_thinking",
                                                                   data="x" * (16 * 1024 + 1))),
                      _block_stop(0), _message_delta("end_turn"), _message_stop()])
    checked += fails("message_stop 之后仍有事件", [_message_start(1), _message_delta("end_turn"),
                                                   _message_stop(), _message_stop()])
    checked += fails("缺少 message_stop", [_message_start(1), _block(0, _text()),
                                            _delta(0, _text_delta("x")), _block_stop(0),
                                            _message_delta("end_turn")])
    checked += fails("工具响应缺少思考签名",
                     [_message_start(1), _block(0, _thinking("想")), _block_stop(0),
                      _block(1, _tool(initial={})), _block_stop(1), _message_delta("tool_use"),
                      _message_stop()])
    return checked


def _unknown_content_checks() -> int:
    checked = 0

    legal = _run([
        _message_start(1),
        _block(0, _text("a")), _delta(0, _text_delta("b")), _block_stop(0),
        _block(1, _thinking("t", "s1")), _delta(1, _thinking_delta("u")), _block_stop(1),
        _block(2, SimpleNamespace(type="redacted_thinking", data="cmVk")), _block_stop(2),
        _block(3, _tool(initial={"q": 1})), _block_stop(3),
        _message_delta("tool_use"), _message_stop(),
    ])[1]
    checked += _expect_value(
        _types(legal),
        ["start", "text_start", "text_delta", "text_delta", "text_end",
         "thinking_start", "thinking_delta", "thinking_delta", "thinking_end",
         "toolcall_start", "toolcall_end", "done"],
        "合法内容块逐事件不变",
    )
    checked += _expect_value(
        [block[0] for block in _blocks(legal)],
        ["TextBlock", "ThinkingBlock", "ThinkingBlock", "ToolCallBlock"],
        "合法内容块终态不变",
    )

    unknown_type = "future_" + _SECRET
    unknown_delta = SimpleNamespace(type="future_delta_" + _SECRET, text=_SECRET)
    cases = (
        ("未知工具块仅带初始 input", [
            _message_start(1),
            _block(0, SimpleNamespace(type=unknown_type, id="call-1", name="boss_search",
                                      input={"query": _SECRET})),
            _block_stop(0), _message_delta("tool_use"), _message_stop(),
        ]),
        ("未知块带未知 delta", [
            _message_start(1), _block(0, SimpleNamespace(type=unknown_type)),
            _delta(0, unknown_delta), _block_stop(0),
            _message_delta("tool_use"), _message_stop(),
        ]),
        ("未知块带 input_json_delta", [
            _message_start(1), _block(0, SimpleNamespace(type=unknown_type)),
            _delta(0, _input_delta('{"query": "' + _SECRET + '"}')),
            _block_stop(0), _message_delta("tool_use"), _message_stop(),
        ]),
        ("已知文本块带未知 delta", [
            _message_start(1), _block(0, _text("a")), _delta(0, unknown_delta),
            _block_stop(0), _message_delta("end_turn"), _message_stop(),
        ]),
        ("零内容块加 tool_use", [
            _message_start(1), _message_delta("tool_use"), _message_stop(),
        ]),
        ("文本加未知工具块加 tool_use", [
            _message_start(1), _block(0, _text("a")), _delta(0, _text_delta("b")),
            _block_stop(0),
            _block(1, SimpleNamespace(type=unknown_type, id="call-1", name="boss_search",
                                      input={"query": _SECRET})),
            _block_stop(1), _message_delta("tool_use"), _message_stop(),
        ]),
    )
    for label, events in cases:
        provider, result = _run(events)
        error = _last_error(result)
        types_seen = _types(result)
        checked += _expect_value(
            (error.reason, error.error, error.error_info,
             provider._last_error_retryable, provider._last_error_retry_after,
             "done" in types_seen, "toolcall_end" in types_seen,
             any(event.message is not None for event in result),
             _SECRET in error.error),
            ("error", "模型流处理异常（ValueError）", None, False, None,
             False, False, False, False),
            label + "错误终态",
        )

        stream_events, requests, budget, waits = _run_stream([events, _success_events()])
        stream_types = _types(stream_events)
        checked += _expect_value(
            (requests, waits, budget.remaining, budget.reserve_calls,
             "retry_start" in stream_types, "retry_end" in stream_types,
             "done" in stream_types, "toolcall_end" in stream_types),
            (1, [], 3, 0, False, False, False, False),
            label + "不重试且不耗恢复预算",
        )
    return checked


def _termination_checks() -> int:
    checked = 0

    def fails(label: str, events: list, expected: str = "模型流处理异常（ValueError）") -> int:
        provider, result = _run(events)
        error = _last_error(result)
        return _expect_value(
            (error.reason, error.error, "done" in _types(result),
             provider._last_error_retryable, provider._last_error_retry_after),
            ("error", expected, False, False, None),
            label,
        )

    result = _run([
        _message_start(1),
        _block(0, _text("a")), _block_stop(0),
        _block(1, _thinking("b", "s")), _block_stop(1),
        _block(2, _tool()), _block_stop(2),
        _message_delta("tool_use"), _message_stop(),
    ])[1]
    checked += _expect_value(
        (_types(result)[-1], [type(block).__name__ for block in _done(result).message.blocks]),
        ("done", ["TextBlock", "ThinkingBlock", "ToolCallBlock"]),
        "顺序合法的混合内容块流正常完成",
    )
    checked += fails("文本块未关闭", [
        _message_start(1), _block(0, _text("a")), _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("思考块未关闭", [
        _message_start(1), _block(0, _thinking("a", "s")), _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("工具块未关闭", [
        _message_start(1), _block(0, _tool()), _message_delta("tool_use"), _message_stop(),
    ], "工具调用参数流未完整结束：boss_search")
    checked += fails("关闭尚未开始的内容块", [
        _message_start(1), _block_stop(0), _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("关闭另一个尚未开始的内容块", [
        _message_start(1), _block(0, _text("a")), _block_stop(1),
        _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("缺少内容块索引", [
        _message_start(1), SimpleNamespace(type="content_block_start", content_block=_text("a")),
        _message_delta("end_turn"), _message_stop(),
    ])
    for label, index in (("字符串", "0"), ("布尔", True), ("负数", -1), ("浮点", 0.0)):
        checked += fails(f"{label}内容块索引", [
            _message_start(1), _block(index, _text("a")), _block_stop(0),
            _message_delta("end_turn"), _message_stop(),
        ])
    checked += fails("增量索引类型无效", [
        _message_start(1), _block(0, _text()), _delta(True, _text_delta("x")), _block_stop(0),
        _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("关闭索引类型无效", [
        _message_start(1), _block(0, _text()), _block_stop("0"),
        _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("内容块索引跳号", [
        _message_start(1), _block(1, _text()), _block_stop(1),
        _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("前一个内容块尚未关闭", [
        _message_start(1), _block(0, _text()), _block(1, _text()),
        _block_stop(0), _block_stop(1), _message_delta("end_turn"), _message_stop(),
    ])
    checked += fails("message_delta 后开始内容块", [
        _message_start(1), _message_delta("end_turn"), _block(0, _text()), _block_stop(0),
        _message_stop(),
    ])
    checked += fails("message_delta 后增量", [
        _message_start(1), _block(0, _text()), _message_delta("end_turn"),
        _delta(0, _text_delta("x")), _message_stop(),
    ])
    checked += fails("message_delta 后关闭内容块", [
        _message_start(1), _block(0, _text()), _message_delta("end_turn"), _block_stop(0),
        _message_stop(),
    ])
    checked += fails("缺少 message_delta", [_message_start(1), _message_stop()])
    checked += fails("内容块关闭但缺少 message_delta", [
        _message_start(1), _block(0, _text()), _block_stop(0), _message_stop(),
    ])
    checked += fails("message_delta 停止原因为空", [
        _message_start(1), _message_delta(None), _message_stop(),
    ])
    for label, reason in (("空字符串", ""), ("空白字符串", "  "),
                          ("带首尾空白", " end_turn "), ("整数", 1),
                          ("布尔", True), ("列表", ["end_turn"])):
        checked += fails(f"停止原因{label}", [
            _message_start(1), _message_delta(reason), _message_stop(),
        ])

    result = _run([_message_start(1), _message_delta([_SECRET]), _message_stop()])[1]
    error = _last_error(result)
    checked += _expect_value(
        (error.reason, error.error, _SECRET in error.error, "done" in _types(result)),
        ("error", "模型流处理异常（ValueError）", False, False),
        "非法停止原因错误不泄露原值",
    )

    events, requests, budget, waits = _run_stream([
        [_message_start(1), _message_delta(None), _message_stop()],
        _success_events(),
    ])
    error = events[-1]
    checked += _expect_value(
        (_types(events), requests, waits, budget.remaining, budget.reserve_calls,
         error.type, error.error, "retry_start" in _types(events), "retry_end" in _types(events)),
        (["start", "error"], 1, [], 3, 0, "error", "模型流处理异常（ValueError）", False, False),
        "缺失停止原因不自动重试",
    )
    return checked


def _lifecycle_checks() -> int:
    checked = 0
    cases = (
        ("重复 message_start",
         [_message_start(100, 1), _message_start(2, 99),
          _message_delta("max_tokens", output_tokens=50), _message_stop()]),
        ("内容块后重复 message_start",
         [_message_start(100, 1), _block(0, _text("a")), _block_stop(0),
          _message_start(2, 99), _message_delta("end_turn", output_tokens=5),
          _message_stop()]),
        ("重复 message_delta",
         [_message_start(100, 1), _message_delta("max_tokens", output_tokens=50),
          _message_delta("end_turn", output_tokens=5), _message_stop()]),
        ("重复 message_delta 不产生工具终态",
         [_message_start(100, 1), _block(0, _tool()), _delta(0, _input_delta('{"x":1}')),
          _block_stop(0), _message_delta("tool_use", output_tokens=50),
          _message_delta("end_turn", output_tokens=5), _message_stop()]),
        ("缺失 message_start",
         [_message_delta("max_tokens", input_tokens=99, output_tokens=50), _message_stop()]),
        ("迟到 message_delta",
         [_message_start(100, 1), _message_stop(),
          _message_delta("end_turn", output_tokens=5)]),
        ("message_delta 早于 message_start",
         [_message_delta("max_tokens", output_tokens=50), _message_start(100, 1),
          _message_stop()]),
        ("message_stop 早于 message_start",
         [_message_stop(), _message_start(100, 1),
          _message_delta("end_turn", output_tokens=5)]),
        ("message_stop 早于 message_delta",
         [_message_start(100, 1), _message_stop()]),
        ("内容块早于 message_start",
         [_block(0, _text("x")), _block_stop(0), _message_start(100, 1),
          _message_delta("max_tokens", output_tokens=50), _message_stop()]),
    )
    for label, events in cases:
        provider, result = _run(events)
        error = _last_error(result)
        types_seen = _types(result)
        checked += _expect_value(
            (error.reason, error.error, error.error_info,
             "done" in types_seen, "toolcall_end" in types_seen,
             any(event.message is not None for event in result),
             any(event.reason in {"stop", "length", "tool_use"} for event in result),
             provider._last_error_retryable, provider._last_error_retry_after),
            ("error", "模型流处理异常（ValueError）", None,
             False, False, False, False, False, None),
            label,
        )

    for label, events in cases:
        stream_events, requests, budget, waits = _run_stream([events, _success_events()])
        error = stream_events[-1]
        types_seen = _types(stream_events)
        checked += _expect_value(
            (requests, waits, budget.remaining, budget.reserve_calls,
             error.type, error.reason, error.error, error.error_info,
             "done" in types_seen, "retry_start" in types_seen, "retry_end" in types_seen,
             any(event.message is not None for event in stream_events)),
            (1, [], 3, 0, "error", "error", "模型流处理异常（ValueError）", None,
             False, False, False, False),
            f"{label}不自动重试且不耗恢复预算",
        )
    return checked


def _retry_stream_checks() -> int:
    checked = 0
    # 停滞与总时限在 `_stream` 的对外口径：后台清理未确认时保留传输额度并停止自动重试，
    # 只发一次请求、不等待、不耗共享恢复预算。
    for stall, timeout, label, message in (
            (1, 60, "停滞", "模型请求连续 1 秒无输出，判定为停滞"),
            (120, 2, "总时限", "模型请求超过 2 秒总时限")):
        _FakeAsyncAnthropic.holder.clear()
        # 每次尝试都在首个事件后停滞：假流在发出 gate_after 个事件后等待 gate。
        _FakeAsyncAnthropic.holder.update(events=[_message_start(1)],
                                          gate=asyncio.Event(), gate_after=0, requests=0)
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
            os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
            provider = anthropic_provider.AnthropicProvider(
                ModelConfig(provider="anthropic", model="m1", api_key=Secret("k"),
                            request_timeout_seconds=timeout,
                            stream_stall_timeout=stall))
            waits: list[float | None] = []

            def no_wait(timeout: float | None = None) -> bool:
                waits.append(timeout)
                return False

            provider._abort_event.wait = no_wait
            budget = _TrackingBudget(3)
            with redirect_stderr(io.StringIO()):
                events = list(provider.stream(_request(recovery_budget=budget)))
        checked += _expect_value(
            (_types(events), _FakeAsyncAnthropic.holder["requests"], len(waits)),
            (["start", "retry_start", "retry_end", "error"], 2, 1), label + "首个输出前重试一次")
        checked += _expect_value(_types(events)[:2], ["start", "retry_start"],
                                 label + "重试事件顺序")
        retry_start = next(event for event in events if event.type == "retry_start")
        checked += _expect_value(retry_start.error, message, label + "重试说明文案")
        final_error = _last_error(events)
        checked += _expect_value(
            (final_error.reason,
             final_error.error_info.retryable if final_error.error_info else None,
             budget.remaining, budget.reserve_calls),
            ("error", None, 2, 1), label + "重试消耗一次恢复预算")
    for label, headers, raw in (
        ("60", {"retry-after": "60"}, "60"),
        ("8.001", {"retry-after": "8.001"}, "8.001"),
        ("HTTP-date +9 秒", {"retry-after": _http_date(9)}, _http_date(9)),
        ("HTTP-date 远期", {"retry-after": _http_date(33026)}, _http_date(33026)),
    ):
        events, requests, budget, waits = _run_stream([
            [_rate_limit_error(headers)],
            _success_events(),
        ])
        types_seen = _types(events)
        error = events[-1]
        checked += _expect_value(requests, 1, f"Retry-After {label} 请求次数")
        checked += _expect_value(waits, [], f"Retry-After {label} 不等待")
        checked += _expect_value(
            ("retry_start" in types_seen, "retry_end" in types_seen), (False, False),
            f"Retry-After {label} 重试事件",
        )
        checked += _expect_value((budget.remaining, budget.reserve_calls), (3, 0),
                                 f"Retry-After {label} 恢复预算")
        checked += _expect_value(
            (error.type, error.error_info.retryable if error.error_info else None),
            ("error", False), f"Retry-After {label} 错误不可重试",
        )
        checked += _expect_value(error.error.endswith(_RETRY_AFTER_SUFFIX), True,
                                 f"Retry-After {label} 固定说明")
        checked += _expect_value(raw not in error.error, True,
                                 f"Retry-After {label} 不回显原始头")
        checked += _expect_value((_SECRET not in error.error, "<redacted>" in error.error),
                                 (True, False), f"Retry-After {label} 固定标签不回显原文")
    for label, headers, delay_ms in (
        ("0", {"retry-after": "0"}, 0),
        ("2", {"retry-after": "2"}, 2000),
        ("8.0", {"retry-after": "8.0"}, 8000),
        ("HTTP-date 过去", {"retry-after": _http_date(-1)}, 0),
        ("HTTP-date 当前", {"retry-after": _http_date(0)}, 0),
        ("HTTP-date 7 秒", {"retry-after": _http_date(7)}, 7000),
        ("HTTP-date 8 秒", {"retry-after": _http_date(8)}, 8000),
    ):
        events, requests, budget, waits = _run_stream([
            [_rate_limit_error(headers)],
            _success_events(),
        ])
        starts = [event for event in events if event.type == "retry_start"]
        ends = [event for event in events if event.type == "retry_end"]
        checked += _expect_value(requests, 2, f"Retry-After {label} 重试请求")
        checked += _expect_value(waits, [delay_ms / 1000.0], f"Retry-After {label} 等待")
        checked += _expect_value((budget.remaining, budget.reserve_calls), (2, 1),
                                 f"Retry-After {label} 恢复预算")
        checked += _expect_value(
            (len(starts), starts[0].delay_ms if starts else -1,
             ends[0].reason if ends else "", events[-1].type),
            (1, delay_ms, "success", "done"),
            f"Retry-After {label} 重试事件与终态",
        )
    for label, headers in (
        ("缺失", {}),
        ("非法文本", {"retry-after": "abc"}),
        ("非有限值", {"retry-after": "NaN"}),
        ("非法毫秒头", {"retry-after-ms": "NaN", "retry-after": "invalid"}),
        ("畸形日期", {"retry-after": "Fri, 31 Feb 2026 14:49:42 GMT"}),
        ("日期时区非法", {"retry-after": _http_date(8).replace("GMT", "UTC")}),
        ("日期大小写非法", {"retry-after": _http_date(8).lower()}),
    ):
        events, requests, budget, waits = _run_stream([
            [_rate_limit_error(headers)],
            _success_events(),
        ])
        starts = [event for event in events if event.type == "retry_start"]
        checked += _expect_value(requests, 2, f"Retry-After {label} 仍重试")
        checked += _expect_value(waits, [0.5], f"Retry-After {label} 回退指数退避")
        checked += _expect_value((budget.remaining, budget.reserve_calls), (2, 1),
                                 f"Retry-After {label} 恢复预算")
        checked += _expect_value((starts[0].delay_ms if starts else -1, events[-1].type),
                                 (500, "done"), f"Retry-After {label} 重试事件")
    events, requests, budget, waits = _run_stream(
        [[_rate_limit_error({"retry-after": "0"})], _success_events()], retries=0
    )
    error = events[-1]
    checked += _expect_value((requests, waits, budget.remaining, budget.reserve_calls),
                             (1, [], 0, 1), "恢复预算耗尽仍停止")
    checked += _expect_value(
        ("retry_start" in _types(events),
         error.error.endswith("共享模型恢复次数已用尽，已停止自动重试")),
        (False, True), "恢复预算耗尽文案",
    )
    return checked


# Status retry diagnostics for HTTP 529 and related cases.
def _status_retry_stream_checks() -> int:
    checked = 0
    overloaded = _ApiStatusError("过载", status_code=529, body={})
    events, requests, budget, waits = _run_stream([[overloaded]], attempts=2)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         error.error_info.status_code, error.error_info.retryable,
         "retry_start" in _types(events), "retry_end" in _types(events)),
        (2, [0.5], 2, 1, 529, True, True, True),
        "裸 529 可重试配置实际重试且诊断一致",
    )

    events, requests, budget, waits = _run_stream([[overloaded]], attempts=1)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         error.error_info.status_code, error.error_info.retryable,
         "retry_start" in _types(events), "retry_end" in _types(events)),
        (1, [], 3, 0, 529, True, False, False),
        "裸 529 attempts=1 不发起重试但诊断仍可重试",
    )

    events, requests, budget, waits = _run_stream(
        [[overloaded], _success_events()], attempts=2)
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         _types(events),
         next((event.reason for event in events if event.type == "retry_end"), None)),
        (2, [0.5], 2, 1, ["start", "retry_start", "retry_end", "done"], "success"),
        "裸 529 恢复后按原策略结束重试",
    )

    events, requests, budget, waits = _run_stream([
        [_message_start(1), _block(0, _text(" partial ")), _delta(0, _text_delta("text")),
         _block_stop(0), overloaded],
        _success_events(),
    ], attempts=2)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         _types(events), error.error_info.status_code, error.error_info.retryable,
         error.error),
        (1, [], 3, 0, ["start", "text_start", "text_delta", "text_delta", "text_end", "error"],
         529, True, "模型服务暂时不可用，稍后自动重试"),
        "529 已输出后不重试且诊断仍为可重试",
    )

    quota_529 = _ApiStatusError(
        "配额用尽", status_code=529,
        body={"type": "error", "error": {"code": "insufficient_quota", "message": "配额用尽"}})
    events, requests, budget, waits = _run_stream([[quota_529]], attempts=2)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, budget.reserve_calls,
         error.error_info.retryable, "retry_start" in _types(events), error.error),
        (1, [], 3, 0, False, False, "模型配额已用尽，请检查账单或更换模型"),
        "529 配额错误不重试且诊断不可重试",
    )

    for status in (400, 401, 403):
        events, requests, budget, waits = _run_stream(
            [[_ApiStatusError("拒绝", status_code=status, body={})]], attempts=3)
        error = _last_error(events)
        checked += _expect_value(
            (requests, waits, budget.remaining, budget.reserve_calls,
             error.error_info.status_code, error.error_info.retryable,
             "retry_start" in _types(events)),
            (1, [], 3, 0, status, False, False),
            f"{status} 不自动重试且公开诊断不可重试",
        )

    events, requests, budget, waits = _run_stream(
        [[_RateLimitError("限流", body={})]], attempts=2)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, error.error_info.status_code,
         error.error_info.retryable, error.error),
        (2, [0.5], 2, 429, None, "模型请求被限流，稍后自动重试"),
        "裸 429 诊断保持未知且实际重试不变",
    )

    events, requests, budget, waits = _run_stream(
        [[_ApiStatusError("服务错误", status_code=500, body={})]], attempts=2)
    error = _last_error(events)
    checked += _expect_value(
        (requests, waits, budget.remaining, error.error_info.status_code,
         error.error_info.retryable, error.error),
        (2, [0.5], 2, 500, True, "模型服务暂时不可用，稍后自动重试"),
        "500 公开诊断与实际重试一致",
    )
    return checked


def _lazy_abort_checks() -> int:
    checked = 0
    request = _request()

    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(
        batches=[_text_success_events(), _text_success_events()], requests=0
    )
    provider = _new_provider()
    stream = provider.stream(request)
    provider.request_abort()
    events = list(stream)
    error = events[-1]
    checked += _expect_value(
        _types(events), ["start", "error"], "首次迭代前取消事件序列"
    )
    checked += _expect_value(
        (_FakeAsyncAnthropic.holder["requests"], error.reason, error.error,
         any(event.type == "done" or event.type.startswith(("text_", "thinking_", "toolcall_"))
             for event in events)),
        (0, "aborted", "请求已取消", False),
        "首次迭代前取消不发起请求且不产出正文或 done",
    )
    checked += _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (True, True),
        "首次迭代不清除已到达的取消状态",
    )

    reused = provider.stream(request)
    checked += _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (False, False),
        "新流初始化取消状态",
    )
    recovered = list(reused)
    checked += _expect_value(
        (_types(recovered), _FakeAsyncAnthropic.holder["requests"],
         recovered[-1].message.text() if recovered and recovered[-1].type == "done" else None),
        (["start", "text_start", "text_delta", "text_end", "done"], 1, "正常"),
        "取消后新流正常迭代",
    )
    repeated = list(provider.stream(request))
    checked += _expect_value(
        (repeated[-1].type, _FakeAsyncAnthropic.holder["requests"]), ("done", 2),
        "完成后新流仍可复用",
    )
    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(batches=[_text_success_events()], requests=0)
    provider = _new_provider()
    pending = provider.stream(request)
    provider.request_abort()
    pending.close()
    after_close = list(provider.stream(request))
    checked += _expect_value(
        (_types(after_close), _FakeAsyncAnthropic.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 1),
        "关闭未迭代的已取消流后新流正常",
    )

    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(
        batches=[_text_success_events(), _text_success_events()], requests=0
    )
    provider = _new_provider()
    partial = provider.stream(request)
    first = next(partial)
    second = next(partial)
    requests_before_close = _FakeAsyncAnthropic.holder["requests"]
    partial.close()
    checked += _expect_value(
        (first.type, second.type, requests_before_close, provider._active_stream),
        ("start", "text_start", 1, None),
        "部分消费后关闭流清理活动句柄",
    )
    after_partial_close = list(provider.stream(request))
    checked += _expect_value(
        (_types(after_partial_close), _FakeAsyncAnthropic.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 2),
        "部分关闭后新流正常完成",
    )

    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(batches=[
        [_ApiStatusError(
            "bad request",
            status_code=400,
            body={"type": "error", "error": {
                "type": "invalid_request_error", "message": "bad request"
            }},
        )],
        _text_success_events(),
    ], requests=0)
    provider = _new_provider()
    failed = list(provider.stream(request))
    error = failed[-1]
    checked += _expect_value(
        (_types(failed), error.reason, _FakeAsyncAnthropic.holder["requests"]),
        (["start", "error"], "error", 1),
        "SDK 异常按既有错误事件收尾",
    )
    after_error = list(provider.stream(request))
    checked += _expect_value(
        (_types(after_error), _FakeAsyncAnthropic.holder["requests"]),
        (["start", "text_start", "text_delta", "text_end", "done"], 2),
        "SDK 异常后新流正常完成",
    )

    _FakeAsyncAnthropic.holder.clear()
    _FakeAsyncAnthropic.holder.update(batches=[[
        _message_start(100), _message_delta("model_context_window_exceeded", output_tokens=20),
        _message_stop(),
    ]], requests=0)
    normalized = _new_provider()
    original_once = normalized._stream_once

    def abort_on_error(request):
        for event in original_once(request):
            if event.type == "error":
                normalized.request_abort()
            yield event

    normalized._stream_once = abort_on_error
    cancelled_error = list(normalized.stream(request))
    error = _last_error(cancelled_error)
    checked += _expect_value(
        (_types(cancelled_error), error.reason, error.error, error.error_info,
         normalized._last_error_retryable, normalized._last_error_retry_after,
         error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output,
         any(event.type == "done" or event.type.startswith(("text_", "thinking_", "toolcall_"))
             for event in cancelled_error)),
        (["start", "error"], "aborted", "请求已取消", None, False, None,
         "error", (), 100, 20, False),
        "取消归一化保留错误终态用量并清理错误分类",
    )
    return checked


def _retry_budget_checks() -> int:
    """退避中的关闭、取消、异常与正常提交都必须正确结算预算预留。"""
    checked = 0
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-api-key"}, clear=False):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

        def fixture(batches: list[list[object]], *, retries: int = 3) -> tuple:
            _FakeAsyncAnthropic.holder.clear()
            _FakeAsyncAnthropic.holder.update(batches=batches, requests=0)
            provider = anthropic_provider.AnthropicProvider(
                ModelConfig(provider="anthropic", model="m1", api_key=Secret(_SECRET)))
            provider._max_attempts = 3
            provider._retry_base_delay = 0.5
            waits: list[float | None] = []

            def no_wait(timeout: float | None = None) -> bool:
                waits.append(timeout)
                return False

            provider._abort_event.wait = no_wait
            budget = _TrackingBudget(retries)
            return provider, budget, _request(recovery_budget=budget), waits

        rate_limit = _rate_limit_error({"retry-after": "2"})

        # 1. 退避开始后关闭生成器（GeneratorExit）：未提交的预留必须归还，且不再发起请求。
        provider, budget, request, waits = fixture([[rate_limit], _success_events()])
        with redirect_stderr(io.StringIO()):
            stream = provider.stream(request)
            seen: list[str] = []
            for event in stream:
                seen.append(event.type)
                if event.type == "retry_start":
                    break
            checked += _expect_value((seen, budget.remaining, budget._reserved),
                                     (["start", "retry_start"], 2, 1), "退避关闭前预算已预留")
            stream.close()
        checked += _expect_value((budget.remaining, budget._reserved), (3, 0), "退避关闭归还预算")
        checked += _expect_value((_FakeAsyncAnthropic.holder["requests"], waits), (1, []),
                                 "退避关闭不再等待或重试")

        # 2. 退避等待中被取消：归还预留并保留既有取消事件。
        provider, budget, request, waits = fixture([[rate_limit], _success_events()])

        def aborting_wait(delay: float | None = None) -> bool:
            waits.append(delay)
            provider.request_abort()
            return True

        provider._abort_event.wait = aborting_wait
        with redirect_stderr(io.StringIO()):
            events = list(provider.stream(request))
        checked += _expect_value(
            (_types(events), events[-1].reason, events[-1].error),
            (["start", "retry_start", "retry_end", "error"], "aborted", "请求已取消"),
            "退避取消事件",
        )
        checked += _expect_value((budget.remaining, budget._reserved), (3, 0), "退避取消归还预算")
        checked += _expect_value((_FakeAsyncAnthropic.holder["requests"], waits), (1, [2.0]),
                                 "退避取消不发起重试")

        # 3. 退避等待抛出异常：异常继续传播，未提交的预留同样归还。
        provider, budget, request, waits = fixture([[rate_limit], _success_events()])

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
        checked += _expect_value(str(raised), "backoff probe", "退避异常继续传播")
        checked += _expect_value((budget.remaining, budget._reserved), (3, 0), "退避异常归还预算")
        checked += _expect_value(
            (_FakeAsyncAnthropic.holder["requests"], waits, provider._active_stream),
            (1, [2.0], None), "退避异常不重试并清理状态",
        )

        # 4. 正常提交：下一次尝试发起前提交预留，成功后消耗一次预算且不归还。
        provider, budget, request, waits = fixture([[rate_limit], _success_events()])
        with redirect_stderr(io.StringIO()):
            events = list(provider.stream(request))
        checked += _expect_value((_types(events), events[-1].reason),
                                 (["start", "retry_start", "retry_end", "done"], "stop"),
                                 "正常提交重试终态")
        checked += _expect_value((budget.remaining, budget._reserved, budget.reserve_calls),
                                 (2, 0, 1), "正常提交消耗一次预算")
        checked += _expect_value((_FakeAsyncAnthropic.holder["requests"], waits), (2, [2.0]),
                                 "正常提交等待后重试一次")

        # 5. 已提交的重试尝试在产出中再次被关闭时，不得归还已消耗的预算。
        partial = [_message_start(1), _block(0, _text("a")), _delta(0, _text_delta("b")),
                   _block_stop(0), _message_delta("end_turn"), _message_stop()]
        provider, budget, request, _ = fixture([[rate_limit], partial])
        with redirect_stderr(io.StringIO()):
            stream = provider.stream(request)
            seen = []
            for event in stream:
                seen.append(event.type)
                if event.type == "text_delta":
                    break
            checked += _expect_value(
                (seen, budget.remaining, budget._reserved),
                (["start", "retry_start", "retry_end", "text_start", "text_delta"], 2, 0),
                "提交后的重试已消耗预算",
            )
            stream.close()
        checked += _expect_value((budget.remaining, budget._reserved), (2, 0),
                                 "关闭已提交试次不归还预算")
    return checked


def _behavior_checks() -> int:
    _install_fake_sdk()
    checked = 0
    checked += _text_checks()
    checked += _thinking_checks()
    checked += _call_checks()
    checked += _terminal_checks()
    checked += _context_window_checks()
    checked += _unknown_stop_checks()
    checked += _error_checks()
    # 排在请求路径之前：断点用途判定出错时由这里的用例报告，而不是由基本字段的用例顺带发现。
    checked += _cache_checks()
    checked += _request_checks()
    checked += _protocol_error_checks()
    checked += _unknown_content_checks()
    checked += _termination_checks()
    checked += _lifecycle_checks()
    with patch("boss_harness.models.retry.time.time", return_value=_NOW):
        checked += _retry_stream_checks()
    checked += _status_retry_stream_checks()
    checked += _lazy_abort_checks()
    checked += _retry_budget_checks()
    return checked


def check_anthropic_stream() -> tuple[int, int]:
    return _check_structures(), _behavior_checks()


def main() -> int:
    try:
        structures, behaviors = check_anthropic_stream()
    except ValueError as error:
        print(f"Anthropic 流状态机核对失败，{error}", file=sys.stderr)
        return 2
    print(f"Anthropic 流状态机一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
