#!/usr/bin/env python3
"""核对回合启动与续接入口：turn/start、turn/continue。

`turn/start` 先校验线程 / 正文 / 客户端请求编号，再在准入锁内检查归档、摘要与持久化
围栏；成功启动返回 `turnId` 与 `clientUserMessageId`，同一请求编号重试返回 `deduplicated`
与同一回合，不同输入报 `CLIENT_REQUEST_CONFLICT`。`turn/continue` 严格限定三项参数，
校验来源回合与续接编号格式，已完成回合以 `CONTINUATION_NOT_INTERRUPTED` 与原因拒绝。
这里在临时工作区与状态目录中真实构造 `ApplicationService`，验证拒绝分支、回合落库与
幂等投影，并用受控 provider 与事件闸门核对旧回合终态发布、直接请求等待与异常路径收尾；
静态部分锁定两个 handler 及终态屏障的准入与释放顺序。
"""

from __future__ import annotations

import ast
from collections import deque
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import sys
import threading
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import AssistantMessage, StreamEvent, TextBlock  # noqa: E402
from boss_harness.rpc import JsonRpcServer, RpcError  # noqa: E402

MODULE = "harness/src/boss_harness/application.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
GATE_SECONDS = 5.0
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
TURN_START = (
    '        params = params or {}',
    '        if queue_item is None:',
    '            thread_id, text = _text(params, "threadId"), _text(params, "input")',
    '            client_id = params.get("clientUserMessageId")',
    '                raise ValueError("clientUserMessageId 格式无效")',
    "        with self._follow_up_admission_lock:",
    "            while True:",
    "                if queue_item is None:",
    "                    self._wait_for_turn_finalizer(thread_id)",
    "                with self.runtimes.lock:",
    "                    if queue_item is None and thread_id in self._turn_finalizers:",
    "                    if queue_item is None and (",
    '                        if thread.get("archived"):',
    '                            raise ValueError("请先恢复归档会话")',
    '                        if thread_id in self.runtimes.active:',
    '                            raise RpcError(-32004, "该会话已有回合运行",',
    '                                           {"turnId": self.runtimes.active[thread_id]["turnId"]})',
    '                        if thread_id in self._compaction_by_thread:',
    '                            raise RpcError(-32004, "该会话正在生成摘要，请等待完成或先取消摘要")',
    '                        if thread_id in self._tool_persistence_fences:',
    '                            raise RpcError(-32004, "该会话的工具结果尚未完成持久化核对，请重启内核后重新读取状态",',
    '                                           {"code": "THREAD_REQUIRES_REVIEW"})',
    '                        identity = resolve_request(self.sessions, thread_id, client_id, text)',
    '                        if identity.turn is None and identity.queue is None:',
    '                            raise RpcError(-32005, "已有更早排队的后续回合等待并发槽位",',
    '                                           {"code": "TURN_ADMISSION_WAITING", "limit": self.runtimes.capacity})',
    "                try:",
    "                        return self._on_turn_start(params, queue_item=queue_item, state=state)",
    "                except _TurnFinalizing:",
    "                    if queue_item is not None:",
    "                        raise",
)
TURN_CONTINUE = (
    '        if set(params) != {"threadId", "sourceTurnId", "continuationId"}:',
    '            raise ValueError("turn/continue 参数无效")',
    '        thread_id = _text(params, "threadId")',
    '        source_turn_id = _text(params, "sourceTurnId", maximum=128)',
    '        continuation_id = _text(params, "continuationId", maximum=128)',
    '        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", source_turn_id) is None:',
    '            raise ValueError("sourceTurnId 格式无效")',
    '        if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", continuation_id) is None:',
    '            raise ValueError("continuationId 格式无效")',
    "        try:",
    "            with self._follow_up_admission_lock:",
    "                self._wait_for_turn_finalizer(thread_id)",
    "                with self.runtimes.lock:",
    "                    with self.queue.lock, self.sessions._lock:",
    "                        self.sessions.require_thread(thread_id)",
    "                        if self.sessions.path_for(thread_id).stat().st_size > MAX_CONTINUATION_HISTORY_BYTES:",
    '                            raise RpcError(-32004, "会话历史超过续接读取上限。",',
    "                        self.queue.settle_pauses(thread_id, maximum_session_bytes=MAX_CONTINUATION_HISTORY_BYTES)",
    "                    entries = self.sessions.read_entries_snapshot(thread_id)",
    "                    turns = self.sessions._turns(entries, thread_id)",
    '                    raise RpcError(-32004, "续接编号与来源回合不一致。",',
    '                                   {"code": "CONTINUATION_ID_CONFLICT"})',
    "                    plan = self._turn_continuation_plan(thread_id, source_turn_id)",
    '                    if not plan["eligible"]:',
    '                        raise RpcError(-32004, plan.get("reason", "中断回合当前不能续接。"),',
    '                                       {"code": plan.get("reasonCode", "CONTINUATION_REJECTED"),',
    "                    self.runtimes.check_admission(thread_id, interactive=True)",
    "                    runner = self._runner_for(config)",
    "                        self.events.emit(\"turn/started\"",
    "                        worker.start()",
    "                    except Exception:",
    "                        self._settle_unstarted_turn_locked(job)",
    "        except Exception:",
    '                if job is not None and job.get("_start_failed"):',
    "                    self._notify_start_failure(job)",
    "                            self._finish_failed_start(job)",
    '        return {"turnId": job["turnId"], "continuedFromTurnId": source_turn_id,',
    '                "continuationId": continuation_id}',
)
FINALIZER_WAIT = (
    "        while True:",
    "            with self.runtimes.lock:",
    "                if self.runtimes.closed:",
    '                    raise RpcError(-32003, "内核正在关闭", {"code": "KERNEL_SHUTTING_DOWN"})',
    "                if thread_id not in self._turn_finalizers:",
    "                    return",
    "            self._turn_admission_condition.wait()",
)
TERMINAL_ORDER = (
    "                    self._turn_finalizers[thread_id] = job",
    "                    self.runtimes.release(job)",
    '            for method in ("turn/completed", "thread/updated"):',
    '                    self.events.emit(method, {"threadId": thread_id, "turnId": job["turnId"], "status": status})',
)
FINALIZER_RELEASE = (
    "def _finish_turn_finalizer(self, job: dict, status: str | None) -> None:",
    "        with self._follow_up_admission_lock:",
    '            if status != "completed":',
    "                    self.queue.pause(thread_id, reason=PAUSE_REASON_TURN_NOT_COMPLETED)",
    "                if self._turn_finalizers.get(thread_id) is job:",
    "                    self._turn_finalizers.pop(thread_id, None)",
    '                if status == "completed":',
    "                    self._start_follow_up(thread_id)",
    "                    self._drain_capacity_waiters_locked()",
    "                self._turn_admission_condition.notify_all()",
)
FAILED_START_RELEASE = (
    "        with self._follow_up_admission_lock:",
    "            with self.runtimes.lock:",
    "                if self._turn_finalizers.get(thread_id) is job:",
    "                    self._turn_finalizers.pop(thread_id, None)",
    "                self._drain_capacity_waiters_locked()",
    "                self._turn_admission_condition.notify_all()",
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
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationService":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"application.py 缺少 ApplicationService.{name}")


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    checked = 0
    for name, fragments in (("on_turn_start", TURN_START), ("on_turn_continue", TURN_CONTINUE),
                            ("_wait_for_turn_finalizer", FINALIZER_WAIT),
                            ("_execute_turn", TERMINAL_ORDER),
                            ("_finish_turn_finalizer", FINALIZER_RELEASE),
                            ("_finish_failed_start", FAILED_START_RELEASE)):
        body = _method(tree, source, name)
        position = -1
        for fragment in fragments:
            found = body.find(fragment, position + 1)
            if found < 0:
                raise ValueError(f"ApplicationService.{name} 的顺序缺少：{fragment}")
            position = found
            checked += 1
    return checked


@contextmanager
def _clean_environment(overrides: dict[str, str] | None = None):
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        if overrides:
            os.environ.update(overrides)
        yield


class _Workspace:
    def __init__(self, directory: str) -> None:
        self.root = Path(directory)
        self.state = self.root / "state"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.server: JsonRpcServer | None = None

    def service(self, *, config: ModelConfig | None = None, provider_factory=None,
                **kwargs) -> ApplicationService:
        server = JsonRpcServer()
        server._out = io.StringIO()
        service = ApplicationService(server, self.state,
                                     config or ModelConfig(provider="none", model="none"),
                                     None, workspace=self.workspace,
                                     provider_factory=provider_factory, **kwargs)
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        self.server = server
        return service

    def take(self) -> list[dict]:
        assert self.server is not None
        lines = self.server._out.getvalue().splitlines()
        self.server._out = io.StringIO()
        return [json.loads(line) for line in lines if line.strip()]


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"回合启动行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(f"回合启动行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"回合启动行为变化 {label}：期望 ValueError，实际未抛出")


