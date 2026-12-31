#!/usr/bin/env python3
"""对照会话元数据更新与归档的字段、上限与幂等口径。

`_validate_changes` 把 `project_id` 规范化为 `projectId` 并按七个字段的白名单
逐个校验；`update_thread` 只在非空时追加 `thread_info` 记录；`archive_thread`
在同一跨实例写事务内重新核对归档状态，把未裁决的待审批标记为 `expired` 后写入
`{"archived": true}`，重复归档幂等；`unarchive_thread` 只在已归档时写记录。
本脚本在临时目录构造 `SessionStore`，覆盖更新、字段边界、归档待审批结算、无效
审批跳过、双实例归档与归档 / 裁决竞争顺序，并扫描源码；不访问网络、模型或招聘
平台。
"""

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
SESSION = "harness/src/boss_harness/session.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import (  # noqa: E402
    REASONING_EFFORTS,
    ApprovalDecisionError,
    Entry,
    SessionStore,
    approval_parameters_digest,
)

VALIDATE_ORDER = (
    "def _validate_changes(changes: dict) -> dict:",
    "changes = dict(changes)",
    'if "project_id" in changes:',
    'if "projectId" in changes:',
    'raise ValueError("projectId 不可重复提供")',
    'changes["projectId"] = changes.pop("project_id")',
    'if set(changes) - {"title", "projectId", "provider", "model", "cwd", "toolPolicy", "reasoningEffort"}:',
    'raise ValueError("会话元数据包含不支持的更新字段")',
    "for key, value in changes.items():",
    'if key == "toolPolicy" and (not isinstance(value, str) or value not in {"readOnly", "approval"}):',
    'raise ValueError("toolPolicy 必须是 readOnly 或 approval")',
    'if key == "reasoningEffort" and value is not None and value not in REASONING_EFFORTS:',
    'raise ValueError("reasoningEffort 档位无效")',
    'if key == "title" and (not isinstance(value, str) or len(value) > MAX_THREAD_TITLE_CHARS):',
    'if key == "provider" and (not isinstance(value, str) or not value',
    "or len(value) > 64 or any(char.isspace() for char in value)):",
    'raise ValueError("provider 必须是非空 provider id")',
    'if key in {"projectId", "cwd"} and value is not None and not isinstance(value, str):',
    'if key == "projectId" and isinstance(value, str) and len(value) > MAX_PROJECT_ID_CHARS:',
    'if key == "model" and value is not None and not isinstance(value, (str, dict)):',
    'raise ValueError("model 必须是字符串、对象或 null")',
    "_json(changes)",
    "return changes",
)
UPDATE_ORDER = (
    "def update_thread(self, thread_id: str, **changes: Any) -> dict:",
    "changes = self._validate_changes(changes)",
    "if changes:",
    'self.append(thread_id, Entry(type="thread_info", parent_id=self.last_entry_id(thread_id), payload=changes))',
    "return self.get_thread(thread_id)",
)
ARCHIVE_ORDER = (
    "def archive_thread(self, thread_id: str) -> dict:",
    "with self._lock, self._index.transaction() as connection:",
    "self._index_thread(thread_id, connection)",
    "thread = self._thread_for_connection(thread_id, connection)",
    'if not thread["archived"]:',
    "entries = self.read_entries(thread_id)",
    'parent_id = entries[-1]["id"] if entries else None',
    "for item in self._project_items(thread_id, entries):",
    'approval = item.get("approval")',
    'if (item.get("executionState") == "pending_approval"',
    'and isinstance(approval, dict) and not approval.get("decision")',
    "and self._valid_approval_item(item, pending_only=False)):",
    "_, payload = self._approval_decision_payload(",
    'item, "expired", live_owner=False)',
    "revision = Entry(type=\"item\", parent_id=parent_id, payload=payload)",
    "self._append_line(self.path_for(thread_id), revision.to_dict())",
    "parent_id = revision.id",
    "audit_entries = self._approval_audit_entries(",
    "entries, item, ApprovalOutcome.EXPIRED)",
    "for audit_entry in audit_entries:",
    "audit_entry.parent_id = parent_id",
    "self._append_line(self.path_for(thread_id), audit_entry.to_dict())",
    "parent_id = audit_entry.id",
    "archive_entry = Entry(type=\"thread_info\", parent_id=parent_id,",
    'payload={"archived": True})',
    "self._append_line(self.path_for(thread_id), archive_entry.to_dict())",
    "self._index_thread(thread_id, connection)",
    "thread = self._thread_for_connection(thread_id, connection)",
    "return thread",
)
UNARCHIVE_ORDER = (
    "def unarchive_thread(self, thread_id: str) -> dict:",
    'if self.get_thread(thread_id)["archived"]:',
    'payload={"archived": False}',
    "return self.get_thread(thread_id)",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _method(tree: ast.Module, source: str, class_name: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"缺少 {class_name}.{name}")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_error(action, message: str, label: str) -> None:
    try:
        action()
    except ValueError as error:
        if message not in str(error):
            raise ValueError(f"{label} 错误信息变化：{error}") from None
        return
    raise ValueError(f"{label} 必须被拒绝")


def _pending_item(store: SessionStore, thread_id: str, approval_id: str) -> Entry:
    arguments = {"greeting": "hi"}
    payload = {
        "kind": "toolCall",
        "toolName": "boss_hr_greet",
        "toolArguments": arguments,
        "status": "running",
        "executionState": "pending_approval",
        "turnId": "turn-1",
        "approval": {"approvalId": approval_id, "toolName": "boss_hr_greet",
                     "params": arguments, "deadline": 4102444800,
                     "description": "允许打招呼",
                     "paramsDigest": approval_parameters_digest(arguments)},
    }
    return store.append(thread_id, Entry(type="item",
                                         parent_id=store.last_entry_id(thread_id), payload=payload))


def _add_turn(store: SessionStore, thread_id: str, status: str) -> None:
    store.record_turn(thread_id, "turn-1", status)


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


def _archive_events(store: SessionStore, thread_id: str) -> list[bool]:
    return [entry["payload"]["archived"] for entry in store.read_entries(thread_id)
            if entry.get("type") == "thread_info"
            and isinstance(entry.get("payload"), dict)
            and "archived" in entry["payload"]]


def _run_gated(gate_target, gated_method: str, *,
               first, second) -> tuple[dict, list[BaseException], bool]:
    entered = threading.Event()
    release = threading.Event()
    original = getattr(gate_target, gated_method)

    def gated(*args, **kwargs):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("归档并发事务门未释放")
        return original(*args, **kwargs)

    setattr(gate_target, gated_method, gated)
    results: dict = {}
    errors: list[BaseException] = []

    def run(name: str, action) -> None:
        try:
            results[name] = action()
        except BaseException as error:
            errors.append(error)

    first_thread = threading.Thread(target=run, args=("first", first))
    second_thread = threading.Thread(target=run, args=("second", second))
    first_thread.start()
    lock_held = False
    try:
        if not entered.wait(5):
            raise ValueError("首个归档事务未进入写事务窗口")
        lock_held = _writer_locked(gate_target)
        if not lock_held:
            raise ValueError("归档未持有跨实例 SQLite 写锁")
        second_thread.start()
        time.sleep(0.15)
    finally:
        release.set()
        first_thread.join(5)
        if second_thread.ident is not None:
            second_thread.join(5)
    if first_thread.is_alive() or (second_thread.ident is not None and second_thread.is_alive()):
        raise ValueError("并发归档未在期限内结束")
    return results, errors, lock_held


def _concurrency_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "sessions"
        for live_owner in (True, False):
            first = SessionStore(root)
            second = SessionStore(root)
            thread_id = first.create("并发归档")["id"]
            _add_turn(first, thread_id, "running" if live_owner else "interrupted")
            approval_id = ("a" if live_owner else "b") + "1" * 31
            _pending_item(first, thread_id, approval_id)
            results, errors, lock_held = _run_gated(
                first, "_index_thread",
                first=lambda: first.archive_thread(thread_id),
                second=lambda: second.archive_thread(thread_id))
            if errors:
                raise ValueError(f"双实例归档不应失败：{errors!r}")
            if not lock_held:
                raise ValueError("归档未持有跨实例 SQLite 写锁")
            checked += 1
            if results["first"]["archived"] is not True or results["second"]["archived"] is not True:
                raise ValueError("双实例归档必须都返回已归档状态")
            checked += 1
            if _decision_revisions(first, thread_id) != ["expired"]:
                raise ValueError("双实例归档只能写入一条 expired 裁决")
            checked += 1
            if _archive_events(first, thread_id) != [True]:
                raise ValueError("双实例归档只能写入一条归档记录")
            checked += 1
        for order in ("archive_first", "approve_first"):
            for live_owner in (True, False):
                first = SessionStore(root)
                second = SessionStore(root)
                thread_id = first.create("归档与裁决")["id"]
                _add_turn(first, thread_id, "running" if live_owner else "interrupted")
                approval_id = ("c" if order == "archive_first" else "d") + (
                    "2" if live_owner else "3") * 31
                _pending_item(first, thread_id, approval_id)

                def archive_action() -> dict:
                    return first.archive_thread(thread_id)

                def approval_action() -> dict:
                    return second.decide_approval(
                        approval_id, True, live_owner=live_owner)

                if order == "archive_first":
                    gate_target = first
                    results, errors, lock_held = _run_gated(
                        gate_target, "_index_thread",
                        first=archive_action, second=approval_action)
                else:
                    gate_target = second
                    results, errors, lock_held = _run_gated(
                        gate_target, "_index_thread",
                        first=approval_action, second=archive_action)
                if not lock_held:
                    raise ValueError("归档或裁决未持有跨实例 SQLite 写锁")
                checked += 1
                if order == "archive_first":
                    if (len(errors) != 1 or not isinstance(errors[0], ApprovalDecisionError)
                            or errors[0].code != "APPROVAL_CONFLICT"):
                        raise ValueError(f"归档先提交后的裁决结果异常：{errors!r}")
                    if _decision_revisions(first, thread_id) != ["expired"]:
                        raise ValueError("归档先提交时最终裁决必须为 expired")
                    if _archive_events(first, thread_id) != [True]:
                        raise ValueError("归档先提交时必须只有一条归档记录")
                    checked += 2
                else:
                    if errors:
                        raise ValueError(f"裁决先提交时归档不应失败：{errors!r}")
                    if _decision_revisions(first, thread_id) != ["approve"]:
                        raise ValueError("裁决先提交时最终裁决必须保留 approve")
                    if not results["first"].get("changed"):
                        raise ValueError("裁决先提交时必须返回 changed=True")
                    if results["second"]["archived"] is not True:
                        raise ValueError("裁决先提交后归档必须成功")
                    if _archive_events(first, thread_id) != [True]:
                        raise ValueError("裁决先提交后必须只有一条归档记录")
                    checked += 3
        # 已归档但遗留待决审批时，裁决必须按归档边界拒绝。
        legacy_first = SessionStore(root)
        legacy_second = SessionStore(root)
        archived = legacy_first.create("遗留归档")["id"]
        _add_turn(legacy_first, archived, "interrupted")
        _pending_item(legacy_first, archived, "e" * 32)
        path = legacy_first.path_for(archived)
        lines = path.read_bytes().splitlines(keepends=True)
        header = json.loads(lines[0])
        header["archived"] = True
        lines[0] = (json.dumps(header, ensure_ascii=False, separators=(",", ":"))
                    + "\n").encode("utf-8")
        path.write_bytes(b"".join(lines))
        try:
            legacy_second.decide_approval("e" * 32, True, live_owner=False)
        except ApprovalDecisionError as error:
            if error.code != "APPROVAL_CLOSED":
                raise ValueError(f"归档遗留审批错误码变化：{error.code}") from None
            checked += 1
        else:
            raise ValueError("归档遗留审批必须拒绝裁决")
    return checked


def _archive_batch_checks() -> int:
    """20k 条记录 + 256 条待审批：归档必须在末尾只做一次全量索引重建。"""
    checked = 0
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "sessions"
        store = SessionStore(root)
        try:
            thread_id = store.create("批量归档")["id"]
            store.record_turn(thread_id, "turn-1", "running")
            parent_id = store.last_entry_id(thread_id)
            path = store.path_for(thread_id)
            with path.open("ab") as handle:
                for index in range(20_000):
                    if index < 256:
                        approval_id = f"{index:032x}"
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
                                "description": "批量归档探针",
                                "paramsDigest": approval_parameters_digest(arguments),
                            },
                        }
                    else:
                        payload = {"kind": "message", "role": "assistant", "text": "x"}
                    entry = Entry(type="item", parent_id=parent_id, payload=payload)
                    handle.write((json.dumps(entry.to_dict(), ensure_ascii=False,
                                             separators=(",", ":")) + "\n").encode("utf-8"))
                    parent_id = entry.id
            store._sync_thread(thread_id)

            calls: list[str] = []
            full_rebuilds: list[str] = []
            original_index = store._index_thread

            def counted(thread_id: str, connection: sqlite3.Connection) -> None:
                stat = store.path_for(thread_id).stat()
                row = connection.execute(
                    "SELECT indexed_size,indexed_mtime_ns FROM threads WHERE id=?",
                    (thread_id,)).fetchone()
                calls.append(thread_id)
                if row is None or (row[0], row[1]) != (stat.st_size, stat.st_mtime_ns):
                    full_rebuilds.append(thread_id)
                original_index(thread_id, connection)

            store._index_thread = counted
            started = time.perf_counter()
            archived = store.archive_thread(thread_id)
            elapsed = time.perf_counter() - started
            if archived["archived"] is not True:
                raise ValueError("批量归档必须返回 archived=True")
            checked += 1
            if len(calls) != 2:
                raise ValueError(f"归档索引同步次数变化：期望 2，实际 {len(calls)}")
            checked += 1
            if full_rebuilds != [thread_id]:
                raise ValueError(f"归档必须只触发一次全量索引：{full_rebuilds}")
            checked += 1
            if _decision_revisions(store, thread_id) != ["expired"] * 256:
                raise ValueError("批量归档必须为每条待审批只写一条 expired 裁决")
            checked += 1
            if _archive_events(store, thread_id) != [True]:
                raise ValueError("批量归档必须只写一条归档事件")
            checked += 1
            if len(store.read_entries(thread_id)) != 1 + 20_000 + 256 * 3 + 1:
                raise ValueError("批量归档条目数变化（含每条审批的 asked / decided 审计）")
            checked += 1
            print(f"归档批量索引探针：20,000 条记录、256 条待审批，归档耗时 {elapsed:.3f} 秒")
        finally:
            store.close()
    return checked


