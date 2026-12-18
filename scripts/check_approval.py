#!/usr/bin/env python3
"""核对审批裁决的字段、归属与过期边界，成功时输出核对项数量。"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
APPLICATION = "harness/src/boss_harness/application.py"
AGENT = "harness/src/boss_harness/agent.py"
SESSION = "harness/src/boss_harness/session.py"
sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import (  # noqa: E402
    ApprovalDecisionError,
    Entry,
    SessionStore,
    approval_parameters_digest,
)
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
    'else "approve" if approved else "deny"',
    "wait.event.set()",
    "if wait is not None and wait.decision is None:",
    'wait.decision = "expired"',
    "remaining = wait.deadline - time.monotonic()",
    "wait.event.wait(min(0.2, remaining))",
    "self._pending_approvals.clear()",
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
    "if approval[\"deadline\"] <= now:",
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
    "approval = {**item[\"approval\"], \"decision\": decision, \"decidedAt\": _now()}",
    "payload.update(revises=item[\"id\"], approval=approval)",
    "return approval, payload",
)
APPLICATION_EXTRA = (
    "expired = self.sessions.expired_pending_approvals()",
    "result = self.sessions.expire_approval(approval_id)",
    "failures[approval_id] = failures.get(approval_id, 0) + 1",
    'job["runner"].expire_approval(approval_id)',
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


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"审批并发行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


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


def _behavior_checks() -> int:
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


def check_approval() -> tuple[int, int, int]:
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
    return 3, checked, _behavior_checks()


def main() -> int:
    try:
        modules, guards, behaviors = check_approval()
    except (ValueError, SyntaxError) as error:
        print(f"审批裁决边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批裁决边界一致：{modules} 个模块、{guards} 项字段与归属防护、{behaviors} 项并发行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