def _expect_rpc(call, code: int, message: str, data, label: str) -> int:
    try:
        call()
    except RpcError as error:
        if (error.code, str(error), error.data) != (code, message, data):
            raise ValueError(f"回合启动行为变化 {label}：期望 ({code}, {message!r}, {data!r})，"
                             f"实际 ({error.code}, {str(error)!r}, {error.data!r})") from None
        return 1
    raise ValueError(f"回合启动行为变化 {label}：期望 RpcError，实际未抛出")


def _wait_completed(service: ApplicationService, thread_id: str) -> dict:
    read = service.on_thread_read({"threadId": thread_id})
    for _ in range(100):
        read = service.on_thread_read({"threadId": thread_id})
        turns = read["turns"]
        if read["activeTurnId"] is None and turns and turns[-1].get("status") == "completed":
            return read
        time.sleep(0.05)
    return read


class _ProbeProvider:
    id = "probe"

    def __init__(self, gate: threading.Event | None = None, outcome: str = "completed") -> None:
        self.gate = gate if gate is not None else threading.Event()
        if gate is None:
            self.gate.set()
        self.outcome = outcome
        self.entered = threading.Event()
        self.aborted = threading.Event()

    def request_abort(self) -> None:
        self.aborted.set()
        self.gate.set()

    def stream(self, request):
        self.entered.set()
        self.gate.wait(GATE_SECONDS)
        if self.aborted.is_set():
            return
        if self.outcome == "error":
            yield StreamEvent(type="error", error="probe offline")
            return
        yield StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text="probe reply"),), stop_reason="stop"))


