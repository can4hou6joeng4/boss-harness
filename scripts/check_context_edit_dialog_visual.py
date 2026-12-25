#!/usr/bin/env python3
"""核对上下文编辑弹窗的 CPUI 纯视觉切片与既有编辑/焦点/草稿契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ContextEditDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/context-edit-dialog.css"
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
        'import "../styles/context-edit-dialog.css";',
        'className="context-edit-dialog context-edit-surface"',
        '<div className="context-edit-body" ref={bodyRef}>',
        'aria-label="当前模型上下文状态"',
        'role="status"',
        'role="alert"',
        'data-context-edit-action="restore"',
        'data-context-edit-action="exclude"',
        'data-context-edit-action="replace"',
        'data-context-edit-reload',
        "shouldFocusContextEditAction",
        "sourceDigest",
        "confirmClose",
        "CONTEXT_EDIT_MAX_TEXT_LENGTH",
    )
    count = sum(_expect(fragment in component, f"ContextEditDialog 缺少 {fragment}") for fragment in fragments)
    count += _expect(component.count('data-context-edit-action=') == 3, "data-context-edit-action 数量变化")
    count += _expect(".context-edit-surface" in style, "CSS 未限定 context-edit-surface 作用域")
    scoped = all(
        ".context-edit-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:context-edit-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在上下文编辑弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-danger", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留动作焦点回执", "shouldFocusContextEditAction" in component and "actionFocus.current" in component),
        ("保留乐观并发摘要", "sourceDigest" in component),
        ("保留未保存关闭确认", "confirmClose" in component and "再次关闭将丢弃" in component),
        ("保留草稿码点计数", "CONTEXT_EDIT_MAX_TEXT_LENGTH" in component and "formatCount(draftLength)" in component),
        ("保留状态与错误播报", 'role="status"' in component and 'role="alert"' in component),
        ("保留忙碌禁用", "disabled={saving}" in component and "disabled={blocked" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把会话数据写入新属性", not re.search(r"href=|src=|data-(?!context-edit)[a-z-]+=\{", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_context_edit_dialog_visual.py" in docs, "技术文档缺少 ContextEditDialog guard 说明")
    except (OSError, ValueError) as error:
        print(f"ContextEditDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ContextEditDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
