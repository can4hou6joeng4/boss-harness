#!/usr/bin/env python3
"""核对输入框焦点替代，以及设置、Composer 与 Popover 焦点环的可见性。

搜索框与 Composer 为了统一外观会写 `outline: none`。一旦这样做，键盘
Tab 聚焦时浏览器默认焦点环消失；此时容器必须提供 `:focus-within` 的
边框或背景变化，否则界面没有任何可见反馈。设置弹窗的数字与模型输入
不得再用 `outline: none` 关闭共享焦点环，且焦点环在深浅主题下对输入
底色与所在面板都要达到 3:1。这里固定这些输入与容器的对应关系，并离线
实算 `--text-main` 焦点环的对比度；输入独占规则、宽泛选择器或 `outline-*`
长属性都不得覆盖共享焦点环。共享 Popover 的菜单项与空菜单根容器必须使用
完全内缩的 CPUI 焦点环，避免 `overflow: auto` 裁切，并实算焦点色对表面
的深浅主题对比度。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from style_contrast import (  # noqa: E402
    contrast_ratio,
    declarations,
    resolve_color,
    resolve_value,
    rule_bodies,
    rule_body,
    strip_comments,
    theme_variables,
)
from legacy_cascade import (  # noqa: E402
    class_attribute_selectors,
    class_tokens,
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    selector_subject,
    selector_subject_has_class,
    split_css_declarations,
    unescape_css,
)

STYLES = ROOT / "apps/desktop/src/renderer/src/styles"
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
SETTINGS = "apps/desktop/src/renderer/src/styles/settings.css"
COMPOSER = "apps/desktop/src/renderer/src/styles/composer-surface-visual.css"
POPOVER = "apps/desktop/src/renderer/src/styles/popover-surface.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SETTINGS_FOCUS_SELECTOR = (
    ".settings-dialog :is(button, select, a, input):focus-visible"
)
COMPOSER_FOCUS_SELECTOR = ".composer-cpui-surface:focus-within"
POPOVER_ROOT_FOCUS_SELECTOR = (
    ".ui-popover.ui-popover-portal[data-popover]:focus-visible"
)
POPOVER_ITEM_FOCUS_SELECTOR = (
    ".ui-popover.ui-popover-portal [role^=\"menuitem\"]:focus-visible"
)
POPOVER_FOCUS_OUTLINE = (
    "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
)
POPOVER_FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
SETTINGS_TARGETS = (
    (".settings-number-input", ".settings-dialog"),
    (".settings-model-input", ".settings-model-form"),
)
SETTINGS_BACKGROUND_TARGETS = (
    ".settings-number-input",
    ".settings-model-input",
    ".settings-dialog",
    ".settings-model-form",
)
MIN_FOCUS_CONTRAST = 3.0
SETTINGS_FOCUS_OUTLINE = (
    "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
)
SETTINGS_FOCUS_OFFSET = "var(--cpui-focus-ring-offset)"
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
    "--cpui-surface": (":root", "html:not(.dark)"),
    "--panel-bg": (":root", "html:not(.dark)"),
    "--cpui-background": (":root", "html:not(.dark)"),
    "--bg-app": (":root", "html:not(.dark)"),
    "--cpui-foreground": (":root", "html:not(.dark)"),
    "--text-main": (":root", "html:not(.dark)"),
    "--cpui-border": (":root", "html:not(.dark)"),
    "--border-color": (":root", "html:not(.dark)"),
    "--cpui-ring": (":root", "html:not(.dark)"),
    "--accent-cyan": (":root", "html:not(.dark)"),
    "--bg-window": (":root", "html:not(.dark)"),
    "--btn-ghost-hover": (":root", "html:not(.dark)"),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)
OUTLINE_VALUE = re.compile(
    r"(?P<width>\d+(?:\.\d+)?)px\s+(?P<style>solid|double|dashed|dotted)\s+(?P<color>.+)",
    re.IGNORECASE,
)
OUTLINE_PROPERTY = re.compile(r"outline(?:-[a-z-]+)?\Z")
BARE_CLASS_SELECTOR = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?class\s*\]",
    re.IGNORECASE,
)
COMPOSER_ROOT_CLASSES = (
    "composer-cpui-surface",
    "composer-surface",
    "home-composer",
    "composer-drop-active",
)
FOCUS_COLOR_MARKERS = (
    "var(--cpui-focus-ring-color)",
    "var(--cpui-ring)",
    "var(--accent-cyan)",
)
INPUTS = (
    (".workspace-pages-surface .page-search input", (".workspace-pages-surface .page-search:focus-within",)),
    (".search-dialog-surface .search-field input", (".search-dialog-surface .search-field:focus-within",)),
    (".composer-cpui-menu .composer-menu-search input", (".composer-cpui-menu .composer-menu-search:focus-within",)),
    (".composer-cpui-surface > textarea", (COMPOSER_FOCUS_SELECTOR,)),
    (".dialog-form input", (".dialog-form input:focus-visible",)),
    (".sidechat-surface .sidechat-composer-surface input", (".sidechat-surface .sidechat-composer-surface input:focus-visible",)),
    (".settings-number-input", (SETTINGS_FOCUS_SELECTOR,)),
    (".settings-model-input", (SETTINGS_FOCUS_SELECTOR,)),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _read_all() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(STYLES.glob("*.css"))
    )


def _declaration_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip()
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        if not separator or not normalized:
            return None
        pairs.append((normalized, value.strip()))
    return pairs


def _declaration_sequence(body: str) -> list[str] | None:
    pairs = _declaration_pairs(body)
    return None if pairs is None else [name for name, _ in pairs]


def _focus_override_names(body: str) -> tuple[list[str], bool]:
    names = _declaration_sequence(body)
    if names is None:
        return [], True
    forbidden = (
        property_family_matches(set(names), ("outline",))
        + property_family_matches(set(names), ("all",))
        + sorted(set(names) & set(PROTECTED_THEME_TOKENS))
    )
    return sorted(set(forbidden)), False


def _protected_token_problems(
    style_documents: dict[str, str],
) -> list[str]:
    return protected_theme_token_problems(
        style_documents,
        token_filename="tokens.css",
        allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
    )


def _normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())


def _rule_bodies(css: str, selector: str) -> list[str]:
    target = _normalized_selector(selector)
    return [
        rule.body
        for rule in parse_cascade_rules(css)
        if not rule.contexts and _normalized_selector(rule.selector) == target
    ]


def _outline_value_disables(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if re.search(r"(?:^|\s)(?:none|hidden)(?:\s|$)", normalized):
        return True
    if re.search(
        r"(?:^|\s)[+-]?0(?:\.0+)?"
        r"(?:px|pt|pc|in|cm|mm|q|em|rem|ch|ex|vw|vh|vmin|vmax|%)?"
        r"(?:\s|$)",
        normalized,
    ):
        return True
    if _contains_transparent_color(normalized):
        return True
    return normalized in {"#0000", "#00000000"}


def _disables_outline(body: str) -> bool:
    pairs = _declaration_pairs(body)
    if pairs is None:
        return True
    for name, value in pairs:
        normalized = " ".join(value.lower().split())
        if name == "all":
            return True
        if name == "outline" and _outline_value_disables(normalized):
            return True
        if name == "outline-style" and normalized in {"none", "hidden"}:
            return True
        if name == "outline-width" and re.fullmatch(
            r"[+-]?0(?:\.0+)?"
            r"(?:px|pt|pc|in|cm|mm|q|em|rem|ch|ex|vw|vh|vmin|vmax|%)?",
            normalized,
        ):
            return True
        if name == "outline-color" and _is_transparent_color(normalized):
            return True
    return False


TRANSPARENT_COLOR_FUNCTION = re.compile(
    r"^(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(.*"
    r"(?:,|/)\s*[+-]?0(?:\.0+)?%?\s*\)$",
    re.IGNORECASE | re.DOTALL,
)
ZERO_OUTLINE_VALUE = re.compile(
    r"^[+-]?(?:0(?:\.0+)?|\.0+)(?:[a-z%]+)?$",
    re.IGNORECASE,
)


def _is_transparent_color(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if normalized == "transparent":
        return True
    if re.fullmatch(r"#[0-9a-f]{4}", normalized):
        return normalized.endswith("0")
    if re.fullmatch(r"#[0-9a-f]{8}", normalized):
        return normalized.endswith("00")
    return TRANSPARENT_COLOR_FUNCTION.fullmatch(normalized) is not None


def _contains_transparent_color(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if "transparent" in normalized:
        return True
    for pattern in (r"#[0-9a-f]{4}\b", r"#[0-9a-f]{8}\b"):
        for match in re.finditer(pattern, normalized):
            if _is_transparent_color(match.group(0)):
                return True
    for match in re.finditer(
        r"(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\([^)]*\)",
        normalized,
        re.IGNORECASE,
    ):
        if _is_transparent_color(match.group(0)):
            return True
    return False


def _focus_color_is_effective(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if not any(marker in normalized for marker in FOCUS_COLOR_MARKERS):
        return False
    if _contains_transparent_color(normalized):
        return False
    for marker in FOCUS_COLOR_MARKERS:
        if "color-mix(" in normalized and re.search(
            re.escape(marker) + r"\s+0(?:\.0+)?%", normalized
        ):
            return False
    return True


def _visible_declaration(name: str, value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if not normalized:
        return False
    if name == "outline":
        return (
            not _outline_value_disables(normalized)
            and re.search(
                r"(?:^|\s)(?:solid|double|dashed|dotted)(?:\s|$)",
                normalized,
            )
            is not None
            and bool(re.search(r"(?:^|\s)(?:\d|var\()", normalized))
        )
    if name == "outline-style":
        return normalized in {"solid", "double", "dashed", "dotted"}
    if name == "outline-width":
        return normalized != "0" and not _outline_value_disables(normalized)
    if name in {"border", "border-color"}:
        return (
            not _outline_value_disables(normalized)
            and _focus_color_is_effective(normalized)
        )
    if name == "box-shadow":
        return (
            normalized not in {"none", "0", "0 0", "initial", "unset"}
            and _focus_color_is_effective(normalized)
            and not re.match(
                r"^(?:inset\s+)?0(?:px)?\s+0(?:px)?\s+0(?:px)?\s+"
                r"0(?:px)?(?:\s|$)",
                normalized,
            )
        )
    return False


def _visible_focus(css: str, fallback: str) -> bool:
    target = _normalized_selector(fallback)
    outline_width_ok = False
    outline_style_ok = False
    outline_color_ok = False
    border_width_ok = True
    border_style_ok = True
    border_color_ok = False
    shadow_visible = False
    opacity_hidden = False
    visibility_hidden = False
    display_hidden = False
    matched = False
    for rule in parse_cascade_rules(css):
        if _normalized_selector(rule.selector) != target:
            continue
        matched = True
        pairs = _declaration_pairs(rule.body)
        if pairs is None:
            return False
        for name, value in pairs:
            normalized = " ".join(value.lower().split())
            if name == "all":
                outline_width_ok = False
                outline_style_ok = False
                outline_color_ok = False
                border_width_ok = True
                border_style_ok = True
                border_color_ok = False
                shadow_visible = False
                opacity_hidden = False
                visibility_hidden = False
                display_hidden = False
            elif name == "outline":
                visible = _visible_declaration(name, value)
                outline_width_ok = visible
                outline_style_ok = visible
                outline_color_ok = visible
            elif name == "outline-width":
                outline_width_ok = (
                    not _outline_value_disables(value)
                    and _visible_declaration(name, value)
                )
            elif name == "outline-style":
                outline_style_ok = _visible_declaration(name, value)
            elif name == "outline-color":
                outline_color_ok = _focus_color_is_effective(normalized)
            elif name == "border":
                visible = _visible_declaration(name, value)
                border_width_ok = visible
                border_style_ok = visible
                border_color_ok = visible
            elif name == "border-width":
                border_width_ok = not _outline_value_disables(normalized)
            elif name == "border-style":
                border_style_ok = normalized not in {"none", "hidden"}
            elif name == "border-color":
                border_color_ok = _focus_color_is_effective(normalized)
            elif name == "box-shadow":
                shadow_visible = _visible_declaration(name, value)
            elif name == "opacity":
                opacity_hidden = (
                    ZERO_OUTLINE_VALUE.fullmatch(normalized) is not None
                )
            elif name == "visibility":
                visibility_hidden = normalized in {"hidden", "collapse"}
            elif name == "display":
                display_hidden = normalized == "none"
    outline_visible = (
        outline_width_ok and outline_style_ok and outline_color_ok
    )
    border_visible = (
        border_width_ok and border_style_ok and border_color_ok
    )
    return matched and not (
        opacity_hidden or visibility_hidden or display_hidden
    ) and (
        outline_visible or border_visible or shadow_visible
    )


def _focus_problems(css: str) -> list[str]:
    problems: list[str] = []
    for selector, fallbacks in INPUTS:
        bodies = (
            _rule_bodies(css, selector)
            + _rule_bodies(css, selector + ":focus-visible")
        )
        if all(body is None for body in bodies):
            problems.append(f"缺少输入规则 {selector}")
            continue
        if not any(_disables_outline(body) for body in bodies):
            continue
        if not any(_visible_focus(css, fallback) for fallback in fallbacks):
            problems.append(
                f"{selector} 移除了默认焦点环，但缺少替代：" + "、".join(fallbacks)
            )
    return problems


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"焦点可见性变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_true(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(f"焦点可见性行为不满足：{label}")
    return 1


def _var_reference(value: str | None) -> bool:
    return value is not None and re.fullmatch(
        r"var\(\s*--[a-z0-9-]+\s*\)", value.strip(), re.IGNORECASE
    ) is not None


def _outline_spec(body: str) -> tuple[float, str, str, float | None] | None:
    properties = declarations(body)
    outline = properties.get("outline")
    if outline is None:
        return None
    match = OUTLINE_VALUE.fullmatch(" ".join(outline.split()))
    if match is None:
        return None
    offset_text = properties.get("outline-offset")
    offset = None
    if offset_text is not None:
        offset_match = re.fullmatch(
            r"(\d+(?:\.\d+)?)px", offset_text.strip(), re.IGNORECASE
        )
        if offset_match is not None:
            offset = float(offset_match.group(1))
    return (
        float(match.group("width")),
        match.group("style").lower(),
        match.group("color").strip(),
        offset,
    )


def _outline_properties(body: str) -> list[str]:
    return sorted(
        name for name in declarations(body) if OUTLINE_PROPERTY.fullmatch(name)
    )


def _settings_focus_override_problems(
    settings_css: str, shared_selector: str
) -> list[str]:
    problems: list[str] = []
    shared_count = 0
    try:
        rules = parse_cascade_rules(settings_css)
    except ValueError as error:
        return [str(error)]
    for rule in rules:
        forbidden, malformed = _focus_override_names(rule.body)
        shared = not rule.contexts and rule.selector == shared_selector
        if shared:
            shared_count += 1
        if not forbidden:
            if malformed:
                problems.append(f"{rule.selector} 声明格式无效")
            continue
        if shared:
            names = _declaration_sequence(rule.body)
            if (
                names is not None
                and len(names) == 2
                and set(names) == {"outline", "outline-offset"}
            ):
                continue
        scope_text = " ".join((*rule.contexts, rule.selector))
        problems.append(
            f"{scope_text} 不得声明 {'、'.join(forbidden)} 覆盖设置输入共享焦点环"
        )
    if shared_count != 1:
        problems.append(f"{shared_selector} 必须且只能声明一次")
    return problems


def _settings_focus_problems(
    tokens_css: str,
    settings_css: str,
    style_documents: dict[str, str] | None = None,
) -> tuple[int, list[str]]:
    checked = 0
    problems: list[str] = []
    token_problems = _protected_token_problems({
        "tokens.css": tokens_css,
        "settings.css": settings_css,
    })
    checked += 1
    problems.extend(token_problems)
    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return 1, [str(error)]
    checked += 1

    clean_settings = strip_comments(settings_css)
    shared = re.search(
        r"(?m)^(\.settings-dialog\s+:is\(([^)]*)\):focus-visible)\s*\{([^}]*)\}",
        clean_settings,
    )
    checked += 1
    if shared is None:
        return checked, problems + [f"缺少 {SETTINGS_FOCUS_SELECTOR} 规则"]
    shared_selector = " ".join(shared.group(1).split())

    shared_names = _declaration_sequence(shared.group(3))
    checked += 1
    if (
        shared_names is None
        or len(shared_names) != 2
        or set(shared_names) != {"outline", "outline-offset"}
    ):
        problems.append("设置共享焦点规则只能声明一次 outline 与 outline-offset")

    selector_args = {part.strip() for part in shared.group(2).split(",")}
    checked += 1
    if not {"button", "select", "a", "input"} <= selector_args:
        problems.append(
            "设置弹窗焦点规则必须同时覆盖 button / select / a / input，复用统一焦点环"
        )

    outline = _outline_spec(shared.group(3))
    checked += 1
    if outline is None:
        return checked, problems + ["设置焦点规则缺少有效的 2px outline"]
    width, style, outline_color, offset = outline

    checked += 1
    if width < 2:
        problems.append(f"设置焦点环宽度不足 2px：{width:g}px")
    checked += 1
    if style != "solid":
        problems.append(f"设置焦点环线型应为 solid，实际为 {style}")
    checked += 1
    if not _var_reference(outline_color):
        problems.append("设置焦点环颜色必须引用主题变量")
    checked += 1
    if offset is None or offset < 0:
        problems.append("设置焦点规则缺少非负 outline-offset")

    checked += 1
    problems.extend(_settings_focus_override_problems(settings_css, shared_selector))

    for selector, outer_selector in SETTINGS_TARGETS:
        input_body = rule_body(settings_css, selector)
        checked += 1
        if input_body is None:
            problems.append(f"缺少设置输入规则 {selector}")
            continue
        input_properties = declarations(input_body)
        input_background = input_properties.get(
            "background"
        ) or input_properties.get("background-color")
        checked += 1
        if input_background is None:
            problems.append(f"{selector} 缺少背景色，无法计算焦点对比度")
            continue

        checked += 1
        focus_bodies = rule_bodies(settings_css, selector + ":focus-visible")
        if any(_outline_properties(body) for body in focus_bodies):
            problems.append(f"{selector}:focus-visible 不得覆盖共享焦点环")

        outer_body = rule_body(settings_css, outer_selector)
        checked += 1
        outer_properties = declarations(outer_body or "")
        outer_background = outer_properties.get(
            "background"
        ) or outer_properties.get("background-color")
        checked += 1
        if outer_body is None or outer_background is None:
            problems.append(f"{outer_selector} 缺少背景色，无法计算焦点对比度")
            continue

        for theme_name, variables in themes.items():
            theme_label = "暗色" if theme_name == "dark" else "浅色"
            try:
                outline_value = resolve_color(outline_color, variables)
                input_background_value = resolve_color(input_background, variables)
                outer_background_value = resolve_color(outer_background, variables)
                for surface_label, background in (
                    ("输入底色", input_background_value),
                    ("所在面板", outer_background_value),
                ):
                    ratio = contrast_ratio(outline_value, background)
                    checked += 1
                    if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                        problems.append(
                            f"{theme_label}主题 {selector} 焦点环与{surface_label}对比度 "
                            f"{ratio:.2f}:1，低于 {MIN_FOCUS_CONTRAST:.1f}:1"
                        )
            except ValueError as error:
                problems.append(
                    f"{theme_label}主题无法计算 {selector} 焦点对比度：{error}"
                )
    documents = style_documents or {"settings.css": settings_css}
    checked += 1
    problems.extend(
        _settings_background_problems(
            documents,
            themes,
            outline_color,
        )
    )
    return checked, problems


def _targets_settings_focus(
    selector: str, contexts: tuple[str, ...]
) -> bool:
    scope_text = " ".join((*contexts, selector))
    if any(
        selector_mentions_class(scope_text, token, include_functional=True)
        for token in (
            "settings-dialog",
            "settings-model-form",
            "settings-model-field",
        )
    ):
        return True
    cleaned = unescape_css(selector)
    subject = selector_subject(cleaned)
    if any(
        selector_subject_has_class(cleaned, token)
        for token in ("settings-number-input", "settings-model-input")
    ):
        return True
    return BARE_CLASS_SELECTOR.search(subject) is not None


def _settings_background_problems(
    style_documents: dict[str, str],
    themes: dict[str, dict[str, str]],
    outline_color: str,
) -> list[str]:
    problems: list[str] = []
    for target_selector in SETTINGS_BACKGROUND_TARGETS:
        target_class = target_selector.removeprefix(".")
        for filename, css in style_documents.items():
            try:
                rules = parse_cascade_rules(css)
            except ValueError as error:
                problems.append(f"{filename}: {error}")
                continue
            for rule in rules:
                cleaned = unescape_css(rule.selector)
                if not selector_subject_has_class(cleaned, target_class):
                    continue
                pairs = _declaration_pairs(rule.body)
                if pairs is None:
                    problems.append(
                        f"{filename}: {rule.selector} 声明格式无效"
                    )
                    continue
                background = None
                for name, value in pairs:
                    if name in {"background", "background-color"}:
                        background = value
                if background is None:
                    continue
                for theme_name, variables in themes.items():
                    theme_label = "暗色" if theme_name == "dark" else "浅色"
                    try:
                        ring = resolve_color(outline_color, variables)
                        surface = resolve_color(background, variables)
                        ratio = contrast_ratio(ring, surface)
                    except ValueError as error:
                        problems.append(
                            f"{filename}: {theme_label}主题无法计算 "
                            f"{rule.selector} 背景对比度：{error}"
                        )
                        continue
                    if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                        problems.append(
                            f"{filename}: {theme_label}主题 {rule.selector} "
                            f"背景与设置焦点环对比度 {ratio:.2f}:1，低于 "
                            f"{MIN_FOCUS_CONTRAST:.1f}:1"
                        )
    return problems


def _matching_parenthesis(text: str, opening: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, len(text)):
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
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _split_selector_branches(selector: str) -> list[str]:
    branches: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote = ""
    escaped = False
    for char in selector:
        if escaped:
            buffer.append(char)
            escaped = False
            continue
        if char == "\\":
            buffer.append(char)
            escaped = True
            continue
        if quote:
            buffer.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            buffer.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            branches.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    branches.append("".join(buffer).strip())
    return branches


def _selector_subject_may_match_div(subject: str) -> bool:
    subject = subject.strip()
    if not subject:
        return True
    functional = re.match(r"^:(?:is|where)\s*\(", subject, re.I)
    if functional:
        opening = subject.find("(", functional.start())
        closing = _matching_parenthesis(subject, opening)
        if closing < 0:
            return True
        inner = subject[opening + 1:closing]
        return any(
            _selector_subject_may_match_div(branch)
            for branch in _split_selector_branches(inner)
        )
    if re.match(r"^:(?:root|scope)(?![\w-])", subject, re.I):
        return False
    if class_tokens(subject, strip_has=False) or class_attribute_selectors(subject):
        return False
    if BARE_CLASS_SELECTOR.search(subject):
        return True
    tag = re.match(r"^([a-zA-Z][\w-]*|\*)", subject)
    if tag is not None:
        return tag.group(1).lower() in {"div", "*"}
    if re.match(
        r"^(?:button|input|textarea|select|a|label|span|svg|path|option)\b",
        subject,
        re.I,
    ):
        return False
    return True


def _composer_selector_targets_root(
    selector: str, contexts: tuple[str, ...]
) -> bool:
    cleaned = unescape_css(selector)
    subject = selector_subject(cleaned)
    if any(
        selector_subject_has_class(cleaned, token)
        for token in COMPOSER_ROOT_CLASSES
    ):
        return True

    scoped_to_root = any(
        unescape_css(context).lower().startswith("@scope")
        and selector_mentions_class(context, "composer-cpui-surface")
        for context in contexts
    )
    if scoped_to_root:
        return re.search(r"(?<![\w-]):scope(?![\w-])", cleaned, re.I) is not None

    if selector_mentions_class(
        cleaned, "composer-cpui-surface", include_functional=True
    ):
        return False
    return _selector_subject_may_match_div(subject)


def _composer_focus_override_problems(
    composer_css: str, shared_selector: str
) -> list[str]:
    problems: list[str] = []
    shared_count = 0
    try:
        rules = parse_cascade_rules(composer_css)
    except ValueError as error:
        return [str(error)]
    for rule in rules:
        forbidden, malformed = _focus_override_names(rule.body)
        shared = not rule.contexts and rule.selector == shared_selector
        if shared:
            shared_count += 1
        if not forbidden:
            if malformed:
                problems.append(f"{rule.selector} 声明格式无效")
            continue
        if shared and not _composer_selector_targets_root(
            rule.selector, rule.contexts
        ):
            continue
        if shared:
            names = _declaration_sequence(rule.body)
            if (
                names is not None
                and len(names) == 2
                and set(names) == {"outline", "outline-offset"}
            ):
                continue
        if not _composer_selector_targets_root(rule.selector, rule.contexts):
            continue
        scope_text = " ".join((*rule.contexts, rule.selector))
        problems.append(
            f"{scope_text} 不得声明 {'、'.join(forbidden)} 覆盖 Composer 根焦点环"
        )
    if shared_count != 1:
        problems.append(f"{shared_selector} 必须且只能声明一次")
    return problems


def _cross_file_focus_override_problems(
    style_documents: dict[str, str],
) -> list[str]:
    problems: list[str] = []
    for filename, css in style_documents.items():
        for rule in parse_cascade_rules(css):
            forbidden, _ = _focus_override_names(rule.body)
            if not forbidden:
                continue
            dangerous = (
                _disables_outline(rule.body)
                or any(name == "all" or name.startswith("--") for name in forbidden)
                or re.search(
                    r"!\s*important\b",
                    rule.body,
                    re.I,
                )
                is not None
            )
            if not dangerous:
                continue
            scope_text = " ".join((*rule.contexts, rule.selector))
            if _targets_settings_focus(rule.selector, rule.contexts):
                problems.append(
                    f"{filename}: {scope_text} 不得声明 "
                    + "、".join(forbidden)
                    + " 覆盖设置输入共享焦点环"
                )
            if _composer_selector_targets_root(
                rule.selector, rule.contexts
            ):
                problems.append(
                    f"{filename}: {scope_text} 不得声明 "
                    + "、".join(forbidden)
                    + " 覆盖 Composer 根焦点环"
                )
    return problems


def _composer_focus_problems(
    tokens_css: str, composer_css: str
) -> tuple[int, list[str]]:
    checked = 0
    problems: list[str] = []
    token_problems = _protected_token_problems({
        "tokens.css": tokens_css,
        "composer-surface-visual.css": composer_css,
    })
    checked += 1
    problems.extend(token_problems)
    try:
        shared_rules = [
            rule
            for rule in parse_cascade_rules(composer_css)
            if not rule.contexts and rule.selector == COMPOSER_FOCUS_SELECTOR
        ]
    except ValueError as error:
        return checked + 1, problems + [str(error)]
    checked += 1
    if len(shared_rules) != 1:
        problems.append(
            f"{COMPOSER_FOCUS_SELECTOR} 必须且只能声明一次，实际 {len(shared_rules)} 条"
        )
        return checked, problems
    body = shared_rules[0].body
    checked += 1

    pairs = _declaration_pairs(body)
    checked += 1
    if pairs is None:
        problems.append("Composer 共享焦点规则声明格式无效")
        properties: dict[str, str] = {}
    else:
        names = [name for name, _ in pairs]
        if (
            len(names) != len(set(names))
            or set(names) != {"outline", "outline-offset"}
        ):
            problems.append(
                "Composer 共享焦点规则只能声明一次 outline 与 outline-offset"
            )
        properties = dict(pairs)
    checked += 1
    outline = properties.get("outline")
    if outline is None or " ".join(outline.split()) != (
        "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
    ):
        problems.append(
            "Composer 焦点必须使用 CPUI 3px 焦点环宽度、实线与主题颜色令牌"
        )
    checked += 1
    if properties.get("outline-offset", "").strip() != (
        "var(--cpui-focus-ring-offset)"
    ):
        problems.append("Composer 焦点必须使用 CPUI outline-offset 令牌")

    problems.extend(
        _composer_focus_override_problems(
            composer_css, COMPOSER_FOCUS_SELECTOR
        )
    )

    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return checked + 1, problems + [str(error)]
    checked += 1

    for theme_name, variables in themes.items():
        theme_label = "暗色" if theme_name == "dark" else "浅色"
        try:
            width_value = resolve_value(
                "var(--cpui-focus-ring-width)", variables
            ).strip()
            offset_value = resolve_value(
                "var(--cpui-focus-ring-offset)", variables
            ).strip()
            width_match = re.fullmatch(
                r"(\d+(?:\.\d+)?)px", width_value, re.IGNORECASE
            )
            offset_match = re.fullmatch(
                r"(\d+(?:\.\d+)?)px", offset_value, re.IGNORECASE
            )
            checked += 2
            if width_match is None or float(width_match.group(1)) < 2:
                problems.append(
                    f"{theme_label}主题 Composer 焦点环宽度不足 2px：{width_value}"
                )
            if offset_match is None or float(offset_match.group(1)) < 0:
                problems.append(
                    f"{theme_label}主题 Composer 焦点偏移无效：{offset_value}"
                )

            ring = resolve_color("var(--cpui-focus-ring-color)", variables)
            for background_name, background_value in (
                ("输入表面", "var(--cpui-surface)"),
                ("窗口背景", "var(--bg-window)"),
            ):
                background = resolve_color(background_value, variables)
                ratio = contrast_ratio(ring, background)
                checked += 1
                if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                    problems.append(
                        f"{theme_label}主题 Composer 焦点环与{background_name}"
                        f"对比度 {ratio:.2f}:1，低于 {MIN_FOCUS_CONTRAST:.1f}:1"
                    )
        except ValueError as error:
            problems.append(
                f"{theme_label}主题无法计算 Composer 焦点参数：{error}"
            )
    return checked, problems


def _popover_theme_token_problems(
    tokens_css: str,
) -> tuple[int, list[str]]:
    return 1, _protected_token_problems({"tokens.css": tokens_css})


def _popover_focus_problems(
    tokens_css: str, popover_css: str
) -> tuple[int, list[str]]:
    checked = 0
    problems: list[str] = []
    selectors = (
        (
            POPOVER_ROOT_FOCUS_SELECTOR,
            "根容器回退焦点",
            {"outline", "outline-offset"},
        ),
        (
            POPOVER_ITEM_FOCUS_SELECTOR,
            "菜单项焦点",
            {"outline", "outline-offset", "background"},
        ),
    )
    for selector, label, expected_names in selectors:
        bodies = rule_bodies(popover_css, selector)
        checked += 1
        if len(bodies) != 1:
            problems.append(
                f"共享 Popover {label}规则必须唯一，实际 {len(bodies)} 条：{selector}"
            )
            continue
        body = bodies[0]
        properties = declarations(body)
        names = _declaration_sequence(body)
        checked += 1
        if (
            names is None
            or len(names) != len(set(names))
            or set(names) != expected_names
        ):
            problems.append(
                f"共享 Popover {label}出现重复、未登记或缺失的焦点声明"
            )
        checked += 1
        if " ".join(properties.get("outline", "").split()) != POPOVER_FOCUS_OUTLINE:
            problems.append(
                f"共享 Popover {label}必须使用 CPUI 焦点环宽度、实线与主题颜色令牌"
            )
        checked += 1
        if (
            " ".join(properties.get("outline-offset", "").split())
            != POPOVER_FOCUS_OFFSET
        ):
            problems.append(
                f"共享 Popover {label}必须使用按焦点环宽度完全内缩的 outline-offset"
            )

    token_checked, token_problems = _popover_theme_token_problems(tokens_css)
    checked += token_checked
    problems.extend(token_problems)
    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return checked + 1, problems + [str(error)]
    checked += 1
    for theme_name, variables in themes.items():
        theme_label = "暗色" if theme_name == "dark" else "浅色"
        try:
            width_value = resolve_value(
                "var(--cpui-focus-ring-width)", variables
            ).strip()
            width_match = re.fullmatch(
                r"(\d+(?:\.\d+)?)px", width_value, re.IGNORECASE
            )
            checked += 1
            if width_match is None or float(width_match.group(1)) < 2:
                problems.append(
                    f"{theme_label}主题 Popover 焦点环宽度不足 2px：{width_value}"
                )

            ring = resolve_color("var(--cpui-focus-ring-color)", variables)
            surface = resolve_color("var(--cpui-surface)", variables)
            ratio = contrast_ratio(ring, surface)
            checked += 1
            if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                problems.append(
                    f"{theme_label}主题 Popover 焦点环与菜单表面"
                    f"对比度 {ratio:.2f}:1，低于 {MIN_FOCUS_CONTRAST:.1f}:1"
                )
        except ValueError as error:
            problems.append(
                f"{theme_label}主题无法计算 Popover 焦点参数：{error}"
            )
    return checked, problems


def _check_behaviors() -> int:
    sample = "\n".join(
        f"{selector} {{ border: 0; outline: none; }}\n"
        + "\n".join(
            f"{fallback} {{ border-color: var(--cpui-ring); }}"
            for fallback in fallbacks
        )
        for selector, fallbacks in INPUTS
    )
    checked = 0
    checked += _expect_value(len(_focus_problems(sample)), 0, "干净样本")
    checked += _expect_value(
        len(_focus_problems(sample.replace(
            ".workspace-pages-surface .page-search:focus-within "
            "{ border-color: var(--cpui-ring); }\n",
            "",
        ))),
        1, "缺少页面搜索容器焦点")
    checked += _expect_value(
        len(_focus_problems(sample.replace(
            ".search-dialog-surface .search-field input { border: 0; outline: none; }",
            ".search-dialog-surface .search-field input { border: 0; }"))),
        0, "保留默认焦点环时不要求容器")
    checked += _expect_value(
        len(_focus_problems(sample.replace(".search-dialog-surface .search-field input { border: 0; outline: none; }\n", ""))),
        1, "缺少输入规则")
    fake_fallbacks = sample.replace(
        "border-color: var(--cpui-ring);",
        "border: none; background: transparent; box-shadow: none;",
    )
    checked += _expect_value(
        len(_focus_problems(fake_fallbacks)),
        len(INPUTS),
        "无效边框、背景与阴影不能充当输入焦点替代",
    )
    for replacement, label in (
        ("border-color: var(--border-color);", "与普通边框同色"),
        ("background: var(--bg-window);", "仅恢复普通窗口背景"),
        ("box-shadow: 0 0 0 0 transparent;", "零扩散透明阴影"),
        (
            "border-color: rgba(0, 0, 0, 0); background: #0000; "
            "box-shadow: 0 0 0 2px transparent;",
            "透明组合",
        ),
    ):
        mutated = sample.replace(
            "border-color: var(--cpui-ring);", replacement
        )
        if mutated == sample:
            raise ValueError(f"输入焦点替代 mutation 未改变输入：{label}")
        checked += _expect_value(
            len(_focus_problems(mutated)),
            len(INPUTS),
            f"{label}不能充当输入焦点替代",
        )
    page_focus = (
        ".workspace-pages-surface .page-search:focus-within "
        "{ border-color: var(--cpui-ring); }"
    )
    cascade_mutations = (
        (
            sample.replace(
                page_focus,
                page_focus
                + "\n.workspace-pages-surface .page-search:focus-within "
                "{ border-color: transparent; }",
                1,
            ),
            "后置透明边框取消输入焦点替代",
        ),
        (
            sample.replace(
                page_focus,
                ".workspace-pages-surface .page-search:focus-within "
                "{ border-color: var(--cpui-ring); border: 0; }",
                1,
            ),
            "简写边框重置取消输入焦点替代",
        ),
        (
            sample.replace(
                page_focus,
                page_focus
                + "\n.workspace-pages-surface .page-search:focus-within "
                "{ opacity: .0; }",
                1,
            ),
            "零透明度取消输入焦点替代",
        ),
        (
            sample.replace(
                page_focus,
                page_focus
                + "\n.workspace-pages-surface .page-search:focus-within "
                "{ visibility: hidden; }",
                1,
            ),
            "隐藏可见性取消输入焦点替代",
        ),
        (
            sample.replace(
                "border-color: var(--cpui-ring);",
                "border-color: color-mix(in srgb, var(--cpui-ring) 0%, "
                "var(--bg-window));",
                1,
            ),
            "零比例焦点色不能充当输入焦点替代",
        ),
        (
            sample.replace(
                page_focus,
                ".workspace-pages-surface .page-search:focus-within "
                "{ border: 0; border-color: var(--cpui-ring); }",
                1,
            ),
            "零边框宽度后的颜色声明不能恢复输入焦点替代",
        ),
        (
            sample.replace(
                page_focus,
                ".workspace-pages-surface .page-search:focus-within "
                "{ outline: none; outline-width: 2px; }",
                1,
            ),
            "缺少 outline 线型与颜色不能恢复输入焦点替代",
        ),
    )
    for mutated, label in cascade_mutations:
        if mutated == sample:
            raise ValueError(f"输入焦点级联 mutation 未改变输入：{label}")
        checked += _expect_value(
            len(_focus_problems(mutated)),
            1,
            label,
        )
    recovered = sample.replace(
        page_focus,
        ".workspace-pages-surface .page-search:focus-within "
        "{ border-color: transparent; }\n"
        + page_focus,
        1,
    )
    checked += _expect_value(
        len(_focus_problems(recovered)),
        0,
        "后置可见声明恢复输入焦点替代",
    )
    for replacement, label in (
        ("outline: 0;", "零宽 outline"),
        ("OUTLINE: NONE;", "大写 outline none"),
        ("outline-style: none;", "outline-style none"),
        ("outline-width: 0;", "outline-width 零值"),
        ("all: unset;", "all 重置"),
    ):
        mutated = fake_fallbacks.replace("outline: none;", replacement)
        if mutated == fake_fallbacks:
            raise ValueError(f"输入焦点 mutation 未改变输入：{label}")
        checked += _expect_true(
            len(_focus_problems(mutated)) >= len(INPUTS),
            f"{label}应被识别为移除默认焦点环",
        )
    return checked


def _check_settings_focus_behaviors() -> int:
    tokens = _read(TOKENS)
    settings = _read(SETTINGS)
    checked = 0

    _, problems = _settings_focus_problems(tokens, settings)
    checked += _expect_value(len(problems), 0, "设置焦点干净样本")

    low_contrast = settings.replace(
        "outline: 2px solid var(--text-main);",
        "outline: 2px solid var(--border-active);",
        1,
    )
    _, problems = _settings_focus_problems(tokens, low_contrast)
    checked += _expect_true(
        any("低于 3.0:1" in problem for problem in problems),
        "低对比度设置焦点环应被检出",
    )
    for extra, label in (
        (
            "\n.settings-number-input "
            "{ background: var(--text-main); }\n",
            "后置设置输入背景",
        ),
        (
            "\n@media (max-width: 700px) "
            "{ .settings-model-input "
            "{ background-color: var(--text-main); } }\n",
            "条件设置输入背景",
        ),
    ):
        _, problems = _settings_focus_problems(tokens, settings + extra)
        checked += _expect_true(
            any(
                "背景与设置焦点环对比度" in problem
                and "低于 3.0:1" in problem
                for problem in problems
            ),
            f"{label}应被检出",
        )
    _, problems = _settings_focus_problems(
        tokens,
        settings,
        {
            "settings.css": settings,
            "settings-context.css": (
                ".settings-number-input "
                "{ background: var(--text-main); }"
            ),
        },
    )
    checked += _expect_true(
        any("settings-context.css" in problem for problem in problems),
        "其他样式表设置输入背景应被检出",
    )

    without_input = settings.replace("button, select, a, input", "button, select, a", 1)
    _, problems = _settings_focus_problems(tokens, without_input)
    checked += _expect_true(
        any("必须同时覆盖" in problem for problem in problems),
        "未覆盖 input 的共享设置焦点规则应被检出",
    )

    no_outline = settings.replace(
        "outline: 2px solid var(--text-main);", "outline: none;", 1
    )
    _, problems = _settings_focus_problems(tokens, no_outline)
    checked += _expect_true(
        any("缺少有效的 2px outline" in problem for problem in problems),
        "移除设置输入焦点环应被检出",
    )

    overridden = (
        settings
        + "\n.settings-number-input:focus-visible { outline: none; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden)
    checked += _expect_true(
        any("不得覆盖共享焦点环" in problem for problem in problems),
        "输入独占焦点规则覆盖共享焦点环应被检出",
    )

    overridden_longhand = (
        settings
        + "\n.settings-model-input:focus-visible { outline-width: 0; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden_longhand)
    checked += _expect_true(
        any("不得覆盖共享焦点环" in problem for problem in problems),
        "输入独占焦点规则用 outline 长属性覆盖共享焦点环应被检出",
    )

    overridden_broad = (
        settings
        + "\n.settings-dialog input:focus-visible { outline: none; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden_broad)
    checked += _expect_true(
        any("不得声明 outline" in problem for problem in problems),
        "宽泛的设置输入焦点规则覆盖共享焦点环应被检出",
    )

    missing_token = tokens.replace("--text-main: #ece7df;", "", 1)
    _, problems = _settings_focus_problems(missing_token, settings)
    checked += _expect_true(
        any("无法计算" in problem or "未定义的 CSS 变量" in problem for problem in problems),
        "缺失焦点颜色令牌应被检出",
    )

    rejected_mutations = (
        (
            settings
            + "\n.settings-dialog.settings-dialog .settings-number-input "
            "{ outline: none; }\n",
            "不得声明 outline",
            "设置输入非焦点高特异性覆盖",
        ),
        (
            settings
            + "\n@scope (.settings-dialog) { button:focus-visible "
            "{ outline: none; } }\n",
            "不得声明 outline",
            "设置弹窗 @scope 覆盖",
        ),
        (
            settings
            + "\n.settings-number-input:foc\\75 s-visible "
            "{ outline: none; }\n",
            "不得声明 outline",
            "设置输入转义焦点伪类",
        ),
        (
            settings
            + "\n.settings-number-input:focus-visible "
            "{ o\\75 tline-width: 0; }\n",
            "outline-width",
            "设置输入转义 outline 长属性",
        ),
        (
            settings
            + "\n.settings-number-input:focus-visible { all: unset; }\n",
            "all",
            "设置输入全属性重置",
        ),
        (
            settings
            + "\n.settings-number-input:focus-visible "
            "{ --text-main: transparent; }\n",
            "不得重定义 --text-main",
            "设置输入焦点依赖令牌覆盖",
        ),
        (
            settings
            + "\n@property --cpui-focus-ring-color { syntax: \"<color>\"; "
            "inherits: false; initial-value: transparent; }\n",
            "不得注册焦点依赖令牌",
            "设置焦点令牌 @property 注册",
        ),
    )
    for mutated, expected, label in rejected_mutations:
        if mutated == settings:
            raise ValueError(f"设置焦点 mutation 未改变输入：{label}")
        _, problems = _settings_focus_problems(tokens, mutated)
        checked += _expect_true(
            any(expected in problem for problem in problems),
            f"{label}应被检出",
        )

    safe_mutations = (
        (
            settings
            + "\n.settings-number-input { --template: \"a; outline: none\"; }\n",
            "字符串分号不应误判设置焦点覆盖",
        ),
        (
            settings
            + "\n.settings-number-input { --CPUI-FOCUS-RING-COLOR: transparent; }\n",
            "大小写不同的自定义属性不应误判",
        ),
        (
            settings
            + "\n@scope (.settings-dialog) "
            "{ .settings-number-input:focus-visible "
            "{ border-color: var(--text-main); } }\n",
            "设置后代边框焦点规则不应误报",
        ),
    )
    for mutated, label in safe_mutations:
        if mutated == settings:
            raise ValueError(f"设置焦点安全样本未改变输入：{label}")
        _, problems = _settings_focus_problems(tokens, mutated)
        checked += _expect_value(len(problems), 0, label)
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "settings.css": "",
                "composer-surface-visual.css": "",
                "app.css": ".settings-dialog.settings-dialog "
                ".settings-number-input { outline: none; }",
            })
        ),
        "其他样式表覆盖设置输入焦点应被检出",
    )
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "settings.css": "",
                "composer-surface-visual.css": ".settings-dialog.settings-dialog "
                ".settings-number-input { outline: none; }",
                "app.css": "",
            })
        ),
        "Composer 样式表覆盖设置输入焦点应被检出",
    )
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "app.css": ".settings-number-input.settings-number-input"
                ".settings-number-input { outline: none; }",
            })
        ),
        "其他样式表直接设置输入目标覆盖应被检出",
    )
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "app.css": ".settings-model-field input:focus-visible "
                "{ outline: none; }",
            })
        ),
        "其他样式表设置模型字段作用域覆盖应被检出",
    )
    return checked


def _check_composer_focus_behaviors() -> int:
    tokens = _read(TOKENS)
    composer = _read(COMPOSER)
    checked = 0

    _, problems = _composer_focus_problems(tokens, composer)
    checked += _expect_value(len(problems), 0, "Composer 焦点干净样本")

    weak_outline = composer.replace(
        "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
        "border-color: color-mix(in srgb, var(--cpui-accent) 45%, var(--cpui-border));",
        1,
    )
    _, problems = _composer_focus_problems(tokens, weak_outline)
    checked += _expect_true(
        any("必须使用 CPUI" in problem for problem in problems),
        "弱化 Composer 焦点环应被检出",
    )

    low_contrast = composer.replace(
        "solid var(--cpui-focus-ring-color)", "solid var(--cpui-border)", 1
    )
    _, problems = _composer_focus_problems(tokens, low_contrast)
    checked += _expect_true(
        any("必须使用 CPUI" in problem for problem in problems),
        "替换 Composer 焦点环颜色令牌应被检出",
    )

    thin_ring = tokens.replace(
        "--cpui-focus-ring-width: 3px;", "--cpui-focus-ring-width: 1px;", 1
    )
    _, problems = _composer_focus_problems(thin_ring, composer)
    checked += _expect_true(
        any("宽度不足 2px" in problem for problem in problems),
        "过细 Composer 焦点环应被检出",
    )

    rejected_mutations = (
        (
            composer
            + "\n.composer-cpui-surface.composer-cpui-surface"
            ".composer-cpui-surface { outline: none; }\n",
            "不得声明 outline",
            "Composer 根非焦点高特异性覆盖",
        ),
        (
            composer
            + "\n@scope (.composer-cpui-surface) "
            "{ :scope:focus-within { outline: none; } }\n",
            "不得声明 outline",
            "Composer 根 @scope 覆盖",
        ),
        (
            composer
            + "\n@sc\\6f pe (.composer-cpui-surface) "
            "{ :scope:focus-within { outline: none; } }\n",
            "不得声明 outline",
            "Composer 转义 @scope 覆盖",
        ),
        (
            composer
            + "\n.composer-cpui-surface:foc\\75 s-within "
            "{ outline: none; }\n",
            "不得声明 outline",
            "Composer 转义焦点伪类",
        ),
        (
            composer
            + "\n.composer-cpui-surface { o\\75 tline-width: 0; }\n",
            "outline-width",
            "Composer 转义 outline 长属性",
        ),
        (
            composer
            + "\n.composer-cpui-surface { all: unset; }\n",
            "all",
            "Composer 根全属性重置",
        ),
        (
            composer
            + "\n[*|class~=\"composer-cpui-surface\"]:focus-within "
            "{ outline: none; }\n",
            "不得声明 outline",
            "Composer 命名空间 class 属性回流",
        ),
        (
            composer
            + "\n[class][class][class][class]:focus-within "
            "{ outline: none; }\n",
            "不得声明 outline",
            "Composer 通用 class 属性高特异性回流",
        ),
        (
            composer
            + "\n[*|class|=\"composer\"]:focus-within "
            "{ outline: none; }\n",
            "不得声明 outline",
            "Composer class 语言范围属性回流",
        ),
        (
            composer
            + "\n.composer-cpui-surface "
            "{ --cpui-surface: transparent; }\n",
            "不得重定义 --cpui-surface",
            "Composer 焦点依赖令牌覆盖",
        ),
        (
            composer
            + "\n@property --cpui-focus-ring-color { syntax: \"<color>\"; "
            "inherits: false; initial-value: transparent; }\n",
            "不得注册焦点依赖令牌",
            "Composer 焦点令牌 @property 注册",
        ),
    )
    for mutated, expected, label in rejected_mutations:
        if mutated == composer:
            raise ValueError(f"Composer 焦点 mutation 未改变输入：{label}")
        _, problems = _composer_focus_problems(tokens, mutated)
        checked += _expect_true(
            any(expected in problem for problem in problems),
            f"{label}应被检出",
        )

    safe_mutations = (
        (
            composer
            + "\n@scope (.composer-cpui-surface) "
            "{ .composer-submit:focus-visible { "
            "outline: var(--cpui-focus-ring-width) solid "
            "var(--cpui-focus-ring-color); } }\n",
            "Composer 后代 @scope 焦点环不应误报",
        ),
        (
            composer
            + "\n.composer-cpui-surface "
            "{ --template: \"a; outline: none\"; }\n",
            "字符串分号不应误判 Composer 焦点覆盖",
        ),
        (
            composer
            + "\n.composer-cpui-surface "
            "{ --CPUI-FOCUS-RING-COLOR: transparent; }\n",
            "大小写不同的 Composer 自定义属性不应误判",
        ),
        (
            composer
            + "\n:is(button, input):focus-within "
            "{ outline: none; }\n",
            "仅命中按钮与输入的 :is 分支不应误判 Composer 根",
        ),
    )
    for mutated, label in safe_mutations:
        if mutated == composer:
            raise ValueError(f"Composer 焦点安全样本未改变输入：{label}")
        _, problems = _composer_focus_problems(tokens, mutated)
        checked += _expect_value(len(problems), 0, label)
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "settings.css": "",
                "composer-surface-visual.css": "",
                "app.css": ".composer-cpui-surface.composer-cpui-surface "
                "{ outline: none; }",
            })
        ),
        "其他样式表覆盖 Composer 根焦点应被检出",
    )
    checked += _expect_true(
        bool(
            _cross_file_focus_override_problems({
                "app.css": "#root > :nth-child(1):nth-child(1)"
                ":nth-child(1):nth-child(1):focus-within "
                "{ outline: none; }",
            })
        ),
        "结构伪类覆盖 Composer 根焦点应被检出",
    )
    return checked


def _check_popover_focus_behaviors() -> int:
    tokens = _read(TOKENS)
    popover = _read(POPOVER)
    checked = 0

    _, problems = _popover_focus_problems(tokens, popover)
    checked += _expect_value(len(problems), 0, "Popover 焦点干净样本")

    mutations = (
        (
            tokens,
            popover.replace(
                f"  outline: {POPOVER_FOCUS_OUTLINE};\n"
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                "  outline: none;\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "必须使用 CPUI 焦点环",
            "菜单项弱化焦点",
        ),
        (
            tokens,
            popover.replace(
                POPOVER_ROOT_FOCUS_SELECTOR
                + " {\n"
                f"  outline: {POPOVER_FOCUS_OUTLINE};\n"
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "}\n\n",
                "",
                1,
            ),
            "必须唯一，实际 0 条",
            "根回退焦点缺失",
        ),
        (
            tokens,
            popover.replace(
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                "  outline-offset: var(--cpui-focus-ring-offset);\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "完全内缩",
            "菜单项正向焦点偏移",
        ),
        (
            tokens,
            popover.replace(
                f"  outline: {POPOVER_FOCUS_OUTLINE};\n"
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                "  outline: var(--cpui-focus-ring-width) solid var(--cpui-border);\n"
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "必须使用 CPUI 焦点环",
            "菜单项弱颜色令牌",
        ),
        (
            tokens.replace(
                "--cpui-focus-ring-width: 3px;",
                "--cpui-focus-ring-width: 1px;",
                1,
            ),
            popover,
            "宽度不足 2px",
            "过细 Popover 焦点环",
        ),
        (
            tokens.replace(
                "--cpui-focus-ring-color: var(--accent-cyan);",
                "--cpui-focus-ring-color: var(--cpui-border);",
                1,
            ),
            popover,
            "低于 3.0:1",
            "低对比度 Popover 焦点环",
        ),
        (
            tokens.replace("--cpui-focus-ring-color: var(--accent-cyan);", "", 1),
            popover,
            "无法计算",
            "缺失 Popover 焦点色令牌",
        ),
        (
            tokens,
            popover
            + "\n"
            + POPOVER_ITEM_FOCUS_SELECTOR
            + " { outline: none; }",
            "必须唯一",
            "重复弱化菜单项焦点规则",
        ),
        (
            tokens,
            popover.replace(
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                f"  outline-offset: {POPOVER_FOCUS_OFFSET};\n"
                "  OUTLINE-WIDTH: 0;\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "重复、未登记或缺失",
            "Popover 焦点 longhand 覆盖",
        ),
        (
            tokens.replace(
                "--cpui-focus-ring-width: 3px;",
                "--cpui-focus-ring-width: 3px;\n"
                "  --cpui-focus-ring-width: 1px;",
                1,
            ),
            popover,
            "定义数量应为 1",
            "Popover 焦点令牌重复声明",
        ),
        (
            tokens
            + "\n:root { --cpui-focus-ring-color: transparent; }",
            popover,
            "定义数量应为 1",
            "Popover 焦点色后置覆盖",
        ),
    )
    for mutated_tokens, mutated_popover, expected, label in mutations:
        if mutated_tokens == tokens and mutated_popover == popover:
            raise ValueError(f"焦点 mutation 未改变输入：{label}")
        _, problems = _popover_focus_problems(mutated_tokens, mutated_popover)
        checked += _expect_true(
            any(expected in problem for problem in problems),
            f"{label}应被检出",
        )
    return checked


def _check_documentation(structure: int, behavior: int) -> None:
    docs = (ROOT / DOCS).read_text(encoding="utf-8")
    if "`check_focus_visibility.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_focus_visibility.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_focus_visibility.py 检查 {summary}")


def check_focus_visibility() -> tuple[int, int]:
    css = _read_all()
    style_documents = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(STYLES.glob("*.css"))
    }
    problems = _focus_problems(css)
    if problems:
        raise ValueError("焦点可见性不一致：" + "；".join(problems))
    settings_checked, settings_problems = _settings_focus_problems(
        _read(TOKENS), _read(SETTINGS), style_documents
    )
    if settings_problems:
        raise ValueError("设置输入焦点可见性不一致：" + "；".join(settings_problems))
    composer_checked, composer_problems = _composer_focus_problems(
        _read(TOKENS), _read(COMPOSER)
    )
    if composer_problems:
        raise ValueError("Composer 焦点可见性不一致：" + "；".join(composer_problems))
    popover_checked, popover_problems = _popover_focus_problems(
        _read(TOKENS), _read(POPOVER)
    )
    if popover_problems:
        raise ValueError("Popover 焦点可见性不一致：" + "；".join(popover_problems))
    token_problems = _protected_token_problems(style_documents)
    if token_problems:
        raise ValueError("焦点依赖令牌越界：" + "；".join(token_problems))
    cross_file_problems = _cross_file_focus_override_problems(
        style_documents
    )
    if cross_file_problems:
        raise ValueError(
            "跨样式表焦点覆盖：" + "；".join(cross_file_problems)
        )
    structure = (
        len(INPUTS) * 2
        + settings_checked
        + composer_checked
        + popover_checked
        + 2
    )
    behavior = (
        _check_behaviors()
        + _check_settings_focus_behaviors()
        + _check_composer_focus_behaviors()
        + _check_popover_focus_behaviors()
    )
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_focus_visibility()
    except (OSError, ValueError) as error:
        print(f"焦点可见性核对失败，{error}", file=sys.stderr)
        return 2
    print(f"焦点可见性一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
