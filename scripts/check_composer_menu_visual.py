#!/usr/bin/env python3
"""核对 Composer portal 菜单的 CPUI scoped 视觉与交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/Composer.tsx"
MODEL_CONTROL = ROOT / "apps/desktop/src/renderer/src/shell/ComposerModelControl.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/composer-menu-cpui.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/composer-menus.css"

SCOPE = ".composer-cpui-menu"
REDUCED = "@media (prefers-reduced-motion: reduce)"
NARROW = "@media (max-width: 640px)"
ALLOWED_MEDIA = frozenset((REDUCED, NARROW))
ALLOWED_SELECTORS = frozenset(
    (
        ".ui-popover.ui-popover-portal.composer-cpui-menu[data-popover]",
        ".ui-popover.ui-popover-portal.composer-cpui-menu.composer-permission-menu[data-popover]",
        ".ui-popover.ui-popover-portal.composer-cpui-menu.composer-mode-menu[data-popover]",
        ".ui-popover.ui-popover-portal.composer-cpui-menu.composer-model-menu[data-popover]",
        ".ui-popover.ui-popover-portal.composer-cpui-menu.composer-skills-menu[data-popover]",
        ".composer-cpui-menu .composer-menu-heading",
        ".composer-cpui-menu > button",
        ".composer-cpui-menu > button:hover",
        ".composer-cpui-menu > button:focus-visible",
        ".composer-cpui-menu > button.is-active",
        ".composer-cpui-menu > button:disabled",
        ".composer-cpui-menu > button:disabled:hover",
        ".composer-cpui-menu > button > svg",
        ".composer-cpui-menu > button > span:not(.menu-shortcut):not(.composer-menu-badge):not(.composer-model-monogram)",
        ".composer-cpui-menu .composer-model-options > button",
        ".composer-cpui-menu .composer-model-options > button:hover",
        ".composer-cpui-menu .composer-model-options > button:focus-visible",
        ".composer-cpui-menu .composer-model-options > button.is-active",
        ".composer-cpui-menu .composer-model-options > button:disabled",
        ".composer-cpui-menu .composer-model-options > button:disabled:hover",
        ".composer-cpui-menu .composer-model-options > button > svg",
        ".composer-cpui-menu .composer-model-options > button > span:not(.menu-shortcut):not(.composer-menu-badge):not(.composer-model-monogram)",
        ".composer-cpui-menu small",
        ".composer-cpui-menu .composer-menu-footer",
        ".composer-cpui-menu .composer-menu-badge",
        ".composer-cpui-menu .composer-menu-search",
        ".composer-cpui-menu .composer-menu-search:focus-within",
        ".composer-cpui-menu .composer-menu-search input",
        ".composer-cpui-menu .composer-menu-search button",
        ".composer-cpui-menu .composer-menu-search button:hover",
        ".composer-cpui-menu .composer-model-options",
        ".composer-cpui-menu .composer-model-monogram",
        ".composer-cpui-menu .composer-menu-badge + .menu-check",
        ".composer-cpui-menu .composer-configured-model",
        ".composer-cpui-menu .composer-configured-model > span:nth-child(2)",
        ".composer-cpui-menu .composer-configured-model > .menu-check",
        ".composer-cpui-menu .composer-menu-empty",
        ".composer-cpui-menu.composer-skills-menu .composer-menu-empty",
        ".composer-cpui-menu .menu-divider",
        ".composer-cpui-menu .menu-shortcut",
        ".composer-cpui-menu .menu-check",
    )
)
TOKENS = (
    "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted",
    "--cpui-focus-ring-color",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-5",
    "--cpui-motion-fast", "--radius-md",
)
OLD_VAR = re.compile(r"var\(\s*--(?:bg-|text-|panel-|border-|btn-|accent-|composer-)", re.I)
UNREGISTERED_VAR = re.compile(r"var\(\s*--(?!cpui-|radius-md\b)[a-z0-9-]+", re.I)
HEX = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FN = re.compile(r"\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\s*\(", re.I)
NAMED = re.compile(r"(?<![-\w])(?:black|blue|brown|cyan|fuchsia|gray|green|grey|lime|magenta|maroon|navy|olive|orange|pink|purple|red|silver|teal|violet|white|yellow)(?![-\w])", re.I)
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "important"),
    (re.compile(r"@import\b|\burl\s*\(", re.I), "external resource"),
    (re.compile(r"(?<![-\w])(?:position|z-index|content)\s*:", re.I), "layout/content escape"),
    (re.compile(r"\b(?:display|visibility)\s*:\s*(?:none|hidden)\b", re.I), "hidden state"),
    (re.compile(r"\\", re.I), "CSS escape"),
)
RUNTIME = (
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b", re.I),
    re.compile(r"ipcRenderer|window\.boss|dangerouslySetInnerHTML|innerHTML|outerHTML", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|document\.cookie)\b", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
)


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def clean(text: str) -> str:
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
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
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
    text = clean(css)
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
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None or normalized not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的媒体查询：{prelude}")
                walk(opening + 1, closing, normalized)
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
    text = clean(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(text)]
    if OLD_VAR.search(text):
        problems.append("残留旧主题变量")
    if UNREGISTERED_VAR.search(text):
        problems.append("残留旧主题变量")
    if HEX.search(text) or COLOR_FN.search(text) or NAMED.search(text):
        problems.append("硬编码颜色")
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return problems + [str(error)]
    base_transitions = {selector for media, selector, body in rules if media is None and re.search(r"\btransition\s*:", body)}
    reduced_selectors = {selector for media, selector, _ in rules if media == REDUCED}
    if not base_transitions.issubset(reduced_selectors):
        problems.append("transition 缺少 reduced-motion 覆盖")
    for media, _, body in rules:
        if media == REDUCED and re.search(r"transition-duration\s*:", body) and "0.01ms" not in body:
            problems.append("reduced-motion 时长错误")
    return problems


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    model_control = MODEL_CONTROL.read_text(encoding="utf-8")
    menu_component = component + "\n" + model_control
    style = STYLE.read_text(encoding="utf-8")
    legacy = LEGACY.read_text(encoding="utf-8") if LEGACY.exists() else ""
    structural = 0
    behavior = 0
    structural += expect(component.count('import "../styles/composer-menu-cpui.css";') == 1, "样式导入必须唯一")
    structural += expect(menu_component.count("composer-cpui-menu") == 5, "五个 Composer portal 菜单 marker 缺失或重复")
    for menu in ("skills", "add", "permissions", "mode", "model"):
        marker = f'open={{menu === "{menu}"}}' if menu != "model" else "open={open}"
        structural += expect((component if menu != "model" else model_control).count(marker) == 1, f"{menu} 菜单开关缺失")
    structural += expect(component.count('className="composer-action-menu composer-skills-menu composer-cpui-menu"') == 1, "技能菜单 marker 缺失")
    structural += expect(component.count('className="composer-action-menu composer-cpui-menu"') == 1, "上下文菜单 marker 缺失")
    structural += expect(component.count('className="composer-action-menu composer-permission-menu composer-cpui-menu"') == 1, "权限菜单 marker 缺失")
    structural += expect(component.count('className="composer-action-menu composer-mode-menu composer-cpui-menu"') == 1, "模式菜单 marker 缺失")
    structural += expect(model_control.count('className="composer-action-menu composer-model-menu composer-cpui-menu"') == 1, "模型菜单 marker 缺失")
    structural += expect(all(token in style for token in TOKENS), "CPUI token 不完整")
    structural += expect(not style_problems(style), "CSS 安全边界失败：" + ";".join(style_problems(style)))
    structural += expect(NARROW in style and REDUCED in style, "缺少窄窗或 reduced-motion 规则")
    structural += expect(not any(pattern.search(menu_component) for pattern in RUNTIME), "组件引入未登记 runtime 能力")
    structural += expect(not any(f".ui-popover.composer-action-menu" in legacy_text for legacy_text in (legacy,)), "旧 portal selector 残留")
    structural += expect(not LEGACY.exists(), "composer-menus.css 旧文件仍存在")
    structural += expect(
        ".composer-cpui-menu > button.is-active" in style
        and ".composer-cpui-menu .composer-model-options > button.is-active" in style,
        "键盘活动项样式缺失",
    )

    behavior += expect(menu_component.count('role="menuitemcheckbox"') == 1, "技能 checkbox 菜单项契约改变")
    behavior += expect(menu_component.count('role="menuitemradio"') >= 7, "radio 菜单项契约缺失")
    behavior += expect(menu_component.count("data-menu-autofocus") == 2, "搜索自动聚焦契约改变")
    behavior += expect(menu_component.count("data-menu-keep-open") == 4, "保持菜单打开契约改变")
    behavior += expect("nativeEvent.isComposing" in menu_component and "event.keyCode === 229" in component, "IME 组合输入保护缺失")
    behavior += expect('closest(".composer-action-menu")' in model_control and ".composer-model-options > button" in model_control, "Popover 菜单查询契约改变")
    behavior += expect("aria-checked={selected}" in model_control and "aria-checked={selectedSkillIds.includes(skill.id)}" in component, "选中态 ARIA 缺失")
    behavior += expect("model.provider.slice(0, 1)" in model_control and "composer-model-monogram" in model_control, "模型 monogram 契约缺失")
    behavior += expect("composer-menu-badge" in menu_component and "composer-menu-footer" in menu_component, "菜单提示和 badge 契约缺失")
    behavior += expect("focusComposer()" in model_control and 'setModelQuery("")' in model_control and 'setSkillQuery("")' not in model_control, "焦点回退或搜索清除契约缺失")
    behavior += expect(
        component.count('aria-activedescendant={activeSkill ? `${skillListId}-option-${activeSkillIndex}` : undefined}') == 1
        and model_control.count('aria-activedescendant={activeModel ? `${modelListId}-option-${activeModelIndex}` : undefined}') == 1,
        "搜索框 aria-activedescendant 缺失",
    )
    behavior += expect(
        component.count('className={active ? "is-active" : undefined}') == 1
        and model_control.count('className={active ? "is-active" : undefined}') == 1,
        "搜索活动项可见选中态缺失",
    )
    behavior += expect(
        "options[0]" not in component and "selectableModels[0]" not in model_control
        and 'activeSkillIndex}`)?.click()' in component
        and "selectModel(activeModel.provider, activeModel.id)" in model_control,
        "Enter 未触发当前活动项",
    )
    behavior += expect(
        component.count("setSkillActiveIndex(0)") >= 3
        and model_control.count("setModelActiveIndex(0)") >= 3,
        "筛选变化或重新打开时活动项未重置",
    )

    mutations = (
        (style + "\n.composer-cpui-menu, body { color: var(--cpui-foreground); }", "未登记 selector"),
        (style.replace("var(--cpui-surface)", "var(--legacy-surface)", 1), "残留旧主题变量"),
        (style.replace("var(--cpui-surface)", "#fff", 1), "硬编码颜色"),
        (style.replace("@media (max-width: 640px)", "@media (max-width: 700px)", 1), "不允许的媒体查询"),
        (style + "\n.composer-cpui-menu { position: fixed; }", "layout/content escape"),
    )
    for mutated, expected in mutations:
        behavior += expect(any(expected in problem for problem in style_problems(mutated)), f"样式变异未拒绝：{expected}")
    print(f"Composer menu visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Composer menu visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
