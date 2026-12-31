#!/usr/bin/env python3
"""核对续接、队列与关闭入口：turn/continuation/read、queue/list、queue/get、thread/resume、shutdown。

`turn/continuation/read` 只读判断来源回合是否可续接，并始终带上风险提示；不可续接时给出
固定的 `reasonCode` 与原因。`queue/list` 返回队列项、总数与按状态计数；`queue/get` 返回
单项并对超长正文按入队上限截断。`thread/resume` 是 `thread/read` 的只读别名；
`shutdown` 收敛服务状态并返回 `{"stopped": true}`。这里在临时工作区与状态目录中真实构造
`ApplicationService`：基础入口使用 `provider=none`，链式续接回归使用受控本地 provider
与工具（不联网），核对无新请求、仅新增请求、新增完整工具批次与 3+ 链时的累计计数、边界
类型及真实前缀；静态部分锁定这些 handler 的源码顺序。
"""

from __future__ import annotations

import ast
from collections import deque
from contextlib import contextmanager
import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.compaction import CompactionPolicy  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import AssistantMessage, StreamEvent, TextBlock, ToolCallBlock  # noqa: E402
from boss_harness.rpc import JsonRpcServer  # noqa: E402
from boss_harness.session import Entry, continuation_entries_digest  # noqa: E402
from boss_harness.tool_bundle import ToolBundle, ToolDefinition  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

MODULE = "harness/src/boss_harness/application.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
CHAIN_TIMEOUT = 5.0
AUTO_SUMMARY = "这是保留职位、候选人与待办的自动压缩摘要正文。"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
CONTINUATION = (
    '        if set(params) != {"threadId", "sourceTurnId"}:',
    '            raise ValueError("turn/continuation/read 参数无效")',
    '        source_turn_id = _text(params, "sourceTurnId", maximum=128)',
    '        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", source_turn_id) is None:',
    '            raise ValueError("sourceTurnId 格式无效")',
    "        self.sessions.require_thread(thread_id)",
    "        plan = self._turn_continuation_plan(thread_id, source_turn_id)",
    '        result = {"threadId": thread_id, "sourceTurnId": source_turn_id,',
    '                  "eligible": plan["eligible"], "warning": CONTINUATION_WARNING}',
    '        for key in ("boundary", "completedToolCalls", "reasonCode", "reason"):',
)
QUEUE_LIST = (
    '        return self.queue.view(_text(params, "threadId"))',
)
QUEUE_GET = (
    '        item = queue_view_record(self.queue.get(_text(params, "threadId"), _text(params, "queueId")))',
    '        if len(item["input"]) > MAX_QUEUE_INPUT_CHARS:',
    '            item["input"] = item["input"][:MAX_QUEUE_INPUT_CHARS]',
    '            item["inputTruncated"] = True',
    '        return {"queueItem": item}',
)
RESUME = (
    "        return self.on_thread_read(params)",
)
SHUTDOWN = (
    "        self.close()",
    '        return {"stopped": True}',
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
    for name, fragments in (("on_turn_continuation_read", CONTINUATION),
                            ("on_queue_list", QUEUE_LIST), ("on_queue_get", QUEUE_GET),
                            ("on_thread_resume", RESUME), ("on_shutdown", SHUTDOWN)):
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

    def service(self, *, config: ModelConfig | None = None, **kwargs) -> ApplicationService:
        server = JsonRpcServer()
        server._out = io.StringIO()
        service = ApplicationService(server, self.state,
                                     config or ModelConfig(provider="none", model="none"),
                                     None, workspace=self.workspace, **kwargs)
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        self.server = server
        return service


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"续接入口行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(f"续接入口行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"续接入口行为变化 {label}：期望 ValueError，实际未抛出")


class _ChainBridge:
    cancel_event = None


