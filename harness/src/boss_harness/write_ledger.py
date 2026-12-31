"""确定性招聘写操作账本：从活动分支工具调用与审批结果提取最小事实。

思路参考 Pi `compaction/utils.ts` 的 `computeFileLists` / `formatFileOperations`
（从历史确定性累计，重复压缩不丢失）；这里不照搬文件操作，而是只覆盖需要逐次
审批的招聘写工具 `boss_hr_greet`、`boss_hr_resume`。账本只输出工具名、回合 /
调用 / 条目 ID、执行状态标签，不读取或输出工具参数、审批描述、结果正文或简历
内容；不调用模型，也不修改审批语义。
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from boss_harness.item_content import wire_text

WRITE_TOOLS = frozenset({"boss_hr_greet", "boss_hr_resume"})

WRITE_LEDGER_MAX_LINES = 40
WRITE_LEDGER_MAX_CHARACTERS = 4_000
WRITE_LEDGER_HEADER = (
    "招聘写操作账本（确定性，非模型生成；只记工具名、回合/调用 ID、状态与最少标识，不扩大操作授权）："
)

WRITE_STATE_LABELS = {
    "completed": "已执行成功",
    "not_approved": "用户拒绝，未执行",
    "not_executed": "未执行",
    "failed": "执行失败",
    "outcome_unknown": "结果未知，需核对",
}

_APPROVAL_DECISIONS = frozenset({"approve", "deny", "expired"})
_KNOWN_EXECUTION_STATES = frozenset({
    "queued", "pending_approval", "approved", "not_approved", "executing",
    "completed", "failed", "not_executed", "outcome_unknown", "running",
})
_PRE_EXECUTION_STATES = frozenset({"queued", "pending_approval", "approved"})


def _approval_decision(item: dict) -> tuple[str | None, bool]:
    """只读审批结论；未知结论或损坏审批记为无效，交由最保守状态兜底。"""
    approval = item.get("approval")
    if approval is None:
        return None, False
    if not isinstance(approval, dict):
        return None, True
    decision = approval.get("decision")
    if decision is None:
        return None, False
    if isinstance(decision, str) and decision in _APPROVAL_DECISIONS:
        return decision, False
    return None, True


def _execution_state(item: dict) -> str | None:
    state = item.get("executionState") or item.get("status")
    if not isinstance(state, str) or not state or len(state) > 40:
        return None
    return state if state in _KNOWN_EXECUTION_STATES else None


def classify_write_state(item: dict) -> str | None:
    """把写工具条目的执行与审批记录归并为五态之一；非写工具返回 None。

    状态优先取 `executionState`（空串回退 `status`），损坏或未知值不视为已执行。
    审批结论与执行记录冲突时宁可标为「结果未知，需核对」，也不编造成功或未执行。
    """
    if not isinstance(item, dict):
        return None
    tool_name = item.get("toolName")
    if not isinstance(tool_name, str) or tool_name not in WRITE_TOOLS:
        return None
    decision, approval_invalid = _approval_decision(item)
    state = _execution_state(item)
    if approval_invalid:
        return "outcome_unknown"
    if decision == "deny":
        if state is None or state in _PRE_EXECUTION_STATES or state in {
                "not_approved", "not_executed", "failed"}:
            return "not_approved"
        return "outcome_unknown"
    if decision == "expired":
        if state is None or state in _PRE_EXECUTION_STATES or state in {
                "not_approved", "not_executed", "failed"}:
            return "not_executed"
        return "outcome_unknown"
    if decision == "approve":
        if state == "completed":
            return "completed"
        if state == "failed":
            return "failed"
        if state in _PRE_EXECUTION_STATES or state == "not_executed":
            return "not_executed"
        # 已拒绝的审批状态与 approve 记录冲突；executing/running/未知同样无法证明结果。
        return "outcome_unknown"
    if state == "completed":
        return "completed"
    if state == "failed":
        return "failed"
    if state == "not_approved":
        return "not_approved"
    if state in _PRE_EXECUTION_STATES or state == "not_executed":
        return "not_executed"
    # executing / running / outcome_unknown / 缺失 / 未知状态：外部副作用无法确认。
    return "outcome_unknown"


def _clean_identifier(value: Any, *, limit: int = 128) -> str:
    """有界单行标识：替换孤立代理项、压平控制字符与换行，避免伪造额外账本行。"""
    if not isinstance(value, str):
        return ""
    text = wire_text(value)
    cleaned = "".join(
        " " if ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029" else char
        for char in text
    )
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > limit:
        cleaned = cleaned[:limit - 1] + "…"
    return cleaned


def write_ledger_records(items: Iterable[dict]) -> list[dict]:
    """按稳定顺序归并写操作记录；重复调用或重复输入不产生重复行。

    同一逻辑调用的修订（`revises` / 同一 `toolCallId`）保留首次出现的位置并采用
    最后一条记录的状态。输出字段只含白名单最小标识，不携带原始参数。
    """
    records: list[dict] = []
    slots: dict[object, int] = {}
    aliases: dict[str, object] = {}
    for item in items:
        state = classify_write_state(item)
        if state is None:
            continue
        tool_name = item["toolName"]
        item_id = _clean_identifier(item.get("id"))
        call_id = _clean_identifier(item.get("toolCallId"))
        revises = _clean_identifier(item.get("revises"))
        turn_id = _clean_identifier(item.get("turnId"))
        if revises and revises in aliases:
            key = aliases[revises]
        elif call_id and call_id in aliases:
            key = aliases[call_id]
        elif not call_id and item_id and item_id in aliases:
            key = aliases[item_id]
        else:
            key = None
        if key is None:
            key = call_id or revises or item_id or ("anonymous", tool_name, turn_id, state)
        prior = records[slots[key]] if key in slots else None
        record = {
            "toolName": tool_name,
            "turnId": turn_id or (prior["turnId"] if prior else ""),
            "toolCallId": call_id or (prior["toolCallId"] if prior else "") or item_id or revises,
            "itemId": (prior["itemId"] if prior and prior["itemId"] else item_id),
            "state": state,
            "label": WRITE_STATE_LABELS[state],
        }
        if prior is not None:
            records[slots[key]] = record
        else:
            slots[key] = len(records)
            records.append(record)
        for alias in (item_id, call_id, revises):
            if alias:
                aliases.setdefault(alias, key)
    return records


def _format_record(record: dict) -> str:
    parts = [f"工具={record['toolName']}"]
    if record["turnId"]:
        parts.append(f"回合={record['turnId']}")
    call_id = record["toolCallId"]
    if call_id:
        parts.append(f"调用={call_id}")
    item_id = record["itemId"]
    if item_id and item_id != call_id:
        parts.append(f"条目={item_id}")
    parts.append(f"状态={record['label']}")
    return "- " + " | ".join(parts)


def _truncation_marker(omitted: int, total: int, kept: int) -> str:
    return (
        f"- …已截断 {omitted} 条较早写操作记录（共 {total} 条，仅保留最近 {kept} 条；"
        "完整记录仍以会话原始条目与审批为准）。"
    )


def render_write_ledger(items: Iterable[dict]) -> str:
    """生成有界账本文本；没有写操作时返回空串。

    固定行数与字符上限同时覆盖标题与截断标注；超限时保留最近的记录并明确
    写出截断条数，较早记录仍可从原始会话条目与审批记录核对。
    """
    records = write_ledger_records(items)
    if not records:
        return ""
    lines = [_format_record(record) for record in records]
    total = len(lines)
    full = "\n".join([WRITE_LEDGER_HEADER, *lines])
    if total + 1 <= WRITE_LEDGER_MAX_LINES and len(full) <= WRITE_LEDGER_MAX_CHARACTERS:
        return full
    max_body = max(0, WRITE_LEDGER_MAX_LINES - 2)
    start_limit = max(0, total - max_body)
    for start in range(start_limit, total + 1):
        kept = total - start
        marker = _truncation_marker(start, total, kept)
        candidate = "\n".join([WRITE_LEDGER_HEADER, marker, *lines[start:]])
        if len(candidate) <= WRITE_LEDGER_MAX_CHARACTERS:
            return candidate
    return "\n".join([WRITE_LEDGER_HEADER, _truncation_marker(total, total, 0)])[
        :WRITE_LEDGER_MAX_CHARACTERS
    ]
