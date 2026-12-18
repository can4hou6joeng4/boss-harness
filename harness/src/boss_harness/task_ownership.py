"""Read-only projections for relationships already present in durable records."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_AUTO_COMPACTION_REASONS = frozenset({"threshold", "budget", "overflow"})
_QUEUE_IDENTITY_FIELDS = ("kind", "inputDigest", "expectedTurnId", "clientUserMessageId")
_TERMINAL_TURNS = frozenset({"completed", "interrupted", "blocked", "error"})
_TASK_PHASES = frozenset({"admission", "prepare", "model_request", "tool_execution", "finish"})
_RECOVERY_REASONS = frozenset({
    "processExit",
    "terminalStateRecovered",
    "terminalPersistenceFailure",
    "queueSettlementFailure",
    "phasePersistenceFailure",
})


def _recovery_reason(value: object) -> str | None:
    return value if (isinstance(value, str) and len(value) <= 256
                     and value in _RECOVERY_REASONS) else None


def _input_digest(value: str) -> str:
    digest = hashlib.sha256()
    for offset in range(0, len(value), 4_096):
        digest.update(value[offset:offset + 4_096].encode("utf-8"))
    return digest.hexdigest()


def turn_snapshot(entries: Iterable[dict], *, turn_ids: set[str] | None = None,
                  queue_ids: set[str] | None = None, limit: int = 257
                  ) -> tuple[list[dict], set[str], bool]:
    """Project bounded task facts, excluding turn transcript and model metadata."""
    turns: dict[str, dict] = {}
    phases: dict[str, dict] = {}
    recovery_reasons: dict[str, str] = {}
    duplicates: set[str] = set()
    overflow = False
    for entry in entries:
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            continue
        if entry.get("type") == "turn":
            turn_id = payload.get("turnId")
            status = payload.get("status")
            if (not isinstance(turn_id, str) or not _IDENTIFIER.fullmatch(turn_id)
                    or not isinstance(status, str)
                    or status not in _TERMINAL_TURNS | {"running"}):
                continue
            # 队列标识可能来自损坏的持久记录：非字符串按「不在查询集合内」处理，
            # 不能直接用于集合成员测试，否则 unhashable 值会中断整个任务读取。
            queue_id = payload.get("queueId")
            in_queue = isinstance(queue_id, str) and queue_ids is not None and queue_id in queue_ids
            if turn_ids is not None and turn_id not in turn_ids and not in_queue:
                continue
            if turn_id not in turns and len(turns) >= limit:
                overflow = True
                continue
            turn = turns.setdefault(turn_id, {"turnId": turn_id})
            if (turn.get("status") in _TERMINAL_TURNS and status == "running"):
                duplicates.add(turn_id)
            if ("queueId" in payload and "queueId" in turn
                    and payload["queueId"] != turn["queueId"]):
                duplicates.add(turn_id)
            turn["status"] = status
            recovery_reason = _recovery_reason(payload.get("recoveryReason"))
            if recovery_reason is not None:
                recovery_reasons[turn_id] = recovery_reason
            if "queueId" in payload:
                if isinstance(queue_id, str) and _IDENTIFIER.fullmatch(queue_id):
                    turn["queueId"] = queue_id
                else:
                    duplicates.add(turn_id)
        elif entry.get("type") == "task_phase":
            task_id = payload.get("taskId")
            phase, status = payload.get("phase"), payload.get("status")
            attempt, restart_limit = payload.get("attempt"), payload.get("restartLimit")
            if (payload.get("ownerKind") == "turn" and isinstance(task_id, str)
                    and _IDENTIFIER.fullmatch(task_id) and isinstance(phase, str)
                    and phase in _TASK_PHASES and isinstance(status, str)
                    and status in _TERMINAL_TURNS | {"running"}
                    and (turn_ids is None or task_id in turn_ids) and type(attempt) is int
                    and 1 <= attempt <= 1_000 and type(restart_limit) is int
                    and 0 <= restart_limit <= 32):
                phases[task_id] = {
                    "phase": phase,
                    "status": status,
                    "attempt": attempt,
                    "restartLimit": restart_limit,
                    "recoveryReason": _recovery_reason(payload.get("recoveryReason")),
                    "resumePolicy": (payload.get("resumePolicy")
                                     if isinstance(payload.get("resumePolicy"), str)
                                     and payload["resumePolicy"] in {"manual", "closed"} else None),
                }
    for task_id, phase in phases.items():
        turn = turns.get(task_id)
        if turn is None:
            continue
        turn.update(taskPhase=phase["phase"], taskPhaseStatus=phase["status"],
                    taskAttempt=phase["attempt"], taskRestartLimit=phase["restartLimit"])
        recovery_reason = phase.get("recoveryReason")
        if recovery_reason is None:
            recovery_reason = recovery_reasons.get(task_id)
        if recovery_reason is not None:
            turn["taskRecoveryReason"] = recovery_reason
        expected_policy = "manual" if phase.get("status") == "interrupted" else "closed"
        if (phase.get("phase") == "finish" and phase.get("status") in _TERMINAL_TURNS
                and phase.get("resumePolicy") == expected_policy):
            turn["taskResumePolicy"] = phase["resumePolicy"]
    return list(turns.values()), duplicates, overflow


def queue_snapshot(entries: Iterable[dict], *, queue_ids: set[str] | None = None,
                   target_turn_id: str | None = None, receipt_turn_id: str | None = None,
                   limit: int = 257
                   ) -> tuple[dict[str, dict], set[str], bool]:
    """Return a bounded latest queue projection for one queried task."""
    states: dict[str, dict] = {}
    conflicts: set[str] = set()
    overflow = False
    for entry in entries:
        if entry.get("type") != "queue":
            continue
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            continue
        queue_id = payload.get("id")
        if not isinstance(queue_id, str) or not _IDENTIFIER.fullmatch(queue_id):
            continue
        selected = queue_ids is None or queue_id in queue_ids
        selected = selected or (target_turn_id is not None and payload.get("kind") == "steering"
                                and payload.get("expectedTurnId") == target_turn_id)
        selected = selected or (receipt_turn_id is not None and payload.get("turnId") == receipt_turn_id)
        if not selected:
            continue
        if queue_id not in states and len(states) >= limit:
            overflow = True
            continue
        if (not isinstance(payload.get("kind"), str)
                or not isinstance(payload.get("status"), str)):
            conflicts.add(queue_id)
        input_value = payload.get("input")
        if isinstance(input_value, str):
            try:
                input_digest = _input_digest(input_value)
            except UnicodeEncodeError:
                input_digest = None
                conflicts.add(queue_id)
        else:
            input_digest = None
            conflicts.add(queue_id)
        kind_value, status_value = payload.get("kind"), payload.get("status")
        current = {
            "id": queue_id,
            "kind": (kind_value if isinstance(kind_value, str)
                     and kind_value in {"steering", "followUp"} else None),
            "status": (status_value if isinstance(status_value, str) and status_value in {
                "queued", "delivering", "delivered", "paused", "cancelled"
            } else None),
            "turnId": payload.get("turnId"),
            "expectedTurnId": payload.get("expectedTurnId"),
            "clientUserMessageId": payload.get("clientUserMessageId"),
            "inputDigest": input_digest,
        }
        for key in ("turnId", "expectedTurnId"):
            value = current[key]
            if value is not None and (not isinstance(value, str) or not _IDENTIFIER.fullmatch(value)):
                current[key] = None
                conflicts.add(queue_id)
        client_id = current["clientUserMessageId"]
        if client_id is not None and (not isinstance(client_id, str)
                                      or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", client_id) is None):
            current["clientUserMessageId"] = None
            conflicts.add(queue_id)
        if current["kind"] is None or current["status"] is None:
            conflicts.add(queue_id)
        previous = states.get(queue_id)
        if previous is not None and any(previous.get(key) != current.get(key)
                                        for key in _QUEUE_IDENTITY_FIELDS):
            conflicts.add(queue_id)
        states[queue_id] = current
    return states, conflicts, overflow


def user_message_refs(entries: Iterable[dict], queue_ids: set[str], *, per_queue_limit: int = 2,
                      revision_id_limit: int = 1_024
                      ) -> tuple[list[dict], set[str], set[str]]:
    """Project bounded identity facts for relevant user messages, never their text."""
    refs: list[dict] = []
    roots: dict[str, int] = {}
    counts: dict[str, int] = {}
    duplicates: set[str] = set()
    conflicts: set[str] = set()
    fields = ("kind", "queueId", "turnId", "source")
    active_turn: str | None = None
    pending: list[int] = []
    first_turn_seen = False
    for entry in entries:
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            continue
        if entry.get("type") == "turn":
            turn_id = payload.get("turnId")
            if not isinstance(turn_id, str) or not _IDENTIFIER.fullmatch(turn_id):
                continue
            if not first_turn_seen:
                first_turn_seen = True
                for index in pending:
                    refs[index]["inferredTurnId"] = turn_id
                pending.clear()
            if payload.get("status") == "running":
                active_turn = turn_id
            elif (isinstance(payload.get("status"), str)
                  and payload.get("status") in _TERMINAL_TURNS and active_turn == turn_id):
                active_turn = None
            continue
        if entry.get("type") != "item":
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or not _IDENTIFIER.fullmatch(item_id):
            continue
        target_id = payload.get("revises")
        root = roots.get(target_id) if isinstance(target_id, str) else None
        if root is None and payload.get("kind") == "userMessage":
            queue_id = payload.get("queueId")
            if not isinstance(queue_id, str) or queue_id not in queue_ids:
                continue
            counts[queue_id] = counts.get(queue_id, 0) + 1
            if counts[queue_id] > 1:
                duplicates.add(queue_id)
            if counts[queue_id] > per_queue_limit:
                continue
            root = len(refs)
            explicit_turn_id = payload.get("turnId")
            if (explicit_turn_id is not None and (not isinstance(explicit_turn_id, str)
                    or not _IDENTIFIER.fullmatch(explicit_turn_id))):
                explicit_turn_id = ""
                conflicts.add(queue_id)
            source = payload.get("source")
            if source not in (None, "steering"):
                source = "invalid"
                conflicts.add(queue_id)
            refs.append({"kind": "userMessage", "queueId": queue_id,
                         **({"turnId": explicit_turn_id} if "turnId" in payload else {}),
                         **({"source": source} if "source" in payload else {}),
                         "id": item_id, "inferredTurnId": explicit_turn_id
                         if isinstance(explicit_turn_id, str) else active_turn,
                         "revisionOverflow": False})
            if len(roots) < revision_id_limit:
                roots[item_id] = root
            else:
                refs[root]["revisionOverflow"] = True
                conflicts.add(queue_id)
            if explicit_turn_id is None and active_turn is None and not first_turn_seen:
                pending.append(root)
        elif root is not None:
            reference = refs[root]
            previous_queue_id = reference.get("queueId")
            if not isinstance(previous_queue_id, str) or previous_queue_id not in queue_ids:
                continue
            if len(roots) >= revision_id_limit and item_id not in roots:
                reference["revisionOverflow"] = True
                conflicts.add(previous_queue_id)
                continue
            roots[item_id] = root
            for key in fields:
                if key in payload:
                    value = payload[key]
                    if key == "queueId":
                        if value != previous_queue_id:
                            conflicts.add(previous_queue_id)
                            if isinstance(value, str) and value in queue_ids:
                                conflicts.add(value)
                        continue
                    value = payload[key]
                    if key == "turnId" and value is not None and (
                            not isinstance(value, str) or not _IDENTIFIER.fullmatch(value)):
                        value = ""
                        conflicts.add(previous_queue_id)
                    elif key == "source":
                        if value not in (None, "steering"):
                            value = "invalid"
                            conflicts.add(previous_queue_id)
                    elif key == "kind" and value != "userMessage":
                        value = "invalid"
                        conflicts.add(previous_queue_id)
                    reference[key] = value
        if root is not None and item_id not in roots and len(roots) < revision_id_limit:
            roots.setdefault(item_id, root)
    return refs, duplicates, conflicts


def resolve_queue_relation(queue: dict, turns: list[dict], user_items: list[dict],
                           *, duplicate_turns: set[str] | None = None,
                           identity_conflict: bool = False,
                           duplicate_user_message: bool = False,
                           revision_conflict: bool = False) -> dict:
    """Resolve a queue's delivery/steering edge without trusting receipt IDs alone."""
    queue_id = queue.get("id")
    kind = queue.get("kind")
    duplicate_turns = duplicate_turns or set()
    turn_map = {turn["turnId"]: turn for turn in turns if isinstance(turn.get("turnId"), str)}
    turn_links = {turn["turnId"] for turn in turns if turn.get("queueId") == queue_id}
    normal_user_links: set[str] = set()
    steering_user_links: set[str] = set()
    conflicting_item = False

    for item in user_items:
        if item.get("kind") != "userMessage" or item.get("queueId") != queue_id:
            continue
        explicit = item.get("turnId")
        inferred = item.get("inferredTurnId")
        if explicit is not None and (not isinstance(explicit, str) or not _IDENTIFIER.fullmatch(explicit)):
            conflicting_item = True
            continue
        if isinstance(explicit, str) and isinstance(inferred, str) and explicit != inferred:
            conflicting_item = True
            continue
        owner = explicit if isinstance(explicit, str) else inferred
        if not isinstance(owner, str) or not _IDENTIFIER.fullmatch(owner):
            conflicting_item = True
            continue
        (steering_user_links if item.get("source") == "steering" else normal_user_links).add(owner)

    receipt_turn = queue.get("turnId")
    if receipt_turn is not None and (not isinstance(receipt_turn, str)
                                     or not _IDENTIFIER.fullmatch(receipt_turn)):
        return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": set()}

    candidates = turn_links | normal_user_links | steering_user_links
    if receipt_turn is not None:
        candidates.add(receipt_turn)
    if (identity_conflict or conflicting_item or duplicate_user_message or revision_conflict
            or len(turn_links | normal_user_links | steering_user_links) > 1):
        return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": candidates}
    if candidates & duplicate_turns:
        return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": candidates}

    if kind == "followUp":
        if steering_user_links:
            return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": candidates}
        if len(turn_links) == 1 and turn_links == normal_user_links:
            turn_id = next(iter(turn_links))
            if turn_id not in turn_map or (receipt_turn is not None and receipt_turn != turn_id):
                return {"ownership": "conflict", "turnId": None, "relation": None,
                        "candidates": candidates}
            return {"ownership": "resolved", "turnId": turn_id,
                    "relation": "delivered_as", "candidates": candidates}
        if turn_links or normal_user_links or receipt_turn is not None:
            return {"ownership": "unresolved", "turnId": None, "relation": None,
                    "candidates": candidates}
        ownership = "unassigned" if queue.get("status") in {"queued", "delivering"} else "root"
        return {"ownership": ownership, "turnId": None, "relation": None, "candidates": candidates}

    if kind == "steering":
        if turn_links or normal_user_links:
            return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": candidates}
        target = queue.get("expectedTurnId")
        if not isinstance(target, str) or not _IDENTIFIER.fullmatch(target) or target not in turn_map:
            return {"ownership": "unresolved", "turnId": None, "relation": None, "candidates": candidates}
        if (steering_user_links and steering_user_links != {target}) or (
                receipt_turn is not None and receipt_turn != target):
            return {"ownership": "conflict", "turnId": None, "relation": None,
                    "candidates": candidates | {target}}
        if queue.get("status") == "delivered" and steering_user_links != {target}:
            return {"ownership": "unresolved", "turnId": None, "relation": None,
                    "candidates": candidates | {target}}
        return {"ownership": "resolved", "turnId": target,
                "relation": "targets", "candidates": candidates | {target}}

    return {"ownership": "conflict", "turnId": None, "relation": None, "candidates": candidates}