def _chain_bundle() -> ToolBundle:
    def handler(_bridge, arguments: dict) -> ToolResult:
        return ToolResult(ok=True, command="probe_tool", data={"echo": arguments})

    tool = ToolDefinition(
        name="probe_tool",
        description="本地续接探针工具",
        input_schema={"type": "object", "properties": {"n": {"type": "integer"}},
                      "additionalProperties": False},
        handler=handler,
        requires_approval=False,
    )
    return ToolBundle(
        id="continuation-probe",
        tools=(tool,),
        system_prompt="续接探针工具说明",
        pause_on_result=lambda _result: False,
        describe_bridge=lambda _bridge: {"available": True},
    )


class _ChainProvider:
    id = "probe"

    def __init__(self, actions: list[tuple]) -> None:
        self._actions = deque(actions)
        self.calls = 0
        self.request_entered = threading.Event()
        self.release = threading.Event()
        self.aborted = threading.Event()

    def request_abort(self) -> None:
        self.aborted.set()
        self.release.set()

    def stream(self, _request):
        self.calls += 1
        action = self._actions.popleft()
        if action[0] == "tool_batch":
            blocks = tuple(
                ToolCallBlock(id=call_id, name="probe_tool", arguments={"n": number})
                for call_id, number in action[1]
            )
            yield StreamEvent(type="done", message=AssistantMessage(
                blocks=blocks, stop_reason="tool_use"))
            return
        if action[0] == "text":
            yield StreamEvent(type="done", message=AssistantMessage(
                blocks=(TextBlock(text=action[1]),), stop_reason="stop"))
            return
        if action[0] == "error":
            yield StreamEvent(type="error", error=action[1])
            return
        if action[0] == "gate":
            self.request_entered.set()
            self.release.wait(CHAIN_TIMEOUT)
            return
        raise ValueError("续接探针动作无效")


class _ChainFactory:
    def __init__(self) -> None:
        self._pending: deque[_ChainProvider] = deque()
        self.created: list[_ChainProvider] = []

    def add(self, actions: list[tuple]) -> _ChainProvider:
        provider = _ChainProvider(actions)
        self._pending.append(provider)
        self.created.append(provider)
        return provider

    def __call__(self, _config: ModelConfig) -> _ChainProvider:
        if not self._pending:
            raise RuntimeError("续接探针缺少预留 provider")
        return self._pending.popleft()

    def discard(self, provider: _ChainProvider) -> None:
        try:
            self._pending.remove(provider)
        except ValueError:
            pass


@contextmanager
def _chain_runtime(*, compaction_policy: CompactionPolicy | None = None):
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        factory = _ChainFactory()
        service = workspace.service(
            config=ModelConfig(provider="openai", model="m1"),
            provider_factory=factory,
            tool_bundle=_chain_bundle(),
            bridge_factory=_ChainBridge,
            max_model_requests=20,
            compaction_policy=compaction_policy,
        )
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            yield service, factory, thread_id
        finally:
            for provider in factory.created:
                provider.release.set()
            service.close()


def _wait_chain_idle(service: ApplicationService, thread_id: str) -> None:
    deadline = time.monotonic() + CHAIN_TIMEOUT
    while time.monotonic() < deadline:
        read = service.on_thread_read({"threadId": thread_id})
        if read["activeTurnId"] is None and thread_id not in service._turn_finalizers:
            return
        time.sleep(0.01)
    raise ValueError("续接链行为等待回合收尾超时")


def _turn_status(service: ApplicationService, thread_id: str, turn_id: str,
                 expected: str, label: str) -> int:
    read = service.on_thread_read({"threadId": thread_id})
    turn = next((turn for turn in read["turns"] if turn["turnId"] == turn_id), None)
    return _expect_value(turn.get("status") if turn else None, expected, label)


def _assert_plan(plan: dict, boundary: str, count: int, label: str) -> int:
    return _expect_value(
        (plan.get("eligible"), plan.get("boundary"), plan.get("completedToolCalls")),
        (True, boundary, count), label)


