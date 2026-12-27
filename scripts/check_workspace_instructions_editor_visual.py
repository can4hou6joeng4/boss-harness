#!/usr/bin/env python3
"""核对工作区说明内联编辑器的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-instructions-editor.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MARKER = "workspace-instructions-editor-surface"

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def check(component: str, style: str, docs: str) -> tuple[int, int]:
    structures = 0
    for fragment in (
        'import "../styles/workspace-instructions-editor.css";',
        f'className="context-panel-instructions-editor {MARKER}"',
        'role="group" aria-label="工作区常驻说明编辑器" tabIndex={-1}',
        'id="workspace-instructions-text"',
        "data-instructions-save",
        "data-instructions-reload",
        "ref={textareaRef}",
        "shouldFocusInstructionsEntry",
    ):
        structures += expect(fragment in component, f"组件缺少 {fragment}")
    structures += expect(f".{MARKER}" in style, "样式缺少独立 surface marker")
    structures += expect(style.count(f".{MARKER}") >= 1, "样式 marker 使用异常")
    structures += expect(all(token in style for token in (
        "--cpui-surface", "--cpui-border", "--cpui-background",
        "--cpui-foreground", "--cpui-muted", "--cpui-danger",
        "--cpui-focus-ring-width", "--cpui-focus-ring-color",
        "--cpui-motion-fast", "--cpui-space-",
    )), "样式未使用完整 CPUI tokens")
    structures += expect("@media (max-width: 640px)" in style, "缺少 640px 窄窗规则")
    structures += expect("@media (prefers-reduced-motion: reduce)" in style, "缺少 reduced-motion 规则")
    structures += expect("0.01ms" in style and "0s" not in style, "动效时长不符合 CPUI 契约")
    structures += expect("check_workspace_instructions_editor_visual.py" in docs, "技术文档缺少 guard 说明")
    structures += expect(".context-panel-instructions-editor {" not in style, "旧编辑器根选择器不得回流到新样式")

    behavior_checks = (
        ("保留保存回调", "onSaved" in component and "writeWorkspaceInstructions" in component),
        ("保留重读回调", "readWorkspaceInstructions" in component and "data-instructions-reload" in component),
        ("保留 dirty/saving 状态", "onDirtyChange" in component and "onSavingChange" in component),
        ("保留错误/状态播报", 'role="alert"' in component and 'role="status"' in component),
        ("保留字节上限", "超出上限，无法保存" in component and "formatCount(limit)" in component),
        ("保留确认丢弃", "确认丢弃修改" in component and "confirmDiscard" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不引入外部资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不引入危险 CSS 属性", not re.search(r"(?m)^\s*(?:position|z-index|pointer-events|user-select|content|filter)\s*:", style)),
        ("不新增运行时能力", not re.search(r"(?:fetch|ipcRenderer|window\.boss|setTimeout|setInterval|dangerouslySetInnerHTML|innerHTML)", component + style)),
        ("样式全部以 marker 开头", all(not line.strip().startswith(".context-panel-instructions-editor") for line in style.splitlines() if line.strip().startswith("."))),
    )
    behaviors = sum(expect(condition, message) for message, condition in behavior_checks)
    return structures, behaviors

def main() -> int:
    try:
        structures, behaviors = check(read(COMPONENT), read(STYLE), read(DOCS))
    except (OSError, ValueError) as error:
        print(f"WorkspaceInstructionsEditor visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"WorkspaceInstructionsEditor visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
