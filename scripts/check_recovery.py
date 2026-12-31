#!/usr/bin/env python3
"""对照启动恢复 `recover` 的阶段收尾、条目结算与回合中断口径。

`recover` 遍历全部会话（含归档），跳过无法读取的损坏会话，按最新的
`task_phase` 为已终态回合补 `terminalStateRecovered` / `closed` 收尾、为未终态
回合写 `processExit` / `manual` 中断；随后把仍为 `running` 的条目或失效审批结算
为失败修订，并把受影响回合改为 `interrupted`（已终态回合只结算条目，不改写状态）。
非字符串回合状态不能参与集合判断，也不能误归为可续接的 `interrupted`：追加
`failureCode=TURN_STATUS_INVALID` 的错误终态收尾，原记录保留在只追加日志中。
被恢复回合的 `completedAt` 取属于该回合、且在本次进程启动前写入的最后一条记录。
进程异常退出后这是唯一把遗留 `running` 状态收敛到终态的路径。本脚本在临时目录
构造 `SessionStore` 与 `ApplicationService` 做行为对照，不访问网络、模型或招聘平台。
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SESSION = "harness/src/boss_harness/session.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.rpc import JsonRpcServer  # noqa: E402
from boss_harness.session import Entry, SessionStore  # noqa: E402

RECOVERY_ORDER = (
    "def recover(self, started_at: float | None = None) -> None:",
    "cutoff = datetime.fromtimestamp(started_at, timezone.utc) if started_at is not None else None",
    "for thread in self.list_threads(include_archived=True):",
    "entries = self.read_entries(thread_id)",
    "except (OSError, ValueError):",
    "turns = self._turns(entries, thread_id)",
    "activities = _turn_activities(entries, cutoff)",
    'turns_by_id = {turn["turnId"]: turn for turn in turns}',
    "latest_phases: dict[str, dict[str, Any]] = {}",
    'if entry.get("type") != "task_phase" or not isinstance(entry.get("payload"), dict):',
    'task_id, phase = payload.get("taskId"), payload.get("phase")',
    'if (payload.get("ownerKind") == "turn" and isinstance(task_id, str)',
    "and _IDENTIFIER.fullmatch(task_id)",
    "and isinstance(phase, str) and phase in _TASK_PHASES):",
    "latest_phases[task_id] = payload",
    "for task_id, phase in latest_phases.items():",
    "turn = turns_by_id.get(task_id)",
    "if turn is None:",
    'turn_status = turn.get("status")',
    "if not isinstance(turn_status, str):",
    'status = "error"',
    'reason = "terminalStateRecovered"',
    'policy = "closed"',
    "elif turn_status in _TERMINAL:",
    "status = turn_status",
    'reason = "terminalStateRecovered"',
    'policy = "closed"',
    "else:",
    'status = "interrupted"',
    'reason = "processExit"',
    'policy = "manual"',
    'if (phase.get("phase") == "finish" and phase.get("status") == status',
    'and (phase.get("resumePolicy") == policy or policy == "closed")):',
    "attempt = phase.get(\"attempt\", 1)",
    "attempt = 1",
    'restart_limit = phase.get("restartLimit", 0)',
    "restart_limit = 0",
    'phase_was_running = phase.get("status") == "running"',
    "if phase_was_running:",
    "self.record_task_phase(",
    'if phase.get("phase") != "finish" or not phase_was_running:',
    'self.record_task_phase(thread_id, task_id, "finish", status,',
    "turn_by_item = self._item_owners(entries)",
    "items = self._project_items(thread_id, entries)",
    "recovered_turns: set[str] = set()",
    'pending_approval = isinstance(approval, dict) and not approval.get("decision")',
    'approval_deadline = self._approval_deadline(approval)',
    'if item.get("status") != "running" and not pending_approval:',
    'affected_turn = item.get("turnId") or turn_by_item.get(item["id"])',
    "if (pending_approval and isinstance(owner_status, str)",
    'and owner_status in {"running", "interrupted"}',
    "and self._valid_approval_item(item, pending_only=True)",
    "and approval_deadline is not None",
    "and approval_deadline > time.time()):",
    "payload = self._abandoned_item_payload(",
    "self.append(thread_id, Entry(type=\"item\", parent_id=self.last_entry_id(thread_id), payload=payload))",
    "recovered_turns.add(affected_turn)",
    "for turn in turns:",
    'status = turn.get("status")',
    'activity = activities.get(turn["turnId"])',
    "if not isinstance(status, str):",
    'fields: dict[str, Any] = {"failureCode": "TURN_STATUS_INVALID"}',
    "if activity is not None:",
    'fields["completedAt"] = activity',
    'self.record_turn(thread_id, turn["turnId"], "error", **fields)',
    "continue",
    "if status in _TERMINAL:",
    "continue",
    'if status == "running" or turn["turnId"] in recovered_turns:',
    'fields: dict[str, Any] = {"recoveryReason": "processExit"}',
    "if activity is not None:",
    'fields["completedAt"] = activity',
    'self.record_turn(thread_id, turn["turnId"], "interrupted", **fields)',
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


def _add_item(store: SessionStore, thread_id: str, *, timestamp: str | None = None, **payload) -> None:
    fields: dict = {"type": "item", "parent_id": store.last_entry_id(thread_id), "payload": payload}
    if timestamp is not None:
        fields["timestamp"] = timestamp
    store.append(thread_id, Entry(**fields))


def _add_turn(store: SessionStore, thread_id: str, turn_id: str, status: object,
              timestamp: str | None = None) -> None:
    fields: dict = {"type": "turn", "parent_id": store.last_entry_id(thread_id),
                    "payload": {"turnId": turn_id, "status": status}}
    if timestamp is not None:
        fields["timestamp"] = timestamp
    store.append(thread_id, Entry(**fields))


def _entries(store: SessionStore, thread_id: str) -> list[dict]:
    return store.read_entries(thread_id)


def _turns(entries: list[dict]) -> list[tuple]:
    return [(entry["payload"].get("turnId"), entry["payload"].get("status"),
             entry["payload"].get("recoveryReason"))
            for entry in entries if entry.get("type") == "turn"]


def _phases(entries: list[dict]) -> list[tuple]:
    return [(entry["payload"].get("phase"), entry["payload"].get("status"),
             entry["payload"].get("recoveryReason"), entry["payload"].get("resumePolicy"))
            for entry in entries if entry.get("type") == "task_phase"]


def _items(entries: list[dict]) -> list[tuple]:
    return [(entry["payload"].get("status"), entry["payload"].get("executionState"),
             entry["payload"].get("errorCode"))
            for entry in entries if entry.get("type") == "item"]


def _expect(actual, expected, label: str) -> None:
    if actual != expected:
        raise ValueError(f"{label} 恢复结果变化：期望 {expected!r}，实际 {actual!r}")


def check_recovery() -> int:
    source = _read(SESSION)
    tree = ast.parse(source)
    recover = _method(tree, source, "SessionStore", "recover")
    checked = _ordered(RECOVERY_ORDER, recover, SESSION)
    if recover.count("include_archived=True") != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须覆盖归档会话")
    checked += 1
    handler_at = recover.find("except (OSError, ValueError):")
    resume_at = recover.find("turns = self._turns(", handler_at)
    if (handler_at < 0
            or resume_at < 0 or "continue" not in recover[handler_at:resume_at]):
        raise ValueError(f"{SESSION} 的启动恢复必须跳过损坏会话")
    checked += 1
    # 写操作隔离：read_entries 之后的写逻辑包在独立的 try/except 中
    write_handler_at = recover.find("except (OSError, ValueError):", resume_at)
    if (recover.count("except (OSError, ValueError):") != 2 or write_handler_at < 0
            or "_LOG.warning" not in recover[write_handler_at:]):
        raise ValueError(f"{SESSION} 的启动恢复必须隔离写操作失败")
    checked += 1
    if recover.count("latest_phases") != 3:
        raise ValueError(f"{SESSION} 的启动恢复必须按最新阶段归并")
    checked += 1
    if recover.count('"terminalStateRecovered"') != 2 or recover.count('"processExit"') != 2:
        raise ValueError(f"{SESSION} 的启动恢复原因必须各按其位")
    checked += 1
    if recover.count("self.record_task_phase(") != 2:
        raise ValueError(f"{SESSION} 的启动恢复必须最多补两条阶段记录")
    checked += 1
    if recover.count("self.record_turn(") != 2 or recover.count("self.append(") != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须按分支各写一条回合记录，并写一条条目记录")
    checked += 1
    if recover.count('if not isinstance(status, str):') != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须显式隔离非字符串回合状态")
    checked += 1
    if recover.count("TURN_STATUS_INVALID") != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须使用固定错误终态码")
    checked += 1
    if "entries[-1]" in recover:
        raise ValueError(f"{SESSION} 的完成时间必须按回合归属，不能用整条线程的最后一条记录")
    checked += 1
    if recover.count("SESSION_INTERRUPTED") != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须使用固定错误码")
    checked += 1
    if recover.count("and approval_deadline is not None") != 1:
        raise ValueError(f"{SESSION} 的启动恢复必须校验审批截止时间")
    if 'approval["deadline"]' in recover:
        raise ValueError(f"{SESSION} 的启动恢复不得裸下标读取截止时间")
    checked += 1
    # 行为：running 回合与阶段、running 条目一起收敛到终态。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("中断恢复")["id"]
            store.record_turn(thread_id, "turn-a", "running")
            store.record_task_phase(thread_id, "turn-a", "model_request", "running")
            _add_item(store, thread_id, kind="toolCall", turnId="turn-a", status="running",
                      executionState="queued", toolName="boss_hr_greet", toolArguments={})
            store.recover()
            entries = _entries(store, thread_id)
            _expect(_turns(entries)[-1], ("turn-a", "interrupted", "processExit"), "回合中断")
            checked += 1
            _expect(_phases(entries), [
                ("model_request", "running", None, None),
                ("model_request", "interrupted", "processExit", "manual"),
                ("finish", "interrupted", "processExit", "manual"),
            ], "阶段中断")
            checked += 1
            _expect(_items(entries)[-1], ("failed", "not_executed", "SESSION_INTERRUPTED"),
                    "条目结算")
            checked += 1
        finally:
            store.close()
    # 行为：已终态回合只补终态收尾，不中断回合。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("终态恢复")["id"]
            store.record_turn(thread_id, "turn-a", "completed")
            store.record_task_phase(thread_id, "turn-a", "model_request", "running")
            store.recover()
            entries = _entries(store, thread_id)
            _expect(_turns(entries), [("turn-a", "completed", None)], "终态不回写")
            checked += 1
            _expect(_phases(entries)[-1],
                    ("finish", "completed", "terminalStateRecovered", "closed"), "终态收尾")
            checked += 1
        finally:
            store.close()
    # 行为：已终态回合遗留 running 条目时只结算条目，不改写回合状态。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("终态遗留条目")["id"]
            store.record_turn(thread_id, "turn-a", "error", failureCode="TURN_EXECUTION_FAILED")
            _add_item(store, thread_id, kind="toolCall", turnId="turn-a", status="running",
                      executionState="queued", toolName="boss_hr_greet", toolArguments={})
            store.recover()
            entries = _entries(store, thread_id)
            _expect(_turns(entries)[-1], ("turn-a", "error", None), "终态回合不被改写")
            checked += 1
            _expect(_items(entries)[-1], ("failed", "not_executed", "SESSION_INTERRUPTED"),
                    "终态回合遗留条目结算")
            checked += 1
        finally:
            store.close()
    # 行为：完成时间取属于该回合的最后一条记录，不是整条线程的最后一条。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("完成时间归属")["id"]
            _add_turn(store, thread_id, "turn-a", "running", "2026-01-01T00:00:00+00:00")
            _add_item(store, thread_id, timestamp="2026-01-01T00:00:05+00:00",
                      kind="toolCall", turnId="turn-a", status="running",
                      executionState="queued", toolName="boss_hr_greet", toolArguments={})
            _add_turn(store, thread_id, "turn-b", "completed", "2026-01-01T00:10:00+00:00")
            store.recover()
            entries = _entries(store, thread_id)
            turn_a = [entry for entry in entries
                      if entry.get("type") == "turn" and entry["payload"].get("turnId") == "turn-a"][-1]
            _expect(turn_a["payload"].get("completedAt"), "2026-01-01T00:00:05+00:00",
                    "完成时间取本回合最后活动")
            checked += 1
        finally:
            store.close()
    # 行为：启动后写入的条目（如恢复的流式文本）不参与完成时间。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("启动条目不计入")["id"]
            _add_turn(store, thread_id, "turn-a", "running", "2026-01-01T00:00:00+00:00")
            _add_turn(store, thread_id, "turn-a", "running", "2026-01-01T00:07:00+00:00")
            cutoff = datetime(2026, 1, 1, 0, 5, tzinfo=timezone.utc).timestamp()
            store.recover(cutoff)
            entries = _entries(store, thread_id)
            _expect(_turns(entries)[-1][2], "processExit", "启动条目场景仍中断")
            turn_a = [entry for entry in entries
                      if entry.get("type") == "turn" and entry["payload"].get("turnId") == "turn-a"][-1]
            _expect(turn_a["payload"].get("completedAt"), "2026-01-01T00:00:00+00:00",
                    "启动条目不参与完成时间")
            checked += 1
        finally:
            store.close()
    # 行为：已收尾的阶段与终态回合幂等，不追加记录。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("幂等恢复")["id"]
            store.record_turn(thread_id, "turn-a", "completed")
            store.record_task_phase(thread_id, "turn-a", "finish", "completed",
                                    recovery_reason="terminalStateRecovered", resume_policy="closed")
            before = len(_entries(store, thread_id))
            store.recover()
            after = len(_entries(store, thread_id))
            if after != before:
                raise ValueError(f"已收尾的会话不得追加记录：{before} → {after}")
            checked += 1
        finally:
            store.close()
    # 行为：已完成条目与未知阶段的回合被跳过。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("跳过恢复")["id"]
            store.record_turn(thread_id, "turn-a", "completed")
            _add_item(store, thread_id, kind="toolCall", turnId="turn-a", status="completed",
                      executionState="succeeded", toolName="boss_hr_greet", toolArguments={})
            store.record_task_phase(thread_id, "turn-z", "model_request", "running")
            before = len(_entries(store, thread_id))
            store.recover()
            after = len(_entries(store, thread_id))
            if after != before:
                raise ValueError(f"已完成条目与未知回合不得被恢复改写：{before} → {after}")
            checked += 1
        finally:
            store.close()
    # 行为：损坏会话不阻断其他会话的恢复。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            broken = store.create("损坏会话")["id"]
            store.path_for(broken).write_text("{not-json\n", encoding="utf-8")
            healthy = store.create("健康会话")["id"]
            store.record_turn(healthy, "turn-a", "running")
            store.recover()
            entries = _entries(store, healthy)
            _expect(_turns(entries)[-1], ("turn-a", "interrupted", "processExit"), "跳过损坏会话")
            checked += 1
        finally:
            store.close()
    # 行为：单线程写失败不影响其余会话恢复。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_a = store.create("写失败会话")["id"]
            store.record_turn(thread_a, "turn-a", "running")
            thread_b = store.create("写成功后会话")["id"]
            store.record_turn(thread_b, "turn-b", "running")
            # 确定实际排序：按 list_threads 返回顺序，第一个写失败、第二个正常
            threads_order = [t["id"] for t in store.list_threads(include_archived=True)]
            fail_thread, ok_thread = threads_order[0], threads_order[1]
            fail_turn = "turn-a" if fail_thread == thread_a else "turn-b"
            ok_turn = "turn-a" if ok_thread == thread_a else "turn-b"
            original_append = store.append
            def _fail_one(thread_id, entry, _orig=original_append, _fail=fail_thread):
                if thread_id == _fail:
                    raise OSError("模拟磁盘满")
                return _orig(thread_id, entry)
            with patch.object(store, "append", side_effect=_fail_one):
                store.recover()
            # 写失败会话的回合仍为 running（写回被跳过）
            fail_entries = _entries(store, fail_thread)
            fail_records = [e["payload"] for e in fail_entries
                           if e.get("type") == "turn" and e["payload"].get("turnId") == fail_turn]
            _expect(fail_records[-1].get("status"), "running",
                    "写失败会话回合保持原状")
            checked += 1
            # 第二个会话仍被正常恢复
            ok_entries = _entries(store, ok_thread)
            _expect(_turns(ok_entries)[-1], (ok_turn, "interrupted", "processExit"),
                    "写失败不阻断后续会话")
            checked += 1
        finally:
            store.close()
    # 行为：归档会话同样被恢复。
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            thread_id = store.create("归档会话")["id"]
            store.record_turn(thread_id, "turn-a", "running")
            store.archive_thread(thread_id)
            store.recover()
            entries = _entries(store, thread_id)
            _expect(_turns(entries)[-1], ("turn-a", "interrupted", "processExit"), "归档恢复")
            checked += 1
        finally:
            store.close()
    # 行为：非字符串状态按错误终态收尾、保留原记录，且不阻断排序靠后的健康会话。
    invalid_statuses = (
        ("列表", ["running"]),
        ("对象", {"state": "running"}),
        ("已完成对象", {"state": "completed"}),
        ("数字", 7),
        ("小数", 1.5),
        ("布尔", True),
        ("空值", None),
    )
    with tempfile.TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        try:
            healthy = store.create("健康会话")["id"]
            store.record_turn(healthy, "turn-healthy", "running")
            invalid: list[tuple[str, str, str, dict]] = []
            for index, (label, status) in enumerate(invalid_statuses):
                thread_id = store.create(f"非字符串-{label}")["id"]
                turn_id = f"turn-bad-{index}"
                payload = {"turnId": turn_id, "status": status}
                store.append(thread_id, Entry(type="turn", parent_id=store.last_entry_id(thread_id),
                                              payload=payload))
                invalid.append((label, thread_id, turn_id, payload))
            missing = store.create("缺少状态")["id"]
            missing_payload = {"turnId": "turn-missing"}
            store.append(missing, Entry(type="turn", parent_id=store.last_entry_id(missing),
                                        payload=missing_payload))
            invalid.append(("缺失", missing, "turn-missing", missing_payload))
            # 畸形回合遗留的运行中条目必须先结算，所属回合也不能因此被误改为 interrupted。
            _, item_thread, item_turn, _ = invalid[1]
            _add_item(store, item_thread, kind="toolCall", turnId=item_turn, status="running",
                      executionState="queued", toolName="boss_hr_greet", toolArguments={})
            _, phase_thread, phase_turn, _ = invalid[0]
            store.record_task_phase(phase_thread, phase_turn, "model_request", "running")
            # 固定排序：所有非字符串会话都排在健康会话之前。
            for _, thread_id, _, _ in invalid:
                os.utime(store.path_for(thread_id), (1_700_000_100, 1_700_000_100))
            os.utime(store.path_for(healthy), (1_700_000_000, 1_700_000_000))
            order = [thread["id"] for thread in store.list_threads(include_archived=True)]
            _expect(order[-1], healthy, "畸形会话排序在健康会话之前")
            checked += 1
            store.recover()
            for label, thread_id, turn_id, original_payload in invalid:
                entries = _entries(store, thread_id)
                records = [entry["payload"] for entry in entries
                           if entry.get("type") == "turn"
                           and entry["payload"].get("turnId") == turn_id]
                if len(records) != 2 or records[0] != original_payload:
                    raise ValueError(f"{label}状态原记录未保留：{records!r}")
                checked += 1
                _expect((records[-1].get("status"), records[-1].get("failureCode")),
                        ("error", "TURN_STATUS_INVALID"), f"{label}状态错误终态")
                checked += 1
            _expect(_turns(_entries(store, item_thread))[-1],
                    (item_turn, "error", None), "遗留条目所属回合不回写为中断")
            checked += 1
            _expect(_items(_entries(store, item_thread))[-1],
                    ("failed", "not_executed", "SESSION_INTERRUPTED"), "非字符串回合条目结算")
            checked += 1
            _expect(_phases(_entries(store, phase_thread))[-1],
                    ("finish", "error", "terminalStateRecovered", "closed"),
                    "非字符串状态阶段收尾")
            checked += 1
            _expect(_turns(_entries(store, healthy))[-1],
                    ("turn-healthy", "interrupted", "processExit"), "排序靠后的健康会话恢复")
            checked += 1
            _expect([turn["status"] for turn in store.list_turns(item_thread)["turns"]],
                    ["error"], "非字符串状态索引投影")
            checked += 1
            before = {thread_id: len(_entries(store, thread_id))
                      for _, thread_id, _, _ in invalid}
            before[healthy] = len(_entries(store, healthy))
            store.recover()
            after = {thread_id: len(_entries(store, thread_id)) for thread_id in before}
            _expect(after, before, "非字符串状态恢复幂等")
            checked += 1
        finally:
            store.close()
    # 行为：ApplicationService 启动恢复容忍非字符串状态，且该回合不会被当作续接来源。
    with tempfile.TemporaryDirectory() as temporary:
        state = Path(temporary) / "state"
        workspace = Path(temporary) / "workspace"
        workspace.mkdir()
        seed = SessionStore(state / "sessions")
        try:
            healthy = seed.create("服务健康会话")["id"]
            seed.record_turn(healthy, "turn-healthy", "running")
            broken = seed.create("服务畸形会话")["id"]
            _add_turn(seed, broken, "turn-broken", {"state": "running"})
            _add_item(seed, broken, kind="toolCall", turnId="turn-broken", status="running",
                      executionState="queued", toolName="boss_hr_greet", toolArguments={})
            os.utime(seed.path_for(healthy), (1_700_000_000, 1_700_000_000))
            os.utime(seed.path_for(broken), (1_700_000_100, 1_700_000_100))
        finally:
            seed.close()
        with patch.dict(os.environ, {}, clear=False):
            for key in [key for key in os.environ
                        if key.startswith(("BOSS_HARNESS_", "BOSS_CLI_"))]:
                os.environ.pop(key, None)
            server = JsonRpcServer()
            server._out = io.StringIO()
            service = ApplicationService(server, state, ModelConfig(provider="none", model="none"),
                                         None, workspace=workspace)
            try:
                service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                                       "protocolVersion": "0.2.0"})
                service.on_initialized(None)
                _expect(len(service.on_thread_list({})["threads"]), 2,
                        "ApplicationService 启动后列出两个会话")
                checked += 1
                _expect(_turns(_entries(service.sessions, broken))[-1],
                        ("turn-broken", "error", None), "ApplicationService 非字符串状态")
                checked += 1
                _expect(_turns(_entries(service.sessions, healthy))[-1],
                        ("turn-healthy", "interrupted", "processExit"),
                        "ApplicationService 后续健康会话")
                checked += 1
                continuation = service.on_turn_continuation_read({
                    "threadId": broken, "sourceTurnId": "turn-broken"})
                _expect((continuation.get("eligible"), continuation.get("reasonCode")),
                        (False, "CONTINUATION_NOT_INTERRUPTED"), "非字符串状态不可续接")
                checked += 1
            finally:
                service.close()
    return checked


def main() -> int:
    try:
        checked = check_recovery()
    except (ValueError, SyntaxError) as error:
        print(f"启动恢复核对失败，{error}", file=sys.stderr)
        return 2
    print(f"启动恢复一致：{checked} 项阶段收尾、条目结算、非字符串状态与回合中断校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