def _turn_entry_count(service: ApplicationService, thread_id: str,
                      entry_type: str, turn_id: str) -> int:
    return sum(
        1 for entry in service.sessions.read_entries_snapshot(thread_id)
        if entry.get("type") == entry_type
        and isinstance(entry.get("payload"), dict)
        and entry["payload"].get("turnId") == turn_id
    )


def _latest_budget_boundary(service: ApplicationService, thread_id: str,
                            turn_id: str) -> tuple[str, str]:
    entries = service.sessions.read_entries_snapshot(thread_id)
    matches = [
        (index, entry) for index, entry in enumerate(entries)
        if entry.get("type") == "context_budget"
        and isinstance(entry.get("payload"), dict)
        and entry["payload"].get("turnId") == turn_id
    ]
    if not matches:
        raise ValueError("续接链行为缺少预期的模型请求边界")
    index, entry = matches[-1]
    return entry["id"], continuation_entries_digest(entries[:index + 1])


def _checkpoint_entries(service: ApplicationService, thread_id: str) -> list[tuple[str, dict]]:
    return [
        (entry.get("id", ""), entry["payload"])
        for entry in service.sessions.read_entries_snapshot(thread_id)
        if entry.get("type") == "context_checkpoint"
        and isinstance(entry.get("payload"), dict)
    ]


def _assert_persisted_continuation(service: ApplicationService, thread_id: str,
                                   turn_id: str, expected_boundary: tuple[str, str],
                                   plan: dict, label: str) -> int:
    read = service.on_thread_read({"threadId": thread_id})
    turn = next((turn for turn in read["turns"] if turn["turnId"] == turn_id), None)
    if turn is None:
        raise ValueError(f"续接链行为未找到续接回合（{label}）")
    checked = _expect_value(
        (turn.get("continuationBoundaryEntryId"), turn.get("continuationBoundaryDigest")),
        expected_boundary, label + "真实前缀")
    checked += _expect_value(
        (turn.get("continuationBoundaryKind"), turn.get("continuationCompletedToolCalls")),
        (plan["boundary"], plan["completedToolCalls"]), label + "下一回合字段")
    return checked


def _start_source_turn(service: ApplicationService, factory: _ChainFactory,
                       thread_id: str, calls: list[tuple], *,
                       max_model_requests: int | None = None) -> tuple[str, dict]:
    provider = factory.add([("tool_batch", calls), ("gate",)])
    params = {"threadId": thread_id, "input": "续接链来源"}
    if max_model_requests is not None:
        params["maxModelRequests"] = max_model_requests
    turn_id = service.on_turn_start(params)["turnId"]
    if not provider.request_entered.wait(CHAIN_TIMEOUT):
        raise ValueError("续接链行为等待来源回合模型请求超时")
    try:
        interrupted = service.on_turn_interrupt({"threadId": thread_id})
    finally:
        provider.release.set()
    _wait_chain_idle(service, thread_id)
    return turn_id, interrupted


def _continue_at_request(service: ApplicationService, factory: _ChainFactory, thread_id: str,
                         source_turn_id: str, continuation_id: str,
                         actions: list[tuple]) -> tuple[str, _ChainProvider, dict]:
    provider = factory.add(actions)
    result = service.on_turn_continue({
        "threadId": thread_id, "sourceTurnId": source_turn_id, "continuationId": continuation_id})
    if not provider.request_entered.wait(CHAIN_TIMEOUT):
        raise ValueError("续接链行为等待续接回合模型请求超时")
    try:
        interrupted = service.on_turn_interrupt({"threadId": thread_id})
    finally:
        provider.release.set()
    _wait_chain_idle(service, thread_id)
    return result["turnId"], provider, interrupted


