"""模型驱动的回合执行器。

职责：把「一条用户输入」变成「一串协议事件 + 落库条目」。
- 历史重建：从会话条目还原 ChatMessage（含工具调用与其结果）；
- 工具回路：模型要调工具就执行、回填结果，再让模型继续，最多 max_model_requests 次模型请求；
- 审批闸门：标记为需要批准的工具，在执行前先向用户要批准，拿不到就 fail closed；
- 中断：回合可被外部取消，取消点落在每次取流事件之前与每个工具调用之前。

边界：本模块不直接 import 任何领域代码，工具执行一律经注册表拿到的回调。
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from queue import SimpleQueue
from typing import Any

from boss_harness.context import (
    ContextBudgetExceeded, ContextService, ensure_append_only_history, messages_from_items,
    request_fingerprint,
)
from boss_harness.compaction import ContextCompactionFailed
from boss_harness.hooks import LifecycleHooks
from boss_harness.item_content import wire_text, wire_value
from boss_harness.loop_guard import LoopGuard
from boss_harness.request_policy import ModelRequestRejected, check_model_request, record_model_rejection
from boss_harness.request_snapshot import (
    RequestSnapshotError, RequestSnapshotStore, build_public_summary, request_body,
)
from boss_harness.models import (
    AssistantMessage,
    ToolCallBlock,
    ToolResultItem,
    ToolResultsMessage,
    ToolSpec,
    UserMessage,
)
from boss_harness.models.provider import ModelConfig, Provider
from boss_harness.models.retry import retry_aborted_before_attempt, retry_failure_message
from boss_harness.models.continuation import (
    ANTHROPIC_CONTINUATION_FIELD,
    anthropic_continuation,
)
from boss_harness.models.output_budget import OutputBudgetExceeded, ResponseTextBudget, utf8_chunks
from boss_harness.models.errors import StopRecoverySignal, stop_recovery_signal, transport_diagnostic
from boss_harness.models.secret import redact_secrets
from boss_harness.models.types import (
    DEFAULT_MODEL_TOOL_RESULT_BYTES, ChatMessage, ModelRequest, ModelErrorInfo, ModelRecoveryBudget,
    TextBlock, ThinkingBlock,
)
from boss_harness.model_tools import (
    MODEL_RESULT_READ_SPEC, MODEL_RESULT_READ_TOOL, model_tool_specs,
    read_model_tool_result, validate_model_result_read,
)
from boss_harness.session import (MAX_TOOL_BATCH_CALLS, ApprovalOutcome, Entry, SessionStore,
                                  ToolRevisionPersistenceError, approval_parameters_digest)
from boss_harness.toolkit import ToolResult, snapshot_result
from boss_harness.tool_results import (
    disposition_for_state, model_result_content, model_result_for_item, project_error, project_item,
    untrusted_tool_result_content,
)
from boss_harness.turn_limits import DEFAULT_MAX_MODEL_REQUESTS, model_request_limit

# Compatibility for embedded hosts importing the former fixed default.
MAX_TOOL_ROUNDS = DEFAULT_MAX_MODEL_REQUESTS

#: 审批的默认等待上限（秒）。超时按未批准处理：无法安全判定时必须 fail closed。
DEFAULT_APPROVAL_TIMEOUT_SECONDS = 300.0

#: 逐工具协作期限到时用于通知 handler 的错误码；只覆盖已派发后的执行，
#: 不硬杀线程，handler 真正收尾后才结算为该结构化终态。
TOOL_TIMEOUT_CODE = "TOOL_TIMEOUT"

#: 模型尝试审计条目中错误说明的最大码点数（先脱敏再截断）。
MODEL_ATTEMPT_ERROR_CHARS = 300
#: 单轮模型请求最多保留的已结算尝试条目数；真实 provider 的重试上限远低于此。
MAX_MODEL_ATTEMPT_RECORDS = 32

#: 协议事件名（与 packages/protocol 的 ServerNotifications 对应）。
N_TURN_STARTED = "turn/started"
N_AGENT_MESSAGE_DELTA = "agentMessage/delta"
N_AGENT_THINKING_DELTA = "agentThinking/delta"
N_MODEL_RETRY_STARTED = "model/retryStarted"
N_MODEL_RETRY_ENDED = "model/retryEnded"
N_ITEM_STARTED = "item/started"
N_ITEM_COMPLETED = "item/completed"
N_TOOL_CALL_STARTED = "toolCall/started"
N_TOOL_CALL_EXECUTING = "toolCall/executing"
N_TOOL_CALL_COMPLETED = "toolCall/completed"
N_APPROVAL_REQUESTED = "approval/requested"
N_THREAD_UPDATED = "thread/updated"
N_SESSION_ERROR = "session/error"

#: 审批风险分级到客户端 consequential（必须逐次确认）的映射。只读与敏感查看
#: 允许在参数摘要相同且用户明确记住时复用决定；对外写操作始终逐次确认。
_APPROVAL_RISK_CONSEQUENTIAL = {"read": False, "sensitive_view": False, "write": True}
_APPROVAL_RISK_DESCRIPTIONS = {
    "read": "需要你批准后才会执行只读查看：{name}",
    "sensitive_view": "需要你批准后才会执行敏感查看（可能消耗查看额度且结果未知）：{name}",
    "write": "需要你批准后才会执行对外写操作（会向外部发送内容或改变状态）：{name}",
}

Notify = Callable[[str, dict[str, Any] | None], dict[str, Any] | None]

_LOG = logging.getLogger(__name__)


def _instrument_cancel_event(event: threading.Event) -> None:
    """在取消事件实际置位/清除时维护数值的 `cancel_monotonic` 时间戳。"""
    if getattr(event, "_boss_cancel_instrumented", False):
        return
    lock = threading.Lock()
    original_set = event.set
    original_clear = event.clear
    original_is_set = event.is_set

    def stamped_set(*args: Any, **kwargs: Any) -> Any:
        with lock:
            if not original_is_set():
                setattr(event, "cancel_monotonic", time.monotonic())
            return original_set(*args, **kwargs)

    def stamped_clear(*args: Any, **kwargs: Any) -> Any:
        with lock:
            result = original_clear(*args, **kwargs)
            if hasattr(event, "cancel_monotonic"):
                try:
                    delattr(event, "cancel_monotonic")
                except AttributeError:
                    pass
            return result

    setattr(event, "set", stamped_set)
    setattr(event, "clear", stamped_clear)
    setattr(event, "_boss_cancel_instrumented", True)


def _cancel_stamp(event: threading.Event) -> float:
    """读取取消事件的单调时间戳；缺失或损坏时按未记录处理。"""
    value = getattr(event, "cancel_monotonic", None)
    if type(value) not in (int, float):
        return float("inf")
    try:
        stamp = float(value)
    except (OverflowError, TypeError, ValueError):
        return float("inf")
    return stamp if math.isfinite(stamp) else float("inf")


class ToolCompletionNotificationError(RuntimeError):
    """The result is durable, but its observer notification failed."""


class _ParallelUnavailable(RuntimeError):
    """并行批次在任何调用落库或 handler 启动前即无法获得独立工具桥。"""


class _ParallelTask:
    """一次并行工具调用的结果槽。"""

    def __init__(self) -> None:
        self._done = threading.Event()
        self._value: Any = None
        self._error: BaseException | None = None

    def complete(self, value: Any) -> None:
        self._value = value
        self._done.set()

    def fail(self, error: BaseException) -> None:
        self._error = error
        self._done.set()

    def result(self) -> ToolResult:
        self._done.wait()
        if self._error is not None:
            raise self._error
        return self._value


class _ParallelExecutor:
    """只属于单个并行批次的 daemon worker 池。

    不把 worker 交给会在解释器退出时全局 join 的执行器。不可取消的 handler 可以
    拖住回合 worker，但关闭预算返回后不会把解释器退出一并卡住；线程数始终受
    max_workers 约束并在批次收尾时停止。
    """

    def __init__(self, max_workers: int) -> None:
        self._max_workers = max_workers
        self._work: SimpleQueue[Any] = SimpleQueue()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> "_ParallelExecutor":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown()

    def _run(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                return
            function, args, task = item
            try:
                task.complete(function(*args))
            except BaseException as error:
                task.fail(error)

    def submit(self, function: Callable[..., ToolResult], *args: Any) -> _ParallelTask:
        task = _ParallelTask()
        with self._lock:
            if self._closed:
                raise RuntimeError("并行工具执行器已关闭")
            if len(self._threads) < self._max_workers:
                worker = threading.Thread(
                    target=self._run,
                    name=f"tool-parallel-{len(self._threads) + 1}",
                    daemon=True,
                )
                self._threads.append(worker)
                try:
                    worker.start()
                except BaseException:
                    if worker.ident is None:
                        self._threads.remove(worker)
                    raise
            self._work.put((function, args, task))
        return task

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            threads = tuple(self._threads)
        for _ in threads:
            self._work.put(None)
        current = threading.current_thread()
        for worker in threads:
            if worker is not current and worker.ident is not None:
                worker.join()


def _interrupted_tool_result(name: str) -> ToolResult:
    """异常收尾的兜底结果：调用已 prepare，必须写入终态而不是停在 running。"""
    return ToolResult(ok=False, command=name, error={
        "code": "TOOL_ERROR",
        "message": "工具调用被中断，结果未确认",
    })


def _wire_tool_names(message: AssistantMessage) -> AssistantMessage:
    """把工具名中的孤立代理项替换为可传输文本（U+FFFD）。

    工具名要写入工具条目、协议事件与下一次请求体；孤立代理项会让落库或
    请求编码失败。工具名不参与签名校验（续接只记录调用 id），替换后可
    作为未知工具交还模型自纠。
    """
    blocks = tuple(
        replace(block, name=wire_text(block.name)) if isinstance(block, ToolCallBlock) else block
        for block in message.blocks
    )
    return message if blocks == message.blocks else replace(message, blocks=blocks)


def _wire_tool_arguments(message: AssistantMessage) -> AssistantMessage:
    """让执行、落库与下一轮回放使用同一份可传输参数。

    仅净化落库副本会让原始参数继续进入下一轮请求，触发 SDK 编码错误。
    孤立代理项替换为 U+FFFD，非有限浮点降级为 None；正常 JSON 参数不变。
    调用 id 必须原样回填，不参与净化。
    """
    blocks = tuple(
        replace(block, arguments=wire_value(dict(block.arguments)))
        if isinstance(block, ToolCallBlock) else block
        for block in message.blocks
    )
    return message if blocks == message.blocks else replace(message, blocks=blocks)


@dataclass
class _PreparedTool:
    """已在主线程完成校验、策略与 start 持久化、等待派发的一次工具调用。"""

    name: str
    arguments: dict[str, Any]
    call_id: str | None
    entry: Entry
    approval: dict[str, Any] | None
    invalid: ToolResult | None
    policy_denied: bool
    handler: Callable[[Any, dict[str, Any]], ToolResult] | None
    dispatched: bool = False
    dispatch_persistence_failed: bool = False
    cancelled_before_dispatch: bool = False
    # 实际派发给 handler 的单调时钟起点；未派发的调用不记录。
    started_monotonic: float | None = None
    # handler 返回（含异常）时的单调时钟；并行批次按真实返回时间计，而不是按源顺序收尾时间。
    finished_monotonic: float | None = None
    # 声明的协作期限（秒）；None 表示该工具无期限，执行器不为其计时或取消。
    deadline_seconds: float | None = None
    # 确认派发时登记的协作截止单调时刻；无期限为 None。审批与排队时间不计入。
    deadline_monotonic: float | None = None
    # 逐工具的协作取消信号：期限到点由执行器置位，经工具桥传给 handler。
    # 只通知、不强杀；与回合级 self._cancel 并存，按先到先得裁定终态。
    tool_cancel: threading.Event | None = None
    # 期限到点通知 handler 的守护定时器；派发时创建，收尾时撤销，不参与关闭 join。
    _deadline_timer: Any = None


@dataclass
class _ApprovalWait:
    """一次待决定的审批。`event` 负责唤醒等待方，`decision` 是用户的裁决。"""

    event: threading.Event = field(default_factory=threading.Event)
    decision: ApprovalOutcome | None = None
    deadline: float = float("inf")
    decision_record: dict[str, Any] | None = None


@dataclass(frozen=True)
class _SettledToolCall:
    """一次已持久化终态的工具调用及其执行状态事实。"""

    item: ToolResultItem
    execution_state: str


def _tool_batch_completed(results: list[_SettledToolCall], call_count: int) -> bool:
    """仅当全部预期调用均已真实执行到终态时，批次才能记为完成。"""
    return (call_count > 0 and len(results) == call_count
            and all(result.execution_state in {"completed", "failed"} for result in results))


class TurnRunner:
    def __init__(
        self,
        *,
        sessions: SessionStore,
        tool_bridge: Any,
        handlers: Mapping[str, Callable[[Any, dict[str, Any]], ToolResult]],
        provider: Provider | None,
        config: ModelConfig,
        notify: Notify,
        approval_required: frozenset[str] = frozenset(),
        approval_risks: Mapping[str, str] | None = None,
        approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT_SECONDS,
        tools: tuple[ToolSpec, ...] = (),
        system_prompt: str = "根据用户任务调用已注册工具，尊重中断与审批裁决。",
        validate_arguments: Callable[[str, dict[str, Any]], dict[str, Any] | None] | None = None,
        pause_on_result: Callable[[ToolResult], bool] | None = None,
        history_provider: Callable[[str], tuple[ChatMessage, ...]] | None = None,
        context_check: Callable[[list[ChatMessage], str], None] | None = None,
        drain_steering: Callable[[], list[UserMessage]] | None = None,
        stage_steering: Callable[[], tuple[list[UserMessage], Callable[[], None]]] | None = None,
        request_preparer: Callable[[ModelRequest], tuple[ModelRequest, dict[str, Any]]] | None = None,
        recover_context: Callable[[ModelRequest], ModelRequest | None] | None = None,
        lifecycle_hooks: LifecycleHooks | None = None,
        request_snapshot_store: RequestSnapshotStore | None = None,
        system_prompt_sections: Callable[[], list[dict[str, str]]] | None = None,
        persistence_fence: Callable[[str], None] | None = None,
        phase_recorder: Callable[[str, int], None] | None = None,
        dispatch_lock: Any | None = None,
        execution_modes: Mapping[str, str] | None = None,
        tool_deadlines: Mapping[str, float] | None = None,
        loop_policies: Mapping[str, str] | None = None,
        parallel_bridge_factory: Callable[[], Any] | None = None,
        parallel_bridge_close: Callable[[Any], None] | None = None,
        parallel_max_workers: int = 4,
        max_model_requests: int = DEFAULT_MAX_MODEL_REQUESTS,
    ) -> None:
        self.sessions = sessions
        self.tool_bridge = tool_bridge
        self.handlers = handlers
        self.provider = provider
        self.config = config
        self.notify = notify
        #: 需要用户批准的工具名。为空时闸门不介入，只读工具因此不受影响。
        self.approval_required = approval_required
        self._tools = tools
        model_tool_specs(tools)
        self._tool_result_limits = {tool.name: tool.max_model_result_bytes for tool in tools}
        self._tool_result_limits[MODEL_RESULT_READ_TOOL] = MODEL_RESULT_READ_SPEC.max_model_result_bytes
        self.system_prompt = system_prompt
        self.external_messages: tuple[ChatMessage, ...] = ()
        self.validate_arguments = validate_arguments
        self.pause_on_result = pause_on_result
        self.approval_timeout = approval_timeout
        self._pending_approvals: dict[str, _ApprovalWait] = {}
        self._approval_lock = threading.Lock()
        #: 当前回合的取消信号；由 run() 创建，interrupt() 置位。
        self._cancel_event: threading.Event | None = None
        self._blocked: ToolResult | None = None
        self.turn_id: str | None = None
        self.history_provider = history_provider
        self.context_check = context_check
        self.drain_steering = drain_steering
        self.stage_steering = stage_steering
        # Set by the host; "one-at-a-time" forbids a second staged batch per request.
        self.steering_mode = "all"
        self.request_preparer = request_preparer
        self.last_preparation: tuple[ModelRequest, dict[str, Any]] | None = None
        #: 实际发出请求的私有正文快照目录；None 时只落公开摘要、不写正文快照。
        self.request_snapshot_store = request_snapshot_store
        #: 返回系统提示各节（id/text）的回调，供快照记录各节字节数；None 时整体一节。
        self.system_prompt_sections = system_prompt_sections
        self.recover_context = recover_context
        self.lifecycle_hooks = lifecycle_hooks
        self.persistence_fence = persistence_fence
        self.phase_recorder = phase_recorder
        # The application shares this lock with interrupt acceptance.
        self._dispatch_lock = dispatch_lock or threading.Lock()
        self._run_lock = threading.Lock()
        if execution_modes is not None and (
                not isinstance(execution_modes, Mapping)
                or any(type(key) is not str or type(mode) is not str or mode not in {"sequential", "parallel"}
                       for key, mode in execution_modes.items())):
            raise ValueError("工具执行模式映射无效")
        if approval_risks is not None and (
                not isinstance(approval_risks, Mapping)
                or any(type(key) is not str or type(value) is not str
                       or value not in _APPROVAL_RISK_CONSEQUENTIAL
                       for key, value in approval_risks.items())):
            raise ValueError("审批风险分级映射无效")
        if tool_deadlines is not None and (
                not isinstance(tool_deadlines, Mapping)
                or any(type(key) is not str or type(value) not in (int, float)
                       or isinstance(value, bool) or value <= 0
                       for key, value in tool_deadlines.items())):
            raise ValueError("工具协作期限映射无效")
        if loop_policies is not None and (
                not isinstance(loop_policies, Mapping)
                or any(type(key) is not str or type(value) is not str or value not in {"count", "ignore"}
                       for key, value in loop_policies.items())):
            raise ValueError("循环提醒策略映射无效")
        if type(parallel_max_workers) is not int or not 1 <= parallel_max_workers <= 8:
            raise ValueError("并行工具 worker 上限必须是 1 到 8")
        self._execution_modes = dict(execution_modes or {})
        self._approval_risks = dict(approval_risks or {})
        self._tool_deadlines = dict(tool_deadlines or {})
        self._loop_policies = dict(loop_policies or {})
        self._parallel_bridge_factory = parallel_bridge_factory
        self._parallel_bridge_close = parallel_bridge_close or (lambda bridge: None)
        self._parallel_max_workers = parallel_max_workers
        self.context_abort: Callable[[], None] | None = None
        self.last_stream_error: ModelErrorInfo | None = None
        self.last_stream_recoverable = False
        self.last_stream_output_observed = False
        self._stop_recovery_used = False
        self.preparing_request_index: int | None = None
        self.max_model_requests = model_request_limit(max_model_requests)
        self.request_offset = 0

    @property
    def _cancel(self) -> threading.Event | None:
        return self._cancel_event

    @_cancel.setter
    def _cancel(self, event: threading.Event | None) -> None:
        self._cancel_event = event
        if event is None:
            return
        _instrument_cancel_event(event)
        if event.is_set():
            setattr(event, "cancel_monotonic", time.monotonic())
        elif hasattr(event, "cancel_monotonic"):
            try:
                delattr(event, "cancel_monotonic")
            except AttributeError:
                pass

    @property
    def tool_names(self) -> list[str]:
        return [tool.name for tool in self._tools]

    def tool_specs(self) -> tuple[ToolSpec, ...]:
        return model_tool_specs(self._tools)

    def _tool_result_limit(self, name: str) -> int:
        value = self._tool_result_limits.get(name, DEFAULT_MODEL_TOOL_RESULT_BYTES)
        return value if type(value) is int else DEFAULT_MODEL_TOOL_RESULT_BYTES

    def _record_phase(self, phase: str, attempt: int) -> None:
        if self.phase_recorder is not None:
            self.phase_recorder(phase, attempt)

    # ---------- 中断与审批 ----------

    def interrupt(self) -> None:
        """请求取消当前回合。会在下一个取消点生效，并顺带打断卡住的流。"""
        with self._dispatch_lock:
            if self._cancel is not None:
                self._cancel.set()
            else:
                # 迟到中断不再静默：没有活动回合时保留可观测诊断记录。
                _LOG.warning("interrupt called without an active turn (turnId=%s)", self.turn_id)
        # 流卡住时下游的 for/next 不会返回，取消点也就轮不到；这里主动把连接关掉，
        # 让阻塞中的读取立刻抛错退出。provider 不实现这个方法时只依赖取消点。
        abort = getattr(self.provider, "request_abort", None)
        if callable(abort):
            abort()
        if self.context_abort is not None:
            self.context_abort()

    def cancelled(self) -> bool:
        return self._cancel is not None and self._cancel.is_set()

    def resolve_approval(self, approval_id: str, approved: bool,
                         persist: Callable[[], dict[str, Any]] | None = None) -> bool:
        """落下一次审批裁决；返回 False 表示这个 id 不认得（已过期或不存在）。"""
        with self._approval_lock:
            wait = self._pending_approvals.get(approval_id)
            if (wait is None or wait.decision is not None or self.cancelled()
                    or time.monotonic() >= wait.deadline):
                return False
            if persist is not None:
                wait.decision_record = persist()
            recorded = (ApprovalOutcome.parse(wait.decision_record.get("decision"))
                        if wait.decision_record else None)
            wait.decision = (recorded if recorded is not None else
                             ApprovalOutcome.APPROVE if approved else ApprovalOutcome.DENY)
            wait.event.set()
            return True

    def expire_approval(self, approval_id: str,
                        outcome: ApprovalOutcome | str = ApprovalOutcome.EXPIRED) -> None:
        parsed = ApprovalOutcome.parse(outcome)
        if parsed is None or parsed in {ApprovalOutcome.APPROVE, ApprovalOutcome.DENY}:
            raise ValueError("审批失效结果必须是 expired、cancelled 或 unavailable")
        with self._approval_lock:
            wait = self._pending_approvals.get(approval_id)
            if wait is not None and wait.decision is None:
                wait.decision = parsed
                wait.event.set()

    def approval_settled(self, approval_id: str) -> bool:
        with self._approval_lock:
            wait = self._pending_approvals.get(approval_id)
            return wait is None or wait.decision is not None

    def _await_approval(self, approval_id: str) -> ApprovalOutcome:
        """等一次审批；超时与取消按不同结果返回，均按未批准处理。"""
        wait = self._pending_approvals[approval_id]
        while True:
            with self._approval_lock:
                if wait.decision is not None:
                    return wait.decision
                if self.cancelled():
                    wait.decision = ApprovalOutcome.CANCELLED
                    wait.event.set()
                    return ApprovalOutcome.CANCELLED
                if time.monotonic() >= wait.deadline:
                    wait.decision = ApprovalOutcome.EXPIRED
                    wait.event.set()
                    return ApprovalOutcome.EXPIRED
                remaining = wait.deadline - time.monotonic()
            wait.event.wait(min(0.2, remaining))

    def safe_error(self, error: object) -> str:
        secrets = (self.config.api_key.get(),) if self.config.api_key else ()
        return redact_secrets(str(error), extra=secrets)

    # ---------- 落库 ----------

    def append_user(self, thread_id: str, text: str, **metadata: Any) -> Entry:
        return self.sessions.append(
            thread_id,
            Entry(
                type="item",
                parent_id=self.sessions.last_entry_id(thread_id),
                payload={"kind": "userMessage", "text": text, "turnId": self.turn_id, **metadata},
            ),
        )

    def append_agent(self, thread_id: str, text: str, *, emit: bool = True,
                     status: str | None = None) -> Entry:
        if status is not None and status not in ("completed", "failed"):
            raise ValueError("助手消息状态必须是 completed 或 failed")
        payload: dict[str, Any] = {"kind": "agentMessage", "text": text, "turnId": self.turn_id}
        if status is not None:
            payload["status"] = status
        entry = self.sessions.append(
            thread_id,
            Entry(
                type="item",
                parent_id=self.sessions.last_entry_id(thread_id),
                payload=payload,
            ),
        )
        if emit:
            notification: dict[str, Any] = {"threadId": thread_id, "itemId": entry.id,
                                            "kind": "agentMessage", "text": text}
            if status is not None:
                notification["status"] = status
            self.notify(N_ITEM_COMPLETED, notification)
        return entry

    def start_tool_call(
        self,
        thread_id: str,
        name: str,
        arguments: dict[str, Any],
        call_id: str | None = None,
        approval: dict[str, Any] | None = None,
        batch_id: str | None = None,
        provider_continuation: dict[str, Any] | None = None,
        tool_batch_assistant_item_id: str | None = None,
        isolate_notifications: bool = False,
    ) -> Entry:
        """记一条工具调用（running）。

        条目 id 只用于协议事件里的 itemId；**模型给出的调用 id** 另存为 `toolCallId`。
        回填结果必须用模型那个 id：assistant 消息里的 `tool_use` / `function_call` 带的是它，
        两者不一致时上游会直接拒绝（Anthropic 报 tool_use_id 找不到，Responses 报
        "No tool output found for function call ..."）。

        `approval` 会在等待裁决期间就落库，这样界面能立刻渲染出审批卡，而不是等裁决完才看到。
        """
        payload: dict[str, Any] = {
            "kind": "toolCall",
            "toolName": name,
            "toolArguments": arguments,
            "status": "running",
            "turnId": self.turn_id,
            "executionState": "pending_approval" if approval else "queued",
        }
        if call_id:
            payload["toolCallId"] = call_id
        if batch_id:
            payload["toolBatchId"] = batch_id
        if tool_batch_assistant_item_id is not None:
            payload["toolBatchAssistantItemId"] = tool_batch_assistant_item_id
        if provider_continuation is not None:
            payload[ANTHROPIC_CONTINUATION_FIELD] = provider_continuation
        if approval is not None:
            payload["approval"] = approval
        entry = self.sessions.append(
            thread_id,
            Entry(
                type="item",
                parent_id=self.sessions.last_entry_id(thread_id),
                payload=payload,
            ),
        )
        def notify_started() -> None:
            self.notify(
                N_ITEM_STARTED, {"threadId": thread_id, "itemId": entry.id, "kind": "toolCall", "toolName": name}
            )
            self.notify(
                N_TOOL_CALL_STARTED,
                {"threadId": thread_id, "itemId": entry.id, "toolName": name, "arguments": arguments,
                 "executionState": payload["executionState"]},
            )

        if isolate_notifications:
            try:
                notify_started()
            except Exception as exc:
                _LOG.warning("tool start notification failed (%s)", type(exc).__name__)
        else:
            notify_started()
        return entry

    def _tool_phase(self, thread_id: str, entry: Entry, phase: str,
                    approval: dict | None = None) -> None:
        payload = {**(entry.payload or {}), "revises": entry.id, "executionState": phase}
        if approval is not None:
            payload["approval"] = dict(approval)
        self.sessions.append(thread_id, Entry(type="item", payload=payload))
        if approval is not None and phase in {"approved", "not_approved", "not_executed"}:
            self.notify("approval/decided", {"threadId": thread_id, "itemId": entry.id,
                                              "approval": dict(approval), "executionState": phase})

    def _model_visible_tool_result(self, thread_id: str, entry: Entry, name: str,
                                   result: ToolResult, *, execution_state: str | None = None,
                                   disposition: dict[str, str] | None = None) -> str:
        """Persist raw modelResult but return the untrusted-envelope form to the model."""
        source = tool_source(thread_id, entry, name)
        raw = model_result(result, source=source, item_id=entry.id,
                           max_bytes=self._tool_result_limit(name),
                           execution_state=execution_state, disposition=disposition)
        return untrusted_tool_result_content(raw, source=source, tool=name)

    def finish_tool_call(
        self,
        thread_id: str,
        entry: Entry,
        name: str,
        result: ToolResult,
        call_id: str | None = None,
        approval: dict[str, Any] | None = None,
        execution_state: str | None = None,
        duration_ms: int | None = None,
    ) -> bool:
        status = "completed" if result.ok else "failed"
        arguments = dict((entry.payload or {}).get("toolArguments") or {})
        source = tool_source(thread_id, entry, name)
        final_state = execution_state or status
        disposition = disposition_for_state(final_state, write=name in self.approval_required)
        payload: dict[str, Any] = {
            "kind": "toolCall",
            "toolName": name,
            "toolArguments": arguments,
            "status": status,
            "toolCallId": call_id or entry.id,
            "resultSummary": summarize_result(result),
            "revises": entry.id,
            "errorCode": (result.error or {}).get("code"),
            "recoveryAction": (result.error or {}).get("recovery_action"),
            "turnId": self.turn_id,
            "executionState": final_state,
            "result": {"ok": result.ok, "command": result.command, "data": result.data,
                       "pagination": result.pagination, "error": result.error, "hints": result.hints},
            "source": source,
            "modelResultLimitBytes": self._tool_result_limit(name),
            "modelResult": model_result(result, source=source, item_id=entry.id,
                                         max_bytes=self._tool_result_limit(name),
                                         execution_state=final_state, disposition=disposition),
        }
        if result.cli_argv is not None:
            payload["cliArgv"] = list(result.cli_argv)
        if result.cli_schema_version is not None:
            payload["cliSchemaVersion"] = result.cli_schema_version
        if disposition is not None:
            payload["disposition"] = disposition
        # 只统计获准后实际派发到返回的时间；未执行、拒绝或派发失败的调用不写这个字段。
        if duration_ms is not None:
            payload["durationMs"] = duration_ms
        if approval is not None:
            payload["approval"] = approval
        revision = Entry(type="item", parent_id=self.sessions.last_entry_id(thread_id), payload=payload)
        _, recovered = self.sessions.append_tool_revision(thread_id, revision)
        if self.lifecycle_hooks is not None:
            self.lifecycle_hooks.after_tool_call({
                "threadId": thread_id,
                "turnId": self.turn_id,
                "itemId": entry.id,
                "toolCallId": call_id or entry.id,
                "toolName": name,
                "status": status,
                "executionState": payload["executionState"],
                "ok": result.ok,
                "errorCode": (result.error or {}).get("code"),
            }, payload["result"], cancel_event=self._cancel)
        # Keep canonical result data durable; model context uses its own bounded projection.
        # Observers get a separate bounded projection and content-addressed read route.
        try:
            transport = project_item(thread_id, {"id": entry.id, **payload})
            self.notify(
                N_TOOL_CALL_COMPLETED,
                {
                    "threadId": thread_id,
                    "itemId": entry.id,
                    "toolName": name,
                    "status": status,
                    "executionState": payload["executionState"],
                    "ok": result.ok,
                    "error": project_error(result.error),
                    "resultSummary": payload["resultSummary"],
                    **({"durationMs": duration_ms} if duration_ms is not None else {}),
                    **{key: transport[key] for key in ("result", "resultOmitted", "resultRef") if key in transport},
                    **({"disposition": disposition} if disposition is not None else {}),
                    "source": source,
                    "approval": approval,
                },
            )
        except Exception as exc:
            raise ToolCompletionNotificationError from exc
        return recovered

    def execute_tool(
        self, thread_id: str, name: str, arguments: dict[str, Any], call_id: str | None = None,
        batch_id: str | None = None, provider_continuation: dict[str, Any] | None = None,
        tool_batch_assistant_item_id: str | None = None,
    ) -> ToolResultItem:
        """执行一个工具：审批闸门 -> 落库 + 发事件 -> 返回给模型的结果块。

        闸门对应 Pi 的 `beforeToolCall`（它可以阻断一次调用）：被拒绝的调用不执行，
        而是以 `is_error` 的工具结果回填给模型，让模型知道没被批准，而不是静默跳过。
        """
        return self._execute_tool(thread_id, name, arguments, call_id, batch_id,
                                  provider_continuation, tool_batch_assistant_item_id).item

    def _execute_tool(
        self, thread_id: str, name: str, arguments: dict[str, Any], call_id: str | None = None,
        batch_id: str | None = None, provider_continuation: dict[str, Any] | None = None,
        tool_batch_assistant_item_id: str | None = None,
    ) -> _SettledToolCall:
        prepared = self._prepare_tool(thread_id, name, arguments, call_id, batch_id, provider_continuation,
                                      tool_batch_assistant_item_id)
        if isinstance(prepared, _SettledToolCall):
            return prepared
        result = self._begin_dispatch(thread_id, prepared)
        if result is None:
            result = self._run_with_deadline(prepared, self._call_handler(prepared, self.tool_bridge))
        return self._finish_tool(thread_id, prepared, result)

    def _prepare_tool(
        self, thread_id: str, name: str, arguments: dict[str, Any], call_id: str | None,
        batch_id: str | None, provider_continuation: dict[str, Any] | None,
        tool_batch_assistant_item_id: str | None = None,
    ) -> _PreparedTool | _SettledToolCall:
        """校验、生命周期策略、审批与 start 持久化；只在回合主线程按模型顺序执行。"""
        approval: dict[str, Any] | None = None
        invalid: ToolResult | None = None
        try:
            if name == MODEL_RESULT_READ_TOOL:
                arguments = validate_model_result_read(arguments)
            elif self.validate_arguments is not None:
                normalized = self.validate_arguments(name, arguments)
                if normalized is not None:
                    if type(normalized) is not dict:
                        raise ValueError("工具参数校验器返回了无效结果")
                    arguments = normalized
        except ValueError as exc:
            invalid = ToolResult(ok=False, command=name, error={"code": "INVALID_PARAM", "message": str(exc)})
        if invalid is not None:
            # 模型参数可能任意深或任意形状；校验失败后原始值仍会落库供审阅，而条目
            # 投影与导出清理是纯 Python 递归，超深结构会让 thread/read 等永久
            # -32603。按投影上限净化后再写入；正常参数逐值不变。
            arguments = wire_value(arguments)
        policy_denied = False
        if invalid is None and self.lifecycle_hooks is not None:
            decision = self.lifecycle_hooks.before_tool_call({
                "threadId": thread_id,
                "turnId": self.turn_id,
                "toolCallId": call_id,
                "toolName": name,
                "arguments": arguments,
                "requiresApproval": name in self.approval_required,
            }, cancel_event=self._cancel)
            if self.cancelled():
                decision = None
            if decision is not None and not decision.allow:
                policy_denied = True
                invalid = ToolResult(ok=False, command=name, error={
                    "code": decision.code,
                    "message": self.safe_error(decision.message),
                    "recovery_action": "检查宿主生命周期策略后，明确发起新回合。",
                })
        if invalid is None and not self.cancelled() and name in self.approval_required:
            risk = self._approval_risks.get(name, "write")
            consequential = _APPROVAL_RISK_CONSEQUENTIAL[risk]
            description = _APPROVAL_RISK_DESCRIPTIONS[risk].format(name=name)
            approval = {
                "approvalId": uuid.uuid4().hex,
                "toolName": name,
                "description": description,
                "params": arguments,
                "paramsDigest": approval_parameters_digest(arguments),
                "consequential": consequential,
                "deadline": time.time() + self.approval_timeout,
            }
            with self._approval_lock:
                self._pending_approvals[approval["approvalId"]] = _ApprovalWait(
                    deadline=time.monotonic() + self.approval_timeout)

        entry = self.start_tool_call(thread_id, name, arguments, call_id, approval, batch_id,
                                     provider_continuation, tool_batch_assistant_item_id)

        if approval is not None:
            self.sessions.record_approval_asked(
                thread_id, approval_id=approval["approvalId"], item_id=entry.id,
                turn_id=self.turn_id, tool_name=name,
                params_digest=approval["paramsDigest"])
            self.notify(
                N_APPROVAL_REQUESTED,
                {
                    "approvalId": approval["approvalId"],
                    "threadId": thread_id,
                    "itemId": entry.id,
                    "toolName": name,
                    "summary": approval["description"],
                    "params": arguments,
                    "paramsDigest": approval["paramsDigest"],
                    "consequential": approval["consequential"],
                    "deadline": approval["deadline"],
                },
            )
            raw_decision = self._await_approval(approval["approvalId"])
            decision = ApprovalOutcome.parse(raw_decision) or ApprovalOutcome.UNAVAILABLE
            with self._approval_lock:
                wait = self._pending_approvals.pop(approval["approvalId"], None)
            approval["decision"] = decision.value
            if wait is not None and wait.decision_record is not None:
                approval.update(wait.decision_record["approval"])
                recorded = ApprovalOutcome.parse(approval.get("decision"))
                if recorded is not None:
                    decision = recorded
                approval["decision"] = decision.value
            else:
                approval["decidedAt"] = datetime.now(timezone.utc).isoformat()
            # Persist consent before any side effect. A restart never consumes it again.
            decision_phase = ("approved" if decision is ApprovalOutcome.APPROVE else
                              "not_approved" if decision is ApprovalOutcome.DENY else "not_executed")
            self._tool_phase(thread_id, entry, decision_phase, approval)
            self.sessions.record_approval_decided(
                thread_id, approval_id=approval["approvalId"], item_id=entry.id,
                turn_id=self.turn_id, tool_name=name,
                params_digest=approval["paramsDigest"], outcome=decision)
            if decision is not ApprovalOutcome.APPROVE:
                if decision is ApprovalOutcome.DENY:
                    message = "用户拒绝了这个操作"
                    error_code, execution_state = "NOT_APPROVED", "not_approved"
                elif decision is ApprovalOutcome.CANCELLED:
                    message = "审批等待已取消，工具未执行"
                    error_code, execution_state = "CANCELLED", "not_executed"
                elif decision is ApprovalOutcome.UNAVAILABLE:
                    message = "审批通道不可用，未获批准，工具未执行"
                    error_code, execution_state = "APPROVAL_UNAVAILABLE", "not_executed"
                else:
                    message = "审批已失效，工具未执行"
                    error_code, execution_state = "APPROVAL_EXPIRED", "not_executed"
                disposition = disposition_for_state(execution_state, write=True)
                denied = ToolResult(
                    ok=False, command=name, error={"code": error_code, "message": message}
                )
                self.finish_tool_call(thread_id, entry, name, denied, call_id, approval,
                                      execution_state)
                return _SettledToolCall(
                    ToolResultItem(
                        tool_call_id=call_id or entry.id,
                        content=self._model_visible_tool_result(
                            thread_id, entry, name, denied,
                            execution_state=execution_state, disposition=disposition),
                        is_error=True,
                    ),
                    execution_state,
                )

        handler = self.handlers.get(name)
        if name == MODEL_RESULT_READ_TOOL:
            handler = lambda _bridge, values: read_model_tool_result(self.sessions, thread_id, values)
        return _PreparedTool(name=name, arguments=arguments, call_id=call_id, entry=entry,
                             approval=approval, invalid=invalid, policy_denied=policy_denied,
                             handler=handler)

    def _begin_dispatch(self, thread_id: str, prepared: _PreparedTool) -> ToolResult | None:
        """在主线程写入 executing 阶段并确认可派发；返回 None 表示 handler 可以开始。"""
        name = prepared.name
        if self.cancelled():
            prepared.cancelled_before_dispatch = True
            return ToolResult(ok=False, command=name, error={"code": "CANCELLED", "message": "操作已取消，未执行工具"})
        if prepared.invalid is not None:
            return prepared.invalid
        if prepared.handler is None:
            return ToolResult(ok=False, command=name, error={"code": "NOT_SUPPORTED", "message": f"未知工具 {name}"})
        prepared.deadline_seconds = self._tool_deadline_seconds(name)
        try:
            self._tool_phase(thread_id, prepared.entry, "executing", prepared.approval)
            with self._dispatch_lock:
                prepared.cancelled_before_dispatch = self.cancelled()
                prepared.dispatched = not prepared.cancelled_before_dispatch
                # 计时从确认派发开始，审批等待与排队时间不计入工具执行耗时。
                if prepared.dispatched:
                    prepared.started_monotonic = time.monotonic()
                    # 协作期限同样从确认派发点起算；审批与排队时间不计入。
                    if prepared.deadline_seconds is not None:
                        prepared.deadline_monotonic = prepared.started_monotonic + prepared.deadline_seconds
                    # 在派发锁内先备好取消信号，使 worker 能立即读取；定时器在派发后安排。
                    prepared.tool_cancel = threading.Event()
        except Exception:
            prepared.dispatch_persistence_failed = True
            result = ToolResult(ok=False, command=name, error={
                "code": "SESSION_PERSISTENCE_ERROR",
                "message": "执行状态未能持久化，工具未派发；请检查会话状态后再继续",
            })
            self._blocked = result
            return result
        if prepared.cancelled_before_dispatch:
            return ToolResult(ok=False, command=name, error={"code": "CANCELLED", "message": "操作已取消，未执行工具"})
        if prepared.dispatched:
            # 已确认可派发后再安排期限看门狗：只 set 事件、不强杀、不 join、不阻塞关闭。
            self._arm_deadline(prepared)
            # 执行状态已由 _tool_phase 持久化；通知失败只影响实时徽标，完成事件仍会给出终态。
            try:
                self.notify(N_TOOL_CALL_EXECUTING, {
                    "threadId": thread_id, "itemId": prepared.entry.id,
                    "toolName": name, "executionState": "executing",
                })
            except Exception:
                pass
        return None

    def _call_handler(self, prepared: _PreparedTool, bridge: Any) -> ToolResult:
        """只调用 handler；可在并行 worker 中运行，不触碰会话持久化或回合状态。"""
        self._cooperation_event(prepared, bridge)
        try:
            return snapshot_result(prepared.handler(bridge, prepared.arguments))
        except Exception as exc:
            return ToolResult(ok=False, command=prepared.name,
                              error={"code": "TOOL_ERROR", "message": self.safe_error(exc)})
        finally:
            # 并行批次按源顺序收尾，耗时必须停在 handler 真正返回的时刻。
            prepared.finished_monotonic = time.monotonic()

    def _cooperation_event(self, prepared: _PreparedTool, bridge: Any) -> None:
        """把逐工具协作取消信号挂到工具桥上，供 handler 经统一属性读取；无期限则跳过。

        只新增事件源，不改动 #4806 的 CLI I/O join 与收尾逻辑：桥不支持该属性时
        （如自定义桥）保持原状，期限看门狗仍会置位 tool_cancel，终态裁定不依赖桥。
        """
        tool_cancel = prepared.tool_cancel
        if tool_cancel is None:
            return
        try:
            bridge.cooperation_event = tool_cancel
        except Exception:
            return

    def _tool_deadline_seconds(self, name: str) -> float | None:
        value = self._tool_deadlines.get(name)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def _arm_deadline(self, prepared: _PreparedTool) -> None:
        """确认派发后登记逐工具协作截止并置位取消信号；无期限的工具直接跳过。

        截止时刻从确认派发（started_monotonic）起算，审批与排队时间不计入。
        到期只置位 tool_cancel 通知 handler，不强杀线程、不提前返回，也不谎报仍在
        运行的 handler 已超时。看门狗是守护线程，只 set 事件、不 join、不阻塞关闭。
        """
        seconds = prepared.deadline_seconds
        if seconds is None or prepared.deadline_monotonic is None:
            return
        delay = prepared.deadline_monotonic - time.monotonic()
        timer = threading.Timer(max(0.0, delay), prepared.tool_cancel.set)
        timer.daemon = True
        timer.name = f"tool-deadline-{prepared.name}"
        try:
            timer.start()
        except BaseException:
            # 无法安排看门狗时不阻断派发：期限退化为「不主动取消」，由 handler 自行收尾。
            return
        prepared._deadline_timer = timer

    def _disarm_deadline(self, prepared: _PreparedTool) -> None:
        timer = getattr(prepared, "_deadline_timer", None)
        if timer is not None:
            try:
                timer.cancel()
            except BaseException:
                pass
            prepared._deadline_timer = None

    def _run_with_deadline(self, prepared: _PreparedTool, result: ToolResult) -> ToolResult:
        """在 handler 真正返回后裁定终态：期限取消、外部取消或正常结果，先到先得。

        不重复结算、不把已发生的写操作标成未执行：只有 handler 已经收尾（result 已是
        其真实返回值）才在此改写为 TOOL_TIMEOUT / CANCELLED；协作取消与外部取消同时
        或先后发生时，用单调时间戳裁定确定性的单一胜出者。
        """
        self._disarm_deadline(prepared)
        if prepared.deadline_seconds is None:
            # 未声明期限的工具保持既有取消 / 收尾语义，本机制不介入。
            return result
        tool_cancel = prepared.tool_cancel
        if tool_cancel is None:
            return result
        turn_cancel = self._cancel
        tool_cancelled = tool_cancel.is_set()
        turn_cancelled = turn_cancel is not None and turn_cancel.is_set()
        if not tool_cancelled and not turn_cancelled:
            return result
        timeout_at = prepared.deadline_monotonic if tool_cancelled else float("inf")
        cancel_at = _cancel_stamp(turn_cancel) if turn_cancelled and turn_cancel is not None else float("inf")
        timeout_wins = tool_cancelled and (not turn_cancelled or timeout_at <= cancel_at)
        if timeout_wins:
            return self._timeout_result(prepared, result)
        return self._cancelled_dispatch_result(prepared, result)

    def _deadline_seconds_text(self, seconds: float) -> str:
        text = f"{seconds:g}"
        return text if "." in text or "e" in text or "E" in text else text + ".0"

    def _timeout_result(self, prepared: _PreparedTool, handler_result: ToolResult) -> ToolResult:
        seconds = prepared.deadline_seconds
        deadline_text = self._deadline_seconds_text(seconds) if seconds is not None else "未知"
        message = (f"工具 {wire_text(prepared.name)} 超过声明的 {deadline_text} 秒协作期限；"
                   "已通知收尾，请核对已发出的操作与平台状态，不要自动重试。")
        return ToolResult(
            ok=False, command=prepared.name,
            error={"code": TOOL_TIMEOUT_CODE, "message": message,
                   "recovery_action": "核对平台状态后再明确发起下一步；不要自动重试。"})

    def _cancelled_dispatch_result(self, prepared: _PreparedTool, handler_result: ToolResult) -> ToolResult:
        message = "操作已取消，已派发但未确认完成；请先核对平台状态，不要自动重试。"
        return ToolResult(
            ok=False, command=prepared.name,
            error={"code": "CANCELLED", "message": message,
                   "recovery_action": "核对平台状态后再明确发起下一步；不要自动重试。"})

    def _finish_tool(self, thread_id: str, prepared: _PreparedTool,
                     result: ToolResult | None) -> _SettledToolCall:
        """暂停判定、finish 持久化与通知；只在回合主线程按模型顺序执行。"""
        name, call_id, entry, approval = prepared.name, prepared.call_id, prepared.entry, prepared.approval
        if result is None:
            result = _interrupted_tool_result(name)
        dispatched = prepared.dispatched
        # 只统计实际派发后的执行时间；等待审批、拒绝与派发前取消都不产生耗时。
        duration_ms = None
        if dispatched and prepared.started_monotonic is not None:
            finished = prepared.finished_monotonic if prepared.finished_monotonic is not None else time.monotonic()
            duration_ms = max(0, int(round((finished - prepared.started_monotonic) * 1000)))
        pause = False
        if not result.ok and name != MODEL_RESULT_READ_TOOL and self.pause_on_result is not None:
            try:
                pause = self.pause_on_result(snapshot_result(result))
                if type(pause) is not bool:
                    raise ValueError
            except Exception:
                result = ToolResult(ok=False, command=name, error={"code": "TOOL_ERROR", "message": "工具暂停策略回调失败"})
                pause = True
        if prepared.policy_denied:
            self._blocked = result
        # CLI_ARGUMENT_ERROR 表示子进程从未启动：既不把结果说成可能已生效（终态按
        # 未执行结算），也要暂停本回合让操作者看到原因，不能由模型自行重试。
        unstarted = (result.error or {}).get("code") == "CLI_ARGUMENT_ERROR" and result.cli_schema_version is None
        if not result.ok and (pause or unstarted
                              or (name in self.approval_required
                                  and (result.error or {}).get("code") not in {"INVALID_PARAM", "CANCELLED"})):
            self._blocked = result
        # 已批准并派发的审批工具一旦失败，外部状态可能已经改变：不依赖错误码白名单
        # 或上游自报的未知标记；唯一例外是确认子进程未启动的 CLI_ARGUMENT_ERROR。
        unknown = (dispatched and name in self.approval_required and not result.ok
                   and not unstarted)
        execution_state = ("not_executed" if prepared.policy_denied or prepared.dispatch_persistence_failed
                           or prepared.cancelled_before_dispatch or prepared.invalid is not None
                           or prepared.handler is None or unstarted
                           else "outcome_unknown" if unknown else None)
        final_state = execution_state or ("completed" if result.ok else "failed")
        disposition = disposition_for_state(final_state, write=name in self.approval_required)
        try:
            recovered_persistence = self.finish_tool_call(thread_id, entry, name, result, call_id, approval,
                execution_state, duration_ms)
            if recovered_persistence:
                self._blocked = ToolResult(ok=False, command=name, error={
                    "code": "TOOL_RESULT_PERSISTENCE_RECOVERED",
                    "message": "工具结果已恢复写入；为避免继续使用不确定的回合状态，本回合已暂停。",
                    "recovery_action": "核对已保存的工具结果后，明确发起下一回合。",
                })
        except ToolCompletionNotificationError:
            self._blocked = ToolResult(ok=False, command=name, error={
                "code": "TOOL_RESULT_NOTIFICATION_FAILED",
                "message": "工具结果已保存，但完成通知失败；本回合已暂停以便重新读取会话状态。",
                "recovery_action": "刷新会话并核对已保存结果后，再明确发起下一步。",
            })
            return _SettledToolCall(
                ToolResultItem(tool_call_id=call_id or entry.id,
                    content=self._model_visible_tool_result(
                        thread_id, entry, name, result,
                        execution_state=final_state, disposition=disposition),
                    is_error=not result.ok),
                final_state,
            )
        except ToolRevisionPersistenceError as persistence_error:
            # 派发状态不能由异常类型反推：取消或策略拒绝时结果未送达，仍是可安全重试的 not_executed。
            uncertain_state = final_state if not dispatched else "outcome_unknown"
            uncertain_disposition = disposition_for_state(
                uncertain_state, write=name in self.approval_required)
            message = ("工具已经派发，但结果无法确认已保存；请先核对外部状态，不要直接重试。"
                       if dispatched else "工具没有派发，结果无法确认已保存；请先核对会话状态。")
            uncertain = ToolResult(ok=False, command=name, error={
                "code": "TOOL_RESULT_OUTCOME_UNKNOWN",
                "message": message,
                "recovery_action": "检查会话记录与平台状态后，再明确发起下一步。",
            })
            self._blocked = uncertain
            if persistence_error.outcome != "absent":
                if self.persistence_fence is not None:
                    self.persistence_fence(thread_id)
                return _SettledToolCall(
                    ToolResultItem(tool_call_id=call_id or entry.id,
                        content=self._model_visible_tool_result(
                            thread_id, entry, name, uncertain,
                            execution_state=uncertain_state, disposition=uncertain_disposition),
                        is_error=True),
                    uncertain_state,
                )
            try:
                self.finish_tool_call(thread_id, entry, name, uncertain, call_id, approval,
                                      uncertain_state, duration_ms)
            except ToolCompletionNotificationError:
                pass
            except ToolRevisionPersistenceError:
                if self.persistence_fence is not None:
                    self.persistence_fence(thread_id)
            return _SettledToolCall(
                ToolResultItem(tool_call_id=call_id or entry.id,
                    content=self._model_visible_tool_result(
                        thread_id, entry, name, uncertain,
                        execution_state=uncertain_state, disposition=uncertain_disposition),
                    is_error=True),
                uncertain_state,
            )
        return _SettledToolCall(
            ToolResultItem(
                tool_call_id=call_id or entry.id,
                content=self._model_visible_tool_result(
                    thread_id, entry, name, result,
                    execution_state=final_state, disposition=disposition),
                is_error=not result.ok,
            ),
            final_state,
        )

    def _call_handler_settled(self, prepared: _PreparedTool, bridge: Any) -> ToolResult:
        """并行 worker 调用 handler 后按同一规则裁定协作期限终态，再交主线程收尾。

        与串行路径共用 `_run_with_deadline`，保证逐工具独立计时与确定性的取消 / 超时
        裁定；只读取本工具的 `prepared` 与不可变映射，不触碰会话持久化或回合状态。
        """
        return self._run_with_deadline(prepared, self._call_handler(prepared, bridge))

    def _parallel_batch_enabled(self, calls: tuple[ToolCallBlock, ...]) -> bool:
        """整批显式 parallel、均无审批且宿主能提供独立工具桥时才并发（任一 sequential 即整批串行）。"""
        if len(calls) < 2 or self._parallel_bridge_factory is None or self._parallel_max_workers < 2:
            return False
        return all(self._execution_modes.get(call.name) == "parallel"
                   and call.name not in self.approval_required and call.name in self.handlers
                   for call in calls)

    def _execute_parallel_batch(
        self, thread_id: str, calls: tuple[ToolCallBlock, ...], batch_id: str,
        provider_continuation: dict[str, Any] | None,
        assistant_item_id: str | None = None,
    ) -> list[_SettledToolCall]:
        """按模型顺序 prepare，有界并发 handler，按模型顺序落 finish。

        在途 handler 不超过 worker 上限，批内 worker 为 daemon 线程且不参与解释器退出时的
        全局 join；工具桥按需创建并在批内复用，每个至多关闭一次。
        prepare 惰性进行：仅在有空闲槽位即将派发时才运行钩子并落 start；拒绝、暂停或取消
        后未 prepare 的调用与串行一致只经 `_skip_calls` 收尾；异常时先收尾已 prepare 的调用
        再传播。额外工具桥创建失败后本批不再重试。只有首个工具桥创建失败时抛出
        `_ParallelUnavailable`，此时尚无任何调用落库或启动；正常返回（含空结果）
        表示并行路径已接管整批，调用方不得再回退串行。
        """
        bridges: list[Any] = []
        free: list[Any] = []

        def new_bridge() -> Any | None:
            try:
                bridge = self._parallel_bridge_factory()
            except Exception:
                return None
            if bridge is None or bridge is self.tool_bridge or any(bridge is known for known in bridges):
                return None
            try:
                bridge.cancel_event = self._cancel
            except Exception:
                try:
                    self._parallel_bridge_close(bridge)
                except Exception:
                    pass
                return None
            bridges.append(bridge)
            return bridge

        first = new_bridge()
        if first is None:
            raise _ParallelUnavailable("并行工具桥无法安全创建")
        free.append(first)
        bridge_failed = False
        try:
            results: list[_SettledToolCall] = []
            limit = min(self._parallel_max_workers, len(calls))
            # 已 prepare 但尚未 finalize 的调用：index -> (prepared, task|None, bridge|None, early outcome|None)
            pending: dict[
                int,
                tuple[_PreparedTool | _SettledToolCall, _ParallelTask | None, Any, ToolResult | None],
            ] = {}
            next_index = 0
            stopped = False
            with _ParallelExecutor(max_workers=limit) as executor:
                try:
                    for index in range(len(calls)):
                        while (not stopped and next_index < len(calls)
                               and sum(1 for p in pending.values() if p[1] is not None) < limit):
                            if self._blocked is not None or self.cancelled():
                                stopped = True
                                break
                            if free:
                                bridge = free.pop()
                            elif bridge_failed:
                                break
                            else:
                                bridge = new_bridge()
                                if bridge is None:
                                    # 本批不再尝试新建工具桥，等待在途调用释放已有工具桥。
                                    bridge_failed = True
                                    break
                            call = calls[next_index]
                            try:
                                # 惰性按源顺序 prepare：仅在即将派发时运行钩子并落 start。
                                item = self._prepare_tool(thread_id, call.name, dict(call.arguments), call.id,
                                                          batch_id, provider_continuation if next_index == 0 else None,
                                                          assistant_item_id)
                            except BaseException:
                                free.append(bridge)
                                raise
                            if isinstance(item, _SettledToolCall):
                                free.append(bridge)
                                pending[next_index] = (item, None, None, None)
                            elif item.policy_denied:
                                # 与串行一致：策略拒绝会暂停回合，其后的调用不再 prepare。
                                free.append(bridge)
                                pending[next_index] = (item, None, None, item.invalid)
                                stopped = True
                            else:
                                # 先登记再派发：派发或提交抛 BaseException 时仍由清理路径收尾。
                                pending[next_index] = (item, None, None, None)
                                outcome = self._begin_dispatch(thread_id, item)
                                if outcome is None:
                                    pending[next_index] = (item,
                                                           executor.submit(self._call_handler_settled, item, bridge),
                                                           bridge, None)
                                else:
                                    free.append(bridge)
                                    pending[next_index] = (item, None, None, outcome)
                                    if self._blocked is not None:
                                        stopped = True
                            next_index += 1
                        if index >= next_index:
                            break
                        item, future, bridge, outcome = pending.pop(index)
                        try:
                            if isinstance(item, _SettledToolCall):
                                results.append(item)
                            else:
                                if future is not None:
                                    outcome = future.result()
                                    free.append(bridge)
                                results.append(self._finish_tool(
                                    thread_id, item,
                                    outcome if outcome is not None else _interrupted_tool_result(item.name)))
                        except BaseException:
                            # 当前调用已出队：放回清理表，以中断结果收尾后再原样传播。
                            if isinstance(item, _PreparedTool):
                                pending[index] = (item, None, None, _interrupted_tool_result(item.name))
                            raise
                        if self._blocked is not None or self.cancelled():
                            stopped = True
                except BaseException:
                    # 异常前已 prepare 的调用：等待在途 handler 并按序收尾，不留孤儿 start，再原样传播。
                    for index in sorted(pending):
                        item, future, _bridge, outcome = pending.pop(index)
                        if not isinstance(item, _PreparedTool):
                            continue
                        if future is not None:
                            try:
                                outcome = future.result()
                            except BaseException:
                                # handler 抛出 BaseException（如中断）：结果无法确认，但条目仍须收尾。
                                outcome = _interrupted_tool_result(item.name)
                        try:
                            self._finish_tool(thread_id, item,
                                              outcome if outcome is not None
                                              else _interrupted_tool_result(item.name))
                        except BaseException:
                            # 收尾本身失败时不覆盖正在传播的原始异常；该条目已尽力写入终态。
                            pass
                    raise
            if next_index < len(calls):
                # 与串行一致：拒绝 / 暂停 / 取消后未 prepare 的调用只经 `_skip_calls` 收尾。
                self._skip_calls(thread_id, calls[next_index:], batch_id,
                                 provider_continuation=provider_continuation if next_index == 0 else None,
                                 assistant_item_id=assistant_item_id)
            return results
        finally:
            for bridge in bridges:
                try:
                    bridge.cancel_event = None
                except Exception:
                    pass
                try:
                    self._parallel_bridge_close(bridge)
                except Exception:
                    pass

    # ---------- 历史重建 ----------

    def history(self, thread_id: str) -> tuple[ChatMessage, ...]:
        """从条目还原模型可见的历史。

        工具调用按「assistant(tool_use) + user(tool_result)」成对回放；
        `status=running` 的条目说明该轮未收尾，跳过。
        """
        if self.history_provider is not None:
            return self.history_provider(thread_id)
        return messages_from_items(self.sessions.read_items(thread_id),
                                   write_tools=frozenset(self.approval_required))

    # ---------- 运行 ----------

    @staticmethod
    def _history_messages(request: ModelRequest,
                          external_messages: tuple[ChatMessage, ...]) -> list[ChatMessage]:
        """剥离合成外部前缀；前缀被篡改或重复时失败关闭，不能把非系统内容误当历史。"""
        if tuple(request.messages[:len(external_messages)]) != external_messages:
            raise ValueError("模型请求外部上下文前缀被修改，拒绝继续")
        remaining = request.messages[len(external_messages):]
        if external_messages and tuple(remaining[:len(external_messages)]) == external_messages:
            raise ValueError("模型请求外部上下文前缀重复，拒绝继续")
        return list(remaining)

    def _summary_generation(self, thread_id: str) -> tuple[str, Any] | None:
        """返回当前最新摘要检查点的代际标识；没有摘要时为 None。"""
        for entry in reversed(self.sessions.read_entries(thread_id)):
            if entry.get("type") != "context_checkpoint":
                continue
            payload = entry.get("payload")
            if isinstance(payload, Mapping):
                return (str(entry.get("id")), payload.get("sourceDigest"))
        return None

    def _stop_recovery_signal(self, request: ModelRequest,
                              assistant: AssistantMessage) -> tuple[StopRecoverySignal | None, bool]:
        """Return a narrow stop signal plus whether calibrated usage gates recovery."""
        if assistant.stop_reason not in {"stop", "length"} or assistant.usage is None:
            return None, False
        snapshot = self.last_preparation[1] if self.last_preparation is not None else None
        if not isinstance(snapshot, dict):
            return None, False
        provider = snapshot.get("provider")
        if provider != self.config.provider or snapshot.get("model") != request.model:
            return None, False
        signal = stop_recovery_signal(
            provider=provider, stop_reason=assistant.stop_reason, usage=assistant.usage,
            context_window=snapshot.get("contextWindow"),
            requested_max_tokens=snapshot.get("requestedOutputTokens"))
        if signal is None:
            return None, False
        fingerprint = snapshot.get("requestFingerprint")
        calibrated = (snapshot.get("usageApplied") is True
                      and isinstance(fingerprint, str)
                      and fingerprint == request_fingerprint(self.config.provider, request))
        return signal, calibrated

    def _omit_stop_attempt(self, thread_id: str, *, assistant_item_id: str | None,
                           skipped_ids: list[str], batch_id: str) -> None:
        ContextService(self.sessions).omit_failed_attempt(
            thread_id, assistant_item_id=assistant_item_id,
            tool_item_ids=skipped_ids, batch_id=batch_id)

    def _try_stop_recovery(self, thread_id: str, request: ModelRequest,
                           recovery_budget: ModelRecoveryBudget,
                           external_messages: tuple[ChatMessage, ...]
                           ) -> tuple[str | None, ModelRequest | None, bool, str]:
        """Consume one shared retry, then compact-and-retry only on surface progress."""
        if not recovery_budget.consume_retry(self._cancel):
            if self.cancelled():
                return "interrupted", None, False, ""
            return None, None, False, "budget"
        self._stop_recovery_used = True
        try:
            replacement = self.recover_context(request)
        except ContextCompactionFailed as exc:
            return self._context_failed(thread_id, exc), None, True, ""
        except ModelRequestRejected as exc:
            return self._request_rejected(thread_id, exc), None, True, ""
        if self.cancelled():
            return "interrupted", None, True, ""
        if replacement is None or tuple(replacement.messages) == tuple(request.messages):
            return None, None, True, "no_progress"
        self._history_messages(replacement, external_messages)
        return None, replacement, True, ""

    def run(self, thread_id: str, cancel: threading.Event | None = None) -> str:
        """跑一个回合，结束时发 thread/updated。

        `turn/started` 由入口负责发出（它才知道 turnId），这里只管回合本身。
        `cancel` 由调用方提供：同一个取消信号也要能被确定性的回合路径使用。
        返回值是这一轮的收尾状态：`completed` / `interrupted` / `blocked` / `error`。
        """
        if self.provider is None:
            raise RuntimeError("run() 需要已配置的 provider；无 provider 时请走确定性路径")
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("TurnRunner 已在运行，禁止重入或并发执行")
        try:
            max_model_requests = model_request_limit(self.max_model_requests)

            self._cancel = cancel or threading.Event()
            self.tool_bridge.cancel_event = self._cancel
            self._blocked = None
            self.last_preparation = None
            self._stop_recovery_used = False
            recovery_budget = ModelRecoveryBudget()
            loop_guard = LoopGuard()
        except BaseException:
            self._run_lock.release()
            raise


        try:
            messages = list(self.history(thread_id))
            sent_history: tuple[ChatMessage, ...] | None = None
            external_messages = self.external_messages
            if not isinstance(external_messages, tuple):
                raise ValueError("外部上下文消息必须是元组")
            specs = self.tool_specs()
            if type(self.request_offset) is not int or not 0 <= self.request_offset <= max_model_requests:
                raise ValueError("模型续接请求偏移超出配置上限")
            pending_steering: tuple[list[UserMessage], Callable[[], None]] | None = None
            overflow_retried = False
            recovered_request: ModelRequest | None = None
            for _round in range(self.request_offset, max_model_requests):
                if self.cancelled():
                    return "interrupted"

                staged = None
                steering_batches: list[list[UserMessage]] = []
                request_budget: dict[str, Any] = {}
                transform_facts: dict[str, Any] = {}
                steering_applied = False
                if recovered_request is not None:
                    # 恢复已推进摘要代际，直接复用重建请求，避免重复执行准备副作用。
                    request = recovered_request
                    recovered_request = None
                    self._record_preparation(thread_id, request, request_budget,
                                            transform_facts=transform_facts,
                                            fingerprint_stage="final",
                                            steering_applied=False)
                else:
                    if self.stage_steering is not None:
                        staged = pending_steering if pending_steering is not None else self.stage_steering()
                        pending_steering = None
                        if staged[0]:
                            loop_guard.reset()
                        messages.extend(staged[0])
                    elif self.drain_steering is not None:
                        steering = self.drain_steering()
                        if steering:
                            loop_guard.reset()
                        messages.extend(steering)
                    if self.context_check is not None:
                        self.context_check([*external_messages, *messages], self.system_prompt)

                    request = ModelRequest(
                        model=self.config.model,
                        system=self.system_prompt,
                        messages=tuple((*external_messages, *messages)),
                        tools=specs,
                        max_tokens=self.config.max_tokens,
                        effort=self.config.effort,
                        thinking=self.config.thinking,
                        recovery_budget=recovery_budget,
                    )
                    steering_batches = [staged[0]] if staged is not None and staged[0] else []
                    request_budget: dict[str, Any] = {}
                    commits: list[Callable[[], None]] = []
                    if self.request_preparer is not None:
                        try:
                            before = request
                            self.preparing_request_index = _round
                            request, request_budget = self.request_preparer(request)
                            messages = self._history_messages(request, external_messages)
                            # A summary can take long enough for new steering to arrive.
                            # Catch up once, before consuming either batch or calling a model.
                            if staged is not None:
                                commits.append(staged[1])
                            prepared_history = request.messages != before.messages
                            if (prepared_history and self.stage_steering is not None
                                    and not (self.steering_mode == "one-at-a-time"
                                             and staged is not None and staged[0])):
                                catch_up, catch_up_commit = self.stage_steering()
                                if catch_up:
                                    loop_guard.reset()
                                    steering_batches.append(catch_up)
                                    messages.extend(catch_up)
                                    request = replace(request, messages=tuple((*external_messages, *messages)))
                                    request, request_budget = self.request_preparer(request)
                                    messages = self._history_messages(request, external_messages)
                                    commits.append(catch_up_commit)
                        except ContextBudgetExceeded as exc:
                            self._record_preparation(thread_id, request, exc.budget,
                                                    fingerprint_stage="prepared")
                            if self.cancelled():
                                return "interrupted"
                            message = str(exc)
                            self.append_agent(thread_id, message, status="failed")
                            self.notify(N_SESSION_ERROR, {"threadId": thread_id,
                                "code": "CONTEXT_BUDGET_EXCEEDED", "message": message})
                            return "blocked"
                        except ContextCompactionFailed as exc:
                            return self._context_failed(thread_id, exc)
                        except ModelRequestRejected as exc:
                            return self._request_rejected(thread_id, exc)
                    try:
                        request, transform_facts = check_model_request(self.lifecycle_hooks, self.config, request, request_budget,
                            purpose="turn", request_index=_round, cancel_event=self._cancel,
                            thread_id=thread_id, turn_id=self.turn_id, max_model_requests=max_model_requests)
                    except ModelRequestRejected as exc:
                        return self._request_rejected(thread_id, exc)
                    prepared_history = tuple(self._history_messages(request, external_messages))
                    ensure_append_only_history(sent_history, prepared_history,
                                               rebuilt=request.history_rebuilt)
                    sent_history = prepared_history
                    messages = list(prepared_history)
                if self.cancelled():
                    return "interrupted"
                # 指纹在变换与任务身份之后、调用 provider 之前统一计算，
                # 让 context_budget / model_usage / 工具批次 / 续接校验共用最终口径。
                # 提交过的转向批次属于实际发送请求的一部分，用 steeringApplied 标记。
                steering_applied = bool(steering_batches)
                self._record_preparation(thread_id, request, request_budget,
                                        transform_facts=transform_facts,
                                        fingerprint_stage="final",
                                        steering_applied=steering_applied)
                if self.request_preparer is not None:
                    # 逐项隔离：转向项的提交是观察面之外的持久化步骤，任一批次抖动
                    # 都不得把整回合炸成 error。commit 实现内部已对单项做降级收尾
                    # （转 paused），此处再兜一层，保证回合按原有语义继续。
                    for commit in commits:
                            try:
                                commit()
                            except Exception:
                                pass
                elif staged is not None:
                    try:
                        staged[1]()
                    except Exception:
                        pass
                self._record_phase("model_request", _round + 1)
                tool_batch_id = uuid.uuid4().hex[:12]
                # 实际发出的请求先落私有正文快照并公开有界摘要；写入失败即不发请求。
                if not self._record_request_snapshot(thread_id, request, _round,
                                                    transform_facts=transform_facts,
                                                    steering_applied=steering_applied):
                    return "blocked"
                assistant, error, interrupted, assistant_item_id = self._stream_round(
                    thread_id, request, tool_batch_id)

                if interrupted:
                    return "interrupted"

                if error is not None:
                    recovery_blocked = False
                    if (self.last_stream_recoverable and self.recover_context is not None and
                            not overflow_retried and _round + 1 < max_model_requests):
                        reservation = recovery_budget.reserve_retry(self._cancel)
                        if reservation is not None:
                            if self.cancelled():
                                reservation.release()
                                return "interrupted"
                            generation_before = self._summary_generation(thread_id)
                            replacement = None
                            try:
                                replacement = self.recover_context(request)
                            except ContextCompactionFailed:
                                reservation.release()
                            except ModelRequestRejected as exc:
                                reservation.release()
                                return self._request_rejected(thread_id, exc)
                            if self.cancelled():
                                reservation.release()
                                return "interrupted"
                            advanced = False
                            if replacement is not None:
                                try:
                                    messages = self._history_messages(replacement, external_messages)
                                except Exception:
                                    reservation.release()
                                    raise
                                advanced = self._summary_generation(thread_id) != generation_before
                            if advanced and reservation.commit():
                                overflow_retried = True
                                loop_guard.reset()
                                recovered_request = replacement
                                continue
                            reservation.release()
                        else:
                            if self.cancelled():
                                return "interrupted"
                            recovery_blocked = True
                            error = f"{error}（共享模型恢复次数已用尽，未启动自动上下文恢复）"
                    self.append_agent(thread_id, f"模型调用失败：{error}", status="failed")
                    details = {"threadId": thread_id, "message": error,
                               "outputObserved": self.last_stream_output_observed}
                    if self.last_stream_error is not None:
                        details["errorInfo"] = self.last_stream_error.event_payload()
                        if self.last_stream_error.code is not None:
                            details.update(code=self.last_stream_error.code,
                                           recoveryAttempted=overflow_retried,
                                           recoveryBlocked=recovery_blocked)
                    self.notify(N_SESSION_ERROR, details)
                    return "error"

                if assistant is None:
                    break

                calls = assistant.tool_calls()
                # 持久化上限先于长度截断与续接处理：否则截断响应会逐条落库超限批次。
                if len(calls) > MAX_TOOL_BATCH_CALLS:
                    self.append_agent(thread_id, "模型工具调用数量超过单批次持久化上限；本批操作均未执行。",
                                      status="failed")
                    self.notify(N_SESSION_ERROR, {"threadId": thread_id,
                        "code": "TOOL_BATCH_LIMIT", "message": "模型工具调用数量超过单批次上限，本批操作均未执行。"})
                    return "error"
                continuation = None
                if calls and self.config.provider == "anthropic":
                    try:
                        continuation = anthropic_continuation(assistant, assistant_item_id)
                    except ValueError:
                        message = "Anthropic 工具续接签名超过内核保存预算；本响应中的工具未执行。"
                        self.append_agent(thread_id, message, status="failed")
                        self.notify(N_SESSION_ERROR, {
                            "threadId": thread_id,
                            "code": "PROVIDER_CONTINUATION_TOO_LARGE",
                            "message": message,
                        })
                        return "error"
                stop_signal, stop_calibrated = self._stop_recovery_signal(request, assistant)
                if assistant.stop_reason == "length":
                    code = "MODEL_OUTPUT_TRUNCATED"
                    recovery = "请检查请求并调整输出上限后，明确发起新回合；不会自动重试。"
                    skipped_ids = self._skip_calls(thread_id, calls, tool_batch_id, error={
                        "code": code,
                        "message": "模型输出达到长度上限，工具参数可能不完整，该工具未执行",
                        "recovery_action": recovery,
                    }, provider_continuation=continuation, assistant_item_id=assistant_item_id)
                    stop_recovery_blocked = ""
                    attempt_stop_recovery = (
                        stop_signal == "early_length" and stop_calibrated
                        and not overflow_retried and self.recover_context is not None
                        and _round + 1 < max_model_requests)
                    if attempt_stop_recovery or (stop_signal == "early_length" and overflow_retried):
                        self._omit_stop_attempt(thread_id, assistant_item_id=assistant_item_id,
                                                skipped_ids=skipped_ids, batch_id=tool_batch_id)
                    if attempt_stop_recovery:
                        status, replacement, attempted, blocked_reason = self._try_stop_recovery(
                            thread_id, request, recovery_budget, external_messages)
                        if status is not None:
                            return status
                        if attempted:
                            overflow_retried = True
                        if replacement is not None:
                            messages = self._history_messages(replacement, external_messages)
                            ensure_append_only_history(sent_history, tuple(messages), rebuilt=True)
                            sent_history = tuple(messages)
                            continue
                        stop_recovery_blocked = blocked_reason
                    elif stop_signal == "early_length" and overflow_retried:
                        stop_recovery_blocked = "exhausted"
                    message = "模型输出达到长度上限，本回合未正常完成；本次响应中的工具均未执行。\n\n恢复提示：" + recovery
                    if stop_recovery_blocked == "budget":
                        message += "（共享模型恢复次数已用尽，未启动自动上下文恢复）"
                    elif stop_recovery_blocked == "no_progress":
                        message += "（上下文恢复未推进请求，未重试）"
                    elif stop_recovery_blocked == "exhausted":
                        message += "（本回合已进行过一次自动上下文恢复，未再次重试）"
                    self.append_agent(thread_id, message, status="failed")
                    self.notify(N_SESSION_ERROR, {"threadId": thread_id, "code": code, "message": message})
                    return "error"
                if stop_signal == "silent_overflow" and (stop_calibrated or overflow_retried):
                    code = "CONTEXT_OVERFLOW"
                    recovery = "上下文恢复仅尝试一次；请减少输入或调整上下文预算后，明确发起新回合。"
                    skipped_ids = self._skip_calls(thread_id, calls, tool_batch_id, error={
                        "code": code,
                        "message": "模型响应已超出上下文窗口，工具参数可能不可靠，该工具未执行",
                        "recovery_action": recovery,
                    }, provider_continuation=continuation, assistant_item_id=assistant_item_id)
                    self._omit_stop_attempt(thread_id, assistant_item_id=assistant_item_id,
                                            skipped_ids=skipped_ids, batch_id=tool_batch_id)
                    stop_recovery_blocked = ""
                    attempt_stop_recovery = (
                        stop_calibrated and not overflow_retried
                        and self.recover_context is not None
                        and _round + 1 < max_model_requests)
                    if attempt_stop_recovery:
                        status, replacement, attempted, blocked_reason = self._try_stop_recovery(
                            thread_id, request, recovery_budget, external_messages)
                        if status is not None:
                            return status
                        if attempted:
                            overflow_retried = True
                        if replacement is not None:
                            messages = self._history_messages(replacement, external_messages)
                            ensure_append_only_history(sent_history, tuple(messages), rebuilt=True)
                            sent_history = tuple(messages)
                            continue
                        stop_recovery_blocked = blocked_reason
                    elif overflow_retried:
                        stop_recovery_blocked = "exhausted"
                    message = "模型响应已超出上下文窗口，本回合未正常完成；本次响应中的工具均未执行。"
                    if stop_recovery_blocked == "budget":
                        message += "（共享模型恢复次数已用尽，未启动自动上下文恢复）"
                    elif stop_recovery_blocked == "no_progress":
                        message += "（上下文恢复未推进请求，未重试）"
                    elif stop_recovery_blocked == "exhausted":
                        message += "（本回合已进行过一次自动上下文恢复，未再次重试）"
                    if not stop_recovery_blocked:
                        message += "\n\n恢复提示：" + recovery
                    self.append_agent(thread_id, message, status="failed")
                    self.notify(N_SESSION_ERROR, {"threadId": thread_id, "code": code, "message": message})
                    return "error"
                if not calls:
                    # Only deliver steering when another model request can consume it.
                    if self.stage_steering is not None and _round + 1 < max_model_requests:
                        pending_steering = self.stage_steering()
                        if pending_steering[0]:
                            loop_guard.reset()
                            messages.append(assistant)
                            continue
                    steering = (self.drain_steering() if self.drain_steering is not None
                                and self.stage_steering is None and _round + 1 < max_model_requests else [])
                    if steering:
                        loop_guard.reset()
                        messages.append(assistant)
                        messages.extend(steering)
                        continue
                    monologue = loop_guard.observe_monologue(assistant.text())
                    if loop_guard.blocked:
                        message = monologue or (
                            "循环守卫已阻断（空转独白）：本回合已暂停，不会自动继续、重试或执行后续工具；"
                            "请核对后明确发起新回合。")
                        self.append_agent(thread_id, message, status="failed")
                        self.notify(N_SESSION_ERROR, {
                            "threadId": thread_id, "code": "LOOP_GUARD_BLOCKED", "message": message})
                        return "blocked"
                    return "completed"

                request_fingerprint = (self.last_preparation[1].get("requestFingerprint")
                                       if self.last_preparation is not None else None)
                self.sessions.record_tool_batch(
                    thread_id, self.turn_id, tool_batch_id, [call.id for call in calls], "started",
                    assistant_item_id=assistant_item_id,
                    request_fingerprint=request_fingerprint if isinstance(request_fingerprint, str) else None)

                messages.append(assistant)
                results: list[_SettledToolCall] = []
                batch_id = tool_batch_id
                self._record_phase("tool_execution", _round + 1)
                # 正常返回（含空结果）表示并行路径已接管；只有 _ParallelUnavailable 才回退串行。
                parallel_handled = False
                if self._parallel_batch_enabled(calls):
                    if self.cancelled():
                        self._skip_calls(thread_id, calls, batch_id, provider_continuation=continuation,
                                         assistant_item_id=assistant_item_id)
                        return "interrupted"
                    try:
                        results = self._execute_parallel_batch(thread_id, calls, batch_id, continuation,
                                                               assistant_item_id)
                        parallel_handled = True
                    except _ParallelUnavailable:
                        # 首个独立工具桥不可用：尚无调用落库或启动，回到串行路径。
                        results = []
                    if parallel_handled:
                        if self._blocked is not None:
                            result = self._blocked
                            code = (result.error or {}).get("code", "UNKNOWN")
                            recovery = (result.error or {}).get("recovery_action") or "请核对操作结果，处理后再明确发起下一步；不要自动重试。"
                            self.append_agent(thread_id, f"操作已暂停（{code}）：{summarize_result(result)}\n\n恢复提示：{recovery}",
                                              status="failed")
                            return "blocked"
                        if self.cancelled():
                            self._record_completed_tool_batch(
                                thread_id, batch_id, [call.id for call in calls], results,
                                assistant_item_id=assistant_item_id,
                                request_fingerprint=request_fingerprint)
                            return "interrupted"
                if not parallel_handled:
                    for index, call in enumerate(calls):
                        if self.cancelled():
                            self._skip_calls(thread_id, calls[index:], batch_id,
                                             provider_continuation=continuation if index == 0 else None,
                                             assistant_item_id=assistant_item_id)
                            return "interrupted"
                        results.append(
                            self._execute_tool(thread_id, call.name, dict(call.arguments), call.id, batch_id,
                                               continuation if index == 0 else None, assistant_item_id)
                        )
                        if self._blocked is not None:
                            self._skip_calls(thread_id, calls[index + 1:], batch_id,
                                             assistant_item_id=assistant_item_id)
                            result = self._blocked
                            code = (result.error or {}).get("code", "UNKNOWN")
                            recovery = (result.error or {}).get("recovery_action") or "请核对操作结果，处理后再明确发起下一步；不要自动重试。"
                            self.append_agent(thread_id, f"操作已暂停（{code}）：{summarize_result(result)}\n\n恢复提示：{recovery}",
                                              status="failed")
                            return "blocked"
                        if self.cancelled():
                            if index + 1 < len(calls):
                                self._skip_calls(thread_id, calls[index + 1:], batch_id,
                                                 assistant_item_id=assistant_item_id)
                                return "interrupted"
                            self._record_completed_tool_batch(
                                thread_id, batch_id, [call.id for call in calls], results,
                                assistant_item_id=assistant_item_id,
                                request_fingerprint=request_fingerprint)
                            return "interrupted"
                self._record_completed_tool_batch(
                    thread_id, batch_id, [call.id for call in calls], results,
                    assistant_item_id=assistant_item_id,
                    request_fingerprint=request_fingerprint)
                messages.append(ToolResultsMessage(results=tuple(result.item for result in results)))
                loop_notices: list[str] = []
                loop_block_message: str | None = None
                for call, settled in zip(calls, results):
                    reminder = loop_guard.observe(
                        call.name, call.arguments, self._loop_policies.get(call.name, "count"),
                        failed=settled.execution_state == "failed")
                    if loop_guard.blocked:
                        loop_block_message = reminder or (
                            "循环守卫已阻断：检测到停滞循环。本回合已暂停，不会自动继续、重试或执行后续工具；"
                            "请核对后明确发起新回合。")
                        break
                    if reminder is not None:
                        loop_notices.append(reminder)
                if loop_guard.blocked:
                    message = loop_block_message or (
                        "循环守卫已阻断：检测到停滞循环。本回合已暂停，不会自动继续、重试或执行后续工具；"
                        "请核对后明确发起新回合。")
                    self.append_agent(thread_id, message, status="failed")
                    self.notify(N_SESSION_ERROR, {"threadId": thread_id,
                        "code": "LOOP_GUARD_BLOCKED", "message": message})
                    return "blocked"
                if _round + 1 < max_model_requests:
                    for notice in loop_notices:
                        messages.append(UserMessage(text=notice))

            message = (f"已达到模型调用上限（{max_model_requests} 次请求），本回合已暂停。"
                       "已执行的工具结果已保留；请核对后明确发起新回合，不会自动继续或重试。")
            self.append_agent(thread_id, message, status="failed")
            self.notify(N_SESSION_ERROR, {"threadId": thread_id, "code": "TURN_ROUND_LIMIT", "message": message,
                                         "maxModelRequests": max_model_requests,
                                         "modelRequestCount": max_model_requests})
            return "blocked"
        finally:
            # 回合结束就丢弃本轮所有待决定审批，避免它们被后续回合误认领。
            with self._approval_lock:
                self._pending_approvals.clear()
            self._cancel = None
            self.tool_bridge.cancel_event = None
            try:
                self.notify(N_THREAD_UPDATED, {"threadId": thread_id})
            finally:
                self._run_lock.release()

    def _context_failed(self, thread_id: str, error: ContextCompactionFailed) -> str:
        if self.cancelled():
            return "interrupted"
        message = self.safe_error(error)
        self.append_agent(thread_id, message, status="failed")
        self.notify(N_SESSION_ERROR, {"threadId": thread_id, "code": error.code, "message": message})
        return "blocked"

    def _request_rejected(self, thread_id: str, error: ModelRequestRejected) -> str:
        """Persist a terminal policy rejection without entering provider/recovery paths."""
        if self.cancelled():
            return "interrupted"
        message = self.safe_error(error)
        record_model_rejection(self.sessions, thread_id, error)
        self.append_agent(thread_id, f"模型请求已拒绝（{error.code}）：{message}", status="failed")
        self.notify(N_SESSION_ERROR, {
            **error.context,
            "threadId": thread_id,
            "code": error.code,
            "message": message,
            "outputObserved": False,
            "requestRejected": True,
        })
        return "error"

    def _record_preparation(self, thread_id: str, request: ModelRequest, budget: dict[str, Any],
                            *, fingerprint_stage: str = "final",
                            transform_facts: dict[str, Any] | None = None,
                            steering_applied: bool = False) -> None:
        """落 ``context_budget`` 条目并把最终请求与指纹记为 ``last_preparation``。

        ``fingerprint_stage`` 标记指纹口径：``final`` 表示已完成 transform / before_request /
        任务身份写入后重算的最终指纹（与 model_attempt / model_usage 一致）；``prepared``
        表示上下文预算超限、尚未进入变换前的口径（沿用旧行为，用于超限记录）。
        """
        snapshot = {**budget, "provider": self.config.provider, "turnId": self.turn_id,
                    "fingerprintStage": fingerprint_stage,
                    "requestFingerprint": request_fingerprint(self.config.provider, request)}
        if steering_applied:
            snapshot["steeringApplied"] = True
        self.sessions.append(thread_id, Entry(type="context_budget", payload=snapshot))
        self.last_preparation = (request, snapshot)

    def _system_prompt_digests(self, prompt: str) -> dict[str, Any]:
        """按注入回调给出系统提示各节字节数；只取实际出现在提示里的节。"""
        sections = self.system_prompt_sections() if self.system_prompt_sections is not None else None
        result: list[dict[str, Any]] = []
        if sections:
            for section in sections:
                text = section.get("text", "")
                if text and text in prompt:
                    result.append({"id": section.get("id", ""), "bytes": len(text.encode("utf-8"))})
        if not result:
            result = [{"id": "system", "bytes": len(prompt.encode("utf-8"))}]
        return {"bytes": len(prompt.encode("utf-8")), "sections": result}

    def _record_request_snapshot(self, thread_id: str, request: ModelRequest, request_index: int,
                                 *, transform_facts: dict[str, Any] | None = None,
                                 steering_applied: bool = False) -> bool:
        """持久化实际发出请求的快照：私有正文 + 公开有界摘要。

        返回 False 表示私有正文快照写入失败——按「未记录即不发送」处理：不落摘要、
        不发请求，由调用方转成固定 ``REQUEST_SNAPSHOT_FAILED``。未配置快照目录时
        不发请求也不写条目（保持无快照内核可用）。
        """
        facts = transform_facts or {}
        fingerprint = request_fingerprint(self.config.provider, request)
        if self.request_snapshot_store is None:
            return True
        try:
            body = request_body(request)
            snapshot_id = self.request_snapshot_store.write(body)
        except RequestSnapshotError as error:
            self.append_agent(thread_id, f"模型请求快照写入失败，本回合未发送请求：{self.safe_error(error)}",
                              status="failed")
            self.notify(N_SESSION_ERROR, {"threadId": thread_id, "code": error.code,
                                          "message": self.safe_error(error), "requestRejected": False})
            return False
        summary = build_public_summary(
            self.config.provider, request, fingerprint=fingerprint, thread_id=thread_id,
            turn_id=self.turn_id, request_index=request_index,
            dropped_units=tuple(facts.get("droppedUnits", ())),
            before_request_changed=bool(facts.get("beforeRequestChanged", False)),
            steering_applied=steering_applied,
            snapshot_id=snapshot_id, snapshot_bytes=len(body))
        summary["systemPrompt"] = self._system_prompt_digests(request.system)
        self.sessions.append(thread_id, Entry(type="model_request_snapshot", payload=summary))
        return True

    def _skip_calls(self, thread_id: str, calls: tuple[ToolCallBlock, ...], batch_id: str,
                    *, error: dict[str, Any] | None = None,
                    provider_continuation: dict[str, Any] | None = None,
                    assistant_item_id: str | None = None) -> list[str]:
        skipped: list[str] = []
        for index, call in enumerate(calls):
            # 被跳过的调用从未经过 `_prepare_tool`：模型参数里可能有孤立代理项
            # （JSON 转义 `\ud800`）或非有限浮点（`1e999` → inf），直接落库会让
            # `SessionStore.append` 抛异常，把 NOT_EXECUTED 结算变成通用回合失败。
            try:
                entry = self.start_tool_call(thread_id, call.name, wire_value(dict(call.arguments)),
                                             call.id,
                    batch_id=batch_id, provider_continuation=provider_continuation if index == 0 else None,
                    tool_batch_assistant_item_id=assistant_item_id, isolate_notifications=True)
                result = ToolResult(ok=False, command=call.name, error=error or {
                    "code": "NOT_EXECUTED", "message": "回合中断或平台暂停，该工具未执行"})
                self.finish_tool_call(thread_id, entry, call.name, result, call.id,
                                      execution_state="not_executed")
                skipped.append(entry.id)
            except ToolCompletionNotificationError as exc:
                # 通知失败时终态已落库；继续收尾后续调用，避免留下 running 条目。
                _LOG.warning("skipped tool completion notification failed (%s)", type(exc).__name__)
            except Exception:
                # 持久化等收尾失败保持失败关闭：登记围栏后中止批量收尾。
                if self.persistence_fence is not None:
                    self.persistence_fence(thread_id)
                raise
        return skipped


    def _record_completed_tool_batch(
        self, thread_id: str, batch_id: str, call_ids: list[str], results: list[_SettledToolCall],
        *, assistant_item_id: str | None, request_fingerprint: str | None,
    ) -> bool:
        """只有全部调用都已真实执行到终态时才写入 completed 供续接复用。"""
        if not _tool_batch_completed(results, len(call_ids)):
            return False
        self.sessions.record_tool_batch(
            thread_id, self.turn_id, batch_id, call_ids, "completed",
            assistant_item_id=assistant_item_id,
            request_fingerprint=request_fingerprint if isinstance(request_fingerprint, str) else None)
        return True

    def _stream_round(
        self, thread_id: str, request: ModelRequest, tool_batch_id: str
    ) -> tuple[AssistantMessage | None, str | None, bool, str | None]:
        """消费一轮事件流：文本增量实时发事件，返回 (最终消息, 错误说明, 是否被中断)。

        这里刻意不用 `for event in ...`：取消点必须落在**每次取事件之前**，所以手动推进迭代器，
        并在结束时关掉生成器。关掉这一下很关键——生成器里包着 HTTP 响应，中断时它会带着
        GeneratorExit 逐层退出，连接随之释放。
        """
        assert self.provider is not None
        entry: Entry | None = None
        chunks: list[str] = []
        thinking: list[str] = []
        text_blocks: dict[int, str] = {}
        thinking_blocks: dict[int, str] = {}
        output_budget = ResponseTextBudget()
        assistant: AssistantMessage | None = None
        terminal_message: AssistantMessage | None = None
        interrupted = False
        error: str | None = None
        self.last_stream_error = None
        self.last_stream_recoverable = False
        self.last_stream_output_observed = False
        output_observed = False
        explicit_error = False
        stream_error_reason = ""
        attempts: list[dict[str, Any]] = []
        current_attempt: dict[str, Any] | None = None
        pending_attempt: dict[str, Any] | None = None
        initial_attempt_started = False

        def start_initial_attempt() -> None:
            """在首次推进 provider 流前建档；提前取消时不伪造未发起的尝试。"""
            nonlocal current_attempt, initial_attempt_started
            if initial_attempt_started or current_attempt is not None or pending_attempt is not None:
                return
            initial_attempt_started = True
            current_attempt = {
                "attempt": 1, "started": time.monotonic(), "announced": 0.0,
                "delay": 0.0, "eventId": None, "outputObserved": False,
                "retryEndReason": None, "terminalError": "",
            }

        def ensure_entry() -> Entry:
            nonlocal entry
            if entry is None:
                entry = self.sessions.append(thread_id, Entry(type="item",
                    parent_id=self.sessions.last_entry_id(thread_id),
                    payload={"kind": "agentMessage", "text": "", "status": "running", "turnId": self.turn_id}))
                self.notify(N_ITEM_STARTED, {"threadId": thread_id, "itemId": entry.id, "kind": "agentMessage"})
            return entry

        #: 已发 retryStarted、尚未发 retryEnded 的尝试序号；本轮返回前必须收尾，保证成对且早于回合终态。
        retry_pending: int | None = None
        retry_pending_error = ""

        def notify_event(method: str, payload: dict[str, Any]) -> str | None:
            event = self.notify(method, payload)
            if isinstance(event, Mapping):
                params = event.get("params")
                if isinstance(params, Mapping):
                    event_id = params.get("eventId")
                    if isinstance(event_id, str) and 0 < len(event_id) <= 128:
                        return wire_text(event_id)
            return None

        def attempt_error_text(message: object) -> str:
            if not message:
                return ""
            return wire_text(self.safe_error(message))[:MODEL_ATTEMPT_ERROR_CHARS]

        def elapsed_ms(started: float) -> int:
            elapsed = max(0.0, time.monotonic() - started)
            return min(2**53 - 1, int(round(elapsed * 1000)))

        def record_retry(state: dict[str, Any] | None, message: object,
                         event_id: str | None) -> None:
            if state is None:
                return
            attempts.append({
                "attempt": state["attempt"],
                "result": "retry",
                "stopReason": None,
                "outputObserved": bool(state["outputObserved"]),
                "durationMs": elapsed_ms(state["started"]),
                "eventId": event_id,
                "errorMessage": attempt_error_text(message),
            })
            if len(attempts) > MAX_MODEL_ATTEMPT_RECORDS:
                del attempts[0]

        def announce_retry(event: Any, event_id: str | None, received_at: float) -> None:
            nonlocal current_attempt, pending_attempt
            failed = current_attempt if current_attempt is not None else pending_attempt
            record_retry(failed, event.error or "模型请求失败", event_id)
            current_attempt = None
            pending_attempt = None
            failed_number = failed["attempt"] if failed is not None else 0
            attempt_number = failed_number + 1
            if type(event.attempt) is int and failed_number < event.attempt <= 1000:
                attempt_number = event.attempt
            delay_ms = event.delay_ms if type(event.delay_ms) is int else 0
            delay_ms = max(0, min(delay_ms, 3_600_000))
            pending_attempt = {
                "attempt": attempt_number,
                "providerAttempt": event.attempt,
                "announced": received_at,
                "started": received_at,
                "delay": delay_ms / 1000.0,
                "eventId": event_id,
                "outputObserved": False,
                "retryEndReason": None,
                "terminalError": "",
            }

        def promote_pending(now: float | None = None) -> None:
            nonlocal current_attempt, pending_attempt
            if pending_attempt is None:
                return
            moment = time.monotonic() if now is None else now
            pending_attempt["started"] = min(moment, pending_attempt["announced"] + pending_attempt["delay"])
            current_attempt = pending_attempt
            pending_attempt = None

        def confirm_retry_end(event: Any, event_id: str | None) -> None:
            nonlocal current_attempt, pending_attempt
            pending = pending_attempt
            if pending is None:
                return
            if type(event.attempt) is int and event.attempt not in {
                    pending["attempt"], pending.get("providerAttempt")}:
                return
            now = time.monotonic()
            if retry_aborted_before_attempt(event):
                # 退避中取消：即将发起的那一次并未发出，不为它生成尝试记录。
                pending_attempt = None
                return
            pending["started"] = min(now, pending["announced"] + pending["delay"])
            if event_id is not None:
                pending["eventId"] = event_id
            pending["retryEndReason"] = event.reason or "error"
            pending["terminalError"] = event.error or ""
            current_attempt = pending
            pending_attempt = None

        def end_retry(attempt: int, reason: str, final_error: str = "") -> str | None:
            nonlocal retry_pending, retry_pending_error
            if retry_pending is None:
                return  # 没有可见的 retryStarted 就不发孤立的 retryEnded
            retry_pending = None
            retry_pending_error = ""
            payload = {"threadId": thread_id, "turnId": self.turn_id, "attempt": attempt,
                       "success": reason == "success"}
            if reason != "success":
                payload["reason"] = "aborted" if reason == "aborted" else "error"
                payload["finalError"] = (self.safe_error(final_error) if final_error else "") or (
                    "请求已取消" if reason == "aborted" else "模型请求失败")
            return notify_event(N_MODEL_RETRY_ENDED, payload)

        stream = None
        try:
            if self.cancelled():
                interrupted = True
            else:
                # 建立 provider 流本身也可能同步失败；它已经进入本轮模型调用，
                # 必须走与首个 next() 异常相同的 attempt/error 收尾。
                start_initial_attempt()
                stream = self.provider.stream(request)
            while stream is not None:
                if self.cancelled():
                    interrupted = True
                    break
                start_initial_attempt()

                try:
                    event = next(stream)
                except StopIteration:
                    break

                received_at = time.monotonic()
                if self.cancelled():
                    interrupted = True
                    if event.type == "retry_start":
                        announce_retry(event, None, received_at)
                        pending_attempt = None
                    elif event.type == "retry_end":
                        # 退避中停止时 provider 给出的就是这条收尾，照实转出再停。
                        retry_event_id = end_retry(event.attempt, event.reason, event.error)
                        confirm_retry_end(event, retry_event_id)
                    else:
                        # 已收到重试后的真实事件，说明下一次尝试已经发起。
                        promote_pending(received_at)
                    break

                if event.type == "retry_start":
                    # 全局重试事件仍是观测源；会话条目是带事件关联 ID 的有界审计投影。
                    retry_pending = event.attempt
                    retry_pending_error = event.error
                    retry_event_id = notify_event(N_MODEL_RETRY_STARTED, {
                        "threadId": thread_id, "turnId": self.turn_id, "attempt": event.attempt,
                        "maxAttempts": event.max_attempts, "delayMs": event.delay_ms,
                        "errorMessage": self.safe_error(event.error) if event.error else ""})
                    announce_retry(event, retry_event_id, received_at)
                    continue
                if event.type == "retry_end":
                    retry_event_id = end_retry(event.attempt, event.reason, event.error)
                    confirm_retry_end(event, retry_event_id)
                    continue

                if pending_attempt is not None:
                    promote_pending(received_at)

                if event.type.startswith(("text_", "thinking_", "toolcall_")):
                    output_observed = True
                    if current_attempt is not None:
                        current_attempt["outputObserved"] = True

                if event.type in ("thinking_start", "thinking_delta", "thinking_end"):
                    if event.delta:
                        try:
                            output_budget.account(("thinking", event.content_index), event.delta)
                        except OutputBudgetExceeded as exc:
                            error = str(exc)
                            explicit_error = True
                            break
                        thinking.append(event.delta)
                        thinking_blocks[event.content_index] = (
                            thinking_blocks.get(event.content_index, "") + event.delta
                        )
                        for delta in utf8_chunks(event.delta):
                            self.notify(N_AGENT_THINKING_DELTA, {
                                "threadId": thread_id, "itemId": ensure_entry().id, "delta": delta,
                            })
                    if event.type == "thinking_end":
                        try:
                            output_budget.reconcile(("thinking", event.content_index), event.text)
                        except OutputBudgetExceeded as exc:
                            error = str(exc)
                            explicit_error = True
                            break
                        previous = thinking_blocks.get(event.content_index, "")
                        thinking_blocks[event.content_index] = event.text
                        if not previous:
                            thinking.append(event.text)
                            for delta in utf8_chunks(event.text):
                                self.notify(N_AGENT_THINKING_DELTA, {
                                    "threadId": thread_id, "itemId": ensure_entry().id, "delta": delta,
                                })
                    continue
                if event.type == "text_delta":
                    try:
                        output_budget.account(("text", event.content_index), event.delta)
                    except OutputBudgetExceeded as exc:
                        error = str(exc)
                        explicit_error = True
                        break
                    chunks.append(event.delta)
                    text_blocks[event.content_index] = text_blocks.get(event.content_index, "") + event.delta
                    for delta in utf8_chunks(event.delta):
                        self.notify(N_AGENT_MESSAGE_DELTA, {
                            "threadId": thread_id, "itemId": ensure_entry().id, "delta": delta,
                        })
                elif event.type == "text_end":
                    try:
                        output_budget.reconcile(("text", event.content_index), event.text)
                    except OutputBudgetExceeded as exc:
                        error = str(exc)
                        explicit_error = True
                        break
                    previous = text_blocks.get(event.content_index, "")
                    text_blocks[event.content_index] = event.text
                    if not previous:
                        chunks.append(event.text)
                        for delta in utf8_chunks(event.text):
                            self.notify(N_AGENT_MESSAGE_DELTA, {
                                "threadId": thread_id, "itemId": ensure_entry().id, "delta": delta,
                            })
                elif event.type == "done":
                    candidate = event.message
                    tool_use_claimed = (
                        event.reason == "tool_use"
                        or (candidate is not None and candidate.stop_reason == "tool_use")
                    )
                    if tool_use_claimed and (
                            candidate is None
                            or not any(isinstance(block, ToolCallBlock) for block in candidate.blocks)):
                        error = "模型返回工具调用停止原因，但响应中没有工具调用；本回合未执行任何工具。"
                        explicit_error = True
                        break
                    try:
                        if candidate is not None:
                            final_parts = [
                                block.text if isinstance(block, TextBlock) else block.thinking
                                for block in candidate.blocks
                                if isinstance(block, (TextBlock, ThinkingBlock))
                            ]
                            if not any(isinstance(block, TextBlock) for block in candidate.blocks):
                                final_parts.extend(text_blocks.values())
                            if not any(isinstance(block, ThinkingBlock) for block in candidate.blocks):
                                final_parts.extend(thinking_blocks.values())
                            output_budget.reconcile_response(final_parts)
                    except OutputBudgetExceeded as exc:
                        error = str(exc)
                        explicit_error = True
                        break
                    assistant = _wire_tool_names(candidate)
                    assistant = _wire_tool_arguments(assistant)
                    output_observed = output_observed or bool(assistant and assistant.blocks)
                    if current_attempt is not None:
                        current_attempt["outputObserved"] = (
                            current_attempt["outputObserved"] or bool(assistant and assistant.blocks))
                    if assistant is not None:
                        chunks = ([assistant.text()]
                                  if any(isinstance(block, TextBlock) for block in assistant.blocks)
                                  else [text_blocks[index] for index in sorted(text_blocks)])
                        thinking = ([block.thinking for block in assistant.blocks if isinstance(block, ThinkingBlock)]
                                    if any(isinstance(block, ThinkingBlock) for block in assistant.blocks)
                                    else [thinking_blocks[index] for index in sorted(thinking_blocks)])
                        if any(chunks) or any(thinking):
                            ensure_entry()
                    break
                elif event.type == "error":
                    explicit_error = True
                    stream_error_reason = event.reason or ""
                    error = self.safe_error(event.error or "未知错误")
                    if isinstance(event.message, AssistantMessage):
                        terminal_message = AssistantMessage(
                            blocks=(), stop_reason="error", usage=event.message.usage)
                    info = getattr(event, "error_info", None)
                    if isinstance(info, ModelErrorInfo) and info.provider == self.config.provider:
                        self.last_stream_error = info
                        diagnostic = transport_diagnostic(info)
                        if diagnostic is not None:
                            error = f"{error}（传输诊断：{diagnostic}）"
                    break
        except Exception as exc:
            if self.cancelled():
                interrupted = True
            else:
                if current_attempt is None and pending_attempt is not None:
                    promote_pending()
                error = self.safe_error(exc)
                explicit_error = True
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as exc:
                    if not self.cancelled():
                        error = self.safe_error(exc)
                        explicit_error = True
                        self.last_stream_error = None

        if retry_pending is not None:
            # provider 没来得及给出 retry_end（提前停止、关闭或异常）：在本轮返回、回合终态之前补发恰好一次。
            stopped = interrupted or self.cancelled()
            try:
                completed_event_id = end_retry(
                    retry_pending, "aborted" if stopped else "error",
                    "" if stopped else retry_failure_message(
                        retry_pending, retry_pending_error, error or ""))
                if current_attempt is not None and completed_event_id is not None:
                    current_attempt["eventId"] = completed_event_id
            except Exception:  # noqa: BLE001 - 仅观测通知，不能改变回合结果
                pass

        interrupted = interrupted or self.cancelled() or (assistant is not None and assistant.stop_reason == "aborted")
        retry_terminal_error = (current_attempt is not None
                                and current_attempt.get("retryEndReason") not in (None, "success"))
        missing_done = (not interrupted and error is None and assistant is None
                        and not retry_terminal_error)
        if not interrupted and error is None and assistant is None:
            if retry_terminal_error:
                error = ("请求已取消" if current_attempt.get("retryEndReason") == "aborted"
                         else current_attempt.get("terminalError") or "模型请求失败")
            else:
                error = "模型流未返回完成事件，请重试"
        if assistant is not None and assistant.stop_reason == "error" and error is None:
            error = "模型返回失败状态"
        self.last_stream_recoverable = bool(
            not interrupted and error is not None and not output_observed and assistant is None and
            self.last_stream_error is not None and self.last_stream_error.code == "CONTEXT_OVERFLOW")
        self.last_stream_output_observed = output_observed
        if pending_attempt is not None:
            # 没有证据表明它已发起：退避中取消或流提前结束时不为未确认的下一尝试造记录。
            pending_attempt = None
        usage_source = assistant or terminal_message
        if current_attempt is not None:
            if interrupted:
                attempt_result = "aborted"
            elif assistant is not None:
                if assistant.stop_reason == "length":
                    attempt_result = "incomplete"
                elif assistant.stop_reason == "error" or explicit_error or error is not None:
                    attempt_result = "error"
                else:
                    attempt_result = "success"
            elif missing_done:
                attempt_result = "incomplete"
            elif stream_error_reason == "aborted":
                attempt_result = "aborted"
            elif current_attempt.get("retryEndReason") == "aborted" and not explicit_error:
                attempt_result = "aborted"
            else:
                attempt_result = "error"
            attempt_message = error
            if attempt_message is None:
                if attempt_result == "aborted":
                    attempt_message = "请求已取消"
                elif current_attempt.get("retryEndReason") == "error":
                    attempt_message = current_attempt.get("terminalError") or "模型请求失败"
            stop_reason = (assistant.stop_reason
                           if assistant is not None and assistant.stop_reason in
                           {"stop", "length", "tool_use", "error", "aborted"} else None)
            if stop_reason is None and terminal_message is not None:
                stop_reason = terminal_message.stop_reason
            attempts.append({
                "attempt": current_attempt["attempt"],
                "result": attempt_result,
                "stopReason": stop_reason,
                "outputObserved": bool(
                    current_attempt["outputObserved"] or (assistant is not None and bool(assistant.blocks))),
                "durationMs": elapsed_ms(current_attempt["started"]),
                "eventId": current_attempt.get("eventId"),
                "errorMessage": attempt_error_text(attempt_message),
                "assistantItemId": entry.id if entry is not None else None,
                "usage": (asdict(usage_source.usage)
                          if usage_source is not None and usage_source.usage is not None else None),
            })
            if len(attempts) > MAX_MODEL_ATTEMPT_RECORDS:
                del attempts[0]
        if attempts:
            request_fp = request_fingerprint(self.config.provider, request)
            provider_text = wire_text(self.config.provider)[:64]
            model_text = wire_text(request.model)[:200]
            turn_id_text = wire_text(self.turn_id) if isinstance(self.turn_id, str) else None
            for attempt in attempts:
                attempt_payload: dict[str, Any] = {
                    "turnId": turn_id_text,
                    "requestFingerprint": request_fp,
                    "attempt": attempt["attempt"],
                    "provider": provider_text,
                    "model": model_text,
                    "result": attempt["result"],
                    "stopReason": attempt["stopReason"],
                    "outputObserved": bool(attempt["outputObserved"]),
                    "durationMs": attempt["durationMs"],
                    "assistantItemId": attempt.get("assistantItemId"),
                    "eventId": attempt.get("eventId"),
                }
                if attempt.get("errorMessage"):
                    attempt_payload["errorMessage"] = attempt["errorMessage"]
                if attempt.get("usage") is not None:
                    attempt_payload["usage"] = attempt["usage"]
                self.sessions.append(thread_id, Entry(type="model_attempt", payload=attempt_payload))
        if error is not None:
            self.sessions.append(thread_id, Entry(type="model_error", payload={
                "turnId": self.turn_id, "model": request.model, "provider": self.config.provider,
                "message": error, "errorInfo": asdict(self.last_stream_error) if self.last_stream_error else None,
                "outputObserved": output_observed, "contextRecoveryEligible": self.last_stream_recoverable}))
        if usage_source is not None:
            usage_entry = {
                "turnId": self.turn_id, "model": request.model, "provider": self.config.provider,
                "stopReason": assistant.stop_reason if assistant is not None else "error",
                "usage": asdict(usage_source.usage) if usage_source.usage is not None else None,
                "eligible": (assistant is not None and not interrupted and error is None
                             and assistant.stop_reason not in {"aborted", "error"}
                             and usage_source.usage is not None)}
            if self.last_preparation is not None:
                fingerprint = self.last_preparation[1].get("requestFingerprint")
                if isinstance(fingerprint, str):
                    usage_entry["requestFingerprint"] = fingerprint
                    usage_entry["messageCount"] = len(request.messages)
            self.sessions.append(thread_id, Entry(type="model_usage", payload=usage_entry))
        if entry is not None:
            if assistant is None:
                chunks = ["".join(text_blocks[index] for index in sorted(text_blocks))]
                thinking = ["".join(thinking_blocks[index] for index in sorted(thinking_blocks))]
            text = "".join(chunks)
            truncated = assistant is not None and assistant.stop_reason == "length"
            if (not truncated and assistant is not None and not interrupted and error is None
                    and assistant.stop_reason == "stop" and assistant.usage is not None):
                stop_signal, stop_calibrated = self._stop_recovery_signal(request, assistant)
                if stop_signal == "silent_overflow" and (stop_calibrated or self._stop_recovery_used):
                    truncated = True
            payload = {"kind": "agentMessage", "text": text, "thinking": "".join(thinking),
                       "revises": entry.id, "status": "failed" if interrupted or error or truncated else "completed",
                       "turnId": self.turn_id}
            if assistant is not None and assistant.tool_calls():
                payload["toolBatchId"] = tool_batch_id
            self.sessions.append(thread_id, Entry(type="item",
                parent_id=self.sessions.last_entry_id(thread_id), payload=payload))
            self.notify(N_ITEM_COMPLETED, {"threadId": thread_id, "itemId": entry.id, **payload})

        return assistant, error, interrupted, entry.id if entry is not None else None


SUMMARY_TAIL_CHARS = 1024
"""摘要超限时留给尾部的字符预算。

