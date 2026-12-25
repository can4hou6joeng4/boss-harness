#!/usr/bin/env python3
"""核对会话分支弹窗的 CPUI 纯视觉切片与既有切换/刷新/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/branch-dialog.css"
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

def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "../styles/branch-dialog.css";',
        'title="会话分支"',
        'className="rewind-dialog branch-dialog branch-dialog-surface"',
        'className="dialog-form branch-dialog-form"',
        'data-branch-owner',
        'data-branch-refresh',
        'data-branch-switch="confirm"',
        'data-branch-switch="cancel"',
        'shouldFocusBranchRefresh',
        'shouldFocusBranchSwitch',
        'aria-pressed',
        'aria-current',
        'role="status"',
        'role="alert"',
        'onRefresh',
        'onSwitch',
        'closeDisabled={state.switching}',
        'aria-label="确认切换"',
    )
    count = sum(_expect(fragment in component, f"BranchDialog 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".branch-dialog-surface") >= 16, "BranchDialog CSS 未保持完整作用域")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留刷新焦点回执", "refreshFocus" in component and "shouldFocusBranchRefresh" in component),
        ("保留切换焦点回执", "switchFocus" in component and "shouldFocusBranchSwitch" in component),
        ("保留行内确认焦点", "useInlineConfirmFocus" in component),
        ("保留摘要选项", "summarize && !summaryBlocked" in component and "summaryBlocked" in component),
        ("保留坏时间兜底", "formatIsoDateTime" in component and "timeOf(" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把分支数据写入新属性", not re.search(r"href=|src=|data-[a-z-]*=\{[^}]*sha256", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_branch_dialog_visual.py" in docs, "技术文档缺少 BranchDialog guard 说明")
    except (OSError, ValueError) as error:
        print(f"BranchDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"BranchDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
