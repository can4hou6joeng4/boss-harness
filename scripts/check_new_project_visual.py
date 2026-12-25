#!/usr/bin/env python3
"""核对新建项目弹窗的 CPUI 纯视觉切片与既有创建/校验契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/new-project.css"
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
        'import "../styles/new-project.css";',
        'title="新建项目"',
        'className="compact-dialog new-project-surface"',
        'className="dialog-form new-project-form"',
        "autoFocus",
        "PROJECT_NAME_MAX_LENGTH",
        "projectNameTooLongInput",
        'className="context-panel-warning" role="alert"',
        "创建项目",
        'setGroups(prev => [...prev, { id, name: projectName.trim(), sessions: [] }])',
    )
    count = sum(_expect(fragment in component, f"AppShell 缺少 {fragment}") for fragment in fragments)
    count += _expect(".new-project-surface" in style, "CSS 未限定 new-project-surface 作用域")
    scoped = all(
        ".new-project-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:new-project-form|context-panel-warning|solid-button)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在新建项目弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留名称长度校验", "PROJECT_NAME_MAX_LENGTH" in component and "projectNameTooLongInput" in component),
        ("保留超限播报", 'className="context-panel-warning" role="alert"' in component),
        ("保留空名称禁用", "disabled={!projectName.trim() || projectNameTooLongInput}" in component),
        ("保留创建回调", "setGroups(prev => [...prev, { id, name: projectName.trim(), sessions: [] }])" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_new_project_visual.py" in docs, "技术文档缺少 NewProject guard 说明")
    except (OSError, ValueError) as error:
        print(f"NewProject visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"NewProject visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
