#!/usr/bin/env python3
"""核对 WorkspacePages 共享壳层的 CPUI 作用域与跨文件级联。"""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
RECENT_COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/RecentSessionRow.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-pages.css"
PRIMITIVE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-primitives.css"
PRIMITIVE_COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/WorkspacePrimitives.tsx"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
SCOPE = ".workspace-pages-surface"
PRIMITIVE_SCOPES = (".workspace-page-header-surface", ".workspace-empty-state-surface", ".recent-session-row-surface")
PAGE_CHROME_CONSUMERS = (
    ("apps/desktop/src/renderer/src/shell/WorkspacePages.tsx", ("page-search", "page-empty", "page-section-title", "page-empty-note", "page-empty-action")),
    ("apps/desktop/src/renderer/src/components/WorkspacePrimitives.tsx", ("page-heading", "workspace-page-header-surface")),
    ("apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx", ("page-search", "page-section-head", "page-section-title", "page-tool-empty", "page-empty-note")),
    ("apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx", ("page-section-head", "page-section-title", "page-tool-empty", "page-empty-note")),
)
LEGACY_PAGE_CHROME = (
    ".page-search", ".page-search input", ".page-search:focus-within",
    ".page-empty", ".page-empty h2", ".page-empty h2:focus-visible", ".page-empty p",
    ".page-section-title", ".page-section-title>span", ".page-section-head",
    ".page-tool-empty", ".page-empty-note", ".page-empty.recent-empty",
    ".page-section-head .page-section-title",
    ".page-empty-action", ".page-empty-action p", ".page-tool-empty .subtle-button",
)
LEGACY_PAGE_CHROME_PROPERTIES = frozenset((
    "display", "align-items", "justify-content", "gap", "margin", "margin-bottom",
    "padding", "min-height", "font-family", "font-size", "font-weight",
    "line-height", "letter-spacing", "color", "border", "border-color",
    "border-radius", "background", "outline", "outline-offset",
    "max-width", "text-align", "flex-direction", "width",
))
PAGE_CHROME_CLASS_NAMES = frozenset((
    "page-heading", "page-search", "page-empty", "page-section-title",
    "page-section-head", "page-tool-empty", "page-empty-note", "page-empty-action",
))

