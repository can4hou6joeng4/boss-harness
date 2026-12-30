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
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
STYLE_FILES = tuple(sorted(STYLES_DIR.glob("*.css")))
POPOVER_SCOPES = (
    "ui-popover",
    "ui-popover-portal",
    "popover-surface",
    "composer-action-menu",
    "composer-cpui-menu",
    "composer-skills-menu",
    "composer-permission-menu",
    "composer-mode-menu",
    "composer-model-menu",
    "profile-menu",
    "profile-menu-surface",
    "summary-panel-popover",
    "navigation-context-menu",
    "navigation-context-menu-surface",
    "rail-explore-menu",
    "rail-explore-menu-surface",
    "sidebar-context-menu",
)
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
OUTLINE_EXEMPT_RULES = frozenset((
    (
        "composer-menu-cpui.css",
        (),
        ".composer-cpui-menu .composer-menu-search input",
    ),
))
OUTLINE_EXEMPT_DECLARATIONS = {
    "width": "100%",
    "min-width": "0",
    "padding": "var(--cpui-space-2) 0",
    "border": "0",
    "outline": "none",
    "background": "transparent",
    "color": "var(--cpui-foreground)",
    "font-size": "12px",
}

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import (  # noqa: E402
    class_attribute_selectors,
    class_tokens,
    declaration_names,
    parse_at_rules as parse_cascade_at_rules,
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    selector_subject_has_class,
    split_css_declarations,
    strip_comments,
    unescape_css,
)

BASE_SELECTOR = ".ui-popover.ui-popover-portal[data-popover]"
SURFACE_SELECTOR = ".ui-popover.popover-surface"
ITEM_SELECTOR = ".ui-popover.ui-popover-portal [role^=\"menuitem\"]"
DISABLED_SELECTOR = ".ui-popover.ui-popover-portal [aria-disabled=\"true\"]"
REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
NARROW_MEDIA = "@media (max-width: 640px)"
ALLOWED_SELECTORS = frozenset((
    BASE_SELECTOR,
    BASE_SELECTOR + ":focus-visible",
    SURFACE_SELECTOR,
    SURFACE_SELECTOR + "[data-popover]",
    ITEM_SELECTOR + ":focus-visible",
    ITEM_SELECTOR,
    DISABLED_SELECTOR,
    "html[data-motion=\"reduced\"] " + BASE_SELECTOR,
))
TOKENS = (
    "--font-sans",
    "--btn-ghost-hover",
    "--cpui-border",
    "--radius-xl",
    "--cpui-surface",
    "--shadow-popup",
    "--cpui-foreground",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
)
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
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
ROOT_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
ITEM_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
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
    return strip_comments(text)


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


def declaration_map(body: str) -> dict[str, str]:
    declarations: dict[str, str] = {}
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip()
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        if not separator or not normalized or normalized in declarations:
            raise ValueError("声明格式无效或重复")
        declarations[normalized] = value.strip()
    return declarations


def style_problems(surface_css: str) -> list[str]:
    combined_text = clean_css(surface_css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(combined_text)]
    if any(f"var({token}" not in combined_text for token in TOKENS):
        problems.append("共享令牌缺失")
    try:
        surface_rules = parse_rules(surface_css, (REDUCED_MEDIA, NARROW_MEDIA))
    except ValueError as error:
        return problems + [str(error)]
    try:
        keyframes = [
            at_rule
            for at_rule in parse_cascade_at_rules(surface_css)
            if at_rule.name.endswith("keyframes")
        ]
        if (
            len(keyframes) != 1
            or keyframes[0].prelude != "@keyframes popover-enter"
        ):
            problems.append("keyframes 缺失或重复")
        else:
            frames = parse_cascade_rules(keyframes[0].body)
            actual_frames = [
                (frame.selector, declaration_map(frame.body))
                for frame in frames
            ]
            if any(frame.contexts for frame in frames) or actual_frames != [
                ("from", {"opacity": "0"}),
                ("to", {"opacity": "1"}),
            ]:
                problems.append("keyframes 声明失配")
    except ValueError as error:
        problems.append(f"keyframes 声明无效：{error}")

    expected_groups = (
        (None, BASE_SELECTOR, BASE_DECLARATIONS),
        (None, BASE_SELECTOR + ":focus-visible", ROOT_FOCUS_DECLARATIONS),
        (None, ITEM_SELECTOR + ":focus-visible", ITEM_FOCUS_DECLARATIONS),
        (None, DISABLED_SELECTOR, DISABLED_DECLARATIONS),
        (None, SURFACE_SELECTOR, THEME_DECLARATIONS),
        (REDUCED_MEDIA, BASE_SELECTOR, MOTION_DECLARATIONS),
        ("html[data-motion=\"reduced\"]", BASE_SELECTOR, MOTION_DECLARATIONS),
        (NARROW_MEDIA, SURFACE_SELECTOR + "[data-popover]", {"max-width": "min(300px, calc(100vw - 20px))"}),
    )
    expected_rule_keys = sorted(
        (media or "", selector) for media, selector, _ in expected_groups
    )
    actual_rule_keys = sorted(
        (media or "", selector) for media, selector, _ in surface_rules
    )
    if actual_rule_keys != expected_rule_keys:
        problems.append("共享 Popover 存在未登记或缺失的规则")
    try:
        for media, selector, expected in expected_groups:
            entries = [(media_, selector_, body) for media_, selector_, body in surface_rules
                       if media_ == media and selector_ == selector]
            if len(entries) != 1:
                problems.append(f"登记规则缺失或重复：{selector or media}")
                continue
            if declaration_map(entries[0][2]) != expected:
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


