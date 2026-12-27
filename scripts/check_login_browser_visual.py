#!/usr/bin/env python3
"""核对 LoginBrowserPanel 的 CPUI scoped surface 与登录面板既有行为契约。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/LoginBrowserPanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-browser.css"
LOGIN_SIDEBAR = "apps/desktop/src/renderer/src/styles/login-sidebar.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"
SCRIPT = "check_login_browser_visual.py"
SURFACE = ".login-browser-surface"
WIDE = "@media (max-width: 1199px)"
MEDIUM = "@media (max-width: 859px)"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = (WIDE, MEDIUM, NARROW, REDUCED)

BASE_SELECTORS = frozenset((
    SURFACE,
    SURFACE + ".is-expanded",
    SURFACE + " .login-browser-tabs",
    SURFACE + " .login-browser-window-actions",
    SURFACE + " .login-browser-favicon",
    SURFACE + " .login-browser-control-error",
    SURFACE + " .login-browser-tab",
    SURFACE + " .login-browser-tab-dot",
    SURFACE + " .login-browser-toolbar",
    SURFACE + " .login-browser-address",
    SURFACE + " .login-browser-address svg",
    SURFACE + " .login-browser-address span",
    SURFACE + " .login-browser-address small",
    SURFACE + " .login-browser-viewport",
    SURFACE + " .login-browser-placeholder",
    SURFACE + " .login-browser-placeholder-icon",
    SURFACE + " .login-browser-placeholder h3",
    SURFACE + " .login-browser-placeholder p",
    SURFACE + " .login-browser-footer",
    SURFACE + " .login-browser-footer > span:first-child",
    SURFACE + " .login-browser-footer .is-loading",
    SURFACE + " .login-browser-footer button",
    SURFACE + " .login-browser-footer button:hover",
    SURFACE + " .login-browser-footer-hint",
    SURFACE + " .titlebar-btn:focus-visible",
    SURFACE + " .login-browser-footer button:focus-visible",
    SURFACE + " .solid-button:focus-visible",
))
WIDE_SELECTORS = frozenset((SURFACE,))
MEDIUM_SELECTORS = frozenset((SURFACE,))
NARROW_SELECTORS = frozenset((
    SURFACE + " .login-browser-address small",
    SURFACE + " .login-browser-tab",
))
REDUCED_SELECTORS = frozenset((SURFACE + " .login-browser-footer .is-loading",))

TOKENS = (
    "--cpui-background",
    "--cpui-border",
    "--cpui-danger",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-focus-ring-width",
    "--cpui-foreground",
    "--cpui-modal-surface",
    "--cpui-muted",
    "--cpui-ring",
    "--cpui-scrim",
)
ALLOWED_VARS = frozenset(TOKENS)
FOCUS_RING = (
    ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
    ("outline-offset", "var(--cpui-focus-ring-offset)"),
)
REQUIRED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    SURFACE: (
        ("display", "flex"),
        ("flex", "0 0 48%"),
        ("width", "48%"),
        ("min-width", "400px"),
        ("max-width", "740px"),
        ("height", "100%"),
        ("overflow", "hidden"),
        ("background", "var(--cpui-modal-surface)"),
        ("border-left", "1px solid var(--cpui-border)"),
    ),
    SURFACE + ".is-expanded": (
        ("flex", "1"),
        ("width", "100%"),
        ("min-width", "0"),
        ("max-width", "none"),
    ),
    SURFACE + " .login-browser-tabs": (("background", "var(--cpui-background)"),),
    SURFACE + " .login-browser-tab": (("background", "var(--cpui-modal-surface)"),),
    SURFACE + " .login-browser-control-error": (("color", "var(--cpui-danger)"),),
    SURFACE + " .login-browser-address": (
        ("background", "var(--cpui-scrim)"),
        ("color", "var(--cpui-foreground)"),
    ),
    SURFACE + " .login-browser-viewport": (
        ("position", "relative"),
        ("flex", "1"),
        ("min-height", "0"),
        ("overflow", "hidden"),
        ("background", "var(--cpui-scrim)"),
        ("color", "var(--cpui-foreground)"),
    ),
    SURFACE + " .login-browser-placeholder": (
        ("background", "var(--cpui-scrim)"),
        ("color", "var(--cpui-foreground)"),
    ),
    SURFACE + " .login-browser-placeholder p": (("color", "var(--cpui-muted)"),),
    SURFACE + " .login-browser-footer": (("color", "var(--cpui-muted)"),),
    SURFACE + " .login-browser-footer > span:first-child": (("background", "var(--cpui-ring)"),),
    SURFACE + " .login-browser-footer .is-loading": (("animation", "loginPulse 1s infinite alternate"),),
    SURFACE + " .titlebar-btn:focus-visible": FOCUS_RING,
    SURFACE + " .login-browser-footer button:focus-visible": FOCUS_RING,
    SURFACE + " .solid-button:focus-visible": FOCUS_RING,
}
REQUIRED_REDUCED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    SURFACE + " .login-browser-footer .is-loading": (
        ("animation-duration", "0.01ms"),
        ("animation-iteration-count", "1"),
    ),
}
LOGIN_SIDEBAR_REQUIRED = (
    ".with-browser .main-canvas { flex-direction: row; }",
    ".with-browser .conversation-pane { width: auto; }",
    ".with-browser .messages-container { padding: 32px 28px 12px; }",
    ".with-browser .thread-composer-wrapper { padding: 12px 20px 16px; }",
    ".with-browser .scroll-to-bottom-btn { left: 50%; }",
    ".browser-expanded .conversation-pane { display: none; }",
    "@keyframes loginPulse { to { opacity: .35; } }",
    "@media (max-width:1199px) { .with-browser .project-sidebar { display: none; } }",
    "@media (max-width:859px) { .with-browser .conversation-pane { display: none; } }",
    "@media (prefers-reduced-motion: reduce) { .login-status-symbol.is-loading { animation-duration: 0.01ms; animation-iteration-count: 1; } }",
)

REQUIRED_COMPONENT = (
    ('import "../styles/login-browser.css";', 1, "专属样式导入缺失或重复"),
    ('login-browser-panel login-browser-surface${expanded ? " is-expanded" : ""}', 1, "surface marker 或展开状态类缺失"),
    ('aria-label="当前会话的内置浏览器"', 1, "面板 aria-label 缺失"),
    ("const slot = useRef<HTMLDivElement>(null);", 1, "视口 ref 缺失"),
    ("const controlAttempt = useRef(0);", 1, "控制请求序号缺失"),
    (
        "const [controlError, setControlError] = useState<{ scope: string; message: string } | null>(null);",
        1,
        "作用域控制错误状态缺失",
    ),
    ("const scope = loginPanelScope(threadId, status);", 1, "面板作用域绑定缺失"),
    ("setCovered(false);", 1, "遮挡状态重置缺失"),
    ('setLayoutError("");', 2, "布局错误清理缺失"),
    ("if (!window.boss || !browserId || !available) return;", 1, "布局同步可用性门禁缺失"),
    ("const request = ++controlAttempt.current;", 1, "控制请求序号递增缺失"),
    ("const actionScope = loginPanelScope(threadId, status);", 1, "操作作用域快照缺失"),
    ("if (controlAttempt.current !== request) return;", 1, "迟到回执丢弃缺失"),
    (
        'const controlMessage = controlError?.scope === scope ? controlError.message : "";',
        1,
        "错误作用域过滤缺失",
    ),
    ("const coveredNow = covered && available;", 1, "遮挡状态可用性约束缺失"),
    ("<span>www.zhipin.com</span>", 1, "官方域名地址栏缺失"),
    ("<small>官方页面</small>", 1, "地址栏官方页面标记缺失"),
    ("浏览器位置未能同步：", 1, "布局同步失败提示缺失"),
    ("浏览器操作未完成：", 1, "控制操作失败提示缺失"),
    (
        '{(!available || failed || coveredNow) && <div className="login-browser-placeholder">',
        1,
        "占位分支完整性缺失",
    ),
    (
        '{layoutError && <p className="login-browser-control-error" role="status">{layoutError}</p>}',
        1,
        "布局错误状态播报缺失",
    ),
    (
        '{controlMessage && <p className="login-browser-control-error" role="alert">{controlMessage}</p>}',
        1,
        "控制错误告警播报缺失",
    ),
    (
        '<span className="login-browser-footer-hint">{available && "用 BOSS 直聘 App 扫码，选择已有身份"}</span>',
        1,
        "扫码提示缺失",
    ),
    ('<button type="button" onClick={onClose}>返回会话</button>', 1, "页脚返回会话按钮缺失"),
)
REQUIRED_COPY = (
    "正在验证账号…",
    "页面加载中…",
    "账号连接已完成",
    "登录未完成",
    "登录已取消",
    "内置浏览器",
    "浏览器已暂时隐藏",
    "账号已连接",
    "登录还未完成",
    "本次登录已取消",
    "正在打开官方页面",
    "登录页面在隔离的浏览器中打开。",
    "关闭当前菜单或弹窗后，官方页面会在这里恢复。",
    "重新打开",
)
ALLOWED_RUNTIME_COUNTS = (
    ("window.boss.platformLogin(", 3),
    ("window.boss", 4),
    ('platformLogin("layout"', 2),
    ("platformLogin(action,", 1),
    ("ResizeObserver", 1),
    ("MutationObserver", 1),
    ("document.querySelector", 1),
    ("requestAnimationFrame(", 1),
    ("cancelAnimationFrame(", 2),
    ("addEventListener(", 3),
    ("removeEventListener(", 3),
)
FORBIDDEN_RUNTIME = re.compile(
    r"\bfetch\s*\(|\bipcRenderer\b|\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|"
    r"\bdocument\s*\.\s*cookie\b|\bnavigator\s*\.\s*clipboard\b|"
    r"\bnavigator\s*\.\s*sendBeacon\b|"
    r"\b(?:WebSocket|EventSource|XMLHttpRequest|Worker)\b|\bpostMessage\b|"
    r"\bdangerouslySetInnerHTML\b|\b(?:innerHTML|outerHTML|insertAdjacentHTML)\b|"
    r"\beval\s*\(|\bnew\s+Function\b|\bimport\s*\(|\bsetTimeout\s*\(|\bsetInterval\s*\(|"
    r"\b(?:approval|credential|credentials|keychain|oauth|secret)\b|\bstyle\s*=|"
    r"\b(?:window|document|globalThis|self|navigator)\s*(?:\?\.|\[)",
    re.I,
)

LEGACY_TOKEN = re.compile(r"login-browser(?:-|(?![A-Za-z0-9_-]))", re.I)
CHOICE_SELECTOR = re.compile(
    r"\.(?:login-choice|login-option|login-request|login-status)(?:-[A-Za-z0-9_-]+|(?![A-Za-z0-9_-]))"
)
SHARED_PULSE_SELECTOR = ".login-status-symbol.is-loading"
SHARED_REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))")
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
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen"
).split())
SYSTEM_COLORS = frozenset((
    "canvas canvastext linktext visitedtext activetext buttonface buttontext buttonborder "
    "field fieldtext highlight highlighttext selecteditem selecteditemtext mark marktext "
    "graytext accentcolor accentcolortext activeborder activecaption appworkspace background "
    "buttonhighlight buttonshadow captiontext inactiveborder inactivecaption inactivecaptiontext "
    "infobackground infotext menu menutext scrollbar threeddarkshadow threedface threedhighlight "
    "threedlightshadow threedshadow window windowframe windowtext"
).split())
COLOR_KEYWORD = re.compile(
    r"(?<![-\w])(?:" + "|".join(sorted(NAMED_COLORS | SYSTEM_COLORS, key=len, reverse=True)) + r")(?![-\w])",
    re.I,
)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FUNCTION = re.compile(
    r"(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|light-dark|color|device-cmyk|"
    r"color-contrast)\s*\(",
    re.I,
)
TIME_LITERAL = re.compile(
    r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?(?:ms|s)\b",
    re.I,
)
FOCUS_ATTR_STYLE = re.compile(r"\.setAttribute\s*\(\s*['\"]style['\"]", re.I)


@dataclass(frozen=True)
class Rule:
    media: str | None
    selector: str
    body: str
    index: int


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def strip_ts_comments(source: str) -> str:
    output: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(source):
        char = source[index]
        if quote is not None:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"`":
            quote = char
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(source):
            following = source[index + 1]
            if following == "/":
                newline = source.find("\n", index + 2)
                if newline < 0:
                    break
                index = newline
                continue
            if following == "*":
                end = source.find("*/", index + 2)
                if end < 0:
                    raise ValueError("组件注释未闭合")
                index = end + 2
                continue
        output.append(char)
        index += 1
    if quote is not None:
        raise ValueError("组件字符串未闭合")
    return "".join(output)


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


def decode_css_escapes(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group(1):
            try:
                return chr(int(match.group(1), 16))
            except (ValueError, OverflowError):
                return match.group(0)
        return match.group(2) or match.group(0)

    return CSS_ESCAPE.sub(replace, text)


def selector_preludes(css: str) -> list[str]:
    cleaned = strip_comments(css)
    preludes: list[str] = []
    depth = 0
    start = 0
    quote = ""
    escaped = False
    for index, char in enumerate(cleaned):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            continue
        if char == "{":
            prelude = " ".join(cleaned[start:index].split())
            if prelude and not prelude.startswith("@"):
                preludes.append(prelude)
            depth += 1
            start = index + 1
        elif char == "}":
            depth = max(0, depth - 1)
            start = index + 1
        elif char == ";" and depth == 0:
            start = index + 1
    return preludes


def time_problems(value: str) -> list[str]:
    for match in TIME_LITERAL.finditer(value):
        raw = match.group(0).lower()
        unit = "ms" if raw.endswith("ms") else "s"
        number = raw[:-2] if unit == "ms" else raw[:-1]
        try:
            seconds = float(number) / (1000 if unit == "ms" else 1)
        except ValueError:
            continue
        if seconds < 0.01:
            return ["存在零时长或近零动效"]
    return []


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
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
        if char in "'\"":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors


def parse_rules(css: str) -> list[Rule]:
    cleaned = strip_comments(css)
    rules: list[Rule] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 存在未闭合规则")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            body = cleaned[opening + 1:closing].strip()
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                allowed = (
                    BASE_SELECTORS if media is None
                    else WIDE_SELECTORS if media == WIDE
                    else MEDIUM_SELECTORS if media == MEDIUM
                    else NARROW_SELECTORS if media == NARROW
                    else REDUCED_SELECTORS
                )
                if "{" in body or "}" in body:
                    raise ValueError(f"发现嵌套样式块：{prelude}")
                for selector in split_selectors(prelude):
                    if not selector or selector not in allowed:
                        raise ValueError(f"未允许 selector：{selector or '(空)'}")
                    if "*" in selector or "\\" in selector or "::" in selector:
                        raise ValueError(f"禁止的 selector：{selector}")
                    rules.append(Rule(media, selector, body, len(rules)))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return rules


def declarations(body: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if not chunk.strip():
            continue
        if ":" not in chunk:
            raise ValueError("CSS 声明格式无效")
        name, value = chunk.split(":", 1)
        name = name.strip().lower()
        if not re.fullmatch(r"(?:--[a-z0-9_-]+|-?[a-z][a-z0-9-]*)", name):
            raise ValueError("CSS 声明格式无效")
        found.append((name, value.strip()))
    return found


def color_problems(value: str) -> list[str]:
    problems: list[str] = []
    if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
        problems.append("样式包含硬编码颜色")
    if COLOR_KEYWORD.search(value):
        problems.append("样式包含硬编码命名颜色")
    return problems


def style_problems(style: str) -> list[str]:
    cleaned = strip_comments(style)
    problems: list[str] = []
    if re.search(r"!\s*important\b", cleaned, re.I):
        problems.append("样式包含 !important")
    if re.search(r"@(?!media\b)[A-Za-z-]+|@import\b", cleaned, re.I):
        problems.append("样式包含危险 at-rule")
    if re.search(r"\burl\s*\(|\b(?:-webkit-)?image-set\s*\(|\bexpression\s*\(", cleaned, re.I):
        problems.append("样式包含外部资源")
    if re.search(r"\\|::[A-Za-z-]+|(?:^|[;{}])\s*content\s*:|\battr\s*\(", cleaned, re.I):
        problems.append("样式包含转义、伪元素或属性内容")
    if re.search(r"(?:transition|animation)\s*:\s*none\b", cleaned, re.I):
        problems.append("样式包含禁止的 none 动效")
    if re.search(r"behavior\s*:|-moz-binding\s*:", cleaned, re.I):
        problems.append("样式包含危险资源")
    try:
        rules = parse_rules(style)
    except ValueError as error:
        return problems + [str(error)]
    if not rules:
        problems.append("缺少样式规则")
    seen: set[tuple[str | None, str]] = set()
    base_motion: set[tuple[str, str]] = set()
    reduced_motion: dict[str, set[str]] = {}
    for rule in rules:
        media, selector, body = rule.media, rule.selector, rule.body
        key = (media, selector)
        if key in seen:
            problems.append(f"重复 selector：{selector}")
        seen.add(key)
        try:
            parsed = declarations(body)
        except ValueError as error:
            problems.append(str(error))
            continue
        if not parsed:
            problems.append(f"规则缺少声明：{selector}")
            continue
        for name, value in parsed:
            if name.startswith("--"):
                problems.append("切片内禁止定义自定义属性")
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value, re.I):
                if variable not in ALLOWED_VARS:
                    problems.append(f"样式使用未登记变量：{variable}")
            problems.extend(color_problems(value))
            if media != REDUCED:
                problems.extend(time_problems(value))
            is_motion = name == "transition" or name.startswith("transition-") or name == "animation" or name.startswith("animation-")
            if media is None:
                if is_motion:
                    base_motion.add((selector, name.split("-", 1)[0]))
                continue
            if media == REDUCED:
                if not is_motion:
                    problems.append("reduced-motion 仅允许动效归零声明")
                    continue
                if name not in ("animation-duration", "animation-iteration-count", "transition-duration"):
                    problems.append("reduced-motion 声明不在允许集合")
                if name.endswith("-duration") and value != "0.01ms":
                    problems.append("reduced-motion 时长必须为 0.01ms")
                if name == "animation-iteration-count" and value != "1":
                    problems.append("reduced-motion 迭代次数必须为 1")
                reduced_motion.setdefault(selector, set()).add(name)
                continue
            if is_motion:
                problems.append("窄窗区块不得修改动效")
    for selector, family in base_motion:
        reduced = reduced_motion.get(selector, set())
        if family == "animation":
            if "animation-duration" not in reduced or "animation-iteration-count" not in reduced:
                problems.append(f"基础 animation 未被 reduced-motion 完整覆盖：{selector}")
        elif "transition-duration" not in reduced:
            problems.append(f"基础 transition 未被 reduced-motion 覆盖：{selector}")
    for selector in reduced_motion:
        if not any(selector == base_selector for base_selector, _ in base_motion):
            problems.append(f"reduced-motion selector 未对应基础动效：{selector}")
    return problems


def contract_problems(style: str) -> list[str]:
    problems: list[str] = []
    try:
        rules = parse_rules(style)
    except ValueError as error:
        return [str(error)]
    values: list[str] = []
    by_key: dict[tuple[str | None, str], dict[str, str]] = {}
    for rule in rules:
        try:
            parsed = declarations(rule.body)
        except ValueError:
            continue
        for name, value in parsed:
            values.append(value)
            by_key.setdefault((rule.media, rule.selector), {})[name] = value
    joined = " ".join(values)
    for token in TOKENS:
        if token not in joined:
            problems.append(f"CSS 缺少 CPUI token：{token}")
    for selector, expectations in REQUIRED_DECLARATIONS.items():
        actual = by_key.get((None, selector), {})
        for name, expected in expectations:
            if norm(actual.get(name, "")) != norm(expected):
                problems.append(f"{selector} 缺少或改动关键声明：{name}: {expected}")
    for selector, expectations in REQUIRED_REDUCED_DECLARATIONS.items():
        actual = by_key.get((REDUCED, selector), {})
        for name, expected in expectations:
            if norm(actual.get(name, "")) != norm(expected):
                problems.append(f"{selector} 缺少或改动 reduced-motion 声明：{name}: {expected}")
    base_indexes = [rule.index for rule in rules if rule.media is None]
    media_indexes = [rule.index for rule in rules if rule.media is not None]
    if base_indexes and media_indexes and max(base_indexes) > min(media_indexes):
        problems.append("媒体规则必须位于基础规则之后")
    motion_indexes = [
        rule.index for rule in rules
        if rule.media is None and any(
            name == "transition" or name.startswith("transition-") or
            name == "animation" or name.startswith("animation-")
            for name, _ in declarations(rule.body)
        )
    ]
    reduced_indexes = [rule.index for rule in rules if rule.media == REDUCED]
    if motion_indexes and reduced_indexes and max(motion_indexes) >= min(reduced_indexes):
        problems.append("reduced-motion 必须位于基础动效规则之后")
    return problems


def component_problems(component: str) -> list[str]:
    problems: list[str] = []
    try:
        source = strip_ts_comments(component)
    except ValueError as error:
        return [str(error)]
    for fragment, expected, message in REQUIRED_COMPONENT:
        actual = source.count(fragment)
        if actual != expected:
            problems.append(f"{message}（{fragment} 数量 {actual}，预期 {expected}）")
    for copy in REQUIRED_COPY:
        if copy not in source:
            problems.append(f"缺失既有文案：{copy}")
    for token, expected in ALLOWED_RUNTIME_COUNTS:
        actual = source.count(token)
        if actual != expected:
            problems.append(f"运行时调用点数量变化：{token} 为 {actual}，预期 {expected}")
    if source.count('import "../styles/') != 1:
        problems.append("组件只能新增一个作用域样式导入")
    if FORBIDDEN_RUNTIME.search(source) or FOCUS_ATTR_STYLE.search(source):
        problems.append("组件出现未登记 runtime、内联 style 或审批 / 凭据逻辑")
    return problems


def other_css_problems(sources: dict[str, str]) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for path, css in sources.items():
        try:
            preludes = selector_preludes(css)
        except ValueError as error:
            problems.append(f"{path} 样式解析失败：{error}")
            continue
        for prelude in preludes:
            decoded = decode_css_escapes(prelude)
            if LEGACY_TOKEN.search(decoded):
                key = f"{path}:{prelude}"
                if key not in seen:
                    seen.add(key)
                    problems.append(f"{path} 残留 LoginBrowserPanel selector：{prelude}")
            if path != "login-choice.css" and CHOICE_SELECTOR.search(decoded):
                residual = decoded.replace(SHARED_PULSE_SELECTOR, "")
                if SHARED_PULSE_SELECTOR in decoded:
                    residual = re.sub(
                        r"\{[^{}]*animation-duration: 0\.01ms[^{}]*\}",
                        "",
                        residual,
                    )
                if CHOICE_SELECTOR.search(residual):
                    key = f"{path}:{prelude}"
                    if key not in seen:
                        seen.add(key)
                    problems.append(f"{path} 残留 LoginChoice 未作用域 selector：{prelude}")
    return problems


def login_sidebar_problems(sidebar: str) -> list[str]:
    cleaned = strip_comments(sidebar)
    return [
        f"login-sidebar.css 缺少共享布局或动效契约：{fragment}"
        for fragment in LOGIN_SIDEBAR_REQUIRED
        if fragment not in cleaned
    ]


def expect_rejected(original: str, mutated: str, problems: list[str], label: str) -> int:
    if mutated == original:
        raise ValueError(f"mutation 未实际改动：{label}")
    if not problems:
        raise ValueError(f"mutation 未拒绝：{label}")
    return 1


def validate() -> tuple[int, int]:
    component = read(COMPONENT)
    style = read(STYLE)
    docs = read(DOCS)
    manifest = read(MANIFEST)
    sidebar = read(LOGIN_SIDEBAR)
    other_sources = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(STYLES_DIR.glob("*.css"))
        if path.name != Path(STYLE).name
    }

    components = component_problems(component)
    if components:
        raise ValueError("；".join(components))
    styles = style_problems(style)
    contract = contract_problems(style)
    if styles or contract:
        raise ValueError("样式契约失败：" + "；".join(styles + contract))
    legacy = other_css_problems(other_sources)
    if legacy:
        raise ValueError("；".join(legacy))
    sidebar_issues = login_sidebar_problems(sidebar)
    if sidebar_issues:
        raise ValueError("；".join(sidebar_issues))
    if f"Verify LoginBrowserPanel visual contract  scripts/{SCRIPT}" not in manifest or SCRIPT not in docs:
        raise ValueError("manifest / 技术参考未登记 guard")

    rules = parse_rules(style)
    base_rules = {rule.selector for rule in rules if rule.media is None}
    wide_rules = {rule.selector for rule in rules if rule.media == WIDE}
    medium_rules = {rule.selector for rule in rules if rule.media == MEDIUM}
    narrow_rules = {rule.selector for rule in rules if rule.media == NARROW}
    reduced_rules = {rule.selector for rule in rules if rule.media == REDUCED}
    if base_rules != BASE_SELECTORS:
        raise ValueError("基础 selector 集合与契约不一致")
    if wide_rules != WIDE_SELECTORS:
        raise ValueError("1199px selector 集合与契约不一致")
    if medium_rules != MEDIUM_SELECTORS:
        raise ValueError("859px selector 集合与契约不一致")
    if narrow_rules != NARROW_SELECTORS:
        raise ValueError("640px selector 集合与契约不一致")
    if reduced_rules != REDUCED_SELECTORS:
        raise ValueError("reduced-motion selector 集合与契约不一致")

    structures = 0
    structures += expect(not components, "组件契约失败")
    structures += expect(not styles, "样式契约失败")
    structures += expect(not contract, "样式关键声明或级联顺序契约失败")
    structures += expect(not legacy, "其他样式残留 LoginBrowserPanel 旧规则")
    structures += expect(not sidebar_issues, "login-sidebar.css 共享布局契约被削弱")
    structures += expect(base_rules == BASE_SELECTORS, "基础 selector 契约失败")
    structures += expect(wide_rules == WIDE_SELECTORS, "1199px selector 契约失败")
    structures += expect(medium_rules == MEDIUM_SELECTORS, "859px selector 契约失败")
    structures += expect(narrow_rules == NARROW_SELECTORS, "640px selector 契约失败")
    structures += expect(reduced_rules == REDUCED_SELECTORS, "reduced-motion selector 契约失败")
    structures += len(TOKENS)
    structures += sum(len(expected) for expected in REQUIRED_DECLARATIONS.values())
    structures += sum(len(expected) for expected in REQUIRED_REDUCED_DECLARATIONS.values())
    structures += len(LOGIN_SIDEBAR_REQUIRED)
    structures += len(rules)
    structures += 2

    behaviors = 0
    component_mutations = (
        (component.replace('import "../styles/login-browser.css";', "", 1), "移除样式导入"),
        (
            component.replace(
                'login-browser-panel login-browser-surface${expanded ? " is-expanded" : ""}',
                "login-browser-panel",
                1,
            ),
            "移除 surface marker",
        ),
        (component.replace('aria-label="当前会话的内置浏览器"', 'aria-label="浏览器"', 1), "改动 aria-label"),
        (component.replace("const coveredNow = covered && available;", "const coveredNow = covered;", 1), "遮挡门禁退化"),
        (
            component.replace("if (controlAttempt.current !== request) return;", "if (false) return;", 1),
            "迟到回执守卫退化",
        ),
        (component.replace("浏览器位置未能同步", "浏览器位置未同步", 1), "布局同步错误文案弱化"),
        (component.replace("www.zhipin.com", "example.com", 1), "官方域名被替换"),
        (component.replace('"正在验证账号…"', '"正在验证…"', 1), "页脚状态文案被改动"),
        (component + "\nconst suspicious = fetch(\"/x\");\n", "新增网络调用"),
        (component + "\nipcRenderer.invoke(\"x\");\n", "新增 IPC 调用"),
        (component + "\nlocalStorage.setItem(\"x\", \"y\");\n", "新增本地存储"),
        (component + "\nwindow.boss.platformLogin(\"extra\", {});\n", "新增桥接调用"),
        (component + "\nconst extraStyle = <div style={{ color: \"red\" }} />;\n", "新增内联样式"),
        (component + "\nwindow.addEventListener(\"message\", () => {});\n", "新增事件监听"),
        (component + "\nwindow?.boss?.platformLogin(\"extra\", {});\n", "可选链绕过桥接"),
        (component + "\nwindow[\"boss\"].platformLogin(\"extra\", {});\n", "方括号绕过桥接"),
        (component + "\ndocument[\"querySelector\"](\"x\");\n", "方括号绕过 DOM 查询"),
        (component + "\nnavigator.sendBeacon(\"https://example.test\");\n", "新增 sendBeacon"),
    )
    for mutated, label in component_mutations:
        behaviors += expect_rejected(component, mutated, component_problems(mutated), "组件 " + label)
    behaviors += expect(
        not component_problems(component + "\n// approval fetch( credential\n"),
        "组件注释中的能力关键词被误报",
    )

    style_mutations = (
        (style + "\n.outside { color: var(--cpui-foreground); }", "越界 selector"),
        (style + "\n" + SURFACE + ", body { color: var(--cpui-foreground); }", "逗号外部 selector"),
        (style.replace(SURFACE + " {", SURFACE + "-evil {", 1), "前缀绕过"),
        (style.replace(SURFACE + " .login-browser-tab {", SURFACE + " * {", 1), "通配 selector"),
        (style.replace("var(--cpui-foreground)", "var(--text-main)", 1), "旧主题变量"),
        (style.replace("var(--cpui-foreground)", "VAR(--text-main)", 1), "大写 VAR 绕过"),
        (style.replace("var(--cpui-foreground)", "var(--cpui-evil)", 1), "未登记 CPUI 变量"),
        (style.replace("background: var(--cpui-modal-surface);", "background: #fff;", 1), "硬编码 hex 颜色"),
        (style.replace("color: var(--cpui-danger);", "color: rgb(255, 0, 0);", 1), "硬编码 RGB 颜色"),
        (style.replace("color: var(--cpui-muted);", "color: red;", 1), "硬编码命名颜色"),
        (style.replace("flex: 0 0 48%;", "flex: 0 0 48% !important;", 1), "!important"),
        (style.replace("background: var(--cpui-modal-surface);", "background: URL(https://example.test/a);", 1), "外部 URL"),
        (style.replace("@media (max-width: 640px)", "@media (max-width: 600px)", 1), "未登记 600px 媒体"),
        (style.replace("@media (max-width: 640px)", "@media (min-width: 641px)", 1), "越界媒体条件"),
        (style.replace(REDUCED, "@media (prefers-color-scheme: dark)", 1), "替换 reduced-motion"),
        (style.replace("animation-duration: 0.01ms;", "animation-duration: 0s;", 1), "零时长动效"),
        (style.replace("animation: loginPulse 1s", "animation: loginPulse .0s", 1), "省略前导零零时长"),
        (style.replace("animation: loginPulse 1s", "animation: loginPulse 1e-9s", 1), "指数近零时长"),
        (style + "\n@import url('x.css');\n", "外部 at-rule"),
        (style + "\n" + SURFACE + " { .nested { color: var(--cpui-foreground); } }\n", "嵌套样式块"),
        (style.replace(SURFACE + " .login-browser-tab {", SURFACE + " .login-browser-tab-evil {", 1), "未知 selector"),
    )
    for mutated, label in style_mutations:
        behaviors += expect_rejected(style, mutated, style_problems(mutated), "样式 " + label)

    reduced_at = style.index(REDUCED)
    wide_at = style.index(WIDE)
    contract_mutations = (
        (
            style.replace(
                "  background: var(--cpui-modal-surface);\n",
                "  /* background: var(--cpui-modal-surface); */\n",
                1,
            ),
            "注释隐藏根背景声明",
        ),
        (
            style.replace(
                "  color: var(--cpui-danger);\n",
                "",
                1,
            ).replace(
                ".login-browser-surface .login-browser-footer-hint {\n  margin-left: auto;\n}",
                ".login-browser-surface .login-browser-footer-hint {\n  margin-left: auto;\n  color: var(--cpui-danger);\n}",
                1,
            ),
            "关键声明跨 selector 迁移",
        ),
        (style[reduced_at:] + "\n" + style[:reduced_at], "reduced-motion 移到基础规则前"),
        (style[wide_at:] + "\n" + style[:wide_at], "宽度媒体块移到基础规则前"),
    )
    for mutated, label in contract_mutations:
        behaviors += expect_rejected(style, mutated, contract_problems(mutated), "样式契约 " + label)

    legacy_mutations = (
        ({**other_sources, "login-sidebar.css": sidebar + "\n.login-browser-panel { color: red; }\n"}, "侧栏回流面板规则"),
        ({**other_sources, "login-sidebar.css": sidebar + "\n.with-browser .login-browser-tabs { display: none; }\n"}, "侧栏回流后代选择器"),
        ({**other_sources, "replica.css": other_sources["replica.css"] + "\n.login-browser-surface { background: var(--bg-sidebar); }\n"}, "replica 回流 surface"),
        ({**other_sources, "app.css": other_sources["app.css"] + "\n@media (max-width: 640px) { .login-browser-panel { display: none; } }\n"}, "app.css 媒体回流"),
        ({**other_sources, "replica.css": other_sources["replica.css"] + "\n.login-browser, .other { color: red; }\n"}, "逗号 selector 回流"),
        ({**other_sources, "replica.css": other_sources["replica.css"] + '\n[class*="login-browser-tab"] { color: red; }\n'}, "属性 selector 回流"),
        ({**other_sources, "replica.css": other_sources["replica.css"] + "\n.\\6c ogin-browser-tab { color: red; }\n"}, "CSS 转义 selector 回流"),
    )
    for mutated, label in legacy_mutations:
        behaviors += expect_rejected(
            "\n".join(sorted(other_sources.values())),
            "\n".join(sorted(mutated.values())),
            other_css_problems(mutated),
            "旧级联 " + label,
        )
    unrelated = {**other_sources, "replica.css": other_sources["replica.css"] + "\n.login-browserish { color: red; }\n"}
    behaviors += expect(not other_css_problems(unrelated), "相似 class 被旧级联检查误报")
    sidebar_mutations = (
        (sidebar.replace(".browser-expanded .conversation-pane { display: none; }", "", 1), "移除展开布局"),
        (sidebar.replace("@keyframes loginPulse { to { opacity: .35; } }", "", 1), "移除共享 keyframes"),
        (sidebar.replace(".with-browser .main-canvas { flex-direction: row; }", "", 1), "移除 with-browser 布局"),
        (
            sidebar.replace(
                "@media (max-width:1199px) { .with-browser .project-sidebar { display: none; } }",
                "",
                1,
            ),
            "移除 1199px 侧栏隐藏",
        ),
        (
            sidebar.replace(
                ".browser-expanded .conversation-pane { display: none; }",
                "/* .browser-expanded .conversation-pane { display: none; } */",
                1,
            ),
            "注释伪装共享展开布局",
        ),
        (
            sidebar.replace(
                "@media (prefers-reduced-motion: reduce) { .login-status-symbol.is-loading { animation-duration: 0.01ms; animation-iteration-count: 1; } }",
                "",
                1,
            ),
            "移除登录侧栏 reduced-motion",
        ),
    )
    for mutated, label in sidebar_mutations:
        behaviors += expect_rejected(sidebar, mutated, login_sidebar_problems(mutated), "侧栏共享契约 " + label)

    require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = validate()
    except (OSError, ValueError) as error:
        print(f"LoginBrowserPanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LoginBrowserPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
