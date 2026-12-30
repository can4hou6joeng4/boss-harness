"""Helpers for visual guards that reject legacy cascade rules.

The module only parses stylesheet text and never writes to the repository.
"""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class CssRule:
    contexts: tuple[str, ...]
    selector: str
    body: str


@dataclass(frozen=True)
class CssAtRule:
    contexts: tuple[str, ...]
    name: str
    prelude: str
    body: str


def strip_comments(css: str) -> str:
    result: list[str] = []
    index = 0
    length = len(css)
    quote = ""
    escaped = False
    while index < length:
        char = css[index]
        if escaped:
            result.append(char)
            escaped = False
            index += 1
            continue
        if char == "\\":
            result.append(char)
            escaped = True
            index += 1
            continue
        if quote:
            result.append(char)
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "'\"":
            quote = char
            result.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and css[index + 1] == "*":
            closing = css.find("*/", index + 2)
            if closing < 0:
                break
            index = closing + 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _matching_brace(text: str, opening: int, end: int) -> int:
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


def split_selector_list(prelude: str) -> list[str]:
    parts: list[str] = []
    buffer: list[str] = []
    depth = 0
    bracket = 0
    quote = ""
    escaped = False
    for char in prelude:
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
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        elif char == "," and depth == 0 and bracket == 0:
            parts.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    parts.append("".join(buffer).strip())
    return [part for part in parts if part]


DECLARATION_AT_RULES = frozenset((
    "@font-face",
    "@page",
    "@property",
    "@counter-style",
    "@font-feature-values",
    "@font-palette-values",
    "@viewport",
    "@color-profile",
))
AT_RULE_NAME = re.compile(r"@[a-zA-Z-]+")
PROPERTY_REGISTRATION = re.compile(
    r"@property\s+(--[^\s{]+)",
    re.IGNORECASE,
)


def _next_delimiter(text: str, start: int, end: int) -> tuple[int, str]:
    depth = 0
    quote = ""
    escaped = False
    index = start
    while index < end:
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
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif depth == 0 and char in "{;":
            return index, char
        index += 1
    return -1, ""


def _has_unquoted_brace(text: str) -> bool:
    quote = ""
    escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char in "{}":
            return True
    return False


def _braced_declarations_are_custom(body: str) -> bool:
    declarations = split_css_declarations(body)
    if not declarations:
        return False
    for declaration in declarations:
        name, separator, value = declaration.partition(":")
        if not separator:
            return False
        normalized = unescape_css(name).strip()
        if ("{" in value or "}" in value) and not normalized.startswith("--"):
            return False
    return True


