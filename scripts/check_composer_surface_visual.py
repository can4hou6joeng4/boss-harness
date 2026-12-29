#!/usr/bin/env python3
"""核对主输入区的 CPUI 纯视觉切片与既有提交/停止/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/Composer.tsx"
ATTACHMENTS = "apps/desktop/src/renderer/src/shell/ComposerAttachments.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/composer-surface-visual.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
APP = "apps/desktop/src/renderer/src/styles/app.css"
MENUS = "apps/desktop/src/renderer/src/styles/composer-menus.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".composer-cpui-surface"
COMPONENT_FRAGMENTS = (
    'import "../styles/composer-surface-visual.css";', 'composer-surface composer-cpui-surface',
    'className="composer-drop-hint"', 'className="attachment-list"',
    'className="composer-skill-chips"', 'className="composer-queue-mode"',
    'className="composer-controls"', 'className="composer-control-left"',
    'className="composer-control-right"', 'className="composer-submit"',
    'className="composer-stop"', 'className={`permission-button ',
    'className={`composer-model', 'className="composer-notice"',
)
REQUIRED_TOKENS = (
    "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent",
    "--cpui-background", "--cpui-warning", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-motion-fast",
)
FORBIDDEN_STYLE_PATTERNS = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"@font-face\b", re.I), "样式声明外部字体"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "样式使用 none 关闭动效"),
    (re.compile(r"\b(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:s|ms)\b", re.I), "样式使用零时长动效"),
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
REDUCED_MEDIA = re.compile(r"^@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)$", re.I)
NARROW_MEDIA = re.compile(r"^@media\s*\(\s*max-width\s*:\s*640px\s*\)$", re.I)
COMPOSER_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (max-width: 699px)",
    "@media (max-width: 899px)",
    "@media (prefers-reduced-motion: reduce)",
))
NEAR_ZERO_DURATION = re.compile(r"(?:^|;)\s*(?:transition|animation)-duration\s*:\s*0\.01ms\s*(?:;|$)", re.I)
SCOPE_PATTERN = re.compile(rf"^{re.escape(SCOPE)}(?=$|[\s.:#>+~])")
FORBIDDEN_RUNTIME = (
    (re.compile(r"\bfetch\s*\(", re.I), "fetch"),
    (re.compile(r"\b(?:ipcRenderer|window\.boss|window\.require)\b", re.I), "IPC / window bridge"),
    (re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\b(?:XMLHttpRequest|WebSocket|EventSource)\b", re.I), "network runtime"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"\b(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)\b", re.I), "HTML injection"),
    (re.compile(r"\bdocument\.cookie\b", re.I), "document cookie"),
    (re.compile(r"\b(?:document\.(?:querySelector(?:All)?|createElement|write|open)|window\.document)\b", re.I), "DOM query / mutation"),
)

def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def without_ts_comments(source: str) -> str:
    result: list[str] = []; index = 0; quote = ""
    while index < len(source):
        char = source[index]; following = source[index + 1] if index + 1 < len(source) else ""
        if quote:
            result.append(char)
            if char == "\\" and index + 1 < len(source): result.append(following); index += 2; continue
            if char == quote: quote = ""
            index += 1; continue
        if char in ("'", '"', "`"): quote = char; result.append(char); index += 1; continue
        if char == "/" and following == "/":
            index += 2
            while index < len(source) and source[index] != "\n": index += 1
            continue
        if char == "/" and following == "*":
            index += 2
            while index + 1 < len(source) and source[index:index + 2] != "*/": index += 1
            index += 2; continue
        result.append(char); index += 1
    return "".join(result)

def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []; depth = 0; buffer: list[str] = []
    for char in prelude:
        if char == "(": depth += 1
        elif char == ")": depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip()); buffer = []; continue
        buffer.append(char)
    selectors.append("".join(buffer).strip()); return selectors

def rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def parse(source: str, contexts: tuple[str, ...]) -> None:
        index = 0; buffer: list[str] = []
        while index < len(source):
            char = source[index]
            if char == "{":
                prelude = "".join(buffer).strip(); buffer = []; depth = 1; end = index + 1
                while end < len(source) and depth:
                    if source[end] == "{": depth += 1
                    elif source[end] == "}": depth -= 1
                    end += 1
                if depth: raise ValueError("样式花括号不匹配")
                body = source[index + 1:end - 1]
                if prelude.startswith("@"):
                    if prelude.split(None, 1)[0].lower() != "@media": raise ValueError(f"发现不允许的 at-rule：{prelude}")
                    parse(body, contexts + (re.sub(r"\s+", " ", prelude),))
                else:
                    selectors = split_selectors(prelude)
                    if not selectors or any(not selector or SCOPE_PATTERN.match(selector) is None for selector in selectors): raise ValueError(f"发现未作用域选择器：{prelude}")
                    if any("*" in selector for selector in selectors): raise ValueError(f"发现通配选择器：{prelude}")
                    if "{" in body or "}" in body: raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                    result.append((prelude, body, contexts))
                index = end; continue
            if char == "}": raise ValueError("样式花括号不匹配")
            buffer.append(char); index += 1
        if "".join(buffer).strip(): raise ValueError("样式存在未闭合内容")
    parse(css, ()); return result

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def declaration_colors(parsed: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    found: list[str] = []
    for prelude, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value) or ({word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS): found.append(prelude); break
    return found

def forbidden_problems(text: str) -> list[str]: return [message for pattern, message in FORBIDDEN_STYLE_PATTERNS if pattern.search(text)]
def attr_problems(text: str) -> list[str]:
    occurrences = list(re.finditer(r"content\s*:\s*attr\s*\(", text, re.I))
    if not occurrences: return []
    allowed = re.compile(
        r"\.composer-cpui-surface \.composer-skills-trigger\[data-count\]::after\s*\{[^}]*content\s*:\s*attr\s*\(\s*data-count\s*\)",
        re.I | re.S,
    )
    return [] if len(occurrences) == 1 and allowed.search(text) else ["样式包含未登记 attr() 内容注入"]
def runtime_problems(text: str) -> list[str]: return [message for pattern, message in FORBIDDEN_RUNTIME if pattern.search(text)]
def rules_for_media(parsed, pattern): return [rule for rule in parsed if any(pattern.match(context) for context in rule[2])]

MIGRATED_DECLARATIONS = (
    (".composer-cpui-surface .attachment-list", "display: flex;"),
    (".composer-cpui-surface .attachment-list", "gap: 6px;"),
    (".composer-cpui-surface .attachment-list", "flex-wrap: wrap;"),
    (".composer-cpui-surface .attachment-list", "padding: 0 6px 10px;"),
    (".composer-cpui-surface .attachment-chip", "display: flex;"),
    (".composer-cpui-surface .attachment-chip", "align-items: center;"),
    (".composer-cpui-surface .attachment-chip", "gap: 7px;"),
    (".composer-cpui-surface .attachment-chip", "max-width: 250px;"),
    (".composer-cpui-surface .attachment-chip", "padding: 7px 9px;"),
    (".composer-cpui-surface .attachment-chip", "font-size: 11px;"),
    (".composer-cpui-surface .attachment-chip span", "overflow: hidden;"),
    (".composer-cpui-surface .attachment-chip span", "text-overflow: ellipsis;"),
    (".composer-cpui-surface .attachment-chip span", "white-space: nowrap;"),
    (".composer-cpui-surface .attachment-chip small", "display: block;"),
    (".composer-cpui-surface .attachment-chip small", "margin-top: 2px;"),
    (".composer-cpui-surface .attachment-chip small", "font-size: 9px;"),
    (".composer-cpui-surface .attachment-chip button", "border: 0;"),
    (".composer-cpui-surface .attachment-chip button", "background: transparent;"),
    (".composer-cpui-surface .attachment-chip button", "display: flex;"),
    (".composer-cpui-surface .attachment-chip button", "cursor: pointer;"),
    (".composer-cpui-surface .attachment-chip button:disabled", "opacity: .45;"),
    (".composer-cpui-surface .attachment-chip button:disabled", "cursor: default;"),
    (".composer-cpui-surface .composer-skill-chips", "display: flex;"),
    (".composer-cpui-surface .composer-skill-chips", "gap: 6px;"),
    (".composer-cpui-surface .composer-skill-chips", "flex-wrap: wrap;"),
    (".composer-cpui-surface .composer-skill-chips", "padding: 0 6px 8px;"),
    (".composer-cpui-surface .composer-skill-chip", "display: inline-flex;"),
    (".composer-cpui-surface .composer-skill-chip", "align-items: center;"),
    (".composer-cpui-surface .composer-skill-chip", "gap: 5px;"),
    (".composer-cpui-surface .composer-skill-chip", "max-width: 240px;"),
    (".composer-cpui-surface .composer-skill-chip", "padding: 4px 7px;"),
    (".composer-cpui-surface .composer-skill-chip", "font-size: 11px;"),
    (".composer-cpui-surface .composer-skill-chip > span", "overflow: hidden;"),
    (".composer-cpui-surface .composer-skill-chip > span", "text-overflow: ellipsis;"),
    (".composer-cpui-surface .composer-skill-chip > span", "white-space: nowrap;"),
    (".composer-cpui-surface .composer-skill-chip button", "display: flex;"),
    (".composer-cpui-surface .composer-skill-chip button", "border: 0;"),
    (".composer-cpui-surface .composer-skill-chip button", "padding: 0;"),
    (".composer-cpui-surface .composer-skill-chip button", "background: transparent;"),
    (".composer-cpui-surface .composer-skill-chip button", "cursor: pointer;"),
    (".composer-cpui-surface .composer-skill-chip button:disabled", "opacity: .45;"),
    (".composer-cpui-surface .composer-skill-chip button:disabled", "cursor: default;"),
)
COMPOSER_MENU_DECLARATIONS = (
    (".composer-cpui-surface .composer-mode", "display: flex;"),
    (".composer-cpui-surface .composer-mode", "align-items: center;"),
    (".composer-cpui-surface .composer-mode", "color: var(--cpui-muted);"),
    (".composer-cpui-surface .composer-skills-trigger", "flex: 0 0 auto;"),
    (".composer-cpui-surface .composer-skills-trigger[data-count]", "position: relative;"),
    (".composer-cpui-surface .composer-menu-retry", "text-decoration: underline;"),
    (".composer-cpui-surface.composer-drop-active", "border-color: var(--cpui-muted);"),
    (".composer-cpui-surface .composer-drop-hint", "position: absolute;"),
    (".composer-cpui-surface .composer-drop-hint", "pointer-events: none;"),
)
LEGACY_REPLICA_SELECTORS = (".attachment-list", ".attachment-chip", ".composer-skill-chips", ".composer-skill-chip")
DEAD_PERMISSION_SELECTOR = ".permission-button.full-access"
DEAD_PERMISSION_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])\.permission-button\.full-access(?![A-Za-z0-9_-])")
LEGACY_MENU_SELECTORS = (
    ".attachment-chip small", ".composer-mode", ".composer-skills-trigger", ".composer-menu-retry",
    ".composer-drop-active", ".composer-drop-hint",
)
NOTICE_DECLARATIONS = (
    (".composer-cpui-surface .composer-notice", "margin: 7px 5px 0;"),
    (".composer-cpui-surface .composer-notice", "color: var(--cpui-warning);"),
    (".composer-cpui-surface .composer-notice", "font-size: 11px;"),
    (".composer-cpui-surface .composer-notice-actions", "display: flex;"),
    (".composer-cpui-surface .composer-notice-actions", "align-items: center;"),
    (".composer-cpui-surface .composer-notice-actions", "flex-wrap: wrap;"),
    (".composer-cpui-surface .composer-notice-actions", "gap: 6px 14px;"),
    (".composer-cpui-surface .composer-notice-actions", "margin: 7px 5px 0;"),
    (".composer-cpui-surface .composer-notice-actions", "color: var(--cpui-warning);"),
    (".composer-cpui-surface .composer-notice-actions", "font-size: 11px;"),
    (".composer-cpui-surface .composer-notice-actions button", "padding: 0;"),
    (".composer-cpui-surface .composer-notice-actions button", "border: 0;"),
    (".composer-cpui-surface .composer-notice-actions button", "background: transparent;"),
    (".composer-cpui-surface .composer-notice-actions button", "color: var(--cpui-foreground);"),
    (".composer-cpui-surface .composer-notice-actions button", "font: inherit;"),
    (".composer-cpui-surface .composer-notice-actions button", "text-decoration: underline;"),
    (".composer-cpui-surface .composer-notice-actions button", "cursor: pointer;"),
    (".composer-cpui-surface .composer-notice-actions button:hover", "color: var(--cpui-accent);"),
    (".composer-cpui-surface .composer-notice-actions button:disabled", "color: var(--cpui-muted);"),
    (".composer-cpui-surface .composer-notice-actions button:disabled", "text-decoration: none;"),
    (".composer-cpui-surface .composer-notice-actions button:disabled", "cursor: default;"),
    (".composer-cpui-surface .composer-notice-actions button:focus-visible", "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);"),
    (".composer-cpui-surface .composer-notice-actions button:focus-visible", "outline-offset: var(--cpui-focus-ring-offset);"),
)
NOTICE_TOKENS = ("composer-notice", "composer-notice-actions")
CORE_DECLARATIONS = (
    (".composer-cpui-surface", "width: 100%;"),
    (".composer-cpui-surface", "position: relative;"),
    (".composer-cpui-surface", "background: var(--cpui-surface);"),
    (".composer-cpui-surface", "border-radius: var(--radius-3xl);"),
    (".composer-cpui-surface", "box-shadow: var(--elevation-composer);"),
    (".composer-cpui-surface", "padding: 12px 10px 8px;"),
    (".composer-cpui-surface > textarea", "resize: none;"),
    (".composer-cpui-surface > textarea", "min-height: 52px;"),
    (".composer-cpui-surface > textarea", "max-height: 180px;"),
    (".composer-cpui-surface .composer-controls", "justify-content: space-between;"),
    (".composer-cpui-surface .composer-control-left", "min-width: 0;"),
    (".composer-cpui-surface .composer-control-right", "min-width: 0;"),
    (".composer-cpui-surface .composer-queue-mode", "margin: 0 6px 8px;"),
    (".composer-cpui-surface .composer-queue-mode button", "min-height: 28px;"),
    (".composer-cpui-surface .composer-icon", "width: 30px;"),
    (".composer-cpui-surface .permission-button", "white-space: nowrap;"),
    (".composer-cpui-surface .composer-model", "max-width: 220px;"),
    (".composer-cpui-surface .composer-submit", "border-radius: var(--radius-full);"),
    (".composer-cpui-surface .composer-stop", "border: 1px solid var(--cpui-border);"),
    (".composer-cpui-surface.home-composer", "padding-top: 15px;"),
)
RESPONSIVE_DECLARATIONS = (
    ("@media (max-width: 899px)", ".composer-cpui-surface .composer-model", "max-width: 135px;"),
    ("@media (max-width: 699px)", ".composer-cpui-surface .composer-model", "max-width: 100px;"),
    ("@media (max-width: 699px)", ".composer-cpui-surface .composer-model", "font-size: 10px;"),
    ("@media (max-width: 699px)", ".composer-cpui-surface .composer-control-right", "gap: 0;"),
    ("@media (max-width: 699px)", ".composer-cpui-surface .permission-button", "gap: 3px;"),
    ("@media (max-width: 699px)", ".composer-cpui-surface .permission-button", "font-size: 10px;"),
)
CORE_COMPAT_RULES = (
    (r"^\s*\.composer-surface\s*\{", ".composer-surface"),
    (r"^\s*\.composer-surface\s*>\s*textarea\s*\{", ".composer-surface>textarea"),
    (r"^\s*\.home-composer\s*\{", ".home-composer"),
    (r"^\s*\.composer-controls\s*\{", ".composer-controls"),
    (r"^\s*\.composer-control-left\s*,\s*\.composer-control-right\s*\{", "composer control groups"),
    (r"^\s*\.composer-queue-mode\s*\{", ".composer-queue-mode"),
    (r"^\s*\.composer-icon\s*\{", ".composer-icon"),
    (r"^\s*\.permission-button\s*,\s*\.composer-model\s*\{", "permission/model buttons"),
    (r"^\s*\.composer-submit\s*\{", ".composer-submit"),
    (r"^\s*\.composer-stop\s*\{", ".composer-stop"),
)
COMPAT_DECLARATIONS = {
    ".composer-surface": (
        "width: 100%;", "position: relative;", "background: var(--composer-bg);",
        "border-radius: 28px;", "border: 1px solid var(--composer-border);",
        "box-shadow: var(--elevation-composer);", "padding: 12px 10px 8px;",
        "flex-shrink: 0;", "transition: border-color var(--transition-fast);",
    ),
    ".composer-control-left, .composer-control-right": (
        "display: flex;", "align-items: center;", "gap: 4px;", "min-width: 0;",
    ),
}
CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.S)
NOTICE_CLASS = re.compile(r"\.(?:composer-notice-actions|composer-notice)(?![A-Za-z0-9_-])")
CLASS_ATTRIBUTE = re.compile(r"\[\s*class\s*(?:[*~^$|]?=)\s*(?:\"([^\"]*)\"|'([^']*)'|([^\]]+))\]", re.I)

def css_unescape(text: str) -> str:
    def decode(match: re.Match[str]) -> str:
        hex_digits = match.group(1)
        if hex_digits is not None:
            try:
                return chr(int(hex_digits, 16))
            except (ValueError, OverflowError):
                return "\ufffd"
        escaped = match.group(2)
        return "" if escaped == "\n" else escaped
    return CSS_ESCAPE.sub(decode, text)

def selector_preludes(css: str) -> list[str]:
    preludes: list[str] = []
    def parse(source: str) -> None:
        index = 0; buffer: list[str] = []; quote = ""
        while index < len(source):
            char = source[index]
            if quote:
                buffer.append(char)
                if char == "\\" and index + 1 < len(source):
                    buffer.append(source[index + 1]); index += 2; continue
                if char == quote: quote = ""
                index += 1; continue
            if char in ("'", '"'):
                quote = char; buffer.append(char); index += 1; continue
            if char == "{":
                prelude = "".join(buffer).strip(); buffer = []
                depth = 1; end = index + 1; inner_quote = ""
                while end < len(source) and depth:
                    current = source[end]
                    if inner_quote:
                        if current == "\\": end += 2; continue
                        if current == inner_quote: inner_quote = ""
                        end += 1; continue
                    if current in ("'", '"'): inner_quote = current
                    elif current == "{": depth += 1
                    elif current == "}": depth -= 1
                    end += 1
                body = source[index + 1:end - 1]
                if prelude.startswith("@"): parse(body)
                elif prelude: preludes.append(prelude)
                index = end; continue
            buffer.append(char); index += 1
    parse(css)
    return preludes

def legacy_notice_problems(replica_css: str) -> list[str]:
    problems: list[str] = []
    for prelude in selector_preludes(without_comments(replica_css)):
        normalized = css_unescape(prelude)
        if NOTICE_CLASS.search(normalized):
            problems.append(prelude); continue
        for match in CLASS_ATTRIBUTE.finditer(normalized):
            value = next(group for group in match.groups() if group is not None)
            if any(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(token) + r"(?![A-Za-z0-9_-])", value) for token in NOTICE_TOKENS):
                problems.append(prelude); break
    return problems

def compat_rules(replica_css: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    source = without_comments(replica_css)
    index = 0
    start = 0
    quote = ""
    while index < len(source):
        char = source[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", "\""):
            quote = char
            index += 1
            continue
        if char != "{":
            index += 1
            continue
        prelude = source[start:index].strip()
        depth = 1
        cursor = index + 1
        body_quote = ""
        while cursor < len(source) and depth:
            current = source[cursor]
            if body_quote:
                if current == "\\":
                    cursor += 2
                    continue
                if current == body_quote:
                    body_quote = ""
            elif current in ("'", "\""):
                body_quote = current
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
            cursor += 1
        if depth:
            raise ValueError("replica.css 兼容规则花括号不匹配")
        body = source[index + 1:cursor - 1]
        if prelude and not prelude.startswith("@"):
            result.append((prelude, body))
        index = cursor
        start = cursor
    return result

def normalize_compat_selector(selector: str) -> str:
    normalized = re.sub(r"\s+", " ", selector.strip())
    normalized = re.sub(r"\s*([>,])\s*", r"\1", normalized)
    return normalized

def compat_declarations(body: str) -> set[str]:
    chunks: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote = ""
    for char in body:
        if quote:
            if char == "\\":
                buffer.append(char)
                continue
            if char == quote:
                quote = ""
        elif char in ("'", "\""):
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
    declarations: set[str] = set()
    for chunk in chunks:
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        declarations.add(f"{name.strip().lower()}: {value.strip()};")
    return declarations

def compat_geometry_problems(replica_css: str) -> list[str]:
    found = {normalize_compat_selector(prelude): compat_declarations(body) for prelude, body in compat_rules(replica_css)}
    problems: list[str] = []
    for selector, required in COMPAT_DECLARATIONS.items():
        normalized = normalize_compat_selector(selector)
        actual = found.get(normalized)
        if actual is None:
            problems.append(f"replica.css 核心兼容规则缺失：{selector}")
            continue
        for declaration in required:
            if declaration not in actual:
                problems.append(f"replica.css 核心兼容声明缺失：{selector} / {declaration}")
    return problems

def dead_permission_problems(style: str, replica_css: str) -> list[str]:
    problems: list[str] = []
    for source_name, source in ((STYLE, style), (REPLICA, replica_css)):
        for prelude in selector_preludes(without_comments(source)):
            if DEAD_PERMISSION_PATTERN.search(css_unescape(prelude)):
                problems.append(f"{source_name} 仍保留 dead selector：{DEAD_PERMISSION_SELECTOR}")
    return problems

def core_geometry_problems(style: str, replica_css: str) -> list[str]:
    problems: list[str] = []
    parsed = rules(without_comments(style))
    for selector, declaration in CORE_DECLARATIONS:
        if not any(selector in split_selectors(prelude) and declaration in body for prelude, body, _ in parsed):
            problems.append(f"核心迁移声明缺失：{selector} / {declaration}")
    problems.extend(compat_geometry_problems(replica_css))
    for media, selector, declaration in RESPONSIVE_DECLARATIONS:
        if not re.search(rf"{re.escape(media)}\s*\{{.*?{re.escape(selector)}\s*\{{[^}}]*{re.escape(declaration)}", style, re.S):
            problems.append(f"响应式迁移声明缺失：{media} / {selector} / {declaration}")
    return problems

def migration_problems(style: str, replica: str, menus: str, app: str) -> list[str]:
    problems: list[str] = []
    if (ROOT / MENUS).exists(): problems.append("composer-menus.css 文件仍存在")
    if any(selector in replica for selector in LEGACY_REPLICA_SELECTORS):
        problems.append("replica.css 仍保留附件/技能旧选择器")
    if legacy_notice_problems(replica):
        problems.append("replica.css 仍保留 Composer notice 旧选择器")
    if legacy_notice_problems(app):
        problems.append("app.css 仍保留 Composer notice 旧选择器")
    problems.extend(dead_permission_problems(style, replica))
    if any(selector in menus for selector in LEGACY_MENU_SELECTORS):
        problems.append("composer-menus.css 仍保留附件旧选择器")
    problems.extend(core_geometry_problems(style, replica))
    parsed = rules(without_comments(style))
    for selector, declaration in MIGRATED_DECLARATIONS:
        matched = False
        for prelude, body, _ in parsed:
            if selector in split_selectors(prelude) and declaration in body:
                matched = True
                break
        if not matched:
            problems.append(f"迁移声明缺失：{selector} / {declaration}")
    for selector, declaration in COMPOSER_MENU_DECLARATIONS:
        matched = False
        for prelude, body, _ in parsed:
            if selector in split_selectors(prelude) and declaration in body:
                matched = True
                break
        if not matched:
            problems.append(f"Composer 菜单迁移声明缺失：{selector} / {declaration}")
    for selector, declaration in NOTICE_DECLARATIONS:
        matched = False
        for prelude, body, _ in parsed:
            if selector in split_selectors(prelude) and declaration in body:
                matched = True
                break
        if not matched:
            problems.append(f"Composer notice 迁移声明缺失：{selector} / {declaration}")
    return problems

def motion_problems(parsed) -> list[str]:
    reduced = rules_for_media(parsed, REDUCED_MEDIA)
    if not reduced: return ["缺少 prefers-reduced-motion: reduce 媒体查询"]
    problems: list[str] = []
    for prelude, body, _ in reduced:
        if re.search(r"\b(?:transition|animation)\s*:\s*none\b|\b(?:transition|animation)(?:-duration|-delay)?\s*:\s*0s\b", body, re.I): problems.append(f"{prelude} 使用了无效动效时长")
    if not any(NEAR_ZERO_DURATION.search(body) for _, body, _ in reduced): problems.append("减少动效规则缺少 transition/animation-duration: 0.01ms")
    return problems

def assert_rejected(css: str, label: str) -> None:
    try: rules(without_comments(css))
    except ValueError: return
    raise ValueError(f"行为变异未被拒绝：{label}")

def check_structure(component: str, style: str) -> int:
    cleaned = without_comments(style); parsed = rules(cleaned)
    contexts = {context for _, _, rule_contexts in parsed for context in rule_contexts}
    checks = ((all(fragment in component for fragment in COMPONENT_FRAGMENTS), "缺少 Composer 样式导入、结构或根作用域标记"), (len(parsed) >= 35, f"主输入区视觉规则过少：{len(parsed)}"), (all(token in cleaned for token in REQUIRED_TOKENS), "未使用完整 CPUI 主输入区令牌"), (any(NARROW_MEDIA.match(context) for _, _, rule_contexts in parsed for context in rule_contexts), "缺少 640px 窄窗规则"), (COMPOSER_MEDIA.issubset(contexts), "Composer 响应式或 reduced-motion 媒体查询不完整"), (not motion_problems(parsed), "；".join(motion_problems(parsed))))
    return len(COMPONENT_FRAGMENTS) + sum(expect(condition, message) for condition, message in checks)

def check_behavior(component: str, style: str) -> int:
    cleaned = without_comments(style); parsed = rules(cleaned)
    checks = ((component.count("composer-surface composer-cpui-surface") == 1, "根作用域标记必须唯一"), ('home ? "home-composer" : ""' in component and 'dragging ? "composer-drop-active" : ""' in component, "动态根 class 契约缺失"), (component.count("data-composer-stop") == 1, "停止回执标记必须唯一"), (component.count("data-queue-restore-confirm") == 1, "队列恢复确认标记必须唯一"), ('role="status"' in component and 'role="alert"' in component, "状态与告警播报缺失"), ("stopFocus.current" in component and "shouldFocusStopTaskTarget" in component, "发送与停止焦点结算缺失"), (not runtime_problems(component), "Composer.tsx 新增危险 runtime / DOM 能力"), (not forbidden_problems(cleaned) and not attr_problems(cleaned), "样式包含外部资源、important、attr() 或无效动效"), (not declaration_colors(parsed), "样式存在硬编码颜色"), (not any(token in cleaned for token in ("--text-", "--accent-", "--border-", "--panel-", "--btn-")), "样式残留旧主题令牌"), (all(all(SCOPE_PATTERN.match(selector) for selector in split_selectors(prelude)) for prelude, _, _ in parsed), "样式存在越界选择器"), ("transition-duration: 0.01ms" in cleaned and "animation-duration: 0.01ms" in cleaned, "减少动效未使用近零时长"))
    passed = sum(expect(condition, message) for condition, message in checks)
    selector_mutations = ((f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部选择器"), (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "作用域类名前缀"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media 内 body"), (f"@media (max-width: 640px) {{ html {{ color: var(--cpui-muted); }} }}", "media 内 html"), (f"@media (max-width: 640px) {{ :root {{ color: var(--cpui-muted); }} }}", "media 内 :root"), (f"@media (max-width: 640px) {{ * {{ color: var(--cpui-muted); }} }}", "media 内通配选择器"), (f"@supports (display: grid) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}", "supports 越界 at-rule"), (f"{SCOPE} {{ color: var(--cpui-muted); " , "未闭合样式块"))
    for mutation, label in selector_mutations: assert_rejected(mutation, label); passed += 1
    for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("hsl(0 0% 0%)", "hsl 颜色"), ("#123456", "hex 颜色"), ("red", "命名颜色")):
        if not declaration_colors([(SCOPE, f"color: {value};", ())]): raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    style_mutations = (("@import url(https://example.invalid/a.css);", "@import"), ("@font-face { font-family: Evil; src: URL(https://example.invalid/a.woff2); }", "@font-face"), (".composer-cpui-surface { color: red ! important; }", "大小写/空格 important"), (".composer-cpui-surface { transition: none; }", "transition none"), (".composer-cpui-surface { transition-duration: 0s; }", "transition 0s"), (".composer-cpui-surface { background: URL(https://example.invalid/a.png); }", "大写 URL"))
    for mutation, label in style_mutations:
        if not forbidden_problems(mutation) and not attr_problems(mutation): raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    runtime_mutations = (("fetch(\"https://example.invalid\")", "fetch"), ("ipcRenderer.invoke(\"x\")", "ipcRenderer"), ("window.boss.request(\"x\")", "window.boss"), ("localStorage.setItem(\"x\", \"y\")", "storage"), ("setTimeout(() => {}, 0)", "timer"), ("setInterval(() => {}, 0)", "interval"), ("postMessage(\"x\")", "postMessage"), ("element.innerHTML = value", "innerHTML"), ("document.cookie", "document cookie"), ("document.querySelector(\"body\")", "DOM query"), ("document.createElement(\"div\")", "DOM creation"), ("window.document.body", "window document"), ("new WebSocket(url)", "WebSocket"))
    for mutation, label in runtime_mutations:
        if not runtime_problems(mutation): raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    return passed

def main() -> int:
    try:
        component = without_ts_comments(read(COMPONENT))
        model_control = without_ts_comments(read("apps/desktop/src/renderer/src/shell/ComposerModelControl.tsx"))
        attachments = without_ts_comments(read(ATTACHMENTS))
        component_source = component + "\n" + model_control + "\n" + attachments
        style = read(STYLE); docs = read(DOCS)
        replica = read(REPLICA); app = read(APP); menus = read(MENUS) if (ROOT / MENUS).exists() else ""
        migration_errors = migration_problems(style, replica, menus, app)
        if migration_errors:
            raise ValueError("Composer 辅助区旧级联迁移失败：" + "；".join(migration_errors))
        structure = check_structure(component_source, style); behavior = check_behavior(component_source, style)
        structure += len(MIGRATED_DECLARATIONS) + len(NOTICE_DECLARATIONS)
        migration_mutations = (
            (style.replace("background: var(--cpui-surface);", "", 1), replica, menus, app),
            (style.replace("min-height: 52px;", "", 1), replica, menus, app),
            (style, re.sub(r"(?m)^\.composer-surface \{[^}]*\}\n?", "", replica, count=1), menus, app),
            (style, re.sub(r"(?m)^\.composer-control-left, \.composer-control-right \{[^}]*\}\n?", "", replica, count=1), menus, app),
            (style, replica.replace(".composer-surface { width: 100%;", ".composer-surface {", 1), menus, app),
            (style, replica.replace(".composer-control-left, .composer-control-right { display: flex;", ".composer-control-left, .composer-control-right {", 1), menus, app),
            (style, replica + "\n.attachment-list { display: flex; }", menus, app),
            (style, replica, menus + "\n.attachment-chip small { display: block; }", app),
            (style.replace("gap: 6px;", "", 1), replica, menus, app),
            (style, replica, menus + "\n.composer-mode { color: var(--text-main); }", app),
            (style, replica, menus + "\n.composer-drop-hint { content: attr(data-count); }", app),
            (style, replica + "\n.composer-surface .composer-notice { margin: 7px 5px 0; }", menus, app),
            (style, replica + "\n.ancestor .composer-notice-actions button { color: var(--text-main); }", menus, app),
            (style, replica + "\n[class~=\"composer-notice\"] { display: flex; }", menus, app),
            (style, replica + "\n.composer-surface .composer-not\\69 ce { color: var(--text-main); }", menus, app),
            (style, replica + "\n@media (max-width: 640px) { .composer-notice { margin: 0; } }", menus, app),
            (style, replica + "\ndiv.composer-notice { margin: 0; }", menus, app),
            (style, replica + "\n.is-compact.composer-notice { margin: 0; }", menus, app),
            (style, replica + "\ndiv.composer-notice-actions button { color: var(--text-main); }", menus, app),
            (style, replica + "\n.composer\\-notice { margin: 0; }", menus, app),
            (style, replica, menus, app + "\n.composer-surface .composer-notice { margin: 7px 5px 0; }"),
            (style, replica, menus, app + "\ndiv.composer-notice { margin: 0; }"),
            (style, replica, menus, app + "\n.is-compact.composer-notice-actions { margin: 0; }"),
            (style, replica, menus, app + "\n.composer\\-notice { margin: 0; }"),
            (style + "\n.composer-cpui-surface .permission-button.full-access { color: var(--cpui-warning); }", replica, menus, app),
            (style, replica + "\n.permission-button.full-access { color: var(--accent-warning); }", menus, app),
        )
        for mutation_style, mutation_replica, mutation_menus, mutation_app in migration_mutations:
            if not migration_problems(mutation_style, mutation_replica, mutation_menus, mutation_app):
                raise ValueError("Composer 辅助区迁移变异未拒绝")
            behavior += 1
        require_documented_counts(docs, DOCS, "check_composer_surface_visual.py", structure, behavior)
    except (OSError, ValueError) as error:
        print(f"Composer visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"Composer visual: {structure} structural checks, {behavior} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
