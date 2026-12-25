#!/usr/bin/env python3
"""核对会话上下文面板的 CPUI 纯视觉切片与既有动作/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ContextPanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/context-panel-surface.css"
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
        'import "../styles/context-panel-surface.css";',
        'className="context-panel context-panel-surface"',
        'data-context-panel-action="refresh"',
        'data-context-panel-action="recheck"',
        'data-context-panel-action="plan"',
        'data-context-panel-action="start"',
        'data-context-panel-action="cancel"',
        'shouldFocusContextPanelAction',
        'actionFocus.current',
        'role="meter"',
        'aria-valuemin',
        'role="status"',
        'role="alert"',
    )
    count = sum(_expect(fragment in component, f"ContextPanel 缺少 {fragment}") for fragment in fragments)
    count += _expect(".context-panel-surface" in style, "CSS 未限定 context-panel-surface 作用域")
    scoped = all(
        ".context-panel-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:context-panel-|breakdown-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在上下文面板作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-warning", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-motion-normal")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留五个动作回执标记", component.count('data-context-panel-action="') == 5),
        ("保留动作焦点结算", component.count("shouldFocusContextPanelAction(") == 1 and 'actionFocus.current = null;' in component),
        ("保留预算比例语义", 'role="meter"' in component and "aria-valuenow" in component and "aria-valuetext" in component),
        ("保留状态与告警播报", 'role="status"' in component and 'role="alert"' in component),
        ("保留自动压缩表单绑定", 'id="context-auto-trigger"' in component and 'id="context-auto-keep"' in component),
        ("保留计划与任务详情", 'aria-label="整理计划"' in component and "context-panel-detail" in component),
        ("不新增动作标记", component.count("data-context-panel-action") == 5),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把会话数据写入新属性", not re.search(r"href=|src=|data-(?!context-panel-action)[a-z-]+=\{[^}]*(?:threadId|itemId|sourceDigest|jobId)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_context_panel_surface_visual.py" in docs, "技术文档缺少 ContextPanel guard 说明")
    except (OSError, ValueError) as error:
        print(f"ContextPanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ContextPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