失败结果里最该看的是末尾的 ``recovery=``，成功结果的 ``total`` 与分页信息
也可能挂在数据尾部；只留头部会把它们一起切掉。头部拿剩余预算，尾部固定 1024。
"""


_OMITTED_MARKER = "\n…[省略 {} 字符]…\n"
"""中段裁剪标记：两侧换行让它不会和半截 JSON 粘成一行。"""


def _clip_middle(text: str, limit: int, tail: int = SUMMARY_TAIL_CHARS) -> str:
    """超限时保留头尾、中间用省略标记，而不是只截头部。

    预算足够时尾部拿固定 ``tail``；预算不够时按一半分，而不是退回
    只截头部——错误原因往往在尾部，丢掉它比丢掉开头代价更大。
    返回长度不超过 ``limit``。
    """
    # 负或零预算不能落到切片语法：上游传错时宁可返回空串也不读到负索引。
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    # 标记里的字符数会随预算变化；先按整个文本长度估算最长的十进制位数。
    reserve = len(_OMITTED_MARKER.format(len(text)))
    # 预算不够同时放标记与尾部时：尾部降到一半，仍保留最后那段。
    remaining = limit - reserve
    if remaining <= 0:
        return text[:limit]
    actual_tail = max(0, min(tail, remaining // 2))
    head_budget = remaining - actual_tail
    omitted = len(text) - head_budget - actual_tail
    suffix = text[-actual_tail:] if actual_tail > 0 else ""
    return text[:head_budget] + _OMITTED_MARKER.format(omitted) + suffix


def summarize_result(result: ToolResult, limit: int = 4000) -> str:
    """把工具结果压成一段可回填给模型、也可落库的文本。"""
    if result.ok:
        try:
            body = json.dumps(result.data, ensure_ascii=False)
        except TypeError:
            body = str(result.data)
        # Put page metadata before the potentially long data preview. A truncated
        # page must not look like the whole result set or hide an unknown total.
        page = "" if result.pagination is None else " pagination=" + json.dumps(result.pagination, ensure_ascii=False)
        return _clip_middle(f"ok=true command={result.command}{page} data={body}", limit)
    code = (result.error or {}).get("code", "UNKNOWN")
    message = (result.error or {}).get("message", "")
    recovery = (result.error or {}).get("recovery_action") or ""
    # 先脱敏再裁剪：裁剪标记里的字符数必须与最终文本一致，反过来会让计数失真。
    return _clip_middle(redact_secrets(
        f"ok=false command={result.command} code={code} message={message} recovery={recovery}"), limit)


def tool_source(thread_id: str, entry: Entry, name: str) -> dict:
    return {"ref": f"tool:{thread_id}:{entry.id}", "tool": name, "queriedAt": entry.timestamp}


def model_result(result: ToolResult, *, source: dict | None = None, item_id: str | None = None,
                 max_bytes: int = DEFAULT_MODEL_TOOL_RESULT_BYTES,
                 execution_state: str | None = None,
                 disposition: dict[str, str] | None = None) -> str:
    """Bound model-visible tool output while preserving the canonical result in session history."""
    payload = {"ok": result.ok, "command": result.command, "data": result.data,
               "pagination": result.pagination, "error": result.error, "hints": result.hints}
    return model_result_content(payload, item_id, source=source, max_bytes=max_bytes,
                                preview=summarize_result(result),
                                execution_state=execution_state, disposition=disposition)