def resolve_compaction_relation(job: dict, thread_id: str, turns: list[dict], *,
                                checkpoint_turn_id: str | None = None,
                                duplicate_turns: set[str] | None = None) -> dict:
    """Resolve only automatic-summary ownership; source turn is never an owner."""
    if job.get("threadId") != thread_id:
        return {"ownership": "conflict", "turnId": None}
    turn_id, reason = job.get("turnId"), job.get("reason")
    if turn_id is None and reason is None:
        if checkpoint_turn_id is not None:
            return {"ownership": "conflict", "turnId": None}
        return {"ownership": "independent", "turnId": None}
    if (not isinstance(turn_id, str) or not _IDENTIFIER.fullmatch(turn_id)
            or not isinstance(reason, str) or reason not in _AUTO_COMPACTION_REASONS):
        return {"ownership": "unresolved", "turnId": None}
    if checkpoint_turn_id is not None and checkpoint_turn_id != turn_id:
        return {"ownership": "conflict", "turnId": None}
    if turn_id in (duplicate_turns or set()):
        return {"ownership": "conflict", "turnId": None}
    matches = [turn for turn in turns if turn.get("turnId") == turn_id]
    if len(matches) != 1:
        return {"ownership": "unresolved", "turnId": None}
    return {"ownership": "resolved", "turnId": turn_id}


def recovery_policy(kind: str, status: str, *, runtime_owned: bool,
                    persisted_policy: str | None = None) -> str:
    # task/read 把缺省或损坏的状态归一化为 unknown；它和缺失状态一样不能按
    # 各分支的默认终态处理，必须保留人工核对。
    if not isinstance(status, str) or status == "unknown":
        return "manual_review"
    if runtime_owned:
        return "process_owned"
    if (kind == "turn" and persisted_policy == "manual" and status == "interrupted"):
        return "manual_review"
    if (kind == "turn" and persisted_policy == "closed" and status in _TERMINAL_TURNS - {"interrupted"}):
        return persisted_policy
    if kind == "turn":
        if status == "interrupted" or status == "running":
            return "manual_review"
        return "closed"
    if kind == "queue":
        if status == "queued":
            return "queue_pending"
        if status in {"delivering", "paused"}:
            return "manual_review"
        return "closed"
    if status == "completed":
        return "closed"
    if status in {"running", "failed", "cancelled"}:
        return "manual_review"
    return "manual_review"