class _ProviderFactory:
    def __init__(self) -> None:
        self._pending: deque[_ProbeProvider] = deque()
        self.created: list[_ProbeProvider] = []
        self.calls = 0

    def add(self, *, gated: bool = False, outcome: str = "completed") -> _ProbeProvider:
        provider = _ProbeProvider(threading.Event() if gated else None, outcome)
        self._pending.append(provider)
        self.created.append(provider)
        return provider

    def __call__(self, config) -> _ProbeProvider:
        self.calls += 1
        if not self._pending:
            raise RuntimeError("探针缺少预留 provider 实例")
        return self._pending.popleft()


class _EventGate:
    def __init__(self, service: ApplicationService) -> None:
        self.service = service
        self.original = service.events.emit
        self.rules: dict[tuple[str, str | None], dict] = {}
        self.attempts: list[tuple[str, str | None]] = []
        service.events.emit = self.emit

    def watch(self, method: str, turn_id: str | None = None, *, block: bool = False,
              error: Exception | None = None) -> dict:
        rule = {"entered": threading.Event(), "release": threading.Event(), "error": error}
        if not block:
            rule["release"].set()
        self.rules[(method, turn_id)] = rule
        return rule

    def hold(self, method: str, turn_id: str | None = None) -> dict:
        return self.watch(method, turn_id, block=True)

    def fail(self, method: str, turn_id: str, error: Exception) -> dict:
        return self.watch(method, turn_id, error=error)

    def emit(self, method: str, params: dict | None = None, **kwargs):
        turn_id = params.get("turnId") if isinstance(params, dict) else None
        self.attempts.append((method, turn_id))
        rule = self.rules.get((method, turn_id)) or self.rules.get((method, None))
        if rule is not None:
            rule["entered"].set()
            rule["release"].wait(GATE_SECONDS)
            if rule["error"] is not None:
                raise rule["error"]
        return self.original(method, params, **kwargs)

    def release_all(self) -> None:
        for rule in self.rules.values():
            rule["release"].set()


def _await(event: threading.Event, label: str) -> int:
    if not event.wait(GATE_SECONDS):
        raise ValueError(f"回合启动行为变化 {label}：等待超时")
    return 1


def _wait_until(predicate, label: str) -> None:
    deadline = time.monotonic() + GATE_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    if not predicate():
        raise ValueError(f"回合启动行为变化 {label}：等待超时")


def _background(call) -> tuple[threading.Thread, dict]:
    result: dict = {}

    def run() -> None:
        try:
            result["value"] = call()
        except BaseException as error:
            result["error"] = error

    thread = threading.Thread(target=run, name="turn-order-probe", daemon=True)
    thread.start()
    return thread, result


def _expect_pending(thread: threading.Thread, result: dict, label: str) -> int:
    if not thread.is_alive() or result:
        raise ValueError(f"回合启动行为变化 {label}：期望仍被终态屏障阻塞，实际 {result!r}")
    return 1


def _watch_finalizer_wait(service: ApplicationService, thread_id: str) -> threading.Event:
    entered = threading.Event()
    original = service._wait_for_turn_finalizer

    def tracked(candidate: str) -> None:
        if candidate == thread_id:
            entered.set()
        original(candidate)

    service._wait_for_turn_finalizer = tracked
    return entered


def _lifecycle_events(service: ApplicationService, thread_id: str) -> list[tuple]:
    events = service.on_event_list({"threadId": thread_id, "limit": 1000})["events"]
    return [(event["method"], (event["params"] or {}).get("turnId"),
             (event["params"] or {}).get("status"))
            for event in events
            if event["method"] in {"session/error", "turn/started", "turn/completed", "thread/updated"}]


class _TerminalKernel:
    def __init__(self, directory: str) -> None:
        workspace = _Workspace(directory)
        self.factory = _ProviderFactory()
        self.service = workspace.service(config=ModelConfig(provider="openai", model="m1"),
                                         provider_factory=self.factory)
        self.events = _EventGate(self.service)
        self.threads: list[threading.Thread] = []

    def provider(self, *, gated: bool = False, outcome: str = "completed") -> _ProbeProvider:
        return self.factory.add(gated=gated, outcome=outcome)

    def background(self, call) -> tuple[threading.Thread, dict]:
        thread, result = _background(call)
        self.threads.append(thread)
        return thread, result

    def wait_idle(self, thread_id: str, label: str) -> None:
        _wait_until(lambda: (
            self.service.on_thread_read({"threadId": thread_id})["activeTurnId"] is None
            and thread_id not in self.service._turn_finalizers), label)

    def close(self) -> None:
        self.events.release_all()
        for provider in self.factory.created:
            provider.gate.set()
        try:
            self.service.close()
        finally:
            for thread in self.threads:
                thread.join(GATE_SECONDS)