TS_REGEX_KEYWORDS = frozenset((
    "await",
    "case",
    "delete",
    "do",
    "else",
    "in",
    "instanceof",
    "new",
    "of",
    "return",
    "throw",
    "typeof",
    "void",
    "yield",
))
TS_REGEX_PREFIX = frozenset("([{:;,=!?&|+-*%^~<>)]}")


def _ts_regex_allowed(last_char: str, last_word: str) -> bool:
    return (
        not last_char
        or last_word in TS_REGEX_KEYWORDS
        or last_char in TS_REGEX_PREFIX
    )


def without_ts_comments(source: str) -> str:
    result: list[str] = []
    index = 0
    length = len(source)
    last_char = ""
    last_word = ""

    while index < length:
        char = source[index]
        following = source[index + 1] if index + 1 < length else ""

        if char in "'\"`":
            quote = char
            result.append(char)
            index += 1
            while index < length:
                char = source[index]
                result.append(char)
                index += 1
                if char == "\\" and index < length:
                    result.append(source[index])
                    index += 1
                elif char == quote:
                    break
            last_char = quote
            last_word = ""
            continue

        if char == "/" and following == "/":
            index += 2
            while index < length and source[index] not in "\r\n":
                index += 1
            continue

        if char == "/" and following == "*":
            index += 2
            while index + 1 < length and source[index:index + 2] != "*/":
                index += 1
            index = min(index + 2, length)
            continue

        if char == "/" and _ts_regex_allowed(last_char, last_word):
            result.append(char)
            index += 1
            in_class = False
            escaped = False
            while index < length:
                char = source[index]
                result.append(char)
                index += 1
                if escaped:
                    escaped = False
                    continue
                if char == "\\":
                    escaped = True
                elif char == "[":
                    in_class = True
                elif char == "]":
                    in_class = False
                elif char == "/" and not in_class:
                    break
                elif char in "\r\n":
                    break
            while index < length and source[index] in "dgimsuvy":
                result.append(source[index])
                index += 1
            last_char = "/"
            last_word = ""
            continue

        if char.isalpha() or char in "_$":
            start = len(result)
            while index < length and (
                source[index].isalnum() or source[index] in "_$"
            ):
                result.append(source[index])
                index += 1
            last_word = "".join(result[start:])
            last_char = last_word[-1]
            continue

        if char.isdigit():
            while index < length and (
                source[index].isalnum() or source[index] in "._"
            ):
                result.append(source[index])
                index += 1
            last_char = source[index - 1]
            last_word = ""
            continue

        result.append(char)
        index += 1
        if not char.isspace():
            last_char = char
            last_word = ""

    return "".join(result)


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


def _selector_in_scopes(selector: str, scopes: tuple[str, ...]) -> bool:
    return any(
        selector_mentions_class(selector, scope, include_functional=True)
        for scope in scopes
    )


DATA_POPOVER_SELECTOR = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?data-popover"
    r"(?:\s*[~|^$*!]?=|\s*\])",
    re.IGNORECASE,
)
ROLE_ATTRIBUTE_SELECTOR = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?role"
    r"(?:\s*([~|^$*]?=)\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s\]\"']+))"
    r"\s*(?:[iIsS]\s*)?)?\]",
    re.IGNORECASE,
)
MENU_ROLES = ("menu", "menuitem", "menuitemcheckbox", "menuitemradio")
BARE_CLASS_ATTRIBUTE_SELECTOR = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?class\s*\]",
    re.IGNORECASE,
)


