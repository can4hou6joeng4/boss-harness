#!/usr/bin/env python3
"""核对 SettingsDialog 的 CPUI scoped 视觉基座与设置行为边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-surface.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_settings_dialog_visual.py"
SCOPE = ".settings-dialog.settings-surface"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = {"@media (max-width: 640px)", REDUCED}
TOKENS = ("--cpui-border", "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast", "--cpui-motion-normal", "--cpui-space-1", "--cpui-space-2")
OLD_VARS = re.compile(r"var\(\s*--(?:text|border|panel|bg-|btn-|accent-|shadow|font|ui-font)", re.I)
FORBIDDEN = re.compile(r"!\s*important\b|@import\b|@font-face\b|\burl\s*\(|(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:s|ms)\b|#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\s*\(", re.I)
NAMED_COLOR = re.compile(r"(?<![-\w])(?:black|blue|cyan|green|orange|purple|red|white|yellow)(?![-\w])", re.I)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def clean(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)

def matching(text: str, opening: int, end: int) -> int:
    depth = 1; quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\": quote = ""
        elif char in "'\"": quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def selectors(prelude: str) -> list[str]:
    return [item.strip() for item in prelude.split(",") if item.strip()]

def scoped(selector: str) -> bool:
    return selector.startswith(SCOPE) and (len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#>+~[")

def parse(css: str) -> list[tuple[str | None, str, str]]:
    source = clean(css); result: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = source.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 未闭合")
            closing = matching(source, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不匹配")
            prelude = re.sub(r"\s+", " ", source[cursor:opening].strip()); body = source[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA: raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if not selectors(prelude) or any(not scoped(item) for item in selectors(prelude)): raise ValueError(f"越界 selector：{prelude}")
                if "{" in body or "}" in body: raise ValueError(f"不允许嵌套：{prelude}")
                result.append((media, prelude, body.strip()))
            cursor = closing + 1
    walk(0, len(source), None); return result

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def declaration_has_named_color(parsed: list[tuple[str | None, str, str]]) -> bool:
    for _, _, body in parsed:
        for declaration in body.split(";"):
            if ":" in declaration and NAMED_COLOR.search(declaration.split(":", 1)[1]):
                return True
    return False

def validate_css(css: str) -> list[tuple[str | None, str, str]]:
    parsed = parse(css)
    if OLD_VARS.search(css) or FORBIDDEN.search(css) or declaration_has_named_color(parsed):
        raise ValueError("CSS 含旧变量、硬编码颜色、外部资源或无效动效")
    return parsed

def main() -> int:
    try:
        component = clean(read(COMPONENT)); style = read(STYLE); docs = read(DOCS)
        parsed = parse(style); structures = 0; behavior = 0
        structures += expect(component.count('import "../styles/settings-surface.css";') == 1, "样式导入必须唯一")
        structures += expect('className="settings-dialog settings-surface"' in component, "settings-surface marker 缺失")
        structures += expect(all(token in style for token in TOKENS), "CPUI token 不完整")
        structures += len(parsed)
        structures += expect(any(media == "@media (max-width: 640px)" for media, _, _ in parsed), "缺少 640px 规则")
        structures += expect(any(media == REDUCED for media, _, _ in parsed), "缺少 reduced-motion 规则")
        structures += expect(not OLD_VARS.search(style) and not FORBIDDEN.search(style) and not declaration_has_named_color(parsed), "CSS 含旧变量、硬编码颜色、外部资源或无效动效")
        behavior += expect('role="dialog"' in component and 'aria-modal="true"' in component and 'aria-labelledby={titleId}' in component, "dialog ARIA 契约缺失")
        behavior += expect('data-settings-section={item.id}' in component and 'aria-current={section === item.id ? "page" : undefined}' in component, "导航选中契约缺失")
        behavior += expect("requestClose" in component and "selectSection" in component and "onUnsavedDraftChange" in component, "设置状态/关闭守卫契约缺失")
        behavior += expect("localStorage" in component and "useClipboardCopy" in component and "ConnectionSettings" in component, "设置持久化或连接行为契约缺失")
        for mutation, label in ((style + "\nbody { color: var(--cpui-foreground); }", "body"), (style.replace(SCOPE, SCOPE + "-evil", 1), "scope prefix"), (style.replace("var(--cpui-border)", "var(--text-main)", 1), "legacy var"), (style + "\n@supports (display: grid) { " + SCOPE + " { color: var(--cpui-foreground); } }", "at-rule"), (style.replace("0.01ms", "0s", 1), "zero motion")):
            try: validate_css(mutation)
            except ValueError: behavior += 1
            else: raise ValueError(f"样式 mutation 未拒绝：{label}")
        heading = "### " + chr(96) + SCRIPT + chr(96); start = docs.find(heading)
        if start < 0: raise ValueError(f"{DOCS} 缺少 {SCRIPT} 小节")
        section = docs[start:]; expected = "共 " + str(structures) + " 项结构、" + str(behavior) + " 项行为"
        if expected not in section.split("\n### ", 1)[0]: raise ValueError(f"{DOCS} 需说明检查 {structures} 项结构、{behavior} 项行为")
    except (OSError, ValueError) as error:
        print(f"Settings dialog visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"Settings dialog visual: {structures} structural checks, {behavior} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
