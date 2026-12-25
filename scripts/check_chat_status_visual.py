#!/usr/bin/env python3
"""核对审批倒计时与工具耗时标记的 CPUI 纯视觉切片与既有时钟契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DEADLINE = "apps/desktop/src/renderer/src/components/ApprovalDeadline.tsx"
TIMING = "apps/desktop/src/renderer/src/components/ToolTiming.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/chat-status.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _check_structures(deadline: str, timing: str, style: str) -> int:
    count = 0
    deadline_fragments = (
        'import "../styles/chat-status.css";',
        "chat-status-surface",
        'const now = useLocalNow();',
        'if (urgency === "unknown") return null;',
        'title="审批等待时间有限；到期后按未批准处理。"',
        "approvalRemainingText(deadline, now)",
    )
    count += sum(_expect(fragment in deadline, f"ApprovalDeadline 缺少 {fragment}") for fragment in deadline_fragments)
    timing_fragments = (
        'import "../styles/chat-status.css";',
        "chat-status-surface",
        "const now = useLocalNow(running, 1_000);",
        "toolTimingLabel(toolUse, now)",
        "return text ? ",
    )
    count += sum(_expect(fragment in timing, f"ToolTiming 缺少 {fragment}") for fragment in timing_fragments)
    scoped = all(
        ".chat-status-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:approval-deadline|tool-timing)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在聊天内联状态作用域内")
    count += _expect(all(token in style for token in ("--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-motion-fast")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(deadline: str, timing: str, style: str) -> int:
    checks = (
        ("保留倒计时未知兜底", 'if (urgency === "unknown") return null;' in deadline),
        ("保留到期紧迫样式钩子", "is-${urgency}" in deadline),
        ("保留运行中每秒刷新", "useLocalNow(running, 1_000)" in timing),
        ("保留耗时缺省不渲染", "return text ? " in timing and ": null" in timing),
        ("不新增危险 DOM", all(all(value not in source for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")) for source in (deadline, timing))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把审批或耗时数据写入新属性", not re.search(r"href=|src=|data-[a-z-]+=\{", deadline + timing)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        deadline = _read(DEADLINE)
        timing = _read(TIMING)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(deadline, timing, style)
        behaviors = _check_behaviors(deadline, timing, style)
        _expect("check_chat_status_visual.py" in docs, "技术文档缺少 ChatStatus guard 说明")
    except (OSError, ValueError) as error:
        print(f"ChatStatus visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ChatStatus visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
