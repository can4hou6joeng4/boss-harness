#!/usr/bin/env python3
"""核对工作区说明内联编辑器的 CPUI 纯视觉切片与既有读取/保存/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/instructions-editor.css"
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
        'import "../styles/instructions-editor.css";',
        '<div className="context-panel-instructions-editor" ref={rootRef} role="group" aria-label="工作区常驻说明编辑器" tabIndex={-1}>',
        'id="workspace-instructions-text"',
        "data-instructions-save",
        'data-instructions-reload onClick={reload} disabled={loading || saving || !props.connected}',
        "shouldFocusInstructionsEntry",
        "保存后下一回合重新读取；内容只是上下文，不改变工具权限、审批要求或只读限制。",
    )
    count = sum(_expect(fragment in component, f"WorkspaceInstructionsEditor 缺少 {fragment}") for fragment in fragments)
    root = ".context-panel-instructions-editor"
    count += _expect(root in style, "CSS 未限定编辑器作用域")
    scoped = all(
        root in line
        for line in style.splitlines()
        if re.search(r"\.(?:context-panel-|workspace-instructions)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在编辑器作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留保存与重读焦点回执", "shouldFocusInstructionsEntry" in component and "data-instructions-save" in component and "data-instructions-reload" in component),
        ("保留字节上限播报", "formatCount(bytes)} / {formatCount(limit)} 字节" in component and "超出上限，无法保存" in component),
        ("保留未保存与丢弃确认", "confirmDiscard" in component and "确认丢弃修改" in component),
        ("保留断连与保存中锁定", "disabled={loading || saving || !props.connected}" in component and "正在保存，完成前不能关闭。" in component),
        ("保留错误与状态播报", 'role="alert"' in component and 'role="status"' in component),
        ("保留安全边界文案", "不改变工具权限、审批要求或只读限制" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把摘要或路径写入新属性", not re.search(r"href=|src=|data-(?!instructions-save|instructions-reload)[a-z-]+=\{", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_instructions_editor_visual.py" in docs, "技术文档缺少 InstructionsEditor guard 说明")
    except (OSError, ValueError) as error:
        print(f"InstructionsEditor visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"InstructionsEditor visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
