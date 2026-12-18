#!/usr/bin/env python3
"""核对待审批分页与计数的共享过滤口径。

`_pending_approvals_where` 是 `pending_approvals` 与 `pending_approval_counts`
共用的过滤条件：未裁决、运行中回合、未归档会话、期限范围内，列类型与非空
约束必须同时成立，删除占位过多时整次读取放弃。列表用 `limit + 1` 判定是否
还有更多（`limit=1` 也返回最新一条并标记截断），损坏行按缺失跳过；计数按会话
分组，不受列表上限影响；删除标记会话的列表与计数都以可读错误拒绝。索引中的
短 `params_digest` 与重复 `item_id` 行按行处理，列表与计数保持一致。这里按
源码顺序固定这些边界，避免侧栏徽标与列表对不上，或损坏行让整次读取失败；
全局过期审批扫描与可恢复期限查询同样核对候选会话头版本并移除不兼容投影；
并用临时合成会话、回合与审批记录实际执行列表、计数与两条过期入口。
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SESSION = "harness/src/boss_harness/session.py"
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.session import (  # noqa: E402
    Entry,
    SessionStore,
    approval_parameters_digest,
)

# 共享过滤：删除占位上限 → 三表连接 → 未裁决与活跃回合 → 列类型与非空守卫 →
# 期限范围 → 当前时间与可选会话 / 删除过滤参数。
WHERE_ORDER = (
    "def _pending_approvals_where(self, thread_id: str | None) -> tuple[str, list[Any]] | None:",
    "pending_deletions = sorted(self._pending_deletion_ids())",
    "if len(pending_deletions) > 800:",
    "return None",
    "FROM approvals a",
    "JOIN threads t ON t.id=a.thread_id",
    "JOIN turns r ON r.thread_id=a.thread_id AND r.turn_id=a.turn_id",
    "WHERE a.decision IS NULL AND a.status='running'",
    "AND a.execution_state='pending_approval' AND a.deadline>?",
    "AND t.archived=0 AND r.status IN ('running','interrupted')",
    "AND typeof(a.approval_id)='text' AND typeof(a.thread_id)='text'",
    "AND typeof(a.turn_id)='text' AND typeof(a.item_id)='text'",
    "AND typeof(a.tool_name)='text' AND typeof(a.params_digest)='text'",
    "AND typeof(a.deadline) IN ('integer','real')",
    "AND a.approval_id<>'' AND a.thread_id<>'' AND a.turn_id<>''",
    "AND a.item_id<>'' AND a.tool_name<>'' AND a.params_digest<>''",
    "AND a.deadline BETWEEN 0 AND 1e15",
    "parameters: list[Any] = [time.time()]",
    'where += " AND a.thread_id=?"',
    "parameters.append(thread_id)",
    "if pending_deletions:",
    'where += " AND a.thread_id NOT IN (" + ",".join("?" for _ in pending_deletions) + ")"',
    "parameters.extend(pending_deletions)",
    "return where, parameters",
)
# 版本不兼容的陈旧审批投影：只在候选会话上校验头部，移除投影与不可读登记后再重查。
INVALIDATE_ORDER = (
    "def _invalidate_incompatible_approval_threads(self, thread_ids: set[object]) -> bool:",
    "for thread_id in sorted(thread_id for thread_id in thread_ids",
    "if isinstance(thread_id, str) and _THREAD_ID.fullmatch(thread_id)):",
    "self.require_thread(thread_id)",
    "except _SessionHeaderVersionError:",
    "incompatible.append(thread_id)",
    "except (OSError, ValueError):",
    "if not incompatible:",
    "return False",
    "with self._index.transaction() as connection:",
    "self.unreadable_threads.add(thread_id)",
    'connection.execute("DELETE FROM threads WHERE id=?", (thread_id,))',
    "return True",
)
# 列表分页：条目上限 → 共享条件 → 稳定排序 → 多取一行判定截断 → 损坏行跳过 →
# 固定展示字段。
LIST_ORDER = (
    "def pending_approvals(self, thread_id: str | None = None, *,",
    "limit: int = 100) -> tuple[list[dict], bool]:",
    "_limit(limit, maximum=200)",
    "if thread_id is not None:",
    "self.path_for(thread_id)",
    "with self._lock:",
    "self.require_thread(thread_id)",
    "condition = self._pending_approvals_where(thread_id)",
    "if condition is None:",
    "return [], False",
    "ORDER BY t.updated_at DESC,a.thread_id DESC,a.item_id DESC LIMIT ?",
    "parameters.append(limit + 1)",
    "rows = connection.execute(query, parameters).fetchall()",
    "truncated = len(rows) > limit",
    "for row in rows[:limit]:",
    "deadline_valid = (type(deadline) is int",
    "or (isinstance(deadline, float) and math.isfinite(deadline)))",
    "if (not deadline_valid",
    '"approval_id", "thread_id", "turn_id", "item_id",',
    '"tool_name", "params_digest"))):',
    "continue",
    'approvals.append({"approvalId": row["approval_id"], "threadId": row["thread_id"],',
    '"summary": f"需要你批准后才会执行：{row[\'tool_name\']}",',
    '"deadline": deadline, "paramsDigest": row["params_digest"]})',
    "return approvals, truncated",
)
# 计数：共享条件 → 按会话分组 → 字符串键与整数计数。
COUNT_ORDER = (
    "def pending_approval_counts(self, thread_id: str | None = None) -> dict[str, int]:",
    "if thread_id is not None:",
    "self.path_for(thread_id)",
    "with self._lock:",
    "self.require_thread(thread_id)",
    "condition = self._pending_approvals_where(thread_id)",
    "if condition is None:",
    "return {}",
    '"SELECT a.thread_id,COUNT(*)" + where + " GROUP BY a.thread_id",',
    "return {str(row[0]): int(row[1]) for row in rows}",
)
# 过期审批扫描：上限校验 → 全局锁 → 待删除枚举与上限 → 排除占位参数 →
# 按最早期限分页取候选 → 核对候选会话头版本并在移除不兼容投影后重查。
EXPIRED_ORDER = (
    "def expired_pending_approvals(self, *, limit: int = 32) -> list[str]:",
    "_limit(limit, maximum=128)",
    "now = time.time()",
    "with self._lock:",
    "pending_deletions = sorted(self._pending_deletion_ids())",
    "if len(pending_deletions) > 800:\n                return []",
    'exclusion = " AND a.thread_id NOT IN (" + ",".join("?" for _ in pending_deletions) + ")"',
    "parameters.extend(pending_deletions)",
    "parameters.append(limit)",
    "while True:",
    "with self._index.connection() as connection:",
    "SELECT a.approval_id,a.thread_id FROM approvals a",
    "JOIN threads t ON t.id=a.thread_id",
    "JOIN turns r ON r.thread_id=a.thread_id AND r.turn_id=a.turn_id",
    "AND a.deadline<=?",
    "AND t.archived=0 AND r.status='interrupted'",
    "ORDER BY a.deadline,a.thread_id,a.item_id LIMIT ?",
    "if not self._invalidate_incompatible_approval_threads(",
    '{row["thread_id"] for row in rows}):',
    "break",
    'return [row["approval_id"] for row in rows]',
)
# 可恢复期限：全局锁 → 待删除枚举与上限 → 排除占位参数 → 按最早期限取一条候选 →
# 核对候选会话头版本并在移除不兼容投影后重查 → 返回健康期限。
DEADLINE_ORDER = (
    "def next_recoverable_approval_deadline(self) -> float | None:",
    "with self._lock:",
    "pending_deletions = sorted(self._pending_deletion_ids())",
    "if len(pending_deletions) > 800:\n                return None",
    'exclusion = " AND a.thread_id NOT IN (" + ",".join("?" for _ in pending_deletions) + ")"',
    "parameters.extend(pending_deletions)",
    "while True:",
    "with self._index.connection() as connection:",
    "SELECT a.thread_id,a.deadline FROM approvals a",
    "JOIN threads t ON t.id=a.thread_id",
    "JOIN turns r ON r.thread_id=a.thread_id AND r.turn_id=a.turn_id",
    "AND r.status='interrupted'",
    "AND typeof(a.deadline) IN ('integer','real')",
    "ORDER BY a.deadline,a.thread_id,a.item_id LIMIT 1",
    "if row is None or not self._invalidate_incompatible_approval_threads(",
    '{row["thread_id"]}):',
    "break",
    'return row["deadline"] if row is not None else None',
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


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"待审批行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"待审批行为变化 {label}：期望错误 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"待审批行为变化 {label}：期望错误 {message!r}，实际未抛出")


def _approval_id(item_id: str) -> str:
    return hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:32]


def _approval_payload(turn_id: str, *, approval_id: str, tool: str = "boss_hr_greet",
                      deadline: float | None = None, decision: str | None = None,
                      status: str = "running",
                      execution_state: str = "pending_approval",
                      arguments: dict | None = None,
                      description: str = "对外发起沟通") -> dict:
    arguments = {"jobId": "job-1"} if arguments is None else arguments
    approval = {"approvalId": approval_id, "toolName": tool,
                "deadline": time.time() + 3600 if deadline is None else deadline,
                "description": description, "params": arguments,
                "paramsDigest": approval_parameters_digest(arguments)}
    if decision is not None:
        approval["decision"] = decision
    return {"kind": "toolCall", "toolName": tool, "turnId": turn_id, "status": status,
            "executionState": execution_state, "toolArguments": arguments,
            "approval": approval}


def _add_turn(store: SessionStore, thread_id: str, turn_id: str, status: str = "running") -> None:
    store.append(thread_id, Entry(type="turn", payload={"turnId": turn_id, "status": status}))


def _add_approval(store: SessionStore, thread_id: str, item_id: str, turn_id: str, *,
                  approval_id: str | None = None, **options) -> None:
    store.append(thread_id, Entry(type="item", id=item_id, payload=_approval_payload(
        turn_id, approval_id=approval_id or _approval_id(item_id), **options)))


def _rewrite_header_version(path: Path, version: object) -> bytes:
    lines = path.read_bytes().splitlines(keepends=True)
    header = json.loads(lines[0])
    header["version"] = version
    lines[0] = (json.dumps(header, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    data = b"".join(lines)
    path.write_bytes(data)
    return data


def _expired_thread(store: SessionStore, title: str, item_id: str,
                    deadline: float) -> tuple[str, Path]:
    thread_id = store.create(title)["id"]
    turn_id = f"turn-{item_id}"
    _add_turn(store, thread_id, turn_id, "interrupted")
    _add_approval(store, thread_id, item_id, turn_id, deadline=deadline)
    return thread_id, store.path_for(thread_id)


def _approval_projection(store: SessionStore,
                         thread_ids: tuple[str, ...]) -> tuple[list[str], list[str]]:
    placeholders = ",".join("?" for _ in thread_ids)
    with store._index.connection() as connection:
        threads = connection.execute(
            f"SELECT id FROM threads WHERE id IN ({placeholders}) ORDER BY id",
            thread_ids).fetchall()
        approvals = connection.execute(
            f"SELECT item_id FROM approvals WHERE thread_id IN ({placeholders}) ORDER BY item_id",
            thread_ids).fetchall()
    return [row["id"] for row in threads], [row["item_id"] for row in approvals]


def _behavior_checks() -> int:
    checked = 0
    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        checked += _expect_value(store.pending_approvals(), ([], False), "空状态目录列表")
        checked += _expect_value(store.pending_approval_counts(), {}, "空状态目录计数")

        thread = store.create("审批")["id"]
        deadline = time.time() + 3600
        _add_turn(store, thread, "turn-1")
        _add_approval(store, thread, "item-1", "turn-1", deadline=deadline,
                      description="机密说明 sk-demo-123456")
        approvals, truncated = store.pending_approvals()
        checked += _expect_value(truncated, False, "单条列表截断标记")
        checked += _expect_value(approvals, [{
            "approvalId": _approval_id("item-1"), "threadId": thread, "turnId": "turn-1",
            "itemId": "item-1", "toolName": "boss_hr_greet",
            "summary": "需要你批准后才会执行：boss_hr_greet", "deadline": deadline,
            "paramsDigest": approval_parameters_digest({"jobId": "job-1"}),
        }], "单条待审批投影")
        checked += _expect_value(store.pending_approval_counts(), {thread: 1}, "单条分组计数")
        if "sk-demo-123456" in str(approvals) or "job-1" in str(approvals):
            raise ValueError("待审批列表泄露了审批参数或描述")
        checked += 1

        _add_approval(store, thread, "item-approved", "turn-1", decision="approve",
                      execution_state="approved")
        _add_approval(store, thread, "item-denied", "turn-1", decision="deny",
                      status="failed", execution_state="not_approved")
        _add_approval(store, thread, "item-expired", "turn-1", decision="expired",
                      status="failed", execution_state="not_executed")
        _add_approval(store, thread, "item-late", "turn-1", deadline=time.time() - 1)
        approvals, _ = store.pending_approvals()
        checked += _expect_value([row["itemId"] for row in approvals], ["item-1"],
                                 "已裁决与过期审批排除")
        checked += _expect_value(store.pending_approval_counts(), {thread: 1},
                                 "已裁决与过期计数排除")

        _add_turn(store, thread, "turn-done", "completed")
        _add_approval(store, thread, "item-done-turn", "turn-done")
        _add_turn(store, thread, "turn-interrupted", "interrupted")
        _add_approval(store, thread, "item-interrupted", "turn-interrupted")
        approvals, _ = store.pending_approvals()
        checked += _expect_value(sorted(row["itemId"] for row in approvals),
                                 ["item-1", "item-interrupted"], "回合状态过滤")
        checked += _expect_value(store.pending_approval_counts(), {thread: 2}, "回合状态计数")

        store.append(thread, Entry(type="thread_info", payload={"archived": True}))
        checked += _expect_value(store.pending_approvals(), ([], False), "归档会话排除")
        checked += _expect_value(store.pending_approval_counts(), {}, "归档会话计数排除")
        store.append(thread, Entry(type="thread_info", payload={"archived": False}))
        checked += _expect_value(len(store.pending_approvals()[0]), 2, "取消归档后恢复列表")

        other = store.create("其他")["id"]
        _add_turn(store, other, "turn-2")
        _add_approval(store, other, "item-2", "turn-2")
        checked += _expect_value([row["itemId"] for row in store.pending_approvals(thread)[0]],
                                 ["item-interrupted", "item-1"], "会话过滤列表")
        checked += _expect_value(store.pending_approvals(other)[0][0]["itemId"], "item-2",
                                 "会话过滤单条")
        checked += _expect_value(store.pending_approval_counts(thread), {thread: 2},
                                 "会话过滤计数")
        checked += _expect_value(store.pending_approval_counts(), {thread: 2, other: 1},
                                 "跨会话分组计数")
        checked += _expect_error(lambda: store.pending_approvals("../bad"),
                                 "threadId 格式无效", "非法会话列表")
        checked += _expect_error(lambda: store.pending_approvals("0123456789ab"),
                                 "会话不存在", "未知会话列表")
        checked += _expect_error(lambda: store.pending_approval_counts("0123456789ab"),
                                 "会话不存在", "未知会话计数")

        page = store.create("排序")["id"]
        _add_turn(store, page, "turn-3")
        for item_id in ("item-a", "item-b", "item-c"):
            _add_approval(store, page, item_id, "turn-3")
        first, truncated = store.pending_approvals(page, limit=2)
        checked += _expect_value([row["itemId"] for row in first], ["item-c", "item-b"],
                                 "倒序分页")
        checked += _expect_value(truncated, True, "分页截断标记")
        second, truncated = store.pending_approvals(page, limit=3)
        checked += _expect_value([row["itemId"] for row in second],
                                 ["item-c", "item-b", "item-a"], "整页排序")
        checked += _expect_value(truncated, False, "整页不截断")
        single, truncated = store.pending_approvals(page, limit=1)
        checked += _expect_value([row["itemId"] for row in single], ["item-c"], "单条分页")
        checked += _expect_value(truncated, True, "单条分页截断标记")
        checked += _expect_value(len(store.pending_approvals(page, limit=200)[0]), 3,
                                 "上限 200 可用")
        checked += _expect_value(store.pending_approval_counts(page), {page: 3},
                                 "计数不受列表上限影响")
        for limit in (0, 201, True):
            checked += _expect_error(lambda limit=limit: store.pending_approvals(page, limit=limit),
                                     "limit 必须是 1 到 200 之间的整数", f"条目上限拒绝 {limit!r}")

        marked = store.create("删除中")["id"]
        _add_turn(store, marked, "turn-4")
        _add_approval(store, marked, "item-marked", "turn-4")
        (Path(store.root) / f".delete-{marked}.json").write_text(json.dumps(
            {"version": 1, "threadId": marked, "attachmentDigests": [], "eventId": "0" * 32},
            ensure_ascii=False), encoding="utf-8")
        listed = [row["itemId"] for row in store.pending_approvals(limit=200)[0]]
        checked += _expect_value("item-marked" in listed, False, "删除标记会话排除")
        checked += _expect_value(marked in store.pending_approval_counts(), False,
                                 "删除标记计数排除")
        checked += _expect_error(lambda: store.pending_approvals(marked),
                                 "会话正在删除，暂不可读取", "删除标记会话过滤拒绝")
        checked += _expect_error(lambda: store.pending_approval_counts(marked),
                                 "会话正在删除，暂不可读取", "删除标记会话计数拒绝")

        for index in range(801):
            marker = f"{index + 1:012x}"
            if marker == marked:
                marker = "deadbeefcafe"
            (Path(store.root) / f".delete-{marker}.json").write_text("{}", encoding="utf-8")
        checked += _expect_value(store.pending_approvals(), ([], False), "占位超限放弃列表")
        checked += _expect_value(store.pending_approval_counts(), {}, "占位超限放弃计数")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        thread = store.create("索引")["id"]
        _add_turn(store, thread, "turn-5")
        future = time.time() + 3600
        digest = approval_parameters_digest({"jobId": "job-1"})
        rows = (
            ("a" * 32, thread, "direct-ok", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
            ("", thread, "bad-empty-approval", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
            ("b" * 32, thread, "", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
            ("c" * 32, thread, "bad-empty-tool", "turn-5", "", future, digest,
             None, "running", "pending_approval"),
            ("d" * 32, thread, "bad-empty-digest", "turn-5", "boss_hr_greet", future, "",
             None, "running", "pending_approval"),
            ("e" * 32, thread, "bad-text-deadline", "turn-5", "boss_hr_greet", "later",
             digest, None, "running", "pending_approval"),
            ("f" * 32, thread, "bad-huge-deadline", "turn-5", "boss_hr_greet", 1e16, digest,
             None, "running", "pending_approval"),
            ("1" * 32, thread, "bad-zero-deadline", "turn-5", "boss_hr_greet", 0, digest,
             None, "running", "pending_approval"),
            ("2" * 32, thread, "bad-status", "turn-5", "boss_hr_greet", future, digest,
             None, "completed", "pending_approval"),
            ("3" * 32, thread, "bad-state", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "approved"),
            ("4" * 32, thread, "bad-decided", "turn-5", "boss_hr_greet", future, digest,
             "approve", "running", "pending_approval"),
            ("5" * 32, thread, "bad-turn", "turn-6", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
            ("6" * 32, thread, "short-digest", "turn-5", "boss_hr_greet", future, "abc",
             None, "running", "pending_approval"),
            ("7" * 32, thread, "dup-item", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
            ("8" * 32, thread, "dup-item", "turn-5", "boss_hr_greet", future, digest,
             None, "running", "pending_approval"),
        )
        with store._index.connection() as connection:
            connection.execute(
                "INSERT INTO turns (thread_id,turn_id,status,first_ordinal,last_ordinal,"
                "metadata_json) VALUES (?,?,?,?,?,?)",
                (thread, "turn-6", "completed", 0, 0, "{}"))
            for row in rows:
                connection.execute(
                    "INSERT INTO approvals (approval_id,thread_id,item_id,turn_id,tool_name,"
                    "deadline,params_digest,decision,status,execution_state) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)", row)
        approvals, truncated = store.pending_approvals()
        checked += _expect_value(sorted(row["itemId"] for row in approvals),
                                 ["direct-ok", "dup-item", "dup-item", "short-digest"],
                                 "畸形索引行排除")
        checked += _expect_value(truncated, False, "畸形索引行不触发截断")
        checked += _expect_value(store.pending_approval_counts(), {thread: 4},
                                 "畸形索引行计数排除")
        with store._index.connection() as connection:
            connection.execute("UPDATE threads SET archived=1 WHERE id=?", (thread,))
        checked += _expect_value(store.pending_approvals(), ([], False), "索引归档排除")
        checked += _expect_value(store.pending_approval_counts(), {}, "索引归档计数排除")
        with store._index.connection() as connection:
            connection.execute("UPDATE threads SET archived=0 WHERE id=?", (thread,))
        checked += _expect_value(sorted(row["itemId"] for row in store.pending_approvals()[0]),
                                 ["direct-ok", "dup-item", "dup-item", "short-digest"],
                                 "取消索引归档后恢复")
        first_item = approvals[0]["itemId"]
        approvals[0]["itemId"] = "changed"
        checked += _expect_value(store.pending_approvals()[0][0]["itemId"], first_item,
                                 "投影不复用返回对象")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        healthy = store.create("健康审批")["id"]
        _add_turn(store, healthy, "turn-healthy")
        _add_approval(store, healthy, "item-healthy", "turn-healthy")
        future = store.create("未来版本")["id"]
        _add_turn(store, future, "turn-future")
        _add_approval(store, future, "item-future", "turn-future")
        with store._index.connection() as connection:
            connection.execute(
                "UPDATE threads SET updated_at=? WHERE id=?",
                ("2026-01-02T00:00:00+00:00", future))
            connection.execute(
                "UPDATE threads SET updated_at=? WHERE id=?",
                ("2026-01-01T00:00:00+00:00", healthy))
        future_path = store.path_for(future)
        future_bytes = _rewrite_header_version(future_path, 3)
        approvals, truncated = store.pending_approvals(limit=1)
        checked += _expect_value(
            ([row["itemId"] for row in approvals], truncated), (["item-healthy"], False),
            "全局列表移除未来版本会话后重查")
        checked += _expect_value(future in store.unreadable_threads, True,
                                 "全局列表登记未来版本会话不可读")
        with store._index.connection() as connection:
            threads = connection.execute(
                "SELECT id FROM threads WHERE id IN (?,?) ORDER BY id",
                (healthy, future)).fetchall()
            approvals_rows = connection.execute(
                "SELECT item_id FROM approvals WHERE thread_id IN (?,?)",
                (healthy, future)).fetchall()
        checked += _expect_value(
            ([row["id"] for row in threads],
             sorted(row["item_id"] for row in approvals_rows)),
            ([healthy], ["item-healthy"]), "全局列表清理未来版本投影与审批")
        checked += _expect_value(future_path.read_bytes(), future_bytes,
                                 "全局列表不改写未来版本会话文件")
        checked += _expect_value(store.pending_approval_counts(), {healthy: 1},
                                 "全局计数沿用已被列表移除的未来版本投影")
        checked += _expect_error(
            lambda: store.pending_approvals(future),
            "会话头版本较新，请使用兼容的应用版本", "指定会话列表拒绝未来版本")
        checked += _expect_error(
            lambda: store.pending_approval_counts(future),
            "会话头版本较新，请使用兼容的应用版本", "指定会话计数拒绝未来版本")

        counts_future = store.create("计数未来版本")["id"]
        _add_turn(store, counts_future, "turn-counts")
        _add_approval(store, counts_future, "item-counts", "turn-counts")
        counts_path = store.path_for(counts_future)
        _rewrite_header_version(counts_path, None)
        checked += _expect_value(store.pending_approval_counts(), {healthy: 1},
                                 "全局计数移除非法版本会话")
        checked += _expect_value(counts_future in store.unreadable_threads, True,
                                 "全局计数登记非法版本会话不可读")
        with store._index.connection() as connection:
            remaining = connection.execute(
                "SELECT item_id FROM approvals WHERE thread_id=?", (counts_future,)).fetchall()
        checked += _expect_value(remaining, [], "全局计数清理非法版本审批投影")
        checked += _expect_value(
            [row["itemId"] for row in store.pending_approvals()[0]], ["item-healthy"],
            "全局列表排除非法版本审批投影")
        checked += _expect_error(
            lambda: store.pending_approvals(counts_future),
            "会话头第 1 行格式无效", "指定会话列表拒绝非法版本")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        only_future, only_future_path = _expired_thread(
            store, "仅未来版本", "item-only-future", 100.0)
        only_future_bytes = _rewrite_header_version(only_future_path, 3)
        checked += _expect_value(store.expired_pending_approvals(), [],
                                 "过期扫描清理唯一未来版本会话后返回空")
        checked += _expect_value(only_future in store.unreadable_threads, True,
                                 "过期扫描登记唯一未来版本会话不可读")
        checked += _expect_value(
            _approval_projection(store, (only_future,)), ([], []),
            "过期扫描清理唯一未来版本投影与审批")
        checked += _expect_value(only_future_path.read_bytes(), only_future_bytes,
                                 "过期扫描保留唯一未来版本会话文件")

        only_missing, only_missing_path = _expired_thread(
            store, "仅缺失版本", "item-only-missing", 100.0)
        only_missing_bytes = _rewrite_header_version(only_missing_path, None)
        checked += _expect_value(store.expired_pending_approvals(), [],
                                 "过期扫描清理唯一缺失版本会话后返回空")
        checked += _expect_value(only_missing in store.unreadable_threads, True,
                                 "过期扫描登记唯一缺失版本会话不可读")
        checked += _expect_value(
            _approval_projection(store, (only_missing,)), ([], []),
            "过期扫描清理唯一缺失版本投影与审批")
        checked += _expect_value(only_missing_path.read_bytes(), only_missing_bytes,
                                 "过期扫描保留唯一缺失版本会话文件")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        healthy, healthy_path = _expired_thread(store, "健康过期", "item-healthy", 300.0)
        healthy_bytes = healthy_path.read_bytes()
        future, future_path = _expired_thread(store, "未来版本", "item-future", 100.0)
        missing, missing_path = _expired_thread(store, "缺失版本", "item-missing", 200.0)
        future_bytes = _rewrite_header_version(future_path, 3)
        missing_bytes = _rewrite_header_version(missing_path, None)
        checked += _expect_value(
            store.expired_pending_approvals(), [_approval_id("item-healthy")],
            "过期扫描移除未来与缺失版本后返回健康项")
        checked += _expect_value(
            (future in store.unreadable_threads, missing in store.unreadable_threads),
            (True, True), "过期扫描登记未来与缺失版本不可读")
        checked += _expect_value(
            _approval_projection(store, (healthy, future, missing)),
            ([healthy], ["item-healthy"]), "过期扫描仅保留健康会话投影")
        checked += _expect_value(
            (healthy_path.read_bytes(), future_path.read_bytes(), missing_path.read_bytes()),
            (healthy_bytes, future_bytes, missing_bytes),
            "过期扫描不改写健康与不兼容会话文件")
        checked += _expect_value(store.next_recoverable_approval_deadline(), 300.0,
                                 "过期扫描清理后恢复期限取健康项")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        incompatible_ids: list[str] = []
        incompatible_files: list[tuple[Path, bytes]] = []
        for index in range(33):
            thread_id, path = _expired_thread(
                store, f"不兼容 {index}", f"item-bad-{index}", 10.0 + index)
            data = _rewrite_header_version(path, 3 if index % 2 == 0 else None)
            incompatible_ids.append(thread_id)
            incompatible_files.append((path, data))
        healthy, healthy_path = _expired_thread(
            store, "健康过期", "item-healthy-early", 1000.0)
        healthy_bytes = healthy_path.read_bytes()
        checked += _expect_value(
            store.expired_pending_approvals(limit=32),
            [_approval_id("item-healthy-early")],
            "超过扫描上限的不兼容会话全部清理后返回健康审批")
        checked += _expect_value(
            [thread_id for thread_id in incompatible_ids
             if thread_id in store.unreadable_threads],
            incompatible_ids, "批量清理登记全部不兼容会话不可读")
        checked += _expect_value(
            _approval_projection(store, tuple(incompatible_ids) + (healthy,)),
            ([healthy], ["item-healthy-early"]),
            "批量清理移除全部不兼容投影并保留健康项")
        checked += _expect_value(
            [path.read_bytes() for path, _ in incompatible_files],
            [data for _, data in incompatible_files],
            "批量清理保留全部不兼容会话文件")
        checked += _expect_value(healthy_path.read_bytes(), healthy_bytes,
                                 "过期扫描不改写健康会话文件")
        _add_turn(store, healthy, "turn-healthy-late", "interrupted")
        _add_approval(store, healthy, "item-healthy-late", "turn-healthy-late", deadline=1200.0)
        checked += _expect_value(store.next_recoverable_approval_deadline(), 1000.0,
                                 "两个健康审批取最小恢复期限")
        checked += _expect_value(
            store.expired_pending_approvals(),
            [_approval_id("item-healthy-early"), _approval_id("item-healthy-late")],
            "两个健康审批按期限升序返回")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        corrupted, corrupted_path = _expired_thread(
            store, "普通损坏", "item-corrupted", 500.0)
        lines = corrupted_path.read_bytes().splitlines(keepends=True)
        lines[0] = b"{broken\n"
        corrupted_bytes = b"".join(lines)
        corrupted_path.write_bytes(corrupted_bytes)
        checked += _expect_value(
            store.expired_pending_approvals(), [_approval_id("item-corrupted")],
            "普通损坏保留过期审批投影")
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "普通损坏保留恢复期限投影")
        checked += _expect_value(corrupted in store.unreadable_threads, False,
                                 "普通损坏不登记不可读")
        checked += _expect_value(
            _approval_projection(store, (corrupted,)),
            ([corrupted], ["item-corrupted"]), "普通损坏保留 SQLite 投影")
        checked += _expect_value(corrupted_path.read_bytes(), corrupted_bytes,
                                 "普通损坏不改写会话文件")
    return checked


def _deadline_checks() -> int:
    checked = 0
    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "main" / "sessions")
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "空状态可恢复期限")
        thread = store.create("恢复期限")["id"]
        _add_turn(store, thread, "turn-live")
        _add_approval(store, thread, "item-live", "turn-live", deadline=900)
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "运行中回合不参与期限扫描")
        _add_turn(store, thread, "turn-stop", "interrupted")
        _add_approval(store, thread, "item-stop", "turn-stop", deadline=500)
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "中断回合最小期限")
        _add_turn(store, thread, "turn-stop-2", "interrupted")
        _add_approval(store, thread, "item-stop-2", "turn-stop-2", deadline=900)
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "多个中断回合取最小期限")
        _add_turn(store, thread, "turn-done", "completed")
        _add_approval(store, thread, "item-done", "turn-done", deadline=100)
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "已完成回合排除期限")
        _add_approval(store, thread, "item-decided", "turn-stop", deadline=50,
                      decision="approve", execution_state="approved")
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "已裁决审批排除期限")
        store.append(thread, Entry(type="thread_info", payload={"archived": True}))
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "归档会话排除期限")
        store.append(thread, Entry(type="thread_info", payload={"archived": False}))
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "取消归档恢复期限")
        marker = store.root / f".delete-{thread}.json"
        marker.write_text("{}", encoding="utf-8")
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "待删除会话排除期限")
        marker.unlink()
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "移除待删除标记恢复期限")
        markers = [store.root / f".delete-{index:012x}.json" for index in range(801)]
        for path in markers:
            path.write_text("{}", encoding="utf-8")
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "待删除占位超过上限放弃期限")
        for path in markers:
            path.unlink()
        checked += _expect_value(store.next_recoverable_approval_deadline(), 500.0,
                                 "清理占位后恢复期限")
        # 索引外部写入的已裁决行与文本期限必须被查询条件挡掉。
        stale = SessionStore(Path(temporary) / "stale" / "sessions")
        stale_thread = stale.create("陈旧裁决")["id"]
        _add_turn(stale, stale_thread, "turn-stale", "interrupted")
        _add_approval(stale, stale_thread, "item-stale", "turn-stale", deadline=500)
        checked += _expect_value(stale.next_recoverable_approval_deadline(), 500.0,
                                 "已裁决索引行基线")
        with sqlite3.connect(stale.database_path) as connection:
            connection.execute(
                "UPDATE approvals SET decision='approve' WHERE item_id='item-stale'")
        checked += _expect_value(stale.next_recoverable_approval_deadline(), None,
                                 "已裁决索引行不参与期限扫描")
        typed = SessionStore(Path(temporary) / "typed" / "sessions")
        typed_thread = typed.create("损坏期限")["id"]
        _add_turn(typed, typed_thread, "turn-typed", "interrupted")
        _add_approval(typed, typed_thread, "item-typed", "turn-typed", deadline=500)
        _add_approval(typed, typed_thread, "item-typed-2", "turn-typed", deadline=900)
        checked += _expect_value(typed.next_recoverable_approval_deadline(), 500.0,
                                 "数值期限基线")
        with sqlite3.connect(typed.database_path) as connection:
            connection.execute(
                "UPDATE approvals SET deadline='soon' WHERE thread_id=?", (typed_thread,))
        checked += _expect_value(typed.next_recoverable_approval_deadline(), None,
                                 "文本期限列被类型守卫忽略")

    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        only_missing, only_missing_path = _expired_thread(
            store, "缺失版本", "item-missing", 100.0)
        only_missing_bytes = _rewrite_header_version(only_missing_path, None)
        checked += _expect_value(store.next_recoverable_approval_deadline(), None,
                                 "恢复期限清理唯一缺失版本会话后返回空")
        checked += _expect_value(only_missing in store.unreadable_threads, True,
                                 "恢复期限登记唯一缺失版本会话不可读")
        checked += _expect_value(
            _approval_projection(store, (only_missing,)), ([], []),
            "恢复期限清理唯一缺失版本投影与审批")
        checked += _expect_value(only_missing_path.read_bytes(), only_missing_bytes,
                                 "恢复期限保留唯一缺失版本会话文件")

        future, future_path = _expired_thread(store, "未来版本", "item-future", 50.0)
        missing, missing_path = _expired_thread(store, "缺失版本", "item-missing-2", 100.0)
        healthy, healthy_path = _expired_thread(
            store, "健康期限", "item-healthy-early", 700.0)
        _add_turn(store, healthy, "turn-healthy-late", "interrupted")
        _add_approval(store, healthy, "item-healthy-late", "turn-healthy-late", deadline=900.0)
        future_bytes = _rewrite_header_version(future_path, 3)
        missing_bytes = _rewrite_header_version(missing_path, None)
        healthy_bytes = healthy_path.read_bytes()
        checked += _expect_value(store.next_recoverable_approval_deadline(), 700.0,
                                 "恢复期限移除未来与缺失版本后取健康最小期限")
        checked += _expect_value(
            (future in store.unreadable_threads, missing in store.unreadable_threads),
            (True, True), "恢复期限登记未来与缺失版本不可读")
        checked += _expect_value(
            _approval_projection(store, (healthy, future, missing)),
            ([healthy], ["item-healthy-early", "item-healthy-late"]),
            "恢复期限仅保留健康会话投影与审批")
        checked += _expect_value(
            (healthy_path.read_bytes(), future_path.read_bytes(), missing_path.read_bytes()),
            (healthy_bytes, future_bytes, missing_bytes),
            "恢复期限不改写健康与不兼容会话文件")
    return checked


def check_pending_approvals() -> int:
    source = _read(SESSION)
    tree = ast.parse(source)
    where = _function(tree, source, "_pending_approvals_where")
    invalidate = _function(tree, source, "_invalidate_incompatible_approval_threads")
    listing = _function(tree, source, "pending_approvals")
    counts = _function(tree, source, "pending_approval_counts")
    expired = _function(tree, source, "expired_pending_approvals")
    deadline = _function(tree, source, "next_recoverable_approval_deadline")
    checked = _ordered(WHERE_ORDER, where, SESSION)
    checked += _ordered(INVALIDATE_ORDER, invalidate, SESSION)
    checked += _ordered(LIST_ORDER, listing, SESSION)
    checked += _ordered(COUNT_ORDER, counts, SESSION)
    checked += _ordered(EXPIRED_ORDER, expired, SESSION)
    checked += _ordered(DEADLINE_ORDER, deadline, SESSION)
    # 列表与计数必须共用同一条件，恰好两处调用。
    if source.count("self._pending_approvals_where(thread_id)") != 2:
        raise ValueError(f"{SESSION} 的待审批列表与计数必须共用同一过滤条件")
    checked += 1
    # 删除占位超过 800 时必须整次放弃，不能继续拼接巨型 NOT IN。
    if where.count("len(pending_deletions) > 800") != 1:
        raise ValueError(f"{SESSION} 的删除占位上限必须唯一")
    checked += 1
    if "len(pending_deletions) >= 800" in where:
        raise ValueError(f"{SESSION} 的删除占位上限必须严格大于")
    checked += 1
    # 七个类型守卫与六个非空守卫必须完整保留。
    if where.count("typeof(a.") != 7:
        raise ValueError(f"{SESSION} 的待审批过滤必须保留七个类型守卫")
    checked += 1
    if where.count("<>''") != 6:
        raise ValueError(f"{SESSION} 的待审批过滤必须保留六个非空守卫")
    checked += 1
    # 期限范围必须同时有下限与上限，避免外部写入的极大值进入列表。
    if where.count("a.deadline>?") != 1 or where.count("BETWEEN 0 AND 1e15") != 1:
        raise ValueError(f"{SESSION} 的待审批期限必须限定在合理范围")
    checked += 1
    # 删除会话必须用占位符过滤，不能把 id 直接拼进 SQL。
    if where.count("NOT IN (") != 1:
        raise ValueError(f"{SESSION} 的删除会话过滤必须使用占位符")
    checked += 1
    if '" + ",".join("?" for _ in pending_deletions)' not in where:
        raise ValueError(f"{SESSION} 的删除会话过滤必须逐个绑定参数")
    checked += 1
    # 列表必须只多取一行、只按上限切片，并从超出行数得出截断标记。
    if listing.count("parameters.append(limit + 1)") != 1:
        raise ValueError(f"{SESSION} 的待审批列表必须多取一行判定截断")
    checked += 1
    if listing.count("rows[:limit]") != 1 or listing.count("len(rows) > limit") != 1:
        raise ValueError(f"{SESSION} 的待审批列表必须按上限切片并比较截断")
    checked += 1
    if listing.count("_limit(limit, maximum=200)") != 1:
        raise ValueError(f"{SESSION} 的待审批列表条目上限必须唯一")
    checked += 1
    # 计数不受列表上限影响：不得出现 LIMIT 或条目上限校验。
    if "LIMIT" in counts or "_limit(" in counts:
        raise ValueError(f"{SESSION} 的待审批计数不得受列表上限影响")
    checked += 1
    # 列表摘要只回显工具名。
    if listing.count('"summary"') != 1 or "{row['tool_name']}" not in listing:
        raise ValueError(f"{SESSION} 的待审批摘要必须只回显工具名")
    checked += 1
    # 可恢复期限按（期限、会话、条目）升序取首条候选，由循环核对版本，
    # 不得退回只返回聚合最小值的写法。
    if (deadline.count("ORDER BY a.deadline,a.thread_id,a.item_id LIMIT 1") != 1
            or "MIN(a.deadline)" in deadline or "MAX(a.deadline)" in deadline):
        raise ValueError(f"{SESSION} 的可恢复期限必须按最早期限取一条候选")
    checked += 1
    # 过期审批扫描同样按（期限、会话、条目）升序分页，取候选后核对版本。
    if (expired.count("ORDER BY a.deadline,a.thread_id,a.item_id LIMIT ?") != 1
            or expired.count("SELECT a.approval_id,a.thread_id FROM approvals a") != 1
            or "MIN(a.deadline)" in expired or "MAX(a.deadline)" in expired):
        raise ValueError(f"{SESSION} 的过期审批扫描必须按最早期限分页取候选")
    checked += 1
    # 过期审批扫描只覆盖未裁决、未归档会话的中断回合。
    if (expired.count("a.decision IS NULL") != 1
            or expired.count("a.execution_state='pending_approval'") != 1
            or expired.count("a.deadline<=?") != 1
            or expired.count("t.archived=0") != 1
            or expired.count("r.status='interrupted'") != 1
            or "r.status IN (" in expired):
        raise ValueError(f"{SESSION} 的过期审批扫描边界不得放宽")
    checked += 1
    # 待删除会话超过 800 个时，期限扫描必须与列表一样整次放弃。
    if deadline.count("len(pending_deletions) > 800") != 1:
        raise ValueError(f"{SESSION} 的可恢复期限删除占位上限必须唯一")
    checked += 1
    # 期限扫描只覆盖未归档会话的中断回合，不得放宽到运行中回合。
    if deadline.count("t.archived=0") != 1 or deadline.count("r.status='interrupted'") != 1:
        raise ValueError(f"{SESSION} 的可恢复期限必须只扫描未归档会话的中断回合")
    checked += 1
    if "r.status IN (" in deadline:
        raise ValueError(f"{SESSION} 的可恢复期限不得放宽到运行中回合")
    checked += 1
    # 已裁决审批不参与恢复调度。
    if deadline.count("a.decision IS NULL") != 1:
        raise ValueError(f"{SESSION} 的可恢复期限必须排除已裁决审批")
    checked += 1
    # 全局列表、计数、过期扫描与恢复期限必须核对候选会话头版本，
    # 并在移除不兼容投影后重查。
    for label, text, retry in (
            ("列表", listing, "or not self._invalidate_incompatible_approval_threads("),
            ("计数", counts, "or not self._invalidate_incompatible_approval_threads("),
            ("过期审批扫描", expired, "if not self._invalidate_incompatible_approval_threads("),
            ("可恢复期限", deadline,
             "row is None or not self._invalidate_incompatible_approval_threads(")):
        if text.count("self._invalidate_incompatible_approval_threads(") != 1:
            raise ValueError(f"{SESSION} 的待审批{label}必须核对候选会话版本")
        checked += 1
        if "while True:" not in text or retry not in text:
            raise ValueError(f"{SESSION} 的待审批{label}必须在移除不兼容投影后重查")
        checked += 1
    return checked


def main() -> int:
    try:
        checked = check_pending_approvals()
        scenarios = _behavior_checks()
        deadlines = _deadline_checks()
    except (ValueError, SyntaxError, OSError) as error:
        print(f"待审批分页与计数核对失败，{error}", file=sys.stderr)
        return 2
    print(f"待审批分页与计数一致：{checked} 项过滤、分页与分组校验、"
          f"{scenarios} 个行为场景、{deadlines} 项可恢复期限场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
