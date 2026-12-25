"""Anthropic provider：用官方 SDK 的官方流式接口。

约束（来自 claude-api 技能）：
- 必须用官方 `anthropic` SDK，不手写 HTTP/SSE；
- 默认模型 `claude-opus-5-5`，默认流式（大 max_tokens 非流式会被 SDK 拒绝）；
- `thinking` 默认不显式传：Opus 5.5 省略即等价于 adaptive，也能避免网关拒绝未知字段；
- 回合请求用块级 `cache_control` 断点请求提示缓存，不使用顶层自动缓存字段；
- 生成开始后的失败一律转成 `error` 事件，不向上抛。
"""
from __future__ import annotations

import inspect
import json
import os
import sys
import threading
import weakref
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

import anthropic

from boss_harness.models.errors import (
    ANTHROPIC_RETRYABLE_STATUSES,
    SDK_TRANSPORT_ERRORS,
    anthropic_error_info,
)
from boss_harness.models.continuation import (
    MAX_ANTHROPIC_SIGNATURE_BYTES,
    MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES,
    anthropic_prefix_digest,
)
from boss_harness.models.output_budget import (
    OutputBudgetExceeded,
    ResponseTextBudget,
    ToolArgumentBudget,
    bounded_error,
)
from boss_harness.models.provider import ModelConfig
from boss_harness.models.retry import (
    retry_aborted_before_attempt_event,
    retry_after_seconds,
    retry_delay,
    retry_settings,
    retry_start_event,
    with_retry_outcome,
)
from boss_harness.models.secret import redact_secrets
from boss_harness.models.stream_pump import (
    AsyncStreamPump,
    StreamAborted,
    StreamDeadlineExceeded,
    StreamPumpCapacityExceeded,
    StreamStalled,
)
from boss_harness.models.types import (
    AssistantMessage,
    ChatMessage,
    ModelRequest,
    StreamEvent,
    TextBlock,
    ThinkingBlock,
    ToolCallBlock,
    ToolResultsMessage,
    Usage,
    token_count,
)

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
#: SDK 的停止原因 -> 我们的 StopReason
_STOP_REASONS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "tool_use": "tool_use",
    "max_tokens": "length",
    "pause_turn": "stop",
    "refusal": "error",
    "model_context_window_exceeded": "error",
}
#: 可重试的 HTTP 状态由错误分类模块统一提供：请求超时/冲突/限流/服务端错误，
#: 以及 Anthropic 的 529 overloaded。
_RETRYABLE_STATUS = ANTHROPIC_RETRYABLE_STATUSES
#: 可安全装配为内部消息的内容块；未知类型必须失败关闭，不能静默丢弃。
_CONTENT_BLOCK_TYPES = frozenset({
    "text",
    "thinking",
    "redacted_thinking",
    "tool_use",
})
#: 可消费的增量类型；未知 delta 同样不能静默跳过。
_CONTENT_DELTA_TYPES = frozenset({
    "text_delta",
    "thinking_delta",
    "signature_delta",
    "input_json_delta",
})


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"非法 JSON 常量: {value}")


