#!/usr/bin/env python3
"""核对运行状态弹窗的 CPUI 纯视觉切片与既有刷新/分区/核对焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/cockpit.css"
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
        'import "../styles/cockpit.css";',
        'className="cockpit-dialog cockpit-surface"',
        '<div className="cockpit-toolbar" ref={toolbarRef}>',
        'role="tablist" aria-label="运行状态分区"',
        'role="tab"',
        "aria-selected={activeTab === tab.key}",
        'data-cockpit-refresh',
        'data-cockpit-task-check',
        "shouldFocusCockpitRefresh",
        "shouldFocusTaskCheck",
        'role="tabpanel"',
    )
    count = sum(_expect(fragment in component, f"CockpitModal 缺少 {fragment}") for fragment in fragments)
    count += _expect(component.count("data-cockpit-task-check") == 1, "data-cockpit-task-check 数量变化")
    count += _expect(".cockpit-surface" in style, "CSS 未限定 cockpit-surface 作用域")
    scoped = all(
        ".cockpit-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:cockpit-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在运行状态弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留刷新焦点回执", "shouldFocusCockpitRefresh" in component and 'data-cockpit-refresh' in component),
        ("保留任务核对焦点回执", "shouldFocusTaskCheck" in component and 'data-cockpit-task-check' in component),
        ("保留分区键盘导航", "onTabKeyDown" in component and "role=\"tablist\"" in component),
        ("保留忙碌禁用", "disabled={!harnessUp || loading}" in component and "disabled={checking}" in component),
        ("保留读取状态播报", 'role="status"' in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把运行数据写入新属性", not re.search(r"href=|src=|data-(?!cockpit-)[a-z-]+=", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_cockpit_visual.py" in docs, "技术文档缺少 CockpitModal guard 说明")
    except (OSError, ValueError) as error:
        print(f"CockpitModal visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"CockpitModal visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
