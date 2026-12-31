#!/usr/bin/env python3
"""核对快速提问浮窗的 CPUI scoped visual contract。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SideChatModal.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/sidechat.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".sidechat-surface"
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " .sidechat-header-surface",
    SCOPE + " .sidechat-header-content",
    SCOPE + " .sidechat-header-icon",
    SCOPE + " .sidechat-header-surface .titlebar-btn",
    SCOPE + " .sidechat-header-surface .titlebar-btn:focus-visible",
    SCOPE + " .sidechat-messages-surface",
    SCOPE + " .sidechat-note",
    SCOPE + " .sidechat-notice",
    SCOPE + " .sidechat-message",
    SCOPE + " .sidechat-message-user",
    SCOPE + " .sidechat-message-assistant",
    SCOPE + " .sidechat-composer-surface",
    SCOPE + " .sidechat-composer-surface input",
    SCOPE + " .sidechat-composer-surface input:focus-visible",
    SCOPE + " .sidechat-composer-surface .send-arrow-btn",
    SCOPE + " .sidechat-composer-surface .send-arrow-btn:hover",
    SCOPE + " .sidechat-composer-surface .send-arrow-btn:active",
    SCOPE + " .sidechat-composer-surface .send-arrow-btn:disabled",
    SCOPE + " .sidechat-composer-surface .send-arrow-btn:focus-visible",
))
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll|createElement)\s*\(", r"WebSocket\s*\(",
    r"\beval\s*\(", r"\bimport\s*\(",
)
BLOCKED_LEGACY_PROPERTIES = frozenset((
    "position", "top", "right", "bottom", "left", "width", "height",
    "max-width", "max-height", "background", "background-color", "border",
    "border-color", "border-radius", "box-shadow", "z-index", "display",
    "flex", "flex-direction", "overflow", "padding", "gap", "color",
    "font-size", "font-weight", "outline", "transition", "transform",
))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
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
    if depth != 0:
        raise ValueError("CSS selector 括号不匹配")
    selectors.append("".join(buffer).strip())
    return selectors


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
        elif char in "'\"":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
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
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (prelude,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                result.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I):
        errors.append("硬编码颜色")
    if re.search(r"var\(--(?:bg|text|accent|border|user-bubble|btn-)", cleaned, re.I):
        errors.append("旧主题变量")
    if re.search(r"(?:^|[;{\s])content\s*:|\battr\s*\(|\\[0-9a-f]{2,6}", cleaned, re.I):
        errors.append("危险 CSS 能力")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned):
        errors.append("缺少 0.01ms")
    return errors


def legacy_errors(css: str) -> list[str]:
    errors: list[str] = []
    cleaned = strip_comments(css)
    pattern = re.compile(r"([^{}]+)\{([^{}]*)\}")
    for match in pattern.finditer(cleaned):
        selector_text, body = match.group(1).strip(), match.group(2)
        if selector_text.startswith("@"):
            continue
        declarations = {
            part.split(":", 1)[0].strip().lower()
            for part in body.split(";") if ":" in part
        }
        for selector in split_selectors(selector_text):
            if any(re.search(rf"(?<![\w-])\.{re.escape(token)}(?![\w-])", selector) for token in (
                "sidechat-floating-window", "sidechat-header", "sidechat-messages",
                "sidechat-note", "sidechat-notice", "sidechat-composer", "send-arrow-btn",
            )) and declarations.intersection(BLOCKED_LEGACY_PROPERTIES):
                errors.append("SideChat 旧级联回流")
    return errors


def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]


def assert_rejected(candidate: str, label: str, expected: str) -> None:
    errors = style_errors(candidate)
    if not any(expected in error for error in errors):
        raise ValueError(f"mutation 未命中目标诊断：{label}；诊断={errors}")


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"mutation 基线不唯一：{label}")
    return source.replace(old, new, 1)


def main() -> int:
    try:
        component, style, app_style, replica_style, docs = (
            read(COMPONENT), read(STYLE), read(APP_STYLE), read(REPLICA_STYLE), read(DOCS)
        )
        structures = 0
        structures += expect(component.count('import "../styles/sidechat.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="sidechat-floating-window sidechat-surface"') == 1, "根 surface marker 缺失")
        structures += expect(component.count('className="sidechat-header sidechat-header-surface"') == 1, "header marker 缺失")
        structures += expect(component.count('className="sidechat-messages sidechat-messages-surface"') == 1, "消息区 marker 缺失")
        structures += expect(component.count('className="sidechat-composer sidechat-composer-surface"') == 1, "composer marker 缺失")
        structures += expect(component.count('className={`sidechat-message sidechat-message-${m.role}`}') == 1, "消息角色 class 缺失")
        structures += expect(component.count('className="sidechat-header-content"') == 1 and component.count('className="sidechat-header-icon"') == 1, "标题图标 class 缺失")
        structures += expect('className="send-arrow-btn sidechat-send-button"' in component, "发送按钮 class 缺失")
        structures += expect('style={{' not in component and ' style={{' not in component, "SideChat 不得保留 inline style")
        structures += expect(len(parse_rules(style)) >= 18, "scoped 规则过少")
        structures += expect(all(token in style for token in (
            "--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted",
            "--cpui-border", "--cpui-accent", "--cpui-warning", "--cpui-focus-ring-width",
            "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-2", "--cpui-motion-fast",
        )), "CPUI token 不完整")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_errors(app_style) and not legacy_errors(replica_style), "旧 SideChat 级联不得回流")
        structures += expect("check_sidechat_visual.py" in docs, "技术参考缺少 SideChat guard 说明")

        behaviors = 0
        contracts = (
            ("role dialog", 'role="dialog"' in component),
            ("preview/live label", '快速提问 · 示例' in component and "PREVIEW_REPLY" in component),
            ("send focus", "shouldFocusSideChatComposer" in component and 'sendFocus.current = "wait"' in component),
            ("send disabled marker", "disabled={!canSubmit}" in component and "data-side-chat-send" in component),
            ("length alert", "MAX_MESSAGE_TEXT_LENGTH" in component and 'role="alert"' in component),
            ("status notices", 'role="status"' in component and "连接本地内核后才能提问。" in component),
            ("IME protection", "isComposing" in component and "keyCode === 229" in component),
            ("message role classes", "sidechat-message-user" in style and "sidechat-message-assistant" in style),
            ("modal boundary", 'role="dialog"' in component and 'aria-modal="true"' in component and "tabIndex={-1}" in component),
            ("modal stack", "import { isTopModal, popModal, pushModal } from \"../data/modalStack\";" in component and "pushModal(modalId.current, surface)" in component and "popModal(modalId.current)" in component and "if (!isTopModal(modalId.current)) return;" in component),
            ("modal portal", "createPortal(" in component and "document.body" in component),
            ("focus loop", 'event.key === "Tab"' in component and "event.shiftKey" in component and "surface.contains(active)" in component),
            ("dangerous runtime", not runtime_errors(component)),
        )
        for label, condition in contracts:
            behaviors += expect(condition, label + " 契约缺失")

        mutations = (
            (replace_once(style, ".sidechat-surface {\n  position: fixed;", "body {\n  position: fixed;", "body selector"), "body selector", "越界或未登记 selector"),
            (replace_once(style, ".sidechat-surface {\n  position: fixed;", ".sidechat-surface, .other {\n  position: fixed;", "mixed selector"), "mixed selector", "越界或未登记 selector"),
            (replace_once(style, ".sidechat-surface .sidechat-note,", ".sidechat-surface * ,", "wildcard descendant"), "wildcard descendant", "越界或未登记 selector"),
            (replace_once(style, "background: color-mix(in srgb, var(--cpui-surface) 90%, var(--cpui-background));", "background: rgb(0,0,0);", "RGB color"), "RGB color", "硬编码颜色"),
            (replace_once(style, "transition: border-color var(--cpui-motion-fast);", "transition: none;", "transition none"), "transition none", "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0s;", "zero duration"), "zero duration", "无效动效时长"),
            (replace_once(style, ".sidechat-surface .sidechat-message-assistant {\n  align-self: flex-start;\n  background: color-mix(in srgb, var(--cpui-foreground) 5%, var(--cpui-surface));\n  color: var(--cpui-foreground);", ".sidechat-surface .sidechat-message-assistant {\n  align-self: flex-start;\n  background: color-mix(in srgb, var(--cpui-foreground) 5%, var(--cpui-surface));\n  color: var(--text-main);", "legacy token"), "legacy token", "旧主题变量"),
        )
        for mutation, label, expected in mutations:
            assert_rejected(mutation, label, expected)
            behaviors += 1

        legacy_mutations = (
            ("\n.shell .sidechat-floating-window { background: var(--bg-window); }", "ancestor legacy"),
            ("\n.sidechat-floating-window, .other { background: var(--bg-window); }", "mixed legacy"),
            ("\n.sidechat-composer input { border: 1px solid var(--border-color); }", "input legacy"),
            ("\n.send-arrow-btn:hover { background: var(--btn-primary-hover); }", "button legacy"),
        )
        for addition, label in legacy_mutations:
            behaviors += expect(legacy_errors(app_style + addition), label + " 未被拦截")
        behaviors += expect(not legacy_errors(app_style + "\n.sidechat-floating-window-extra { background: var(--bg-window); }"), "相似 class 误报")
    except (OSError, ValueError) as error:
        print(f"SideChat visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SideChat visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