def _continue_without_request(service: ApplicationService, factory: _ChainFactory,
                              thread_id: str, source_turn_id: str,
                              continuation_id: str) -> tuple[str, _ChainProvider, list[dict]]:
    provider = factory.add([])
    original = service.events.emit
    interruptions: list[dict] = []

    def emit(method: str, params: dict | None = None, **kwargs):
        if (method == "turn/started" and isinstance(params, dict)
                and params.get("continuedFromTurnId") == source_turn_id):
            interruptions.append(service.on_turn_interrupt({"threadId": thread_id}))
        return original(method, params, **kwargs)

    service.events.emit = emit
    try:
        result = service.on_turn_continue({
            "threadId": thread_id, "sourceTurnId": source_turn_id,
            "continuationId": continuation_id})
    finally:
        service.events.emit = original
    _wait_chain_idle(service, thread_id)
    return result["turnId"], provider, interruptions


def _chain_without_new_request() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(service, factory, thread_id, [("t0-call", 1)])
        checked += _expect_value(interrupted, {"interrupted": True}, "无新请求来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "无新请求来源预检")
        inherited = _latest_budget_boundary(service, thread_id, t0)

        t1, provider1, interrupts = _continue_without_request(
            service, factory, thread_id, t0, "no-request-1")
        checked += _expect_value(interrupts, [{"interrupted": True}], "无新请求续接中断")
        checked += _turn_status(service, thread_id, t1, "interrupted", "无新请求续接状态")
        checked += _expect_value(_turn_entry_count(service, thread_id, "context_budget", t1), 0,
                                 "无新请求未记录模型请求")
        checked += _expect_value(provider1.calls, 0, "无新请求未调用模型")
        checked += _assert_persisted_continuation(service, thread_id, t1, inherited, plan0,
                                                  "无新请求首跳")

        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _assert_plan(plan1, "completed_tool_batch", 1, "无新请求保留继承计数与类型")
        t2, _provider2, interrupts2 = _continue_without_request(
            service, factory, thread_id, t1, "no-request-2")
        checked += _expect_value(interrupts2, [{"interrupted": True}], "无新请求二次续接中断")
        checked += _assert_persisted_continuation(service, thread_id, t2, inherited, plan1,
                                                  "无新请求下一回合")
    return checked


def _chain_request_without_tools() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(service, factory, thread_id, [("t0-call", 1)])
        checked += _expect_value(interrupted, {"interrupted": True}, "有请求无工具来源中断")
        checked += _turn_status(service, thread_id, t0, "interrupted", "有请求无工具来源状态")
        inherited = _latest_budget_boundary(service, thread_id, t0)

        t1, _provider1, interrupted1 = _continue_at_request(
            service, factory, thread_id, t0, "request-no-tool-1", [("gate",)])
        checked += _expect_value(interrupted1, {"interrupted": True}, "有请求无工具续接中断")
        checked += _turn_status(service, thread_id, t1, "interrupted", "有请求无工具续接状态")
        checked += _expect_value(_turn_entry_count(service, thread_id, "context_budget", t1), 1,
                                 "有请求无工具存在模型请求")
        checked += _expect_value(_turn_entry_count(service, thread_id, "tool_batch", t1), 0,
                                 "有请求无工具没有新增工具批次")
        boundary = _latest_budget_boundary(service, thread_id, t1)
        checked += _expect_value(boundary[0] != inherited[0], True, "有请求无工具推进真实前缀")

        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _assert_plan(plan1, "completed_tool_batch", 1,
                                "有请求无工具保留继承边界类型与计数")
        t2, _provider2, interrupts2 = _continue_without_request(
            service, factory, thread_id, t1, "request-no-tool-2")
        checked += _expect_value(interrupts2, [{"interrupted": True}], "有请求无工具二次续接中断")
        checked += _assert_persisted_continuation(service, thread_id, t2, boundary, plan1,
                                                  "有请求无工具下一回合")
    return checked


def _chain_new_tool_batch() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(service, factory, thread_id, [("t0-call", 1)])
        checked += _expect_value(interrupted, {"interrupted": True}, "新增工具批次来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "新增工具批次来源预检")
        inherited = _latest_budget_boundary(service, thread_id, t0)

        t1, _provider1, interrupted1 = _continue_at_request(
            service, factory, thread_id, t0, "new-batch-1",
            [("tool_batch", [("t1-call-1", 1), ("t1-call-2", 2)]), ("gate",)])
        checked += _expect_value(interrupted1, {"interrupted": True}, "新增工具批次续接中断")
        checked += _turn_status(service, thread_id, t1, "interrupted", "新增工具批次续接状态")
        checked += _expect_value(_turn_entry_count(service, thread_id, "tool_batch", t1), 2,
                                 "新增工具批次写入开始与完成")
        checked += _expect_value(_turn_entry_count(service, thread_id, "context_budget", t1), 2,
                                 "新增工具批次存在两次模型请求")
        boundary = _latest_budget_boundary(service, thread_id, t1)
        checked += _expect_value(boundary[0] != inherited[0], True, "新增工具批次推进真实前缀")

        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _assert_plan(plan1, "completed_tool_batch", 3,
                                "新增工具批次在继承计数上累计")
        t2, _provider2, interrupts2 = _continue_without_request(
            service, factory, thread_id, t1, "new-batch-2")
        checked += _expect_value(interrupts2, [{"interrupted": True}], "新增工具批次二次续接中断")
        checked += _assert_persisted_continuation(service, thread_id, t2, boundary, plan1,
                                                  "新增工具批次下一回合")
    return checked


def _chain_three_plus() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(service, factory, thread_id, [("chain-0", 1)])
        checked += _expect_value(interrupted, {"interrupted": True}, "3+ 链来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "3+ 链来源预检")
        boundary0 = _latest_budget_boundary(service, thread_id, t0)

        t1, _provider1, interrupted1 = _continue_at_request(
            service, factory, thread_id, t0, "chain-1", [("gate",)])
        checked += _expect_value(interrupted1, {"interrupted": True}, "3+ 链第 1 次中断")
        checked += _assert_persisted_continuation(service, thread_id, t1, boundary0, plan0,
                                                  "3+ 链第 1 跳")
        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _assert_plan(plan1, "completed_tool_batch", 1, "3+ 链第 1 次预检")
        boundary1 = _latest_budget_boundary(service, thread_id, t1)

        t2, _provider2, interrupted2 = _continue_at_request(
            service, factory, thread_id, t1, "chain-2",
            [("tool_batch", [("chain-2a", 1), ("chain-2b", 2)]), ("gate",)])
        checked += _expect_value(interrupted2, {"interrupted": True}, "3+ 链第 2 次中断")
        checked += _assert_persisted_continuation(service, thread_id, t2, boundary1, plan1,
                                                  "3+ 链第 2 跳")
        plan2 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t2})
        checked += _assert_plan(plan2, "completed_tool_batch", 3, "3+ 链第 2 次预检累计")
        boundary2 = _latest_budget_boundary(service, thread_id, t2)

        t3, _provider3, interrupted3 = _continue_at_request(
            service, factory, thread_id, t2, "chain-3", [("gate",)])
        checked += _expect_value(interrupted3, {"interrupted": True}, "3+ 链第 3 次中断")
        checked += _assert_persisted_continuation(service, thread_id, t3, boundary2, plan2,
                                                  "3+ 链第 3 跳")
        plan3 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t3})
        checked += _assert_plan(plan3, "completed_tool_batch", 3, "3+ 链第 3 次预检保留")
        boundary3 = _latest_budget_boundary(service, thread_id, t3)

        t4, _provider4, interrupts4 = _continue_without_request(
            service, factory, thread_id, t3, "chain-4")
        checked += _expect_value(interrupts4, [{"interrupted": True}], "3+ 链第 4 次中断")
        checked += _assert_persisted_continuation(service, thread_id, t4, boundary3, plan3,
                                                  "3+ 链第 4 跳")
        checked += _expect_value(_turn_entry_count(service, thread_id, "context_budget", t4), 0,
                                 "3+ 链第 4 跳无新请求")
        plan4 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t4})
        checked += _assert_plan(plan4, "completed_tool_batch", 3, "3+ 链第 4 次预检无新请求")

        t5, _provider5, interrupts5 = _continue_without_request(
            service, factory, thread_id, t4, "chain-5")
        checked += _expect_value(interrupts5, [{"interrupted": True}], "3+ 链第 5 次中断")
        checked += _assert_persisted_continuation(service, thread_id, t5, boundary3, plan4,
                                                  "3+ 链第 5 跳")
    return checked