def _parse_tool_arguments(raw: str) -> dict[str, object] | None:
    try:
        parsed = json.loads(raw, parse_constant=_reject_json_constant)
    except (TypeError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _content_block_index(event: object) -> int:
    index = getattr(event, "index", None)
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("内容块索引无效")
    return index


def to_sdk_messages(messages: Sequence[ChatMessage], *, system: str | None = None,
                    tools: object = None) -> list[dict[str, object]]:
    """把内部消息翻成 SDK 形状，并原样回放已签名的 thinking blocks。"""
    out: list[dict[str, object]] = []
    for message in messages:
        if isinstance(message, ToolResultsMessage):
            out.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": item.tool_call_id,
                            "content": item.content,
                            **({"is_error": True} if item.is_error else {}),
                        }
                        for item in message.results
                    ],
                }
            )
            continue
        if isinstance(message, AssistantMessage):
            blocks: list[dict[str, object]] = []
            prefix_digest = anthropic_prefix_digest(system, tools, out) if system is not None else None
            for block in message.blocks:
                if isinstance(block, TextBlock):
                    blocks.append({"type": "text", "text": block.text})
                elif isinstance(block, ThinkingBlock):
                    if (prefix_digest is not None and block.prefix_digest is not None
                            and block.prefix_digest != prefix_digest):
                        continue
                    if block.redacted_data is not None:
                        blocks.append({"type": "redacted_thinking", "data": block.redacted_data})
                    elif block.signature is not None:
                        blocks.append({"type": "thinking", "thinking": block.thinking,
                                       "signature": block.signature})
                elif isinstance(block, ToolCallBlock):
                    blocks.append(
                        {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.arguments)}
                    )
            if blocks:
                out.append({"role": "assistant", "content": blocks})
            continue
        out.append({"role": "user", "content": message.text})  # type: ignore[union-attr]
    return out


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def with_cache_breakpoints(kwargs: Mapping[str, object]) -> dict[str, object]:
    """返回带提示缓存断点的请求参数副本；入参与其中的消息、内容块都不被修改。

    断点放在两处：系统提示（渲染顺序在工具定义之后，一并覆盖工具与系统提示），以及
    最后一条 user 消息的最后一个内容块（覆盖到当前为止的对话历史）。`to_sdk_messages`
    只产出两种 user 内容：字符串正文与工具结果列表，其余形状不标记消息。空白文本不能
    带断点；工具结果只在内容是非空白字符串时标记，其他写法未经核对，按不标记处理。
    断点不属于模型可见内容，调用方须先算完思考块续接用的前缀摘要再调用这里。
    """
    marked = dict(kwargs)
    system = kwargs.get("system")
    if _has_text(system):
        marked["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    messages = kwargs.get("messages")
    if not isinstance(messages, list) or not messages:
        return marked
    last = messages[-1]
    if not isinstance(last, dict) or last.get("role") != "user":
        return marked
    content = last.get("content")
    if _has_text(content):
        blocks: list[object] = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
    elif (isinstance(content, list) and content and isinstance(content[-1], dict)
          and content[-1].get("type") == "tool_result" and _has_text(content[-1].get("content"))):
        blocks = [*content[:-1], {**content[-1], "cache_control": {"type": "ephemeral"}}]
    else:
        return marked
    marked["messages"] = [*messages[:-1], {**last, "content": blocks}]
    return marked


class _BorrowedCredentials:
    """Keep attempt-client cleanup from closing the provider's credential owner."""

    def __init__(self, provider) -> None:
        self._provider = provider
        try:
            parameters = inspect.signature(provider).parameters.values()
            self._supports_refresh = any(parameter.name == "force_refresh"
                or parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters)
        except (TypeError, ValueError):
            self._supports_refresh = False

    def __call__(self, *, force_refresh: bool = False):
        if self._supports_refresh:
            return self._provider(force_refresh=force_refresh)
        return self._provider()


class AnthropicProvider:
    id = "anthropic"

    def __init__(self, config: ModelConfig) -> None:
        self.model = config.model
        self.max_tokens = config.max_tokens
        self.effort = config.effort
        self.thinking = config.thinking
        self.server_side_fallback = config.server_side_fallback
        self.prompt_cache = config.prompt_cache
        #: 这条线路的凭据来自环境变量，因此除了 config 里可能带的，还要把环境里的也纳入脱敏。
        self._secret = (
            config.api_key.get() if config.api_key else ""
        ) or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY") or ""
        # 粘贴的密钥常带空格或换行；凭据统一去除首尾空白后再交给 SDK，纯空白视为未配置。
        # SDK 的取值顺序优先 API_KEY；只有非空值才显式传入，避免纯空白值遮蔽另一项真实凭据。
        env_api_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        env_auth_token = (os.environ.get("ANTHROPIC_AUTH_TOKEN") or "").strip()
        credential_options: dict[str, str] = {}
        if env_api_key:
            credential_options["api_key"] = env_api_key
        elif env_auth_token:
            credential_options["auth_token"] = env_auth_token
        # Resolve SDK credential precedence once, as the previous sync client did.
        # A later environment change must not silently reroute an existing provider:
        # pass the already-validated endpoint explicitly instead of letting the SDK
        # re-read ANTHROPIC_BASE_URL after resolve_config() has run.
        snapshot_options: dict[str, Any] = dict(credential_options)
        if config.base_url:
            snapshot_options["base_url"] = config.base_url
        snapshot = anthropic.Anthropic(timeout=30.0, max_retries=0, **snapshot_options)
        close_snapshot = True
        try:
            self._client_options: dict[str, Any] = {"base_url": str(snapshot.base_url)}
            snapshot_api_key = snapshot.api_key.strip() if isinstance(snapshot.api_key, str) else ""
            snapshot_auth_token = snapshot.auth_token.strip() if isinstance(snapshot.auth_token, str) else ""
            if snapshot_api_key:
                self._client_options["api_key"] = snapshot_api_key
            if snapshot_auth_token:
                self._client_options["auth_token"] = snapshot_auth_token
            if not (snapshot_api_key or snapshot_auth_token) \
                    and getattr(snapshot, "credentials", None) is not None:
                self._client_options["credentials"] = _BorrowedCredentials(snapshot.credentials)
                self._credential_finalizer = weakref.finalize(self, snapshot.close)
                close_snapshot = False
            if len(self._client_options) == 1:
                raise ValueError("Anthropic 线路未配置可用凭据")
            self._request_headers = {name: value for name, value in snapshot.default_headers.items()
                if not name.lower().startswith("x-stainless-") and name.lower() != "user-agent"}
            self._request_header_names = {name.lower() for name in self._request_headers}
            self._credential_secrets = tuple(value for value in
                (self._secret, snapshot_api_key, snapshot_auth_token,
                 *self._request_headers.values()) if isinstance(value, str) and value)
        finally:
            if close_snapshot:
                snapshot.close()
        self._request_timeout_seconds = config.request_timeout_seconds
        self._stream_stall_timeout = config.stream_stall_timeout
        self._max_attempts, self._retry_base_delay = retry_settings()
        self._active_stream: object | None = None
        #: 最近一次尝试的流泵；重试前确认它的后台线程已经收尾。
        self._last_pump: AsyncStreamPump | None = None
        self._abort_requested = False
        self._abort_event = threading.Event()
        #: 上一次失败是否可重试、以及建议的等待秒数；由 `_stream_once` 写、`_stream()` 读。
        self._last_error_retryable = False
        self._last_error_retry_after: float | None = None

    def request_abort(self) -> None:
        self._abort_requested = True
        self._abort_event.set()
        stream = self._active_stream
        cancel = getattr(stream, "cancel", None)
        close = getattr(stream, "close", None)
        stop = cancel if callable(cancel) else close
        if callable(stop):
            try:
                stop()
            except Exception:
                pass

    def _redact(self, text: object) -> str:
        """错误文本会被写进会话文件并推给外壳，落盘前先把凭据抹掉。"""
        return bounded_error("", redact_secrets(str(text), extra=self._credential_secrets))

    # ---------- 请求参数 ----------

    def _request_kwargs(self, request: ModelRequest) -> dict[str, object]:
        tools = [
            {"name": spec.name, "description": spec.description, "input_schema": dict(spec.input_schema)}
            for spec in request.tools
        ]
        kwargs: dict[str, object] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": to_sdk_messages(request.messages, system=request.system, tools=tools),
        }
        if request.tools:
            kwargs["tools"] = tools
        if request.thinking:
            kwargs["thinking"] = dict(request.thinking)
        if request.effort:
            kwargs["output_config"] = {"effort": request.effort}
        return kwargs

    # ---------- 事件流 ----------

    def stream(self, request: ModelRequest) -> Iterator[StreamEvent]:
        # 在返回惰性流之前初始化取消状态，避免首次 next() 吞掉已到达的取消。
        self._abort_requested = False
        self._abort_event.clear()
        # retry_end 要看到取消归一化之后的终态，所以包在最外层。
        return with_retry_outcome(self._normalized_stream(request))

    def _normalized_stream(self, request: ModelRequest) -> Iterator[StreamEvent]:
        events = self._stream(request)
        try:
            for event in events:
                # A finished pump can retain an unread EOF or SDK failure.
                # Normalize only failures before delivery, without rewriting
                # a valid completed message or exposing private diagnostics.
                if event.type == "error" and self._abort_requested:
                    self._last_error_retryable = False
                    self._last_error_retry_after = None
                    event = replace(
                        event, reason="aborted", error="请求已取消", error_info=None
                    )
                yield event
        finally:
            events.close()

    def _stream(self, request: ModelRequest) -> Iterator[StreamEvent]:
        """带重试的事件流，规则与 OpenAI 线路一致。

        只在**尚未向调用方产出任何内容**、失败可重试（连接失败、HTTP 408/409/429/5xx/529、
        流内 overloaded 等瞬时错误）且未取消时重试；硬用量上限、上下文溢出、参数/鉴权错误照实上报。
        每次重试先向回合共享的模型恢复预算预留一次，预算耗尽即停止；等待尊重 Retry-After，
        超过本机 8 秒上限时停止自动重试。退避期间关闭流、取消或异常退出会归还尚未提交的预算预留。
        `start` 只发一次；每次退避前产出不含内容的 `retry_start`，结束时补 `retry_end`。
        """
        yield StreamEvent(type="start")

        attempts = self._max_attempts
        reservation = None
        retry_message: str | None = None
        try:
            for attempt in range(1, attempts + 1):
                if self._abort_requested or self._abort_event.is_set():
                    if reservation is not None:
                        reservation.release()
                        reservation = None
                    if attempt > 1:
                        yield retry_aborted_before_attempt_event(attempt)
                    yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                    return
                if reservation is not None:
                    reservation.commit()
                    reservation = None
                emitted = False
                retry_message = None
                retry_after: float | None = None
                retry_event: StreamEvent | None = None
                self._last_pump = None
                attempt_stream = self._stream_once(request)
                try:
                    for event in attempt_stream:
                        if event.type == "start":
                            continue  # 外层已经发过
                        if event.type == "error":
                            retryable = self._last_error_retryable and not self._abort_requested
                            retry_after = self._last_error_retry_after
                            if retryable and not emitted and attempt < attempts:
                                retry_message = event.error
                                retry_event = event
                                break
                            yield event
                            return
                        emitted = True
                        yield event
                finally:
                    attempt_stream.close()

                if retry_message is None:
                    return
                assert retry_event is not None
                pump = self._last_pump
                if pump is not None and not pump.worker_done:
                    self._last_error_retryable = False
                    yield self._final_retry_error(retry_event, "；后台清理未确认，已停止自动重试")
                    return
                delay = retry_delay(self._retry_base_delay, attempt, retry_after)
                if delay is None:
                    self._last_error_retryable = False
                    self._last_error_retry_after = None
                    yield self._final_retry_error(
                        retry_event,
                        "；服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试",
                    )
                    return
                budget = request.recovery_budget
                reservation = budget.reserve_retry(self._abort_event) if budget is not None else None
                if budget is not None and reservation is None:
                    if self._abort_requested:
                        yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                        return
                    self._last_error_retryable = False
                    self._last_error_retry_after = None
                    yield self._final_retry_error(retry_event, "；共享模型恢复次数已用尽，已停止自动重试")
                    return
                print(
                    f"[harness] 模型请求第 {attempt}/{attempts} 次尝试失败，{delay:.1f}s 后重试：{retry_message}",
                    file=sys.stderr,
                )
                yield retry_start_event(attempt + 1, attempts, delay, self._redact(retry_message or ""))
                if self._abort_event.wait(delay):
                    if reservation is not None:
                        reservation.release()
                        reservation = None
                    yield retry_aborted_before_attempt_event(attempt + 1)
                    yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                    return

            # 走到这里说明最后一次尝试也是可重试失败（上面每次都会 return），保险起见报出去。
            yield StreamEvent(type="error", reason="error", error=retry_message or "模型请求失败")
        finally:
            if reservation is not None:
                reservation.release()

    def _final_retry_error(self, event: StreamEvent, suffix: str) -> StreamEvent:
        info = replace(event.error_info, retryable=False) if event.error_info is not None else None
        return replace(event, error=self._redact((event.error or "模型请求失败") + suffix), error_info=info)

    def _stream_once(self, request: ModelRequest) -> Iterator[StreamEvent]:
        """单次尝试：把一段官方事件流映射成本项目的 StreamEvent（含开头那条 `start`）。"""
        self._last_error_retryable = False
        self._last_error_retry_after = None
        kwargs = self._request_kwargs(request)
        prefix_digest = anthropic_prefix_digest(request.system, kwargs.get("tools"), kwargs["messages"])
        # 只有回合请求会在后续请求里复用同一前缀；摘要、连接检查与来历不明的请求不标记。
        # 必须排在前缀摘要之后：断点只加在交给 SDK 的副本上，不改变续接校验的输入。
        task = request.task_context
        if self.prompt_cache and task is not None and task.purpose == "turn":
            kwargs = with_cache_breakpoints(kwargs)
        buffers: dict[int, list[str]] = {}
        signatures: dict[int, str] = {}
        signature_sizes: dict[int, int] = {}
        redacted_data: dict[int, str] = {}
        tool_argument_buffers: dict[int, list[str]] = {}
        tool_names: dict[int, str] = {}
        tool_ids: dict[int, str] = {}
        block_types: dict[int, str] = {}
        started_tools: set[int] = set()
        snapshot_only_tools: set[int] = set()
        closed_tool_blocks: set[int] = set()
        closed_blocks: set[int] = set()
        budget = ToolArgumentBudget()
        text_budget = ResponseTextBudget()
        signature_bytes = 0
        usage = {"input_tokens": 0, "output_tokens": 0,
                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        # 实际收到过的 usage 字段；input 或 output 计数缺失时视为 provider 未上报，不伪造 0。
        usage_seen: set[str] = set()
        terminal_usage: Usage | None = None
        stop_reason: str | None = None
        stop_name = ""
        stop_error: StreamEvent | None = None
        saw_message_start = False
        saw_message_delta = False
        saw_message_stop = False
        request_has_private = any(
            isinstance(message, AssistantMessage)
            and any(isinstance(block, ThinkingBlock)
                    and (block.signature is not None or block.redacted_data is not None)
                    for block in message.blocks)
            for message in request.messages
        )

        def has_private() -> bool:
            return request_has_private or bool(signatures or redacted_data)

        def private_error_info(info):
            return replace(info, provider_code=None) if has_private() else info

        yield StreamEvent(type="start")

        try:
            async def produce(send) -> None:
                async with anthropic.AsyncAnthropic(timeout=30.0, max_retries=0,
                                                    **self._client_options) as client:
                    headers = {name: anthropic.omit for name in client.default_headers
                        if name.lower() not in self._request_header_names
                        and not name.lower().startswith("x-stainless-")
                        and name.lower() != "user-agent"}
                    headers.update(self._request_headers)
                    if self.server_side_fallback:
                        stream = await client.beta.messages.create(
                            **kwargs,  # type: ignore[arg-type]
                            extra_headers=headers,
                            betas=[_FALLBACK_BETA],
                            fallbacks="default",
                            stream=True,
                        )
                    else:
                        stream = await client.messages.create(**kwargs, stream=True,
                                                              extra_headers=headers)  # type: ignore[arg-type]
                    async with stream:
                        async for event in stream:
                            await send(event)

            pump = AsyncStreamPump(produce, timeout=self._request_timeout_seconds,
                                   stall_timeout=self._stream_stall_timeout,
                                   name="anthropic-message-stream")
            self._active_stream = pump
            self._last_pump = pump
            with pump as stream:
                if self._abort_requested:
                    yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                    return
                for event in stream:
                    if self._abort_requested:
                        yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                        return
                    if saw_message_stop:
                        raise ValueError("message_stop 之后收到额外模型流事件")
                    kind = getattr(event, "type", "")
                    if kind == "message_start":
                        if saw_message_start:
                            raise ValueError("响应重复收到 message_start")
                        if block_types or saw_message_delta:
                            raise ValueError("message_start 晚于内容块或停止事件")
                        saw_message_start = True
                        message = getattr(event, "message", None)
                        start_usage = getattr(message, "usage", None)
                        if start_usage is not None:
                            for field in usage:
                                value = token_count(getattr(start_usage, field, None))
                                if value is not None:
                                    usage[field] = value
                                    usage_seen.add(field)
                    elif kind == "message_delta":
                        if not saw_message_start:
                            raise ValueError("message_delta 早于 message_start")
                        if saw_message_delta:
                            raise ValueError("响应重复收到 message_delta")
                        saw_message_delta = True
                        delta = getattr(event, "delta", None)
                        stop_reason = getattr(delta, "stop_reason", None)
                        delta_usage = getattr(event, "usage", None)
                        if delta_usage is not None:
                            for field in usage:
                                value = token_count(getattr(delta_usage, field, None))
                                if value is not None:
                                    usage[field] = value
                                    usage_seen.add(field)
                    elif kind == "message_stop":
                        if not saw_message_start:
                            raise ValueError("message_stop 早于 message_start")
                        if not saw_message_delta:
                            raise ValueError("message_stop 早于 message_delta")
                        saw_message_stop = True
                    elif kind == "content_block_start":
                        if not saw_message_start:
                            raise ValueError("内容块事件早于 message_start")
                        if saw_message_delta:
                            raise ValueError("message_delta 之后收到内容块事件")
                        index = _content_block_index(event)
                        if index in block_types:
                            raise ValueError("响应重复使用内容块索引")
                        if index != len(block_types):
                            raise ValueError("响应内容块索引顺序异常")
                        if closed_blocks != set(block_types):
                            raise ValueError("上一个内容块尚未关闭")
                        buffers[index] = []
                        block_type = getattr(getattr(event, "content_block", None), "type", "")
                        if (not isinstance(block_type, str)
                                or block_type not in _CONTENT_BLOCK_TYPES):
                            if block_type == "fallback":
                                raise ValueError("当前内核不支持服务端 fallback 续接块")
                            raise ValueError("模型流包含不支持的内容块类型")
                        block_types[index] = block_type
                        if block_type == "text":
                            yield StreamEvent(type="text_start", content_index=index)
                            initial_text = str(getattr(event.content_block, "text", "") or "")
                            if initial_text:
                                text_budget.account(index, initial_text)
                                buffers[index].append(initial_text)
                                yield StreamEvent(type="text_delta", content_index=index, delta=initial_text)
                        elif block_type == "thinking":
                            yield StreamEvent(type="thinking_start", content_index=index)
                            initial_thinking = str(getattr(event.content_block, "thinking", "") or "")
                            if initial_thinking:
                                text_budget.account(index, initial_thinking)
                                buffers[index].append(initial_thinking)
                                yield StreamEvent(type="thinking_delta", content_index=index, delta=initial_thinking)
                            initial_signature = getattr(event.content_block, "signature", None)
                            if initial_signature:
                                if not isinstance(initial_signature, str):
                                    raise ValueError("思考初始签名无效")
                                size = len(initial_signature.encode("utf-8"))
                                if (size > MAX_ANTHROPIC_SIGNATURE_BYTES
                                        or signature_bytes + size > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):
                                    raise ValueError("思考签名超过私有续接预算")
                                signature_bytes += size
                                signatures[index] = initial_signature
                                signature_sizes[index] = size
                        elif block_type == "redacted_thinking":
                            data = getattr(event.content_block, "data", None)
                            if not isinstance(data, str) or not data:
                                raise ValueError("加密思考块无效")
                            size = len(data.encode("utf-8"))
                            if (size > MAX_ANTHROPIC_SIGNATURE_BYTES
                                    or signature_bytes + size > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):
                                raise ValueError("加密思考块超过私有续接预算")
                            signature_bytes += size
                            redacted_data[index] = data
                        elif block_type == "tool_use":
                            block = event.content_block
                            call_id = getattr(block, "id", None)
                            call_name = getattr(block, "name", None)
                            # 调用 id 是续接与工具批次匹配的唯一键：缺失、空值或重复
                            # 一旦落库，历史恢复会永久对不上批次；名称同样必须可用，
                            # 否则恢复出的 assistant 消息每次都会被上游拒绝。
                            if (not isinstance(call_id, str) or not call_id
                                    or len(call_id) > 256 or call_id in tool_ids.values()):
                                raise ValueError("工具调用标识无效或重复")
                            if (not isinstance(call_name, str) or not call_name
                                    or len(call_name) > 256):
                                raise ValueError("工具调用名称无效")
                            tool_names[index] = call_name
                            tool_ids[index] = call_id
                            tool_argument_buffers[index] = []
                            initial = getattr(block, "input", None)
                            if initial not in (None, {}):
                                if not isinstance(initial, dict):
                                    raise ValueError("工具调用初始参数不是 JSON object")
                                initial_json = budget.snapshot(index, initial)
                                tool_argument_buffers[index].append(initial_json)
                                snapshot_only_tools.add(index)
                            started_tools.add(index)
                            yield StreamEvent(type="toolcall_start", content_index=index)
                    elif kind == "content_block_delta":
                        if not saw_message_start:
                            raise ValueError("内容块事件早于 message_start")
                        if saw_message_delta:
                            raise ValueError("message_delta 之后收到内容块事件")
                        index = _content_block_index(event)
                        delta = getattr(event, "delta", None)
                        delta_type = getattr(delta, "type", "")
                        if (not isinstance(delta_type, str)
                                or delta_type not in _CONTENT_DELTA_TYPES):
                            raise ValueError("模型流包含不支持的增量类型")
                        if delta_type == "text_delta":
                            # 增量类型必须与活动块类型一致：错置文本会被写入助手消息，
                            # 却不进入续接描述符，恢复时让整个分支永久失败。
                            if block_types.get(index) != "text" or index in closed_blocks:
                                raise ValueError("文本增量没有对应的活动文本块")
                            text = str(getattr(delta, "text", ""))
                            text_budget.account(index, text)
                            buffers.setdefault(index, []).append(text)
                            yield StreamEvent(type="text_delta", content_index=index, delta=text)
                        elif delta_type == "thinking_delta":
                            if block_types.get(index) != "thinking" or index in closed_blocks:
                                raise ValueError("思考增量没有对应的活动思考块")
                            text = str(getattr(delta, "thinking", ""))
                            text_budget.account(index, text)
                            buffers.setdefault(index, []).append(text)
                            yield StreamEvent(type="thinking_delta", content_index=index, delta=text)
                        elif delta_type == "signature_delta":
                            if block_types.get(index) != "thinking" or index in closed_blocks:
                                raise ValueError("思考签名增量没有唯一的活动 thinking block")
                            signature = getattr(delta, "signature", None)
                            if not isinstance(signature, str) or not signature:
                                raise ValueError("思考签名增量无效")
                            size = len(signature.encode("utf-8"))
                            additional = max(0, size - signature_sizes.get(index, 0))
                            if (size > MAX_ANTHROPIC_SIGNATURE_BYTES
                                    or signature_bytes + additional > MAX_ANTHROPIC_SIGNATURE_TOTAL_BYTES):
                                raise ValueError("思考签名超过私有续接预算")
                            signature_bytes += additional
                            signature_sizes[index] = max(size, signature_sizes.get(index, 0))
                            signatures[index] = signature
                        elif delta_type == "input_json_delta":
                            if index not in started_tools or index in closed_tool_blocks:
                                raise ValueError("工具参数增量没有对应的活动工具块")
                            if index in snapshot_only_tools:
                                raise ValueError("工具调用初始参数与增量来源冲突")
                            fragment = str(getattr(delta, "partial_json", ""))
                            budget.account(index, fragment)
                            tool_argument_buffers[index].append(fragment)
                            yield StreamEvent(
                                type="toolcall_delta",
                                content_index=index,
                                delta=fragment,
                            )
                    elif kind == "content_block_stop":
                        if not saw_message_start:
                            raise ValueError("内容块事件早于 message_start")
                        if saw_message_delta:
                            raise ValueError("message_delta 之后收到内容块事件")
                        index = _content_block_index(event)
                        if index not in block_types:
                            raise ValueError("关闭事件没有对应的活动内容块")
                        if index in closed_blocks:
                            raise ValueError("响应重复关闭内容块")
                        closed_blocks.add(index)
                        joined = "".join(buffers.get(index, []))
                        if joined:
                            block_type = block_types.get(index)
                            if block_type == "thinking":
                                yield StreamEvent(type="thinking_end", content_index=index, text=joined)
                            elif block_type == "text":
                                yield StreamEvent(type="text_end", content_index=index, text=joined)
                            else:
                                raise ValueError("内容块增量与块类型不一致")
                        if index in tool_argument_buffers:
                            closed_tool_blocks.add(index)
                    elif kind == "error":
                        # SSE 200 流内的 error 事件（overloaded_error、执行中断等）：
                        # 交给 _status_retryable 按 errors.py 权威分类判定瞬时性，
                        # 与 OpenAI 线路的流内错误处理对称；error_info 保留 provider 诊断。
                        nested = getattr(event, "error", None)
                        source = event if nested is None else {"error": nested}
                        error_info = private_error_info(anthropic_error_info(
                            source, source="stream_error", status_code=200))
                        self._last_error_retryable = _status_retryable(error_info, 200)
                        self._last_error_retry_after = retry_after_seconds(event)
                        message = getattr(nested if nested is not None else event, "message", None)
                        message = message if isinstance(message, str) and message else "模型流返回错误"
                        label = (error_info.provider_code
                                 if error_info is not None and error_info.provider_code else "error")
                        yield StreamEvent(
                            type="error",
                            reason="error",
                            error=self._redact(f"接口错误 {label}：{message}"),
                            error_info=error_info,
                        )
                        return
                if not saw_message_stop:
                    raise ValueError("模型流未正常结束")
                if not saw_message_start:
                    raise ValueError("模型流缺少 message_start")
                if any(index not in closed_blocks and value != "tool_use"
                       for index, value in block_types.items()):
                    raise ValueError("模型流存在未关闭的内容块")
                if (not saw_message_delta or not isinstance(stop_reason, str)
                        or not stop_reason or stop_reason != stop_reason.strip()):
                    raise ValueError("模型流缺少有效的停止原因")
                stop_name = str(stop_reason or "")
                if stop_name == "tool_use" and not started_tools:
                    raise ValueError("工具调用停止原因没有对应的工具调用块")
                terminal_usage = (
                    Usage(input=usage["input_tokens"], output=usage["output_tokens"],
                          cache_read=usage["cache_read_input_tokens"],
                          cache_write=usage["cache_creation_input_tokens"])
                    if {"input_tokens", "output_tokens"} <= usage_seen else None
                )
                if stop_name == "model_context_window_exceeded":
                    error_info = private_error_info(replace(
                        anthropic_error_info(None, source="stream_error", status_code=200,
                                             retryable=False),
                        code="CONTEXT_OVERFLOW",
                        provider_code=stop_name,
                    ))
                    stop_error = StreamEvent(
                        type="error",
                        reason="error",
                        error="模型上下文窗口已超出",
                        error_info=error_info,
                    )
                elif stop_name not in _STOP_REASONS:
                    stop_error = StreamEvent(
                        type="error",
                        reason="error",
                        error=self._redact(
                            f"模型返回未识别的停止原因：{stop_name or '缺失'}"
                        ),
                    )
                elif started_tools and any(
                        index not in signatures or index not in closed_blocks
                        for index, value in block_types.items() if value == "thinking"):
                    raise ValueError("工具响应缺少完整的 thinking 签名")
        except StreamStalled as exc:
            if self._abort_requested:
                yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            else:
                retryable = pump.worker_done
                self._last_error_retryable = retryable
                error_info = private_error_info(
                    anthropic_error_info(None, source="transport_error", retryable=retryable,
                                         transport_error=exc))
                detail = "" if retryable else "；后台清理未确认，已保留传输额度"
                yield StreamEvent(type="error", reason="error",
                                  error=f"模型请求连续 {self._stream_stall_timeout} 秒无输出，判定为停滞{detail}",
                                  error_info=error_info)
            return
        except StreamDeadlineExceeded:
            if self._abort_requested:
                yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            else:
                retryable = pump.worker_done
                self._last_error_retryable = retryable
                error_info = private_error_info(
                    anthropic_error_info(None, source="transport_error", retryable=retryable))
                detail = "" if retryable else "；后台清理未确认，已保留传输额度"
                yield StreamEvent(type="error", reason="error",
                                  error=f"模型请求超过 {self._request_timeout_seconds} 秒总时限{detail}",
                                  error_info=error_info)
            return
        except StreamAborted:
            yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            return
        except StreamPumpCapacityExceeded:
            yield StreamEvent(type="error", reason="error",
                              error="模型流并发容量已满，当前请求未发出；请稍后重试")
            return
        except anthropic.APIConnectionError as exc:
            # 连接被掐断通常是瞬时的（网关抖动、代理换路），值得重试。
            self._last_error_retryable = True
            error_info = private_error_info(anthropic_error_info(
                None, source="transport_error", transport_error=exc))
            message = "模型连接失败" if has_private() else f"连接失败：{exc}"
            yield StreamEvent(type="error", reason="error", error=self._redact(message),
                              error_info=error_info)
            return
        except SDK_TRANSPORT_ERRORS as exc:
            # SSE body reads can bypass the SDK's APIConnectionError wrapper.
            error_info = private_error_info(anthropic_error_info(
                None, source="transport_error", transport_error=exc))
            yield StreamEvent(type="error", reason="error", error="模型流传输失败",
                              error_info=error_info)
            return
        except anthropic.RateLimitError as exc:
            status_code = getattr(exc, "status_code", 429)
            error_info = private_error_info(
                anthropic_error_info(exc.body, source="http_error", status_code=status_code))
            self._last_error_retryable = _status_retryable(error_info, status_code)
            self._last_error_retry_after = retry_after_seconds(exc)
            message = "模型请求被限流" if has_private() else f"被限流：{exc}"
            yield StreamEvent(type="error", reason="error", error=self._redact(message),
                              error_info=error_info)
            return
        except anthropic.APIStatusError as exc:
            error_info = private_error_info(anthropic_error_info(exc.body,
                source="stream_error" if exc.status_code == 200 else "http_error",
                status_code=exc.status_code))
            self._last_error_retryable = _status_retryable(error_info, exc.status_code)
            self._last_error_retry_after = retry_after_seconds(exc)
            message = (f"接口错误 {exc.status_code}" if has_private()
                       else f"接口错误 {exc.status_code}：{exc.message}")
            yield StreamEvent(
                type="error",
                reason="error",
                error=self._redact(message),
                error_info=error_info,
            )
            return
        except OutputBudgetExceeded as exc:
            yield StreamEvent(type="error", reason="error", error=self._redact(exc))
            return
        except Exception as exc:  # noqa: BLE001
            # SDK exceptions can contain the full malformed partial JSON payload.
            yield StreamEvent(
                type="error",
                reason="error",
                error=f"模型流处理异常（{type(exc).__name__}）",
            )
            return

        finally:
            self._active_stream = None

        terminal_error_message = AssistantMessage(
            blocks=(), stop_reason="error", usage=terminal_usage)
        if stop_error is not None:
            yield replace(stop_error, message=terminal_error_message)
            return

        tool_arguments: dict[int, dict[str, object]] = {}
        for index in sorted(started_tools):
            if index not in closed_tool_blocks:
                yield StreamEvent(
                    type="error",
                    reason="error",
                    error=self._redact(f"工具调用参数流未完整结束：{tool_names.get(index) or 'unknown'}"),
                    message=terminal_error_message,
                )
                return
            raw = "".join(tool_argument_buffers.get(index, []))
            parsed = {} if raw == "" else _parse_tool_arguments(raw)
            if parsed is None:
                name = tool_names.get(index, "")
                yield StreamEvent(
                    type="error",
                    reason="error",
                    error=self._redact(f"工具调用参数不是完整 JSON object：{name or 'unknown'}"),
                    message=terminal_error_message,
                )
                return
            tool_arguments[index] = parsed

        blocks: list[object] = []
        for index in sorted(block_types):
            block_type = block_types[index]
            if block_type == "text":
                blocks.append(TextBlock(text="".join(buffers[index])))
            elif block_type == "thinking":
                blocks.append(ThinkingBlock(thinking="".join(buffers[index]),
                                            signature=signatures.get(index), prefix_digest=prefix_digest))
            elif block_type == "redacted_thinking":
                blocks.append(ThinkingBlock(redacted_data=redacted_data[index], prefix_digest=prefix_digest))
            elif block_type == "tool_use":
                call = ToolCallBlock(
                    id=tool_ids[index],
                    name=tool_names[index],
                    arguments=tool_arguments[index],
                )
                blocks.append(call)
                yield StreamEvent(type="toolcall_end", tool_call=call)

        mapped_stop_reason = _STOP_REASONS[stop_name]
        message = AssistantMessage(
            blocks=tuple(blocks),  # type: ignore[arg-type]
            stop_reason=mapped_stop_reason,  # type: ignore[arg-type]
            usage=terminal_usage,
        )
        if stop_name == "refusal":
            yield StreamEvent(
                type="error",
                reason="error",
                error="模型以安全原因拒绝",
                message=terminal_error_message,
            )
            return
        yield StreamEvent(type="done", reason=mapped_stop_reason, message=message)


def _status_retryable(error_info, status_code: object) -> bool:
    """状态错误是否值得自动重试：硬用量上限与上下文溢出一律不重试。

    HTTP 失败看状态码；流内错误（SSE 200）只认 errors.py 明确标成瞬时的 provider code。
    """
    if error_info is None or error_info.code == "CONTEXT_OVERFLOW" or error_info.retryable is False:
        return False
    if status_code == 200:
        return error_info.retryable is True
    return status_code in _RETRYABLE_STATUS


def tool_result_payload(result: object) -> str:
    """把工具返回压成一段文本回填给模型。"""
    try:
        return json.dumps(result, ensure_ascii=False)[:20000]
    except TypeError:
        return str(result)[:20000]
