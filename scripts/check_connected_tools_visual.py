#!/usr/bin/env python3
"""核对已连接工具区的 CPUI 视觉作用域与交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"
STYLES = ROOT / "apps/desktop/src/renderer/src/styles/connected-tools.css"
SCOPE = ".connected-tools-surface"

COMPONENT_FRAGMENTS = (
    'import "../styles/connected-tools.css";',
    'className="connected-tools-surface" aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section',
    'data-connected-tools-section',
    'data-tool-catalog-refresh',
    'aria-label="重新读取工具清单"',
    'data-tool-catalog-state={state}',
    'const loading = state === "loading";',
    'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));',
    'const triggerRefresh = () => {',
    'if (loading || toolFocus.current !== null) return;',
    'toolFocus.current = "wait";',
    'aria-busy={loading || undefined}',
    'disabled={loading}',
    '{loading ? "正在读取…" : "重新读取"}',
    'role="status" aria-live="polite" aria-atomic="true"',
    'role="alert" aria-live="assertive" aria-atomic="true"',
    'const politeText = loading',
    '? unavailableText',
    '内核当前没有声明可用工具。',
    '这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。',
    'tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"',
    'tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"',
    'role="list" aria-label="已连接工具"',
    'role="listitem"',
    'className="connected-tools-list"',
    'className="connected-tools-card"',
    'className="connected-tools-name"',
    'className="connected-tools-description"',
)
STYLE_FRAGMENTS = (
    SCOPE,
    "var(--cpui-surface)",
    "var(--cpui-border)",
    "var(--cpui-foreground)",
    "var(--cpui-muted)",
    "var(--cpui-focus-ring-color)",
    "var(--cpui-control-height-sm)",
    "var(--cpui-motion-fast)",
    ".connected-tools-title:focus-visible",
    ".connected-tools-refresh:focus-visible",
    ".connected-tools-refresh:disabled",
    "cursor: wait;",
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
    "transition-duration: 0.01ms",
    "overflow-wrap: anywhere",
)
FORBIDDEN_PATTERNS = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
)
FORBIDDEN_RUNTIME = (
    (re.compile(r"\bwindow\s*\.\s*(?:boss|require)\b"), "窗口全局能力"),
    (re.compile(r"\bipcRenderer\b|\b(?:ipc|rpc)\s*\.\s*(?:invoke|send|call)\s*\("), "IPC/RPC 调用"),
    (re.compile(r"\bfetch\s*\("), "网络请求"),
    (re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s*\.\s*cookie\b"), "持久化存储"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\("), "定时器或调度器"),
    (re.compile(r"\bpostMessage\s*\("), "跨窗口消息"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement|createTextNode|insertAdjacentHTML)\s*\("), "动态 DOM"),
    (re.compile(r"\b(?:innerHTML|outerHTML|dangerouslySetInnerHTML)\b"), "原始 HTML"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\("), "长连接"),
    (re.compile(r"\b(?:eval|Function)\s*\("), "动态代码"),
    (re.compile(r"\bimport\s*\("), "动态模块加载"),
)
COLOR_FUNCTIONS = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk
crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki
darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue
dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite
gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen
lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen
magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow
yellowgreen
""".split())


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def _without_ts_comments(source: str) -> str:
    result: list[str] = []
    index = 0
    quote = ""
    while index < len(source):
        char = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""
        if quote:
            result.append(char)
            if char == "\\" and index + 1 < len(source):
                result.append(following)
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("\'", "\"", "`"):
            quote = char
            result.append(char)
            index += 1
            continue
        if char == "/" and following == "/":
            index += 2
            while index < len(source) and source[index] != "\n":
                index += 1
            continue
        if char == "/" and following == "*":
            index += 2
            while index + 1 < len(source) and source[index:index + 2] != "*/":
                index += 1
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    depth = 0
    buffer: list[str] = []
    quote = ""
    escaped = False
    for char in prelude:
        if quote:
            buffer.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in ("'", '"'):
            quote = char
            buffer.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors

