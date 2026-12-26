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
    'className="connected-tools-surface" aria-labelledby="connected-tools-heading" data-connected-tools-section',
    'data-connected-tools-section',
    'data-tool-catalog-refresh',
    'aria-label="重新读取工具清单"',
    'data-tool-catalog-state={state}',
    'aria-live="polite" aria-atomic="true"',
    'role="alert"',
    'role="list" aria-label="已连接工具"',
    'role="listitem"',
    'className="connected-tools-list"',
    'className="connected-tools-card"',
    'className="connected-tools-name"',
    'className="connected-tools-description"',
    'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty"));',
    'toolFocus.current = "wait";',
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
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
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
))
_ALLOWED_MEDIA = frozenset((
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
))


def _rules(css: str, scope: str) -> list[tuple[str, str]]:
    """Parse every style rule, including rules nested inside @media blocks."""
    rules: list[tuple[str, str]] = []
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
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if normalized not in _ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                rules.extend(_rules(body, scope))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(not selector or selector not in _ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return rules


def _declaration_colors(rules: list[tuple[str, str]]) -> list[str]:
    found: list[str] = []
    for prelude, body in rules:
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


def _motion_problems(text: str) -> list[str]:
    problems: list[str] = []
    invalid_motion = re.compile(
        r"(?:transition|animation)(?:-duration|-delay)?\s*:\s*[^;{}]*"
        r"(?:\bnone\b|(?<![.\d])0+(?:\.0+)?\s*(?:s|ms)\b)",
        re.I,
    )
    if invalid_motion.search(text):
        problems.append("样式使用无效的动效时长或 none")
    return problems


def _assert_rules_rejected(css: str, label: str) -> None:
    try:
        _rules(_without_comments(css), SCOPE)
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def check_structure(component: str, styles: str) -> int:
    missing = [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in component]
    missing.extend(fragment for fragment in STYLE_FRAGMENTS if fragment not in styles)
    if missing:
        raise ValueError("缺少视觉契约：" + "、".join(missing))
    return len(COMPONENT_FRAGMENTS) + len(STYLE_FRAGMENTS)


def check_behavior(component: str, styles: str) -> int:
    passed = 0
    checks = (
        (component.count("data-tool-catalog-refresh") == 1, "刷新标记必须唯一"),
        (component.count("data-connected-tools-section") == 1, "区域标记必须唯一"),
        (component.count('aria-live="polite"') == 1 and 'aria-live="assertive"' not in component,
         "工具清单只能存在一个常驻 polite live region"),
        (component.count('role="alert"') == 1, "工具清单错误只能存在一个 alert 区"),
        ('aria-label="重新读取工具清单"' in component, "刷新按钮缺少无障碍名称"),
        (not _runtime_problems(component), "组件不得新增运行时能力"),
    )
    for condition, message in checks:
        if not condition:
            raise ValueError(message)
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
    motion = _motion_problems(cleaned)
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
        f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} .connected-tools-refresh {{ transition-duration: 0.01s; }} }}"
    )
    if _rules(_without_comments(baseline), SCOPE) is None:
        raise ValueError("mutation baseline 必须是合法样式")
    mutations = (
        (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号选择器绕过作用域"),
        (f"{SCOPE}-evil .connected-tools-refresh {{ color: var(--cpui-muted); }}", "恶意前缀"),
        (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "宽泛后代"),
        (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代"),
        ("@media (max-width: 699px) { body { color: var(--cpui-muted); } }", "媒体内越界选择器"),
        ("@media (min-width: 1px) { .connected-tools-surface .connected-tools-refresh { color: var(--cpui-muted); } }", "媒体条件越界"),
        ("@supports (display: grid) { .connected-tools-surface .connected-tools-refresh { color: var(--cpui-muted); } }", "不允许的嵌套 at-rule"),
    )
    for injection, label in mutations:
        _assert_rules_rejected(baseline + "\n" + injection, label)
        passed += 1
    style_mutations = (
        ("color: rebeccapurple;", "命名颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: #123456;", "hex 颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: hsl(0 0% 0%);", "hsl 颜色", lambda value: _declaration_colors(_rules(_without_comments(value), SCOPE))),
        ("color: var(--cpui-muted) !IMPORTANT;", "important", lambda value: _forbidden_problems(value)),
        ("background: URL(https://example.invalid/a.png);", "大写 URL", lambda value: _forbidden_problems(value)),
        ("transition: opacity 0s;", "transition 0s", lambda value: _motion_problems(value)),
        ("transition: opacity 0ms;", "transition 0ms", lambda value: _motion_problems(value)),
        ("transition-duration: 0ms;", "transition-duration 0ms", lambda value: _motion_problems(value)),
        ("animation: none;", "animation none", lambda value: _motion_problems(value)),
        ("animation: fade 0s;", "animation 0s", lambda value: _motion_problems(value)),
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
