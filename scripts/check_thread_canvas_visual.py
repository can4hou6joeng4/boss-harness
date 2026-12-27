#!/usr/bin/env python3
"""Verify the ConversationArea core layout CPUI surface and compatibility boundaries."""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-canvas.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
LOGIN = ROOT / "apps/desktop/src/renderer/src/styles/login-sidebar.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
MARKER = "thread-canvas-surface"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED = {
    None: {
        ".thread-canvas-surface.thread-workspace",
        ".thread-canvas-surface .messages-container",
        ".thread-canvas-surface .messages-inner",
        ".thread-canvas-surface .thread-composer-wrapper",
        ".thread-canvas-surface .thread-composer-inner",
    },
    REDUCED: {".thread-canvas-surface .messages-container"},
}
TOKENS = ("--cpui-surface", "--cpui-space-3", "--cpui-space-4")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def matching_brace(text: str, opening: int, end: int) -> int:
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

def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules: list[tuple[str | None, str, str]] = []
    seen: set[tuple[str | None, str]] = set()

    def walk(start: int, end: int, context: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = " ".join(cleaned[cursor:opening].split())
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if context is not None or prelude != REDUCED:
                    raise ValueError("未登记或嵌套 at-rule：" + prelude)
                walk(opening + 1, closing, prelude)
            else:
                if "," in prelude or "*" in prelude or "::" in prelude:
                    raise ValueError("禁止逗号、通配或伪元素 selector")
                selector = prelude
                if selector not in ALLOWED.get(context, set()):
                    raise ValueError("越界 selector：" + selector)
                key = (context, selector)
                if key in seen:
                    raise ValueError("重复 selector：" + selector)
                seen.add(key)
                rules.append((context, selector, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return rules

def style_errors(style: str) -> list[str]:
    errors: list[str] = []
    if re.search(r"@import|@font-face|\burl\s*\(|!important|(?:^|[;{}\s])(?:position|z-index|pointer-events|user-select|content|filter)\s*:", style, re.I):
        errors.append("存在危险 CSS 资源或交互属性")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", style, re.I):
        errors.append("存在硬编码颜色")
    try:
        rules = parse_rules(style)
    except ValueError as error:
        return [str(error)]
    selectors = {(context, selector) for context, selector, _ in rules}
    expected = {(context, selector) for context, values in ALLOWED.items() for selector in values}
    if selectors != expected:
        errors.append("selector 集合漂移")
    for context, selector, body in rules:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = (part.strip().lower() for part in declaration.split(":", 1))
            if context == REDUCED and not (prop == "scroll-behavior" and value == "auto"):
                errors.append("reduced-motion 只允许 scroll-behavior:auto")
            if context != REDUCED and prop.startswith("--") and not prop.startswith("--cpui-") and prop != "--thread-content-max-width":
                errors.append("未登记自定义属性")
    for token in TOKENS:
        if token not in style:
            errors.append("缺少 CPUI token " + token)
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", style):
        errors.append("存在旧变量")
    return errors

def main() -> int:
    try:
        component = COMPONENT.read_text(encoding="utf-8")
        style = STYLE.read_text(encoding="utf-8")
        app_css = APP_CSS.read_text(encoding="utf-8")
        replica = REPLICA.read_text(encoding="utf-8")
        login = LOGIN.read_text(encoding="utf-8")
        settings = SETTINGS.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8")
        manifest = MANIFEST.read_text(encoding="utf-8")
        structures = 0
        structures += expect(component.count('import "../styles/thread-canvas.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count(f'<div className="thread-workspace thread-sub-surface {MARKER}">') == 1, "根 marker 或旧 class 缺失")
        structures += expect(component.count('<div className="messages-container thread-status-surface" ref={scrollerRef} onScroll={handleScroll}>') == 1, "消息容器契约漂移")
        structures += expect(component.count('<div className="messages-inner">') == 1, "消息 inner 契约漂移")
        structures += expect(component.count('<div className="thread-composer-wrapper">') == 1 and component.count('<div className="thread-composer-inner composer-dock-notices-surface">') == 1, "Composer 容器契约漂移")
        errors = style_errors(style)
        structures += expect(not errors, "CSS 视觉边界失败：" + "；".join(errors))
        structures += expect("check_thread_canvas_visual.py" in docs and "check_thread_canvas_visual.py" in manifest, "文档或 manifest 未接线")
        structures += expect(".thread-workspace" in app_css and ".messages-container" in app_css and ".messages-inner" in app_css and ".thread-composer-wrapper" in app_css and ".thread-composer-inner" in app_css, "app.css 兼容基座缺失")
        structures += expect(".thread-workspace" in replica and ".messages-container" in replica and ".messages-inner" in replica and ".thread-composer-wrapper" in replica and ".thread-composer-inner" in replica, "replica.css 兼容基座缺失")
        structures += expect(".with-browser .messages-container" in login and ".with-browser .thread-composer-wrapper" in login and ".with-browser .scroll-to-bottom-btn" in login, "登录兼容覆盖缺失")
        structures += expect('html[data-density="compact"] .messages-inner' in settings, "紧凑密度兼容规则缺失")
        behavior = 0
        behavior += expect(".thread-composer-inner textarea" in (ROOT / "apps/desktop/src/renderer/src/data/usePlatformLogin.ts").read_text(encoding="utf-8"), "登录焦点查询缺失")
        behavior += expect(".messages-container" in component and "scrollerRef" in component and "messagesEndRef" in component, "滚动查询或 ref 契约缺失")
        behavior += expect("thread-canvas-surface" not in app_css and "thread-canvas-surface" not in replica, "marker 回流旧样式文件")
        behavior += expect(not re.search(r"(?:with-summary|with-browser|data-density|login-sidebar)", style), "状态或密度规则泄漏到 canvas")
        behavior += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(|ipcRenderer|window\.boss", component), "组件包含危险 runtime")
        mutations = (
            (style + "\n.body { display: block; }", "body selector"),
            (style.replace(".thread-canvas-surface .messages-container", ".messages-container", 1), "unscoped selector"),
            (style.replace("scroll-behavior: auto", "scroll-behavior: smooth", 1), "reduced motion"),
            (style.replace("var(--cpui-surface)", "var(--bg-window)", 1), "legacy variable"),
        )
        for mutated, label in mutations:
            behavior += expect(bool(style_errors(mutated)), label + " mutation 未被拒绝")
        print(f"ThreadCanvas visual: {structures} structural checks, {behavior} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"ThreadCanvas visual 检查失败：{error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
