#!/usr/bin/env python3
"""核对审批倒计时与工具耗时标签的 CPUI 纯视觉切片与既有时间 hook 契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DEADLINE = "apps/desktop/src/renderer/src/components/ApprovalDeadline.tsx"
TOOL = "apps/desktop/src/renderer/src/components/ToolTiming.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/timing.css"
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

def _check_structures(deadline: str, tool: str, style: str) -> int:
    deadline_fragments = (
        'import "../styles/timing.css";',
        "deadline-surface",
        "approvalUrgency(deadline, now)",
        'if (urgency === "unknown") return null;',
        "approvalRemainingText(deadline, now)",
    )
    count = sum(_expect(fragment in deadline, f"ApprovalDeadline 缺少 {fragment}") for fragment in deadline_fragments)
    tool_fragments = (
        'import "../styles/timing.css";',
        "timing-surface",
        "toolTimingLabel(toolUse, now)",
        "useLocalNow(running, 1_000)",
    )
    count += sum(_expect(fragment in tool, f"ToolTiming 缺少 {fragment}") for fragment in tool_fragments)
    count += _expect(".deadline-surface" in style and ".timing-surface" in style, "CSS 未限定两个作用域")
    scoped = all(
        any(root in line for root in (".deadline-surface", ".timing-surface"))
        for line in style.splitlines()
        if re.search(r"\.(?:is-soon|is-expired|svg)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在两个计时作用域内")
    count += _expect(all(token in style for token in ("--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-space-1")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(deadline: str, tool: str, style: str) -> int:
    checks = (
        ("保留到期紧迫度分级", 'is-${urgency}' in deadline and "approvalUrgency" in deadline),
        ("保留未知到期不显示", 'if (urgency === "unknown") return null;' in deadline),
        ("保留运行中每秒刷新", "useLocalNow(running, 1_000)" in tool),
        ("保留完成后定格", "toolTimingLabel(toolUse, now)" in tool and "endedAt" in tool),
        ("不自建定时器", all("setInterval" not in source and "setNow" not in source for source in (deadline, tool))),
        ("不新增危险 DOM", all(all(value not in source for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")) for source in (deadline, tool))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        deadline = _read(DEADLINE)
        tool = _read(TOOL)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(deadline, tool, style)
        behaviors = _check_behaviors(deadline, tool, style)
        _expect("check_timing_visual.py" in docs, "技术文档缺少 Timing guard 说明")
    except (OSError, ValueError) as error:
        print(f"Timing visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Timing visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