def _chain_error_turn() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(service, factory, thread_id, [("t0-call", 1)])
        checked += _expect_value(interrupted, {"interrupted": True}, "错误续接来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "错误续接来源预检")
        inherited = _latest_budget_boundary(service, thread_id, t0)

        provider = factory.add([("error", "续接模型失败")])
        result = service.on_turn_continue({
            "threadId": thread_id, "sourceTurnId": t0, "continuationId": "error-1"})
        _wait_chain_idle(service, thread_id)
        t1 = result["turnId"]
        checked += _expect_value(provider.calls, 1, "错误续接调用模型一次")
        checked += _turn_status(service, thread_id, t1, "error", "错误续接回合状态")
        checked += _assert_persisted_continuation(service, thread_id, t1, inherited, plan0,
                                                  "错误续接保留继承字段")
        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _expect_value(
            (plan1["eligible"], plan1.get("reasonCode")),
            (False, "CONTINUATION_NOT_INTERRUPTED"), "错误续接不可再次续接")
    return checked


def _chain_request_limit() -> int:
    checked = 0
    with _chain_runtime() as (service, factory, thread_id):
        t0, interrupted = _start_source_turn(
            service, factory, thread_id, [("t0-call", 1)], max_model_requests=3)
        checked += _expect_value(interrupted, {"interrupted": True}, "预算耗尽来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "预算耗尽来源预检")
        inherited = _latest_budget_boundary(service, thread_id, t0)

        t1, _provider, interrupted1 = _continue_at_request(
            service, factory, thread_id, t0, "budget-1", [("gate",)])
        checked += _expect_value(interrupted1, {"interrupted": True}, "预算耗尽续接中断")
        checked += _expect_value(
            _turn_entry_count(service, thread_id, "context_budget", t1), 1,
            "预算耗尽续接发起一次模型请求")
        checked += _assert_persisted_continuation(service, thread_id, t1, inherited, plan0,
                                                  "预算耗尽续接保留继承字段")
        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _expect_value(
            (plan1["eligible"], plan1.get("reasonCode")),
            (False, "CONTINUATION_REQUEST_LIMIT"), "预算耗尽拒绝再次续接")
    return checked


def _chain_auto_compaction() -> int:
    checked = 0
    policy = CompactionPolicy(enabled=True, trigger_percent=1, keep_recent_tokens=1)
    with _chain_runtime(compaction_policy=policy) as (service, factory, thread_id):
        for _ in range(3):
            business = factory.add([("text", "预热回复")])
            summary = factory.add([("text", AUTO_SUMMARY)])
            service.on_turn_start({"threadId": thread_id, "input": "预热材料" * 1000})
            _wait_chain_idle(service, thread_id)
            factory.discard(summary)
            checked += _expect_value(business.calls, 1, "自动压缩预热完成")

        business0 = factory.add([("tool_batch", [("t0-call", 1)]), ("gate",)])
        summary0 = factory.add([("text", AUTO_SUMMARY)])
        t0 = service.on_turn_start(
            {"threadId": thread_id, "input": "续接链来源" * 200})["turnId"]
        if not business0.request_entered.wait(CHAIN_TIMEOUT):
            raise ValueError("自动压缩来源回合等待模型请求超时")
        try:
            interrupted = service.on_turn_interrupt({"threadId": thread_id})
        finally:
            business0.release.set()
        _wait_chain_idle(service, thread_id)
        factory.discard(summary0)
        checked += _expect_value(interrupted, {"interrupted": True}, "自动压缩来源中断")
        plan0 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t0})
        checked += _assert_plan(plan0, "completed_tool_batch", 1, "自动压缩来源预检")
        inherited = _latest_budget_boundary(service, thread_id, t0)
        checkpoints_before = {entry_id for entry_id, _payload in
                              _checkpoint_entries(service, thread_id)}

        business1 = factory.add([("tool_batch", [("t1-call", 1)]), ("gate",)])
        summary1 = factory.add([("text", AUTO_SUMMARY)])
        result = service.on_turn_continue({
            "threadId": thread_id, "sourceTurnId": t0, "continuationId": "auto-compact-1"})
        if not business1.request_entered.wait(CHAIN_TIMEOUT):
            raise ValueError("自动压缩续接回合等待模型请求超时")
        try:
            interrupted1 = service.on_turn_interrupt({"threadId": thread_id})
        finally:
            business1.release.set()
        _wait_chain_idle(service, thread_id)
        factory.discard(summary1)
        t1 = result["turnId"]
        checked += _expect_value(interrupted1, {"interrupted": True}, "自动压缩续接中断")
        checked += _expect_value(summary1.calls, 1, "续接回合触发自动压缩摘要")
        added = [(entry_id, payload) for entry_id, payload in
                 _checkpoint_entries(service, thread_id)
                 if entry_id not in checkpoints_before]
        checked += _expect_value(
            [(payload.get("turnId"), payload.get("throughTurnId"), payload.get("reason"))
             for _entry_id, payload in added],
            [(t1, t0, "threshold")], "续接回合写入自动压缩检查点")
        plan1 = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": t1})
        checked += _assert_plan(plan1, "completed_tool_batch", 2,
                                "自动压缩检查点后累计继承计数")
        checked += _assert_persisted_continuation(service, thread_id, t1, inherited, plan0,
                                                  "自动压缩检查点后持久字段")
    return checked


