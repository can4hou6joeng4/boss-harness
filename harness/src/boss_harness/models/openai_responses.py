"""OpenAI Responses provider：面向 `wire_api = "responses"` 的兼容端点。

为什么单独有一个 provider：Anthropic 的 Messages 与 OpenAI 的 Responses 是两套不同的
线协议（请求体字段、流事件名、工具调用回填方式都不同）。Pi 的做法是每个协议一份
`src/api/<api>.ts` 实现，再把「供应商 = 目录 + 凭据 + 该协议实现」组合起来；本项目沿用
同一划分，把协议实现放在一个模块里，`provider.py` 只负责选择与构造。

实现要点（对照 Pi 的 `openai-responses.ts` / `openai-responses-shared.ts`）：
- 用官方 `openai` SDK，但取 `responses.create(stream=True)` 的**原始事件流**，不用它自带的
  流式状态机（见 `stream()` 里的注释）；
- 流事件到本项目 `StreamEvent` 的映射逐条对齐 Pi 的 `processResponsesStream`；
- 生成开始后的任何失败都转成 `error` 事件，不向上抛（`provider.py` 的协议约定）；
- 思考块在回放历史时丢弃（我们没有可回传的 encrypted_content），但不影响对话有效性。
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Any

import openai

from boss_harness.models.errors import (
    RETRYABLE_STATUSES,
    SDK_TRANSPORT_ERRORS,
    failure_message,
    openai_error_info,
)
from boss_harness.models.output_budget import (
    MAX_RESPONSE_TEXT_BYTES,
    OutputBudgetExceeded,
    ResponseTextBudget,
    ToolArgumentBudget,
    ToolArgumentRepetitionGuard,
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
    ModelErrorInfo,
    ModelRequest,
    StreamEvent,
    TextBlock,
    ThinkingBlock,
    ToolCallBlock,
    ToolResultsMessage,
    Usage,
    token_count,
)

#: Responses 的终态原因 → 我们的 StopReason。Pi 的 mapStopReason 同此。
_STOP_REASONS = {
    "completed": "stop",
    "in_progress": "stop",
    "queued": "stop",
    "incomplete": "length",  # 仅当 incomplete_details.reason == max_output_tokens，见 _stop_reason()
    "failed": "error",
    "cancelled": "error",
}

#: 会把文本增量推给调用方的两个事件。
_TEXT_DELTA_EVENTS = ("response.output_text.delta", "response.refusal.delta")
#: 会把思考增量推给调用方的两个事件。
_THINKING_DELTA_EVENTS = ("response.reasoning_summary_text.delta", "response.reasoning_text.delta")
#: 必须携带合法 output_index 的输出项事件；其它事件不读取该字段。
_INDEXED_EVENT_KINDS = frozenset({
    "response.output_item.added",
    "response.output_item.done",
    "response.reasoning_summary_part.done",
    "response.function_call_arguments.delta",
    "response.function_call_arguments.done",
    *_TEXT_DELTA_EVENTS,
    *_THINKING_DELTA_EVENTS,
})

#: 可重试的 HTTP 状态由错误分类模块统一提供：请求超时/冲突/限流/服务端错误，
#: 以及兼容网关的 529 overloaded；不再本地另建集合（见 errors.py RETRYABLE_STATUSES）。
_RETRYABLE_STATUS = RETRYABLE_STATUSES

#: 网关把失败写在流里时用的标记。这是对当前网关的启发式识别，不是协议保证；
#: 只在 `errors.py` 没有给出结构化结论时兜底，见 `_stream_error_retryable`。
_TRANSIENT_ERROR_MARKERS = ("service_unavailable", "server_error", "overloaded", "temporarily")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"非法 JSON 常量: {value}")


def _looks_transient(code: str, detail: str) -> bool:
    haystack = f"{code} {detail}".lower()
    return any(marker in haystack for marker in _TRANSIENT_ERROR_MARKERS)


def _stream_error_retryable(error_info: ModelErrorInfo | None, code: str, detail: str) -> bool:
    """流内错误是否值得自动重试。

    结构化结论优先：`errors.py` 已把限流与服务端错误标成瞬时，必须与 HTTP 429、
    Anthropic 适配器保持一致；只有它没有结论时才回退到网关文本标记。
    """
    if error_info is not None:
        if error_info.code == "CONTEXT_OVERFLOW":
            return False
        if error_info.retryable is not None:
            return error_info.retryable is True
    return _looks_transient(code, detail)


def to_input_items(messages: Sequence[ChatMessage]) -> list[dict[str, Any]]:
    """把内部消息翻成 Responses 的 `input` 数组。

    形状与 Pi 的 `convertResponsesMessages` 对齐：文本按角色回放，工具调用是一条
    `function_call` 条目、工具结果是一条 `function_call_output` 条目，两者靠 `call_id` 配对。
    """
    items: list[dict[str, Any]] = []
    for message in messages:
        if isinstance(message, ToolResultsMessage):
            for result in message.results:
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": result.tool_call_id,
                        "output": result.content,
                    }
                )
            continue
        if isinstance(message, AssistantMessage):
            for block in message.blocks:
                if isinstance(block, TextBlock):
                    if block.text:
                        items.append(
                            {"role": "assistant", "content": [{"type": "output_text", "text": block.text}]}
                        )
                elif isinstance(block, ToolCallBlock):
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": block.id,
                            "name": block.name,
                            "arguments": json.dumps(dict(block.arguments), ensure_ascii=False),
                        }
                    )
                # ThinkingBlock 不回放：没有可回传的 encrypted_content。
            continue
        items.append({"role": "user", "content": message.text})  # type: ignore[union-attr]
    return items


def _usage_from_response(response: object) -> Usage | None:
    """终态响应的 usage；未上报（缺失或缺 input/output 计数）时返回 None，不伪造全零。"""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    input_tokens = token_count(getattr(usage, "input_tokens", None))
    output_tokens = token_count(getattr(usage, "output_tokens", None))
    if input_tokens is None or output_tokens is None:
        return None
    details = getattr(usage, "input_tokens_details", None)
    output_details = getattr(usage, "output_tokens_details", None)
    return Usage(
        input=input_tokens,
        output=output_tokens,
        cache_read=(token_count(getattr(details, "cached_tokens", None)) or 0) if details is not None else 0,
        cache_write=(token_count(getattr(details, "cache_write_tokens", None)) or 0) if details is not None else 0,
        reasoning=(token_count(getattr(output_details, "reasoning_tokens", None)) or 0)
        if output_details is not None
        else None,
    )


def _output_index(event: object) -> int:
    index = getattr(event, "output_index", None)
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("输出项索引无效")
    return index


def _stop_reason(response: object, has_tool_calls: bool) -> tuple[str, str]:
    """返回 (StopReason, 出错说明)。Pi 的 mapStopReason 同此，另加工具调用的覆盖规则。"""
    status = str(getattr(response, "status", "") or "")
    incomplete = getattr(response, "incomplete_details", None)
    reason = str(getattr(incomplete, "reason", "") or "") if incomplete is not None else ""

    if status == "completed":
        return ("tool_use" if has_tool_calls else "stop"), ""
    if status == "incomplete":
        if reason == "max_output_tokens":
            return "length", ""
        return "error", f"响应未完成（{reason or '原因未知'}）"
    if status in ("failed", "cancelled"):
        return "error", f"响应状态 {status}"
    if status in ("in_progress", "queued"):
        return ("tool_use" if has_tool_calls else "stop"), ""
    return "error", "响应状态未识别"


def prompt_cache_key_for(task_context: object | None) -> str | None:
    """按会话线程派生稳定、长度有界的缓存路由键；没有线程标识时不发送。"""
    thread_id = getattr(task_context, "thread_id", None)
    if not isinstance(thread_id, str) or not thread_id:
        return None
    digest = hashlib.sha256(thread_id.encode("utf-8", "surrogatepass")).hexdigest()[:32]
    return f"boss-harness-{digest}"


class OpenAIResponsesProvider:
    id = "openai"

    def __init__(self, config: ModelConfig) -> None:
        if not config.api_key:
            raise ValueError("openai provider 需要 bearer 凭据（~/.codex/config.toml 或 BOSS_HARNESS_OPENAI_API_KEY）")
        self.model = config.model
        self.max_tokens = config.max_tokens
        self.effort = config.effort
        self.base_url = config.base_url
        self._secret = config.api_key.get()
        self.prompt_cache_ttl = config.prompt_cache_ttl
        self.prompt_cache_key = config.prompt_cache_key
        self._request_timeout_seconds = config.request_timeout_seconds
        self._stream_stall_timeout = config.stream_stall_timeout
        self._max_attempts, self._retry_base_delay = retry_settings()
        #: 当前正在读的流；`request_abort()` 从别的线程关掉它，用来打断卡住的连接。
        self._active_stream: object | None = None
        #: 本次请求是否被要求中止（中止导致的失败不重试）。
        self._abort_requested = False
        self._abort_event = threading.Event()
        #: 上一次失败是否可重试、以及建议的等待秒数；由 `_stream_once` 写、`stream()` 读。
        self._last_error_retryable = False
        self._last_error_retry_after: float | None = None

    def _redact(self, text: object) -> str:
        """错误文本会被写进会话文件并推给外壳，落盘前先把凭据抹掉。"""
        return bounded_error("", redact_secrets(str(text), extra=(self._secret,)))

    # ---------- 请求参数 ----------

    def _request_kwargs(self, request: ModelRequest) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "instructions": request.system,
            "input": to_input_items(request.messages),
            "store": False,  # 我们自己在会话里保存历史，不依赖服务端状态
            "max_output_tokens": request.max_tokens,
        }
        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": dict(spec.input_schema),
                }
                for spec in request.tools
            ]
            kwargs["tool_choice"] = "auto"
            kwargs["parallel_tool_calls"] = True
        if request.effort:
            # Responses 把推理强度放在 reasoning.effort，而不是 Anthropic 的 output_config。
            kwargs["reasoning"] = {"effort": request.effort}
        if self.prompt_cache_ttl is not None:
            kwargs["prompt_cache_options"] = {"ttl": self.prompt_cache_ttl}
        if self.prompt_cache_key:
            cache_key = prompt_cache_key_for(request.task_context)
            if cache_key is not None:
                kwargs["prompt_cache_key"] = cache_key
        return kwargs

    # ---------- 中断 ----------

    def request_abort(self) -> None:
        """从另一个线程打断当前请求：关掉底层流，让阻塞中的读取立刻抛错。

        这是 best-effort：取消点本身在回合执行器那边（每次取事件前检查），这里是给「流卡住、
        取消点轮不到」的情况兜底。
        """
        self._abort_requested = True
        self._abort_event.set()
        stream = self._active_stream
        cancel = getattr(stream, "cancel", None)
        close = getattr(stream, "close", None)
        stop = cancel if callable(cancel) else close
        if callable(stop):
            try:
                stop()
            except Exception:  # noqa: BLE001 - 关不上也不该把中断本身搞成异常
                pass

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
                # The producer may already have queued EOF/an exception before
                # abort reaches its pump. Cancellation still wins until this
                # provider delivers a failure; valid completed output is kept.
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
        """带重试的事件流。

        重试必须同时满足两条：
        1. **还没有向调用方产出过任何内容**。一旦文本或工具参数增量已经发出，调用方就看到了
           半截结果，重发只会造成重复；此时失败一律照实上报。
        2. 失败是可重试的：连接/超时、HTTP 408/409/429/5xx、流内错误按 `errors.py`
           的结构化结论（限流与服务端错误为瞬时），无结构化结论时回退网关过载标记。
           参数错、鉴权错等不重试。

        `start` 只发一次；每次退避前产出不含内容的 `retry_start`，结束时补 `retry_end`
        （见 `with_retry_outcome`），调用方可忽略二者。`Retry-After` 超过本机 8 秒上限时
        不再等待或自动重试。退避期间关闭流、取消或异常退出会归还尚未提交的预算预留。
        """
        yield StreamEvent(type="start")

        attempts = self._max_attempts
        reservation = None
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
                retry_message: str | None = None
                retry_after: float | None = None
                retry_event: StreamEvent | None = None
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
                active = self._active_stream
                if isinstance(active, AsyncStreamPump) and not active.worker_done:
                    self._last_error_retryable = False
                    assert retry_event is not None
                    info = (replace(retry_event.error_info, retryable=False)
                            if retry_event.error_info is not None else None)
                    yield replace(retry_event, error=self._redact(
                        retry_message + "；后台清理未确认，已停止自动重试"), error_info=info)
                    return
                delay = self._retry_delay(attempt, retry_after)
                if delay is None:
                    self._last_error_retryable = False
                    self._last_error_retry_after = None
                    assert retry_event is not None
                    info = (replace(retry_event.error_info, retryable=False)
                            if retry_event.error_info is not None else None)
                    yield replace(retry_event, error=self._redact(
                        retry_message + "；服务端要求等待超过本机自动重试上限 8 秒，已停止自动重试"),
                        error_info=info)
                    return
                reservation = (request.recovery_budget.reserve_retry(self._abort_event)
                               if request.recovery_budget is not None else None)
                if request.recovery_budget is not None and reservation is None:
                    if self._abort_requested:
                        yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                        return
                    self._last_error_retryable = False
                    self._last_error_retry_after = None
                    assert retry_event is not None
                    info = (replace(retry_event.error_info, retryable=False)
                            if retry_event.error_info is not None else None)
                    yield replace(retry_event, error=self._redact(
                        retry_message + "；共享模型恢复次数已用尽，已停止自动重试"), error_info=info)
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
            yield StreamEvent(
                type="error", reason="error", error=retry_message or "模型请求失败"
            )
        finally:
            if reservation is not None:
                reservation.release()
            self._active_stream = None

    def _retry_delay(self, attempt: int, retry_after: float | None) -> float | None:
        return retry_delay(self._retry_base_delay, attempt, retry_after)

    # ---------- 单次尝试 ----------

    def _stream_once(self, request: ModelRequest) -> Iterator[StreamEvent]:
        """单次尝试：把一段事件流映射成本项目的 StreamEvent（含开头那条 `start`）。"""
        self._last_error_retryable = False
        self._last_error_retry_after = None
        kwargs = self._request_kwargs(request)
        #: output_index -> 已完成的块（按 Responses 的输出项下标保序）
        blocks: dict[int, object] = {}
        text_buffers: dict[int, list[str]] = {}
        thinking_buffers: dict[int, list[str]] = {}
        #: output_index -> function_call 的参数 JSON 缓冲
        json_buffers: dict[int, str] = {}
        #: output_index -> arguments.done 中的权威原始 JSON
        arguments_done: dict[int, str | None] = {}
        #: output_index -> function_call 的稳定身份；Responses 的 item id 可选
        function_call_identities: dict[int, tuple[str | None, str, str]] = {}
        #: output_index -> message / reasoning 的稳定 item id；Responses 的 item id 可选
        content_item_ids: dict[int, str | None] = {}
        item_ids: dict[str, int] = {}
        call_id_indexes: dict[str, int] = {}
        started_function_calls: set[int] = set()
        final_argument_sources: dict[int, str] = {}
        final_items_seen: set[int] = set()
        budget = ToolArgumentBudget()
        repetition_guard = ToolArgumentRepetitionGuard()
        text_budget = ResponseTextBudget()
        #: 参数不是完整 JSON 的 function_call（用名字记），收尾时按失败处理
        broken: list[str] = []
        #: 是否已经发出过思考增量（没有内容时不补空行）
        saw_delta = False
        #: 是否有一段思考待分隔：延后到下一段真正开始时再发，避免尾部分隔符
        pending_break = False
        terminal: object | None = None
        #: response.completed / response.incomplete 的 output 是权威集合。
        #: 流中曾出现、但终态已撤回的块不能继续落入最终 AssistantMessage，
        #: 否则调用方会把已撤回的工具调用交给执行器。
        terminal_indexes: set[int] | None = None
        #: output_index -> 已声明的输出项类型；同一 index 只属于一个输出项。
        output_item_types: dict[int, str] = {}
        #: 已被 output_item.done 关闭的 output_index。
        closed_output_indexes: set[int] = set()

        def function_call_identity(item: object) -> tuple[str | None, str, str]:
            raw_item_id = getattr(item, "id", None)
            identity = (
                str(raw_item_id) if raw_item_id else None,
                str(getattr(item, "call_id", "") or ""),
                str(getattr(item, "name", "") or ""),
            )
            if not all(identity[1:]):
                raise ValueError("工具调用缺少 call_id 或工具名")
            # 与 record_tool_batch 的调用 id 规则一致：超限标识在落库前就要拒绝，
            # 否则批次记录会在助手条目产出后才抛错，回合以未捕获异常结束。
            if len(identity[1]) > 256 or len(identity[2]) > 256:
                raise ValueError("工具调用标识或名称超过长度上限")
            return identity

        def require_function_call_identity(index: int, item: object) -> tuple[str | None, str, str]:
            actual = function_call_identity(item)
            expected = function_call_identities.get(index)
            if expected is None or expected[1:] != actual[1:]:
                raise ValueError("工具调用身份与初始输出项不一致")
            if expected[0] and actual[0] and expected[0] != actual[0]:
                raise ValueError("工具调用输出项标识不一致")
            item_id = expected[0] or actual[0]
            if item_id:
                existing_index = item_ids.get(item_id)
                if existing_index is not None and existing_index != index:
                    raise ValueError("响应重复使用输出项标识")
                item_ids[item_id] = index
            identity = (item_id, actual[1], actual[2])
            function_call_identities[index] = identity
            return identity

        def require_event_item_id(index: int, event: object) -> None:
            event_item_id = getattr(event, "item_id", None)
            if not isinstance(event_item_id, str) or not event_item_id:
                raise ValueError("工具参数事件缺少输出项标识")
            identity = function_call_identities.get(index)
            if identity is None or (identity[0] and event_item_id != identity[0]):
                raise ValueError("工具参数事件的输出项标识不一致")
            existing_index = item_ids.get(event_item_id)
            if existing_index is not None and existing_index != index:
                raise ValueError("工具参数事件重复使用输出项标识")
            item_ids[event_item_id] = index
            function_call_identities[index] = (event_item_id, identity[1], identity[2])

        def require_content_item_identity(
            index: int, item: object, *, allow_new: bool = True
        ) -> str | None:
            raw_item_id = getattr(item, "id", None)
            actual = str(raw_item_id) if raw_item_id else None
            if index in content_item_ids:
                expected = content_item_ids[index]
            elif allow_new:
                expected = None
            else:
                raise ValueError("响应终态出现未起始的消息或思考输出项")
            if expected and actual and expected != actual:
                raise ValueError("消息或思考输出项标识不一致")
            item_id = expected or actual
            if item_id:
                existing_index = item_ids.get(item_id)
                if existing_index is not None and existing_index != index:
                    raise ValueError("响应重复使用输出项标识")
                item_ids[item_id] = index
            content_item_ids[index] = item_id
            return item_id

        yield StreamEvent(type="start")

        try:
            async def produce(send) -> None:
                async with openai.AsyncOpenAI(api_key=self._secret, base_url=self.base_url,
                                              timeout=30.0, max_retries=0) as client:
                    stream = await client.responses.create(**kwargs, stream=True)
                    async with stream:
                        async for event in stream:
                            await send(event)

            pump = AsyncStreamPump(produce, timeout=self._request_timeout_seconds,
                                   stall_timeout=self._stream_stall_timeout,
                                   name="openai-response-stream")
            self._active_stream = pump
            # Keep raw Responses events so gateway errors inside HTTP 200 streams
            # retain their provider diagnostics.
            with pump as stream:
                # The pump is registered before connecting, so abort also covers
                # response-header waits as well as an active response body.
                if self._abort_requested:
                    yield StreamEvent(type="error", reason="aborted", error="请求已取消")
                    return
                for event in stream:
                    if terminal is not None:
                        raise ValueError("响应终态之后仍收到流事件")
                    kind = str(getattr(event, "type", ""))
                    index = _output_index(event) if kind in _INDEXED_EVENT_KINDS else 0

                    if kind == "response.output_item.added":
                        item = getattr(event, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        item_id = str(getattr(item, "id", "") or "")
                        if item_id:
                            if item_id in item_ids:
                                raise ValueError("响应重复使用输出项标识")
                            item_ids[item_id] = index
                        if item_type in ("reasoning", "message", "function_call"):
                            if index in closed_output_indexes:
                                raise ValueError("输出项关闭后仍收到起始事件")
                            if index in output_item_types:
                                raise ValueError("响应重复使用输出项索引")
                            output_item_types[index] = item_type
                            if item_type in ("reasoning", "message"):
                                require_content_item_identity(index, item)
                        if item_type == "reasoning":
                            # 每个 reasoning 项自成一段：不清零的话，上一项遗留的待分隔标记会被
                            # 下一项的首个增量吃掉，凭空插进一个空行。
                            saw_delta = False
                            pending_break = False
                            text = _reasoning_text(item, text_budget, index)
                            thinking_buffers[index] = [text] if text else []
                            yield StreamEvent(type="thinking_start", content_index=index)
                            if text:
                                yield StreamEvent(type="thinking_delta", content_index=index, delta=text)
                        elif item_type == "message":
                            text = _message_text(item, text_budget, index)
                            text_buffers[index] = [text] if text else []
                            yield StreamEvent(type="text_start", content_index=index)
                            if text:
                                yield StreamEvent(type="text_delta", content_index=index, delta=text)
                        elif item_type == "function_call":
                            if index in started_function_calls:
                                raise ValueError("响应重复使用工具调用索引")
                            identity = (
                                item_id or None,
                                str(getattr(item, "call_id", "") or ""),
                                str(getattr(item, "name", "") or ""),
                            )
                            if not all(identity[1:]):
                                raise ValueError("工具调用初始项缺少 call_id 或工具名")
                            if len(identity[1]) > 256 or len(identity[2]) > 256:
                                raise ValueError("工具调用初始项标识或名称超过长度上限")
                            if identity[1] in call_id_indexes:
                                raise ValueError("响应重复使用工具调用 call_id")
                            call_id_indexes[identity[1]] = index
                            initial = getattr(item, "arguments", "")
                            if not isinstance(initial, str):
                                raise ValueError("工具调用初始参数不是文本")
                            budget.account(index, initial)
                            json_buffers[index] = initial
                            function_call_identities[index] = identity
                            started_function_calls.add(index)
                            yield StreamEvent(type="toolcall_start", content_index=index)

                    elif kind in _THINKING_DELTA_EVENTS:
                        delta = str(getattr(event, "delta", "") or "")
                        if delta:
                            # 增量必须属于同类活动输出项：错置思考会被并进助手消息，
                            # 与终态响应不一致，且没有任何恢复路径能纠正。
                            claimed = output_item_types.get(index)
                            if claimed not in (None, "reasoning") or index in closed_output_indexes:
                                raise ValueError("思考增量没有对应的活动思考项")
                            if pending_break:
                                pending_break = False
                                text_budget.account(("thinking", index), "\n\n")
                                thinking_buffers.setdefault(index, []).append("\n\n")
                                yield StreamEvent(
                                    type="thinking_delta", content_index=index, delta="\n\n"
                                )
                            saw_delta = True
                            text_budget.account(("thinking", index), delta)
                            thinking_buffers.setdefault(index, []).append(delta)
                            yield StreamEvent(type="thinking_delta", content_index=index, delta=delta)

                    elif kind == "response.reasoning_summary_part.done":
                        # 把段落分隔符延后到下一段真正开始时再发：这样流式文本恰好等于
                        # "\n\n".join(各段)，既不会多出尾分隔符，也不会与 thinking_end 的文本不一致。
                        if saw_delta:
                            pending_break = True

                    elif kind in _TEXT_DELTA_EVENTS:
                        delta = str(getattr(event, "delta", "") or "")
                        if delta:
                            claimed = output_item_types.get(index)
                            if claimed not in (None, "message") or index in closed_output_indexes:
                                raise ValueError("文本增量没有对应的活动消息项")
                            text_budget.account(("text", index), delta)
                            text_buffers.setdefault(index, []).append(delta)
                            yield StreamEvent(type="text_delta", content_index=index, delta=delta)

                    elif kind == "response.function_call_arguments.delta":
                        if index not in started_function_calls or index in final_items_seen:
                            raise ValueError("工具参数增量没有活动的工具调用")
                        require_event_item_id(index, event)
                        if index in arguments_done:
                            raise ValueError("工具调用参数终态之后仍收到增量")
                        fragment = getattr(event, "delta", "")
                        if not isinstance(fragment, str):
                            raise ValueError("工具调用参数增量不是文本")
                        if fragment:
                            budget.account(index, fragment)
                            repetition_guard.account(index, fragment)
                            json_buffers[index] = json_buffers.get(index, "") + fragment
                            yield StreamEvent(type="toolcall_delta", content_index=index, delta=fragment)

                    elif kind == "response.function_call_arguments.done":
                        # 权威参数以 done 为准；只把新增后缀当作增量补发，避免重复。
                        if index not in started_function_calls or index in arguments_done or index in final_items_seen:
                            raise ValueError("工具参数终态没有对应的活动工具调用")
                        require_event_item_id(index, event)
                        authoritative = getattr(event, "arguments", None)
                        if not isinstance(authoritative, str):
                            authoritative = None
                        previous = json_buffers.get(index, "")
                        if authoritative is not None:
                            if not authoritative.startswith(previous):
                                raise ValueError("工具调用参数权威值与已发增量不一致")
                            budget.reconcile(index, authoritative)
                            json_buffers[index] = authoritative
                        arguments_done[index] = authoritative
                        if (authoritative is not None and authoritative.startswith(previous)
                                and len(authoritative) > len(previous)):
                            yield StreamEvent(
                                type="toolcall_delta",
                                content_index=index,
                                delta=authoritative[len(previous):],
                            )

                    elif kind == "response.output_item.done":
                        item = getattr(event, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        item_id = str(getattr(item, "id", "") or "")
                        item_index = item_ids.get(item_id, index) if item_id else index
                        if item_type in ("reasoning", "message"):
                            require_content_item_identity(item_index, item)
                        if item_type in ("reasoning", "message", "function_call"):
                            claimed = output_item_types.get(item_index)
                            if claimed is not None and claimed != item_type:
                                raise ValueError("响应输出项类型与起始事件不一致")
                            if item_index in closed_output_indexes:
                                raise ValueError("响应重复关闭输出项")
                            output_item_types[item_index] = item_type
                            closed_output_indexes.add(item_index)
                        if item_type == "reasoning":
                            text = _reasoning_text(item, text_budget, item_index)
                            thinking_buffers[item_index] = [text]
                            blocks[item_index] = ThinkingBlock(thinking=text)
                            yield StreamEvent(type="thinking_end", content_index=item_index, text=text)
                        elif item_type == "message":
                            text = _message_text(item, text_budget, item_index)
                            text_buffers[item_index] = [text]
                            blocks[item_index] = TextBlock(text=text)
                            yield StreamEvent(type="text_end", content_index=item_index, text=text)
                        elif item_type == "function_call":
                            if index not in started_function_calls or index in final_items_seen:
                                raise ValueError("工具调用终态没有对应的唯一初始项")
                            _, call_id, name = require_function_call_identity(index, item)
                            buffered = json_buffers.pop(index, None)
                            has_done_arguments = index in arguments_done
                            done_raw = arguments_done.pop(index, None)
                            has_final_arguments = (hasattr(item, "arguments")
                                                   and getattr(item, "arguments") is not None)
                            final_raw = getattr(item, "arguments", None)
                            if has_final_arguments:
                                if not isinstance(final_raw, str):
                                    raise ValueError("工具调用参数终态不是文本")
                                budget.reconcile(index, final_raw)
                                final_argument_sources[index] = final_raw
                            arguments = None
                            if has_final_arguments:
                                final_parsed = (_parse_arguments(final_raw)
                                                if isinstance(final_raw, str) else None)
                                if has_done_arguments:
                                    done_parsed = (_parse_arguments(done_raw)
                                                   if isinstance(done_raw, str) else None)
                                    if (final_parsed is not None and done_parsed is not None
                                            and final_parsed == done_parsed):
                                        arguments = final_parsed
                                else:
                                    arguments = final_parsed
                            elif has_done_arguments:
                                arguments = (_parse_arguments(done_raw)
                                             if isinstance(done_raw, str) else None)
                            else:
                                arguments = _parse_arguments(buffered)
                            if index not in final_argument_sources:
                                if has_done_arguments and isinstance(done_raw, str):
                                    final_argument_sources[index] = done_raw
                                elif isinstance(buffered, str):
                                    final_argument_sources[index] = buffered
                            if arguments is None:
                                broken.append(name or str(getattr(item, "call_id", "") or ""))
                                arguments = {}
                            call = ToolCallBlock(
                                id=call_id,
                                name=name,
                                arguments=arguments,
                            )
                            blocks[index] = call
                            final_items_seen.add(index)
                            yield StreamEvent(type="toolcall_end", content_index=index, tool_call=call)

                    elif kind in ("response.completed", "response.incomplete"):
                        terminal = getattr(event, "response", None)
                        if terminal is None:
                            raise ValueError("响应终态缺少 response 对象")
                        terminal_output = getattr(terminal, "output", None)
                        if terminal_output is None:
                            raise ValueError("响应终态缺少 output 集合")
                        terminal_indexes = set()
                        terminal_ids: set[str] = set()
                        declared_content_indexes = set(content_item_ids)
                        for output_index, item in enumerate(terminal_output):
                            item_type = str(getattr(item, "type", "") or "")
                            item_id = str(getattr(item, "id", "") or "")
                            if item_id:
                                if item_id in terminal_ids:
                                    raise ValueError("响应终态重复使用输出项标识")
                                terminal_ids.add(item_id)
                            item_index = item_ids.get(item_id, output_index) if item_id else output_index
                            if item_type == "function_call":
                                terminal_identity = function_call_identity(item)
                                mapped_index = (
                                    item_ids.get(
                                        terminal_identity[0],
                                        call_id_indexes.get(terminal_identity[1], output_index),
                                    )
                                    if terminal_identity[0]
                                    else call_id_indexes.get(terminal_identity[1], output_index)
                                )
                                require_function_call_identity(mapped_index, item)
                                item_index = mapped_index
                            if item_index in terminal_indexes:
                                raise ValueError("响应终态重复使用输出项索引")
                            claimed = output_item_types.get(item_index)
                            if claimed is not None and claimed != item_type:
                                # 流事件已把该 index 声明成另一种输出项；终态若照常
                                # 保留 index，早期块会被后续类型静默顶掉。
                                raise ValueError("响应终态输出项类型与流事件不一致")
                            if item_type in ("reasoning", "message"):
                                require_content_item_identity(
                                    item_index, item, allow_new=not declared_content_indexes
                                )
                            terminal_indexes.add(item_index)
                            if item_type == "reasoning":
                                text = _reasoning_text(item, text_budget, item_index)
                                thinking_buffers[item_index] = [text]
                                blocks[item_index] = ThinkingBlock(thinking=text)
                                if item_index not in closed_output_indexes:
                                    yield StreamEvent(type="thinking_end", content_index=item_index, text=text)
                                continue
                            if item_type == "message":
                                text = _message_text(item, text_budget, item_index)
                                text_buffers[item_index] = [text]
                                blocks[item_index] = TextBlock(text=text)
                                if item_index not in closed_output_indexes:
                                    yield StreamEvent(type="text_end", content_index=item_index, text=text)
                                continue
                            if item_type != "function_call":
                                continue
                            if item_index not in final_items_seen:
                                raise ValueError("工具调用缺少完整的 output_item.done 事件")
                            raw = getattr(item, "arguments", None)
                            if raw is None:
                                continue
                            if not isinstance(raw, str):
                                raise ValueError("工具调用终态参数不是文本")
                            previous_final = final_argument_sources.get(item_index)
                            budget.reconcile(item_index, raw)
                            if previous_final is not None and raw != previous_final:
                                expected = _parse_arguments(previous_final)
                                actual = _parse_arguments(raw)
                                if expected is None or actual is None or expected != actual:
                                    raise ValueError("响应中的工具参数终态来源冲突")

                    elif kind == "response.failed":
                        # 网关过载时会在 HTTP 200 的流里回这个事件，例如
                        # {"type":"service_unavailable_error","code":"server_error",
                        #  "message":"Our servers are currently overloaded. Please try again later."}。
                        # 必须在这里接住：交给 SDK 的状态机会变成裸 RuntimeError，端点原话会丢。
                        response = getattr(event, "response", None)
                        error = getattr(response, "error", None)
                        code = str(
                            getattr(error, "code", "") or getattr(error, "type", "") or "unknown"
                        )
                        error_type = str(getattr(error, "type", "") or "")
                        message = str(getattr(error, "message", "") or "") or "响应失败"
                        error_info = openai_error_info(error, source="stream_error", status_code=200)
                        self._last_error_retryable = _stream_error_retryable(
                            error_info, code, f"{error_type} {message}"
                        )
                        yield StreamEvent(
                            type="error", reason="error",
                            error=failure_message(error_info, fallback="模型流返回错误"),
                            error_info=error_info,
                            message=(AssistantMessage(
                                blocks=(), stop_reason="error", usage=_usage_from_response(response))
                                if response is not None else None),
                        )
                        return

                    elif kind == "error":
                        code = str(getattr(event, "code", "") or "unknown")
                        message = str(getattr(event, "message", "") or "")
                        error_info = openai_error_info(event, source="stream_error", status_code=200)
                        self._last_error_retryable = _stream_error_retryable(error_info, code, message)
                        yield StreamEvent(
                            type="error", reason="error",
                            error=failure_message(error_info, fallback="模型流返回错误"),
                            error_info=error_info,
                        )
                        return

                # 终态响应由 response.completed / response.incomplete 事件记录，见上面的分支；
                # 原始事件流没有 get_final_response()。
                if started_function_calls != final_items_seen:
                    raise ValueError("工具调用缺少完整的 output_item.done 事件")

        except StreamStalled as exc:
            retryable = not self._abort_requested and pump.worker_done
            self._last_error_retryable = retryable
            error_info = openai_error_info(None, source="transport_error", retryable=retryable,
                                           transport_error=exc)
            if self._abort_requested:
                yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            else:
                detail = "" if retryable else "；后台清理未确认，已停止自动重试"
                yield StreamEvent(type="error", reason="error",
                                  error=f"模型请求连续 {self._stream_stall_timeout} 秒无输出，判定为停滞{detail}",
                                  error_info=error_info)
            return
        except StreamDeadlineExceeded:
            retryable = not self._abort_requested and pump.worker_done
            self._last_error_retryable = retryable
            error_info = openai_error_info(None, source="transport_error", retryable=retryable)
            if self._abort_requested:
                yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            else:
                detail = "" if retryable else "；后台清理未确认，已停止自动重试"
                yield StreamEvent(type="error", reason="error",
                                  error=f"模型请求超过 {self._request_timeout_seconds} 秒总时限{detail}",
                                  error_info=error_info)
            return
        except StreamAborted:
            self._last_error_retryable = False
            yield StreamEvent(type="error", reason="aborted", error="请求已取消")
            return
        except StreamPumpCapacityExceeded:
            self._last_error_retryable = False
            yield StreamEvent(type="error", reason="error",
                              error="模型流并发容量已满，当前请求未发出；请稍后重试")
            return
        except OutputBudgetExceeded as exc:
            self._last_error_retryable = False
            yield StreamEvent(type="error", reason="error", error=self._redact(exc))
            return
        except openai.APIStatusError as exc:
            error_info = openai_error_info(exc.body, source="http_error", status_code=exc.status_code)
            self._last_error_retryable = not (
                error_info is not None and (
                    error_info.code == "CONTEXT_OVERFLOW" or error_info.retryable is False
                )
            ) and exc.status_code in _RETRYABLE_STATUS
            self._last_error_retry_after = retry_after_seconds(exc)
            yield StreamEvent(
                type="error",
                reason="error",
                error=failure_message(error_info, fallback="模型请求失败"),
                error_info=error_info,
            )
            return
        except openai.APIConnectionError as exc:
            # 连接被掐断通常是瞬时的（网关抖动、代理换路），值得重试。
            self._last_error_retryable = True
            error_info = openai_error_info(None, source="transport_error", retryable=True,
                                           transport_error=exc)
            yield StreamEvent(type="error", reason="error",
                              error=failure_message(error_info, fallback="模型连接失败"),
                              error_info=error_info)
            return
        except SDK_TRANSPORT_ERRORS as exc:
            # SSE body reads can bypass the SDK's APIConnectionError wrapper；按同一瞬时口径重试。
            self._last_error_retryable = True
            error_info = openai_error_info(None, source="transport_error", retryable=True,
                                           transport_error=exc)
            yield StreamEvent(type="error", reason="error",
                              error=failure_message(error_info, fallback="模型连接失败"),
                              error_info=error_info)
            return
        except openai.APIError as exc:
            body = getattr(exc, "body", None)
            nested = body.get("error") if isinstance(body, dict) else None
            payload = nested if isinstance(nested, dict) else (body if isinstance(body, dict) else {})
            error_type = str(payload.get("type", "") or "")
            code = str(payload.get("code", "") or error_type or "unknown")
            message = _error_message(exc)
            error_info = openai_error_info(body, source="stream_error", status_code=200)
            self._last_error_retryable = _stream_error_retryable(
                error_info, code, f"{error_type} {message}"
            )
            yield StreamEvent(
                type="error",
                reason="error",
                error=failure_message(error_info, fallback="模型流返回错误"),
                error_info=error_info,
            )
            return
        except Exception as exc:  # noqa: BLE001
            # 兜底：SDK 的流管理器会用**裸 RuntimeError** 报告协议异常（例如
            # "Expected to have received `response.created` before ..."），它不属于
            # openai.APIError 体系。契约要求「生成开始后不抛异常」，所以这里必须接住，
            # 并把异常类型一并回报，避免它变成 JSON-RPC 的内部错误而丢掉上下文。
            # 这类失败是协议层面的，重试同一请求大概率还会失败，因此不重试。
            self._last_error_retryable = False
            yield StreamEvent(
                type="error",
                reason="error",
                error=f"模型流处理异常（{type(exc).__name__}）",
            )
            return

        for index, parts in text_buffers.items():
            if index not in blocks and (terminal_indexes is None or index in terminal_indexes):
                blocks[index] = TextBlock(text=text_budget.reconcile_parts(("text", index), parts))
        for index, parts in thinking_buffers.items():
            if index not in blocks and (terminal_indexes is None or index in terminal_indexes):
                blocks[index] = ThinkingBlock(thinking=text_budget.reconcile_parts(("thinking", index), parts))
        if terminal_indexes is not None:
            blocks = {index: block for index, block in blocks.items() if index in terminal_indexes}
        ordered: list[object] = [blocks[key] for key in sorted(blocks)]
        calls = tuple(block for block in ordered if isinstance(block, ToolCallBlock))
        # 参数 JSON 没解析成功时，视为这一轮未完成，交由调用方报错而不是带着空参数执行。
        unfinished = broken
        stop_reason, error_message = (
            _stop_reason(terminal, has_tool_calls=bool(calls)) if terminal is not None else ("error", "流在没有终态响应前结束")
        )
        if not error_message and unfinished:
            error_message = f"工具调用参数不完整：{'、'.join(unfinished)}"
        terminal_usage = _usage_from_response(terminal)

        if error_message:
            yield StreamEvent(
                type="error",
                reason="error",
                error=self._redact(error_message),
                message=(AssistantMessage(blocks=(), stop_reason="error", usage=terminal_usage)
                         if terminal is not None else None),
            )
            return

        message = AssistantMessage(
            blocks=tuple(ordered),  # type: ignore[arg-type]
            stop_reason=stop_reason,  # type: ignore[arg-type]
            usage=terminal_usage,
        )
        yield StreamEvent(type="done", reason=stop_reason, message=message)


def _reasoning_text(item: object, budget: ResponseTextBudget | None = None, index: int = 0) -> str:
    """把 reasoning 项的 summary/content 拼成一段文本。"""
    parts: list[str] = []
    size = 0
    summary = getattr(item, "summary", None) or []
    for part in summary:
        text = str(getattr(part, "text", "") or "")
        if text:
            if budget:
                size += budget.size(text, MAX_RESPONSE_TEXT_BYTES - size)
                budget.ensure_size(("thinking", index), size + (2 * max(0, len(parts))))
            parts.append(text)
    if not parts:
        for part in getattr(item, "content", None) or []:
            text = str(getattr(part, "text", "") or "")
            if text:
                if budget:
                    size += budget.size(text, MAX_RESPONSE_TEXT_BYTES - size)
                    budget.ensure_size(("thinking", index), size + (2 * max(0, len(parts))))
                parts.append(text)
    return budget.reconcile_parts(("thinking", index), parts, separator="\n\n") if budget else "\n\n".join(parts)


def _message_text(item: object, budget: ResponseTextBudget | None = None, index: int = 0) -> str:
    """把 message 项的 output_text / refusal 片段拼起来。"""
    parts: list[str] = []
    size = 0
    for part in getattr(item, "content", None) or []:
        text = getattr(part, "text", None)
        if text is None:
            text = getattr(part, "refusal", None)
        if text:
            if budget:
                size += budget.size(str(text), MAX_RESPONSE_TEXT_BYTES - size)
                budget.ensure_size(("text", index), size)
            parts.append(str(text))
    return budget.reconcile_parts(("text", index), parts) if budget else "".join(parts)


def _parse_arguments(raw: str | None) -> dict[str, Any] | None:
    """解析函数参数；**返回 None 表示拿到的不是合法 JSON**。

    空串与 `None` 都等价于空对象：无参工具（例如 boss_list_tools）的参数形态就是 `""` 或 `{}`，
    上游不发参数事件时缓冲也会停在 `""`。把它们判成失败会让一次合法调用整轮报错。
    真正要拦的只有「参数被截断/不是 JSON」这一种。
    """
    if raw is None or raw == "":
        return {}
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except (TypeError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _error_message(exc: openai.APIError) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if body.get("message"):
            return str(body["message"])
    return str(getattr(exc, "message", "") or exc)
