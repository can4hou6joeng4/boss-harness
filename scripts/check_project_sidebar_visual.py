#!/usr/bin/env python3
"""核对项目侧栏壳层的 CPUI scoped 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from legacy_cascade import (  # noqa: E402
    class_tokens,
    parse_at_rules,
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    split_css_declarations,
    unescape_css,
)

SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/project-sidebar.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_project_sidebar_visual.py"
SCOPE = ".project-sidebar-surface"

FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
SCROLL_FOCUS_SELECTORS = (
    SCOPE + " .empty-folder-action:focus-visible",
    SCOPE + " .sidebar-section-heading h2:focus-visible",
    SCOPE + " .sidebar-archived-section h2:focus-visible",
)
SCROLL_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
# Focus rules outside `.sidebar-scroll` keep the positive CPUI offset; their
# geometry is locked exactly so hidden / inset regressions are rejected.
OUTSIDE_SCROLL_FOCUS_SELECTORS = (
    SCOPE + " .workspace-brand:focus-visible",
    SCOPE + " .sidebar-header-actions .titlebar-btn:focus-visible",
    SCOPE + " .sidebar-new-chat:focus-visible",
    SCOPE + " .sidebar-folder:focus-visible",
    SCOPE + " .sidebar-recents:focus-visible",
    SCOPE + " .sidebar-footer-link:focus-visible",
)
OUTSIDE_SCROLL_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": POSITIVE_OFFSET,
}
# Focus rules inside `.sidebar-scroll` whose elements keep enough padding /
# margin slack that the positive-offset ring is never clipped; their geometry
# is locked exactly so hidden / offset regressions are rejected.
SESSION_FOCUS_SELECTORS = (
    SCOPE + " .sidebar-session .session-select:focus-visible",
    SCOPE + " .sidebar-session > .session-overflow:focus-visible",
)
SESSION_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": POSITIVE_OFFSET,
}
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)
# Session row focus rules live in their own stylesheets and keep the positive
# offset safely (7px / 4px slack); the generic surface scan below must accept
# exactly these registered rules instead of rejecting their ring.
REGISTERED_SESSION_FOCUS_FILES = {
    "recent-sessions.css": SCOPE + " .sidebar-session .session-select:focus-visible",
    "session-overflow-cpui.css": SCOPE + " .sidebar-session > .session-overflow:focus-visible",
}
# The session-overflow selector appears twice (an `opacity: 1` reveal plus the
# ring rule); at most one occurrence may carry focus geometry, and it must
# match the registered declaration set exactly.
SESSION_FOCUS_GEOMETRY_ALLOWED = frozenset(("outline", "outline-offset"))
FORBIDDEN = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"(?:transition|animation)\s*:\s*none\b", re.I), "样式禁用了动效"),
    (re.compile(r"(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*?\b0(?:\.0+)?(?:s|ms)\b", re.I), "样式使用零时长动效"),
)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset((
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue "
    "blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue "
    "cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey "
    "darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon "
    "darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet "
    "deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen "
    "fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew "
    "hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon "
    "lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey "
    "lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey "
    "lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine "
    "mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen "
    "mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite "
    "navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple "
    "rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell "
    "sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan "
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen").split())
ALLOWED_MEDIA = frozenset(("@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)"))
GLOBAL_ELEMENT = re.compile(r"(?<![A-Za-z0-9_-])(?:html|body|head|script|style|iframe|object|embed)(?=$|[\s.:#\[{()])", re.I)
UNSAFE_PSEUDO_GLOBAL = re.compile(r":(?:is|where|has)\([^)]*\b(?:html|body|head|script|style|iframe|object|embed)\b", re.I)
ATTRIBUTE_SELECTOR = re.compile(r"\[\s*([A-Za-z_][A-Za-z0-9_-]*)\b[^]]*\]")
ALLOWED_ATTRIBUTES = frozenset(("aria-expanded",))
DECLARATION_CONTRACT = {
    (".project-sidebar-surface", ()): {
        "width": "var(--sidebar-width)",
        "flex": "0 0 var(--sidebar-width)",
        "min-height": "0",
        "display": "flex",
        "flex-direction": "column",
        "overflow": "visible",
        "background": "var(--cpui-background)",
        "border-right-color": "var(--cpui-border)",
        "padding-inline": "var(--cpui-space-2)",
        "transition": "width var(--cpui-motion-normal), border-color var(--cpui-motion-fast)",
    },
    (".project-sidebar-surface.is-collapsed", ()): {
        "display": "none",
    },
    (".project-sidebar-surface .project-sidebar-header", ()): {
        "display": "flex",
        "align-items": "center",
        "justify-content": "space-between",
        "min-height": "var(--cpui-control-height-lg)",
        "padding": "var(--cpui-space-3) var(--cpui-space-1) var(--cpui-space-2) var(--cpui-space-2)",
        "border-bottom": "1px solid color-mix(in srgb, var(--cpui-border) 72%, transparent)",
    },
    (".project-sidebar-surface .sidebar-scroll", ()): {
        "flex": "1",
        "min-height": "0",
        "overflow": "auto",
        "scrollbar-gutter": "stable",
        "margin-inline": "calc(-1 * var(--cpui-space-1))",
        "padding": "0 var(--cpui-space-1) var(--cpui-space-4)",
    },
    (".project-sidebar-surface", ("@media (max-width: 699px)",)): {
        "position": "absolute",
        "left": "var(--rail-width)",
        "top": "0",
        "bottom": "4px",
        "z-index": "50",
        "width": "min(248px, calc(100vw - var(--rail-width) - 4px))",
        "border-radius": "var(--radius-xl) 0 0 var(--radius-xl)",
        "box-shadow": "12px 0 28px color-mix(in srgb, var(--cpui-scrim) 20%, transparent)",
    },
}
LEGACY_DECLARATIONS = (
    ("replica.css", ".project-sidebar", "width"),
    ("replica.css", ".project-sidebar", "flex"),
    ("replica.css", ".project-sidebar", "min-height"),
    ("replica.css", ".project-sidebar", "display"),
    ("replica.css", ".project-sidebar", "flex-direction"),
    ("replica.css", ".project-sidebar", "overflow"),
    ("replica.css", ".project-sidebar.is-collapsed", "display"),
    ("replica.css", ".project-sidebar-header", "display"),
    ("replica.css", ".project-sidebar-header", "align-items"),
    ("replica.css", ".project-sidebar-header", "justify-content"),
    ("replica.css", ".sidebar-scroll", "flex"),
    ("replica.css", ".sidebar-scroll", "min-height"),
    ("replica.css", ".sidebar-scroll", "overflow"),
    ("replica.css", ".sidebar-scroll", "scrollbar-gutter"),
    ("replica.css", ".project-sidebar", "position"),
    ("replica.css", ".project-sidebar", "left"),
    ("replica.css", ".project-sidebar", "top"),
    ("replica.css", ".project-sidebar", "bottom"),
    ("replica.css", ".project-sidebar", "z-index"),
)
LEGACY_MOBILE_DECLARATIONS = (("replica.css", ".project-sidebar", "width"),)
CSS_BASELINE = """
.project-sidebar-surface { color: var(--cpui-foreground); transition: background var(--cpui-motion-fast); }
.project-sidebar-surface .sidebar-folder { color: var(--cpui-foreground); }
@media (prefers-reduced-motion: reduce) {
  .project-sidebar-surface { transition-duration: 0.01ms; }
}
"""
FORBIDDEN_RUNTIME = (
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b", re.I),
    re.compile(r"\b(?:window\s*\.\s*boss|window\s*\.\s*require|ipcRenderer|require|(?:ipc|rpc)\s*\.\s*(?:invoke|send|call))\b", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s*\.\s*cookie\b", re.I),
    re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback|requestAnimationFrame)\s*\(", re.I),
    re.compile(r"\bpostMessage\s*\(", re.I),
    re.compile(r"\b(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)\b", re.I),
    re.compile(r"\b(?:querySelector(?:All)?(?:\s*<[^>]+>)?|createElement)\s*\(", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
    re.compile(r"navigator\s*\.\s*clipboard|document\s*\.\s*getElementById\s*\(|\bDOMParser\s*\(", re.I),
    re.compile(r"(?:globalThis|window)\s*\[\s*['\"](?:setTimeout|setInterval|requestAnimationFrame|queueMicrotask|boss|require)['\"]\s*\]\s*\(", re.I),
)
ALLOWED_RUNTIME_COUNTS = (0, 0, 2, 3, 0, 0, 5, 0, 1, 0)


def _normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())


def _declaration_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip()
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        if not separator or not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs


def _forbidden_focus_names(body: str) -> list[str]:
    pairs = _declaration_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKENS))
    )


def _rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))


def _targets_sidebar_scroll_focus(rule) -> bool:
    """Return True when a rule lives inside the sidebar surface and carries a
    focus pseudo-class. Focusable rows, headings and actions inside
    `.sidebar-scroll` carry state classes and are also reachable through
    descendant selectors, so matching literal classes alone misses real
    overrides; every focus rule scoped to the surface is inspected, and the
    registered rules are validated by their exact declaration sets instead.
    """
    cleaned = unescape_css(_rule_scope_text(rule))
    return (
        selector_mentions_class(cleaned, "project-sidebar-surface", include_functional=True)
        and bool(re.search(r":focus(?:-visible)?(?:\b|[:\(])", cleaned))
    )


GLOBAL_SIDEBAR_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_SIDEBAR_ATTRIBUTES = frozenset((
    "aria-disabled", "class", "id", "role", "tabindex", "type",
))
_ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)


def _generic_sidebar_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_SIDEBAR_ANCESTOR_CLASSES:
        return False
    attributes = {match.group(1).lower() for match in _ATTRIBUTE_NAME.finditer(cleaned)}
    return attributes <= GLOBAL_SIDEBAR_ATTRIBUTES


def _selector_specificity(selector: str) -> tuple[int, int]:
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


def _can_override_sidebar_focus(selector: str) -> bool:
    ids, classes = _selector_specificity(selector)
    return ids > 0 or classes >= 4


def _generic_sidebar_override(rule) -> bool:
    scope_text = _rule_scope_text(rule)
    return _generic_sidebar_selector_may_match(scope_text) and _can_override_sidebar_focus(scope_text)


def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    documents = dict(style_documents)
    documents["project-sidebar.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]

    registered: dict[str, dict[str, str]] = {
        selector: SCROLL_FOCUS_DECLARATIONS for selector in SCROLL_FOCUS_SELECTORS
    }
    registered.update({
        selector: OUTSIDE_SCROLL_FOCUS_DECLARATIONS for selector in OUTSIDE_SCROLL_FOCUS_SELECTORS
    })
    registered.update({
        selector: SESSION_FOCUS_DECLARATIONS for selector in SESSION_FOCUS_SELECTORS
    })

    for selector in SCROLL_FOCUS_SELECTORS + OUTSIDE_SCROLL_FOCUS_SELECTORS:
        expected = registered[selector]
        matches = [
            rule for rule in rules
            if not rule.contexts and _normalized_selector(rule.selector) == selector
        ]
        if len(matches) != 1:
            problems.append(f"{selector} 必须且只能声明一次，实际 {len(matches)} 条")
        else:
            pairs = _declaration_pairs(matches[0].body)
            if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
                problems.append(f"{selector} 焦点声明集合失配")

    for rule in rules:
        if not rule.contexts:
            selector = _normalized_selector(rule.selector)
            if selector in registered:
                expected = registered[selector]
                pairs = _declaration_pairs(rule.body)
                if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
                    problems.append(f"project-sidebar.css: {_rule_scope_text(rule)} 焦点声明集合失配")
                continue
        if not _targets_sidebar_scroll_focus(rule):
            if not _generic_sidebar_override(rule):
                continue
        forbidden = _forbidden_focus_names(rule.body)
        if forbidden:
            problems.append(f"project-sidebar.css: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))

    for filename, css in documents.items():
        if filename == "project-sidebar.css":
            continue
        registered_session_focus = REGISTERED_SESSION_FOCUS_FILES.get(filename)
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        session_geometry_checked = False
        for rule in other_rules:
            if (
                registered_session_focus is not None
                and not rule.contexts
                and _normalized_selector(rule.selector) == registered_session_focus
            ):
                pairs = _declaration_pairs(rule.body)
                names = {name for name, _ in (pairs or ())}
                if names & SESSION_FOCUS_GEOMETRY_ALLOWED:
                    if session_geometry_checked:
                        problems.append(f"{filename}: {registered_session_focus} 焦点几何规则重复声明")
                    elif pairs is None or dict(pairs) != SESSION_FOCUS_DECLARATIONS or len(pairs) != len(SESSION_FOCUS_DECLARATIONS):
                        problems.append(f"{filename}: {_rule_scope_text(rule)} 焦点声明集合失配")
                    session_geometry_checked = True
                continue
            if not _targets_sidebar_scroll_focus(rule) and not _generic_sidebar_override(rule):
                continue
            forbidden = _forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(f"{filename}: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))
        if registered_session_focus is not None and not session_geometry_checked:
            problems.append(f"{filename}: 缺少 {registered_session_focus} 焦点几何规则")

    for filename, css in documents.items():
        try:
            at_rules = parse_at_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for at_rule in at_rules:
            if not at_rule.name.endswith("keyframes"):
                continue
            try:
                frames = parse_cascade_rules(at_rule.body)
            except ValueError as error:
                problems.append(f"{filename}: {error}")
                continue
            for frame in frames:
                forbidden = _forbidden_focus_names(frame.body)
                if forbidden:
                    problems.append(
                        f"{filename}: {at_rule.prelude} {frame.selector} 不得声明 " + "、".join(forbidden)
                    )

    problems.extend(
        protected_theme_token_problems(
            documents,
            token_filename="tokens.css",
            allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
        )
    )
    return problems


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}: {error}") from None


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    depth = 0
    buffer: list[str] = []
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
    selectors.append("".join(buffer).strip())
    return selectors


def selector_is_scoped(selector: str) -> bool:
    selector = selector.strip()
    if "*" in selector or GLOBAL_ELEMENT.search(selector) or not selector.startswith(SCOPE):
        return False
    if UNSAFE_PSEUDO_GLOBAL.search(selector):
        return False
    if not (len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#[]>+~"):
        return False
    return all(attribute in ALLOWED_ATTRIBUTES for attribute in ATTRIBUTE_SELECTOR.findall(selector))


def rules(css: str, media_depth: int = 0) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    index = 0
    buffer: list[str] = []
    while index < len(css):
        char = css[index]
        if char == "{":
            prelude = "".join(buffer).strip()
            buffer = []
            depth = 1
            end = index + 1
            while end < len(css) and depth:
                if css[end] == "{":
                    depth += 1
                elif css[end] == "}":
                    depth -= 1
                end += 1
            if depth:
                raise ValueError("样式花括号不匹配")
            body = css[index + 1:end - 1]
            if prelude.startswith("@"):
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"at-rule 不在白名单: {prelude}")
                if media_depth:
                    raise ValueError(f"不允许嵌套媒体查询: {prelude}")
                result.extend(rules(body, media_depth + 1))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"selector 未限定在 CPUI surface: {prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套 CSS: {prelude}")
                result.append((prelude, body))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return result


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def colors_found(parsed: list[tuple[str, str]]) -> bool:
    for _, body in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                return True
            if set(re.findall(r"[A-Za-z-]+", value.lower())) & NAMED_COLORS:
                return True
    return False


def rejection_reason(css: str) -> str | None:
    try:
        parsed = rules(strip_comments(css))
    except ValueError as error:
        return str(error)
    if any(pattern.search(css) for pattern, _ in FORBIDDEN):
        return "样式包含禁止内容"
    if colors_found(parsed):
        return "样式硬编码颜色"
    return None


def assert_rejected(baseline: str, mutation: str, label: str, expected: str) -> None:
    reason = rejection_reason(baseline + "\n" + mutation)
    if reason is None or expected not in reason:
        raise ValueError(f"行为变异未按预期拒绝：{label}（原因：{reason or '未拒绝'}）")


def assert_runtime_rejected(component: str, mutation: str, label: str, pattern_index: int) -> None:
    if pattern_index >= len(FORBIDDEN_RUNTIME):
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")
    pattern = FORBIDDEN_RUNTIME[pattern_index]
    current_count = len(pattern.findall(component))
    mutated_count = len(pattern.findall(component + mutation))
    if current_count != ALLOWED_RUNTIME_COUNTS[pattern_index] or mutated_count <= ALLOWED_RUNTIME_COUNTS[pattern_index]:
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")


def _rule_entries(css: str, contexts: tuple[str, ...] = ()) -> list[tuple[str, str, tuple[str, ...]]]:
    source = strip_comments(css)
    entries: list[tuple[str, str, tuple[str, ...]]] = []
    index = 0
    buffer: list[str] = []
    while index < len(source):
        char = source[index]
        if char != "{":
            if char == "}":
                raise ValueError("CSS 花括号不匹配")
            buffer.append(char)
            index += 1
            continue
        prelude = "".join(buffer).strip()
        buffer = []
        depth = 1
        end = index + 1
        while end < len(source) and depth:
            if source[end] == "{":
                depth += 1
            elif source[end] == "}":
                depth -= 1
            end += 1
        if depth:
            raise ValueError("CSS 花括号不匹配")
        body = source[index + 1:end - 1]
        if prelude.startswith("@"):
            entries.extend(_rule_entries(body, contexts + (prelude,)))
        else:
            entries.append((prelude, body, contexts))
        index = end
    if "".join(buffer).strip():
        raise ValueError("CSS 存在未闭合内容")
    return entries


def _rule_body(css: str, selector: str, media: str | None = None) -> str | None:
    normalize = lambda value: re.sub(r"\s+", " ", value.strip())
    contexts = (normalize(media),) if media is not None else ()
    matches = [body for prelude, body, rule_contexts in _rule_entries(css)
               if selector in split_selectors(prelude) and tuple(normalize(context) for context in rule_contexts) == contexts]
    if not matches:
        return None
    return ";".join(matches)


def _declaration_map(body: str | None) -> dict[str, str]:
    result: dict[str, str] = {}
    if body is None:
        return result
    for item in body.split(";"):
        if ":" not in item:
            continue
        name, value = item.split(":", 1)
        normalized_name = name.strip().lower()
        if normalized_name in result:
            raise ValueError(f"CSS 声明重复：{normalized_name}")
        result[normalized_name] = " ".join(value.strip().split())
    return result


def _declaration_contract_problems(style: str) -> list[str]:
    problems: list[str] = []
    for (selector, contexts), expected in DECLARATION_CONTRACT.items():
        media = contexts[0] if contexts else None
        actual = _declaration_map(_rule_body(style, selector, media))
        if actual != expected:
            problems.append(f"{selector} {contexts} 声明快照不匹配：期望 {expected!r}，实际 {actual!r}")
    return problems


def _legacy_declaration_problems(replica: str) -> list[str]:
    problems: list[str] = []
    for filename, selector, name in LEGACY_DECLARATIONS:
        media = "@media (max-width: 699px)" if name in {"position", "left", "top", "bottom", "z-index"} else None
        contexts = (re.sub(r"\s+", " ", media.strip()),) if media else ()
        matching_bodies = [body for prelude, body, rule_contexts in _rule_entries(replica)
                           if selector in split_selectors(prelude)
                           and tuple(re.sub(r"\s+", " ", context.strip()) for context in rule_contexts) == contexts]
        if any(name in _declaration_map(body) for body in matching_bodies):
            problems.append(f"{filename} {selector} 旧声明回流：{name}")
    mobile_context = ("@media (max-width: 699px)",)
    for filename, selector, name in LEGACY_MOBILE_DECLARATIONS:
        matching_bodies = [body for prelude, body, rule_contexts in _rule_entries(replica)
                           if selector in split_selectors(prelude)
                           and tuple(re.sub(r"\s+", " ", context.strip()) for context in rule_contexts) == mobile_context]
        if any(name in _declaration_map(body) for body in matching_bodies):
            problems.append(f"{filename} {selector} 旧窄窗声明回流：{name}")
    return problems


def _append_legacy_declaration(replica: str, selector: str, name: str, value: str) -> str:
    media = "@media (max-width: 699px)" if name in {"position", "left", "top", "bottom", "z-index", "width"} else None
    rule = f"{selector} {{ {name}: {value}; }}"
    if media:
        return replica + f"\n{media} {{ {rule} }}\n"
    return replica + f"\n{rule}\n"


def _mutate_scoped_declaration(style: str, selector: str, contexts: tuple[str, ...], name: str, value: str | None) -> str:
    media = contexts[0] if contexts else None
    body = _rule_body(style, selector, media)
    if body is None:
        raise ValueError(f"无法定位 scoped 规则：{selector} {contexts}")
    declaration_pattern = re.compile(rf"(?m)(^|;)\s*{re.escape(name)}\s*:\s*[^;]+", re.I)
    if not declaration_pattern.search(body):
        raise ValueError(f"无法定位 scoped 声明：{selector} {name}")
    replacement = "" if value is None else rf"\1{name}: {value}"
    changed_body, count = declaration_pattern.subn(replacement, body, count=1)
    if count != 1:
        raise ValueError(f"scoped 声明 mutation 未唯一定位：{selector} {name}")
    source = style
    if media is not None:
        media_match = re.search(rf"(?s){re.escape(media)}\s*\{{(.*?)\n\}}", source)
        if media_match is None:
            raise ValueError(f"无法定位媒体条件：{media}")
        inner = media_match.group(1)
        old_rule = re.compile(rf"(?m)(^\s*{re.escape(selector)}\s*\{{)([^{{}}]*)(\}})")
        mutated_inner, nested_count = old_rule.subn(rf"\1{changed_body}\3", inner, count=1)
        if nested_count != 1:
            raise ValueError(f"媒体 scoped 规则未唯一定位：{selector}")
        return source[:media_match.start(1)] + mutated_inner + source[media_match.end(1):]
    rule = re.compile(rf"(?m)(^\s*{re.escape(selector)}\s*\{{)([^{{}}]*)(\}})")
    mutated, count = rule.subn(rf"\1{changed_body}\3", source, count=1)
    if count != 1:
        raise ValueError(f"scoped 规则未唯一定位：{selector}")
    return mutated


def main() -> int:
    try:
        sidebar = read(SIDEBAR)
        main_source = read(MAIN)
        style = read(STYLE)
        cleaned = strip_comments(style)
        parsed = rules(cleaned)
        structures = 0
        structures += expect(sidebar.count("project-sidebar project-sidebar-surface") == 1, "侧栏壳层标记必须唯一")
        structures += expect('aria-label="项目与聊天"' in sidebar and 'aria-hidden={!props.isOpen}' in sidebar, "侧栏 ARIA 契约缺失")
        structures += expect(all(fragment in sidebar for fragment in ("workspace-brand", "sidebar-header-actions", "sidebar-new-chat", "sidebar-scroll", "sidebar-section-heading", "sidebar-project-row", "sidebar-recents", "sidebar-footer-link", "sidebar-feedback")), "侧栏壳层结构缺失")
        structures += expect(all(fragment in sidebar for fragment in ("mainHeading", "archivedHeading", "markSessionFocus", "markArchiveFocus", "sidebarSessionFocusTarget", "sidebarArchiveFocusTarget")), "侧栏焦点契约缺失")
        structures += expect('import "./styles/project-sidebar.css";' in main_source and main_source.count('import "./styles/project-sidebar.css";') == 1, "侧栏样式导入必须唯一")
        structures += expect(len(parsed) >= 25, "侧栏视觉规则不足")
        structures += expect(all(token in cleaned for token in ("--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-motion-normal")), "CPUI 令牌不完整")
        structures += expect(":focus-visible" in cleaned and "@media (max-width: 699px)" in cleaned and "@media (prefers-reduced-motion: reduce)" in cleaned and "transition-duration: 0.01ms" in cleaned, "焦点、窄窗或减少动效契约缺失")
        structures += expect(not _declaration_contract_problems(cleaned), "侧栏 scoped 声明快照发生漂移")
        replica_css = read(ROOT / "apps/desktop/src/renderer/src/styles/replica.css")
        structures += expect(not _legacy_declaration_problems(replica_css), "侧栏 legacy 声明回流")
        style_documents = {
            path.name: read(path)
            for path in sorted(STYLES_DIR.glob("*.css"))
        }
        focus_problems = focus_errors(cleaned, style_documents)
        structures += expect(not focus_problems, "侧栏滚动焦点环边界失败：" + "、".join(focus_problems))
        behaviors = 0
        behaviors += expect(rejection_reason(CSS_BASELINE) is None, "合法 CSS 基线不得先触发拒绝原因")
        behaviors += expect(not any(pattern.search(cleaned) for pattern, _ in FORBIDDEN), "样式包含禁止内容")
        behaviors += expect(not colors_found(parsed), "样式硬编码颜色")
        behaviors += expect(not any(legacy in cleaned for legacy in ("--text-", "--accent-", "--border-", "--panel-", "--btn-", "#0003")), "样式残留旧令牌或硬编码阴影")
        behaviors += expect(all(selector.startswith(SCOPE) for selector, _ in parsed), "样式存在越界选择器")
        component_marker = "export function ProjectSidebar(props: Props) {"
        behaviors += expect(
            sidebar.count(component_marker) == 1,
            "ProjectSidebar runtime mutation 组件定位标记必须唯一",
        )
        component_start = sidebar.find(component_marker)
        sidebar_component = sidebar[component_start:]
        runtime_counts = tuple(len(pattern.findall(sidebar_component)) for pattern in FORBIDDEN_RUNTIME)
        behaviors += expect(runtime_counts == ALLOWED_RUNTIME_COUNTS, "组件存在未登记 runtime 能力：" + str(runtime_counts))
        runtime_mutations = (
            ("fetch(\"x\")", "fetch", 0),
            ("window.boss.request(\"x\")", "bridge", 1),
            ("window.require(\"fs\")", "window.require", 1),
            ("new XMLHttpRequest()", "XMLHttpRequest", 0),
            ("new WebSocket(\"wss://example.test\")", "WebSocket", 0),
            ("new EventSource(\"https://example.test/events\")", "EventSource", 0),
            ("setTimeout(() => {}, 1)", "timer", 3),
            ("requestAnimationFrame(() => {})", "animation frame", 3),
            ("document.cookie", "cookie", 2),
            ("postMessage(\"x\")", "postMessage", 4),
            ("document.querySelector<HTMLElement>(\"x\")", "generic DOM query", 6),
            ("element.innerHTML = value", "HTML injection", 5),
            ("new Function(\"return 1\")", "dynamic Function", 7),
            ("import(\"x\")", "dynamic import", 7),
            ("eval(\"x\")", "dynamic code", 7),
            ("navigator.clipboard.writeText(\"x\")", "clipboard", 8),
            ("document.getElementById(\"x\")", "DOM id query", 8),
            ("globalThis[\"setTimeout\"](() => {}, 1)", "bracket timer", 9),
            ("window[\"boss\"](\"x\")", "bracket bridge", 9),
            ("window[\"require\"](\"fs\")", "bracket require", 9),
            ("new DOMParser()", "DOM parser", 8),
            ("globalThis[\"queueMicrotask\"](() => {})", "bracket microtask", 9),
        )
        for mutation, label, pattern_index in runtime_mutations:
            assert_runtime_rejected(sidebar_component, mutation, label, pattern_index)
            behaviors += 1
        css_mutations = (
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号越界 selector", "selector 未限定"),
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "类名前缀越界 selector", "selector 未限定"),
            ("@media (max-width: 699px) { body { color: var(--cpui-muted); } }", "媒体内越界 selector", "selector 未限定"),
            (".project-sidebar-surface :is(body) { color: var(--cpui-muted); }", "is 全局元素", "selector 未限定"),
            (".project-sidebar-surface :where(script) { color: var(--cpui-muted); }", "where 全局元素", "selector 未限定"),
            (".project-sidebar-surface :has(body) { color: var(--cpui-muted); }", "has 全局元素", "selector 未限定"),
            (".project-sidebar-surface [data-x] { color: var(--cpui-muted); }", "未登记属性选择器", "selector 未限定"),
            ("@media (min-width: 1px) { .project-sidebar-surface { color: var(--cpui-muted); } }", "未允许的最小宽度媒体查询", "at-rule 不在白名单"),
            ("@media (orientation: portrait) { .project-sidebar-surface { color: var(--cpui-muted); } }", "未允许的方向媒体查询", "at-rule 不在白名单"),
            (f"@media (max-width: 699px) {{ @media (prefers-reduced-motion: reduce) {{ {SCOPE} {{ color: var(--cpui-muted); }} }} }}", "嵌套媒体查询", "不允许嵌套媒体查询"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "body 宽泛后代", "selector 未限定"),
            (f"{SCOPE} script {{ color: var(--cpui-muted); }}", "script 宽泛后代", "selector 未限定"),
            (f"{SCOPE} > body {{ color: var(--cpui-muted); }}", "body 直接后代", "selector 未限定"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代", "selector 未限定"),
            (f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "嵌套 CSS", "不允许嵌套 CSS"),
            (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "外部 URL", "样式包含禁止内容"),
            (f"{SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl 颜色", "样式硬编码颜色"),
            (f"{SCOPE} {{ color: blue; }}", "命名颜色", "样式硬编码颜色"),
            (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition: none; }}", "transition none", "样式包含禁止内容"),
            (f"{SCOPE} {{ animation: none; }}", "animation none", "样式包含禁止内容"),
            (f"{SCOPE} {{ animation: spin 0s linear; }}", "animation 0s", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition-duration: 0ms; }}", "transition 0ms", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition: opacity 0.0s ease; }}", "transition shorthand 0.0s", "样式包含禁止内容"),
        )
        for mutation, label, expected in css_mutations:
            assert_rejected(CSS_BASELINE, mutation, label, expected)
            behaviors += 1
        for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("#123456", "hex 颜色"), ("rebeccapurple", "命名颜色"), ("fuchsia", "扩展命名颜色")):
            assert_rejected(CSS_BASELINE, f"{SCOPE} {{ color: {value}; }}", label, "样式硬编码颜色")
            behaviors += 1
        for (selector, contexts), declarations in DECLARATION_CONTRACT.items():
            for name, value in declarations.items():
                deleted = _mutate_scoped_declaration(cleaned, selector, contexts, name, None)
                if deleted == cleaned or not _declaration_contract_problems(deleted):
                    raise ValueError(f"scoped 声明删除变异未被拒绝：{selector} {name}")
                behaviors += 1
                mutated_value = "0" if value != "0" else "1"
                changed = _mutate_scoped_declaration(cleaned, selector, contexts, name, mutated_value)
                if changed == cleaned or not _declaration_contract_problems(changed):
                    raise ValueError(f"scoped 声明改值变异未被拒绝：{selector} {name}")
                behaviors += 1
        for _, selector, name in LEGACY_DECLARATIONS:
            value = "0"
            mutated_replica = _append_legacy_declaration(replica_css, selector, name, value)
            if not _legacy_declaration_problems(mutated_replica):
                raise ValueError(f"legacy 声明回流变异未被拒绝：{selector} {name}")
            behaviors += 1
        for _, selector, name in LEGACY_MOBILE_DECLARATIONS:
            mutated_replica = _append_legacy_declaration(replica_css, selector, name, "235px")
            if not _legacy_declaration_problems(mutated_replica):
                raise ValueError(f"legacy 窄窗声明回流变异未被拒绝：{selector} {name}")
            behaviors += 1
        scroll_focus_selector = SCROLL_FOCUS_SELECTORS[0]
        scroll_focus_body = (
            "outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";"
        )
        focus_rejections = (
            (
                cleaned.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1),
                "滚动容器焦点不得回流正向偏移",
                "焦点声明集合失配",
            ),
            (
                cleaned + "\n" + scroll_focus_selector + " { outline: none; }",
                "滚动容器焦点规则不得重复回流",
                "必须且只能声明一次",
            ),
            (
                cleaned + "\n" + scroll_focus_selector + " { all: unset; }",
                "滚动容器焦点规则不得使用 all 重置",
                "必须且只能声明一次",
            ),
            (
                cleaned + "\n" + SCOPE + " { --cpui-focus-ring-width: 0px; }",
                "侧栏作用域不得重定义焦点令牌",
                "不得重定义 --cpui-focus-ring-width",
            ),
            (
                cleaned + "\n@scope (" + SCOPE + ") { .empty-folder-action:focus-visible { outline: none; } }",
                "侧栏 @scope 不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                cleaned + "\n" + SCOPE + " .empty-folder-action:foc\\75 s-visible { outline: none; }",
                "侧栏转义焦点选择器不得回流",
                "必须且只能声明一次",
            ),
            (
                cleaned + "\n" + SCOPE + SCOPE + " .empty-folder-action:focus-visible { outline: none; }",
                "侧栏高特异性基础规则不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                cleaned + "\n@keyframes hide-sidebar-focus { to { outline: none; } }",
                "侧栏关键帧不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                cleaned + "\n@property --cpui-focus-ring-width { syntax: \"<length>\"; inherits: false; initial-value: 0px; }",
                "侧栏样式不得注册焦点令牌",
                "不得注册焦点依赖令牌",
            ),
            (
                cleaned + "\n" + SCOPE + " .sidebar-section button:focus-visible { outline: none; }",
                "侧栏后代按钮焦点覆盖不得放行",
                "不得声明 outline",
            ),
            (
                cleaned + "\n" + SCOPE + " .is-collapsed h2:focus-visible { outline: none; }",
                "侧栏状态类焦点覆盖不得放行",
                "不得声明 outline",
            ),
            (
                cleaned + "\n" + SCOPE + " :is(button, h2):focus-visible { outline: none; }",
                "侧栏通用焦点规则覆盖不得放行",
                "不得声明 outline",
            ),
        )
        for mutation, label, expected in focus_rejections:
            if mutation == cleaned:
                raise ValueError("侧栏焦点 mutation 未改变输入：" + label)
            documents = dict(style_documents)
            documents["project-sidebar.css"] = mutation
            errors = focus_errors(mutation, documents)
            if not any(expected in error for error in errors):
                raise ValueError(f"侧栏焦点变异未命中目标诊断：{label}；诊断={errors}")
            behaviors += 1

        cross_file_documents = dict(style_documents)
        cross_file_documents["app.css"] = (
            style_documents["app.css"]
            + "\n" + SCOPE + " .empty-folder-action:focus-visible { outline: none; }"
        )
        cross_file_errors = focus_errors(cleaned, cross_file_documents)
        if not any("不得声明 outline" in error for error in cross_file_errors):
            raise ValueError("其他样式表不得覆盖侧栏滚动焦点环")
        behaviors += 1

        generic_focus_mutations = (
            (
                "[class][class][class][class] button:focus-visible { outline: none; }",
                "通用 class 属性高特异性规则",
            ),
            (
                ".dark.dark.dark.dark button:focus-visible { outline: none; }",
                "重复全局祖先类高特异性规则",
            ),
            (
                "#root #root button:focus-visible { outline: none; }",
                "高特异性 ID 规则",
            ),
        )
        for mutation, label in generic_focus_mutations:
            documents = dict(style_documents)
            documents["app.css"] = style_documents["app.css"] + "\n" + mutation
            errors = focus_errors(cleaned, documents)
            if not any("不得声明 outline" in error for error in errors):
                raise ValueError(label + "不得覆盖侧栏滚动焦点环")
            behaviors += 1

        safe_focus_mutations = (
            (
                cleaned + "\n" + SCOPE + " .empty-folder-note { --template: \"a; outline: none\"; }",
                "侧栏字符串分号不应误判焦点覆盖",
            ),
            (
                cleaned + "\n" + SCOPE + " .empty-folder-note { --template: {foo; outline: none}; }",
                "侧栏自定义属性块值不应误判焦点覆盖",
            ),
            (
                cleaned + "\n.sidebar-scroll-extra { outline: none; }",
                "侧栏相似 class 不应误判焦点覆盖",
            ),
            (
                cleaned + "\n.unrelated-surface button:focus-visible { outline: none; }",
                "非侧栏作用域焦点规则不应误判",
            ),
        )
        for mutation, label in safe_focus_mutations:
            if mutation == cleaned:
                raise ValueError("侧栏焦点安全样本未改变输入：" + label)
            documents = dict(style_documents)
            documents["project-sidebar.css"] = mutation
            errors = focus_errors(mutation, documents)
            if errors:
                raise ValueError(label + "：" + "；".join(errors))
            behaviors += 1

        from doc_counts import require_documented_counts
        require_documented_counts(read(DOCS), str(DOCS), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"Project sidebar visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Project sidebar visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