def _start_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": "000000000000", "input": "x"}), "会话不存在", "启动未知线程")
            checked += _expect_error(lambda: service.on_turn_start({"threadId": thread_id, "input": ""}),
                                     "input 必须是非空字符串（最多 100000 字符）", "启动空正文")
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "clientUserMessageId": "bad id"}),
                "clientUserMessageId 格式无效", "启动请求编号格式")
            checked += _expect_rpc(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "provider": "anthropic"}),
                -32013, "provider 由会话模型选择决定，不能按回合切换",
                {"code": "MODEL_PROVIDER_MISMATCH", "provider": "none"}, "启动线路不匹配")
            checked += _expect_rpc(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "model": "other"}),
                -32013, "回合模型不属于会话模型线路",
                {"code": "MODEL_ROUTE_MISMATCH", "provider": "none", "model": "other",
                 "available": ["none"]}, "启动模型不匹配")
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "skillIds": ["missing"]}),
                "技能不存在或不可读取", "启动未知技能")
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "attachmentIds": ["missing"]}),
                "附件不属于该会话", "启动未知附件")
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "maxModelRequests": 0}),
                "maxModelRequests 必须是 1 到 6 的整数", "启动请求上限")
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "x", "autoCompaction": {"x": 1}}),
                "autoCompaction 必须是只包含 enabled、triggerPercent、keepRecentTokens 的对象",
                "启动压缩覆盖")
            workspace.take()
            first = service.on_turn_start({"threadId": thread_id, "input": "你好",
                                           "clientUserMessageId": "client-9"})
            checked += _expect_value(set(first), {"turnId", "clientUserMessageId"}, "启动返回键")
            checked += _expect_value((isinstance(first["turnId"], str) and len(first["turnId"]) > 0,
                                      first["clientUserMessageId"]), (True, "client-9"), "启动返回投影")
            read = _wait_completed(service, thread_id)
            checked += _expect_value([(turn["turnId"], turn["status"]) for turn in read["turns"]],
                                     [(first["turnId"], "completed")], "启动回合落库")
            events = workspace.take()
            checked += _expect_value(any(event.get("method") == "turn/started"
                                         and event.get("params", {}).get("turnId") == first["turnId"]
                                         for event in events), True, "启动广播")
            repeat = service.on_turn_start({"threadId": thread_id, "input": "你好",
                                            "clientUserMessageId": "client-9"})
            checked += _expect_value((repeat, set(repeat)), ({"turnId": first["turnId"],
                                                              "clientUserMessageId": "client-9",
                                                              "deduplicated": True},
                                                             {"turnId", "clientUserMessageId", "deduplicated"}),
                                     "启动幂等重试")
            checked += _expect_rpc(lambda: service.on_turn_start(
                {"threadId": thread_id, "input": "另一条", "clientUserMessageId": "client-9"}),
                -32004, "clientUserMessageId 已用于不同输入",
                {"code": "CLIENT_REQUEST_CONFLICT"}, "启动客户端冲突")
            archived = service.on_thread_start({})["thread"]["id"]
            service.on_thread_archive({"threadId": archived})
            checked += _expect_error(lambda: service.on_turn_start(
                {"threadId": archived, "input": "x"}), "请先恢复归档会话", "启动归档会话")
        finally:
            service.close()
    return checked


def _continue_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            checked += _expect_error(lambda: service.on_turn_continue({"threadId": thread_id}),
                                     "turn/continue 参数无效", "续接缺键")
            checked += _expect_error(lambda: service.on_turn_continue(
                {"threadId": thread_id, "sourceTurnId": "turn-1", "continuationId": "c-1",
                 "extra": 1}), "turn/continue 参数无效", "续接多余键")
            checked += _expect_error(lambda: service.on_turn_continue(
                {"threadId": "000000000000", "sourceTurnId": "turn-1", "continuationId": "c-1"}),
                "会话不存在", "续接未知线程")
            checked += _expect_error(lambda: service.on_turn_continue(
                {"threadId": thread_id, "sourceTurnId": "bad id!", "continuationId": "c-1"}),
                "sourceTurnId 格式无效", "续接来源格式")
            checked += _expect_error(lambda: service.on_turn_continue(
                {"threadId": thread_id, "sourceTurnId": "turn-1", "continuationId": "bad id!"}),
                "continuationId 格式无效", "续接编号格式")
            service.sessions.record_turn(thread_id, "turn-1", "completed")
            checked += _expect_rpc(lambda: service.on_turn_continue(
                {"threadId": thread_id, "sourceTurnId": "turn-1", "continuationId": "c-1"}),
                -32004, "来源回合不是可检查的中断状态。",
                {"code": "CONTINUATION_NOT_INTERRUPTED", "threadId": thread_id,
                 "sourceTurnId": "turn-1"}, "续接已完成回合")
        finally:
            service.close()
    return checked