def _continuation_chain_checks() -> int:
    return sum((_chain_without_new_request(), _chain_request_without_tools(),
                _chain_new_tool_batch(), _chain_three_plus(), _chain_error_turn(),
                _chain_request_limit(), _chain_auto_compaction()))


def _continuation_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            service.sessions.record_turn(thread_id, "turn-1", "completed")
            plan = service.on_turn_continuation_read({"threadId": thread_id, "sourceTurnId": "turn-1"})
            checked += _expect_value(set(plan), {"threadId", "sourceTurnId", "eligible", "warning",
                                                 "reasonCode", "reason"}, "续接读取键")
            checked += _expect_value((plan["threadId"], plan["sourceTurnId"], plan["eligible"],
                                      plan["reasonCode"], plan["reason"]),
                                     (thread_id, "turn-1", False, "CONTINUATION_NOT_INTERRUPTED",
                                      "来源回合不是可检查的中断状态。"), "续接资格投影")
            checked += _expect_value(isinstance(plan["warning"], str) and "额外费用" in plan["warning"],
                                     True, "续接风险提示")
            checked += _expect_error(
                lambda: service.on_turn_continuation_read({"threadId": thread_id}),
                "turn/continuation/read 参数无效", "续接参数集合")
            checked += _expect_error(
                lambda: service.on_turn_continuation_read({"threadId": thread_id,
                                                           "sourceTurnId": "bad id!"}),
                "sourceTurnId 格式无效", "续接来源格式")
            checked += _expect_error(
                lambda: service.on_turn_continuation_read({"threadId": thread_id,
                                                           "sourceTurnId": "x" * 129}),
                "sourceTurnId 必须是非空字符串（最多 128 字符）", "续接来源上限")
            checked += _expect_error(
                lambda: service.on_turn_continuation_read({"threadId": "000000000000",
                                                           "sourceTurnId": "turn-1"}),
                "会话不存在", "续接未知线程")
        finally:
            service.close()
    return checked


