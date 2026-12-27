#!/usr/bin/env python3
"""核对 ConnectionSettings 的 CPUI scoped 视觉切片与连接/模型行为契约。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/connection.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
GUIDE = ROOT / "docs/DESKTOP_GUIDE.md"
SCRIPT = "check_connection_visual.py"
SCOPE = ".connection-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = {NARROW, REDUCED}
CPUI_TOKENS = frozenset((
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-accent", "--cpui-danger", "--cpui-success",
    "--cpui-warning", "--cpui-ring", "--cpui-scrim", "--cpui-selection",
    "--cpui-modal-surface", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-space-6",
    "--cpui-control-height-sm", "--cpui-control-height-md", "--cpui-control-height-lg",
    "--cpui-row-height", "--cpui-focus-ring-width", "--cpui-focus-ring-offset",
    "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-motion-normal",
    "--cpui-density-gap",
))
STRUCTURAL_TOKENS = frozenset(("--radius-sm", "--radius-md", "--radius-lg", "--font-mono"))
PREFERENCE_TOKENS = frozenset(("--ui-font-size",))
ALLOWED_VARS = CPUI_TOKENS | STRUCTURAL_TOKENS | PREFERENCE_TOKENS
REQUIRED_TOKENS = (
    "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted",
    "--cpui-success", "--cpui-warning", "--cpui-danger",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-motion-fast", "--cpui-space-2",
)
REQUIRED_SELECTORS = frozenset((
    ".connection-surface",
    ".connection-surface .settings-row",
    ".connection-surface .settings-row-title",
    ".connection-surface .settings-row-description",
    ".connection-surface .settings-badge",
    ".connection-surface .settings-badge.is-connected",
    ".connection-surface .settings-button",
    ".connection-surface .settings-button:hover:not(:disabled)",
    ".connection-surface .settings-button:focus-visible",
    ".connection-surface .settings-select:focus-visible",
    ".connection-surface .settings-model-input:focus-visible",
    ".connection-surface input[type=\"checkbox\"]:focus-visible",
    ".connection-surface .connection-check-row",
    ".connection-surface .connection-check-controls",
    ".connection-surface .connection-check-time",
    ".connection-surface .connection-check-error",
    ".connection-surface .connection-login-status",
    ".connection-surface .connection-login-status[role=\"alert\"]",
    ".connection-surface .connection-account-notice",
    ".connection-surface .connection-account-notice strong",
    ".connection-surface .connection-startup",
    ".connection-surface .connection-startup-warning",
    ".connection-surface .connection-startup-actions",
    ".connection-surface .connection-startup-checks",
    ".connection-surface .connection-startup-checks li",
    ".connection-surface .connection-startup-checks code",
    ".connection-surface .connection-startup-checks .is-error .connection-startup-check-status",
    ".connection-surface .connection-startup-checks .is-warning .connection-startup-check-status",
    ".connection-surface .connection-startup-checks .is-ok .connection-startup-check-status",
    ".connection-surface .connection-check-controls .settings-button.is-primary",
    ".connection-surface .connection-check-controls .settings-button.is-primary:hover:not(:disabled)",
    ".connection-surface .connection-check-controls .settings-button.is-primary:disabled",
    ".connection-surface .connection-check-controls .settings-button.is-armed",
    ".connection-surface .settings-policy-status",
    ".connection-surface .settings-policy-status.is-error",
    ".connection-surface .settings-model-form",
    ".connection-surface .settings-model-field",
    ".connection-surface .settings-select",
    ".connection-surface .settings-select option",
    ".connection-surface .settings-model-input",
    ".connection-surface .settings-model-check",
    ".connection-surface .settings-model-check input[type=\"checkbox\"]",
    ".connection-surface .settings-model-note",
    ".connection-surface .settings-model-actions",
    ".connection-surface .settings-note",
    ".connection-surface .settings-note h3",
    ".connection-surface .settings-about-copy",
    ".connection-surface .settings-about-copy.is-error",
))
REQUIRED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    ".connection-surface": (
        ("display", "flex"),
        ("flex-direction", "column"),
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-row": (
        ("border-bottom-color", "var(--cpui-border)"),
    ),
    ".connection-surface .settings-row-title": (
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-row-description": (
        ("color", "var(--cpui-muted)"),
    ),
    ".connection-surface .settings-badge": (
        ("border", "1px solid var(--cpui-border)"),
        ("background", "var(--cpui-surface)"),
        ("color", "var(--cpui-muted)"),
    ),
    ".connection-surface .settings-badge.is-connected": (
        ("border-color", "color-mix(in srgb, var(--cpui-success) 45%, var(--cpui-border))"),
        ("background", "color-mix(in srgb, var(--cpui-success) 10%, var(--cpui-surface))"),
        ("color", "var(--cpui-success)"),
    ),
    ".connection-surface .settings-button": (
        ("border-color", "var(--cpui-border)"),
        ("background", "var(--cpui-surface)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-button:hover:not(:disabled)": (
        ("border-color", "var(--cpui-accent)"),
    ),
    ".connection-surface .settings-button:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    ".connection-surface .settings-select:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    ".connection-surface .settings-model-input:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    ".connection-surface input[type=\"checkbox\"]:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    ".connection-surface .connection-check-error": (
        ("color", "var(--cpui-danger)"),
    ),
    ".connection-surface .connection-login-status": (
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .connection-login-status[role=\"alert\"]": (
        ("color", "var(--cpui-danger)"),
    ),
    ".connection-surface .connection-account-notice": (
        ("border", "1px solid var(--cpui-border)"),
        ("border-left", "3px solid var(--cpui-success)"),
        ("background", "var(--cpui-surface)"),
        ("color", "var(--cpui-muted)"),
    ),
    ".connection-surface .connection-account-notice strong": (
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .connection-check-controls .settings-button.is-primary": (
        ("border-color", "var(--cpui-foreground)"),
        ("background", "var(--cpui-foreground)"),
        ("color", "var(--cpui-background)"),
    ),
    ".connection-surface .connection-check-controls .settings-button.is-primary:hover:not(:disabled)": (
        ("background", "color-mix(in srgb, var(--cpui-foreground) 88%, var(--cpui-background))"),
        ("color", "var(--cpui-background)"),
    ),
    ".connection-surface .connection-check-controls .settings-button.is-primary:disabled": (
        ("opacity", ".45"),
    ),
    ".connection-surface .connection-check-controls .settings-button.is-armed": (
        ("border-color", "var(--cpui-warning)"),
        ("color", "var(--cpui-warning)"),
    ),
    ".connection-surface .connection-startup-warning": (
        ("color", "var(--cpui-warning)"),
    ),
    ".connection-surface .connection-startup-checks .is-error .connection-startup-check-status": (
        ("color", "var(--cpui-danger)"),
    ),
    ".connection-surface .connection-startup-checks .is-warning .connection-startup-check-status": (
        ("color", "var(--cpui-warning)"),
    ),
    ".connection-surface .connection-startup-checks .is-ok .connection-startup-check-status": (
        ("color", "var(--cpui-success)"),
    ),
    ".connection-surface .settings-policy-status": (
        ("color", "var(--cpui-muted)"),
    ),
    ".connection-surface .settings-policy-status.is-error": (
        ("color", "var(--cpui-danger)"),
    ),
    ".connection-surface .settings-select": (
        ("border-color", "var(--cpui-border)"),
        ("background", "var(--cpui-background)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-model-input": (
        ("border-color", "var(--cpui-border)"),
        ("background", "var(--cpui-background)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-select option": (
        ("background", "var(--cpui-background)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-model-check input[type=\"checkbox\"]": (
        ("accent-color", "var(--cpui-accent)"),
    ),
    ".connection-surface .settings-note": (
        ("border-color", "var(--cpui-border)"),
        ("background", "var(--cpui-surface)"),
        ("color", "var(--cpui-muted)"),
    ),
    ".connection-surface .settings-note h3": (
        ("color", "var(--cpui-foreground)"),
    ),
    ".connection-surface .settings-about-copy": (
        ("color", "var(--cpui-success)"),
        ("font-size", "calc(var(--ui-font-size, 13px) - 1px)"),
    ),
    ".connection-surface .settings-about-copy.is-error": (
        ("color", "var(--cpui-danger)"),
    ),
}
EXPECTED_DATA_ATTRIBUTES = frozenset((
    "data-connection-action",
    "data-model-action",
    "data-model-draft-dirty",
    "data-model-load-future",
    "data-model-load-malformed",
    "data-model-load-unreadable",
    "data-model-loading",
    "data-model-pending-restart",
    "data-model-recovery-pending",
    "data-model-reset-cancel",
    "data-model-restart-cancel",
    "data-model-restart-guard",
    "data-model-test-pending",
))
CONNECTION_ACTIONS = ("reconnect", "refresh", "manual")
MODEL_ACTIONS = ("reload", "reset", "restart", "save")
ALLOWED_ATTRIBUTES = frozenset(("role", "type"))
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
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen "
    "transparent currentcolor").split())
SYSTEM_COLORS = frozenset((
    "canvas canvastext linktext visitedtext activetext buttonface buttontext buttonborder "
    "field fieldtext highlight highlighttext selecteditem selecteditemtext mark marktext "
    "graytext accentcolor accentcolortext activeborder activecaption appworkspace background "
    "buttonhighlight buttonshadow captiontext inactiveborder inactivecaption inactivecaptiontext "
    "infobackground infotext menu menutext scrollbar threeddarkshadow threedface threedhighlight "
    "threedlightshadow threedshadow window windowframe windowtext").split())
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
TIME_LITERAL = re.compile(r"(?<![\w-])(?:\d+(?:\.\d+)?|\.\d+)(?:ms|s)\b", re.I)
PSEUDO_ELEMENT = re.compile(
    r"(?<!:):(?:before|after|first-line|first-letter|selection|backdrop|placeholder|"
    r"marker|file-selector-button|cue|cue-region|part|slotted|grammar-error|"
    r"spelling-error|target-text|details-content)\b",
    re.I,
)
GLOBAL_ELEMENT = re.compile(
    r"(?<![A-Za-z0-9_-])(?:html|body|head|script|style|iframe|object|embed)"
    r"(?=$|[\s.:#\[\](){},>+~])",
    re.I,
)
UNSAFE_PSEUDO_GLOBAL = re.compile(
    r":(?:is|where|has)\([^)]*\b(?:html|body|head|script|style|iframe|object|embed)\b",
    re.I,
)
ATTRIBUTE_SELECTOR = re.compile(r"\[\s*([A-Za-z_][A-Za-z0-9_-]*)\b[^]]*\]")
FORBIDDEN = (
    (re.compile(r"!\s*important\b", re.I), "样式包含 !important"),
    (re.compile(r"@import\b|@(?:font-face|supports|layer|keyframes|container|page|property)\b", re.I),
     "样式包含危险 at-rule"),
    (re.compile(r"(?<![\w-])url\s*\(|\b(?:-webkit-)?image-set\s*\(|\bexpression\s*\(", re.I),
     "样式包含外部资源或 image-set()"),
    (re.compile(r"(?:^|[;{])\s*behavior\s*:|(?:^|[;{])\s*-moz-binding\s*:", re.I),
     "样式包含危险资源"),
    (re.compile(r"(?<![-\w])content\s*:|\battr\s*\(", re.I), "样式包含 content 或 attr()"),
)
INLINE_STYLE = re.compile(
    r"(?:\bstyle\s*=|\bsetAttribute\s*\(\s*['\"]style['\"]|\.style\s*(?:\.|\[|=))",
    re.I,
)
RUNTIME_PATTERNS = (
    re.compile(r"\b(?:fetch|setInterval|queueMicrotask|requestAnimationFrame|"
               r"requestIdleCallback)\s*\(", re.I),
    re.compile(r"\b(?:WebSocket|EventSource|XMLHttpRequest)\b"),
    re.compile(r"\b(?:ipcRenderer|postMessage)\b|\b(?:ipc|rpc)\s*\.\s*(?:invoke|send|call)\s*\("),
    re.compile(r"\brequire\s*\(|\bwindow\s*\.\s*require\b"),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s*\.\s*cookie\b"),
    re.compile(r"\bnavigator\s*\.\s*clipboard\b"),
    re.compile(r"\bdocument\s*\.\s*(?:getElementById|querySelectorAll|querySelector|"
               r"createElementNS|createElement)\s*\(|\bDOMParser\b"),
    re.compile(r"\bdangerouslySetInnerHTML\b|\b(?:innerHTML|outerHTML|insertAdjacentHTML)\b"),
    re.compile(r"\beval\s*\(|\bFunction\s*\("),
    re.compile(r"\bimport\s*\("),
    re.compile(r"""\b(?:window|globalThis|self)\s*\[\s*["'`](?:boss|require|process|setTimeout|"""
               r"""setInterval|fetch|eval|Function|ipcRenderer|postMessage|localStorage|"""
               r"""sessionStorage|indexedDB)["'`]\s*\]"""),
    re.compile(r"""\b(?:document|navigator)\s*\[\s*["'`](?:cookie|getElementById|querySelectorAll|"""
               r"""querySelector|createElement|clipboard)["'`]\s*\]"""),
)
COMPONENT_FRAGMENTS = (
    'import "../styles/connection.css";',
    'return <div className="connection-surface">',
    "shouldFocusConnectionAction",
    "actionFocus.current = null;",
    'data-connection-action="reconnect"',
    'data-connection-action="refresh"',
    'data-connection-action="manual"',
    "data-connection-action={row.target}",
    "actionFocus.current = { trigger: row.target",
    'data-model-action="reload"',
    'data-model-action="reset"',
    'data-model-action="restart"',
    'data-model-action="save"',
    "modelReloadFocus",
    "cancelModelReset",
    "modelResetArmed",
    "modelRestartArmed",
    "modelRestartNeedsConfirm",
    "modelRestartConfirmLabel(runningThreadCount)",
    "cancelModelRestart",
    "onModelDraftDirtyChange",
    'role="status"',
    'role="alert"',
    'role="note"',
    'aria-label="模型配置"',
    "connection-login-status",
    "connection-account-notice",
    "loginActive(login)",
)
COMPONENT_MUTATIONS = (
    (lambda text: text.replace('import "../styles/connection.css";', "", 1), "组件样式导入缺失未拒绝"),
    (lambda text: text.replace('return <div className="connection-surface">', "return <>", 1), "根节点作用域缺失未拒绝"),
    (lambda text: text.replace('data-model-action="save"', 'data-model-action="save" data-evil="1"', 1), "新增 data-* 属性未拒绝"),
    (lambda text: text.replace('data-connection-action="manual"', 'data-connection-action="manual2"', 1), "连接动作字面量变化未拒绝"),
    (lambda text: text.replace("shouldFocusConnectionAction", "shouldFocusOtherAction"), "连接动作焦点回执被移除未拒绝"),
    (lambda text: text.replace('role="alert"', 'role="note"'), "告警播报语义被移除未拒绝"),
    (lambda text: text + "\nconst suspicious = fetch(\"/x\");\n", "网络调用未拒绝"),
    (lambda text: text + "\nconst html = { dangerouslySetInnerHTML: { __html: \"x\" } };\n", "危险 HTML 未拒绝"),
)