def _direct_terminal_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            provider_a = kernel.provider(gated=True)
            turn_a = kernel.service.on_turn_start(
                {"threadId": thread_id, "input": "A"})["turnId"]
            checked += _await(provider_a.entered, "A 请求")
            completed_gate = kernel.events.hold("turn/completed", turn_a)
            updated_gate = kernel.events.hold("thread/updated", turn_a)
            provider_a.gate.set()
            checked += _await(completed_gate["entered"], "A turn/completed")
            read = kernel.service.on_thread_read({"threadId": thread_id})
            checked += _expect_value(
                (read["activeTurnId"], thread_id in kernel.service._turn_finalizers),
                (None, True), "终态发布前释放 active 并保留收尾屏障")
            checked += _expect_rpc(
                lambda: kernel.service.on_thread_archive({"threadId": thread_id}),
                -32004, "该会话正在完成回合收尾，请等待完成", None,
                "终态屏障期间归档拒绝")
            locked = kernel.service.runtimes.lock.acquire(timeout=0.5)
            if locked:
                kernel.service.runtimes.lock.release()
            checked += _expect_value(locked, True, "终态通知不持有运行锁")
            provider_b = kernel.provider()
            wait_entered = _watch_finalizer_wait(kernel.service, thread_id)
            b_thread, b_result = kernel.background(
                lambda: kernel.service.on_turn_start({"threadId": thread_id, "input": "B"}))
            checked += _await(wait_entered, "B 等待终态屏障")
            checked += _expect_pending(b_thread, b_result, "turn/completed 阻塞期间直接 B")
            completed_gate["release"].set()
            checked += _await(updated_gate["entered"], "A thread/updated")
            checked += _expect_pending(b_thread, b_result, "thread/updated 阻塞期间直接 B")
            updated_gate["release"].set()
            b_thread.join(GATE_SECONDS)
            if b_thread.is_alive() or "error" in b_result:
                raise ValueError(f"回合启动行为变化 直接 B 收尾：{b_result!r}")
            checked += _await(provider_b.entered, "B 回合执行")
            checked += _expect_value(kernel.factory.calls, 2,
                                     "B 仅在旧终态放行后构造 provider")
            provider_b.gate.set()
            kernel.wait_idle(thread_id, "A/B 回合收尾")
            turn_b = b_result["value"]["turnId"]
            checked += _expect_value(
                _lifecycle_events(kernel.service, thread_id),
                [("turn/started", turn_a, None),
                 ("turn/completed", turn_a, "completed"),
                 ("thread/updated", turn_a, "completed"),
                 ("turn/started", turn_b, None),
                 ("turn/completed", turn_b, "completed"),
                 ("thread/updated", turn_b, "completed")],
                "旧回合终态全部先于直接 B 启动")
            return checked
        finally:
            kernel.close()


def _continuation_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            provider_source = kernel.provider(gated=True)
            source_turn = kernel.service.on_turn_start(
                {"threadId": thread_id, "input": "A"})["turnId"]
            checked += _await(provider_source.entered, "A 请求")
            completed_gate = kernel.events.hold("turn/completed", source_turn)
            updated_gate = kernel.events.hold("thread/updated", source_turn)
            checked += _expect_value(
                kernel.service.on_turn_interrupt({"threadId": thread_id}),
                {"interrupted": True}, "中断来源回合")
            checked += _await(completed_gate["entered"], "A turn/completed")
            completed_gate["release"].set()
            checked += _await(updated_gate["entered"], "A thread/updated")
            continuation_provider = kernel.provider()
            calls_before = kernel.factory.calls
            wait_entered = threading.Event()
            plan_entered = threading.Event()
            wait_state: dict[str, bool] = {}
            original_wait = kernel.service._wait_for_turn_finalizer
            original_plan = kernel.service._turn_continuation_plan

            def tracked_wait(candidate: str) -> None:
                if candidate == thread_id:
                    wait_state["finalizer"] = candidate in kernel.service._turn_finalizers
                    wait_entered.set()
                original_wait(candidate)

            def tracked_plan(candidate: str, source: str) -> dict:
                plan_entered.set()
                return original_plan(candidate, source)

            kernel.service._wait_for_turn_finalizer = tracked_wait
            kernel.service._turn_continuation_plan = tracked_plan
            try:
                continuation_thread, continuation_result = kernel.background(
                    lambda: kernel.service.on_turn_continue({
                        "threadId": thread_id, "sourceTurnId": source_turn,
                        "continuationId": "continue-1"}))
                checked += _await(wait_entered, "续接等待终态屏障")
                checked += _expect_value(
                    (wait_state.get("finalizer"), plan_entered.is_set()),
                    (True, False), "终态屏障等待期间保留登记且不进入续接预检")
                checked += _expect_pending(continuation_thread, continuation_result,
                                           "thread/updated 阻塞期间 turn/continue")
                checked += _expect_value(kernel.factory.calls, calls_before,
                                         "终态屏障期间不构造续接运行器")
                updated_gate["release"].set()
                continuation_thread.join(GATE_SECONDS)
                if continuation_thread.is_alive() or "error" in continuation_result:
                    raise ValueError(f"回合启动行为变化 续接收尾：{continuation_result!r}")
                checked += _await(continuation_provider.entered, "续接回合执行")
                continuation_turn = continuation_result["value"]["turnId"]
                checked += _expect_value(
                    continuation_result["value"],
                    {"turnId": continuation_turn, "continuedFromTurnId": source_turn,
                     "continuationId": "continue-1"}, "续接回执")
                continuation_provider.gate.set()
                kernel.wait_idle(thread_id, "续接回合收尾")
                checked += _expect_value(
                    _lifecycle_events(kernel.service, thread_id),
                    [("turn/started", source_turn, None),
                     ("turn/completed", source_turn, "interrupted"),
                     ("thread/updated", source_turn, "interrupted"),
                     ("turn/started", continuation_turn, None),
                     ("turn/completed", continuation_turn, "completed"),
                     ("thread/updated", continuation_turn, "completed")],
                    "旧中断终态先于续接回合启动")
            finally:
                kernel.service._wait_for_turn_finalizer = original_wait
                kernel.service._turn_continuation_plan = original_plan
            return checked
        finally:
            kernel.close()