def _queue_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            empty = service.on_queue_list({"threadId": thread_id})
            checked += _expect_value(set(empty), {"items", "totalItems", "activeItems", "truncated",
                                                  "counts", "skippedItems"}, "队列列表键")
            checked += _expect_value((empty["items"], empty["totalItems"], empty["activeItems"],
                                      empty["truncated"], empty["counts"], empty["skippedItems"]),
                                     ([], 0, 0, False, {"queued": 0, "delivering": 0, "paused": 0}, 0),
                                     "空队列投影")
            service.sessions.append(thread_id, Entry(type="queue", payload={
                "id": "queue-1", "kind": "followUp", "status": "queued", "input": "排队消息"}))
            service.sessions.append(thread_id, Entry(type="queue", payload={
                "id": "queue-2", "kind": "steering", "status": "paused", "input": "插话消息"}))
            listed = service.on_queue_list({"threadId": thread_id})
            checked += _expect_value([(item["id"], item["kind"], item["status"], item["input"])
                                      for item in listed["items"]],
                                     [("queue-1", "followUp", "queued", "排队消息"),
                                      ("queue-2", "steering", "paused", "插话消息")], "队列条目投影")
            checked += _expect_value((listed["totalItems"], listed["activeItems"], listed["counts"],
                                      listed["skippedItems"]),
                                     (2, 2, {"queued": 1, "delivering": 0, "paused": 1}, 0), "队列计数")
            item = service.on_queue_get({"threadId": thread_id, "queueId": "queue-1"})
            checked += _expect_value(set(item), {"queueItem"}, "队列项读取键")
            checked += _expect_value(item["queueItem"], {"id": "queue-1", "status": "queued",
                                                         "input": "排队消息", "kind": "followUp"},
                                     "队列项投影")
            checked += _expect_error(lambda: service.on_queue_get({"threadId": thread_id,
                                                                   "queueId": "nope"}),
                                     "队列项不存在", "未知队列项")
            checked += _expect_error(lambda: service.on_queue_list({}),
                                     "threadId 必须是非空字符串（最多 100000 字符）", "队列线程参数")
            checked += _expect_error(lambda: service.on_queue_get({"threadId": thread_id}),
                                     "queueId 必须是非空字符串（最多 100000 字符）", "队列项参数")
        finally:
            service.close()
    return checked