_ALLOWED_SELECTORS = frozenset((
    ".connected-tools-surface",
    ".connected-tools-surface .connected-tools-heading",
    ".connected-tools-surface .connected-tools-title",
    ".connected-tools-surface .connected-tools-title:focus-visible",
    ".connected-tools-surface .connected-tools-refresh",
    ".connected-tools-surface .connected-tools-refresh:focus-visible",
    ".connected-tools-surface .connected-tools-refresh:disabled",
    ".connected-tools-surface .connected-tools-state",
    ".connected-tools-surface .connected-tools-status .connected-tools-state:empty",
    ".connected-tools-surface .connected-tools-state-error",
    ".connected-tools-surface .connected-tools-list",
    ".connected-tools-surface .connected-tools-card",
    ".connected-tools-surface .connected-tools-card-heading",
    ".connected-tools-surface .connected-tools-name",
    ".connected-tools-surface .connected-tools-badge",
    ".connected-tools-surface .connected-tools-permission",
    ".connected-tools-surface .connected-tools-permission.is-read-only",
    ".connected-tools-surface .connected-tools-permission.requires-approval",
    ".connected-tools-surface .connected-tools-permission.is-writable",
    ".connected-tools-surface .connected-tools-description",
    ".connected-tools-surface .connected-tools-execution",
    ".workspace-pages-surface .connected-tools-surface .connected-tools-title",
    ".workspace-pages-surface .connected-tools-surface .connected-tools-title:focus-visible",
))
_ALLOWED_MEDIA = frozenset((
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
))
_REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
_MOTION_PROPERTY = re.compile(r"^(?:transition|animation)(?:-[a-z-]+)?$", re.I)
_ZERO_DURATION = re.compile(r"(?<![.\d])0+(?:\.0+)?(?:s|ms)?(?![.\w])", re.I)
DECLARATION_CONTRACT: dict[tuple[str, tuple[str, ...]], tuple[tuple[str, str], ...]] = {
    (".connected-tools-surface", ()): (("min-width", "0"),),
    (".connected-tools-surface .connected-tools-heading", ()): (
        ("display", "flex"), ("align-items", "center"),
        ("justify-content", "space-between"), ("gap", "var(--cpui-space-3)"),
        ("margin-bottom", "var(--cpui-space-4)"),
    ),
    (".workspace-pages-surface .connected-tools-surface .connected-tools-title", ()): (
        ("min-width", "0"), ("margin-bottom", "0"),
    ),
    (".workspace-pages-surface .connected-tools-surface .connected-tools-title:focus-visible", ()): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"), ("border-radius", "var(--radius-sm)"),
    ),
    (".connected-tools-surface .connected-tools-refresh", ()): (
        ("flex", "0 0 auto"), ("min-height", "var(--cpui-control-height-sm)"),
        ("transition", "background-color var(--cpui-motion-fast), border-color var(--cpui-motion-fast), color var(--cpui-motion-fast)"),
    ),
    (".connected-tools-surface .connected-tools-refresh:focus-visible", ()): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    (".connected-tools-surface .connected-tools-refresh:disabled", ()): (
        ("opacity", "0.45"), ("cursor", "wait"),
    ),
    (".connected-tools-surface .connected-tools-state", ()): (
        ("display", "block"), ("margin", "0 0 var(--cpui-space-1)"),
        ("padding", "var(--cpui-space-5) 0"), ("color", "var(--cpui-muted)"),
        ("font-size", "12px"), ("line-height", "1.7"), ("overflow-wrap", "anywhere"),
    ),
    (".connected-tools-surface .connected-tools-status .connected-tools-state:empty", ()): (("display", "none"),),
    (".connected-tools-surface .connected-tools-state-error", ()): (("color", "var(--cpui-danger)"),),
    (".connected-tools-surface .connected-tools-list", ()): (
        ("display", "grid"), ("grid-template-columns", "repeat(auto-fit, minmax(min(100%, 280px), 1fr))"),
        ("gap", "var(--cpui-space-2)"),
    ),
    (".connected-tools-surface .connected-tools-card", ()): (
        ("min-width", "0"), ("padding", "var(--cpui-space-3)"),
        ("border", "1px solid var(--cpui-border)"), ("border-radius", "var(--radius-xl)"),
        ("background", "var(--cpui-surface)"),
    ),
    (".connected-tools-surface .connected-tools-card-heading", ()): (
        ("display", "flex"), ("align-items", "flex-start"),
        ("justify-content", "space-between"), ("gap", "var(--cpui-space-2)"),
    ),
    (".connected-tools-surface .connected-tools-name", ()): (
        ("min-width", "0"), ("color", "var(--cpui-foreground)"),
        ("font", "12px var(--font-mono)"), ("overflow-wrap", "anywhere"),
    ),
    (".connected-tools-surface .connected-tools-badge", ()): (
        ("display", "inline-flex"), ("align-items", "center"), ("min-height", "22px"),
        ("padding", "var(--cpui-space-1) var(--cpui-space-2)"),
        ("border", "1px solid var(--cpui-border)"), ("border-radius", "var(--radius-full)"),
        ("color", "var(--cpui-muted)"), ("font-size", "11px"), ("line-height", "1.4"),
    ),
    (".connected-tools-surface .connected-tools-permission", ()): (("flex", "0 0 auto"),),
    (".connected-tools-surface .connected-tools-permission.is-read-only", ()): (
        ("border-color", "color-mix(in srgb, var(--cpui-success) 38%, var(--cpui-border))"), ("color", "var(--cpui-success)"),
    ),
    (".connected-tools-surface .connected-tools-permission.requires-approval", ()): (
        ("border-color", "color-mix(in srgb, var(--cpui-warning) 38%, var(--cpui-border))"), ("color", "var(--cpui-warning)"),
    ),
    (".connected-tools-surface .connected-tools-permission.is-writable", ()): (
        ("border-color", "color-mix(in srgb, var(--cpui-warning) 38%, var(--cpui-border))"), ("color", "var(--cpui-warning)"),
    ),
    (".connected-tools-surface .connected-tools-description", ()): (
        ("margin", "var(--cpui-space-2) 0 0"), ("color", "var(--cpui-muted)"),
        ("font-size", "11px"), ("line-height", "1.65"), ("overflow-wrap", "anywhere"),
    ),
    (".connected-tools-surface .connected-tools-execution", ()): (
        ("display", "flex"), ("gap", "var(--cpui-space-1)"), ("margin-top", "var(--cpui-space-2)"),
    ),
    (".connected-tools-surface .connected-tools-heading", ("@media (max-width: 699px)",)): (("align-items", "flex-start"),),
    (".connected-tools-surface .connected-tools-refresh", ("@media (max-width: 699px)",)): (("white-space", "nowrap"),),
    (".connected-tools-surface .connected-tools-refresh", (_REDUCED_MEDIA,)): (("transition-duration", "0.01ms"),),
}