@dataclass(frozen=True)
class Rule:
    media: str | None
    selector: str
    declarations: tuple[tuple[str, str], ...]
    order: int


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


def strip_css_comments(css: str) -> str:
    output: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(css):
        char = css[index]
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
        if char in "'\"":
            quote = char
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(css) and css[index + 1] == "*":
            end = css.find("*/", index + 2)
            if end < 0:
                raise ValueError("样式注释未闭合")
            index = end + 2
            continue
        output.append(char)
        index += 1
    if quote is not None:
        raise ValueError("样式字符串未闭合")
    return "".join(output)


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


def split_selectors(prelude: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote = ""
    escaped = False
    for index, char in enumerate(prelude):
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
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        elif char == "," and depth == 0:
            parts.append(prelude[start:index].strip())
            start = index + 1
    if depth or quote:
        raise ValueError("selector 括号或引号不匹配")
    parts.append(prelude[start:].strip())
    return parts


def split_top_level(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote = ""
    escaped = False
    for index, char in enumerate(text):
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
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == separator and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return [part.strip() for part in parts]


def opening_brace(text: str, start: int, end: int) -> int:
    quote = ""
    escaped = False
    for index in range(start, end):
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
            return index
    return -1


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


def has_sibling_combinator(selector: str) -> bool:
    depth = 0
    quote = ""
    escaped = False
    for char in selector:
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
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif depth == 0 and char in "+~":
            return True
    return False


def parse_declarations(body: str) -> tuple[tuple[str, str], ...]:
    declarations: list[tuple[str, str]] = []
    for part in split_top_level(body, ";"):
        if not part:
            continue
        if ":" not in part:
            raise ValueError("CSS 声明格式无效")
        name, value = part.split(":", 1)
        name = name.strip().lower()
        value = value.strip()
        if not re.fullmatch(r"(?:--[a-z0-9_-]+|-?[a-z][a-z0-9-]*)", name):
            raise ValueError("CSS 声明格式无效")
        declarations.append((name, value))
    return tuple(declarations)


def parse_rules(cleaned: str) -> list[Rule]:
    result: list[Rule] = []
    order = 0

    def walk(start: int, end: int, media: str | None) -> None:
        nonlocal order
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = opening_brace(cleaned, cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                declarations = parse_declarations(body)
                for selector in split_selectors(prelude):
                    if not selector:
                        raise ValueError("selector 为空")
                    if not selector.startswith(SCOPE):
                        raise ValueError(f"越界 selector：{selector}")
                    if has_sibling_combinator(selector):
                        raise ValueError(f"禁止兄弟组合器：{selector}")
                    if len(selector) != len(SCOPE) and selector[len(SCOPE)] not in " .:#>[":
                        raise ValueError(f"越界 selector：{selector}")
                    if "*" in selector or "\\" in selector:
                        raise ValueError(f"不允许的 selector：{selector}")
                    if "::" in selector or PSEUDO_ELEMENT.search(selector):
                        raise ValueError(f"禁止伪元素：{selector}")
                    if GLOBAL_ELEMENT.search(selector) or UNSAFE_PSEUDO_GLOBAL.search(selector):
                        raise ValueError(f"selector 不得引用全局元素：{selector}")
                    for attribute in ATTRIBUTE_SELECTOR.findall(selector):
                        if attribute not in ALLOWED_ATTRIBUTES:
                            raise ValueError(f"属性 selector 未登记：{attribute}")
                    result.append(Rule(media, selector, declarations, order))
                    order += 1
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def color_problems(value: str) -> list[str]:
    if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
        return ["样式包含硬编码颜色"]
    stripped = value
    previous = None
    while previous != stripped:
        previous = stripped
        stripped = re.sub(r"var\([^()]*\)", " ", stripped)
    if COLOR_KEYWORD.search(stripped):
        return ["样式包含硬编码颜色"]
    return []


def declaration_problems(rules: list[Rule]) -> list[str]:
    problems: list[str] = []
    base_motion: dict[str, int] = {}
    reduced_motion: dict[str, int] = {}
    reduced_rule_count = 0
    for rule in rules:
        media = rule.media
        if media == REDUCED:
            reduced_rule_count += 1
        has_transition_duration = False
        for name, value in rule.declarations:
            normalized = norm(value)
            if name.startswith("--"):
                problems.append("禁止在切片内定义自定义属性")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value, re.I):
                if variable not in ALLOWED_VARS:
                    problems.append(f"未登记 CSS 变量：{variable}")
            problems.extend(color_problems(value))
            if media == REDUCED:
                if name in ("transition-duration", "animation-duration"):
                    if normalized != "0.01ms":
                        problems.append("减少动效时长必须精确为 0.01ms")
                    if name == "transition-duration":
                        has_transition_duration = True
                        reduced_motion[rule.selector] = rule.order
                else:
                    problems.append("减少动效只允许 transition-duration / animation-duration: 0.01ms")
                continue
            if not name.startswith(("transition", "animation")):
                continue
            if media == NARROW:
                problems.append("窄窗区块不得修改动效")
                continue
            if name == "transition":
                if normalized == "none":
                    problems.append("样式包含禁止的 transition: none")
                    continue
                layers = split_top_level(normalized, ",")
                if any(not layer for layer in layers):
                    problems.append("transition 声明不完整")
                if any(TIME_LITERAL.search(layer) for layer in layers):
                    problems.append("基础 transition 禁止硬编码动效时长")
                if any("var(--cpui-motion-" not in layer for layer in layers):
                    problems.append("transition 必须逐项使用 CPUI motion 令牌")
                base_motion[rule.selector] = rule.order
                continue
            if name.startswith("animation"):
                problems.append("基础样式禁止 animation")
                continue
            problems.append("基础样式只允许 transition 简写，禁止 transition-* 分项")
        if media == REDUCED and not has_transition_duration:
            problems.append("减少动效规则必须包含 transition-duration: 0.01ms")
    if base_motion and not reduced_rule_count:
        problems.append("缺少 prefers-reduced-motion: reduce 覆盖")
    for selector, base_order in sorted(base_motion.items()):
        reduced_order = reduced_motion.get(selector)
        if reduced_order is None:
            problems.append(f"基础动效缺少同名 reduced-motion 覆盖：{selector}")
        elif reduced_order <= base_order:
            problems.append(f"reduced-motion 覆盖必须位于基础动效之后：{selector}")
    for selector in sorted(reduced_motion):
        if selector not in base_motion and selector != SCOPE:
            problems.append(f"reduced-motion 含未映射 selector：{selector}")
    return problems


def contract_problems(rules: list[Rule]) -> list[str]:
    problems: list[str] = []
    base_rules = [rule for rule in rules if rule.media is None]
    selectors = {rule.selector for rule in base_rules}
    missing = sorted(REQUIRED_SELECTORS - selectors)
    if missing:
        problems.append("连接分区缺少必要 selector：" + "、".join(missing))
    declarations: dict[str, dict[str, str]] = {}
    for rule in base_rules:
        bucket = declarations.setdefault(rule.selector, {})
        for name, value in rule.declarations:
            bucket[name] = norm(value)
    for selector, expected in REQUIRED_DECLARATIONS.items():
        bucket = declarations.get(selector)
        if bucket is None:
            continue
        for prop, wanted in expected:
            if bucket.get(prop) != wanted:
                problems.append(f"关键声明缺失或被改写：{selector} {prop}")
    return problems


def style_problems(css: str) -> list[str]:
    try:
        source = strip_css_comments(css)
    except ValueError as error:
        return [str(error)]
    problems: list[str] = []
    if "\\" in source:
        problems.append("样式包含 CSS escape")
    for pattern, message in FORBIDDEN:
        if pattern.search(source):
            problems.append(message)
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return problems + [str(error)]
    problems.extend(declaration_problems(rules))
    problems.extend(contract_problems(rules))
    return problems


def connection_action_problems(cleaned: str) -> list[str]:
    literals = re.findall(r'data-connection-action="([^"]*)"', cleaned)
    dynamic = re.findall(r"data-connection-action=\{([^}]*)\}", cleaned)
    total = len(re.findall(r"\bdata-connection-action\b", cleaned))
    if (
        total != 4
        or len(literals) != 3
        or sorted(literals) != sorted(CONNECTION_ACTIONS)
        or dynamic != ["row.target"]
    ):
        return ["data-connection-action 字面量必须唯一并保持 reconnect / refresh / manual 与 row.target"]
    return []


def model_action_problems(cleaned: str) -> list[str]:
    literals = re.findall(r'data-model-action="([^"]*)"', cleaned)
    dynamic = re.findall(r"data-model-action=\{([^}]*)\}", cleaned)
    total = len(re.findall(r"\bdata-model-action\b", cleaned))
    if total != 4 or sorted(literals) != sorted(MODEL_ACTIONS) or dynamic:
        return ["data-model-action 字面量必须唯一并保持 reload / reset / restart / save"]
    return []


def component_validation(source: str) -> list[str]:
    try:
        cleaned = strip_ts_comments(source)
    except ValueError as error:
        return [str(error)]
    problems: list[str] = []
    if cleaned.count('import "../styles/connection.css";') != 1:
        problems.append("ConnectionSettings 必须且只能导入一次 connection.css")
    if 'return <div className="connection-surface">' not in cleaned:
        problems.append("根节点缺少 connection-surface 作用域 marker")
    if cleaned.count('className="connection-surface"') != 1:
        problems.append("connection-surface marker 必须唯一")
    problems.extend(connection_action_problems(cleaned))
    problems.extend(model_action_problems(cleaned))
    if len(re.findall(r"\bsetTimeout\s*\(", cleaned)) != 1:
        problems.append("既有轮询定时器数量发生变化")
    attributes = frozenset(re.findall(r"\bdata-[a-z][a-z0-9-]*\b", cleaned))
    if attributes != EXPECTED_DATA_ATTRIBUTES:
        problems.append("data-* 属性集合发生变化")
    missing = [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in cleaned]
    if missing:
        problems.append("ConnectionSettings 缺少契约片段：" + "、".join(missing))
    if cleaned.count('role="status"') < 8 or cleaned.count('role="alert"') < 5:
        problems.append("状态与告警播报语义减少")
    if 'aria-label="本地配置自检结果"' not in cleaned or 'aria-label="模型配置"' not in cleaned:
        problems.append("既有 ARIA 标签缺失")
    if INLINE_STYLE.search(cleaned):
        problems.append("ConnectionSettings 禁止内联样式")
    if any(pattern.search(cleaned) for pattern in RUNTIME_PATTERNS):
        problems.append("ConnectionSettings 出现未登记的运行时能力")
    return problems


def rejects_css(css: str) -> bool:
    return bool(style_problems(css))


def rejects_component(source: str) -> bool:
    return bool(component_validation(source))


def assert_css_rejected(css: str, expected: str, label: str) -> int:
    problems = style_problems(css)
    if not problems:
        raise ValueError(f"样式变异未拒绝：{label}")
    if expected not in "；".join(problems):
        raise ValueError(f"样式变异拒绝原因不符：{label}（{'；'.join(problems)}）")
    return 1


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        settings = read(SETTINGS)
        docs = read(DOCS)
        guide = read(GUIDE)
        cleaned_style = strip_css_comments(style)
        cleaned_component = strip_ts_comments(component)
        rules = parse_rules(cleaned_style)
        base_selectors = {rule.selector for rule in rules if rule.media is None}
        reduced_selectors = {rule.selector for rule in rules if rule.media == REDUCED}
        problems = style_problems(style)

        structures = 0
        structures += expect(cleaned_component.count('import "../styles/connection.css";') == 1, "connection.css 导入必须唯一")
        structures += expect('return <div className="connection-surface">' in cleaned_component, "connection-surface 根节点缺失")
        structures += expect(cleaned_component.count('className="connection-surface"') == 1, "connection-surface marker 必须唯一")
        structures += expect(len(re.findall(r"\bdata-connection-action\b", cleaned_component)) == 4, "data-connection-action 数量必须保持 4")
        structures += expect(not connection_action_problems(cleaned_component), "data-connection-action 字面量必须唯一")
        structures += expect(not model_action_problems(cleaned_component), "data-model-action 字面量必须唯一")
        structures += expect(
            frozenset(re.findall(r"\bdata-[a-z][a-z0-9-]*\b", cleaned_component)) == EXPECTED_DATA_ATTRIBUTES,
            "不得新增或删除 data-* 属性",
        )
        structures += expect(all(token in cleaned_style for token in REQUIRED_TOKENS), "CPUI token 不完整")
        structures += expect(REQUIRED_SELECTORS <= base_selectors, "连接分区缺少必要作用域 selector")
        structures += expect(len([rule for rule in rules if rule.media == NARROW]) >= 5, "缺少 640px 窄窗规则")
        structures += expect(
            SCOPE in reduced_selectors and len(reduced_selectors) >= 5,
            "缺少 reduced-motion 映射 selector",
        )
        structures += expect(not problems, "样式包含禁止的资源、颜色、变量、动效或作用域：" + "；".join(problems))
        structures += expect(not re.search(r"\.connection-[a-z-]+", settings), "settings.css 仍残留 connection-* 规则")
        structures += len(rules)

        behavior = 0
        behavior += expect(not component_validation(component), "ConnectionSettings 契约校验失败")
        behavior += expect(
            all(value in cleaned_component for value in (
                "shouldFocusConnectionAction",
                "actionFocus.current = null;",
                'data-connection-action="reconnect"',
                'data-connection-action="refresh"',
                'data-connection-action="manual"',
                "data-connection-action={row.target}",
            )),
            "连接动作焦点回执契约缺失",
        )
        behavior += expect(
            all(value in cleaned_component for value in (
                'data-model-action="reload"',
                'data-model-action="reset"',
                'data-model-action="restart"',
                'data-model-action="save"',
                "modelReloadFocus",
                "modelRestartArmed",
                "modelRestartNeedsConfirm",
                "modelRestartConfirmLabel(runningThreadCount)",
            )),
            "模型重载 / 重置 / 重启确认契约缺失",
        )
        behavior += expect(
            cleaned_component.count('role="status"') >= 8
            and cleaned_component.count('role="alert"') >= 5
            and 'role="note"' in cleaned_component
            and 'aria-label="本地配置自检结果"' in cleaned_component
            and 'aria-label="模型配置"' in cleaned_component,
            "状态 / 告警播报与 ARIA 契约缺失",
        )
        behavior += expect(
            all(value in cleaned_component for value in (
                "connection-account-notice",
                "connection-login-status",
                "loginActive(login)",
                "loginError",
            )),
            "登录状态区分契约缺失",
        )
        behavior += expect(
            not any(pattern.search(cleaned_component) for pattern in RUNTIME_PATTERNS),
            "ConnectionSettings 新增危险运行时能力",
        )
        behavior += expect("connection-surface" in guide and "连接与模型配置分区" in guide, "桌面指南缺少连接分区视觉说明")
        behavior += expect(not color_problems("color-mix(in srgb, var(--cpui-muted) 10%, var(--cpui-surface))"), "color-mix 被误判为硬编码颜色")
        behavior += expect(not component_validation(component + "\n// fetch(\"/x\")\n"), "注释内的运行时能力被误判")

        primary_block = (
            ".connection-surface .connection-check-controls .settings-button.is-primary {\n"
            "  border-color: var(--cpui-foreground);\n"
            "  background: var(--cpui-foreground);\n"
            "  color: var(--cpui-background);\n"
            "}"
        )
        alert_block = (
            ".connection-surface .connection-login-status[role=\"alert\"] {\n"
            "  color: var(--cpui-danger);\n"
            "}"
        )
        account_block = (
            ".connection-surface .connection-account-notice {\n"
            "  margin-top: var(--cpui-space-3);\n"
            "  padding: var(--cpui-space-3);\n"
            "  border: 1px solid var(--cpui-border);\n"
            "  border-left: 3px solid var(--cpui-success);\n"
            "  border-radius: var(--radius-md);\n"
            "  background: var(--cpui-surface);\n"
            "  color: var(--cpui-muted);\n"
            "  font-size: 12px;\n"
            "  line-height: 1.65;\n"
            "}"
        )
        reduced_header, reduced_sep, reduced_tail = style.partition(REDUCED)
        reduced_moved = reduced_sep + reduced_tail + "\n" + reduced_header
        css_mutations = (
            (style + "\nbody { color: var(--cpui-foreground); }", "越界 selector", "body 越界 selector 未拒绝"),
            (style.replace(SCOPE, SCOPE + "-evil", 1), "越界 selector", "作用域前缀变形未拒绝"),
            (style.replace("var(--cpui-border)", "var(--text-main)", 1), "未登记 CSS 变量", "旧主题变量未拒绝"),
            (style + "\n.connection-surface .x { color: #fff; }", "硬编码颜色", "硬编码 hex 颜色未拒绝"),
            (style + "\n.connection-surface .x { color: rgb(0 0 0); }", "硬编码颜色", "硬编码 rgb 颜色未拒绝"),
            (style + "\n.connection-surface .x { color: red; }", "硬编码颜色", "命名颜色未拒绝"),
            (style + "\n.connection-surface .x { color: CanvasText; }", "硬编码颜色", "系统颜色未拒绝"),
            (style + "\n.connection-surface .x { background: ButtonFace; }", "硬编码颜色", "ButtonFace 系统颜色未拒绝"),
            (style + "\n.connection-surface .x { color: fuchsia; }", "硬编码颜色", "扩展命名颜色未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-foreground) !important; }", "important", "important 未拒绝"),
            (style + "\n@import url(\"evil.css\");", "at-rule", "@import 未拒绝"),
            (style + "\n.connection-surface .x { background: url(evil.png); }", "外部资源", "外部资源未拒绝"),
            (style + "\n.connection-surface .x { background-image: image-set(url(a) 1x); }", "image-set", "image-set 未拒绝"),
            (style + "\n.connection-surface .x { background-image: -webkit-image-set(url(a) 1x); }", "image-set", "-webkit-image-set 未拒绝"),
            (style + "\n.connection-surface * { color: var(--cpui-foreground); }", "不允许的 selector", "通配 selector 未拒绝"),
            (style + "\n@media (min-width: 700px) { .connection-surface { color: var(--cpui-muted); } }", "at-rule", "未登记媒体查询未拒绝"),
            (style + "\n@supports (display: grid) { .connection-surface { color: var(--cpui-muted); } }", "at-rule", "@supports 未拒绝"),
            (style + "\n@keyframes spin { from { opacity: 0; } to { opacity: 1; } }", "at-rule", "@keyframes 未拒绝"),
            (style + "\n@media (max-width: 640px) { @media (prefers-reduced-motion: reduce) { .connection-surface { color: var(--cpui-muted); } } }", "at-rule", "嵌套媒体查询未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-evil); }", "未登记 CSS 变量", "未登记 CPUI 令牌未拒绝"),
            (style + "\n.connection-surface .x { content: \"x\"; }", "content", "content 声明未拒绝"),
            (style + "\n.connection-surface .x { color: attr(data-color); }", "attr", "attr() 未拒绝"),
            (style + "\n.connection-surface .x, body { color: var(--cpui-muted); }", "越界 selector", "逗号带出作用域未拒绝"),
            (style.replace("0.01ms", "0.02ms", 1), "0.01ms", "减少动效时长被改写未拒绝"),
            (style.replace("0.01ms", "0.01s", 1), "0.01ms", "减少动效 0.01s 未拒绝"),
            (style.replace("    transition-duration: 0.01ms;\n", "", 1), "减少动效", "reduced transition-duration 被删除未拒绝"),
            (style.replace("    animation-duration: 0.01ms;\n", "    color: var(--cpui-muted);\n    animation-duration: 0.01ms;\n", 1), "减少动效", "reduced 规则新增非动效声明未拒绝"),
            (style.replace("  .connection-surface .settings-badge,\n", "", 1), "reduced-motion", "reduced selector 映射缺失未拒绝"),
            (style.replace(
                "  .connection-surface .settings-button,\n  .connection-surface .settings-select,",
                "  .connection-surface .settings-note,\n  .connection-surface .settings-button,\n  .connection-surface .settings-select,",
                1,
            ), "reduced-motion", "reduced 新增未映射 selector 未拒绝"),
            (reduced_moved, "reduced-motion", "reduced 规则位于基础动效之前未拒绝"),
            (style + "\n.connection-surface .x { transition: none; }", "transition: none", "transition none 未拒绝"),
            (style + "\n.connection-surface .x { transition: opacity 0.2s; }", "动效时长", "硬编码 0.2s 动效未拒绝"),
            (style + "\n.connection-surface .x { transition: opacity 200ms var(--cpui-motion-fast); }", "动效时长", "硬编码 200ms 动效未拒绝"),
            (style + "\n.connection-surface .x { transition: opacity 0s, color var(--cpui-motion-fast); }", "动效时长", "混合零时长动效未拒绝"),
            (style + "\n.connection-surface .x { transition-duration: var(--cpui-motion-fast); }", "transition 简写", "基础 transition 分项未拒绝"),
            (style + "\n.connection-surface .x\\y { color: var(--cpui-muted); }", "CSS escape", "CSS escape 未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-muted); .y { color: var(--cpui-muted); } }", "嵌套", "嵌套规则未拒绝"),
            (style + "\n.connection-surface .settings-badge + .settings-button { color: var(--cpui-muted); }", "兄弟组合器", "相邻兄弟组合器未拒绝"),
            (style + "\n.connection-surface .settings-badge ~ .settings-button { color: var(--cpui-muted); }", "兄弟组合器", "通用兄弟组合器未拒绝"),
            (style + "\n.connection-surface .x:before { color: var(--cpui-muted); }", "伪元素", "单冒号 :before 未拒绝"),
            (style + "\n.connection-surface .x:after { color: var(--cpui-muted); }", "伪元素", "单冒号 :after 未拒绝"),
            (style + "\n.connection-surface .x:first-line { color: var(--cpui-muted); }", "伪元素", "单冒号 :first-line 未拒绝"),
            (style + "\n.connection-surface .x::before { color: var(--cpui-muted); }", "伪元素", "双冒号伪元素未拒绝"),
            (style + "\n.connection-surface [data-x] { color: var(--cpui-muted); }", "属性 selector", "未登记属性 selector 未拒绝"),
            (style + "\n.connection-surface :is(body) { color: var(--cpui-muted); }", "全局元素", ":is(body) 未拒绝"),
            (style + "\n.connection-surface .x { color: r/*x*/ed; }", "硬编码颜色", "注释拆分颜色关键字未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-/*x*/evil); }", "未登记 CSS 变量", "注释拆分变量名未拒绝"),
            (style + "\n.connection-surface .x { transition: opacity 0/*x*/s; }", "动效时长", "注释拆分动效时长未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-muted) !/*x*/important; }", "important", "注释拆分 important 未拒绝"),
            (style + "\n/*", "注释未闭合", "未闭合样式注释未拒绝"),
            (style.replace(
                ".connection-surface .connection-account-notice {\n",
                ".connection-surface .connection-account-notice-evil {\n",
                1,
            ), "缺少必要 selector", "关键 selector 被删除未拒绝"),
            (style.replace(primary_block, primary_block.replace(
                "background: var(--cpui-foreground);\n  color: var(--cpui-background);",
                "background: var(--cpui-surface);\n  color: var(--cpui-foreground);",
            ), 1), "关键声明", "主按钮反色对比度被改写未拒绝"),
            (style + "\n.connection-surface .connection-check-controls .settings-button.is-primary { background: var(--cpui-surface); color: var(--cpui-foreground); }", "关键声明", "主按钮被后置规则覆盖未拒绝"),
            (style.replace(alert_block, alert_block.replace("var(--cpui-danger)", "var(--cpui-foreground)"), 1), "关键声明", "告警文字颜色被改写未拒绝"),
            (style.replace(account_block, account_block.replace(
                "border-left: 3px solid var(--cpui-success);",
                "border-left: 3px solid var(--cpui-border);",
            ), 1), "关键声明", "账户提示左边框语义颜色被改写未拒绝"),
            (style.replace(
                "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
                "outline: var(--cpui-muted);",
                1,
            ), "关键声明", "焦点环声明被改写未拒绝"),
            (style.replace(
                "color: var(--cpui-success);\n}\n\n.connection-surface .settings-button {",
                "color: var(--cpui-foreground);\n}\n\n.connection-surface .settings-button {",
                1,
            ), "关键声明", "已连接徽标颜色被改写未拒绝"),
        )
        for mutated, expected, message in css_mutations:
            if mutated == style:
                raise ValueError(f"行为变异未生效：{message}")
            behavior += assert_css_rejected(mutated, expected, message)

        for mutate, message in COMPONENT_MUTATIONS:
            behavior += expect(rejects_component(mutate(component)), message)

        extra_component_mutations = (
            (lambda text: text + '\nconst dupConn = <button data-connection-action="reconnect" />;\n',
             "重复连接动作未拒绝"),
            (lambda text: text.replace("data-connection-action={row.target}", "data-connection-action={row.other}"),
             "连接动态 action 被改写未拒绝"),
            (lambda text: text + '\nconst dupModel = <button data-model-action="save" />;\n',
             "重复模型动作未拒绝"),
            (lambda text: text + '\nconst dynModel = <button data-model-action={state.action} />;\n',
             "模型动态 action 未拒绝"),
            (lambda text: text.replace('data-model-action="reload"', 'data-model-action="reload2"', 1),
             "未知模型动作未拒绝"),
            (lambda text: text + '\nconst styled = <div style={{ color: "red" }} />;\n',
             "JSX 内联 style 未拒绝"),
            (lambda text: text + '\nelement.setAttribute("style", "color: red");\n',
             "setAttribute style 未拒绝"),
            (lambda text: text + '\nelement.style.color = "red";\n',
             "DOM style 写入未拒绝"),
            (lambda text: text + "\nconst broken = /*\n", "未闭合组件注释未拒绝"),
        )
        for mutate, message in extra_component_mutations:
            mutated = mutate(component)
            if mutated == component:
                raise ValueError(f"行为变异未生效：{message}")
            behavior += expect(rejects_component(mutated), message)

        runtime_mutations = (
            'const a = fetch("/x");',
            'const a = new XMLHttpRequest();',
            'const a = new WebSocket("wss://example.test");',
            'const a = new EventSource("https://example.test");',
            "setInterval(() => {}, 1);",
            "setTimeout(() => {}, 1);",
            "queueMicrotask(() => {});",
            "requestAnimationFrame(() => {});",
            "requestIdleCallback(() => {});",
            'ipcRenderer.invoke("x");',
            'window.require("fs");',
            'require("fs");',
            'window["boss"];',
            'globalThis["boss"];',
            'window["require"]("fs");',
            'globalThis["setTimeout"](() => {}, 1);',
            'window["fetch"]("/x");',
            'postMessage("x");',
            "document.cookie;",
            'document["cookie"];',
            'localStorage.getItem("x");',
            'sessionStorage.getItem("x");',
            'indexedDB.open("x");',
            'navigator.clipboard.writeText("x");',
            'navigator["clipboard"].writeText("x");',
            'document.getElementById("x");',
            'document.querySelector("x");',
            'document.createElement("div");',
            "new DOMParser();",
            'element.innerHTML = "x";',
            'element.outerHTML = "x";',
            'element.insertAdjacentHTML("beforeend", "x");',
            'const html = { dangerouslySetInnerHTML: { __html: "x" } };',
            'eval("x");',
            'new Function("return 1");',
            'import("x");',
            'window/*x*/["boss"];',
            "document/*x*/.cookie;",
            'eval/*x*/("x");',
            "set/*x*/Timeout(() => {}, 1);",
        )
        for fragment in runtime_mutations:
            mutated = component + "\n" + fragment + "\n"
            behavior += expect(rejects_component(mutated), f"运行时变异未拒绝：{fragment}")

        require_documented_counts(docs, str(DOCS.relative_to(ROOT)), SCRIPT, structures, behavior)
    except (OSError, ValueError) as error:
        print(f"ConnectionSettings visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ConnectionSettings visual: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
