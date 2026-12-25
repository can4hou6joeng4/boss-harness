#!/usr/bin/env python3
"""核对键盘快捷键弹窗的 CPUI 纯视觉边界。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/KeyboardShortcutsModal.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/keyboard-shortcuts.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
GUIDE = "docs/DESKTOP_GUIDE.md"
MANIFEST = "scripts/check_manifest.txt"

COMPONENT_FRAGMENTS = (
    'import "../styles/keyboard-shortcuts.css";',
    'if (!isOpen) return null;',
    'const platform = currentCommandPlatform();',
    'return <ModalSurface title="键盘快捷键" onClose={onClose} className="shortcuts-dialog">',
    '<div className="shortcuts-content">',
    'GROUPS.map(group =>',
    '<section key={group.title}>',
    'group.shortcuts.map(([keys, description]) =>',
    '<div className="shortcut-row" key={keys}>',
    '<kbd>{shortcutKeyLabel(keys, platform)}</kbd>',
    'className="dialog-note"',
)

DATA_FRAGMENTS = (
    'const GROUPS:',
    'const FOOTER =',
    'currentCommandPlatform()',
    'shortcutKeyLabel(keys, platform)',
    'platform === "mac"',
    'onClose={onClose}',
    'title="键盘快捷键"',
)

CSS_FRAGMENTS = (
    '.surface-dialog.shortcuts-dialog {',
    'width: min(620px, calc(100vw - 32px));',
    'overflow: hidden;',
    '.shortcuts-dialog > .surface-heading {',
    '.shortcuts-dialog > .surface-heading h2 {',
    '.shortcuts-dialog > .surface-heading .titlebar-btn:focus-visible,',
    '.shortcuts-dialog button:focus-visible {',
    'outline: 2px solid var(--accent-cyan);',
    '.shortcuts-dialog .shortcuts-content {',
    'overscroll-behavior: contain;',
    '.shortcuts-dialog .shortcuts-content section {',
    '.shortcuts-dialog .shortcuts-content h3 {',
    '.shortcuts-dialog .shortcut-row {',
    '.shortcuts-dialog .shortcut-row:hover {',
    '.shortcuts-dialog .shortcut-row kbd {',
    '.shortcuts-dialog .dialog-note {',
    '@media (max-width: 699px) {',
    '@media (prefers-reduced-motion: reduce) {',
    'transition: none;',
)

REPLICA_FRAGMENTS = (
    '.shortcuts-dialog { width: min(560px, 94vw); }',
    '.shortcuts-content { padding: 4px 24px 24px; overflow: auto; }',
    '.shortcuts-content section { margin-bottom: 20px; }',
    '.shortcut-row { display: flex;',
    '.shortcut-row kbd { border: 1px solid var(--border-color);',
)

SCOPES = (".surface-dialog.shortcuts-dialog", ".shortcuts-dialog")
FORBIDDEN = (
    (re.compile(r"@import\b"), "@import"),
    (re.compile(r"!important\b"), "!important"),
    (re.compile(r"url\s*\("), "外部资源"),
    (re.compile(r"#[0-9a-fA-F]{3,8}\b"), "硬编码颜色"),
    (re.compile(r"(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\("), "rgb/hsl 字面量"),
    (re.compile(r'content\s*:\s*(?!["\']{2})'), "伪元素文案"),
    (re.compile(r"\bdisplay\s*:\s*none\b"), "隐藏快捷键状态"),
    (re.compile(r"\bvisibility\s*:\s*hidden\b"), "隐藏快捷键状态"),
)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def missing(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label} 缺少：{fragment}" for fragment in fragments if fragment not in text]


def rules(styles: str) -> list[str]:
    clean = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    return [" ".join(match.group(1).split()) for match in re.finditer(r"([^{}]+)\{[^{}]*\}", clean)]


def style_problems(styles: str, replica: str) -> list[str]:
    found = missing(styles, CSS_FRAGMENTS, STYLES)
    for pattern, label in FORBIDDEN:
        if pattern.search(styles):
            found.append(f"{STYLES} 不得包含 {label}")
    for selector in rules(styles):
        if selector.startswith("@"):
            continue
        for item in selector.split(","):
            candidate = " ".join(item.split())
            if candidate and not any(candidate == scope or candidate.startswith(scope + " " ) or candidate.startswith(scope + ":") for scope in SCOPES):
                found.append(f"选择器未限定在快捷键弹窗作用域：{candidate}")
    if "keyboard-shortcuts.css" in replica:
        found.append(f"{REPLICA} 不得导入 keyboard-shortcuts.css")
    found.extend(missing(replica, REPLICA_FRAGMENTS, REPLICA))
    return found


def component_problems(component: str) -> list[str]:
    found = missing(component, COMPONENT_FRAGMENTS + DATA_FRAGMENTS, COMPONENT)
    if component.count('import "../styles/keyboard-shortcuts.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次 keyboard-shortcuts.css")
    if component.count('className="shortcuts-dialog"') != 1:
        found.append(f"{COMPONENT} 必须恰好挂载一次 shortcuts-dialog className")
    return found


def expect_clean(problems: list[str], label: str) -> int:
    if problems:
        details = "；".join(problems)
        raise ValueError(f"快捷键弹窗守卫变化 {label}：{details}")
    return 1


def expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"快捷键弹窗守卫变化 {label} 未检出")
    return 1


def structure() -> int:
    component, styles, replica = read(COMPONENT), read(STYLES), read(REPLICA)
    problems = component_problems(component) + style_problems(styles, replica)
    if problems:
        raise ValueError("快捷键弹窗纯视觉边界不一致：" + "；".join(problems))
    return len(COMPONENT_FRAGMENTS) + len(DATA_FRAGMENTS) + len(CSS_FRAGMENTS) + len(REPLICA_FRAGMENTS) + 2


def behaviors() -> int:
    component, styles, replica = read(COMPONENT), read(STYLES), read(REPLICA)
    checked = expect_clean(component_problems(component), "干净组件")
    checked += expect_clean(style_problems(styles, replica), "干净样式")
    checked += expect_detected(component_problems(component.replace('import "../styles/keyboard-shortcuts.css";\n', "")), "缺少样式导入")
    checked += expect_detected(component_problems(component.replace('shortcutKeyLabel(keys, platform)', 'shortcutKeyLabel(keys, "other")')), "改动快捷键平台映射")
    checked += expect_detected(component_problems(component.replace('currentCommandPlatform()', 'currentCommandPlatform("changed")')), "改动平台判定")
    checked += expect_detected(component_problems(component.replace('GROUPS.map(group =>', '[] .map(group =>')), "改动快捷键分组")
    checked += expect_detected(style_problems(styles + "\n.shortcut-row { color: red; }\n", replica), "新增未限定选择器")
    checked += expect_detected(style_problems(styles.replace('background: var(--btn-ghost-hover);', 'background: #ffff00;'), replica), "硬编码快捷键颜色")
    checked += expect_detected(style_problems(styles + "\n.shortcuts-dialog .shortcut-row { content: 'x'; }\n", replica), "伪元素文案")
    checked += expect_detected(style_problems(styles + "\n.shortcuts-dialog .shortcut-row { transition: all 1s !important; }\n", replica), "important")
    checked += expect_detected(style_problems(styles, replica + "\n.keyboard-shortcuts.css\n"), "修改旧样式表边界")
    return checked


def documentation(structure_count: int, behavior_count: int) -> None:
    docs = read(DOCS)
    require_documented_counts(docs, DOCS, "check_keyboard_shortcuts_visual.py", structure_count, behavior_count)
    if "#check_keyboard_shortcuts_visualpy" not in docs or "键盘快捷键弹窗" not in docs:
        raise ValueError(f"{DOCS} 缺少快捷键弹窗视觉说明或索引")
    if "键盘快捷键弹窗" not in read(GUIDE) or "CPUI 0.4.3" not in read(GUIDE):
        raise ValueError(f"{GUIDE} 缺少快捷键弹窗 CPUI 视觉说明")
    if "Verify keyboard shortcuts visual  scripts/check_keyboard_shortcuts_visual.py" not in read(MANIFEST):
        raise ValueError(f"{MANIFEST} 缺少快捷键弹窗视觉守卫")


def main() -> int:
    try:
        structure_count = structure()
        behavior_count = behaviors()
        documentation(structure_count, behavior_count)
    except (OSError, ValueError) as error:
        print(f"快捷键弹窗视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"快捷键弹窗视觉边界一致：{structure_count} 项结构、{behavior_count} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