def _resume_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            resumed = service.on_thread_resume({"threadId": thread_id})
            checked += _expect_value(set(resumed), {"activeTurnId", "eventCursor", "items", "queue",
                                                    "queueActiveItems", "queueCounts", "queueTotalItems",
                                                    "queueTruncated", "queueSkippedItems", "thread",
                                                    "turns"}, "恢复读取键")
            checked += _expect_value((resumed["thread"]["id"], resumed["thread"]["title"],
                                      resumed["turns"], resumed["items"], resumed["activeTurnId"]),
                                     (thread_id, "新会话", [], [], None), "恢复读取投影")
            read = service.on_thread_read({"threadId": thread_id})
            checked += _expect_value(resumed, read, "恢复与读取一致")
        finally:
            service.close()
    return checked


def _shutdown_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            checked += _expect_value(service.on_shutdown(None), {"stopped": True}, "关闭结果")
            checked += _expect_value(service._state, "stopped", "关闭状态")
            checked += _expect_value(service.on_shutdown(None), {"stopped": True}, "重复关闭幂等")
        finally:
            service.close()
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    reference = _read(TECHNICAL_REFERENCE)
    if "scripts/check_application_continuation.py" not in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 缺少 check_application_continuation.py 的索引")
    summary = f"{structures} 项结构、{behaviors} 项行为"
    if summary not in reference:
        raise ValueError(f"TECHNICAL_REFERENCE.md 缺少续接检查的计数：{summary}")


def main() -> int:
    structures = _check_structures()
    behaviors = sum((_continuation_checks(), _continuation_chain_checks(),
                     _queue_checks(), _resume_checks(), _shutdown_checks()))
    _check_documentation(structures, behaviors)
    print(f"续接与队列入口检查通过：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