def _role_value_matches_menu(operator: str, value: str) -> bool:
    value = value.lower()
    for role in MENU_ROLES:
        if operator in {"=", "~="} and role == value:
            return True
        if operator == "|=" and (role == value or role.startswith(value + "-")):
            return True
        if operator == "^=" and role.startswith(value):
            return True
        if operator == "$=" and role.endswith(value):
            return True
        if operator == "*=" and value in role:
            return True
    return False


def _role_attribute_targets_menu(selector: str) -> bool:
    for match in ROLE_ATTRIBUTE_SELECTOR.finditer(selector):
        operator = match.group(1)
        if operator is None:
            return True
        value = next(
            group for group in match.groups()[1:4] if group is not None
        )
        if _role_value_matches_menu(operator, value.strip()):
            return True
    return False


def _has_class_constraint(selector: str) -> bool:
    cleaned = unescape_css(selector)
    return bool(class_tokens(cleaned, strip_has=False)) or bool(
        class_attribute_selectors(cleaned)
    )


ZERO_OUTLINE_VALUE = re.compile(
    r"^[+-]?0(?:\.0+)?(?:[a-z%]+)?$",
    re.IGNORECASE,
)
TRANSPARENT_COLOR_FUNCTION = re.compile(
    r"^(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(.*"
    r"(?:,|/)\s*[+-]?0(?:\.0+)?%?\s*\)$",
    re.IGNORECASE | re.DOTALL,
)


def _is_zero_outline_value(value: str) -> bool:
    return ZERO_OUTLINE_VALUE.fullmatch(re.sub(r"\s+", "", value)) is not None


def _is_transparent_outline_color(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if normalized == "transparent":
        return True
    if re.fullmatch(r"#[0-9a-f]{4}", normalized):
        return normalized.endswith("0")
    if re.fullmatch(r"#[0-9a-f]{8}", normalized):
        return normalized.endswith("00")
    return TRANSPARENT_COLOR_FUNCTION.fullmatch(normalized) is not None


def _contains_transparent_outline_color(value: str) -> bool:
    normalized = " ".join(value.lower().split())
    if "transparent" in normalized:
        return True
    for pattern in (r"#[0-9a-f]{4}\b", r"#[0-9a-f]{8}\b"):
        for match in re.finditer(pattern, normalized):
            if _is_transparent_outline_color(match.group(0)):
                return True
    for match in re.finditer(
        r"(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\([^)]*\)",
        normalized,
        re.IGNORECASE,
    ):
        if _is_transparent_outline_color(match.group(0)):
            return True
    return False


def _focus_ring_suppression(body: str) -> bool:
    try:
        values = declaration_map(body)
    except ValueError:
        return True
    for name, raw_value in values.items():
        value = " ".join(raw_value.split()).lower()
        if name == "all":
            return True
        if name == "outline-style" and value in {"none", "hidden"}:
            return True
        if name == "outline-width" and _is_zero_outline_value(value):
            return True
        if name == "outline-color" and _is_transparent_outline_color(value):
            return True
        if name == "outline":
            tokens = re.findall(r"[a-z0-9.%+-]+", value)
            if (
                any(
                    token in {"none", "hidden"}
                    or _is_zero_outline_value(token)
                    for token in tokens
                )
                or _contains_transparent_outline_color(value)
            ):
                return True
    return False


def _important_declaration(body: str) -> bool:
    for declaration in split_css_declarations(body):
        _, separator, value = declaration.partition(":")
        if separator and re.search(r"!\s*important\b", value, re.I):
            return True
    return False


SHARED_FOCUS_CLASS_SPECIFICITY = 4
GLOBAL_POPOVER_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_POPOVER_ATTRIBUTES = frozenset((
    "aria-disabled",
    "class",
    "data-popover",
    "id",
    "role",
    "tabindex",
    "type",
))
ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)


