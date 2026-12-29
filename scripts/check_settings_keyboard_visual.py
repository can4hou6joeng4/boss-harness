#!/usr/bin/env python3
"""核对 SettingsDialog 键盘分区的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-keyboard.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_keyboard_visual.py"
SCOPE = ".settings-keyboard-surface"

TOKENS = (
    "--cpui-muted", "--cpui-border", "--cpui-surface", "--cpui-foreground",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-4",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-motion-fast", "--ui-font-size",
)
REQUIRED = (
    SCOPE, SCOPE + " .settings-intro", SCOPE + " .settings-shortcut",
    SCOPE + " .settings-shortcut kbd", SCOPE + " .settings-keyboard-footer",
    SCOPE + " .settings-button", SCOPE + " .settings-button:hover",
    SCOPE + " .settings-button:focus-visible",
)
DECLARATION_CONTRACT = {
    SCOPE: ("display: flex;", "flex-direction: column;", "min-width: 0;"),
    SCOPE + " .settings-shortcut kbd": (
        "min-width: 24px;",
        "padding: 3px 6px;",
        "border: 1px solid var(--cpui-border);",
        "border-radius: 5px;",
        "background: var(--cpui-surface);",
    ),
    SCOPE + " .settings-button": (
        "transition: background-color var(--cpui-motion-fast), border-color var(--cpui-motion-fast), color var(--cpui-motion-fast);",
    ),
    SCOPE + " .settings-button:hover": ("background: var(--cpui-surface);",),
    SCOPE + " .settings-button:focus-visible": ("outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",),
}
MUTATION_DECLARATIONS = (
    (SCOPE, "min-width: 0;"),
    (SCOPE + " .settings-shortcut kbd", "min-width: 24px;"),
    (SCOPE + " .settings-shortcut kbd", "padding: 3px 6px;"),
    (SCOPE + " .settings-shortcut kbd", "border: 1px solid var(--cpui-border);"),
    (SCOPE + " .settings-shortcut kbd", "border-radius: 5px;"),
    (SCOPE + " .settings-shortcut kbd", "background: var(--cpui-surface);"),
    (SCOPE + " .settings-button:hover", "background: var(--cpui-surface);"),
    (SCOPE + " .settings-button", "transition: background-color var(--cpui-motion-fast), border-color var(--cpui-motion-fast), color var(--cpui-motion-fast);"),
    (SCOPE + " .settings-button:focus-visible", "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);"),
)

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def selectors(css: str) -> set[str]:
    clean = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return {
        part.strip()
        for block in re.findall(r"([^{}]+)\{[^{}]*\}", clean)
        for part in block.split(",")
        if part.strip() and not part.strip().startswith("@")
    }

def declaration_errors(css: str) -> list[str]:
    errors: list[str] = []
    for selector, declarations in DECLARATION_CONTRACT.items():
        match = re.search(rf"(?ms){re.escape(selector)}\s*\{{([^{{}}]*)\}}", css)
        body = match.group(1) if match else ""
        for declaration in declarations:
            if declaration not in body:
                errors.append(f"{selector} 缺少 {declaration}")
    return errors

def remove_declaration(css: str, selector: str, declaration: str) -> str:
    pattern = rf"(?ms)({re.escape(selector)}\s*\{{)([^{{}}]*)(\}})"
    match = re.search(pattern, css)
    if not match:
        return css
    body = match.group(2)
    updated = body.replace(declaration, "", 1)
    return css[:match.start()] + match.group(1) + updated + match.group(3) + css[match.end():]

def check(component: str, style: str, legacy: str, docs: str, manifest: str) -> tuple[int, int]:
    structures = 0
    for condition, message in (
        ('import "../styles/settings-keyboard.css";' in component, "缺少键盘样式导入"),
        ('<div className="settings-keyboard-surface">' in component, "缺少键盘 surface marker"),
        ('section === "keyboard"' in component, "缺少 keyboard 分区"),
        ('shortcutKeyLabel(key, shortcutPlatform)' in component, "快捷键平台映射缺失"),
        ('onClick={openShortcuts}' in component, "openShortcuts 回调缺失"),
        (SCRIPT in manifest, "manifest 缺少守卫"),
        (all(token in style for token in TOKENS), "CPUI token 不完整"),
        (all(selector in selectors(style) for selector in REQUIRED), "scoped selector 不完整"),
        (not any(selector in legacy for selector in (".settings-shortcut", ".settings-keyboard-footer")), "旧 keyboard 规则回流"),
        ("0.01ms" in style and "0s" not in style, "reduced-motion 时长错误"),
        ("@import" not in style and "url(" not in style, "外部资源"),
        ("!important" not in style and not re.search(r"#[0-9a-fA-F]{3,8}", style), "危险样式值"),
        ("settings-keyboard-surface" in docs, "技术文档缺少说明"),
        (not declaration_errors(style), "键盘样式声明契约不完整"),
    ):
        structures += expect(condition, message)

    behavior_checks = (
        (all(title in component for title in ("新聊天", "切换侧栏", "发送消息", "输入框换行", "关闭对话框")), "快捷键条目不完整"),
        (component.count("<SettingRow key={shortcut.title}") == 1, "快捷键 SettingRow 映射变更"),
        ("currentCommandPlatform" in component, "平台检测缺失"),
        ("shortcutPlatform" in component, "平台状态缺失"),
        ("unsavedDraft" in component and "draftGuard" in component, "草稿门禁缺失"),
        ("onOpenShortcuts" in component or "openShortcuts" in component, "快捷键打开回调缺失"),
        ("dangerouslySetInnerHTML" not in component and "innerHTML" not in component, "危险 DOM"),
        (not re.search(r"\b(fetch|setTimeout|setInterval|ipcRenderer|window\.boss)\b", style), "样式引入运行时能力"),
        (all(not line.strip().startswith(".settings-shortcut") for line in style.splitlines()), "未作用域 keyboard selector"),
    )
    behaviors = sum(expect(condition, message) for condition, message in behavior_checks)
    for selector, declaration in MUTATION_DECLARATIONS:
        mutated = remove_declaration(style, selector, declaration)
        expect(mutated != style and declaration_errors(mutated), f"声明变异未拒绝：{selector} {declaration}")
        behaviors += 1
    return structures, behaviors

def main() -> int:
    try:
        structures, behaviors = check(read(COMPONENT), read(STYLE), read(LEGACY), read(DOCS), read(MANIFEST))
        require_documented_counts(read(DOCS), str(DOCS.relative_to(ROOT)), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"Settings keyboard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Settings keyboard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