def _normalize_media(prelude: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\s*:\s*", ": ", prelude.strip())).strip()


def _rules(
    css: str, scope: str, contexts: tuple[str, ...] = ()
) -> list[tuple[str, str, tuple[str, ...]]]:
    """Parse every style rule, preserving its enclosing @media context."""
    rules: list[tuple[str, str, tuple[str, ...]]] = []
    index = 0
    buffer: list[str] = []
    while index < len(css):
        char = css[index]
        if char == "{":
            prelude = "".join(buffer).strip()
            buffer = []
            depth = 1
            end = index + 1
            quote = ""
            escaped = False
            while end < len(css) and depth:
                current = css[end]
                if quote:
                    if escaped:
                        escaped = False
                    elif current == "\\":
                        escaped = True
                    elif current == quote:
                        quote = ""
                elif current in ("'", '"'):
                    quote = current
                elif current == "{":
                    depth += 1
                elif current == "}":
                    depth -= 1
                end += 1
            if depth:
                raise ValueError("样式花括号不匹配")
            body = css[index + 1:end - 1]
            if prelude.startswith("@"):
                normalized = _normalize_media(prelude)
                if normalized not in _ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                if contexts:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                rules.extend(_rules(body, scope, contexts + (normalized,)))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(not selector or selector not in _ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body, contexts))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return rules