ALLOWED_MEDIA = frozenset(("@media (max-width: 699px)", "@media (max-width: 1399px)", "@media (max-width: 899px)", "@media (prefers-reduced-motion: reduce)"))
OLD_TOKENS = ("--text-", "--accent-", "--border-", "--panel-", "--btn-")
FORBIDDEN_STYLE = ((re.compile(r"@import\b|@font-face\b|\burl\s*\(", re.I), "外部资源"), (re.compile(r"!\s*important\b", re.I), "important"))
MOTION_PROPERTIES = frozenset(("transition", "transition-duration", "transition-delay", "animation", "animation-duration", "animation-delay"))
ZERO_TIME = re.compile(r"(?<![\w.])0+(?:\.0+)?(?:ms|s)?(?![\w.])", re.I)
FORBIDDEN_RUNTIME = (
    (re.compile(r"\bfetch\s*\(", re.I), "网络请求"),
    (re.compile(r"\b(?:ipcRenderer|ipc|rpc)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])\s*(?:invoke|send|call)\b", re.I), "IPC/RPC 调用"),
    (re.compile(r"\b(?:window|globalThis|self)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])\s*(?:fetch|boss|require|ipcRenderer)\b", re.I), "窗口或网络能力"),
    (re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\b(?:window|globalThis)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])(?:localStorage|sessionStorage|indexedDB)\b|\b(?:document|window|globalThis)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])\s*cookie\b", re.I), "持久化存储"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "定时器或调度器"),
    (re.compile(r"\bpostMessage\s*\(|\b(?:window|globalThis|self)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])\s*postMessage\b", re.I), "跨窗口消息"),
    (re.compile(r"\b(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)\b", re.I), "原始 HTML"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement|createTextNode)\s*\(|(?:\.|\?\.|(?:\?\.)?\[\s*['\"])(?:querySelector|querySelectorAll|createElement|createTextNode)\b", re.I), "动态 DOM"),
    (re.compile(r"\b(?:WebSocket|EventSource|XMLHttpRequest)\s*(?:\(|\b)", re.I), "网络长连接"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\b(?:globalThis|window)\s*(?:\.|\?\.|(?:\?\.)?\[\s*['\"])\s*(?:eval|Function)\b", re.I), "动态代码"),
    (re.compile(r"\bimport\s*\(", re.I), "动态模块加载"),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str, counts: list[int], behavior: bool = False) -> None:
    if not condition:
        raise ValueError(message)
    counts[1 if behavior else 0] += 1


def strip_comments(css: str) -> str:
    result: list[str] = []
    index = 0
    quote = ""
    escaped = False
    while index < len(css):
        char = css[index]
        following = css[index + 1] if index + 1 < len(css) else ""
        if quote:
            result.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            result.append(char)
            index += 1
        elif char == "/" and following == "*":
            end = css.find("*/", index + 2)
            if end < 0:
                raise ValueError("CSS 注释未闭合")
            result.append(" ")
            index = end + 2
        else:
            result.append(char)
            index += 1
    if quote:
        raise ValueError("CSS 字符串未闭合")
    return "".join(result)


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "]": "["}
    for char in prelude:
        if escaped:
            escaped = False
        elif quote:
            if char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in ("(", "["):
            stack.append(char)
        elif char in pairs:
            if not stack or stack.pop() != pairs[char]:
                raise ValueError("CSS selector 括号不匹配")
        if char == "," and not stack and not quote:
            selectors.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if stack or quote or escaped:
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


def find_opening(text: str, start: int, end: int) -> int:
    quote = ""
    escaped = False
    for index in range(start, end):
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
            return index
        elif char == "}":
            raise ValueError("CSS 花括号不匹配")
    return -1


def selector_error(selector: str, scopes: tuple[str, ...] = (SCOPE,)) -> str | None:
    if not selector:
        return "空 selector"
    if "*" in selector or "\\" in selector:
        return "selector 含有禁止的通配或转义"
    if not any(selector.startswith(scope) and (len(selector) == len(scope) or selector[len(scope)] in " .:#>[+~") for scope in scopes):
        return "selector 越界"
    return None


def parse_rules(css: str, enforce_scope: bool = True, scopes: tuple[str, ...] = (SCOPE,)) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = find_opening(cleaned, cursor, end)
            if opening < 0:
                if cleaned[cursor:end].strip():
                    raise ValueError("CSS 声明块缺少花括号")
                return
            prelude = cleaned[cursor:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if not enforce_scope:
                    if normalized.startswith("@media "):
                        walk(opening + 1, closing, contexts + (normalized,))
                    cursor = closing + 1
                    continue
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                if contexts:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                failures = [selector_error(selector, scopes) for selector in selectors] if enforce_scope else [None] * len(selectors)
                if not selectors or any(failures):
                    reason = next((failure for failure in failures if failure), "缺少 selector")
                    raise ValueError(f"{reason}：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套 CSS 规则：{prelude}")
                result.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def selectors(css: str) -> list[str]:
    result: list[str] = []
    for prelude, _, _ in parse_rules(css):
        result.extend(split_selectors(prelude))
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    chunks: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote = ""
    escaped = False
    for char in body:
        if escaped:
            escaped = False
        elif quote:
            if char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == ";" and depth == 0 and not quote:
            chunks.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
    chunks.append("".join(buffer))
    for chunk in chunks:
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def strip_functions(value: str) -> str:
    previous = None
    current = value
    while current != previous:
        previous = current
        current = re.sub(r"\([^()]*\)", " ", current)
    return current


def motion_errors(parsed: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    errors: list[str] = []
    for prelude, body, _ in parsed:
        for property_name, value in declarations(body):
            if property_name not in MOTION_PROPERTIES:
                continue
            if re.search(r"\bnone\b", value, re.I) or ZERO_TIME.search(strip_functions(value)):
                errors.append(f"{prelude} 使用无效的动效时长或 none")
    return errors


def style_errors(css: str, scopes: tuple[str, ...] = (SCOPE,)) -> list[str]:
    try:
        cleaned = strip_comments(css)
    except ValueError as error:
        return [str(error)]
    errors = [category for pattern, category in FORBIDDEN_STYLE if pattern.search(cleaned)]
    try:
        parsed = parse_rules(cleaned, scopes=scopes)
    except ValueError as error:
        errors.append(str(error))
        return errors
    if not parsed:
        errors.append("缺少样式规则")
    errors.extend(motion_errors(parsed))
    return errors


def runtime_diagnostics(source: str) -> list[str]:
    cleaned: list[str] = []
    index = 0
    quote = ""
    escaped = False
    while index < len(source):
        char = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""
        if quote:
            cleaned.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"', chr(96)):
            quote = char
            cleaned.append(char)
            index += 1
        elif char == "/" and following == "/":
            index += 2
            while index < len(source) and source[index] != "\n":
                index += 1
        elif char == "/" and following == "*":
            end = source.find("*/", index + 2)
            index = len(source) if end < 0 else end + 2
        else:
            cleaned.append(char)
            index += 1
    text = "".join(cleaned)
    return [category for pattern, category in FORBIDDEN_RUNTIME if pattern.search(text)]

def page_chrome_consumer_errors() -> list[str]:
    errors: list[str] = []
    for relative, classes in PAGE_CHROME_CONSUMERS:
        source = read(ROOT / relative)
        for class_name in classes:
            if not re.search(rf'className=\"[^\"]*\b{re.escape(class_name)}\b', source):
                errors.append(f"{relative} 缺少共享 page chrome 消费者：{class_name}")
    return errors

def legacy_page_chrome_snapshot(css: str) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    parsed = parse_rules(css, enforce_scope=False)
    allowed = {selector.replace(" ", "") for selector in LEGACY_PAGE_CHROME}
    return tuple(
        (prelude, body, contexts)
        for prelude, body, contexts in parsed
        if any(selector.replace(" ", "") in allowed for selector in split_selectors(prelude))
    )

def consume_css_escape(selector: str, index: int) -> tuple[str, int]:
    escape = chr(92)
    if index + 1 >= len(selector) or selector[index] != escape:
        raise ValueError("CSS escape 格式无效")
    cursor = index + 1
    if selector[cursor] in "\r\n\f":
        raise ValueError("CSS identifier 不允许换行 escape")
    if selector[cursor] not in "0123456789abcdefABCDEF":
        return selector[cursor], cursor + 1
    digits_start = cursor
    while cursor < len(selector) and cursor - digits_start < 6 and selector[cursor] in "0123456789abcdefABCDEF":
        cursor += 1
    codepoint = int(selector[digits_start:cursor], 16)
    decoded = chr(codepoint) if codepoint and codepoint <= 0x10FFFF and not 0xD800 <= codepoint <= 0xDFFF else chr(0xFFFD)
    if cursor < len(selector) and selector[cursor].isspace():
        cursor += 1
    return decoded, cursor

def managed_page_chrome_classes(selector: str) -> set[str]:
    classes: set[str] = set()
    index = 0
    quote = ""
    bracket_depth = 0
    escape = chr(92)
    while index < len(selector):
        char = selector[index]
        if quote:
            if char == escape:
                _, index = consume_css_escape(selector, index)
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", chr(34)):
            quote = char
            index += 1
            continue
        if char == "[":
            bracket_depth += 1
            index += 1
            continue
        if char == "]" and bracket_depth:
            bracket_depth -= 1
            index += 1
            continue
        if bracket_depth or char != ".":
            if char == escape:
                _, index = consume_css_escape(selector, index)
            else:
                index += 1
            continue
        cursor = index + 1
        decoded: list[str] = []
        while cursor < len(selector):
            current = selector[cursor]
            if current == escape:
                value, cursor = consume_css_escape(selector, cursor)
                decoded.append(value)
            elif current.isalnum() or current in ("-", "_") or ord(current) >= 0x80:
                decoded.append(current)
                cursor += 1
            else:
                break
        if decoded:
            class_name = "".join(decoded)
            if class_name in PAGE_CHROME_CLASS_NAMES:
                classes.add(class_name)
            index = cursor
        else:
            index += 1
    return classes

def legacy_page_chrome_errors(css: str) -> list[str]:
    errors: list[str] = []
    parsed = parse_rules(css, enforce_scope=False)
    allowed = {selector.replace(" ", "") for selector in LEGACY_PAGE_CHROME}
    for prelude, _, _ in parsed:
        selectors_in_rule = split_selectors(prelude)
        if any(
            managed_page_chrome_classes(selector) and selector.replace(" ", "") not in allowed
            for selector in selectors_in_rule
        ):
            errors.append(f"发现未登记共享 page chrome selector：{prelude}")
    return errors

def page_chrome_mutation_errors(css: str, baseline: tuple[tuple[str, str, tuple[str, ...]], ...]) -> list[str]:
    errors: list[str] = []
    try:
        parsed = parse_rules(css, enforce_scope=False)
    except ValueError as error:
        return [str(error)]
    errors.extend(legacy_page_chrome_errors(css))
    candidate = legacy_page_chrome_snapshot(css)
    if candidate != baseline:
        errors.append("legacy page chrome selector 或声明发生变化")
    return errors

def heading_contract_errors(css: str) -> list[str]:
    required = {
        ".workspace-page-header-surface.page-heading": {"display": "flex", "justify-content": "space-between", "align-items": "flex-end"},
        ".workspace-page-header-surface.page-heading h1": {"font-family": "var(--font-display)", "font-size": "24px", "font-weight": "500", "line-height": "1.6"},
        ".workspace-page-header-surface.page-heading p": {"font-size": "12px", "line-height": "1.6", "margin-top": "3px"},
    }
    actual: dict[str, dict[str, str]] = {}
    for selector, body, contexts in parse_rules(css, scopes=PRIMITIVE_SCOPES):
        if not contexts:
            actual.setdefault(selector, {}).update(dict(declarations(body)))
    return [f"标题区 scoped 声明缺失或漂移：{selector}" for selector, required_values in required.items() if any(actual.get(selector, {}).get(name) != value for name, value in required_values.items())]

def page_search_contract_errors(css: str) -> list[str]:
    required = {
        ".workspace-pages-surface .page-search": {
            "display": "flex",
            "align-items": "center",
            "gap": "var(--cpui-space-3)",
            "min-height": "var(--cpui-control-height-md)",
            "margin-bottom": "var(--cpui-space-5)",
            "padding": "var(--cpui-space-2) var(--cpui-space-3)",
            "border": "1px solid var(--cpui-border)",
            "border-radius": "var(--radius-lg)",
            "background": "color-mix(in srgb, var(--cpui-surface) 72%, transparent)",
            "color": "var(--cpui-muted)",
            "transition": "border-color var(--cpui-motion-fast), box-shadow var(--cpui-motion-fast), background-color var(--cpui-motion-fast)",
        },
        ".workspace-pages-surface .page-search input": {"width": "100%", "background": "transparent", "border": "0", "outline": "none", "color": "var(--cpui-foreground)", "font-size": "12px"},
        ".workspace-pages-surface .page-search:focus-within": {
            "border-color": "var(--cpui-ring)",
            "background": "var(--cpui-surface)",
            "box-shadow": "0 0 0 var(--cpui-space-1) color-mix(in srgb, var(--cpui-ring) 16%, transparent)",
        },
    }
    actual: dict[str, dict[str, str]] = {}
    for selector, body, contexts in parse_rules(css):
        if not contexts:
            actual.setdefault(selector, {}).update(dict(declarations(body)))
    return [f"搜索框 scoped 声明缺失或漂移：{selector}" for selector, values in required.items() if any(actual.get(selector, {}).get(name) != value for name, value in values.items())]

def page_section_contract_errors(css: str) -> list[str]:
    required = {
        ".workspace-pages-surface .page-section-title": {"font-size": "13px", "font-weight": "500", "margin-bottom": "var(--cpui-space-5)"},
        ".workspace-pages-surface .page-section-title > span": {"color": "var(--cpui-muted)", "font-size": "11px", "padding-left": "var(--cpui-space-1)"},
        ".workspace-pages-surface .page-section-head": {"display": "flex", "align-items": "center", "justify-content": "space-between", "gap": "var(--cpui-space-3)", "margin-bottom": "var(--cpui-space-5)"},
        ".workspace-pages-surface .page-section-head .page-section-title": {"margin-bottom": "0"},
        ".workspace-pages-surface .page-tool-empty": {"color": "var(--cpui-muted)", "font-size": "12px", "padding": "var(--cpui-space-6) 0", "line-height": "1.8"},
        ".workspace-pages-surface .page-empty-note": {"color": "var(--cpui-muted)", "font-size": "12px", "padding": "var(--cpui-space-6) 0", "line-height": "1.8"},
    }
    actual: dict[str, dict[str, str]] = {}
    for selector, body, contexts in parse_rules(css):
        if not contexts:
            actual.setdefault(selector, {}).update(dict(declarations(body)))
    return [f"页面区块 scoped 声明缺失或漂移：{selector}" for selector, values in required.items() if any(actual.get(selector, {}).get(name) != value for name, value in values.items())]

def page_empty_contract_errors(css: str) -> list[str]:
    required = {
        ".workspace-empty-state-surface.page-empty": {
            "min-height": "320px",
            "display": "flex",
            "flex-direction": "column",
            "gap": "var(--cpui-space-3)",
            "align-items": "center",
            "justify-content": "center",
            "text-align": "center",
            "color": "var(--cpui-muted-foreground)",
            "padding": "var(--cpui-space-6)",
            "border": "1px dashed var(--cpui-border)",
            "border-radius": "var(--radius-xl)",
            "background": "color-mix(in srgb, var(--cpui-surface) 42%, transparent)",
        },
        ".workspace-empty-state-surface.page-empty h2": {
            "font-family": "var(--font-display)",
            "font-size": "20px",
            "font-weight": "500",
            "color": "var(--cpui-foreground)",
        },
        ".workspace-empty-state-surface.page-empty h2:focus-visible": {
            "outline": "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)",
            "outline-offset": "var(--cpui-focus-ring-offset)",
        },
        ".workspace-empty-state-surface.page-empty p": {
            "color": "var(--cpui-muted-foreground)",
            "font-size": "12px",
            "line-height": "1.9",
            "max-width": "470px",
            "margin-bottom": "var(--cpui-space-2)",
        },
        ".workspace-empty-state-surface.page-empty-action": {
            "display": "flex",
            "flex-direction": "column",
            "align-items": "flex-start",
            "gap": "var(--cpui-space-3)",
        },
        ".workspace-empty-state-surface.page-empty-action p": {
            "margin": "0",
        },
    }
    actual: dict[str, dict[str, str]] = {}
    for selector, body, contexts in parse_rules(css, scopes=PRIMITIVE_SCOPES):
        if not contexts:
            actual.setdefault(selector, {}).update(dict(declarations(body)))
    return [f"空态 scoped 声明缺失或漂移：{selector}" for selector, values in required.items() if any(actual.get(selector, {}).get(name) != value for name, value in values.items())]


def expect_diagnostic(css: str, expected: str, label: str) -> None:
    diagnostics = style_errors(css)
    if not any(expected in diagnostic for diagnostic in diagnostics):
        raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={diagnostics}")


def main() -> int:
    workspace = read(COMPONENT)
    recent = read(RECENT_COMPONENT)
    style = read(STYLE)
    primitive_style = read(PRIMITIVE_STYLE)
    primitive_component = read(PRIMITIVE_COMPONENT)
    replica = read(REPLICA)
    counts = [0, 0]

    expect(workspace.count("workspace-pages-surface") == 3, "共享壳层 marker 必须只出现在三个页面根", counts)
    expect(workspace.count("className=\"workspace-page workspace-pages-surface recent-sessions-surface\"") == 1, "最近页 marker 契约缺失", counts)
    expect(workspace.count("className=\"workspace-page workspace-pages-surface\"") == 2, "资料库与技能页 marker 契约缺失", counts)
    expect(all(fragment in workspace for fragment in ("query", "libraryQuery", "recentsSearch", "librarySearch", "clearRecentsFilter", "clearLibraryFilter", "syncLibraryVisit", "withLibraryFile", "useClipboardCopy", "data-recents-empty", "data-library-empty", "file-detail-surface", "onInstructionsDirty", "onInstructionsSaving", "onRefreshSkills", "onRefreshTools")), "WorkspacePages 行为契约缺失", counts)
    consumer_errors = page_chrome_consumer_errors()
    expect(not consumer_errors, "共享 page chrome 消费者缺失：" + "；".join(consumer_errors), counts)
    parsed = parse_rules(style)
    primitive_parsed = parse_rules(primitive_style, scopes=PRIMITIVE_SCOPES)
    expect(len(parsed) >= 12 and len(primitive_parsed) >= 15, "共享壳层视觉规则不足", counts)
    expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)), counts, True)
    expect(not style_errors(primitive_style, scopes=PRIMITIVE_SCOPES), "基础组件样式安全边界失败：" + str(style_errors(primitive_style, scopes=PRIMITIVE_SCOPES)), counts, True)
    combined_style = style + "\n" + primitive_style
    expect(all(token in combined_style for token in ("--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-space-")), "CPUI 令牌不完整", counts)
    heading_errors = heading_contract_errors(primitive_style)
    expect(not heading_errors, "标题区 scoped 声明缺失或漂移：" + "；".join(heading_errors), counts)
    search_errors = page_search_contract_errors(style)
    expect(not search_errors, "搜索框 scoped 声明缺失或漂移：" + "；".join(search_errors), counts)
    section_errors = page_section_contract_errors(style)
    expect(not section_errors, "页面区块 scoped 声明缺失或漂移：" + "；".join(section_errors), counts)
    page_empty_errors = page_empty_contract_errors(primitive_style)
    expect(not page_empty_errors, "空态 scoped 声明缺失或漂移：" + "；".join(page_empty_errors), counts)
    expect(all(fragment in primitive_component for fragment in ("export function PageHeader(", "export function EmptyState(", 'className="page-heading workspace-page-header-surface"', "workspace-empty-state-surface", "ref={headingRef}", "data-recents-empty", "data-library-empty")), "工作区基础组件契约缺失", counts)
    expect(all(fragment in recent for fragment in ('className="recent-row recent-session-row-surface"', "formatRelativeTime(session.updatedAt, now)")), "最近会话行 CPUI 标记缺失", counts)
    expect(not runtime_diagnostics(primitive_component), "WorkspacePrimitives 引入危险运行时", counts, True)
    expect(not any(selector in replica for selector in (".page-heading {", ".page-heading h1 {", ".page-heading p {")), "replica.css 仍保留已迁移标题区规则", counts, True)
    expect(not any(selector in replica for selector in (".page-search {", ".page-search input {", ".page-search:focus-within {")), "replica.css 仍保留已迁移搜索框规则", counts, True)
    expect("@media (max-width: 699px)" in style and "@media (prefers-reduced-motion: reduce)" in style and "transition-duration: 0.01ms" in style, "窄窗或 reduced-motion 契约缺失", counts)
    expect("@media (max-width: 699px)" in primitive_style and "@media (prefers-reduced-motion: reduce)" in primitive_style and "transition-duration: 0.01ms" in primitive_style, "基础组件窄窗或 reduced-motion 契约缺失", counts)
    expect(".workspace-page" not in replica, "replica.css 仍残留壳层根规则", counts, True)
    expect(all(shared in replica for shared in (".page-empty.recent-empty", ".page-tool-empty .subtle-button")), "共享空态规则被误删", counts)
    expect(not any(token in combined_style for token in OLD_TOKENS), "新壳层样式残留旧主题变量", counts, True)
    expect(not re.search(r"#[0-9a-fA-F]{3,8}|\b(?:rgb|hsl)a?\s*\(", combined_style), "新壳层样式包含硬编码颜色", counts, True)
    expect(".workspace-pages-surface.workspace-page:focus-visible" not in style, "不得改变页面根焦点模型", counts, True)
    expect(not runtime_diagnostics(workspace), "WorkspacePages 引入危险运行时", counts, True)
    expect("<RecentSessionRow key={session.id}" in workspace, "最近会话组件接线缺失", counts)
    expect("className=\"recent-row\"" not in workspace, "WorkspacePages 不得保留 recent-row 行内样式标记", counts, True)
    expect("export function RecentSessionRow(" in recent and "formatRelativeTime(session.updatedAt, now)" in recent, "RecentSessionRow 展示契约缺失", counts)
    legacy_baseline = legacy_page_chrome_snapshot(replica)
    legacy_errors = legacy_page_chrome_errors(replica)
    expect(not legacy_errors, "replica.css 的共享 page chrome 兼容规则登记失败：" + "；".join(legacy_errors), counts, True)

    baseline = f"{SCOPE}.workspace-page {{ color: var(--cpui-foreground); transition: opacity var(--cpui-motion-fast); }}\n@media (prefers-reduced-motion: reduce) {{ {SCOPE}.workspace-page {{ transition-duration: 0.01ms; }} }}"
    expect(not style_errors(baseline), "mutation baseline 必须是合法样式", counts, True)
    for injected, category, label in (
        (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "selector 越界", "marker prefix evil"),
        (f"@media (max-width: 699px) {{ body {{ color: var(--cpui-muted); }} }}", "selector 越界", "media escape"),
        (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "selector 越界", "comma escape"),
        (f"@media (max-width: 699px) {{ @media (max-width: 899px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }} }}", "不允许嵌套媒体查询", "nested media"),
        ("@import url(https://example.test/a.css);", "外部资源", "import"),
        (f"@font-face {{ font-family: Evil; src: url(https://example.test/a.woff2); }}", "外部资源", "font-face"),
        (f"{SCOPE} {{ color: var(--cpui-muted) ! IMPORTANT; }}", "important", "important"),
        (f"{SCOPE} {{ background: URL(https://example.test/a.png); }}", "外部资源", "url"),
        (f"{SCOPE} {{ transition: opacity 0s ease; }}", "无效的动效时长", "transition 0s"),
        (f"{SCOPE} {{ animation: pulse 0ms linear; }}", "无效的动效时长", "animation 0ms"),
        (f"{SCOPE} {{ animation: none; }}", "无效的动效时长", "animation none"),
    ):
        expect_diagnostic(baseline + "\n" + injected, category, label)
        counts[1] += 1

    for mutation, category in (
        ("fetch(\"https://example.test\")", "网络请求"),
        ("globalThis['fetch'](\"https://example.test\")", "窗口或网络能力"),
        ("window['boss'].request(\"x\")", "窗口或网络能力"),
        ("window?.['boss'].request(\"x\")", "窗口或网络能力"),
        ("ipcRenderer['invoke'](\"x\")", "IPC/RPC 调用"),
        ("localStorage.setItem(\"x\", \"y\")", "持久化存储"),
        ("document['cookie'] = \"x=y\"", "持久化存储"),
        ("setTimeout(() => {}, 1)", "定时器或调度器"),
        ("window['postMessage'](\"x\")", "跨窗口消息"),
        ("window?.['postMessage'](\"x\")", "跨窗口消息"),
        ("element.innerHTML = value", "原始 HTML"),
        ("document['querySelector'](\"x\")", "动态 DOM"),
        ("document?.['querySelector'](\"x\")", "动态 DOM"),
        ("element.querySelector(\"x\")", "动态 DOM"),
        ("new WebSocket(\"wss://example.test\")", "网络长连接"),
        ("Function(\"return 1\")", "动态代码"),
        ("import(\"./module.js\")", "动态模块加载"),
    ):
        expect(category in runtime_diagnostics(workspace + "\n" + mutation), f"runtime mutation 未触发目标守卫：{category}", counts, True)

    for mutation, label in (
        (replica + "\n.page-heading { color: var(--text-main); }", "page heading color"),
        (replica + "\n.page-search input { padding: 2px; }", "page search input geometry"),
        (replica + "\n.page-empty h2:focus-visible { outline: 1px solid var(--accent-cyan); }", "empty heading focus"),
        (replica + "\n.page-section-head { display: flex; }", "section head geometry"),
        (replica + "\n.page-tool-empty .subtle-button { margin-top: 1px; }", "tool empty action"),
        (replica + "\n.other-page-heading { color: red; }", "similar class"),
    ):
        detected = bool(page_chrome_mutation_errors(mutation, legacy_baseline))
        if label == "similar class":
            expect(not detected, "相似 class 不应误报：" + label, counts, True)
        else:
            expect(detected, "legacy page chrome mutation 未触发守卫：" + label, counts, True)

    missing_heading_layout = primitive_style.replace("justify-content: space-between;", "justify-content: flex-start;", 1)
    expect(bool(heading_contract_errors(missing_heading_layout)), "heading layout mutation 未触发标题区契约守卫", counts, True)
    def remove_scoped_declaration(source: str, selector: str, property_name: str) -> str:
        pattern = re.compile(rf"({re.escape(selector)}\s*\{{)([^{{}}]*)(\}})")
        match = pattern.search(source)
        if not match:
            return source
        body = re.sub(rf"\s*{re.escape(property_name)}\s*:[^;]+;", "", match.group(2), count=1)
        return source[:match.start()] + match.group(1) + body + match.group(3) + source[match.end():]

    missing_search_layout = style.replace(".workspace-pages-surface .page-search {\n  display: flex;\n  align-items: center;", ".workspace-pages-surface .page-search {\n  display: flex;\n  align-items: flex-start;", 1)
    expect(bool(page_search_contract_errors(missing_search_layout)), "search layout mutation 未触发搜索框契约守卫", counts, True)

    for selector, property_name in (
        (".workspace-pages-surface .page-search", "min-height"),
        (".workspace-pages-surface .page-search", "padding"),
        (".workspace-pages-surface .page-search", "border-radius"),
        (".workspace-pages-surface .page-search", "background"),
        (".workspace-pages-surface .page-search", "transition"),
        (".workspace-pages-surface .page-search:focus-within", "box-shadow"),
    ):
        mutated = remove_scoped_declaration(style, selector, property_name)
        expect(bool(page_search_contract_errors(mutated)), f"search declaration mutation 未触发搜索框契约守卫：{selector} {property_name}", counts, True)

    for selector, property_name in (
        (".workspace-pages-surface .page-section-title", "font-size"),
        (".workspace-pages-surface .page-section-title > span", "padding-left"),
        (".workspace-pages-surface .page-section-head", "gap"),
        (".workspace-pages-surface .page-section-head .page-section-title", "margin-bottom"),
        (".workspace-pages-surface .page-tool-empty", "padding"),
        (".workspace-pages-surface .page-empty-note", "line-height"),
    ):
        mutated = remove_scoped_declaration(style, selector, property_name)
        expect(bool(page_section_contract_errors(mutated)), f"page section declaration mutation 未触发页面区块契约守卫：{selector} {property_name}", counts, True)

    for selector, property_name in (
        (".workspace-empty-state-surface.page-empty", "display"),
        (".workspace-empty-state-surface.page-empty", "gap"),
        (".workspace-empty-state-surface.page-empty h2", "font-size"),
        (".workspace-empty-state-surface.page-empty h2:focus-visible", "outline"),
        (".workspace-empty-state-surface.page-empty p", "line-height"),
        (".workspace-empty-state-surface.page-empty-action", "gap"),
        (".workspace-empty-state-surface.page-empty-action p", "margin"),
    ):
        mutated = remove_scoped_declaration(primitive_style, selector, property_name)
        expect(mutated != primitive_style and bool(page_empty_contract_errors(mutated)), f"page empty declaration mutation 未触发空态契约守卫：{selector} {property_name}", counts, True)

    escape = chr(92)
    for mutation, label in (
        (replica + "\n.page-" + escape + "68 eading { color: var(--text-main); }", "hex-escaped page heading"),
        (replica + "\n." + escape + "70 age-search input { padding: 2px; }", "hex-escaped page search"),
        (replica + "\n:is(.page-" + escape + "65 mpty) { color: var(--text-main); }", "hex-escaped nested page empty"),
    ):
        expect(bool(page_chrome_mutation_errors(mutation, legacy_baseline)), "escaped page chrome mutation 未触发守卫：" + label, counts, True)

    for mutation, label in (
        (replica + "\n.other-" + escape + "70 age-heading { color: red; }", "escaped similar class"),
        (replica + "\n.page-heading-extra { color: red; }", "longer similar class"),
        (replica + "\n." + escape + "2e page-heading { color: red; }", "escaped literal dot class"),
        (replica + "\n[class=" + chr(34) + ".page-heading" + chr(34) + "] { color: red; }", "attribute selector string"),
    ):
        expect(not page_chrome_mutation_errors(mutation, legacy_baseline), "相似或字符串 selector 不应误报：" + label, counts, True)

    print(f"Workspace shared shell visual: {counts[0]} structural checks, {counts[1]} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
