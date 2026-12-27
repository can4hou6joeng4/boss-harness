#!/usr/bin/env python3
"""核对工作区说明内联编辑器的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-instructions-editor.css"
CONTEXT_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/context-panel.css"
CONTEXT_SURFACE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/context-panel-surface.css"
WORKSPACE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-instructions.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MARKER = "workspace-instructions-editor-surface"
LEGACY_EDITOR_SELECTORS = (
    ".context-panel-instructions-editor",
    ".context-panel-instructions-editor-head",
    ".context-panel-instructions-editor-head span",
    ".context-panel-instructions-editor-field",
    ".context-panel-instructions-editor textarea",
    ".context-panel-instructions-editor textarea:focus-visible",
    ".context-panel-instructions-editor-actions",
    ".context-panel-instructions-editor-actions > span",
)
PARENT_SURFACE_SELECTORS = (
    ".context-panel-surface .context-panel-instructions-editor",
    ".context-panel-surface .context-panel-instructions-editor textarea",
    ".context-panel-surface .context-panel-instructions-editor textarea:focus-visible",
)
DIRECT_CHILD_SELECTOR = ".workspace-instructions-section > .context-panel-instructions-editor"

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def _matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    selectors.append("".join(buffer).strip())
    return [selector for selector in selectors if selector]


def _css_selectors(css: str) -> set[str]:
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors: set[str] = set()

    def walk(start: int, end: int) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                return
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0:
                return
            prelude = cleaned[cursor:opening].strip()
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                selectors.update(_split_selectors(prelude))
            cursor = closing + 1

    walk(0, len(cleaned))
    return selectors


def _editor_cleanup_errors(context_style: str, context_surface_style: str, workspace_style: str) -> list[str]:
    errors: list[str] = []
    context_selectors = _css_selectors(context_style)
    leaked = sorted(set(LEGACY_EDITOR_SELECTORS) & context_selectors)
    if leaked:
        errors.append("context-panel.css 保留编辑器旧布局：" + ", ".join(leaked))
    surface_selectors = _css_selectors(context_surface_style)
    missing_parent = [selector for selector in PARENT_SURFACE_SELECTORS if selector not in surface_selectors]
    if missing_parent:
        errors.append("context-panel-surface.css 缺少兼容覆写：" + ", ".join(missing_parent))
    if DIRECT_CHILD_SELECTOR not in _css_selectors(workspace_style):
        errors.append("workspace-instructions.css 缺少 direct-child 兼容规则")
    return errors


def check(component: str, style: str, context_style: str, context_surface_style: str, workspace_style: str, docs: str) -> tuple[int, int]:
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
    cleanup_errors = _editor_cleanup_errors(context_style, context_surface_style, workspace_style)
    structures += expect(not cleanup_errors, "编辑器旧布局清理边界失败：" + "；".join(cleanup_errors))
    mutated_context = context_style + "\n.context-panel-instructions-editor { margin: 0; }\n"
    structures += expect(_editor_cleanup_errors(mutated_context, context_surface_style, workspace_style), "旧 selector 回流 mutation 未触发守卫")
    mutated_surface = context_surface_style.replace(PARENT_SURFACE_SELECTORS[0], ".context-panel-surface .removed-editor")
    structures += expect(_editor_cleanup_errors(context_style, mutated_surface, workspace_style), "parent-surface 覆写删除 mutation 未触发守卫")
    mutated_workspace = workspace_style.replace(DIRECT_CHILD_SELECTOR, ".workspace-instructions-section > .removed-editor")
    structures += expect(_editor_cleanup_errors(context_style, context_surface_style, mutated_workspace), "direct-child 兼容规则删除 mutation 未触发守卫")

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
        structures, behaviors = check(
            read(COMPONENT),
            read(STYLE),
            read(CONTEXT_STYLE),
            read(CONTEXT_SURFACE_STYLE),
            read(WORKSPACE_STYLE),
            read(DOCS),
        )
    except (OSError, ValueError) as error:
        print(f"WorkspaceInstructionsEditor visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"WorkspaceInstructionsEditor visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