def _declaration_colors(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    found: list[str] = []
    for prelude, body, _ in rules:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value):
                found.append(f"{prelude} 使用了硬编码颜色")
                break
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS:
                found.append(f"{prelude} 使用了硬编码颜色")
                break
    return found


def _forbidden_problems(text: str) -> list[str]:
    return [message for pattern, message in FORBIDDEN_PATTERNS if pattern.search(text)]


def _runtime_problems(text: str) -> list[str]:
    return [message for pattern, message in FORBIDDEN_RUNTIME if pattern.search(text)]


def _motion_declarations(body: str) -> list[tuple[str, str]]:
    declarations: list[tuple[str, str]] = []
    for raw in body.split(";"):
        if ":" not in raw:
            continue
        prop, value = raw.split(":", 1)
        prop = prop.strip().lower()
        if _MOTION_PROPERTY.match(prop):
            declarations.append((prop, re.sub(r"\s+", " ", value.strip())))
    return declarations


def _strip_functions(value: str) -> str:
    previous = None
    current = value
    while previous != current:
        previous = current
        current = re.sub(r"\([^()]*\)", " ", current)
    return current


def _invalid_motion_value(value: str) -> bool:
    if re.search(r"\bnone\b", value, re.I):
        return True
    return bool(_ZERO_DURATION.search(_strip_functions(value)))