def _parse_document(css: str) -> tuple[list[CssRule], list[CssAtRule]]:
    text = strip_comments(css)
    rules: list[CssRule] = []
    at_rules: list[CssAtRule] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening, kind = _next_delimiter(text, cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = text[cursor:opening].strip()
            if kind == ";":
                cursor = opening + 1
                continue
            closing = _matching_brace(text, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            body = text[opening + 1:closing]
            if prelude.startswith("@"):
                decoded_prelude = unescape_css(prelude)
                match = AT_RULE_NAME.match(decoded_prelude)
                name = (
                    match.group(0).lower()
                    if match
                    else decoded_prelude.split(None, 1)[0].lower()
                )
                at_rules.append(CssAtRule(contexts, name, prelude, body))
                if name == "@keyframes" or name.endswith("keyframes") or name in DECLARATION_AT_RULES:
                    cursor = closing + 1
                    continue
                normalized = re.sub(r"\s+", " ", prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            elif _has_unquoted_brace(body):
                if not _braced_declarations_are_custom(body):
                    raise ValueError("发现未解析的嵌套样式块")
                for selector in split_selector_list(prelude):
                    rules.append(CssRule(contexts, selector, body))
            else:
                for selector in split_selector_list(prelude):
                    rules.append(CssRule(contexts, selector, body))
            cursor = closing + 1

    walk(0, len(text), ())
    return rules, at_rules


def parse_rules(css: str) -> list[CssRule]:
    return _parse_document(css)[0]


def parse_at_rules(css: str) -> list[CssAtRule]:
    return _parse_document(css)[1]


def split_css_declarations(body: str) -> list[str]:
    parts: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote = ""
    escaped = False
    for char in body:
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
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        if char == ";" and depth == 0:
            declaration = "".join(buffer).strip()
            if declaration:
                parts.append(declaration)
            buffer = []
            continue
        buffer.append(char)
    declaration = "".join(buffer).strip()
    if declaration:
        parts.append(declaration)
    return parts


def declaration_names(body: str) -> set[str]:
    names: set[str] = set()
    for declaration in split_css_declarations(body):
        if ":" not in declaration:
            continue
        name = unescape_css(declaration.split(":", 1)[0]).strip()
        if not name.startswith("--"):
            name = name.lower()
        if name:
            names.add(name)
    return names


def protected_theme_token_problems(
    style_documents: dict[str, str],
    *,
    token_filename: str,
    allowed_selectors: dict[str, tuple[str, ...]],
) -> list[str]:
    allowed = {
        (token, token_filename, selector, ()): 1
        for token, selectors in allowed_selectors.items()
        for selector in selectors
    }
    protected = tuple(allowed_selectors)
    protected_set = set(protected)
    actual: dict[tuple[str, str, str, tuple[str, ...]], int] = {}
    problems: list[str] = []
    for filename, css in style_documents.items():
        try:
            rules, at_rules = _parse_document(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for at_rule in at_rules:
            if at_rule.name != "@property":
                continue
            match = PROPERTY_REGISTRATION.match(unescape_css(at_rule.prelude))
            if match is None:
                continue
            token = match.group(1)
            if token in protected_set:
                problems.append(f"{filename}: 不得注册焦点依赖令牌 {token}")
        for rule in rules:
            names: list[str] = []
            valid = True
            for declaration in split_css_declarations(rule.body):
                name, separator, _ = declaration.partition(":")
                normalized = unescape_css(name).strip()
                if not normalized.startswith("--"):
                    normalized = normalized.lower()
                if not separator or not normalized:
                    problems.append(
                        f"{filename}: {rule.selector} 声明格式无效"
                    )
                    valid = False
                    break
                names.append(normalized)
            if not valid:
                continue
            for token in protected:
                count = names.count(token)
                if not count:
                    continue
                key = (token, filename, rule.selector, rule.contexts)
                actual[key] = actual.get(key, 0) + count
                if key not in allowed:
                    problems.append(
                        f"{filename}: {' '.join((*rule.contexts, rule.selector))} "
                        f"不得重定义 {token}"
                    )
    for key, expected in allowed.items():
        if actual.get(key, 0) != expected:
            token, filename, selector, _ = key
            problems.append(
                f"{filename}: {selector} 的 {token} 定义数量应为 {expected}"
            )
    return problems


PROPERTY_FAMILY_ALIASES = {
    "gap": ("row-gap", "column-gap"),
}


def property_family_matches(
    names: set[str],
    roots: set[str] | tuple[str, ...],
    exclude: set[str] | tuple[str, ...] = (),
) -> list[str]:
    matches: set[str] = set()
    for name in names:
        if name in exclude:
            continue
        for root in roots:
            if (name == root or name.startswith(root + "-")
                    or name in PROPERTY_FAMILY_ALIASES.get(root, ())):
                matches.add(name)
                break
    return sorted(matches)


def unescape_css(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    result: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\":
            result.append(char)
            index += 1
            continue
        index += 1
        if index >= len(text):
            break
        if text[index] == "\n":
            index += 1
            continue
        match = re.match(r"[0-9a-fA-F]{1,6}", text[index:])
        if match:
            code = int(match.group(0), 16)
            index += len(match.group(0))
            if index < len(text) and text[index] in " \t\n":
                index += 1
            result.append(chr(code) if 0 < code <= 0x10FFFF else "\uFFFD")
        else:
            result.append(text[index])
            index += 1
    return "".join(result)


def _mask_function(selector: str, name: str, keep: bool) -> str:
    pattern = re.compile(r":" + re.escape(name) + r"\s*\(", re.I)
    while True:
        match = pattern.search(selector)
        if match is None:
            return selector
        start = match.start()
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
        replacement = inner if keep else ""
        selector = selector[:start] + replacement + selector[cursor:]


def _strip_non_subject_functions(selector: str) -> str:
    selector = _mask_function(selector, "not", False)
    selector = _mask_function(selector, "has", False)
    return selector


CLASS_TOKEN = re.compile(r"\.(-?[_a-zA-Z][\w-]*)")
CLASS_ATTR = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?class\s*"
    r"(~=|\|=|\^=|\$=|\*=|=)\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s\]\"']+))"
    r"\s*(?:([iIsS])\s*)?\]",
    re.I,
)


def class_tokens(selector: str, *, strip_has: bool = True) -> set[str]:
    cleaned = unescape_css(selector)
    cleaned = _mask_function(cleaned, "not", False)
    if strip_has:
        cleaned = _mask_function(cleaned, "has", False)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    return {match.group(1) for match in CLASS_TOKEN.finditer(cleaned)}


def class_attribute_selectors(selector: str) -> list[tuple[str, str, bool]]:
    cleaned = unescape_css(selector)
    result: list[tuple[str, str, bool]] = []
    for match in CLASS_ATTR.finditer(cleaned):
        value = next(group for group in match.groups()[1:4] if group is not None)
        flag_group = match.group(5)
        result.append((
            match.group(1),
            value.strip(),
            (flag_group or "").lower() == "i",
        ))
    return result


def _attribute_matches(
    operator: str,
    value: str,
    token: str,
    case_insensitive: bool = False,
) -> bool:
    if not value:
        return False
    if case_insensitive:
        value = value.lower()
        token = token.lower()
    if operator in {"=", "~="}:
        if operator == "=":
            return token == value
        return token in value.split()
    if operator == "^=":
        return token.startswith(value)
    if operator == "$=":
        return token.endswith(value)
    if operator == "*=":
        return value in token
    if operator == "|=":
        return token == value or token.startswith(value + "-")
    return False


def selector_mentions_class(selector: str, token: str, *, include_functional: bool = True) -> bool:
    cleaned = unescape_css(selector)
    if token in class_tokens(cleaned, strip_has=not include_functional):
        return True
    return any(_attribute_matches(operator, value, token, insensitive)
               for operator, value, insensitive in class_attribute_selectors(cleaned))


def _last_compound(selector: str) -> str:
    depth = 0
    bracket = 0
    quote = ""
    escaped = False
    start = 0
    for index, char in enumerate(selector):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        elif depth == 0 and bracket == 0 and char in " \t\n\r>+~":
            start = index + 1
    return selector[start:].strip()


def selector_subject_has_class(selector: str, token: str) -> bool:
    cleaned = unescape_css(selector)
    cleaned = _strip_non_subject_functions(cleaned)
    subject = _last_compound(cleaned)
    if token in class_tokens(subject):
        return True
    return any(_attribute_matches(operator, value, token, insensitive)
               for operator, value, insensitive in class_attribute_selectors(subject))


def selector_subject(selector: str) -> str:
    cleaned = unescape_css(selector)
    cleaned = _strip_non_subject_functions(cleaned)
    return _last_compound(cleaned)


def legacy_declarations(
    css: str,
    selector_predicate,
    forbidden_roots: set[str] | tuple[str, ...],
    exclude: set[str] | tuple[str, ...] = (),
) -> list[tuple[CssRule, list[str]]]:
    matches: list[tuple[CssRule, list[str]]] = []
    for rule in parse_rules(css):
        if not selector_predicate(rule.selector):
            continue
        names = declaration_names(rule.body)
        forbidden = property_family_matches(names, forbidden_roots, exclude)
        if forbidden:
            matches.append((rule, forbidden))
    return matches
