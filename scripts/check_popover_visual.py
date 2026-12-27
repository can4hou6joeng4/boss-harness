#!/usr/bin/env python3
"""核对共享 Popover portal 的 CPUI 视觉与交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/Popover.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/popover.css"

BASE_SELECTOR = ".ui-popover.ui-popover-portal[data-popover]"
ITEM_SELECTOR = ".ui-popover.ui-popover-portal [role^=\"menuitem\"]"
DISABLED_SELECTOR = ".ui-popover.ui-popover-portal [aria-disabled=\"true\"]"
REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
ALLOWED_SELECTORS = frozenset((
    BASE_SELECTOR,
    ITEM_SELECTOR + ":focus-visible",
    ITEM_SELECTOR,
    DISABLED_SELECTOR,
    "html[data-motion=\"reduced\"] " + BASE_SELECTOR,
))
TOKENS = ("--font-sans", "--btn-ghost-hover")

FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "important"),
    (re.compile(r"@import\b|\burl\s*\(", re.I), "external resource"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?"
                 r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I), "zero motion"),
    (re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\s*\(", re.I), "hard-coded color"),
    (re.compile(r"(?<![-\w])(?:black|blue|brown|cyan|fuchsia|gray|green|grey|lime|magenta|maroon|navy|olive|orange|pink|purple|red|silver|teal|violet|white|yellow)(?![-\w])", re.I), "named color"),
)

FORBIDDEN_RUNTIME = (
    (re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b", re.I), "network"),
    (re.compile(r"ipcRenderer|\bwindow\.boss\b|\b(?:ipc|rpc)\.invoke\b", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\.cookie\b", re.I), "storage"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|DOMParser", re.I), "HTML/DOM injection"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(|\brequire\s*\(", re.I), "dynamic code"),
    (re.compile(r"navigator\s*\.\s*clipboard|(?:window|globalThis)\s*\[\s*['\"](?:boss|require)['\"]s*\]", re.I), "clipboard/global escape"),
    (re.compile(r"(?:globalThis|window)\s*\[\s*['\"](?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame)['\"]s*\]s*\(", re.I), "bracket timer"),
)


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def clean_css(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    buffer: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    parts.append("".join(buffer).strip())
    return parts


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


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    text = clean_css(css)
    rules: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            prelude = text[cursor:opening].strip()
            closing = matching_brace(text, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = text[opening + 1:closing]
            if prelude.startswith("@media"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None or normalized != REDUCED_MEDIA:
                    raise ValueError(f"不允许的媒体查询：{prelude}")
                walk(opening + 1, closing, normalized)
            elif prelude.startswith("@keyframes"):
                if media is not None or prelude != "@keyframes popover-enter":
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                if not re.search(r"\b(?:from|to)\s*\{", body):
                    raise ValueError("keyframes 缺少 from/to")
            elif prelude.startswith("@"):
                raise ValueError(f"不允许的 at-rule：{prelude}")
            else:
                selectors = split_selectors(prelude)
                if len(selectors) != 1 or selectors[0] not in ALLOWED_SELECTORS:
                    raise ValueError(f"未登记 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现嵌套样式：{prelude}")
                rules.append((media, selectors[0], body.strip()))
            cursor = closing + 1

    walk(0, len(text), None)
    return rules


def style_problems(css: str) -> list[str]:
    text = clean_css(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(text)]
    if any(f"var({token}" not in text for token in TOKENS):
        problems.append("共享令牌缺失")
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return problems + [str(error)]
    base_motion = {selector for media, selector, body in rules
                   if media is None and selector == BASE_SELECTOR
                   and re.search(r"\b(?:transition|animation)\s*:", body)}
    reduced = {selector for media, selector, _ in rules if media == REDUCED_MEDIA}
    if not base_motion.issubset(reduced):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems


def without_ts_comments(source: str) -> str:
    return re.sub(r"//.*?$|/\*.*?\*/", "", source, flags=re.M | re.S)


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    source = without_ts_comments(component)
    structural = 0
    behavior = 0

    structural += expect(component.count('import "../styles/popover.css";') == 1, "Popover 样式导入必须唯一")
    structural += expect(component.count('data-popover=""') == 1 and 'role="menu"' in component, "portal marker 或 menu role 缺失")
    structural += expect('tabIndex={-1}' in component and 'aria-label={label}' in component, "menu 焦点或 aria-label 缺失")
    structural += expect('hidden aria-hidden="true"' in component, "触发器 marker 必须隐藏")
    structural += expect('aria-haspopup", "menu"' in component and 'aria-controls", id' in component and 'aria-expanded", "true"' in component, "触发器 ARIA 接线缺失")
    structural += expect('createPortal(' in component and 'document.body' in component and "[aria-modal='true']" in component, "portal host 选择契约缺失")
    structural += expect('setAttribute("role", "menuitem")' in component and 'data-menu-row' in component and 'focusFirst(menu' in component, "菜单项焦点契约缺失")
    structural += expect('document.addEventListener("pointerdown"' in component and 'document.addEventListener("focusin"' in component and 'window.addEventListener("keydown"' in component, "外部点击/焦点/键盘监听缺失")
    structural += expect('removeEventListener("pointerdown"' in component and 'removeEventListener("focusin"' in component and 'removeEventListener("keydown"' in component, "监听清理缺失")
    structural += expect(not style_problems(style), "CSS 安全边界失败：" + ";".join(style_problems(style)))
    structural += expect(not any(pattern.search(source) for pattern, _ in FORBIDDEN_RUNTIME), "组件引入未登记 runtime 能力")

    behavior += expect('ResizeObserver(schedulePosition)' in component and 'MutationObserver(()' in component, "位置与菜单项观察器缺失")
    behavior += expect('window.visualViewport?.addEventListener("resize"' in component and 'window.visualViewport?.addEventListener("scroll"' in component, "visualViewport 监听缺失")
    behavior += expect('event.key === "Escape"' in component and 'event.key === "Tab"' in component and 'event.isComposing' in component, "Escape/Tab/IME 键盘契约缺失")
    behavior += expect('aria-controls' in component and 'addedAttributes.forEach' in component, "触发器 ARIA 属性清理缺失")
    behavior += expect('returnFocus?.focus' in component and 'selection' in component and 'switch' in component, "焦点回退原因契约缺失")
    behavior += expect('visibility: position ? "visible" : "hidden"' in component and 'maxHeight' in component, "定位可见性与视口高度契约缺失")
    behavior += expect('data-side={position?.side' in component and 'onPointerEnter={onPointerEnter}' in component, "方向与指针回调契约缺失")

    runtime_mutations = (
        ('fetch("https://example.test")', "network"),
        ('window.boss.invoke("x")', "IPC/RPC"),
        ('sessionStorage.setItem("x", "y")', "storage"),
        ('element.innerHTML = "x"', "HTML/DOM injection"),
        ('DOMParser()', "HTML/DOM injection"),
        ('eval("x")', "dynamic code"),
        ('require("fs")', "dynamic code"),
        ('navigator.clipboard.writeText("x")', "clipboard/global escape"),
        ('globalThis["setTimeout"](() => {}, 1)', "bracket timer"),
    )
    for mutation, label in runtime_mutations:
        mutated = source + "\n" + mutation
        behavior += expect(any(pattern.search(mutated) for pattern, _ in FORBIDDEN_RUNTIME), f"runtime 变异未拒绝：{label}")

    style_mutations = (
        (style + "\n.ui-popover.ui-popover-portal, body { color: var(--cpui-foreground); }", "未登记 selector"),
        (style + "\n.ui-popover.ui-popover-portal[data-popover] { background: url(https://example.test/x); }", "external resource"),
        (style + "\n.ui-popover.ui-popover-portal[data-popover] { color: var(--cpui-foreground) !important; }", "important"),
        (style.replace(REDUCED_MEDIA, "@media (max-width: 700px)", 1), "不允许的媒体查询"),
    )
    for mutated, label in style_mutations:
        behavior += expect(any(label in problem for problem in style_problems(mutated)), f"样式变异未拒绝：{label}")

    print(f"Popover visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Popover visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