def _selector_class_specificity(selector: str) -> tuple[int, int]:
    cleaned = unescape_css(selector)
    cleaned = re.sub(r":where\s*\([^)]*\)", " ", cleaned, flags=re.I)
    cleaned = re.sub(r":(?:is|not|has)\s*\(", "(", cleaned, flags=re.I)
    attributes = re.findall(r"\[[^\]]*\]", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    ids = len(re.findall(r"#[-\w]+", cleaned))
    classes = (
        len(re.findall(r"\.[-_a-zA-Z][\w-]*", cleaned))
        + len(re.findall(r"(?<!:):(?!:)[-_a-zA-Z][\w-]*", cleaned))
        + len(attributes)
    )
    return ids, classes


def _can_override_shared_focus(selector: str) -> bool:
    ids, classes = _selector_class_specificity(selector)
    return ids > 0 or classes >= SHARED_FOCUS_CLASS_SPECIFICITY


def _generic_popover_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_POPOVER_ANCESTOR_CLASSES:
        return False
    attributes = {
        match.group(1).lower()
        for match in ATTRIBUTE_NAME.finditer(cleaned)
    }
    return attributes <= GLOBAL_POPOVER_ATTRIBUTES


def _generic_popover_override(rule) -> bool:
    names = declaration_names(rule.body)
    forbidden = property_family_matches(names, ("outline",))
    if not forbidden:
        return False
    raw_scope_text = _rule_scope_text(rule)
    if not _generic_popover_selector_may_match(raw_scope_text):
        return False
    if (
        _has_class_constraint(raw_scope_text)
        and not _can_override_shared_focus(raw_scope_text)
    ):
        return False
    scope_text = unescape_css(raw_scope_text)
    if (
        ROLE_ATTRIBUTE_SELECTOR.search(scope_text)
        and not _role_attribute_targets_menu(scope_text)
    ):
        return False
    if _can_override_shared_focus(raw_scope_text):
        return True
    return _focus_ring_suppression(rule.body)


def _targets_popover_focus(selector: str, scopes: tuple[str, ...]) -> bool:
    cleaned = unescape_css(selector)
    return (
        _selector_in_scopes(selector, scopes)
        or BARE_CLASS_ATTRIBUTE_SELECTOR.search(cleaned) is not None
        or DATA_POPOVER_SELECTOR.search(cleaned) is not None
        or _role_attribute_targets_menu(cleaned)
    )


def _rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))


def focus_override_problems(
    css: str,
    filename: str,
    scopes: tuple[str, ...] = POPOVER_SCOPES,
) -> list[str]:
    problems: list[str] = []
    for at_rule in parse_cascade_at_rules(css):
        if not at_rule.name.endswith("keyframes"):
            continue
        for frame in parse_cascade_rules(at_rule.body):
            names = declaration_names(frame.body)
            forbidden = (
                property_family_matches(names, ("outline",))
                + property_family_matches(names, ("all",))
                + sorted(set(names) & set(PROTECTED_THEME_TOKENS))
            )
            if forbidden:
                problems.append(
                    f"{filename}: {at_rule.prelude} {frame.selector} "
                    "不得修改 Popover 焦点属性："
                    + ", ".join(sorted(set(forbidden)))
                )
    for rule in parse_cascade_rules(css):
        names = declaration_names(rule.body)
        forbidden = (
            property_family_matches(names, ("outline",))
            + property_family_matches(names, ("all",))
            + sorted(set(names) & set(PROTECTED_THEME_TOKENS))
        )
        if not forbidden:
            continue
        targeted = _targets_popover_focus(_rule_scope_text(rule), scopes)
        generic = _generic_popover_override(rule)
        important = _important_declaration(rule.body)
        if not (targeted or generic or important):
            continue
        if (filename, rule.contexts, rule.selector) in OUTLINE_EXEMPT_RULES:
            try:
                values = declaration_map(rule.body)
            except ValueError as error:
                problems.append(f"{filename}: {rule.selector}: {error}")
                continue
            if (
                set(forbidden) == {"outline"}
                and values.get("outline") == "none"
                and values == OUTLINE_EXEMPT_DECLARATIONS
            ):
                continue
        problems.append(
            f"{_rule_scope_text(rule)} 不得覆盖共享 Popover 焦点："
            + ", ".join(sorted(set(forbidden)))
        )
    return problems


