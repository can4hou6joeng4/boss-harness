#!/usr/bin/env python3
"""核对审批结果的封闭枚举、双向通道降级与 asked / decided 审计事件对。"""

from __future__ import annotations

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.context import messages_from_items  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.rpc import JsonRpcServer, RpcError  # noqa: E402
from boss_harness.session import (  # noqa: E402
    APPROVAL_ASKED_EVENT,
    APPROVAL_AUDIT_TYPE,
    APPROVAL_DECIDED_EVENT,
    APPROVAL_OUTCOMES,
    ApprovalDecisionError,
    ApprovalOutcome,
    Entry,
    SessionStore,
    approval_parameters_digest,
)
from boss_harness.toolkit import ToolResult  # noqa: E402
from doc_counts import require_documented_counts  # noqa: E402

APPLICATION = "harness/src/boss_harness/application.py"
AGENT = "harness/src/boss_harness/agent.py"
SESSION = "harness/src/boss_harness/session.py"
PROTOCOL = "packages/protocol/src/index.ts"
ITEM_FIELDS = "apps/desktop/src/renderer/src/data/itemFields.ts"
COPY = "apps/desktop/src/renderer/src/data/approvalCopy.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
THREAD_WAIT_SECONDS = 5.0

SESSION_FRAGMENTS = (
    'class ApprovalOutcome(str, Enum):',
    'APPROVE = "approve"',
    'DENY = "deny"',
    'EXPIRED = "expired"',
    'CANCELLED = "cancelled"',
    'UNAVAILABLE = "unavailable"',
    "def parse(cls, value: object) -> \"ApprovalOutcome | None\":",
    "APPROVAL_OUTCOMES = frozenset(outcome.value for outcome in ApprovalOutcome)",
    'APPROVAL_AUDIT_TYPE = "approval_audit"',
    'APPROVAL_ASKED_EVENT = "approval/asked"',
    'APPROVAL_DECIDED_EVENT = "approval/decided"',
    "(decision is not None and ApprovalOutcome.parse(decision) is None)",
    'raise ApprovalDecisionError("APPROVAL_INVALID", "审批结果不在封闭枚举内")',
    "def record_approval_asked(self, thread_id: str, *, approval_id: str, item_id: str,",
    "def record_approval_decided(self, thread_id: str, *, approval_id: str, item_id: str,",
    '"auditOnly": True, "modelTranscript": False',
    '"paramsDigest": params_digest',
    '"elapsedMs": self._approval_elapsed_ms(asked_at, decided_at)',
    "self._approval_audit_entries(entries, item, outcome)",
    'errorCode="APPROVAL_UNAVAILABLE"',
    'errorCode="CANCELLED"',
)
AGENT_FRAGMENTS = (
    "def expire_approval(self, approval_id: str,",
    "outcome: ApprovalOutcome | str = ApprovalOutcome.EXPIRED) -> None:",
    "if parsed is None or parsed in {ApprovalOutcome.APPROVE, ApprovalOutcome.DENY}:",
    "wait.decision = parsed",
    "wait.decision = ApprovalOutcome.CANCELLED",
    "wait.decision = ApprovalOutcome.EXPIRED",
    "self.sessions.record_approval_asked(",
    "self.sessions.record_approval_decided(",
    "error_code, execution_state = \"CANCELLED\", \"not_executed\"",
    "error_code, execution_state = \"APPROVAL_UNAVAILABLE\", \"not_executed\"",
    "error_code, execution_state = \"APPROVAL_EXPIRED\", \"not_executed\"",
)
APPLICATION_FRAGMENTS = (
    "outcome = (ApprovalOutcome.EXPIRED if isinstance(exc, TimeoutError)",
    "job[\"runner\"].expire_approval(approval_id, outcome)",
    "except TimeoutError:",
    "job[\"runner\"].expire_approval(approval_id, ApprovalOutcome.EXPIRED)",
    "except Exception:",
    "job[\"runner\"].expire_approval(approval_id, ApprovalOutcome.UNAVAILABLE)",
    "result = self.sessions.decide_approval(approval_id, approved, live_owner=False)",
    "self._publish_recovered_approval_decision(result)",
)
DESKTOP_FRAGMENTS = (
    (PROTOCOL, '"approve" | "deny" | "expired" | "cancelled" | "unavailable"'),
    (ITEM_FIELDS, '"approve", "deny", "expired", "cancelled", "unavailable",'),
    (COPY, 'cancelled: "审批等待已取消，已按未批准处理",'),
    (COPY, 'unavailable: "审批通道不可用，已按未批准处理",'),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(label)
    return 1


def _expect_equal(actual: Any, expected: Any, label: str) -> int:
    if actual != expected:
        raise ValueError(f"{label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _fragments(fragments: tuple[str, ...], source: str, label: str) -> int:
    checked = 0
    for fragment in fragments:
        if fragment not in source:
            raise ValueError(f"{label} 缺少片段：{fragment}")
        checked += 1
    return checked


def _source_checks() -> int:
    checked = 0
    checked += _fragments(SESSION_FRAGMENTS, _read(SESSION), SESSION)
    checked += _fragments(AGENT_FRAGMENTS, _read(AGENT), AGENT)
    checked += _fragments(APPLICATION_FRAGMENTS, _read(APPLICATION), APPLICATION)
    for path, fragment in DESKTOP_FRAGMENTS:
        checked += _fragments((fragment,), _read(path), path)
    return checked


def _pending_payload(approval_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "toolCall",
        "toolName": "probe_write",
        "toolArguments": arguments,
        "status": "running",
        "executionState": "pending_approval",
        "turnId": "turn-recovery",
        "approval": {
            "approvalId": approval_id,
            "toolName": "probe_write",
            "params": arguments,
            "deadline": 4102444800,
            "description": "审批结果探针",
            "paramsDigest": approval_parameters_digest(arguments),
        },
    }


def _enum_checks() -> int:
    checked = 0
    expected = {"approve", "deny", "expired", "cancelled", "unavailable"}
    checked += _expect_equal(APPROVAL_OUTCOMES, expected, "审批结果封闭枚举")
    checked += _expect_equal(
        {outcome.value for outcome in ApprovalOutcome}, expected, "审批结果枚举成员")
    for value in expected:
        checked += _expect(ApprovalOutcome.parse(value) is ApprovalOutcome(value), f"合法结果 {value}")
        checked += _expect(ApprovalOutcome.parse(ApprovalOutcome(value)) is ApprovalOutcome(value),
                           f"枚举实例 {value}")
    for invalid in ("pending", "APPROVE", "approved", "", None, 0, True, {"outcome": "approve"}):
        checked += _expect(ApprovalOutcome.parse(invalid) is None, f"非法结果必须拒绝：{invalid!r}")

    item = {"id": "item-1", "turnId": "turn-1", "toolName": "probe_write",
            "toolArguments": {"secret": "x"},
            "approval": {"approvalId": "a" * 32, "toolName": "probe_write",
                         "params": {"secret": "x"}, "deadline": 4102444800,
                         "description": "探针", "paramsDigest": approval_parameters_digest({"secret": "x"})}}
    for invalid in ("pending", "APPROVED"):
        try:
            SessionStore._approval_decision_payload(item, invalid, live_owner=True)
        except ApprovalDecisionError as error:
            checked += _expect_equal(error.code, "APPROVAL_INVALID", "非法裁决载荷错误码")
        else:
            raise ValueError("非法裁决必须被载荷构造拒绝")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        try:
            try:
                store._approval_audit_entries([], item, "bogus")
            except ApprovalDecisionError as error:
                checked += _expect_equal(error.code, "APPROVAL_INVALID", "非法审计结果错误码")
            else:
                raise ValueError("非法审计结果必须被拒绝")
        finally:
            store.close() if hasattr(store, "close") else None
    return checked


def _matrix_checks() -> int:
    checked = 0
    thread_id = "a" * 12

    def valid(decision: str | None, status: str, execution_state: str) -> bool:
        item = _pending_payload("b" * 32, {"secret": "x"})
        item.update(id=f"item-{decision}-{status}-{execution_state}", threadId=thread_id,
                    status=status, executionState=execution_state)
        if decision is not None:
            item["approval"] = {**item["approval"], "decision": decision,
                                "decidedAt": "2026-01-01T00:00:00+00:00"}
        return SessionStore._valid_approval_item(item, pending_only=False)

    checked += _expect(valid("approve", "running", "approved"), "approve/running/approved")
    checked += _expect(valid("approve", "completed", "completed"), "approve/completed/completed")
    checked += _expect(valid("deny", "running", "not_approved"), "deny/running/not_approved")
    for decision in ("expired", "cancelled", "unavailable"):
        checked += _expect(valid(decision, "failed", "not_executed"), f"{decision}/failed/not_executed")
        checked += _expect(not valid(decision, "running", "not_approved"),
                           f"{decision} 不得视为用户拒绝")
        checked += _expect(not valid(decision, "completed", "not_executed"),
                           f"{decision} 不得带已完成状态")
    checked += _expect(not valid("pending", "running", "not_executed"), "未知结果必须拒绝")
    checked += _expect(not valid("deny", "running", "not_executed"), "deny 不得记 not_executed")
    return checked


@contextmanager
def _clean_environment():
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        yield


class _Probe:
    def __init__(self, directory: str, *, timeout: float = 60.0) -> None:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        self.server = JsonRpcServer()
        self.server._out = io.StringIO()
        self.service = ApplicationService(
            self.server, root / "state", ModelConfig(provider="none", model="none"),
            None, workspace=workspace)
        try:
            self.service.on_initialize({
                "clientInfo": {"name": "approval-outcome-probe", "version": "1.0"},
                "protocolVersion": "0.2.0",
                "capabilities": {"bidirectionalRequests": True},
            })
            self.service.on_initialized(None)
            self.thread = self.service.on_thread_start({})["thread"]
            self.thread_id = self.thread["id"]
            self.turn_id = "turn-outcome-probe"
            self.service.sessions.record_turn(self.thread_id, self.turn_id, "running")
            self.runner = self.service.runner
            self.runner.turn_id = self.turn_id
            self.runner._cancel = threading.Event()
            self.runner.approval_timeout = timeout
            self.runner.approval_required = frozenset({"probe_write"})
            self.runner.validate_arguments = None
            self.handler_calls: list[dict[str, Any]] = []
            self.runner.handlers = {**self.runner.handlers, "probe_write": self._handle}
            self.job = {"threadId": self.thread_id, "turnId": self.turn_id, "runner": self.runner}
            self.runner.notify = lambda method, payload=None: self.service._notify_runner(
                self.job, method, payload)
        except Exception:
            self.service.close()
            raise

    def _handle(self, _bridge: Any, arguments: dict[str, Any]) -> ToolResult:
        self.handler_calls.append(dict(arguments))
        return ToolResult(ok=True, command="probe_write", data={"ok": True})

    def execute(self) -> Any:
        return self.runner.execute_tool(
            self.thread_id, "probe_write", {"secret": "probe-secret"}, call_id="call-probe")

    def final_item(self) -> dict[str, Any]:
        return next(item for item in reversed(self.service.sessions.read_items(self.thread_id))
                    if item.get("kind") == "toolCall")

    def close(self) -> None:
        self.runner._cancel.set()
        self.service.close()


def _run_probe(probe: _Probe) -> Any:
    outcome: dict[str, Any] = {}

    def execute() -> None:
        try:
            outcome["result"] = probe.execute()
        except BaseException as error:
            outcome["error"] = error

    thread = threading.Thread(target=execute, name="approval-outcome-probe", daemon=True)
    thread.start()
    return thread, outcome


def _finish(thread: threading.Thread, outcome: dict[str, Any], label: str) -> Any:
    thread.join(THREAD_WAIT_SECONDS)
    if thread.is_alive():
        raise ValueError(f"审批行为超时：{label}")
    if "error" in outcome:
        error = outcome["error"]
        raise ValueError(f"审批行为异常：{label} 抛出 {type(error).__name__}: {error}")
    return outcome["result"]


def _wait_until(predicate: Callable[[], bool], label: str) -> None:
    deadline = time.monotonic() + THREAD_WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise ValueError(f"等待超时：{label}")


def _wait_approval_id(probe: _Probe) -> str:
    def pending_id() -> str | None:
        with probe.runner._approval_lock:
            ids = tuple(probe.runner._pending_approvals)
        if len(ids) != 1:
            return None
        items = probe.service.sessions.read_items(probe.thread_id)
        if not any((item.get("approval") or {}).get("approvalId") == ids[0] for item in items):
            return None
        return ids[0]

    result: dict[str, str] = {}

    def ready() -> bool:
        approval_id = pending_id()
        if approval_id is None:
            return False
        result["id"] = approval_id
        return True

    _wait_until(ready, "审批等待项登记")
    return result["id"]


def _audit_checks(store: SessionStore, thread_id: str, approval_id: str,
                  outcome: str) -> int:
    checked = 0
    entries = store.read_entries(thread_id)
    matching = [(index, entry) for index, entry in enumerate(entries)
                if entry.get("type") == APPROVAL_AUDIT_TYPE
                and isinstance(entry.get("payload"), dict)
                and entry["payload"].get("approvalId") == approval_id]
    checked += _expect_equal(
        [entry["payload"].get("event") for _, entry in matching],
        [APPROVAL_ASKED_EVENT, APPROVAL_DECIDED_EVENT], "审计事件对顺序与唯一性")
    asked_index, asked = matching[0]
    decided_index, decided = matching[1]
    checked += _expect(asked_index < decided_index, "asked 必须位于 decided 之前")
    asked_payload, decided_payload = asked["payload"], decided["payload"]
    checked += _expect_equal(
        set(asked_payload),
        {"approvalId", "turnId", "itemId", "toolName", "paramsDigest", "event", "askedAt",
         "auditOnly", "modelTranscript"}, "asked 审计字段")
    checked += _expect_equal(
        set(decided_payload),
        {"approvalId", "turnId", "itemId", "toolName", "paramsDigest", "event", "askedAt",
         "decidedAt", "elapsedMs", "outcome", "auditOnly", "modelTranscript"}, "decided 审计字段")
    for payload in (asked_payload, decided_payload):
        checked += _expect(payload.get("auditOnly") is True, "审计条目必须标记 auditOnly")
        checked += _expect(payload.get("modelTranscript") is False, "审计条目必须排除模型 transcript")
        for forbidden in ("params", "toolArguments", "result", "secret", "probe-secret"):
            checked += _expect(forbidden not in payload, f"审计不得包含明文字段 {forbidden}")
        serialized = json.dumps(payload, ensure_ascii=False)
        checked += _expect("probe-secret" not in serialized, "审计不得泄露参数值")
        checked += _expect(len(payload.get("paramsDigest", "")) == 64, "审计必须记录参数摘要")
    checked += _expect_equal(decided_payload.get("outcome"), outcome, "审计结果")
    checked += _expect(type(decided_payload.get("elapsedMs")) is int
                       and decided_payload["elapsedMs"] >= 0, "审计耗时必须是非负整数")
    checked += _expect(isinstance(decided_payload.get("askedAt"), str)
                       and isinstance(decided_payload.get("decidedAt"), str), "审计时间戳")
    items = store.read_items(thread_id)
    checked += _expect(all(item.get("kind") != APPROVAL_AUDIT_TYPE for item in items),
                       "审计不得进入条目投影")
    messages = messages_from_items(items)
    serialized_messages = repr(messages)
    checked += _expect("approval/asked" not in serialized_messages
                       and "approval/decided" not in serialized_messages
                       and "approval_audit" not in serialized_messages,
                       "审计事件不得进入模型请求")
    return checked


def _live_outcome_checks() -> int:
    checked = 0
    for approved, outcome, error_code, execution_state in (
        (True, "approve", None, None),
        (False, "deny", "NOT_APPROVED", "not_approved"),
    ):
        with tempfile.TemporaryDirectory() as directory, _clean_environment():
            probe = _Probe(directory)
            try:
                thread, result = _run_probe(probe)
                approval_id = _wait_approval_id(probe)
                response = probe.service.on_approval_respond(
                    {"approvalId": approval_id, "approved": approved})
                checked += _expect(response.get("accepted") is True and response.get("durable") is True,
                                   f"活动审批响应 {outcome}")
                tool_result = _finish(thread, result, f"活动审批 {outcome}")
                final = probe.final_item()
                checked += _expect_equal((final.get("approval") or {}).get("decision"), outcome,
                                         f"活动审批 {outcome} 裁决")
                if approved:
                    checked += _expect(tool_result.is_error is False, "批准后工具成功")
                    checked += _expect_equal(probe.handler_calls,
                                             [{"secret": "probe-secret"}], "批准后处理器调用")
                else:
                    checked += _expect(tool_result.is_error is True, "拒绝后工具失败")
                    checked += _expect_equal(probe.handler_calls, [], "拒绝后不调用处理器")
                    checked += _expect_equal(final.get("errorCode"), error_code, "拒绝错误码")
                    checked += _expect_equal(final.get("executionState"), execution_state,
                                             "拒绝执行态")
                checked += _audit_checks(probe.service.sessions, probe.thread_id,
                                         approval_id, outcome)
            finally:
                probe.close()
    return checked


def _channel_outcome_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory, timeout=0)
        try:
            thread, outcome = _run_probe(probe)
            result = _finish(thread, outcome, "审批超时")
            final = probe.final_item()
            approval_id = (final.get("approval") or {}).get("approvalId")
            checked += _expect(result.is_error is True, "超时未执行工具")
            checked += _expect_equal(
                (final.get("errorCode"), final.get("executionState"),
                 (final.get("approval") or {}).get("decision")),
                ("APPROVAL_EXPIRED", "not_executed", "expired"), "超时终态")
            checked += _audit_checks(probe.service.sessions, probe.thread_id,
                                     approval_id, "expired")
        finally:
            probe.close()

    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            original_request = probe.server.request

            def immediate_request(method: str, params: dict[str, Any], *,
                                  timeout: float = 300) -> Any:
                request = original_request(method, params, timeout=timeout)
                if method == "item/tool/requestApproval":
                    probe.server.cancel_request(request.id, ConnectionError("客户端连接已断开"))
                return request

            probe.server.request = immediate_request
            thread, outcome = _run_probe(probe)
            result = _finish(thread, outcome, "客户端断连")
            final = probe.final_item()
            approval_id = (final.get("approval") or {}).get("approvalId")
            checked += _expect(result.is_error is True, "断连未执行工具")
            checked += _expect_equal(
                (final.get("errorCode"), final.get("executionState"),
                 (final.get("approval") or {}).get("decision")),
                ("APPROVAL_UNAVAILABLE", "not_executed", "unavailable"), "断连终态")
            checked += _audit_checks(probe.service.sessions, probe.thread_id,
                                     approval_id, "unavailable")
        finally:
            probe.close()

    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            visible = threading.Event()
            release = threading.Event()
            original_write = probe.server._write

            def blocked_write(frame: dict[str, Any]) -> None:
                original_write(frame)
                if frame.get("method") == "item/tool/requestApproval":
                    visible.set()
                    if not release.wait(THREAD_WAIT_SECONDS):
                        raise RuntimeError("审批写帧等待超时")

            probe.server._write = blocked_write
            thread, outcome = _run_probe(probe)
            try:
                if not visible.wait(THREAD_WAIT_SECONDS):
                    raise ValueError("取消前服务端审批请求未写出")
                probe.runner.interrupt()
                release.set()
                result = _finish(thread, outcome, "等待中取消")
                final = probe.final_item()
                approval_id = (final.get("approval") or {}).get("approvalId")
                checked += _expect(result.is_error is True, "取消未执行工具")
                checked += _expect_equal(
                    (final.get("errorCode"), final.get("executionState"),
                     (final.get("approval") or {}).get("decision")),
                    ("CANCELLED", "not_executed", "cancelled"), "取消终态")
                checked += _audit_checks(probe.service.sessions, probe.thread_id,
                                         approval_id, "cancelled")
            finally:
                release.set()
                thread.join(THREAD_WAIT_SECONDS)
        finally:
            probe.close()
    return checked


def _recovery_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            store = probe.service.sessions
            approval_id = "c" * 32
            arguments = {"secret": "probe-secret"}
            thread_id = store.create("恢复旧批准")["id"]
            store.record_turn(thread_id, "turn-recovery", "interrupted")
            pending = _pending_payload(approval_id, arguments)
            pending.update(threadId=thread_id)
            store.append(thread_id, Entry(
                type="item", parent_id=store.last_entry_id(thread_id), payload=pending))
            response = probe.service.on_approval_respond(
                {"approvalId": approval_id, "approved": True})
            checked += _expect_equal(
                (response.get("accepted"), response.get("recovered"), response.get("executed"),
                 response.get("executionState"), response.get("status")),
                (True, True, False, "not_executed", "failed"), "恢复旧批准回执")
            item = next(value for value in store.read_items(thread_id)
                        if value.get("approval", {}).get("approvalId") == approval_id)
            checked += _expect_equal(
                (item.get("approval") or {}).get("decision"), "approve", "恢复旧批准只落库")
            checked += _expect_equal(item.get("executionState"), "not_executed",
                                     "恢复旧批准不执行")
            checked += _expect_equal(item.get("errorCode"), "SESSION_INTERRUPTED",
                                     "恢复旧批准错误码")
            checked += _expect_equal(probe.handler_calls, [], "恢复旧批准不调用处理器")
            checked += _audit_checks(store, thread_id, approval_id, "approve")

            repeat = probe.service.on_approval_respond(
                {"approvalId": approval_id, "approved": True})
            checked += _expect(repeat.get("accepted") is True and repeat.get("executed") is False,
                               "重复同向裁决幂等")
            decided = [entry for entry in store.read_entries(thread_id)
                       if entry.get("type") == APPROVAL_AUDIT_TYPE
                       and entry["payload"].get("event") == APPROVAL_DECIDED_EVENT
                       and entry["payload"].get("approvalId") == approval_id]
            checked += _expect_equal(len(decided), 1, "重复裁决不得重复写审计")
            try:
                probe.service.on_approval_respond({"approvalId": approval_id, "approved": False})
            except RpcError as error:
                payload = error.data if isinstance(error.data, dict) else {}
                checked += _expect_equal(payload.get("code"), "APPROVAL_CONFLICT",
                                         "相反裁决冲突错误码")
            else:
                raise ValueError("恢复后的相反裁决必须拒绝")
        finally:
            probe.close()
    return checked


def check_approval_outcome() -> tuple[int, int]:
    structure = 0
    structure += _source_checks()
    structure += _enum_checks()
    structure += _matrix_checks()
    behavior = 0
    behavior += _live_outcome_checks()
    behavior += _channel_outcome_checks()
    behavior += _recovery_checks()
    require_documented_counts(_read(DOCS), DOCS, "check_approval_outcome.py", structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_approval_outcome()
    except ValueError as error:
        print(f"审批结果枚举与审计核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批结果枚举与审计一致：{structure} 项枚举、事件与通道校验、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