def check_thread_meta() -> int:
    source = _read(SESSION)
    tree = ast.parse(source)
    validate = _method(tree, source, "SessionStore", "_validate_changes")
    update = _method(tree, source, "SessionStore", "update_thread")
    archive = _method(tree, source, "SessionStore", "archive_thread")
    unarchive = _method(tree, source, "SessionStore", "unarchive_thread")
    checked = _ordered(VALIDATE_ORDER, validate, SESSION)
    checked += _ordered(UPDATE_ORDER, update, SESSION)
    checked += _ordered(ARCHIVE_ORDER, archive, SESSION)
    checked += _ordered(UNARCHIVE_ORDER, unarchive, SESSION)
    # 白名单恰好七个字段，规范化先于白名单。
    if validate.count('"title", "projectId", "provider", "model", "cwd", "toolPolicy", "reasoningEffort"') != 1:
        raise ValueError(f"{SESSION} 的会话元数据白名单必须恰好七个字段")
    checked += 1
    if validate.index('changes["projectId"] = changes.pop("project_id")') > validate.index("if set(changes) - {"):
        raise ValueError(f"{SESSION} 的 project_id 必须先去重再进白名单")
    checked += 1
    if validate.count("_json(changes)") != 1 or validate.index("_json(changes)") < validate.index("for key, value in changes.items():"):
        raise ValueError(f"{SESSION} 的元数据必须在逐字段校验后验证可序列化")
    checked += 1
    # 空更新不写记录；归档与恢复各自只在状态变化时写一条。
    if update.count("if changes:") != 1 or update.count("self.append(") != 1:
        raise ValueError(f"{SESSION} 的元数据更新只在非空时写记录")
    checked += 1
    if archive.count('if not thread["archived"]:') != 1:
        raise ValueError(f"{SESSION} 的归档必须在未归档时写入")
    checked += 1
    if (archive.count("self._append_approval_decision(") != 0
            or archive.count("self._approval_decision_payload(") != 1):
        raise ValueError(f"{SESSION} 的归档必须批量构造未裁决审批修订")
    checked += 1
    if (archive.count("self._append_line(self.path_for(thread_id),") != 3
            or archive.count("parent_id = revision.id") != 1
            or archive.count("parent_id = audit_entry.id") != 1):
        raise ValueError(f"{SESSION} 的归档必须用内存 parent_id 串联批量追加")
    checked += 1
    if archive.count("self._index_thread(thread_id, connection)") != 2:
        raise ValueError(f"{SESSION} 的归档只能在事务开头与末尾各同步一次索引")
    checked += 1
    if archive.count("self.append(") != 0:
        raise ValueError(f"{SESSION} 的归档不得在事务内再次调用 append")
    checked += 1
    if unarchive.count('payload={"archived": False}') != 1 or "for " in unarchive:
        raise ValueError(f"{SESSION} 的恢复只在已归档时写一条记录")
    checked += 1
    for fragment in ("def update_thread(", "def archive_thread(", "def unarchive_thread("):
        if source.count(fragment) != 1:
            raise ValueError(f"{SESSION} 必须只定义一处：{fragment}")
        checked += 1
    for fragment in ("archive = archive_thread", "unarchive = unarchive_thread"):
        if source.count(fragment) != 1:
            raise ValueError(f"{SESSION} 必须保留别名：{fragment}")
        checked += 1
    # 行为：更新、上限、枚举与归档幂等。
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "sessions"
        store = SessionStore(root)
        try:
            thread_id = store.create("初始")["id"]
            before = len(store.read_entries(thread_id))
            if store.update_thread(thread_id)["title"] != "初始" or len(store.read_entries(thread_id)) != before:
                raise ValueError("空更新不得写入记录")
            checked += 1
            updated = store.update_thread(thread_id, title="新的", project_id="p1")
            if updated["title"] != "新的" or updated.get("projectId") != "p1":
                raise ValueError("标题与项目更新必须生效")
            checked += 1
            last = store.read_entries(thread_id)[-1]
            if last.get("type") != "thread_info" or last.get("payload", {}).get("projectId") != "p1":
                raise ValueError("元数据更新必须写入 thread_info 记录")
            checked += 1
            if "project_id" in last.get("payload", {}):
                raise ValueError("project_id 必须规范化为 projectId")
            checked += 1
            for label, changes, message in (
                ("重复项目", {"project_id": "a", "projectId": "b"}, "projectId 不可重复提供"),
                ("未知字段", {"unknown": 1}, "会话元数据包含不支持的更新字段"),
                ("身份字段", {"id": "x"}, "会话元数据包含不支持的更新字段"),
                ("创建时间", {"createdAt": "x"}, "会话元数据包含不支持的更新字段"),
                ("归档标记", {"archived": True}, "会话元数据包含不支持的更新字段"),
                ("工具策略", {"toolPolicy": "all"}, "toolPolicy 必须是 readOnly 或 approval"),
                ("推理档位", {"reasoningEffort": "turbo"}, "reasoningEffort 档位无效"),
                ("标题超长", {"title": "x" * 501}, "title 必须是最多 500 字符的字符串"),
                ("标题非字符串", {"title": 3}, "title 必须是最多 500 字符的字符串"),
                ("provider 为空", {"provider": ""}, "provider 必须是非空 provider id"),
                ("provider 含空白", {"provider": "a b"}, "provider 必须是非空 provider id"),
                ("provider 超长", {"provider": "p" * 65}, "provider 必须是非空 provider id"),
                ("项目编号超长", {"projectId": "x" * 201}, "projectId 必须是最多 200 字符的字符串"),
                ("cwd 类型", {"cwd": 3}, "cwd 必须是字符串或 null"),
                ("model 类型", {"model": 3}, "model 必须是字符串、对象或 null"),
            ):
                _expect_error(lambda changes=changes: store.update_thread(thread_id, **changes), message, label)
                checked += 1
            if store.update_thread(thread_id, title="x" * 500)["title"] != "x" * 500:
                raise ValueError("标题恰好 500 字符必须被接受")
            checked += 1
            for policy in ("readOnly", "approval"):
                if store.update_thread(thread_id, toolPolicy=policy).get("toolPolicy") != policy:
                    raise ValueError("工具策略必须接受 readOnly 与 approval")
                checked += 1
            effort = REASONING_EFFORTS[0]
            if store.update_thread(thread_id, reasoningEffort=effort).get("reasoningEffort") != effort:
                raise ValueError("推理档位必须接受已知枚举")
            checked += 1
            if store.update_thread(thread_id, reasoningEffort=None).get("reasoningEffort") is not None:
                raise ValueError("推理档位必须接受 null")
            checked += 1
            if store.update_thread(thread_id, projectId=None).get("projectId") is not None:
                raise ValueError("项目编号必须接受 null")
            checked += 1
            if store.update_thread(thread_id, cwd=None).get("cwd") is not None:
                raise ValueError("cwd 必须接受 null")
            checked += 1
            if store.update_thread(thread_id, model={"id": "m"}).get("model") != {"id": "m"}:
                raise ValueError("model 必须接受对象")
            checked += 1
            if store.update_thread(thread_id, model="m").get("model") != "m":
                raise ValueError("model 必须接受字符串")
            checked += 1
            if store.update_thread(thread_id, projectId="p" * 200).get("projectId") != "p" * 200:
                raise ValueError("项目编号恰好 200 字符必须被接受")
            checked += 1
            if store.update_thread(thread_id, cwd="/tmp/work").get("cwd") != "/tmp/work":
                raise ValueError("cwd 必须接受字符串")
            checked += 1
            if store.update_thread(thread_id, model=None).get("model") is not None:
                raise ValueError("model 必须接受 null")
            checked += 1
            _expect_error(lambda: store.update_thread(thread_id, toolPolicy=None),
                          "toolPolicy 必须是 readOnly 或 approval", "工具策略 null")
            checked += 1
            try:
                store.update_thread(thread_id, model={"value": object()})
            except TypeError:
                checked += 1
            else:
                raise ValueError("不可序列化的元数据必须被拒绝")
            _expect_error(lambda: store.update_thread("000000000000", title="x"), "会话不存在", "会话不存在")
            checked += 1
            if store.archive_thread(thread_id)["archived"] is not True:
                raise ValueError("归档必须生效")
            checked += 1
            archived_entries = len(store.read_entries(thread_id))
            last = store.read_entries(thread_id)[-1]
            if last.get("type") != "thread_info" or last.get("payload", {}).get("archived") is not True:
                raise ValueError("归档必须写入 archived 记录")
            checked += 1
            if store.archive_thread(thread_id)["archived"] is not True or len(store.read_entries(thread_id)) != archived_entries:
                raise ValueError("重复归档必须幂等")
            checked += 1
            if store.unarchive_thread(thread_id)["archived"] is not False:
                raise ValueError("恢复归档必须生效")
            checked += 1
            restored_entries = len(store.read_entries(thread_id))
            if restored_entries != archived_entries + 1:
                raise ValueError("恢复归档必须只写一条记录")
            checked += 1
            if store.unarchive_thread(thread_id)["archived"] is not False or len(store.read_entries(thread_id)) != restored_entries:
                raise ValueError("重复恢复必须幂等")
            checked += 1
            if store.archive(thread_id)["archived"] is not True or store.unarchive(thread_id)["archived"] is not False:
                raise ValueError("归档别名必须与完整方法一致")
            checked += 1
            approval_thread = store.create("审批")["id"]
            approval_item = _pending_item(store, approval_thread, "a" * 32)
            approval_before = len(store.read_entries(approval_thread))
            if store.archive_thread(approval_thread)["archived"] is not True:
                raise ValueError("含待审批的会话必须能归档")
            checked += 1
            settled = next(value for value in store.read_items(approval_thread)
                           if value["id"] == approval_item.id)
            if (settled.get("approval", {}).get("decision") != "expired"
                    or settled.get("executionState") != "not_executed"
                    or settled.get("errorCode") != "APPROVAL_EXPIRED"):
                raise ValueError("归档必须把待审批结算为 expired")
            checked += 1
            if len(store.read_entries(approval_thread)) != approval_before + 4:
                raise ValueError("归档结算必须只写一条裁决、一问一答审计与一条归档记录")
            checked += 1
            archived_entries = store.read_entries(approval_thread)
            audit_events = [entry["payload"].get("event") for entry in archived_entries
                            if entry.get("type") == "approval_audit"]
            if audit_events != ["approval/asked", "approval/decided"]:
                raise ValueError("归档结算必须补齐 asked / decided 审计事件对")
            checked += 1
            settled_entries = len(store.read_entries(approval_thread))
            store.archive_thread(approval_thread)
            if len(store.read_entries(approval_thread)) != settled_entries:
                raise ValueError("重复归档不得重复结算审批")
            checked += 1
            invalid_thread = store.create("坏审批")["id"]
            invalid_payload = {
                "kind": "toolCall",
                "toolName": "boss_hr_greet",
                "toolArguments": {},
                "status": "running",
                "executionState": "pending_approval",
                "turnId": "turn-2",
                "approval": {"toolName": "boss_hr_greet", "params": {}},
            }
            invalid_item = store.append(invalid_thread, Entry(
                type="item", parent_id=store.last_entry_id(invalid_thread), payload=invalid_payload))
            invalid_before = len(store.read_entries(invalid_thread))
            store.archive_thread(invalid_thread)
            invalid_settled = next(value for value in store.read_items(invalid_thread)
                                   if value["id"] == invalid_item.id)
            if ("decision" in invalid_settled.get("approval", {})
                    or len(store.read_entries(invalid_thread)) != invalid_before + 1):
                raise ValueError("无效审批必须跳过结算")
            checked += 1
        finally:
            store.close()
    return checked + _concurrency_checks() + _archive_batch_checks()


def main() -> int:
    try:
        checked = check_thread_meta()
    except (ValueError, SyntaxError) as error:
        print(f"会话元数据核对失败，{error}", file=sys.stderr)
        return 2
    print(f"会话元数据一致：{checked} 项字段、上限与归档校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
