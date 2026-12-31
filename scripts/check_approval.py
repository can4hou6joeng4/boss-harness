#!/usr/bin/env python3
"""核对审批裁决的字段、归属、过期边界与双向请求登记竞态。"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APPLICATION = "harness/src/boss_harness/application.py"
AGENT = "harness/src/boss_harness/agent.py"
SESSION = "harness/src/boss_harness/session.py"
DOCS = "docs/TECHNICAL_REFERENCE.md"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
THREAD_WAIT_SECONDS = 5.0
sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import (  # noqa: E402
    ApprovalDecisionError,
    Entry,
    SessionStore,
    approval_parameters_digest,
)
from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.rpc import JsonRpcServer, RpcError  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

RESPOND_FRAGMENTS = (
    'if not isinstance(params, dict) or set(params) != {"approvalId", "approved"}:',
    'approval_id = _text(params, "approvalId", maximum=64)',
    "if type(approved) is not bool:",
    "runners = [job[\"runner\"] for job in tuple(self.runtimes.active.values())]",
    "if self.runner not in runners:",
    "result = self.sessions.decide_approval(approval_id, approved, live_owner=True)",
    "runner.resolve_approval(approval_id, approved, persist=persist_decision)",
    'raise RpcError(-32004, str(exc), {"code": exc.code, "approvalId": approval_id})',
    "request_id = self._server_approvals.pop(approval_id, None)",
    "self.server.cancel_request(request_id)",
    '"durable": True, "executionPending": True',
    "self.sessions.decide_approval(approval_id, approved, live_owner=False)",
    "self._publish_recovered_approval_decision(result)",
    '"recovered": True,',
)
AGENT_FRAGMENTS = (
    "if (wait is None or wait.decision is not None or self.cancelled()",
    "wait.decision_record = persist()",
    'recorded = (ApprovalOutcome.parse(wait.decision_record.get("decision"))',
    "ApprovalOutcome.APPROVE if approved else ApprovalOutcome.DENY",
    "wait.event.set()",
    "if wait is not None and wait.decision is None:",
    "wait.decision = parsed",
    "wait.decision = ApprovalOutcome.CANCELLED",
    "wait.decision = ApprovalOutcome.EXPIRED",
    "remaining = wait.deadline - time.monotonic()",
    "wait.event.wait(min(0.2, remaining))",
    "self._pending_approvals.clear()",
)
SETTLE_FRAGMENTS = (
    "def approval_settled(self, approval_id: str) -> bool:",
    "with self._approval_lock:",
    "wait = self._pending_approvals.get(approval_id)",
    "return wait is None or wait.decision is not None",
)
NOTIFY_ORDER = (
    'if method == "toolCall/completed" and isinstance(payload.get("approval"), dict):',
    'request_id = self._server_approvals.pop(payload["approval"]["approvalId"], None)',
    "if request_id:",
    "self.server.cancel_request(request_id)",
    'if method != "approval/requested" or not self._bidirectional:',
    'if method == "approval/requested":',
    'payload["onlineDecision"] = False',
    "return self.events.emit(method, payload)",
    "event = self.events.emit(method, payload, publish=False)",
    'approval_id = payload["approvalId"]',
    "try:",
    'request = self.server.request("item/tool/requestApproval", event["params"], timeout=self.approval_timeout)',
    "except Exception as exc:",
    "ApprovalOutcome.EXPIRED if isinstance(exc, TimeoutError)",
    "else ApprovalOutcome.UNAVAILABLE",
    'job["runner"].expire_approval(approval_id, outcome)',
    "return event",
    "self._server_approvals[approval_id] = request.id",
    'if job["runner"].approval_settled(approval_id):',
    "self._server_approvals.pop(approval_id, None)",
    "self.server.cancel_request(request.id)",
    "return",
    "def completed(future: Any) -> None:",
    "self._server_approvals.pop(approval_id, None)",
    "try:",
    "result = future.result()",
    'if not isinstance(result, dict) or type(result.get("approved")) is not bool:',
    'raise ValueError("审批响应无效")',
    "job[\"runner\"].resolve_approval(approval_id, result[\"approved\"], persist=lambda:",
    'self.sessions.decide_approval(approval_id, result["approved"], live_owner=True))',
    "except TimeoutError:",
    "job[\"runner\"].expire_approval(approval_id, ApprovalOutcome.EXPIRED)",
    "except Exception:",
    "job[\"runner\"].expire_approval(approval_id, ApprovalOutcome.UNAVAILABLE)",
    "request.future.add_done_callback(completed)",
)
SESSION_FRAGMENTS = (
    "if not isinstance(approval_id, str) or not _EVENT_ID.fullmatch(approval_id):",
    "type(expire_only) is not bool",
    "(expire_only and live_owner)",
    "with self._lock, self._index.transaction() as connection:",
    "self._index_thread(thread_id, connection)",
    "refreshed_thread_id, refreshed_item_id = rows[0][\"thread_id\"], rows[0][\"item_id\"]",
    "if refreshed_thread_id != thread_id:",
    'raise ApprovalDecisionError("APPROVAL_INVALID", "索引同步后审批归属变化，已拒绝裁决")',
    "item_id = refreshed_item_id",
    "thread = self._thread_for_connection(thread_id, connection)",
    "connection=connection)",
    "if len(rows) != 1:",
    'code = "APPROVAL_NOT_FOUND" if not rows else "APPROVAL_AMBIGUOUS"',
    "if thread_id in self._pending_deletion_ids():",
    'raise ApprovalDecisionError("APPROVAL_INVALID", "审批索引与会话记录不一致")',
    "if not self._valid_approval_item(item, pending_only=False):",
    'raise ApprovalDecisionError("APPROVAL_CONFLICT", "该审批已经按相反决策处理")',
    'raise ApprovalDecisionError("APPROVAL_CLOSED", "已归档会话中的审批不能裁决")',
    "if not self._valid_approval_item(item, pending_only=True):",
    "deadline = self._approval_deadline(approval)",
    "if deadline is None:",
    "if deadline <= now:",
    "return self._append_approval_decision(",
    "\"expired\", live_owner=False, connection=connection)",
    "if turn.get(\"status\") != \"running\":",
    "if turn.get(\"status\") != \"interrupted\":",
    'code = "APPROVAL_BUSY" if turn.get("status") == "running" else "APPROVAL_CLOSED"',
    "requested, live_owner=live_owner, connection=connection)",
    "def expired_pending_approvals(self, *, limit: int = 32) -> list[str]:",
    "_limit(limit, maximum=128)",
    "AND r.status='interrupted'",
)
APPEND_FRAGMENTS = (
    "def _append_approval_decision(",
    "connection: sqlite3.Connection",
    "self._approval_decision_payload(",
    "self._append_line(self.path_for(thread_id), Entry(",
    "type=\"item\", parent_id=self.last_entry_id(thread_id), payload=payload).to_dict())",
    "self._index_thread(thread_id, connection)",
)
PAYLOAD_FRAGMENTS = (
    "def _approval_decision_payload(",
    "decision: str",
    "live_owner: bool",
    "outcome = ApprovalOutcome.parse(decision)",
    "value = outcome.value",
    "approval = {**item[\"approval\"], \"decision\": value, \"decidedAt\": _now()}",
    "payload.update(revises=item[\"id\"], approval=approval)",
    "return approval, payload",
)
APPLICATION_EXTRA = (
    "expired = self.sessions.expired_pending_approvals()",
    "result = self.sessions.expire_approval(approval_id)",
    "failures[approval_id] = failures.get(approval_id, 0) + 1",
    'job["runner"].expire_approval(approval_id, outcome)',
    'job["runner"].expire_approval(approval_id, ApprovalOutcome.EXPIRED)',
    'job["runner"].expire_approval(approval_id, ApprovalOutcome.UNAVAILABLE)',
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _function(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"缺少函数 {name}")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual: Any, expected: Any, label: str) -> int:
    if actual != expected:
        raise ValueError(f"审批行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _wait(event: threading.Event, label: str) -> None:
    if not event.wait(THREAD_WAIT_SECONDS):
        raise ValueError(f"审批并发行为超时：{label}")


def _check_structures() -> tuple[int, int]:
    application = _read(APPLICATION)
    agent = _read(AGENT)
    session = _read(SESSION)
    application_tree = ast.parse(application)
    agent_tree = ast.parse(agent)
    session_tree = ast.parse(session)
    checked = 0
    checked += _expect(RESPOND_FRAGMENTS, _function(
        application_tree, application, "on_approval_respond"), "on_approval_respond")
    checked += _expect(AGENT_FRAGMENTS, agent, "agent.py")
    settle = _function(agent_tree, agent, "approval_settled")
    checked += _ordered(SETTLE_FRAGMENTS, settle, "approval_settled")
    if "wait.decision =" in settle or "wait.event.set()" in settle:
        raise ValueError("approval_settled 只能观察裁决状态，不得写入裁决或唤醒等待方")
    checked += 1
    notify = _function(application_tree, application, "_notify_runner")
    checked += _ordered(NOTIFY_ORDER, notify, "_notify_runner")
    if notify.count("self._server_approvals.pop(approval_id, None)") != 2:
        raise ValueError("_notify_runner 必须分别在复查与完成回调中移除审批映射")
    checked += 1
    if notify.count("self.server.cancel_request(request.id)") != 1:
        raise ValueError("_notify_runner 的复查分支必须且只能取消一次服务端审批请求")
    checked += 1
    if notify.count('payload["onlineDecision"] = False') != 1:
        raise ValueError("_notify_runner 的非双向通道分支必须且只能标注一次只读裁决")
    checked += 1
    early_end = notify.index("def completed")
    early = notify[notify.index('if job["runner"].approval_settled(approval_id):'):early_end]
    if any(token in early for token in ("resolve_approval", "decide_approval", "wait.decision")):
        raise ValueError("登记后复查不得把已裁决或失效状态转成执行授权")
    checked += 1
    checked += _expect(SESSION_FRAGMENTS, _function(
        session_tree, session, "decide_approval") + _function(
        session_tree, session, "expired_pending_approvals"), "session.py")
    append_decision = _function(session_tree, session, "_append_approval_decision")
    checked += _expect(APPEND_FRAGMENTS, append_decision, "_append_approval_decision")
    if "self.append(" in append_decision:
        raise ValueError("_append_approval_decision 不得在现有事务内再次调用 append")
    checked += 1
    payload = _function(session_tree, session, "_approval_decision_payload")
    checked += _expect(PAYLOAD_FRAGMENTS, payload, "_approval_decision_payload")
    checked += _expect(APPLICATION_EXTRA, application, "application.py 过期回收")
    return 3, checked


# --- 并发裁决行为检查（主干 #4886 引入） ---

def _writer_locked(store: SessionStore) -> bool:
    connection = sqlite3.connect(store.database_path, timeout=0.05, isolation_level=None)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            return True
        connection.rollback()
        return False
    finally:
        connection.close()


def _pending_approval_thread(store: SessionStore, approval_id: str, *, live_owner: bool) -> str:
    thread_id = store.create("并发审批")["id"]
    store.record_turn(thread_id, "turn-1", "running" if live_owner else "interrupted")
    arguments = {"greeting": "hi"}
    payload = {
        "kind": "toolCall",
        "toolName": "boss_hr_greet",
        "toolArguments": arguments,
        "status": "running",
        "executionState": "pending_approval",
        "turnId": "turn-1",
        "approval": {
            "approvalId": approval_id,
            "toolName": "boss_hr_greet",
            "params": arguments,
            "deadline": 4102444800,
            "description": "允许打招呼",
            "paramsDigest": approval_parameters_digest(arguments),
        },
    }
    store.append(thread_id, Entry(
        type="item", parent_id=store.last_entry_id(thread_id), payload=payload))
    return thread_id


def _decision_revisions(store: SessionStore, thread_id: str) -> list[str]:
    revisions = []
    for entry in store.read_entries(thread_id):
        payload = entry.get("payload")
        if entry.get("type") != "item" or not isinstance(payload, dict):
            continue
        approval = payload.get("approval")
        if isinstance(approval, dict) and isinstance(approval.get("decision"), str):
            revisions.append(approval["decision"])
    return revisions


def _indexed_decisions(store: SessionStore, approval_id: str) -> list[object]:
    with store._index.connection() as connection:
        return [row["decision"] for row in connection.execute(
            "SELECT decision FROM approvals WHERE approval_id=?", (approval_id,)).fetchall()]


def _race_decisions(root: Path, approval_id: str, *, first_approved: bool,
                    second_approved: bool, live_owner: bool
                    ) -> tuple[dict, dict, BaseException | None, BaseException | None,
                               list[str], list[object], bool]:
    first = SessionStore(root)
    second = SessionStore(root)
    thread_id = _pending_approval_thread(first, approval_id, live_owner=live_owner)
    entered = threading.Event()
    release = threading.Event()
    original = first._append_approval_decision

    def gated(*args, **kwargs):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("审批事务门未释放")
        return original(*args, **kwargs)

    first._append_approval_decision = gated
    first_result: dict = {}
    second_result: dict = {}
    first_error: BaseException | None = None
    second_error: BaseException | None = None

    def call_first() -> None:
        nonlocal first_result, first_error
        try:
            first_result = first.decide_approval(approval_id, first_approved, live_owner=live_owner)
        except BaseException as error:
            first_error = error

    def call_second() -> None:
        nonlocal second_result, second_error
        try:
            second_result = second.decide_approval(
                approval_id, second_approved, live_owner=live_owner)
        except BaseException as error:
            second_error = error

    first_thread = threading.Thread(target=call_first)
    second_thread = threading.Thread(target=call_second)
    first_thread.start()
    lock_held = False
    try:
        if not entered.wait(5):
            raise ValueError("首个审批裁决未进入写事务窗口")
        lock_held = _writer_locked(first)
        if not lock_held:
            raise ValueError("审批裁决未持有跨实例 SQLite 写锁")
        second_thread.start()
        time.sleep(0.15)
    finally:
        release.set()
        first_thread.join(5)
        if second_thread.ident is not None:
            second_thread.join(5)
    if first_thread.is_alive() or (second_thread.ident is not None and second_thread.is_alive()):
        raise ValueError("并发审批裁决未在期限内结束")
    return (first_result, second_result, first_error, second_error,
            _decision_revisions(first, thread_id), _indexed_decisions(first, approval_id),
            lock_held)


def _concurrency_checks() -> int:
    checked = 0
    sequence = 0
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "sessions"
        for live_owner in (True, False):
            for first_approved, second_approved in ((True, False), (False, True)):
                expected = "approve" if first_approved else "deny"
                sequence += 1
                approval_id = f"{sequence:032x}"
                result, _, first_error, second_error, revisions, indexed, lock_held = _race_decisions(
                    root, approval_id, first_approved=first_approved,
                    second_approved=second_approved, live_owner=live_owner)
                checked += _expect_value(lock_held, True, f"裁决写锁 live_owner={live_owner}")
                if first_error is not None:
                    raise ValueError(f"先提交裁决不应失败：{first_error!r}")
                checked += _expect_value(
                    (result.get("decision"), result.get("changed")), (expected, True),
                    f"先提交裁决 {expected} live_owner={live_owner}")
                checked += _expect_value(
                    isinstance(second_error, ApprovalDecisionError)
                    and second_error.code == "APPROVAL_CONFLICT",
                    True, f"相反裁决冲突 {expected} live_owner={live_owner}")
                checked += _expect_value(
                    revisions, [expected], f"唯一裁决修订 {expected} live_owner={live_owner}")
                checked += _expect_value(
                    indexed, [expected], f"唯一索引裁决 {expected} live_owner={live_owner}")
            for approved in (True, False):
                expected = "approve" if approved else "deny"
                sequence += 1
                approval_id = f"{sequence:032x}"
                result, second_result, first_error, second_error, revisions, indexed, _ = _race_decisions(
                    root, approval_id, first_approved=approved,
                    second_approved=approved, live_owner=live_owner)
                if first_error is not None or second_error is not None:
                    raise ValueError(
                        f"相同裁决重试不应失败：{first_error!r}、{second_error!r}")
                checked += _expect_value(
                    (result.get("decision"), result.get("changed")), (expected, True),
                    f"同裁决先提交 live_owner={live_owner}")
                checked += _expect_value(
                    (second_result.get("decision"), second_result.get("changed")), (expected, False),
                    f"同裁决幂等返回 live_owner={live_owner}")
                checked += _expect_value(
                    revisions, [expected], f"同裁决只写一条 live_owner={live_owner}")
                checked += _expect_value(
                    indexed, [expected], f"同裁决索引唯一 live_owner={live_owner}")
        # 陈旧索引把审批指向错误 item 时，事务内的索引同步必须恢复唯一目标。
        sequence += 1
        approval_id = f"{sequence:032x}"
        store = SessionStore(root)
        thread_id = _pending_approval_thread(store, approval_id, live_owner=True)
        with store._index.connection() as connection:
            connection.execute("UPDATE approvals SET item_id=? WHERE approval_id=?",
                               ("deadbeef", approval_id))
            connection.execute(
                "UPDATE threads SET indexed_size=-1,indexed_mtime_ns=-1 WHERE id=?",
                (thread_id,))
            connection.commit()
        result = store.decide_approval(approval_id, True, live_owner=True)
        checked += _expect_value(result.get("changed"), True, "陈旧投影裁决刷新")
        checked += _expect_value(_decision_revisions(store, thread_id), ["approve"],
                                 "陈旧投影只写一条裁决")
        checked += _expect_value(_indexed_decisions(store, approval_id), ["approve"],
                                 "陈旧投影索引裁决一致")
        # 索引同步后出现同一 approvalId 的两个条目时必须判为歧义。
        sequence += 1
        approval_id = f"{sequence:032x}"
        store = SessionStore(root)
        thread_id = _pending_approval_thread(store, approval_id, live_owner=True)
        entries = store.read_entries(thread_id)
        duplicate_payload = json.loads(json.dumps(entries[-1]["payload"], ensure_ascii=False))
        duplicate = Entry(type="item", parent_id=entries[-1]["id"], payload=duplicate_payload)
        with store.path_for(thread_id).open("ab") as handle:
            handle.write((json.dumps(duplicate.to_dict(), ensure_ascii=False,
                                     separators=(",", ":")) + "\n").encode("utf-8"))
        with store._index.connection() as connection:
            connection.execute(
                "UPDATE threads SET indexed_size=-1,indexed_mtime_ns=-1 WHERE id=?",
                (thread_id,))
            connection.commit()
        try:
            store.decide_approval(approval_id, True, live_owner=True)
        except ApprovalDecisionError as error:
            checked += _expect_value(error.code, "APPROVAL_AMBIGUOUS", "同步后重复审批")
        else:
            raise ValueError("索引同步后的重复审批必须拒绝")
        checked += _expect_value(_decision_revisions(store, thread_id), [],
                                 "重复审批不得追加裁决")
    return checked


# --- 双向审批登记竞态行为检查（分支 #4891 引入） ---

@contextmanager
def _clean_environment():
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        yield


def _server_pending(server: JsonRpcServer) -> dict[str, Any]:
    with server._pending_lock:
        return dict(server._pending)


class _Probe:
    def __init__(self, directory: str, *, timeout: float = 60.0,
                 handler_result: Callable[[], ToolResult] | None = None,
                 bidirectional: bool = True) -> None:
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
                "clientInfo": {"name": "approval-probe", "version": "1.0"},
                "protocolVersion": "0.2.0",
                "capabilities": {"bidirectionalRequests": bidirectional},
            })
            self.service.on_initialized(None)
            self.thread_id = self.service.on_thread_start({})["thread"]["id"]
            self.turn_id = "turn-approval-probe"
            self.service.sessions.record_turn(self.thread_id, self.turn_id, "running")
            self.runner = self.service.runner
            self.runner.turn_id = self.turn_id
            self.runner._cancel = threading.Event()
            self.runner.approval_timeout = timeout
            self.runner.approval_required = frozenset({"probe_write"})
            self.runner.validate_arguments = None
            self.handler_result = handler_result
            self.handler_calls: list[dict[str, Any]] = []
            self.handler_decisions: list[str | None] = []
            self.handler_entered = threading.Event()
            self.handler_release = threading.Event()
            self.block_handler = False
            self.runner.handlers = {**self.runner.handlers, "probe_write": self._handle}
            self.job = {"threadId": self.thread_id, "turnId": self.turn_id, "runner": self.runner}
            self.runner.notify = lambda method, payload=None: self.service._notify_runner(
                self.job, method, payload)
        except Exception:
            self.service.close()
            raise

    def _handle(self, _bridge: Any, arguments: dict[str, Any]) -> ToolResult:
        self.handler_calls.append(dict(arguments))
        current = next((item for item in reversed(
            self.service.sessions.read_items(self.thread_id))
            if item.get("kind") == "toolCall"), {})
        self.handler_decisions.append((current.get("approval") or {}).get("decision"))
        if self.block_handler:
            self.handler_entered.set()
            if not self.handler_release.wait(THREAD_WAIT_SECONDS):
                raise RuntimeError("工具处理器等待超时")
        if self.handler_result is not None:
            return self.handler_result()
        return ToolResult(ok=True, command="probe_write", data={"ok": True})

    def execute(self) -> Any:
        return self.runner.execute_tool(
            self.thread_id, "probe_write", {"value": "probe"}, call_id="call-probe")

    def final_item(self) -> dict[str, Any]:
        return next(item for item in reversed(self.service.sessions.read_items(self.thread_id))
                    if item.get("kind") == "toolCall")

    def pending_state(self) -> tuple[int, dict[str, str], int, int]:
        pending = _server_pending(self.server)
        return (len(pending), dict(self.service._server_approvals),
                len(self.runner._pending_approvals),
                len(self.service.on_approval_list(None)["approvals"]))

    def close(self) -> None:
        self.runner._cancel.set()
        self.service.close()


def _start_tool(probe: _Probe) -> tuple[threading.Thread, dict[str, Any]]:
    outcome: dict[str, Any] = {}

    def execute() -> None:
        try:
            outcome["result"] = probe.execute()
        except BaseException as error:
            outcome["error"] = error

    thread = threading.Thread(target=execute, name="approval-probe", daemon=True)
    thread.start()
    return thread, outcome


def _finish_tool(thread: threading.Thread, outcome: dict[str, Any], label: str) -> Any:
    thread.join(THREAD_WAIT_SECONDS)
    if thread.is_alive():
        raise ValueError(f"审批行为超时：{label}未在期限内结束")
    if "error" in outcome:
        error = outcome["error"]
        raise ValueError(f"审批行为异常：{label}抛出 {type(error).__name__}: {error}")
    return outcome["result"]


def _execute(probe: _Probe, label: str) -> Any:
    thread, outcome = _start_tool(probe)
    thread.join(THREAD_WAIT_SECONDS)
    if thread.is_alive():
        with probe.runner._approval_lock:
            approval_ids = tuple(probe.runner._pending_approvals)
        for approval_id in approval_ids:
            probe.runner.expire_approval(approval_id)
        probe.runner.interrupt()
        thread.join(THREAD_WAIT_SECONDS)
        raise ValueError(f"审批行为超时：{label}未在期限内结束")
    if "error" in outcome:
        error = outcome["error"]
        raise ValueError(f"审批行为异常：{label}抛出 {type(error).__name__}: {error}")
    return outcome["result"]


def _before_registration_decision() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            probe.block_handler = True
            visible = threading.Event()
            release_write = threading.Event()
            frames: list[dict[str, Any]] = []
            original_write = probe.server._write

            def blocked_write(frame: dict[str, Any]) -> None:
                original_write(frame)
                if frame.get("method") == "item/tool/requestApproval":
                    frames.append(frame)
                    visible.set()
                    if not release_write.wait(THREAD_WAIT_SECONDS):
                        raise RuntimeError("服务端审批写帧等待超时")

            probe.server._write = blocked_write
            thread, outcome = _start_tool(probe)
            try:
                _wait(visible, "服务端审批请求写出")
                frame = frames[0]
                approval_id = frame["params"]["approvalId"]
                request_id = frame["id"]
                pending = _server_pending(probe.server)
                checked += _expect_value(set(pending), {request_id}, "登记前服务端 pending")
                request_future = pending[request_id][0]
                checked += _expect_value(dict(probe.service._server_approvals), {}, "登记前审批映射")
                checked += _expect_value("onlineDecision" in frame["params"], False, "双向审批事件不加只读标记")
                checked += _expect_value(probe.runner.approval_settled(approval_id), False, "登记前未裁决")
                checked += _expect_value(len(probe.runner._pending_approvals), 1, "登记前等待项")
                checked += _expect_value(
                    len(probe.service.on_approval_list(None)["approvals"]), 1, "登记前持久待审批")
                checked += _expect_value(probe.handler_calls, [], "登记前未执行工具")
                answer = probe.service.on_approval_respond(
                    {"approvalId": approval_id, "approved": True})
                checked += _expect_value(answer, {
                    "approvalId": approval_id, "approved": True, "accepted": True,
                    "durable": True, "executionPending": True,
                }, "登记前裁决回执")
                checked += _expect_value(probe.handler_calls, [], "裁决后等待服务端请求")
                checked += _expect_value(probe.runner.approval_settled(approval_id), True, "登记前已裁决")
                checked += _expect_value(request_future.done(), False, "登记前尚未取消服务端请求")
                release_write.set()
                _wait(probe.handler_entered, "已裁决审批进入工具处理器")
                checked += _expect_value(_server_pending(probe.server), {}, "登记后复查立即取消请求")
                checked += _expect_value(dict(probe.service._server_approvals), {}, "登记后复查清理映射")
                checked += _expect_value(request_future.done(), True, "登记后取消已完成 Future")
                checked += _expect_value(
                    isinstance(request_future.exception(), ConnectionError), True, "登记后取消异常")
                checked += _expect_value(len(probe.handler_calls), 1, "批准后只执行一次工具")
                probe.handler_release.set()
                result = _finish_tool(thread, outcome, "登记前裁决")
                checked += _expect_value(result.is_error, False, "登记前批准成功")
                checked += _expect_value(probe.handler_decisions, ["approve"], "执行前已持久批准")
                final = probe.final_item()
                checked += _expect_value(
                    (final.get("executionState"), (final.get("approval") or {}).get("decision")),
                    ("completed", "approve"), "登记前裁决终态")
                checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "登记前裁决后无泄漏")
            finally:
                release_write.set()
                probe.handler_release.set()
                thread.join(THREAD_WAIT_SECONDS)
        finally:
            probe.close()
    return checked


def _after_registration_decision() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            entered = threading.Event()
            release = threading.Event()
            original_settled = probe.runner.approval_settled

            def gated_settled(approval_id: str) -> bool:
                entered.set()
                if not release.wait(THREAD_WAIT_SECONDS):
                    raise RuntimeError("审批复查等待超时")
                return original_settled(approval_id)

            probe.runner.approval_settled = gated_settled
            thread, outcome = _start_tool(probe)
            try:
                _wait(entered, "登记映射后的复查")
                pending = _server_pending(probe.server)
                mapping = dict(probe.service._server_approvals)
                checked += _expect_value(len(pending), 1, "登记后服务端 pending")
                checked += _expect_value(len(mapping), 1, "登记后审批映射")
                approval_id, request_id = next(iter(mapping.items()))
                checked += _expect_value(set(pending), {request_id}, "映射与 pending 对应")
                request_future = pending[request_id][0]
                checked += _expect_value(probe.handler_calls, [], "登记后未自动授权")
                answer = probe.service.on_approval_respond(
                    {"approvalId": approval_id, "approved": True})
                checked += _expect_value(answer, {
                    "approvalId": approval_id, "approved": True, "accepted": True,
                    "durable": True, "executionPending": True,
                }, "登记后裁决回执")
                checked += _expect_value(dict(probe.service._server_approvals), {}, "裁决立即消费映射")
                checked += _expect_value(_server_pending(probe.server), {}, "裁决立即取消请求")
                checked += _expect_value(request_future.done(), True, "登记后取消已完成 Future")
                checked += _expect_value(
                    isinstance(request_future.exception(), ConnectionError), True, "登记后取消异常")
                checked += _expect_value(probe.handler_calls, [], "复查放行前不执行工具")
                duplicate = probe.service.on_approval_respond(
                    {"approvalId": approval_id, "approved": True})
                checked += _expect_value(duplicate, {
                    "approvalId": approval_id, "approved": True, "accepted": True,
                    "executed": None, "recovered": True, "executionState": "approved",
                    "status": "running",
                }, "相同重复裁决")
                try:
                    probe.service.on_approval_respond(
                        {"approvalId": approval_id, "approved": False})
                except RpcError as error:
                    checked += _expect_value(
                        (error.code, str(error), error.data),
                        (-32004, "该审批已经按相反决策处理",
                         {"code": "APPROVAL_CONFLICT", "approvalId": approval_id}),
                        "相反重复裁决")
                else:
                    raise ValueError("审批行为变化 相反重复裁决：期望 RpcError，实际返回")
                release.set()
                result = _finish_tool(thread, outcome, "登记后裁决")
                checked += _expect_value(result.is_error, False, "登记后批准成功")
                checked += _expect_value(len(probe.handler_calls), 1, "登记后只执行一次工具")
                final = probe.final_item()
                checked += _expect_value(
                    (final.get("executionState"), (final.get("approval") or {}).get("decision")),
                    ("completed", "approve"), "登记后裁决终态")
                checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "登记后裁决无泄漏")
                events = probe.service.sessions.events_after(
                    "0", methods=["approval/decided"])
                checked += _expect_value(
                    len(events["events"]), 1, "重复裁决不重复发出 approval/decided")
            finally:
                release.set()
                thread.join(THREAD_WAIT_SECONDS)
        finally:
            probe.close()
    return checked


def _immediate_approval() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            requests: list[Any] = []
            original_request = probe.server.request

            def immediate_request(method: str, params: dict[str, Any], *,
                                  timeout: float = 300) -> Any:
                request = original_request(method, params, timeout=timeout)
                if method == "item/tool/requestApproval":
                    requests.append(request)
                    probe.server._receive_response({
                        "jsonrpc": "2.0", "id": request.id, "result": {"approved": True},
                    })
                return request

            probe.server.request = immediate_request
            result = _execute(probe, "立即回应批准")
            checked += _expect_value(result.is_error, False, "立即批准成功")
            checked += _expect_value(probe.handler_calls, [{"value": "probe"}], "立即批准执行工具")
            checked += _expect_value(probe.handler_decisions, ["approve"], "回调登记前已回应并持久化")
            final = probe.final_item()
            checked += _expect_value(
                (final.get("executionState"), (final.get("approval") or {}).get("decision")),
                ("completed", "approve"), "立即批准终态")
            checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "立即批准无泄漏")
            checked += _expect_value(len(requests), 1, "立即回应只有一个服务端请求")
            checked += _expect_value(requests[0].future.result(), {"approved": True}, "立即回应结果")
        finally:
            probe.close()
    return checked


def _immediate_rejection() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            original_request = probe.server.request

            def immediate_request(method: str, params: dict[str, Any], *,
                                  timeout: float = 300) -> Any:
                request = original_request(method, params, timeout=timeout)
                if method == "item/tool/requestApproval":
                    probe.server._receive_response({
                        "jsonrpc": "2.0", "id": request.id, "result": {"approved": False},
                    })
                return request

            probe.server.request = immediate_request
            result = _execute(probe, "立即回应拒绝")
            checked += _expect_value(result.is_error, True, "立即拒绝未执行工具")
            checked += _expect_value(probe.handler_calls, [], "立即拒绝不调用处理器")
            final = probe.final_item()
            checked += _expect_value(
                (final.get("errorCode"), final.get("executionState"),
                 (final.get("approval") or {}).get("decision")),
                ("NOT_APPROVED", "not_approved", "deny"), "立即拒绝终态")
            checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "立即拒绝无泄漏")
        finally:
            probe.close()
    return checked


def _immediate_invalid_or_cancel() -> int:
    checked = 0
    cases = (
        ("无效响应", {"approved": "yes"}, False),
        ("客户端取消", None, True),
    )
    for label, payload, cancel in cases:
        with tempfile.TemporaryDirectory() as directory, _clean_environment():
            probe = _Probe(directory)
            try:
                original_request = probe.server.request

                def immediate_request(method: str, params: dict[str, Any], *,
                                      timeout: float = 300, payload=payload,
                                      cancel=cancel) -> Any:
                    request = original_request(method, params, timeout=timeout)
                    if method == "item/tool/requestApproval":
                        if cancel:
                            probe.server.cancel_request(
                                request.id, ConnectionError("客户端连接已断开"))
                        else:
                            probe.server._receive_response({
                                "jsonrpc": "2.0", "id": request.id, "result": payload,
                            })
                    return request

                probe.server.request = immediate_request
                result = _execute(probe, f"立即{label}")
                checked += _expect_value(result.is_error, True, f"立即{label}失败")
                checked += _expect_value(probe.handler_calls, [], f"立即{label}不执行工具")
                final = probe.final_item()
                checked += _expect_value(
                    (final.get("errorCode"), final.get("executionState"),
                     (final.get("approval") or {}).get("decision")),
                    ("APPROVAL_UNAVAILABLE", "not_executed", "unavailable"), f"立即{label}终态")
                checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), f"立即{label}无泄漏")
            finally:
                probe.close()
    return checked


def _timeout_and_interrupt() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory, timeout=0)
        try:
            result = _execute(probe, "审批超时")
            checked += _expect_value(result.is_error, True, "审批超时未执行")
            checked += _expect_value(probe.handler_calls, [], "审批超时不调用处理器")
            final = probe.final_item()
            checked += _expect_value(
                (final.get("errorCode"), final.get("executionState"),
                 (final.get("approval") or {}).get("decision")),
                ("APPROVAL_EXPIRED", "not_executed", "expired"), "审批超时终态")
            checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "审批超时无泄漏")
        finally:
            probe.close()

    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        try:
            visible = threading.Event()
            release_write = threading.Event()
            original_write = probe.server._write

            def blocked_write(frame: dict[str, Any]) -> None:
                original_write(frame)
                if frame.get("method") == "item/tool/requestApproval":
                    visible.set()
                    if not release_write.wait(THREAD_WAIT_SECONDS):
                        raise RuntimeError("中断审批写帧等待超时")

            probe.server._write = blocked_write
            thread, outcome = _start_tool(probe)
            try:
                _wait(visible, "中断前服务端审批请求写出")
                probe.runner.interrupt()
                release_write.set()
                result = _finish_tool(thread, outcome, "审批等待中取消")
                checked += _expect_value(result.is_error, True, "取消审批未执行")
                checked += _expect_value(probe.handler_calls, [], "取消审批不调用处理器")
                final = probe.final_item()
                checked += _expect_value(
                    (final.get("errorCode"), final.get("executionState"),
                     (final.get("approval") or {}).get("decision")),
                    ("CANCELLED", "not_executed", "cancelled"), "取消审批终态")
                checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "取消审批无泄漏")
            finally:
                release_write.set()
                thread.join(THREAD_WAIT_SECONDS)
        finally:
            probe.close()
    return checked


def _outcome_unknown() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(
            directory,
            handler_result=lambda: ToolResult(
                ok=False, command="probe_write",
                error={"code": "TOOL_TIMEOUT", "message": "工具结果未知"}))
        try:
            original_request = probe.server.request

            def immediate_request(method: str, params: dict[str, Any], *,
                                  timeout: float = 300) -> Any:
                request = original_request(method, params, timeout=timeout)
                if method == "item/tool/requestApproval":
                    probe.server._receive_response({
                        "jsonrpc": "2.0", "id": request.id, "result": {"approved": True},
                    })
                return request

            probe.server.request = immediate_request
            result = _execute(probe, "结果未知")
            checked += _expect_value(result.is_error, True, "结果未知保持工具失败")
            checked += _expect_value(len(probe.handler_calls), 1, "结果未知只执行一次")
            checked += _expect_value(probe.handler_decisions, ["approve"], "结果未知前已批准")
            final = probe.final_item()
            checked += _expect_value(
                (final.get("status"), final.get("executionState"), final.get("errorCode"),
                 (final.get("approval") or {}).get("decision")),
                ("failed", "outcome_unknown", "TOOL_TIMEOUT", "approve"), "结果未知终态")
            checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "结果未知无泄漏")
        finally:
            probe.close()
    return checked


def _non_bidirectional_approval() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory, bidirectional=False)
        try:
            emitted: list[tuple[str, dict[str, Any]]] = []
            original_emit = probe.service.events.emit

            def capture(method: str, params: dict | None = None, **kwargs: Any) -> dict[str, Any]:
                event = original_emit(method, params, **kwargs)
                emitted.append((method, event))
                return event

            probe.service.events.emit = capture
            thread, outcome = _start_tool(probe)
            try:
                deadline = time.monotonic() + THREAD_WAIT_SECONDS
                frame: dict[str, Any] | None = None
                while time.monotonic() < deadline:
                    notices = [event for method, event in emitted if method == "approval/requested"]
                    if notices:
                        frame = notices[0]
                        break
                    if not thread.is_alive():
                        break
                    time.sleep(0.01)
                if frame is None:
                    raise ValueError("审批行为超时：非双向审批通知未发出")
                params = frame["params"]
                approval_id = params["approvalId"]
                checked += _expect_value(params.get("onlineDecision"), False, "非双向审批标记只读")
                checked += _expect_value(
                    len([method for method, _event in emitted if method == "approval/requested"]),
                    1, "非双向审批只发一条通知")
                checked += _expect_value(_server_pending(probe.server), {}, "非双向不建服务端请求")
                checked += _expect_value(dict(probe.service._server_approvals), {}, "非双向不登记映射")
                with probe.runner._approval_lock:
                    pending_ids = tuple(probe.runner._pending_approvals)
                checked += _expect_value(pending_ids, (approval_id,), "非双向等待本地裁决")
                answer = probe.service.on_approval_respond(
                    {"approvalId": approval_id, "approved": True})
                checked += _expect_value(answer, {
                    "approvalId": approval_id, "approved": True, "accepted": True,
                    "durable": True, "executionPending": True,
                }, "非双向审批经 RPC 裁决回执")
                result = _finish_tool(thread, outcome, "非双向审批")
                checked += _expect_value(result.is_error, False, "非双向审批经 RPC 后执行")
                checked += _expect_value(len(probe.handler_calls), 1, "非双向审批只执行一次")
                final = probe.final_item()
                checked += _expect_value(
                    ((final.get("approval") or {}).get("decision"), final.get("status")),
                    ("approve", "completed"), "非双向审批终态")
                checked += _expect_value(probe.pending_state(), (0, {}, 0, 0), "非双向审批无泄漏")
            finally:
                probe.runner._cancel.set()
                if thread.is_alive():
                    probe.runner.interrupt()
                    thread.join(THREAD_WAIT_SECONDS)
        finally:
            probe.close()
    return checked


def _corrupt_deadline_checks() -> int:
    checked = 0
    missing = object()
    corrupt_values = (("缺键", missing), ("非数值", "boom"), ("inf", float("inf")),
                      ("nan", float("nan")), ("bool", True))
    checked += _expect_value(SessionStore._approval_deadline({"deadline": 4102444800}),
                             4102444800.0, "deadline 守卫：合法值转为 float")
    for label, value in corrupt_values:
        payload_approval: dict[str, Any] = {"deadline": value}
        if value is missing:
            payload_approval = {}
        checked += _expect_value(SessionStore._approval_deadline(payload_approval), None,
                                 f"deadline 守卫：{label}返回 None")
        checked += _expect_value(SessionStore._approval_deadline(None), None,
                                 f"deadline 守卫：None 审批返回 None")

        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(Path(directory) / "sessions")
            approval_id = f"{abs(hash(label)):032x}"[:32]
            thread_id = _pending_approval_thread(store, approval_id, live_owner=True)
            entries = copy.deepcopy(store.read_entries(thread_id))
            for entry in entries:
                if entry.get("type") != "item":
                    continue
                approval = entry["payload"]["approval"]
                if value is missing:
                    approval.pop("deadline", None)
                else:
                    approval["deadline"] = value
            with patch.object(store, "read_entries", return_value=entries):
                with store._lock, store._index.transaction() as connection:
                    connection.execute("DELETE FROM threads WHERE id=?", (thread_id,))
                    connection.execute("DELETE FROM approvals WHERE thread_id=?", (thread_id,))
                    try:
                        store._index_thread(thread_id, connection)
                    except (KeyError, TypeError) as error:
                        raise ValueError(f"损坏审批 {label} 索引抛出裸 {type(error).__name__}") from error
                with store._index.connection() as connection:
                    indexed = connection.execute(
                        "SELECT approval_id FROM approvals WHERE thread_id=?",
                        (thread_id,)).fetchall()
                checked += _expect_value(list(indexed), [], f"损坏审批 {label} 不写入审批索引")
                try:
                    store.decide_approval(approval_id, True)
                except ApprovalDecisionError as error:
                    checked += _expect_value(error.code, "APPROVAL_NOT_FOUND",
                                             f"损坏审批 {label} 优雅拒绝")
                except (KeyError, TypeError) as error:
                    raise ValueError(
                        f"损坏审批 {label} 裁决抛出裸 {type(error).__name__}") from error
                else:
                    raise ValueError(f"损坏审批 {label} 不应裁决成功")
                try:
                    store.recover()
                except (KeyError, TypeError) as error:
                    raise ValueError(
                        f"损坏审批 {label} 启动恢复抛出裸 {type(error).__name__}") from error
            if value in (missing, "boom", True):
                final = next(item for item in reversed(store.read_items(thread_id))
                             if item.get("kind") == "toolCall")
                checked += _expect_value(
                    (final.get("status"), (final.get("approval") or {}).get("decision")),
                    ("failed", "expired"), f"损坏审批 {label} 启动恢复按失效结算")

    # 合法待决审批的裁决与过期结算不受损坏守卫影响，事件顺序保持不变。
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        approve_id = "1" * 32
        thread_id = _pending_approval_thread(store, approve_id, live_owner=True)
        store._sync_thread(thread_id)
        approved = store.decide_approval(approve_id, True, live_owner=True)
        checked += _expect_value(
            (approved.get("decision"), approved.get("changed")), ("approve", True),
            "合法审批：正常批准")
        checked += _expect_value(_decision_revisions(store, thread_id), ["approve"],
                                 "合法审批：批准修订顺序")
        expire_id = "2" * 32
        expire_thread = store.create("过期审批")["id"]
        store.record_turn(expire_thread, "turn-1", "running")
        arguments = {"greeting": "hi"}
        expire_payload = {
            "kind": "toolCall", "toolName": "boss_hr_greet", "toolArguments": arguments,
            "status": "running", "executionState": "pending_approval", "turnId": "turn-1",
            "approval": {
                "approvalId": expire_id, "toolName": "boss_hr_greet", "params": arguments,
                "deadline": 1.0, "description": "允许打招呼",
                "paramsDigest": approval_parameters_digest(arguments),
            },
        }
        store.append(expire_thread, Entry(
            type="item", parent_id=store.last_entry_id(expire_thread), payload=expire_payload))
        store._sync_thread(expire_thread)
        expired = store.decide_approval(expire_id, True)
        checked += _expect_value(
            (expired.get("decision"), expired.get("changed")), ("expired", True),
            "合法审批：到期过期结算")
        checked += _expect_value(_decision_revisions(store, expire_thread), ["expired"],
                                 "合法审批：过期修订顺序")
        with store._index.connection() as connection:
            indexed = connection.execute(
                "SELECT decision FROM approvals WHERE approval_id=?", (expire_id,)).fetchall()
        checked += _expect_value([row["decision"] for row in indexed], ["expired"],
                                 "合法审批：过期索引一致")
    return checked


def _missing_result_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        probe = _Probe(directory)
        thread: threading.Thread | None = None
        try:
            with patch.object(probe.service.sessions, "decide_approval", return_value=None):
                try:
                    probe.service.on_approval_respond(
                        {"approvalId": "f" * 32, "approved": True})
                except RpcError as error:
                    checked += _expect_value(
                        (error.code, error.data),
                        (-32004, {"code": "APPROVAL_INVALID", "approvalId": "f" * 32}),
                        "非在线裁决返回 None：优雅拒绝")
                except TypeError as error:
                    raise ValueError("非在线裁决返回 None 不应抛 TypeError") from error
                else:
                    raise ValueError("非在线裁决返回 None 应优雅拒绝")
            thread, outcome = _start_tool(probe)
            deadline = time.monotonic() + THREAD_WAIT_SECONDS
            while not probe.runner._pending_approvals and time.monotonic() < deadline:
                time.sleep(0.01)
            pending = tuple(probe.runner._pending_approvals)
            if len(pending) != 1:
                raise ValueError("在线审批未进入等待态")
            approval_id = pending[0]
            with patch.object(probe.service.sessions, "decide_approval", return_value=None):
                try:
                    probe.service.on_approval_respond(
                        {"approvalId": approval_id, "approved": True})
                except RpcError as error:
                    checked += _expect_value(
                        (error.code, error.data),
                        (-32004, {"code": "APPROVAL_INVALID", "approvalId": approval_id}),
                        "在线裁决返回 None：优雅拒绝")
                except TypeError as error:
                    raise ValueError("在线裁决返回 None 不应抛 TypeError") from error
                else:
                    raise ValueError("在线裁决返回 None 应优雅拒绝")
            checked += _expect_value(probe.handler_calls, [], "裁决返回 None 不执行工具")
        finally:
            probe.close()
            if thread is not None:
                thread.join(THREAD_WAIT_SECONDS)
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        approval_id = "e" * 32
        thread_id = _pending_approval_thread(store, approval_id, live_owner=False)
        store._sync_thread(thread_id)
        checked += _expect_value(
            store.decide_approval(approval_id, True, expire_only=True), None,
            "expire_only 未到期仍返回 None")
        checked += _expect_value(_decision_revisions(store, thread_id), [],
                                 "expire_only 未到期不追加修订")
    return checked


def _registration_checks() -> int:
    return sum((
        _non_bidirectional_approval(),
        _before_registration_decision(),
        _after_registration_decision(),
        _immediate_approval(),
        _immediate_rejection(),
        _immediate_invalid_or_cancel(),
        _timeout_and_interrupt(),
        _outcome_unknown(),
        _corrupt_deadline_checks(),
        _missing_result_checks(),
    ))


def _check_documentation(modules: int, structures: int, behaviors: int) -> None:
    docs = _read(DOCS)
    marker = "### `check_approval.py`"
    start = docs.find(marker)
    if start < 0:
        raise ValueError(f"{DOCS} 缺少 check_approval.py 章节")
    end = docs.find("\n### ", start + len(marker))
    section = docs[start:end if end >= 0 else None]
    summary = f"共 {structures} 项结构、{behaviors} 项行为"
    if summary not in section:
        raise ValueError(f"{DOCS} 需说明 check_approval.py 检查 {summary}")
    for required in ("approval_settled", "映射登记前", "映射登记后", "立即回应"):
        if required not in section:
            raise ValueError(f"{DOCS} 的 check_approval.py 章节缺少：{required}")
    if f"{modules} 个模块" not in section:
        raise ValueError(f"{DOCS} 的 check_approval.py 章节缺少模块数：{modules} 个模块")


def check_approval() -> tuple[int, int, int]:
    modules, structures = _check_structures()
    behaviors = _concurrency_checks() + _registration_checks()
    _check_documentation(modules, structures, behaviors)
    return modules, structures, behaviors


def main() -> int:
    try:
        modules, structures, behaviors = check_approval()
    except (ValueError, SyntaxError) as error:
        print(f"审批裁决边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批裁决边界一致：{modules} 个模块、{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