def focus_token_override_problems(
    style_documents: dict[str, str],
) -> list[str]:
    problems = protected_theme_token_problems(
        style_documents,
        token_filename="tokens.css",
        allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
    )
    tokens_css = style_documents.get("tokens.css")
    if tokens_css is None:
        return problems
    expected_values = {
        "--cpui-focus-ring-width": "3px",
        "--cpui-focus-ring-offset": "2px",
        "--cpui-focus-ring-color": "var(--accent-cyan)",
    }
    try:
        rules = parse_cascade_rules(tokens_css)
    except ValueError:
        return problems
    for token, expected in expected_values.items():
        values: list[str] = []
        for rule in rules:
            if rule.contexts or unescape_css(rule.selector).strip() != ":root":
                continue
            try:
                declarations = declaration_map(rule.body)
            except ValueError:
                continue
            if token in declarations:
                values.append(" ".join(declarations[token].split()))
        if values and any(value != expected for value in values):
            problems.append(
                f"tokens.css: {token} 必须保持 {expected}，实际 "
                + ", ".join(values)
            )
    return problems


def legacy_surface_problems(css: str, *, require_root: bool = True) -> list[str]:
    problems: list[str] = []
    all_rules = parse_cascade_rules(css)
    rules = [rule for rule in all_rules if _legacy_popover_subject(rule.selector)]
    if require_root and not rules:
        problems.append("legacy Popover 根规则缺失")
    for rule in rules:
        forbidden = property_family_matches(declaration_names(rule.body), LEGACY_SURFACE_ROOTS)
        if forbidden:
            problems.append(f"legacy Popover surface 声明残留：{rule.selector}: {', '.join(forbidden)}")
    for rule in all_rules:
        scope_text = _rule_scope_text(rule)
        if not selector_mentions_class(
            scope_text, "ui-popover", include_functional=True
        ):
            continue
        forbidden = property_family_matches(declaration_names(rule.body), ("outline",))
        if forbidden:
            problems.append(
                f"legacy Popover 焦点声明残留：{scope_text}: {', '.join(forbidden)}"
            )
    return problems


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    style_documents = {
        path.name: path.read_text(encoding="utf-8") for path in STYLE_FILES
    }
    surface_style = style_documents[SURFACE_STYLE.name]
    legacy_style = style_documents[LEGACY_STYLE.name]
    app_style = style_documents[APP_STYLE.name]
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
    override_problems = [
        f"{filename}: {problem}"
        for filename, css in style_documents.items()
        if filename != SURFACE_STYLE.name
        for problem in focus_override_problems(css, filename)
    ]
    structural += expect(not override_problems, "Popover 焦点覆盖越界：" + ";".join(override_problems))
    token_override_problems = focus_token_override_problems(style_documents)
    structural += expect(
        not token_override_problems,
        "Popover 主题令牌重定义：" + ";".join(token_override_problems),
    )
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
        (
            'const url = "http://"; fetch("https://example.test")',
            "network",
        ),
        (
            'const open = "/*"; fetch("https://example.test"); '
            'const close = "*/";',
            "network",
        ),
        (
            'const pattern = /[//]/; fetch("https://example.test")',
            "network",
        ),
        (
            'const template = `//`; fetch("https://example.test")',
            "network",
        ),
    )
    for mutation, label in runtime_mutations:
        mutated = without_ts_comments(source + "\n" + mutation)
        behavior += expect(any(pattern.search(mutated) for pattern, _ in FORBIDDEN_RUNTIME), f"runtime 变异未拒绝：{label}")
    comment_only = (
        '// fetch("https://example.test")\n'
        '/* window.boss.invoke("x") */'
    )
    behavior += expect(
        not any(
            pattern.search(without_ts_comments(comment_only))
            for pattern, _ in FORBIDDEN_RUNTIME
        ),
        "真实注释不应触发 runtime 禁用",
    )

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
        rejected = any(label in problem for problem in style_problems(mutated))
        behavior += expect(rejected, f"surface 变异未拒绝：{label}")

    root_focus_block = (
        BASE_SELECTOR + ":focus-visible {\n"
        f"  outline: {FOCUS_OUTLINE};\n"
        f"  outline-offset: {FOCUS_OFFSET};\n"
        "}"
    )
    item_focus_block = (
        ITEM_SELECTOR + ":focus-visible {\n"
        f"  outline: {FOCUS_OUTLINE};\n"
        f"  outline-offset: {FOCUS_OFFSET};\n"
        "  background: var(--btn-ghost-hover);\n"
        "}"
    )
    focus_mutations = (
        (
            surface_style.replace(root_focus_block, "", 1),
            "登记规则缺失或重复",
            "空菜单根焦点规则缺失",
        ),
        (
            surface_style.replace(
                item_focus_block,
                ITEM_SELECTOR + ":focus-visible {\n"
                "  outline: none;\n"
                "  background: var(--btn-ghost-hover);\n"
                "}",
                1,
            ),
            "登记声明失配",
            "菜单项弱焦点回流",
        ),
        (
            surface_style.replace(
                f"  outline-offset: {FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                "  outline-offset: var(--cpui-focus-ring-offset);\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "登记声明失配",
            "菜单项正向焦点偏移",
        ),
        (
            surface_style.replace(
                f"  outline: {FOCUS_OUTLINE};\n"
                f"  outline-offset: {FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                "  outline: var(--cpui-focus-ring-width) solid var(--cpui-border);\n"
                f"  outline-offset: {FOCUS_OFFSET};\n"
                "  background: var(--btn-ghost-hover);",
                1,
            ),
            "登记声明失配",
            "菜单项弱颜色令牌",
        ),
        (
            surface_style.replace(
                f"  outline: {FOCUS_OUTLINE};\n",
                f"  outline: {FOCUS_OUTLINE};\n  OUTLINE-WIDTH: 0;\n",
                1,
            ),
            "登记声明失配",
            "根回退 longhand 焦点覆盖",
        ),
    )
    for mutated, expected, label in focus_mutations:
        expect(mutated != surface_style, f"焦点 mutation 未改变输入：{label}")
        behavior += expect(
            any(expected in problem for problem in style_problems(mutated)),
            f"焦点样式变异未拒绝：{label}",
        )

    consumer_mutations = (
        (
            "composer-menu-cpui.css",
            style_documents["composer-menu-cpui.css"]
            + "\n.composer-cpui-menu > button { OUTLINE-WIDTH: 0; }",
            "Composer 非焦点长属性",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n.profile-menu > button:focus-visible { outline: none; }",
            "Profile 局部焦点回流",
        ),
        (
            "summary-panel.css",
            style_documents["summary-panel.css"]
            + "\n.summary-panel-popover [role=menuitem]:foc\\75 s-visible { outline: none; }",
            "Summary 转义焦点回流",
        ),
        (
            "navigation-context-menu.css",
            style_documents["navigation-context-menu.css"]
            + "\n@scope (.navigation-context-menu-surface) { button { outline: none; } }",
            "Navigation context scope 覆盖",
        ),
        (
            "navigation-explore-menu.css",
            style_documents["navigation-explore-menu.css"]
            + "\n.rail-explore-menu-surface { --cpui-focus-ring-width: 0px; }",
            "Explore 焦点令牌重定义",
        ),
        (
            "sidebar-menu-cpui.css",
            style_documents["sidebar-menu-cpui.css"]
            + "\n.ui-popover.ui-popover-portal.sidebar-context-menu "
            "[role=\"menuitem\"]:focus-visible { all: unset; }",
            "Sidebar 全局 reset 回流",
        ),
        (
            "sidebar-menu-cpui.css",
            style_documents["sidebar-menu-cpui.css"]
            + "\n[role^=\"menuitem\"]:focus-visible { outline: none; }",
            "无作用域 role 焦点回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n.popover-surface.popover-surface.popover-surface"
            ":focus-visible { outline: none; }",
            "通用根别名焦点回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[data-popover][data-popover][data-popover]"
            "[data-popover]:focus-visible { outline: none; }",
            "portal 属性高特异性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[role|=\"menuitem\"][role|=\"menuitem\"][role|=\"menuitem\"]"
            ":focus-visible { outline: none; }",
            "role |= 菜单属性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[class~=\"UI-POPOVER\" i][class~=\"UI-POPOVER\" i]"
            ":focus-visible { outline: none; }",
            "class 属性 i 标志回流",
        ),
        (
            "composer-menu-cpui.css",
            style_documents["composer-menu-cpui.css"]
            + "\n.composer-cpui-menu > button { o\\75 tline-width: 0; }",
            "声明属性转义回流",
        ),
        (
            "composer-menu-cpui.css",
            style_documents["composer-menu-cpui.css"]
            + "\n.composer-cpui-menu { --cpui-surface: var(--cpui-focus-ring-color); }",
            "焦点依赖表面令牌覆盖",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[*|class~=\"ui-popover\"]:focus-visible { outline: none; }",
            "命名空间 class 属性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[*|role^=\"menuitem\"]:focus-visible { outline: none; }",
            "命名空间 role 属性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[class][class][class][class]:focus-visible { outline: none; }",
            "通用 class 属性高特异性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n*:focus-visible { outline: none !important; }",
            "全局 important 焦点抑制",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n#root #root button[type]:focus-visible { outline-width: 0; }",
            "无 class 约束的高特异性焦点回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n.ui-popover/**/.ui-popover-portal:focus-visible { outline: none; }",
            "注释复合选择器回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n@keyframes vanish { to { outline-width: 0; } }",
            "关键帧持久隐藏焦点",
        ),
        (
            "composer-menu-cpui.css",
            style_documents["composer-menu-cpui.css"]
            + "\n.composer-cpui-menu .composer-menu-search input "
            "{ outline: none; opacity: 0; }",
            "搜索输入豁免附带视觉破坏声明",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n.dark.dark.dark.dark button:focus-visible { outline: none; }",
            "重复全局祖先类高特异性回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[id][id][id][id]:focus-visible { outline-width: 0ch; }",
            "任意单位零宽 outline 回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[id][id][id][id]:focus-visible "
            "{ outline-color: rgb(0 0 0 / 0); }",
            "函数透明 outline 回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n*:focus-visible { outline: none; outline: none; }",
            "重复 outline 声明隐藏焦点回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[id][id][id][id]:focus-visible "
            "{ outline-offset: 100px; }",
            "高特异性通用正向焦点偏移回流",
        ),
        (
            "profile-menu.css",
            style_documents["profile-menu.css"]
            + "\n[id][id][id][id]:focus-visible "
            "{ outline-color: var(--cpui-surface); }",
            "高特异性通用同色焦点环回流",
        ),
    )
    for filename, mutated, label in consumer_mutations:
        expect(mutated != style_documents[filename], f"消费者 mutation 未改变输入：{label}")
        behavior += expect(
            bool(focus_override_problems(mutated, filename)),
            f"Popover 消费者焦点变异未拒绝：{label}",
        )
    behavior += expect(
        not focus_override_problems(
            ".unrelated-surface input:focus-visible { outline: none; }",
            "unrelated.css",
        ),
        "非 Popover 输入焦点规则不应误报",
    )
    behavior += expect(
        not focus_override_problems(
            ".ui-popover .fake-scope { --template: \"a; outline: none\"; }",
            "composer-menu-cpui.css",
        ),
        "字符串分号不应误判 outline",
    )
    behavior += expect(
        not focus_override_problems(
            ".ui-popover .fake-scope "
            "{ --template: {foo; outline: none}; }",
            "composer-menu-cpui.css",
        ),
        "自定义属性块值不应误判 outline",
    )
    behavior += expect(
        not focus_override_problems(
            "[role=\"dialog\"]:focus-visible { outline: none; }",
            "profile-menu.css",
        )
        and not focus_override_problems(
            "[role=\"button\"]:focus-visible { outline: none; }",
            "profile-menu.css",
        ),
        "非菜单 role 不应误判为 Popover 覆盖",
    )
    behavior += expect(
        any(
            focus_override_problems(
                ".composer-cpui-menu .composer-menu-search input "
                "{ outline: none; all: unset; }",
                "composer-menu-cpui.css",
            )
        ),
        "输入焦豁免不得放行额外 reset",
    )
    behavior += expect(
        not any(
            "未登记 selector" in problem
            for problem in style_problems(
                surface_style.replace(
                    BASE_SELECTOR + ":focus-visible",
                    ".ui-popove/**/r.ui-popover-portal[data-popover]:focus-visible",
                    1,
                )
            )
        ),
        "注释拼接后的登记 selector 应按真实语义解析",
    )
    behavior += expect(
        any(
            "keyframes 声明失配" in problem
            for problem in style_problems(
                surface_style.replace(
                    "opacity: 1;",
                    "opacity: 1;\n    outline: none;",
                    1,
                )
            )
        ),
        "Popover keyframe 焦点声明变异应被拒绝",
    )
    behavior += expect(
        "outline: none"
        in clean_css(
            '.safe { content: "/*"; } .target { outline: none; } '
            '.safe-end { content: "*/"; }'
        ),
        "CSS 字符串中的注释标记不得吞掉后续规则",
    )

    token_mutations = (
        (
            "body { --cpui-focus-ring-width: 0px; }",
            "任意主题作用域重定义",
        ),
        (
            ":root { --cpui-focus-ring-color: transparent; }",
            "重复根主题定义",
        ),
        (
            ":root { --cpui-surface: var(--cpui-focus-ring-color); }",
            "表面令牌后置覆盖",
        ),
        (
            "@property --cpui-focus-ring-color { syntax: \"<color>\"; "
            "inherits: false; initial-value: transparent; }",
            "焦点令牌属性注册",
        ),
        (
            "@pr\\6f perty --cpui-focus-ring-color { syntax: \"<color>\"; "
            "inherits: false; initial-value: transparent; }",
            "转义 at-rule 焦点令牌属性注册",
        ),
        (
            "@property --\\63 pui-focus-ring-color { syntax: \"<color>\"; "
            "inherits: false; initial-value: transparent; }",
            "转义属性名焦点令牌注册",
        ),
    )
    for extra_rule, label in token_mutations:
        mutated = dict(style_documents)
        mutated["tokens.css"] += "\n" + extra_rule
        behavior += expect(
            bool(focus_token_override_problems(mutated)),
            f"Popover 主题令牌变异未拒绝：{label}",
        )
    width_mutation = style_documents["tokens.css"].replace(
        "--cpui-focus-ring-width: 3px;",
        "--cpui-focus-ring-width: 0px;",
        1,
    )
    expect(
        width_mutation != style_documents["tokens.css"],
        "Popover 焦点宽度原地 mutation 未改变输入",
    )
    mutated_width = dict(style_documents)
    mutated_width["tokens.css"] = width_mutation
    behavior += expect(
        bool(focus_token_override_problems(mutated_width)),
        "Popover 焦点宽度原地弱化未拒绝",
    )
    string_property_safe = dict(style_documents)
    string_property_safe["tokens.css"] += (
        "\n.x { content: \"@property --cpui-focus-ring-color { x }\"; }\n"
    )
    behavior += expect(
        not focus_token_override_problems(string_property_safe),
        "字符串中的 @property 文本不应误报",
    )
    uppercase_token_safe = dict(style_documents)
    uppercase_token_safe["tokens.css"] += (
        "\n:root { --CPUI-FOCUS-RING-COLOR: transparent; }\n"
    )
    behavior += expect(
        not focus_token_override_problems(uppercase_token_safe),
        "大小写不同的自定义属性不应误判为焦点令牌",
    )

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
        (legacy_style + "\n.ui-popover [role^=\"menuitem\"]:focus-visible { outline: none; }", "后代弱焦点回流"),
        (legacy_style + "\n.ui-popover > button:focus-visible { outline-width: 0; }", "焦点长属性回流"),
    )
    for mutated, label in legacy_reject_mutations:
        behavior += expect(bool(legacy_surface_problems(mutated)), f"旧 Popover surface 声明回流未拒绝：{label}")
    legacy_safe_mutations = (
        (legacy_style + "\n.ui-popover-extra { background: var(--panel-glass); }", "相似 class 不应误报"),
        (legacy_style + "\n.ui-popover > button { background: transparent; }", "子元素规则不应误报"),
        (legacy_style + "\n.ui-popover.align-right { left: auto; right: 0; }", "对齐修饰规则不应误报"),
        (legacy_style + "\n.ui-popover { border: 1px solid var(--border-color); }", "边框几何不应误报"),
        (legacy_style + "\n.ui-popover > button:focus-visible { background: var(--btn-ghost-hover); }", "焦点背景不应误报"),
    )
    for mutated, label in legacy_safe_mutations:
        behavior += expect(not legacy_surface_problems(mutated), f"旧级联边界误报：{label}")
    legacy_app_reject_mutations = (
        (app_style + "\n.ui-popover { background: var(--panel-glass); }", "app.css 根规则背景回流"),
        (app_style + "\n.shell .ui-popover:hover { border-color: var(--accent-cyan); }", "app.css 祖先伪类长属性回流"),
        (app_style + "\n[class~=\"ui-popover\"] { box-shadow: var(--shadow-popup); }", "app.css 属性选择器回流"),
        (app_style + "\n.ui-popover [role=\"menuitem\"]:focus-visible { outline: none; }", "app.css 后代弱焦点回流"),
    )
    for mutated, label in legacy_app_reject_mutations:
        behavior += expect(bool(legacy_surface_problems(mutated, require_root=False)), f"旧 Popover surface 声明回流未拒绝：{label}")
    legacy_app_safe_mutations = (
        (app_style + "\n.ui-popover-extra { background: var(--panel-glass); }", "app.css 相似 class 不应误报"),
        (app_style + "\n.ui-popover > button { background: transparent; }", "app.css 子元素规则不应误报"),
        (app_style + "\n.ui-popover > button:focus-visible { background: var(--btn-ghost-hover); }", "app.css 焦点背景不应误报"),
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