def _persistence_failure_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            provider_a = kernel.provider(gated=True)
            turn_a = kernel.service.on_turn_start(
                {"threadId": thread_id, "input": "A"})["turnId"]
            checked += _await(provider_a.entered, "A 请求")
            original_record = kernel.service.sessions.record_turn
            failed = {"value": False}

            def record_turn(thread_arg, turn_arg, status_arg, **kwargs):
                if (thread_arg == thread_id and turn_arg == turn_a
                        and status_arg == "completed"):
                    failed["value"] = True
                    raise OSError("终态写入失败")
                return original_record(thread_arg, turn_arg, status_arg, **kwargs)

            kernel.service.sessions.record_turn = record_turn
            completed_gate = kernel.events.hold("turn/completed", turn_a)
            updated_gate = kernel.events.hold("thread/updated", turn_a)
            provider_a.gate.set()
            try:
                checked += _await(completed_gate["entered"], "持久化异常后的 turn/completed")
                read = kernel.service.on_thread_read({"threadId": thread_id})
                checked += _expect_value(
                    (read["activeTurnId"], thread_id in kernel.service._turn_finalizers),
                    (None, True), "终态持久化抛错后仍释放 active 并保留收尾屏障")
                provider_b = kernel.provider()
                wait_entered = _watch_finalizer_wait(kernel.service, thread_id)
                b_thread, b_result = kernel.background(
                    lambda: kernel.service.on_turn_start({"threadId": thread_id, "input": "B"}))
                checked += _await(wait_entered, "持久化异常后 B 等待终态屏障")
                checked += _expect_pending(b_thread, b_result, "持久化异常期间直接 B")
                completed_gate["release"].set()
                checked += _await(updated_gate["entered"], "持久化异常后的 thread/updated")
                checked += _expect_pending(b_thread, b_result, "持久化异常 thread/updated 期间直接 B")
                updated_gate["release"].set()
                b_thread.join(GATE_SECONDS)
                if b_thread.is_alive() or "error" in b_result:
                    raise ValueError(f"回合启动行为变化 持久化异常后 B 收尾：{b_result!r}")
                checked += _await(provider_b.entered, "持久化异常后 B 回合执行")
                turn_b = b_result["value"]["turnId"]
                provider_b.gate.set()
                kernel.wait_idle(thread_id, "持久化异常后收尾")
                turns = {turn["turnId"]: turn
                         for turn in kernel.service.on_thread_read(
                             {"threadId": thread_id})["turns"]}
                checked += _expect_value(
                    (failed["value"], turns[turn_a]["status"], turns[turn_a].get("recoveryReason")),
                    (True, "error", "terminalPersistenceFailure"),
                    "终态持久化失败转 error 并保留恢复原因")
                checked += _expect_value(
                    _lifecycle_events(kernel.service, thread_id),
                    [("turn/started", turn_a, None),
                     ("turn/completed", turn_a, "error"),
                     ("thread/updated", turn_a, "error"),
                     ("turn/started", turn_b, None),
                     ("turn/completed", turn_b, "completed"),
                     ("thread/updated", turn_b, "completed")],
                    "持久化异常后的终态仍先于 B 启动")
            finally:
                kernel.service.sessions.record_turn = original_record
            return checked
        finally:
            kernel.close()


def _notification_failure_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            provider_a = kernel.provider(gated=True)
            turn_a = kernel.service.on_turn_start(
                {"threadId": thread_id, "input": "A"})["turnId"]
            checked += _await(provider_a.entered, "A 请求")
            provider_b = kernel.provider()
            kernel.events.fail("turn/completed", turn_a, OSError("终态通知失败"))
            updated_gate = kernel.events.hold("thread/updated", turn_a)
            provider_a.gate.set()
            checked += _await(updated_gate["entered"], "通知异常后的 thread/updated")
            queued = kernel.service.on_queue_add(
                {"threadId": thread_id, "input": "B", "clientUserMessageId": "queue-b"})
            checked += _expect_value(queued["queueItem"]["status"], "queued",
                                     "通知阻塞期间 B 保持 queued")
            checked += _expect_value(thread_id in kernel.service._capacity_waiter_ids, True,
                                     "通知阻塞期间 B 登记 waiter")
            read = kernel.service.on_thread_read({"threadId": thread_id})
            checked += _expect_value(
                (read["activeTurnId"], thread_id in kernel.service._turn_finalizers),
                (None, True), "通知异常期间仍保留终态屏障")
            updated_gate["release"].set()
            checked += _await(provider_b.entered, "通知异常后 B 回合执行")
            provider_b.gate.set()
            kernel.wait_idle(thread_id, "通知异常后收尾")
            attempts = [item for item in kernel.events.attempts
                        if item[1] == turn_a
                        and item[0] in {"turn/completed", "thread/updated"}]
            checked += _expect_value(
                attempts,
                [("turn/completed", turn_a), ("thread/updated", turn_a)],
                "首个终态通知抛错后仍尝试下一项")
            turns = kernel.service.on_thread_read({"threadId": thread_id})["turns"]
            turn_b = next(turn["turnId"] for turn in turns if turn["turnId"] != turn_a)
            checked += _expect_value(
                (turns[0]["status"], turns[1]["status"]),
                ("completed", "completed"), "通知异常不改变已持久化终态")
            checked += _expect_value(
                _lifecycle_events(kernel.service, thread_id),
                [("turn/started", turn_a, None),
                 ("thread/updated", turn_a, "completed"),
                 ("turn/started", turn_b, None),
                 ("turn/completed", turn_b, "completed"),
                 ("thread/updated", turn_b, "completed")],
                "通知异常后仍完成队列交接且次序不变")
            checked += _expect_value(
                kernel.service.on_runtime_resources_read({})["waiterCount"], 0,
                "通知异常后 waiter 已清理")
            return checked
        finally:
            kernel.close()


