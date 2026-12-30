#!/usr/bin/env python3
"""核对 NavigationRail Explore portal 菜单的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-explore-menu.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/navigation-menus.css"

SCOPE = ".rail-explore-menu-surface"
ROOT_SELECTOR = ".ui-popover.rail-explore-menu.rail-explore-menu-surface[data-popover]"
REQUIRED_SELECTORS = (
    ROOT_SELECTOR,
    f"{SCOPE} .menu-label",
    f"{SCOPE} .explore-menu-row",
    f"{SCOPE} .explore-menu-row:hover",
    f"{SCOPE} .explore-menu-row:focus-within",
    f"{SCOPE} .explore-menu-row > button",
    f"{SCOPE} .explore-menu-row > button:first-child",
    f"{SCOPE} .explore-menu-row > button:first-child > span",
    f"{SCOPE} .explore-menu-row > button:hover",
    f"{SCOPE} .explore-menu-row > button:focus-visible",
    f"{SCOPE} .explore-menu-row .explore-pin",
    f"{SCOPE} .explore-menu-row:hover .explore-pin",
    f"{SCOPE} .explore-menu-row:focus-within .explore-pin",
    f"{SCOPE} .explore-menu-row .explore-pin.is-pinned",
)
REQUIRED_TOKENS = (
    "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-5",
    "--cpui-control-height-md", "--cpui-motion-fast",
)
FORBIDDEN = (
    re.compile(r"!\s*important\b", re.I),
    re.compile(r"@import\b|\burl\s*\(", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I),
    re.compile(r"\b(?:var\(\s*)?--(?:text|btn|border|accent|bg-window)", re.I),
    re.compile(r"\b(?:transition|animation)\s*:\s*none\b|\b(?:transition|animation)(?:-duration)?\s*:\s*0+(?:\.0+)?(?:s|ms)\b", re.I),
)

REDUCED_MOTION = "@media (prefers-reduced-motion: reduce)"
REQUIRED_DECLARATIONS: dict[str, dict[str, str]] = {
    ROOT_SELECTOR: {
        "width": "248px",
        "max-width": "calc(100vw - var(--cpui-space-5))",
        "padding": "var(--cpui-space-1)",
        "border-color": "var(--cpui-border)",
        "background": "var(--cpui-surface)",
        "color": "var(--cpui-foreground)",
    },
    f"{SCOPE} .menu-label": {
        "padding": "var(--cpui-space-2) var(--cpui-space-2) var(--cpui-space-1)",
        "color": "var(--cpui-muted)", "font-size": "10px", "font-weight": "500",
    },
    f"{SCOPE} .explore-menu-row": {
        "display": "flex", "align-items": "center", "gap": "var(--cpui-space-1)",
        "border-radius": "var(--radius-md)",
    },
    f"{SCOPE} .explore-menu-row:hover": {"background": "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)"},
    f"{SCOPE} .explore-menu-row:focus-within": {"background": "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)"},
    f"{SCOPE} .explore-menu-row > button": {
        "display": "flex", "align-items": "center", "gap": "var(--cpui-space-2)",
        "min-width": "0", "min-height": "var(--cpui-control-height-md)",
        "padding": "var(--cpui-space-2)", "border": "0", "border-radius": "var(--radius-md)",
        "background": "transparent", "color": "var(--cpui-muted)", "cursor": "pointer",
        "font-size": "12px", "text-align": "left",
        "transition": "background-color var(--cpui-motion-fast), color var(--cpui-motion-fast)",
    },
    f"{SCOPE} .explore-menu-row > button:first-child": {"flex": "1"},
    f"{SCOPE} .explore-menu-row > button:first-child > span": {"flex": "1", "min-width": "0"},
    f"{SCOPE} .explore-menu-row > button:hover": {"color": "var(--cpui-foreground)"},
    f"{SCOPE} .explore-menu-row > button:focus-visible": {
        "color": "var(--cpui-foreground)",
    },
    f"{SCOPE} .explore-menu-row .explore-pin": {
        "flex": "none", "margin-right": "var(--cpui-space-1)", "padding": "var(--cpui-space-2)",
        "color": "var(--cpui-muted)", "opacity": "0",
    },
    f"{SCOPE} .explore-menu-row:hover .explore-pin": {"opacity": "1"},
    f"{SCOPE} .explore-menu-row:focus-within .explore-pin": {"opacity": "1"},
    f"{SCOPE} .explore-menu-row .explore-pin.is-pinned": {
        "opacity": "1", "background": "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)", "color": "var(--cpui-foreground)",
    },
}
ALLOWED_SELECTORS = frozenset(REQUIRED_DECLARATIONS)


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif quote:
            if char == "\\":
                escaped = True
            elif char == quote:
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


def declarations(body: str) -> dict[str, str]:
    return {match.group(1): re.sub(r"\s+", " ", match.group(2).strip()) for match in re.finditer(r"([\w-]+)\s*:\s*([^;{}]+)\s*;?", body)}


def css_blocks(css: str) -> list[tuple[str, dict[str, str], str]]:
    text = strip_comments(css)
    found: list[tuple[str, dict[str, str], str]] = []

    def walk(start: int, end: int, context: str = "") -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 规则缺少花括号")
            closing = matching_brace(text, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = text[cursor:opening].strip()
            body = text[opening + 1:closing]
            if prelude.startswith("@"):
                if prelude != REDUCED_MOTION or context:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, REDUCED_MOTION)
            else:
                if "{" in body or "}" in body:
                    raise ValueError(f"CSS 声明块嵌套异常：{prelude}")
                for selector in (part.strip() for part in prelude.split(",")):
                    found.append((selector, declarations(body), context))
            cursor = closing + 1

    walk(0, len(text))
    return found


def style_errors(css: str) -> list[str]:
    text = strip_comments(css)
    errors = ["Explore CSS 含禁止内容" for pattern in FORBIDDEN if pattern.search(text)]
    try:
        parsed = css_blocks(text)
    except ValueError as error:
        return errors + [str(error)]
    base_actual: dict[str, list[dict[str, str]]] = {}
    contexts: dict[str, set[str]] = {}
    for selector, values, context in parsed:
        if selector not in ALLOWED_SELECTORS:
            errors.append(f"Explore CSS selector 越界：{selector}")
        if context == "":
            base_actual.setdefault(selector, []).append(values)
        contexts.setdefault(selector, set()).add(context)
    for selector, required in REQUIRED_DECLARATIONS.items():
        entries = base_actual.get(selector, [])
        merged: dict[str, str] = {}
        for values in entries:
            merged.update(values)
        if (
            not entries
            or merged != required
            or any(not set(values).issubset(required) for values in entries)
        ):
            errors.append(f"Explore CSS 声明缺失或漂移：{selector}")
        expected_contexts = (
            {"", REDUCED_MOTION}
            if selector == f"{SCOPE} .explore-menu-row > button"
            else {""}
        )
        if contexts.get(selector, set()) != expected_contexts:
            errors.append(f"Explore CSS 媒体上下文缺失或漂移：{selector}")
    if contexts.get(f"{SCOPE} .explore-menu-row > button", set()) != {"", REDUCED_MOTION}:
        errors.append("Explore reduced-motion button 规则缺失或重复")
    return errors


def explore_block(source: str) -> str:
    start = source.find('<Popover open={menu === "explore"}')
    if start < 0:
        return ""
    end = source.find("</Popover>", start)
    return source[start:end if end >= 0 else len(source)]


def component_errors(source: str) -> list[str]:
    block = explore_block(source)
    if not block:
        return ["Explore Popover block 缺失"]
    required = (
        'className="rail-explore-menu rail-explore-menu-surface"', 'label="探索"', 'initialFocus={exploreFocus}',
        'contentRef={setExploreRef}', 'ITEMS.map(item =>', 'className="explore-menu-row"', 'data-menu-row',
        'key={item.id}', 'role="menuitem"', 'onClick={() => act(item.id)}',
        'aria-current={item.page === props.page ? "page" : undefined}', 'role="menuitemcheckbox"',
        'data-menu-keep-open', 'aria-checked={layout.pinned.includes(item.id)}', 'explore-pin', 'is-pinned',
        'onClick={() => pin(item.id)}',
    )
    return [f"Explore component contract 缺失：{item}" for item in required if item not in block]


def replace_in_explore(source: str, old: str, new: str) -> str:
    start = source.find('<Popover open={menu === "explore"}')
    end = source.find("</Popover>", start) if start >= 0 else -1
    if start < 0 or end < 0:
        return source
    block = source[start:end]
    if old not in block:
        return source
    return source[:start] + block.replace(old, new, 1) + source[end:]


def remove_declaration(source: str, selector: str, property_name: str) -> str:
    text = strip_comments(source)
    cursor = 0
    while True:
        start = text.find(f"{selector} {{", cursor)
        if start < 0:
            return source
        opening = source.find("{", start)
        closing = matching_brace(source, opening, len(source))
        if opening < 0 or closing < 0:
            return source
        body = source[opening + 1:closing]
        if re.search(rf"\b{re.escape(property_name)}\s*:", body):
            mutated = re.sub(rf"\s*{re.escape(property_name)}\s*:[^;]+;", "", body, count=1)
            return source[:opening + 1] + mutated + source[closing:]
        cursor = closing + 1


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    structural = 0
    behavior = 0

    structural += expect('../styles/navigation-explore-menu.css' in component, "缺少 Explore 菜单样式导入")
    structural += expect('className="rail-explore-menu rail-explore-menu-surface"' in component, "缺少 Explore 菜单 marker")
    structural += expect(not LEGACY.exists(), "navigation-menus.css 应已退役")
    structural += expect(not style_errors(style), "Explore 样式契约失败：" + ";".join(style_errors(style)))
    structural += expect(all(token in style for token in REQUIRED_TOKENS), "缺少 CPUI token")
    structural += expect(REDUCED_MOTION in style and "transition-duration: 0.01ms" in style, "reduced-motion 时长错误")
    structural += expect('content:' not in style and 'attr(' not in style, "Explore CSS 不得使用 content/attr")
    structural += expect(style.count(ROOT_SELECTOR) == 1, "Explore root selector 必须唯一")
    structural += expect(style.count(REDUCED_MOTION) == 1, "reduced-motion 区块应唯一")
    structural += expect(all(selector in style for selector in REQUIRED_DECLARATIONS), "缺少精确 scoped selector")
    structural += expect(all(pattern.search(style) is None for pattern in FORBIDDEN), "Explore CSS 含旧变量、硬编码颜色或危险动效")

    block_errors = component_errors(component)
    behavior += expect(not block_errors, "Explore 组件契约失败：" + ";".join(block_errors))
    behavior += expect('label="探索"' in component and 'initialFocus={exploreFocus}' in component, "Popover 焦点契约缺失")
    behavior += expect('contentRef={setExploreRef}' in component and 'onPointerEnter=' in component and 'onPointerLeave=' in component, "hover corridor 接线缺失")
    behavior += expect('data-menu-row' in explore_block(component) and 'role="menuitem"' in explore_block(component), "菜单行语义缺失")
    behavior += expect('role="menuitemcheckbox"' in explore_block(component) and 'data-menu-keep-open' in explore_block(component) and 'aria-checked=' in explore_block(component), "固定入口菜单契约缺失")
    behavior += expect('onClick={() => act(item.id)}' in explore_block(component) and 'onClick={() => pin(item.id)}' in explore_block(component), "导航/固定回调缺失")
    behavior += expect('exploreMode.current = "hover"' in component and 'exploreMode.current = "keyboard"' in component, "hover/keyboard 模式缺失")
    behavior += expect('inTriangle(point' in component and 'scheduleHoverClose' in component, "Popover hover corridor 逻辑缺失")
    behavior += expect('event.isComposing' in component and 'event.keyCode === 229' in component, "IME 键盘保护缺失")
    behavior += expect('setMenu(null)' in component and 'closeExplore' in component, "菜单关闭回执缺失")
    behavior += expect('aria-current={item.page === props.page ? "page" : undefined}' in explore_block(component), "当前页面 aria 契约缺失")
    behavior += expect('explore-pin.is-pinned' in style and 'opacity: 0' in style and 'opacity: 1' in style, "固定入口视觉状态缺失")
    mutations = (
        (replace_in_explore(component, "onClick={() => act(item.id)}", "onClick={() => act(item.name)}"), component_errors, "act 参数"),
        (replace_in_explore(component, "onClick={() => pin(item.id)}", "onClick={() => pin(item.name)}"), component_errors, "pin 参数"),
        (replace_in_explore(component, 'aria-current={item.page === props.page ? "page" : undefined}', ""), component_errors, "aria-current"),
        (replace_in_explore(component, '"is-pinned"', '"is-sticky"'), component_errors, "pinned class"),
        (replace_in_explore(component, "key={item.id}", "key={item.title}"), component_errors, "row key"),
        (replace_in_explore(component, "aria-checked={layout.pinned.includes(item.id)}", "aria-checked={false}"), component_errors, "pinned aria state"),
        (remove_declaration(style, f"{SCOPE} .menu-label", "padding"), style_errors, "label padding"),
        (remove_declaration(style, f"{SCOPE} .explore-menu-row", "gap"), style_errors, "row gap"),
        (remove_declaration(style, f"{SCOPE} .explore-menu-row > button", "transition"), style_errors, "button transition"),
        (remove_declaration(style, f"{SCOPE} .explore-menu-row .explore-pin", "opacity"), style_errors, "pin opacity"),
        (
            style.replace(
                f"{SCOPE} .explore-menu-row > button:focus-visible {{\n"
                "  color: var(--cpui-foreground);\n"
                "}",
                f"{SCOPE} .explore-menu-row > button:focus-visible {{\n"
                "  color: var(--cpui-foreground);\n"
                "  outline: none;\n"
                "}",
                1,
            ),
            style_errors,
            "local focus geometry",
        ),
        (style.replace("var(--cpui-space-5)", "var(--cpui-space-4)", 1), style_errors, "root width token"),
    )
    for mutated, checker, label in mutations:
        original = component if checker is component_errors else style
        expect(mutated != original, f"mutation 未改变输入：{label}")
        errors = checker(mutated)
        behavior += expect(bool(errors), f"mutation 未触发契约守卫：{label}")

    print(f"Navigation Explore menu visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Navigation Explore menu visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
