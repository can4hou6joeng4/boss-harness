#!/usr/bin/env python3
"""核对共享 Popover portal 的 CPUI 视觉与交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/Popover.tsx"
SURFACE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/popover-surface.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import (  # noqa: E402
    declaration_names,
    parse_rules as parse_cascade_rules,
    property_family_matches,
    selector_mentions_class,
    selector_subject_has_class,
)

BASE_SELECTOR = ".ui-popover.ui-popover-portal[data-popover]"
SURFACE_SELECTOR = ".ui-popover.popover-surface"
ITEM_SELECTOR = ".ui-popover.ui-popover-portal [role^=\"menuitem\"]"
DISABLED_SELECTOR = ".ui-popover.ui-popover-portal [aria-disabled=\"true\"]"
REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
NARROW_MEDIA = "@media (max-width: 640px)"
ALLOWED_SELECTORS = frozenset((
    BASE_SELECTOR,
    SURFACE_SELECTOR,
    SURFACE_SELECTOR + "[data-popover]",
    ITEM_SELECTOR + ":focus-visible",
    ITEM_SELECTOR,
    DISABLED_SELECTOR,
    "html[data-motion=\"reduced\"] " + BASE_SELECTOR,
))
TOKENS = ("--font-sans", "--btn-ghost-hover", "--cpui-border", "--radius-xl", "--cpui-surface", "--shadow-popup", "--cpui-foreground")
BASE_DECLARATIONS = {
    "position": "fixed",
    "inset": "auto",
    "min-width": "min(210px, calc(100vw - 16px))",
    "max-width": "min(320px, calc(100vw - 16px))",
    "overflow": "auto",
    "overscroll-behavior": "contain",
    "z-index": "1600",
    "font-family": "var(--font-sans)",
    "outline": "none",
    "-webkit-app-region": "no-drag",
    "animation": "popover-enter 110ms ease-out",
}
MOTION_DECLARATIONS = {
    "animation-duration": "0.01ms",
    "animation-iteration-count": "1",
}
ITEM_FOCUS_DECLARATIONS = {
    "outline": "none",
    "background": "var(--btn-ghost-hover)",
}
DISABLED_DECLARATIONS = {
    "opacity": ".35",
    "cursor": "default",
}
THEME_DECLARATIONS = {
    "border-color": "var(--cpui-border)",
    "border-radius": "var(--radius-xl)",
    "background": "var(--cpui-surface)",
    "box-shadow": "var(--shadow-popup)",
    "color": "var(--cpui-foreground)",
}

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


def parse_rules(css: str, allowed_media: tuple[str, ...] = (REDUCED_MEDIA,)) -> list[tuple[str | None, str, str]]:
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
                if media is not None or normalized not in allowed_media:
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
                motion_prefixed = selectors[0].startswith("html[data-motion=\"reduced\"] ") if selectors else False
                if motion_prefixed:
                    selectors = [selectors[0].removeprefix("html[data-motion=\"reduced\"] ").strip()]
                if len(selectors) != 1 or selectors[0] not in ALLOWED_SELECTORS:
                    raise ValueError(f"未登记 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现嵌套样式：{prelude}")
                rules.append(("html[data-motion=\"reduced\"]" if motion_prefixed else media, selectors[0], body.strip()))
            cursor = closing + 1

    walk(0, len(text), None)
    return rules


def style_problems(surface_css: str) -> list[str]:
    combined_text = clean_css(surface_css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(combined_text)]
    if any(f"var({token}" not in combined_text for token in TOKENS):
        problems.append("共享令牌缺失")
    try:
        surface_rules = parse_rules(surface_css, (REDUCED_MEDIA, NARROW_MEDIA))
    except ValueError as error:
        return problems + [str(error)]

    def declarations_of(body: str) -> dict[str, str]:
        declarations: dict[str, str] = {}
        for declaration in body.split(";"):
            if not declaration.strip():
                continue
            name, separator, value = declaration.partition(":")
            if not separator or name.strip() in declarations:
                raise ValueError("声明格式无效或重复")
            declarations[name.strip()] = value.strip()
        return declarations

    expected_groups = (
        (None, BASE_SELECTOR, BASE_DECLARATIONS),
        (None, ITEM_SELECTOR + ":focus-visible", ITEM_FOCUS_DECLARATIONS),
        (None, DISABLED_SELECTOR, DISABLED_DECLARATIONS),
        (None, SURFACE_SELECTOR, THEME_DECLARATIONS),
        (REDUCED_MEDIA, BASE_SELECTOR, MOTION_DECLARATIONS),
        ("html[data-motion=\"reduced\"]", BASE_SELECTOR, MOTION_DECLARATIONS),
        (NARROW_MEDIA, SURFACE_SELECTOR + "[data-popover]", {"max-width": "min(300px, calc(100vw - 20px))"}),
    )
    try:
        for media, selector, expected in expected_groups:
            entries = [(media_, selector_, body) for media_, selector_, body in surface_rules
                       if media_ == media and selector_ == selector]
            if len(entries) != 1:
                problems.append(f"登记规则缺失或重复：{selector or media}")
                continue
            if declarations_of(entries[0][2]) != expected:
                problems.append(f"登记声明失配：{selector}")
    except ValueError:
        problems.append("声明格式无效或重复")
    base_motion = {selector for media, selector, body in surface_rules
                   if media is None and selector == BASE_SELECTOR
                   and re.search(r"\b(?:transition|animation)\s*:", body)}
    reduced = {selector for media, selector, _ in surface_rules if media == REDUCED_MEDIA}
    if not base_motion.issubset(reduced):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems


def without_ts_comments(source: str) -> str:
    return re.sub(r"//.*?$|/\*.*?\*/", "", source, flags=re.M | re.S)


LEGACY_SURFACE_ROOTS = ("background", "box-shadow", "color", "border-color", "border-radius")


def _has_argument_mentions(selector: str, token: str) -> bool:
    pattern = re.compile(r":has\s*\(", re.I)
    for match in pattern.finditer(selector):
        cursor = match.end()
        depth = 1
        quote = ""
        escaped = False
        while cursor < len(selector) and depth:
            char = selector[cursor]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif quote:
                if char == quote:
                    quote = ""
            elif char in "'\"":
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            cursor += 1
        inner = selector[match.end():cursor - 1]
        if selector_mentions_class(inner, token, include_functional=True):
            return True
    return False


def _legacy_popover_subject(selector: str) -> bool:
    return (selector_subject_has_class(selector, "ui-popover")
            or _has_argument_mentions(selector, "ui-popover"))


def legacy_surface_problems(css: str, *, require_root: bool = True) -> list[str]:
    rules = [rule for rule in parse_cascade_rules(css) if _legacy_popover_subject(rule.selector)]
    if not rules:
        return ["legacy Popover 根规则缺失"] if require_root else []
    problems: list[str] = []
    for rule in rules:
        forbidden = property_family_matches(declaration_names(rule.body), LEGACY_SURFACE_ROOTS)
        if forbidden:
            problems.append(f"legacy Popover surface 声明残留：{rule.selector}: {', '.join(forbidden)}")
    return problems


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    surface_style = SURFACE_STYLE.read_text(encoding="utf-8")
    legacy_style = LEGACY_STYLE.read_text(encoding="utf-8")
    app_style = APP_STYLE.read_text(encoding="utf-8")
    source = without_ts_comments(component)
    structural = 0
    behavior = 0

    structural += expect('import "../styles/popover.css";' not in component, "旧 popover 基础层 import 不得回流")
    structural += expect(component.count('import "../styles/popover-surface.css";') == 1, "Popover surface 样式导入必须唯一")
    structural += expect(component.count('data-popover=""') == 1 and 'role="menu"' in component, "portal marker 或 menu role 缺失")
    structural += expect(component.count("popover-surface") == 2 and component.count("className={`ui-popover ui-popover-portal popover-surface") == 1, "popover-surface 只能出现在样式导入和 portal 根")
    structural += expect('tabIndex={-1}' in component and 'aria-label={label}' in component, "menu 焦点或 aria-label 缺失")
    structural += expect('hidden aria-hidden="true"' in component, "触发器 marker 必须隐藏")
    structural += expect('aria-haspopup", "menu"' in component and 'aria-controls", id' in component and 'aria-expanded", "true"' in component, "触发器 ARIA 接线缺失")
    structural += expect('createPortal(' in component and 'document.body' in component and "[aria-modal='true']" in component, "portal host 选择契约缺失")
    structural += expect('setAttribute("role", "menuitem")' in component and 'data-menu-row' in component and 'focusFirst(menu' in component, "菜单项焦点契约缺失")
    structural += expect('document.addEventListener("pointerdown"' in component and 'document.addEventListener("focusin"' in component and 'window.addEventListener("keydown"' in component, "外部点击/焦点/键盘监听缺失")
    structural += expect('removeEventListener("pointerdown"' in component and 'removeEventListener("focusin"' in component and 'removeEventListener("keydown"' in component, "监听清理缺失")
    structural += expect(not style_problems(surface_style), "CSS 安全边界失败：" + ";".join(style_problems(surface_style)))
    legacy_rules = [rule for rule in parse_cascade_rules(legacy_style) if _legacy_popover_subject(rule.selector)]
    legacy_body = " ".join(rule.body for rule in legacy_rules)
    structural += expect(
        bool(legacy_rules)
        and all(re.search(pattern, legacy_body) for pattern in (
            r"\bborder\s*:\s*1px solid var\(--border-color\)",
            r"\bbackdrop-filter\s*:\s*blur\(24px\)",
        ))
        and not legacy_surface_problems(legacy_style)
        and not legacy_surface_problems(app_style, require_root=False),
        "Popover legacy surface cascade boundary changed",
    )
    base_rules = [body for media, selector, body in parse_rules(surface_style, (REDUCED_MEDIA, NARROW_MEDIA)) if media is None and selector == BASE_SELECTOR]
    structural += expect(len(base_rules) == 1 and re.search(r"\bposition\s*:\s*fixed\s*;", base_rules[0]) and re.search(r"\bz-index\s*:\s*1600\s*;", base_rules[0]), "Popover fixed 定位或层级改变")
    structural += expect(len(base_rules) == 1 and all(re.search(pattern, base_rules[0]) for pattern in (r"\bmin-width\s*:", r"\bmax-width\s*:", r"\boverflow\s*:\s*auto\s*;", r"\bfont-family\s*:\s*var\(--font-sans\)")), "Popover 尺寸、滚动或字体契约缺失")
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

    marker_mutation = component + '\n<div className="popover-surface" />'
    behavior += expect(marker_mutation.count("popover-surface") != 2, "portal 根外的 surface marker 变异未拒绝")

    style_mutations = (
        (surface_style + "\n.ui-popover.ui-popover-portal, body { color: var(--cpui-foreground); }", "未登记 selector"),
        (surface_style + "\n.ui-popover.ui-popover-portal[data-popover] { background: url(https://example.test/x); }", "external resource"),
        (surface_style + "\n.ui-popover.ui-popover-portal[data-popover] { color: var(--cpui-foreground) !important; }", "important"),
        (surface_style.replace(REDUCED_MEDIA, "@media (max-width: 700px)", 1), "不允许的媒体查询"),
    )
    for mutated, label in style_mutations:
        behavior += expect(any(label in problem for problem in style_problems(mutated)), f"样式变异未拒绝：{label}")

    surface_mutations = (
        (surface_style.replace(SURFACE_SELECTOR + " {", SURFACE_SELECTOR + "[data-popover] {", 1), "登记规则缺失或重复"),
        (surface_style + "\n" + SURFACE_SELECTOR + " { position: fixed; }", "登记规则缺失或重复"),
        (surface_style.replace("border-radius: var(--radius-xl);", "border-radius: var(--radius-xl);\n  z-index: 9999;"), "登记声明失配"),
        (surface_style.replace("var(--cpui-surface)", "#fff"), "hard-coded color"),
    )
    for mutated, label in surface_mutations:
        problems = style_problems(mutated)
        if label == "surface 特异性扩大":
            rejected = not any(rule[1] == SURFACE_SELECTOR + "[data-popover]" for rule in parse_rules(mutated))
        else:
            rejected = any(label in problem for problem in problems)
        behavior += expect(rejected, f"surface 变异未拒绝：{label}")
    legacy_reject_mutations = (
        (legacy_style + "\n.ui-popover { background: var(--panel-glass); }", "重复根规则背景回流"),
        (legacy_style + "\n.shell .ui-popover { color: var(--text-main); }", "祖先 selector 回流"),
        (legacy_style + "\n.ui-popover:hover { border-radius: 8px; }", "伪类复合 selector 回流"),
        (legacy_style + "\n.ui-popover[data-popover] { color: var(--text-main); }", "属性复合 selector 回流"),
        (legacy_style + "\n[class~=\"ui-popover\"] { box-shadow: var(--shadow-popup); }", "带引号属性选择器回流"),
        (legacy_style + "\n[class~=ui-popover] { background-color: var(--panel-glass); }", "无引号属性选择器回流"),
        (legacy_style + "\n[class^=\"ui-popover\"] { color: var(--text-main); }", "前缀属性选择器回流"),
        (legacy_style + "\n:is(.ui-popover) { background: var(--panel-glass); }", ":is 函数 selector 回流"),
        (legacy_style + "\n:where(.ui-popover) { box-shadow: var(--shadow-popup); }", ":where 函数 selector 回流"),
        (legacy_style + "\n:has(.ui-popover) { border-color: var(--cpui-border); }", ":has 函数 selector 回流"),
        (legacy_style + "\n.ui-popover::after { background: var(--panel-glass); }", "伪元素 selector 回流"),
        (legacy_style + "\n.ui-popover, .other { color: var(--text-main); }", "逗号列表回流"),
        (legacy_style + "\n@media (min-width: 1px) { .ui-popover { background: var(--panel-glass); } }", "单行媒体查询回流"),
        (legacy_style + "\n.ui-popove\\72 { color: var(--text-main); }", "转义 class 回流"),
        (legacy_style + "\n.ui-popover { border-color: var(--accent-cyan); }", "border-color 长属性回流"),
        (legacy_style + "\n.ui-popover { background-color: var(--panel-glass); }", "background-color 长属性回流"),
        (legacy_style + "\n.ui-popover { border-radius: 8px; }", "border-radius 长属性回流"),
        (legacy_style.replace(".ui-popover { position:", ".ui-popover { background: var(--panel-glass); position:", 1), "根规则内背景回流"),
    )
    for mutated, label in legacy_reject_mutations:
        behavior += expect(bool(legacy_surface_problems(mutated)), f"旧 Popover surface 声明回流未拒绝：{label}")
    legacy_safe_mutations = (
        (legacy_style + "\n.ui-popover-extra { background: var(--panel-glass); }", "相似 class 不应误报"),
        (legacy_style + "\n.ui-popover > button { background: transparent; }", "子元素规则不应误报"),
        (legacy_style + "\n.ui-popover.align-right { left: auto; right: 0; }", "对齐修饰规则不应误报"),
        (legacy_style + "\n.ui-popover { border: 1px solid var(--border-color); }", "边框几何不应误报"),
    )
    for mutated, label in legacy_safe_mutations:
        behavior += expect(not legacy_surface_problems(mutated), f"旧级联边界误报：{label}")
    legacy_app_reject_mutations = (
        (app_style + "\n.ui-popover { background: var(--panel-glass); }", "app.css 根规则背景回流"),
        (app_style + "\n.shell .ui-popover:hover { border-color: var(--accent-cyan); }", "app.css 祖先伪类长属性回流"),
        (app_style + "\n[class~=\"ui-popover\"] { box-shadow: var(--shadow-popup); }", "app.css 属性选择器回流"),
    )
    for mutated, label in legacy_app_reject_mutations:
        behavior += expect(bool(legacy_surface_problems(mutated, require_root=False)), f"旧 Popover surface 声明回流未拒绝：{label}")
    legacy_app_safe_mutations = (
        (app_style + "\n.ui-popover-extra { background: var(--panel-glass); }", "app.css 相似 class 不应误报"),
        (app_style + "\n.ui-popover > button { background: transparent; }", "app.css 子元素规则不应误报"),
    )
    for mutated, label in legacy_app_safe_mutations:
        behavior += expect(not legacy_surface_problems(mutated, require_root=False), f"旧级联边界误报：{label}")
    behavior += expect(any("登记声明失配" in problem for problem in style_problems(surface_style.replace("calc(100vw - 20px)", "calc(100vw - 8px)"))), "窄窗最大宽度变异未拒绝")

    print(f"Popover visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Popover visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