def _start_failure_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            kernel.provider()
            provider_b = kernel.provider()
            original_record = kernel.service.sessions.record_turn
            failed = {"value": False}

            def record_turn(thread_arg, turn_arg, status_arg, **kwargs):
                if (thread_arg == thread_id and status_arg == "running"
                        and not failed["value"]):
                    failed["value"] = True
                    raise OSError("启动写入失败")
                return original_record(thread_arg, turn_arg, status_arg, **kwargs)

            kernel.service.sessions.record_turn = record_turn
            updated_gate = kernel.events.hold("thread/updated")
            try:
                start_thread, start_result = kernel.background(
                    lambda: kernel.service.on_turn_start(
                        {"threadId": thread_id, "input": "A"}))
                checked += _await(updated_gate["entered"], "启动失败 thread/updated")
                error_attempts = [item for item in kernel.events.attempts
                                  if item[0] == "session/error"]
                if not error_attempts:
                    raise ValueError("回合启动行为变化 启动失败：缺少 session/error")
                failed_turn = error_attempts[-1][1]
                checked += _expect_value(failed["value"], True, "启动写入失败已触发")
                checked += _expect_value(start_thread.is_alive(), True,
                                         "启动失败通知未完成前不返回请求错误")
                wait_entered = _watch_finalizer_wait(kernel.service, thread_id)
                b_thread, b_result = kernel.background(
                    lambda: kernel.service.on_turn_start(
                        {"threadId": thread_id, "input": "B"}))
                checked += _await(wait_entered, "启动失败后 B 等待终态屏障")
                checked += _expect_pending(b_thread, b_result, "启动失败通知期间直接 B")
                checked += _expect_value(kernel.factory.calls, 1,
                                         "启动失败屏障期间 B 不构造 provider")
                updated_gate["release"].set()
                start_thread.join(GATE_SECONDS)
                kernel.service.sessions.record_turn = original_record
                start_error = start_result.get("error")
                checked += _expect_value(
                    (type(start_error).__name__, str(start_error)),
                    ("OSError", "启动写入失败"), "启动失败保留原始异常")
                b_thread.join(GATE_SECONDS)
                if b_thread.is_alive() or "error" in b_result:
                    raise ValueError(f"回合启动行为变化 启动失败后 B 收尾：{b_result!r}")
                checked += _await(provider_b.entered, "启动失败后 B 回合执行")
                turn_b = b_result["value"]["turnId"]
                provider_b.gate.set()
                kernel.wait_idle(thread_id, "启动失败后收尾")
                checked += _expect_value(
                    [item for item in kernel.events.attempts
                     if item[1] == failed_turn
                     and item[0] in {"session/error", "turn/completed", "thread/updated"}],
                    [("session/error", failed_turn), ("turn/completed", failed_turn),
                     ("thread/updated", failed_turn)],
                    "启动失败通知全部尝试")
                checked += _expect_value(
                    _lifecycle_events(kernel.service, thread_id),
                    [("session/error", failed_turn, None),
                     ("turn/completed", failed_turn, "error"),
                     ("thread/updated", failed_turn, "error"),
                     ("turn/started", turn_b, None),
                     ("turn/completed", turn_b, "completed"),
                     ("thread/updated", turn_b, "completed")],
                    "启动失败终态通知先于下一回合")
            finally:
                kernel.service.sessions.record_turn = original_record
            return checked
        finally:
            kernel.close()