def _motion_problems(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    problems: list[str] = []
    reduced_transition_cover: dict[str, int] = {}
    reduced_animation_cover: dict[str, int] = {}
    base_transition_last: dict[str, int] = {}
    base_animation_last: dict[str, int] = {}
    has_reduced_rule = False
    for index, (prelude, body, contexts) in enumerate(rules):
        reduced = _REDUCED_MEDIA in contexts
        declarations = _motion_declarations(body)
        selectors = _split_selectors(prelude)
        if reduced:
            has_reduced_rule = True
            if not declarations:
                problems.append(
                    f"{prelude} 的减少动效规则缺少 transition-duration / animation-duration: 0.01ms"
                )
                continue
            covered_transition = False
            covered_animation = False
            valid = True
            for prop, value in declarations:
                if prop not in ("transition-duration", "animation-duration"):
                    valid = False
                    problems.append(
                        f"{prelude} 的减少动效只允许 transition-duration / animation-duration: 0.01ms"
                    )
                    break
                if value.lower() != "0.01ms":
                    valid = False
                    problems.append(f"{prelude} 的减少动效时长必须精确为 0.01ms")
                    break
                if prop == "transition-duration":
                    covered_transition = True
                else:
                    covered_animation = True
            if valid:
                for selector in selectors:
                    if covered_transition:
                        reduced_transition_cover[selector] = index
                    if covered_animation:
                        reduced_animation_cover[selector] = index
            continue
        if not declarations:
            continue
        transition_motion = False
        animation_motion = False
        for prop, value in declarations:
            if prop.startswith("animation"):
                animation_motion = True
            else:
                transition_motion = True
            if _invalid_motion_value(value):
                problems.append(f"{prelude} 使用无效的动效时长或 none")
                break
        for selector in selectors:
            if transition_motion:
                base_transition_last[selector] = index
            if animation_motion:
                base_animation_last[selector] = index
    if not has_reduced_rule:
        problems.append("缺少 prefers-reduced-motion: reduce 媒体查询及作用域规则")
    for label, base_map, cover_map in (
        ("transition", base_transition_last, reduced_transition_cover),
        ("animation", base_animation_last, reduced_animation_cover),
    ):
        for selector, base_index in sorted(base_map.items()):
            cover_index = cover_map.get(selector)
            if cover_index is None:
                problems.append(f"{label} 基础动效缺少同名 reduced-motion 覆盖：{selector}")
            elif cover_index <= base_index:
                problems.append(
                    f"{label} 的 reduced-motion 覆盖必须位于基础动效规则之后：{selector}"
                )
    return problems


def _declaration_problems(styles: str) -> list[str]:
    rules = _rules(_without_comments(styles), SCOPE)
    declarations: dict[tuple[str, tuple[str, ...]], list[tuple[str, str]]] = {}
    for prelude, body, contexts in rules:
        for selector in _split_selectors(prelude):
            values = declarations.setdefault((selector, contexts), [])
            for raw in body.split(";"):
                if ":" not in raw:
                    continue
                property_name, value = raw.split(":", 1)
                property_name = property_name.strip().lower()
                if property_name:
                    values.append((property_name, " ".join(value.strip().split())))
    return [
        f"{selector} {contexts} 声明快照不匹配：期望 {expected!r}，实际 {declarations.get((selector, contexts), [])!r}"
        for (selector, contexts), expected in DECLARATION_CONTRACT.items()
        if declarations.get((selector, contexts), []) != list(expected)
    ]


def _assert_rules_rejected(css: str, label: str) -> None:
    try:
        _rules(_without_comments(css), SCOPE)
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def _assert_motion_rejected(css: str, label: str) -> None:
    rules = _rules(_without_comments(css), SCOPE)
    if _motion_problems(rules):
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def _assert_motion_accepted(css: str, label: str) -> None:
    rules = _rules(_without_comments(css), SCOPE)
    problems = _motion_problems(rules)
    if problems:
        raise ValueError(f"合法动效变异被误拒绝：{label}（{'、'.join(problems)}）")


def _assert_declaration_rejected(css: str, label: str) -> None:
    if _declaration_problems(css):
        return
    raise ValueError(f"声明变异未被拒绝：{label}")


def _remove_declaration(styles: str, selector: str, contexts: tuple[str, ...], property_name: str) -> str:
    selector_pattern = re.escape(selector)
    rule_pattern = re.compile(rf"(?ms)(^|\n)([ \t]*{selector_pattern}\s*\{{)([^{{}}]*)(\}})")
    context_pattern = _rules(_without_comments(styles), SCOPE)
    if not any(prelude == selector and rule_contexts == contexts for prelude, _, rule_contexts in context_pattern):
        raise ValueError(f"无法定位声明规则：{selector} {contexts}")
    if contexts:
        media = contexts[-1]
        escaped_media = re.escape(media)
        wrapper = re.compile(
            r"(?s)(@media\s*\([^{{}}]+\)\s*\{)((?:[^{}]|\{[^{}]*\})*)(\})"
        )
        wrappers = list(wrapper.finditer(styles))
        target = next((match for match in wrappers if _normalize_media(match.group(1).removesuffix("{")) == media), None)
        if target is None:
            raise ValueError(f"无法定位媒体规则：{media}")
        inner = target.group(2)
        mutated_inner = _remove_declaration(inner, selector, (), property_name)
        return styles[:target.start(2)] + mutated_inner + styles[target.end(2):]
    declaration_pattern = re.compile(rf"(?m)(^|;)\s*{re.escape(property_name)}\s*:\s*[^;]+;", re.I)
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        body = match.group(3)
        mutated_body, count = declaration_pattern.subn(r"\1", body)
        if count:
            changed = True
        return match.group(1) + match.group(2) + mutated_body + match.group(4)

    mutated = rule_pattern.sub(replace, styles)
    if not changed:
        raise ValueError(f"无法删除声明：{selector} {property_name}")
    return mutated


def check_structure(component: str, styles: str) -> int:
    missing = [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in component]
    missing.extend(fragment for fragment in STYLE_FRAGMENTS if fragment not in styles)
    if missing:
        raise ValueError("缺少视觉契约：" + "、".join(missing))
    if ".workspace-pages-surface .connected-tools-surface .connected-tools-title" not in styles:
        raise ValueError("connected-tools-title 必须位于 workspace-pages-surface 内以保证覆盖顺序")
    if re.search(r"(?m)^\\.connected-tools-surface \\.connected-tools-title(?:|:focus-visible) \\{", styles):
        raise ValueError("connected-tools-title 不得退回低 specificity")
    contract = _declaration_problems(styles)
    if contract:
        raise ValueError("样式声明契约不完整：" + "、".join(contract))
    return len(COMPONENT_FRAGMENTS) + len(STYLE_FRAGMENTS) + len(DECLARATION_CONTRACT)


def _connected_surface_problems(component: str) -> list[str]:
    problems: list[str] = []
    if component.count('const loading = state === "loading";') != 1:
        problems.append("loading 状态必须只派生一次")
    if component.count(
        'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));'
    ) != 1:
        problems.append("loading 期间刷新按钮必须保留且预览不显示刷新")
    trigger = component.find("const triggerRefresh = () => {")
    guard = component.find("if (loading || toolFocus.current !== null) return;")
    wait = component.find('toolFocus.current = "wait";')
    call = component.find("onRefresh?.();")
    if trigger < 0 or guard < 0 or wait < 0 or call < 0 or not (trigger < guard < wait < call):
        problems.append("刷新触发必须先防重入再记录焦点并调用 onRefresh")
    if component.count('disabled={loading}') != 1:
        problems.append("刷新按钮必须在 loading 期间禁用")
    if component.count("aria-busy={loading || undefined}") != 2:
        problems.append("区域与刷新按钮必须同时标注 aria-busy")
    if component.count('{loading ? "正在读取…" : "重新读取"}') != 1:
        problems.append("刷新按钮文案必须反映 loading 状态")
    if component.count('role="status" aria-live="polite" aria-atomic="true"') != 1:
        problems.append("工具清单必须保留一个常驻 polite 状态区")
    if component.count('role="alert" aria-live="assertive" aria-atomic="true"') != 1:
        problems.append("工具清单必须保留一个常驻 assertive 错误区")
    if component.count('aria-atomic="true"') != 2:
        problems.append("状态区与错误区必须各自原子播报")
    if "connected-tools-state-unavailable" in component:
        problems.append("unavailable 文案不得留在常驻状态区之外")
    messages = (
        "正在读取工具清单…",
        "内核当前没有声明可用工具。",
        "浏览器预览未连接工具。启动桌面端后显示实际工具清单。",
        "连接尚未就绪，暂时无法读取工具清单。",
        "这只表示读取没有完成，不代表内核没有可用工具",
    )
    for message in messages:
        if component.count(message) != 1:
            problems.append(f"状态文案必须恰好出现一次：{message}")
    if component.count("const politeText = loading") != 1 or component.count("? unavailableText") != 1:
        problems.append("unavailable 与预览文案必须走常驻 polite 状态区")
    if component.count(
        'tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"'
    ) != 1 or component.count(
        'tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"'
    ) != 1:
        problems.append("权限徽标必须先展示审批再展示只读")
    return problems


def check_behavior(component: str, styles: str) -> int:
    passed = 0
    checks = (
        (component.count("data-tool-catalog-refresh") == 1, "刷新标记必须唯一"),
        (component.count("data-connected-tools-section") == 1, "区域标记必须唯一"),
        (component.count('aria-live="polite"') == 1 and component.count('role="status"') == 1,
         "工具清单只能存在一个常驻 polite 状态区"),
        (component.count('aria-live="assertive"') == 1 and component.count('role="alert"') == 1,
         "工具清单只能存在一个常驻 assertive 错误区"),
        ('aria-label="重新读取工具清单"' in component, "刷新按钮缺少无障碍名称"),
        (not _runtime_problems(component), "组件不得新增运行时能力"),
        (not _connected_surface_problems(component), "；".join(_connected_surface_problems(component)) or "工具区状态契约不完整"),
    )
    for condition, message in checks:
        if not condition:
            raise ValueError(message)
        passed += 1

    surface_mutations = (
        (component.replace("disabled={loading}", ""), "移除 loading 禁用"),
        (component.replace("aria-busy={loading || undefined}", "aria-busy={false}"), "移除 aria-busy"),
        (component.replace("if (loading || toolFocus.current !== null) return;", ""), "移除防重入守卫"),
        (component.replace(" || loading)", ")"), "loading 期间卸载刷新按钮"),
        (component.replace(" && !preview", ""), "预览模式暴露刷新按钮"),
        (component.replace('aria-live="assertive"', 'aria-live="polite"'), "错误区退回 polite"),
        (component.replace('role="status" ', ""), "移除常驻 status 角色"),
        (component.replace('? unavailableText', '? ""'), "丢失 unavailable 文案"),
        (component.replace(
            'tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"',
            'tool.readOnly ? "is-read-only" : tool.requiresApproval ? "requires-approval" : "is-writable"',
        ), "权限徽标退回只读优先"),
        (component.replace('{loading ? "正在读取…" : "重新读取"}', "重新读取"), "刷新按钮不反映 loading"),
    )
    for mutated, label in surface_mutations:
        if mutated == component:
            raise ValueError(f"工具区变异未生效：{label}")
        if not _connected_surface_problems(mutated):
            raise ValueError(f"工具区变异未被拒绝：{label}")
        passed += 1

    cleaned = _without_comments(styles)
    rules = _rules(cleaned, SCOPE)
    if len(rules) < 20:
        raise ValueError(f"作用域规则不足：实际 {len(rules)}，至少需要 20")
    passed += 1
    if len(re.findall(r"var\(--cpui-", cleaned)) < 19:
        raise ValueError("样式必须使用完整的 CPUI 语义令牌")
    passed += 1
    forbidden = _forbidden_problems(cleaned)
    if forbidden:
        raise ValueError("、".join(forbidden))
    passed += 1
    if re.search(r"transition\s*:\s*none", cleaned, re.I):
        raise ValueError("减少动效应使用有效时长令牌，不应写无效的 transition: none")
    passed += 1
    motion = _motion_problems(rules)
    if motion:
        raise ValueError("、".join(motion))
    passed += 1
    colors = _declaration_colors(rules)
    if colors:
        raise ValueError("、".join(colors))
    passed += 1
    if _runtime_problems(styles):
        raise ValueError("视觉样式包含禁止的运行时能力")
    passed += 1

    baseline = (
        f"{SCOPE} .connected-tools-refresh {{ color: var(--cpui-muted); transition: opacity var(--cpui-motion-fast); }}\n"
        f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01ms; }} }}"
    )
    baseline_rules = _rules(_without_comments(baseline), SCOPE)
    if baseline_rules is None or _motion_problems(baseline_rules):
        raise ValueError("mutation baseline 必须是合法样式")
    mutations = (
        (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号选择器绕过作用域"),
        (f"{SCOPE}-evil .connected-tools-refresh {{ color: var(--cpui-muted); }}", "恶意前缀"),
        (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "宽泛后代"),
        (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代"),
        ("@media (max-width: 699px) { body { color: var(--cpui-muted); } }", "媒体内越界选择器"),
        ("@media (min-width: 1px) { .connected-tools-surface .connected-tools-refresh { color: var(--cpui-muted); } }", "媒体条件越界"),
        ("@supports (display: grid) { .connected-tools-surface .connected-tools-refresh { color: var(--cpui-muted); } }", "不允许的嵌套 at-rule"),
        (
            "@media (max-width: 699px) { @media (prefers-reduced-motion: reduce) { "
            f"{SCOPE} .connected-tools-refresh {{ transition-duration: 0.01ms; }} }}",
            "嵌套媒体查询",
        ),
    )
    for injection, label in mutations:
        _assert_rules_rejected(baseline + "\n" + injection, label)
        passed += 1
    motion_mutations = (
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01s; }} }}",
            "reduced-motion 使用 0.01s",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.1s; }} }}",
            "reduced-motion 使用 0.1s",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 1s; }} }}",
            "reduced-motion 使用 1s",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0; }} }}",
            "reduced-motion 使用 0",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition: none; }} }}",
            "reduced-motion 使用 none",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: color 1s; }}",
            "基础动效缺少 reduced-motion 覆盖",
        ),
        (
            f"@media (max-width: 699px) {{ {SCOPE} .connected-tools-refresh {{ transition: color 1s; }} }}",
            "窄窗动效缺少 reduced-motion 覆盖",
        ),
        (
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition: color 0.01ms; }} }}",
            "reduced-motion 使用 shorthand",
        ),
        (
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01ms; }} }}\n"
            f"{SCOPE} .connected-tools-refresh {{ transition: color 1s; }}",
            "reduced-motion 位于基础动效之前",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ animation: fade 1s; }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01ms; }} }}",
            "animation 动效缺少 animation-duration 覆盖",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ animation: fade 1s; }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ animation-duration: 0.01s; }} }}",
            "reduced-motion animation-duration 使用 0.01s",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ animation: fade 1s; }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ animation: fade 0.01ms; }} }}",
            "reduced-motion 使用 animation shorthand",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity 0; }}",
            "transition 裸 0",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition-duration: 0; }}",
            "transition-duration 裸 0",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ animation: fade 0; }}",
            "animation 裸 0",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ animation-duration: 0; }}",
            "animation-duration 裸 0",
        ),
    )
    for candidate, label in motion_mutations:
        _assert_motion_rejected(candidate, label)
        passed += 1
    accepted_motions = (
        (
            f"{SCOPE} .connected-tools-refresh {{ animation: fade 1s; }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ animation-duration: 0.01ms; }} }}",
            "animation-duration reduced-motion 覆盖",
        ),
        (
            f"{SCOPE} .connected-tools-refresh {{ transition: opacity 1s; animation: fade 1s; }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01ms; animation-duration: 0.01ms; }} }}",
            "transition 与 animation 同时覆盖",
        ),
    )
    for candidate, label in accepted_motions:
        _assert_motion_accepted(candidate, label)
        passed += 1
    style_mutations = (
        ("color: rebeccapurple;", "命名颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: #123456;", "hex 颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: hsl(0 0% 0%);", "hsl 颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: var(--cpui-muted) !IMPORTANT;", "important", lambda value: _forbidden_problems(value)),
        ("background: URL(https://example.invalid/a.png);", "大写 URL", lambda value: _forbidden_problems(value)),
        ("transition: opacity 0s;", "transition 0s", lambda value: _motion_problems(_rules(_without_comments(value), SCOPE))),
        ("transition: opacity 0ms;", "transition 0ms", lambda value: _motion_problems(_rules(_without_comments(value), SCOPE))),
        ("transition-duration: 0ms;", "transition-duration 0ms", lambda value: _motion_problems(_rules(_without_comments(value), SCOPE))),
        ("animation: none;", "animation none", lambda value: _motion_problems(_rules(_without_comments(value), SCOPE))),
        ("animation: fade 0s;", "animation 0s", lambda value: _motion_problems(_rules(_without_comments(value), SCOPE))),
    )
    for declaration, label, detector in style_mutations:
        candidate = baseline + f"\n{SCOPE} .connected-tools-refresh {{ {declaration} }}"
        try:
            detected = detector(candidate)
        except ValueError:
            detected = []
        if not detected:
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    runtime_mutations = (
        ("fetch (\"https://example.invalid\")", "带空格网络请求"),
        ("localStorage.setItem(\"x\", \"y\")", "存储"),
        ("setTimeout (() => {}, 1)", "定时器"),
        ("window.postMessage ({}, \"*\")", "跨窗口消息"),
        ("document.querySelector (\".x\")", "动态 DOM"),
        ("new WebSocket (url)", "长连接"),
        ("eval (code)", "动态代码"),
        ("import (\"./x\")", "动态模块加载"),
    )
    for mutation, label in runtime_mutations:
        if not _runtime_problems(mutation):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    for (selector, contexts), properties in DECLARATION_CONTRACT.items():
        for property_name, _ in properties:
            mutated = _remove_declaration(styles, selector, contexts, property_name)
            if mutated == styles:
                raise ValueError(f"声明 mutation 未改变样式：{selector} {property_name}")
            _assert_declaration_rejected(mutated, f"{selector} 删除 {property_name}")
            passed += 1
    return passed


def main() -> int:
    try:
        component = _without_ts_comments(read(COMPONENT))
        styles = read(STYLES)
        structure = check_structure(component, styles)
        behavior = check_behavior(component, styles)
    except (OSError, ValueError) as error:
        print(f"已连接工具区视觉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"已连接工具区视觉一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
