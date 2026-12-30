#!/usr/bin/env python3
"""核对导航栏壳层的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/navigation-rail.css"
APP_STYLE = "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
SCOPE = ".navigation-rail"
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " .rail-items",
    SCOPE + " .rail-button",
    SCOPE + " .rail-button:hover",
    SCOPE + " .rail-button.selected",
    SCOPE + " .rail-button[aria-current=\"page\"]",
    SCOPE + " .rail-button.selected::before",
    SCOPE + " .rail-button[aria-current=\"page\"]::before",
    SCOPE + " .rail-button:focus-visible",
    SCOPE + " .rail-avatar:focus-visible",
    SCOPE + " .rail-divider",
    SCOPE + " .rail-avatar",
    SCOPE + " .rail-avatar:hover",
    SCOPE + " .rail-avatar[aria-expanded=\"true\"]",
    SCOPE + " .rail-storage-status",
    SCOPE + " .rail-storage-status:empty",
))
FORBIDDEN_PATTERNS = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\\"), "CSS 转义绕过颜色检查"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "动效禁用 transition/animation"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I), "动效使用零时长"),
)
FORBIDDEN_RUNTIME = ("window.boss", "window.require", "ipcRenderer", "fetch(")
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b", re.I), "fetch/network"),
    (re.compile(r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke\b", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\(|\bnew\s+(?:WebSocket|EventSource)\b", re.I), "network socket"),
    (re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I), "HTML injection"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b|\bdocument\.cookie\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), "DOM mutation/query"),
    (re.compile(r"\b(?:window\.)?document\.(?:body|documentElement)\b", re.I), "window document"),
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


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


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
    for char in prelude:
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
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _rules(css: str) -> list[tuple[str, str]]:
    cleaned = _without_comments(css)
    rules: list[tuple[str, str]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if normalized not in ALLOWED_MEDIA or contexts:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现导航栏外的未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body))
            cursor = closing + 1

    walk(0, len(cleaned), ())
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


def _style_problems(css: str) -> list[str]:
    cleaned = _without_comments(css)
    try:
        rules = _rules(cleaned)
    except ValueError as error:
        return [str(error)]
    problems = _forbidden_problems(cleaned)
    try:
        rules = _rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    return problems + _declaration_colors(rules)


if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import legacy_declarations, parse_rules, selector_mentions_class  # noqa: E402

LEGACY_THEME_RULES = {
    "rail-items": ("gap", "row-gap", "column-gap"),
    "rail-button": ("border", "border-radius", "color", "background", "transition"),
    "rail-divider": ("background",),
    "rail-avatar": ("background", "border", "border-radius", "color", "transition"),
}
SCOPED_DECLARATIONS = {
    SCOPE: {
        "flex": "0 0 var(--rail-width)",
        "width": "var(--rail-width)",
        "display": "flex",
        "flex-direction": "column",
        "justify-content": "space-between",
        "align-items": "center",
        "padding": "8px 4px 7px",
        "background": "var(--cpui-background)",
        "border-right": "1px solid var(--cpui-border)",
    },
    SCOPE + " .rail-items": {
        "display": "flex",
        "flex-direction": "column",
        "align-items": "center",
        "width": "100%",
        "gap": "var(--cpui-space-2)",
    },
    SCOPE + " .rail-button": {
        "position": "relative",
        "display": "flex",
        "align-items": "center",
        "justify-content": "center",
        "cursor": "pointer",
        "width": "var(--cpui-control-height-lg)",
        "height": "var(--cpui-control-height-lg)",
        "border": "1px solid transparent",
        "border-radius": "var(--radius-lg)",
        "background": "transparent",
        "color": "var(--cpui-muted)",
        "transition": "color var(--cpui-motion-fast), background var(--cpui-motion-fast), border-color var(--cpui-motion-fast)",
    },
    SCOPE + " .rail-divider": {
        "height": "1px",
        "width": "var(--cpui-space-6)",
        "margin": "var(--cpui-space-1) 0",
        "background": "var(--cpui-border)",
    },
    SCOPE + " .rail-avatar": {
        "cursor": "pointer",
        "width": "var(--cpui-control-height-sm)",
        "height": "var(--cpui-control-height-sm)",
        "border": "1px solid color-mix(in srgb, var(--cpui-success) 55%, var(--cpui-border))",
        "border-radius": "var(--radius-full)",
        "background": "var(--cpui-success)",
        "color": "var(--cpui-background)",
        "font-size": "9px",
        "font-weight": "600",
        "transition": "background var(--cpui-motion-fast), border-color var(--cpui-motion-fast), box-shadow var(--cpui-motion-fast)",
    },
}
LEGACY_REMOVED_SELECTORS = frozenset((".navigation-rail", ".rail-items", ".rail-button", ".rail-divider", ".rail-avatar"))


def _legacy_theme_problems(css: str) -> list[str]:
    problems: list[str] = []
    for token, roots in LEGACY_THEME_RULES.items():
        for rule, forbidden in legacy_declarations(
            css,
            lambda selector, target=token: selector_mentions_class(selector, target),
            roots,
        ):
            problems.append(f"{rule.selector} 保留旧主题属性：{', '.join(forbidden)}")
    return problems


def _declarations(body: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for declaration in body.split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name = name.strip().lower()
        if name:
            if name in result:
                raise ValueError(f"CSS 声明重复：{name}")
            result[name] = value.strip()
    return result


def _scoped_declaration_problems(css: str) -> list[str]:
    problems: list[str] = []
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return [str(error)]
    base_rules = {
        rule.selector: _declarations(rule.body)
        for rule in rules
        if not rule.contexts
    }
    for selector, expected in SCOPED_DECLARATIONS.items():
        actual = base_rules.get(selector, {})
        if set(actual) != set(expected):
            problems.append(f"{selector} 声明集合发生漂移")
        for name, value in expected.items():
            if actual.get(name) != value:
                problems.append(f"{selector} 缺少 {name}: {value}")
    return problems


def _legacy_owned_problems(css: str) -> list[str]:
    problems: list[str] = []
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return [str(error)]
    for rule in rules:
        if rule.selector in LEGACY_REMOVED_SELECTORS:
            problems.append(f"{rule.selector} 旧规则回流")
    return problems


def _mutate_scoped_declaration(css: str, selector: str, name: str, replacement: str | None) -> str:
    rule = re.search(
        rf"(?ms)^(?P<head>\s*{re.escape(selector)}\s*\{{)(?P<body>.*?)(?P<tail>\}})",
        css,
    )
    if not rule:
        raise ValueError(f"无法定位 scoped selector：{selector}")
    body = rule.group("body")
    declaration = re.search(rf"(?m)^(?P<head>\s*{re.escape(name)}\s*:\s*)[^;]+(?P<tail>;)[ \t]*$", body)
    if not declaration:
        raise ValueError(f"无法定位 scoped 声明：{selector} {name}")
    replacement_text = "" if replacement is None else declaration.group("head") + replacement + declaration.group("tail")
    mutated_body = body[:declaration.start()] + replacement_text + body[declaration.end():]
    return css[:rule.start("body")] + mutated_body + css[rule.end("body"): ]


def _runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]


def _assert_rules_rejected(css: str, label: str, expected: str) -> None:
    try:
        _rules(_without_comments(css))
    except ValueError as error:
        if expected not in str(error):
            raise ValueError(f"行为变异诊断不匹配：{label}；诊断={error}") from None
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def _assert_style_rejected(css: str, label: str, expected: str) -> None:
    problems = _style_problems(css)
    if not any(expected in problem for problem in problems):
        raise ValueError(f"样式变异诊断不匹配：{label}；诊断={problems}")


def check_structure(component: str, style: str, replica: str, app: str) -> int:
    cleaned = _without_comments(style)
    checks = (
        ('import "../styles/navigation-rail.css";' in component, "缺少导航栏样式导入"),
        (len(_rules(cleaned)) >= 8, "导航栏作用域规则不足"),
        (all(token in cleaned for token in ("--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color")), "未使用完整 CPUI 导航令牌"),
        ("@media (max-width: 640px)" in cleaned, "缺少窄窗规则"),
        ("@media (prefers-reduced-motion: reduce)" in cleaned, "缺少减少动效规则"),
        ("transition-duration: 0.01ms" in cleaned, "减少动效必须使用 0.01ms 近零时长"),
        ("outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)" in cleaned, "缺少焦点环令牌"),
        (not _legacy_theme_problems(replica), "replica.css 仍保留导航栏旧主题级联"),
        (not _legacy_theme_problems(app), "app.css 仍保留导航栏旧主题级联"),
        (not _scoped_declaration_problems(style), "scoped NavigationRail 结构声明发生漂移"),
        (not _legacy_owned_problems(replica), "replica.css 仍保留已迁移 NavigationRail 声明"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def check_behavior(component: str, style: str, replica: str, app: str) -> int:
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    checks = (
        ('aria-label="快捷导航"' in component, "导航栏缺少无障碍名称"),
        ('aria-current={props.page === "home" ? "page" : undefined}' in component, "主页缺少当前页语义"),
        ('aria-haspopup="menu"' in component and 'aria-expanded={menu === "explore"}' in component, "探索菜单语义缺失"),
        ('role="menuitemcheckbox"' in component and "aria-checked={layout.pinned.includes(item.id)}" in component, "固定导航菜单语义缺失"),
        ('role="status"' in component and "STORAGE_WARNING" in component, "存储状态语义缺失"),
        ("setMenu(null)" in component and "onNavigate" in component, "导航回调契约缺失"),
        (all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")), "新增危险 DOM"),
        (not any(pattern.search(component) for pattern, _ in RUNTIME_PATTERNS[0:5] + RUNTIME_PATTERNS[7:8] + RUNTIME_PATTERNS[9:]), "组件新增运行时能力"),
        (len(RUNTIME_PATTERNS[5][0].findall(component)) == 2, "存储调用数发生变化"),
        (len(RUNTIME_PATTERNS[6][0].findall(component)) == 2, "计时器调用数发生变化"),
        (len(RUNTIME_PATTERNS[8][0].findall(component)) == 1, "DOM 查询调用数发生变化"),
        (all(fragment not in cleaned for fragment in ("@import", "url(")), "样式引入外部资源"),
        (not _style_problems(cleaned), "样式包含禁止的外部资源、important、动效或颜色"),
        (not _declaration_colors(rules), "样式硬编码颜色"),
        (".project-sidebar" not in cleaned and ".titlebar" not in cleaned, "切片越界修改项目侧栏或标题栏"),
    )
    passed = sum(expect(condition, message) for condition, message in checks)
    baseline = "\n".join((f"{SCOPE} {{ color: var(--cpui-foreground); transition: opacity var(--cpui-motion-fast); }}", f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} {{ transition-duration: 0.01ms; }} }}"))
    expect(not _style_problems(baseline), "mutation baseline 必须是合法样式")
    selector_mutations = (
        (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "发现导航栏外的未作用域选择器", "evil prefix"),
        (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "发现导航栏外的未作用域选择器", "media escape"),
        (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "发现导航栏外的未作用域选择器", "comma escape"),
        (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "发现导航栏外的未作用域选择器", "wildcard"),
        (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "发现导航栏外的未作用域选择器", "broad descendant"),
        (f"@media (min-width: 1px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}", "不允许的 at-rule", "media condition"),
        (f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "未解析的嵌套样式块", "nested css"),
    )
    for injected, category, label in selector_mutations:
        _assert_rules_rejected(baseline + "\n" + injected, label, category)
        passed += 1
    style_mutations = (
        ("color: hsl(0 0% 0%);", "硬编码颜色", "hsl color"),
        ("color: #000;", "硬编码颜色", "hex color"),
        ("color: rebeccapurple;", "硬编码颜色", "named color"),
        (r"color: r\65 d;", "CSS 转义绕过颜色检查", "escaped named color"),
        ("background: color(display-p3 0 0 0);", "硬编码颜色", "color function"),
        ("color: var(--cpui-muted) !IMPORTANT;", "样式使用 important", "important"),
        ("background: URL(https://example.invalid/a.png);", "样式引入外部 URL", "url"),
        ("transition: opacity 0s ease;", "动效使用零时长", "transition 0s"),
        ("transition: opacity 0ms ease;", "动效使用零时长", "transition 0ms"),
        ("transition-duration: 0ms;", "动效使用零时长", "transition duration"),
        ("animation: none;", "动效禁用 transition/animation", "animation none"),
        ("animation: pulse 0s linear;", "动效使用零时长", "animation 0s"),
    )
    for declaration, category, label in style_mutations:
        _assert_style_rejected(baseline + "\n" + f"{SCOPE} {{ {declaration} }}", label, category)
        passed += 1
    runtime_mutations = (
        ("fetch(x)", "fetch/network"), ("XMLHttpRequest", "fetch/network"),
        ("ipcRenderer.invoke(x)", "IPC/RPC"), ("window.boss.request(x)", "IPC/RPC"),
        ("localStorage.setItem(x, y)", "storage"), ("document.cookie", "storage"),
        ("setTimeout(callback, 0)", "timer"), ("requestAnimationFrame(callback)", "timer"),
        ("postMessage(x)", "postMessage"), ("element.innerHTML = value", "HTML injection"),
        ("document.querySelector(x)", "DOM mutation/query"), ("document.createElement(x)", "DOM mutation/query"),
        ("window.document.body", "window document"), ("new WebSocket(url)", "network socket"),
        ("new EventSource(url)", "network socket"), ("eval(x)", "dynamic code"),
        ("Function(x)", "dynamic code"), ("import(x)", "dynamic code"),
    )
    for mutation, category in runtime_mutations:
        if category not in _runtime_diagnostics(mutation):
            raise ValueError(f"runtime mutation 未触发目标守卫：{category}")
        passed += 1
    runtime_mutation_categories = (
        ("fetch(x)", 0), ("ipcRenderer.invoke(x)", 1),
        ("new WebSocket(x)", 2), ("element.innerHTML = value", 3),
        ("eval(x)", 4), ("postMessage(x)", 7),
        ("window.document.body", 9),
    )
    for mutation, category_index in runtime_mutation_categories:
        pattern, category = RUNTIME_PATTERNS[category_index]
        if len(pattern.findall(component + "\n" + mutation)) <= len(pattern.findall(component)):
            raise ValueError(f"组件 runtime mutation 未触发目标守卫：{category}")
        passed += 1
    for mutation in ("setTimeout(callback, 0)", "localStorage.getItem(key)", "document.querySelector(selector)", "new WebSocket(url)", "eval(source)", "import(moduleName)"):
        if not _runtime_diagnostics(component + mutation):
            raise ValueError(f"组件 runtime mutation 未被拒绝：{mutation}")
        passed += 1
    legacy_mutations = (
        (".rail-items { gap: 6px; }", "gap"),
        (".rail-items { row-gap: 6px; }", "row-gap"),
        (".rail-button { border: 0; }", "border"),
        (".rail-button { border-radius: 11px; }", "border-radius"),
        (".rail-button { border-color: var(--border-color); }", "border-color"),
        (".rail-button { color: var(--text-muted); }", "color"),
        (".rail-button { background-color: var(--btn-ghost-hover); }", "background-color"),
        (".rail-button { background: transparent; }", "background"),
        (".rail-button { transition: color var(--transition-fast); }", "transition"),
        (".rail-button:hover, .rail-button.selected { background: var(--btn-ghost-hover); }", "background"),
        (".rail-button:hover, .rail-button.selected { color: var(--text-main); }", "color"),
        (".navigation-rail .rail-button { color: var(--text-muted); }", "ancestor selector"),
        (".rail-button:hover { background: var(--btn-ghost-hover); }", "single hover"),
        (".rail-button[aria-current=\"page\"] { color: var(--text-main); }", "attribute selector"),
        (":is(.rail-button) { color: var(--text-main); }", "is() selector"),
        (":where(.rail-button) { color: var(--text-main); }", "where() selector"),
        (":has(.rail-button) { color: var(--text-main); }", "has() selector"),
        (".rail-button::before { background: var(--btn-ghost-hover); }", "pseudo element"),
        (".foo, .rail-button { color: var(--text-main); }", "comma selector"),
        ("@media (max-width: 640px) { .rail-button { color: var(--text-main); } }", "single-line media"),
        (r".rail\2d button { color: var(--text-main); }", "escaped class"),
        ("[class~=\"rail-button\"] { color: var(--text-main); }", "quoted class attribute"),
        ("[class~=rail-button] { color: var(--text-main); }", "unquoted class attribute"),
        ("[class^=\"rail-button\"] { background: var(--btn-ghost-hover); }", "prefix class attribute"),
        (".rail-divider { background: var(--border-color); }", "background"),
        (".rail-avatar { background: #159e87; }", "background"),
        (".rail-avatar { border: 0; }", "border"),
        (".rail-avatar { border-radius: 50%; }", "border-radius"),
        (".rail-avatar { color: white; transition: color var(--transition-fast); }", "color"),
        (".rail-button-extra { color: var(--text-main); }", "similar class should not match"),
    )
    for mutation, property_name in legacy_mutations:
        detected = _legacy_theme_problems(replica + "\n" + mutation)
        if property_name == "similar class should not match":
            expect(not detected, f"旧级联边界误报：{mutation}")
        else:
            expect(bool(detected), f"旧主题级联 mutation 未被拒绝：{mutation}")
        passed += 1
    expect(bool(_legacy_theme_problems(app + "\n.rail-button { color: var(--text-muted); }")), "app.css 旧主题级联 mutation 未被拒绝")
    passed += 1
    for selector, declarations in SCOPED_DECLARATIONS.items():
        for name, value in declarations.items():
            deleted = _mutate_scoped_declaration(style, selector, name, None)
            expect(bool(_scoped_declaration_problems(deleted)), f"scoped declaration deletion mutation 未被拒绝：{selector} {name}")
            passed += 1
            changed = _mutate_scoped_declaration(style, selector, name, value + "-mutated")
            expect(bool(_scoped_declaration_problems(changed)), f"scoped declaration value mutation 未被拒绝：{selector} {name}")
            passed += 1
    for selector in LEGACY_REMOVED_SELECTORS:
        mutation = replica + f"\n{selector} {{ display: flex; }}"
        expect(bool(_legacy_owned_problems(mutation)), f"legacy selector reflow mutation 未被拒绝：{selector}")
        passed += 1
    return passed


def main() -> int:
    try:
        component = _without_ts_comments(read(COMPONENT))
        style = read(STYLE)
        app = read(APP_STYLE)
        replica = read(REPLICA)
        structures = check_structure(component, style, replica, app)
        behaviors = check_behavior(component, style, replica, app)
    except (OSError, ValueError) as error:
        print(f"Navigation rail visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Navigation rail visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