def _continue_start_failure_order_case() -> int:
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        kernel = _TerminalKernel(directory)
        try:
            thread_id = kernel.service.on_thread_start({})["thread"]["id"]
            source_provider = kernel.provider(gated=True)
            source_turn = kernel.service.on_turn_start(
                {"threadId": thread_id, "input": "A"})["turnId"]
            checked += _await(source_provider.entered, "来源回合请求")
            checked += _expect_value(
                kernel.service.on_turn_interrupt({"threadId": thread_id}),
                {"interrupted": True}, "中断来源回合")
            source_provider.gate.set()
            kernel.wait_idle(thread_id, "来源回合收尾")

            kernel.provider()
            provider_b = kernel.provider()
            original_record = kernel.service.sessions.record_turn
            failed = {"value": False}

            def record_turn(thread_arg, turn_arg, status_arg, **kwargs):
                if (thread_arg == thread_id and status_arg == "running"
                        and not failed["value"]):
                    failed["value"] = True
                    raise OSError("续接启动写入失败")
                return original_record(thread_arg, turn_arg, status_arg, **kwargs)

            kernel.service.sessions.record_turn = record_turn
            updated_gate = kernel.events.hold("thread/updated")
            try:
                continuation_thread, continuation_result = kernel.background(
                    lambda: kernel.service.on_turn_continue({
                        "threadId": thread_id, "sourceTurnId": source_turn,
                        "continuationId": "continue-fail"}))
                checked += _await(updated_gate["entered"], "续接启动失败 thread/updated")
                error_attempts = [item for item in kernel.events.attempts
                                  if item[0] == "session/error"]
                if not error_attempts:
                    raise ValueError("回合启动行为变化 续接启动失败：缺少 session/error")
                failed_turn = error_attempts[-1][1]
                checked += _expect_value(failed["value"], True, "续接启动写入失败已触发")
                checked += _expect_value(continuation_thread.is_alive(), True,
                                         "续接失败通知未完成前不返回请求错误")
                checked += _expect_value(thread_id in kernel.service._turn_finalizers, True,
                                         "续接启动失败保留终态屏障")
                wait_entered = _watch_finalizer_wait(kernel.service, thread_id)
                b_thread, b_result = kernel.background(
                    lambda: kernel.service.on_turn_start(
                        {"threadId": thread_id, "input": "B"}))
                checked += _await(wait_entered, "续接启动失败后 B 等待终态屏障")
                checked += _expect_pending(b_thread, b_result, "续接启动失败通知期间直接 B")
                checked += _expect_value(kernel.factory.calls, 2,
                                         "续接启动失败屏障期间 B 不构造 provider")
                updated_gate["release"].set()
                continuation_thread.join(GATE_SECONDS)
                kernel.service.sessions.record_turn = original_record
                continuation_error = continuation_result.get("error")
                checked += _expect_value(
                    (type(continuation_error).__name__, str(continuation_error)),
                    ("OSError", "续接启动写入失败"), "续接启动失败保留原始异常")
                b_thread.join(GATE_SECONDS)
                if b_thread.is_alive() or "error" in b_result:
                    raise ValueError(f"回合启动行为变化 续接启动失败后 B 收尾：{b_result!r}")
                checked += _await(provider_b.entered, "续接启动失败后 B 回合执行")
                turn_b = b_result["value"]["turnId"]
                provider_b.gate.set()
                kernel.wait_idle(thread_id, "续接启动失败后收尾")
                checked += _expect_value(
                    [item for item in kernel.events.attempts
                     if item[1] == failed_turn
                     and item[0] in {"session/error", "turn/completed", "thread/updated"}],
                    [("session/error", failed_turn), ("turn/completed", failed_turn),
                     ("thread/updated", failed_turn)],
                    "续接启动失败通知全部尝试")
                checked += _expect_value(
                    _lifecycle_events(kernel.service, thread_id),
                    [("turn/started", source_turn, None),
                     ("turn/completed", source_turn, "interrupted"),
                     ("thread/updated", source_turn, "interrupted"),
                     ("session/error", failed_turn, None),
                     ("turn/completed", failed_turn, "error"),
                     ("thread/updated", failed_turn, "error"),
                     ("turn/started", turn_b, None),
                     ("turn/completed", turn_b, "completed"),
                     ("thread/updated", turn_b, "completed")],
                    "续接启动失败终态先于 B 启动")
                turns = {turn["turnId"]: turn for turn in
                         kernel.service.on_thread_read({"threadId": thread_id})["turns"]}
                failed_row = turns[failed_turn]
                checked += _expect_value(
                    (failed_row.get("status"), failed_row.get("failureCode"),
                     failed_row.get("continuedFromTurnId"), failed_row.get("continuationId")),
                    ("error", "TURN_START_FAILED", source_turn, "continue-fail"),
                    "续接启动失败落库")
            finally:
                kernel.service.sessions.record_turn = original_record
            return checked
        finally:
            kernel.close()


def _terminal_order_checks() -> int:
    with _clean_environment():
        return sum((_direct_terminal_order_case(), _continuation_order_case(),
                    _persistence_failure_order_case(), _notification_failure_order_case(),
                    _start_failure_order_case(), _continue_start_failure_order_case()))


def _check_documentation(structures: int, behaviors: int) -> None:
    reference = _read(TECHNICAL_REFERENCE)
    if "scripts/check_application_turn.py" not in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 缺少 check_application_turn.py 的索引")
    summary = f"{structures} 项结构、{behaviors} 项行为"
    if summary not in reference:
        raise ValueError(f"TECHNICAL_REFERENCE.md 缺少回合启动检查的计数：{summary}")


def main() -> int:
    structures = _check_structures()
    behaviors = sum((_start_checks(), _continue_checks(), _terminal_order_checks()))
    _check_documentation(structures, behaviors)
    print(f"回合启动与续接入口检查通过：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
