#!/usr/bin/env python3
"""核对 SettingsDialog 常规与通知分区的 CPUI scoped surface 与旧级联清理。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
GENERAL_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-general.css"
NOTIFICATIONS_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-notifications.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
SETTINGS_SURFACE = ROOT / "apps/desktop/src/renderer/src/styles/settings-surface.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_sections_visual.py"
GENERAL_SCOPE = ".settings-general-surface"
NOTIFICATIONS_SCOPE = ".settings-notifications-surface"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = {REDUCED}

CPUI_TOKENS = frozenset((
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-accent", "--cpui-danger", "--cpui-success",
    "--cpui-warning", "--cpui-ring", "--cpui-scrim", "--cpui-selection",
    "--cpui-modal-surface", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-space-6", "--cpui-row-height",
    "--cpui-focus-ring-width", "--cpui-focus-ring-offset", "--cpui-focus-ring-color",
    "--cpui-motion-fast", "--cpui-motion-normal",
))
PREFERENCE_TOKENS = frozenset(("--ui-font-size",))
ALLOWED_VARS = CPUI_TOKENS | PREFERENCE_TOKENS
UI_FONT_SIZE = "calc(var(--ui-font-size, 13px) - 1px)"

LEGACY_SECTION_TOKENS = (
    "settings-general-surface", "settings-notifications-surface",
    "settings-static-value", "settings-text-button", "settings-switch",
    "settings-intro",
)
LEGACY_CLASS = re.compile(
    r"(?<![\w-])\." + "(?:" + "|".join(re.escape(token) for token in LEGACY_SECTION_TOKENS) + r")(?![\w-])"
)
LEGACY_ATTRIBUTE = re.compile(
    r"\[\s*class\s*[~|^$*]?=\s*(?:(['\"])(?:" + "|".join(re.escape(token) for token in LEGACY_SECTION_TOKENS) + r")\1"
    r"|(?:" + "|".join(re.escape(token) for token in LEGACY_SECTION_TOKENS) + r"))\s*\]",
    re.I,
)
OLD_VARS = re.compile(
    r"var\(\s*--(?:text|border|panel|bg-|btn-|accent-|shadow|font-size|ui-font(?!-size\b))",
    re.I,
)
FORBIDDEN = re.compile(
    r"!\s*important\b|@import\b|@font-face\b|@supports\b|@layer\b|@container\b|@keyframes\b|"
    r"\burl\s*\(|\b(?:-webkit-)?image-set\s*\(|\bexpression\s*\(|(?:^|[;{])\s*behavior\s*:|"
    r"(?:^|[;{])\s*-moz-binding\s*:|(?:^|[;{\s])content\s*:|\battr\s*\(|"
    r"#[0-9a-f]{3,8}\b|(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|light-dark|color|device-cmyk)\s*\(",
    re.I,
)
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
TIME_LITERAL = re.compile(r"(?<![\w-])(?:\d+(?:\.\d+)?|\.\d+)(?:ms|s)\b", re.I)
DEAD_SECONDARY_VALUE_SELECTOR = ".settings-secondary-value"
DEAD_SECONDARY_VALUE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])\.settings-secondary-value(?![A-Za-z0-9_-])"
)
DEAD_CODEX_COMPOSER_INPUT_SELECTOR = ".codex-composer__input"
DEAD_CODEX_COMPOSER_INPUT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])\.codex-composer__input(?![A-Za-z0-9_-])"
)

GENERAL_REQUIRED_SELECTORS = frozenset((
    GENERAL_SCOPE,
    GENERAL_SCOPE + " .settings-static-value",
    GENERAL_SCOPE + " .settings-text-button",
    GENERAL_SCOPE + " .settings-text-button:hover",
    GENERAL_SCOPE + " .settings-text-button:focus-visible",
    GENERAL_SCOPE + " .settings-button",
    GENERAL_SCOPE + " .settings-button:hover",
    GENERAL_SCOPE + " .settings-button:focus-visible",
))
NOTIFICATIONS_REQUIRED_SELECTORS = frozenset((
    NOTIFICATIONS_SCOPE,
    NOTIFICATIONS_SCOPE + " .settings-intro",
    NOTIFICATIONS_SCOPE + " .settings-static-value",
    NOTIFICATIONS_SCOPE + " .settings-switch",
    NOTIFICATIONS_SCOPE + " .settings-switch::after",
    NOTIFICATIONS_SCOPE + ' .settings-switch[aria-checked="true"]',
    NOTIFICATIONS_SCOPE + ' .settings-switch[aria-checked="true"]::after',
    NOTIFICATIONS_SCOPE + " .settings-switch:focus-visible",
    NOTIFICATIONS_SCOPE + " .settings-button",
    NOTIFICATIONS_SCOPE + " .settings-button:hover",
    NOTIFICATIONS_SCOPE + " .settings-button:focus-visible",
))
REQUIRED_TOKENS = (
    "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-surface",
    "--cpui-accent", "--cpui-background", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast",
    "--ui-font-size",
)
FONT_SIZE_SELECTORS = (
    GENERAL_SCOPE + " .settings-static-value",
    NOTIFICATIONS_SCOPE + " .settings-intro",
    NOTIFICATIONS_SCOPE + " .settings-static-value",
)
GENERAL_REQUIRED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    GENERAL_SCOPE: (
        ("display", "flex"),
        ("flex-direction", "column"),
        ("min-width", "0"),
    ),
    GENERAL_SCOPE + " .settings-static-value": (
        ("color", "var(--cpui-muted)"),
        ("font-size", UI_FONT_SIZE),
        ("text-align", "right"),
        ("line-height", "1.7"),
    ),
    GENERAL_SCOPE + " .settings-text-button:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    GENERAL_SCOPE + " .settings-button:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
}
NOTIFICATIONS_REQUIRED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    NOTIFICATIONS_SCOPE: (
        ("display", "flex"),
        ("flex-direction", "column"),
        ("min-width", "0"),
    ),
    NOTIFICATIONS_SCOPE + " .settings-intro": (
        ("color", "var(--cpui-muted)"),
        ("font-size", UI_FONT_SIZE),
    ),
    NOTIFICATIONS_SCOPE + " .settings-static-value": (
        ("color", "var(--cpui-muted)"),
        ("font-size", UI_FONT_SIZE),
    ),
    NOTIFICATIONS_SCOPE + ' .settings-switch[aria-checked="true"]': (
        ("border-color", "var(--cpui-accent)"),
        ("background", "var(--cpui-accent)"),
    ),
    NOTIFICATIONS_SCOPE + ' .settings-switch[aria-checked="true"]::after': (
        ("background", "var(--cpui-background)"),
        ("transform", "translateX(14px)"),
    ),
    NOTIFICATIONS_SCOPE + " .settings-switch:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    NOTIFICATIONS_SCOPE + " .settings-button:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
}
COMPONENT_FRAGMENTS = (
    'import "../styles/settings-general.css";',
    'import "../styles/settings-notifications.css";',
    '<div className="settings-general-surface">',
    '<div className="settings-notifications-surface">',
    '<SettingRow title="语言" description="菜单和界面使用的语言"><span className="settings-static-value">简体中文</span></SettingRow>',
    '<SettingRow title="启动页面" description="打开工作台时显示的页面"><span className="settings-static-value">新聊天</span></SettingRow>',
    'onClick={() => selectSection("appearance")}>调整外观<IconChevronRight size={13} /></button>',
    'onClick={openShortcuts}>查看快捷键</button>',
    '<p className="settings-intro">管理任务结束或需要你参与时的提醒方式。</p>',
    'className="settings-static-value">自动</span></SettingRow>',
    '<SettingsSwitch label="审批提示音" checked={preferences.approvalSound}',
    'primeApprovalChime(); updatePreference("approvalSound", next);',
    'data-settings-notification-test onClick={() => void sendTestNotification()} disabled={testBusy}',
    '{testBusy ? "正在发送…" : "发送测试通知"}',
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def matching(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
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


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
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
            selectors.append(re.sub(r"\s+", " ", "".join(buffer).strip()))
            buffer = []
            continue
        buffer.append(char)
    selectors.append(re.sub(r"\s+", " ", "".join(buffer).strip()))
    return [item for item in selectors if item]


def parse(css: str, scopes: tuple[str, ...] = (GENERAL_SCOPE, NOTIFICATIONS_SCOPE)) -> list[tuple[str | None, str, str]]:
    source = strip_comments(css)
    result: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = source.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 未闭合")
            closing = matching(source, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = re.sub(r"\s+", " ", source[cursor:opening].strip())
            body = source[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not item or not any(scoped(item, scope) for scope in scopes) for item in selectors):
                    raise ValueError(f"越界 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套：{prelude}")
                result.append((media, prelude, body.strip()))
            cursor = closing + 1

    walk(0, len(source), None)
    return result


def selector_preludes(css: str) -> list[str]:
    source = strip_comments(css)
    result: list[str] = []

    def walk(start: int, end: int) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = source.find("{", cursor, end)
            if opening < 0:
                return
            closing = matching(source, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = re.sub(r"\s+", " ", source[cursor:opening].strip())
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                result.append(prelude)
            cursor = closing + 1

    walk(0, len(source))
    return result


def parse_declarations(body: str) -> tuple[tuple[str, str], ...]:
    declarations: list[tuple[str, str]] = []
    for item in body.split(";"):
        if ":" not in item:
            continue
        name, value = item.split(":", 1)
        name = name.strip().lower()
        if name:
            declarations.append((name, re.sub(r"\s+", " ", value.strip())))
    return tuple(declarations)


def scoped(selector: str, scope: str) -> bool:
    return selector.startswith(scope) and (
        len(selector) == len(scope) or selector[len(scope)] in " .:#>+~["
    )


def css_problems(css: str, scope: str) -> list[str]:
    problems: list[str] = []
    try:
        rules = parse(css)
    except ValueError as error:
        return [str(error)]
    cleaned = strip_comments(css)
    if "\\" in cleaned:
        problems.append("样式含 CSS 转义")
    if OLD_VARS.search(cleaned) or FORBIDDEN.search(cleaned):
        problems.append("样式含旧变量、硬编码颜色、外部资源或危险 at-rule")
    for media, selector, body in rules:
        for name, value in parse_declarations(body):
            stripped = value
            previous = None
            while previous != stripped:
                previous = stripped
                stripped = re.sub(r"var\([^()]*\)", " ", stripped)
            stripped = re.sub(r"(?<![\w-])(?:transparent|currentcolor)(?![\w-])", " ", stripped, flags=re.I)
            if COLOR_KEYWORD.search(stripped):
                problems.append(f"命名颜色：{selector}")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value, re.I):
                if variable not in ALLOWED_VARS:
                    problems.append(f"未登记 CSS 变量：{variable}")
            if media == REDUCED:
                if name not in ("transition-duration", "animation-duration") or value != "0.01ms":
                    problems.append(f"减少动效块只允许 0.01ms 时长：{selector}")
                continue
            if name.startswith("animation"):
                problems.append(f"基础样式禁止 animation：{selector}")
            elif name.startswith("transition"):
                if name != "transition":
                    problems.append(f"基础样式只允许 transition 简写：{selector}")
                elif value == "none" or TIME_LITERAL.search(value) or any("var(--cpui-motion-" not in part for part in value.split(",")):
                    problems.append(f"transition 必须使用 CPUI motion 令牌：{selector}")
            elif name == "content" or name.startswith("z-index") or name == "position":
                problems.append(f"禁止危险或越位声明：{selector}")
    problems.extend(font_size_problems(rules, scope))
    return problems


def font_size_problems(rules: list[tuple[str | None, str, str]], scope: str) -> list[str]:
    declarations: dict[str, dict[str, str]] = {}
    for media, prelude, body in rules:
        if media is not None:
            continue
        for selector in split_selectors(prelude):
            if scoped(selector, scope):
                declarations.setdefault(selector, {}).update(dict(parse_declarations(body)))
    problems: list[str] = []
    for selector in FONT_SIZE_SELECTORS:
        if not scoped(selector, scope):
            continue
        if declarations.get(selector, {}).get("font-size") != UI_FONT_SIZE:
            problems.append(f"文本字号必须响应字体偏好：{selector}")
    return problems


def declared_declarations(css: str, scope: str) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for media, prelude, body in parse(css):
        if media is not None:
            continue
        for selector in split_selectors(prelude):
            if scoped(selector, scope):
                result.setdefault(selector, {}).update(dict(parse_declarations(body)))
    return result


def legacy_problems(sources: dict[str, str]) -> list[str]:
    problems: list[str] = []
    for name, source in sources.items():
        cleaned = strip_comments(source)
        if LEGACY_CLASS.search(cleaned):
            problems.append(f"{name} 仍保留分区旧 selector")
        if LEGACY_ATTRIBUTE.search(cleaned):
            problems.append(f"{name} 仍保留分区旧属性 selector")
    return problems


def dead_selector_problems(sources: dict[str, str]) -> list[str]:
    problems: list[str] = []
    dead_selectors = (
        (DEAD_SECONDARY_VALUE_SELECTOR, DEAD_SECONDARY_VALUE_PATTERN),
        (DEAD_CODEX_COMPOSER_INPUT_SELECTOR, DEAD_CODEX_COMPOSER_INPUT_PATTERN),
    )
    for name, source in sources.items():
        try:
            preludes = selector_preludes(source)
        except ValueError as error:
            problems.append(f"{name} selector 解析失败：{error}")
            continue
        for prelude in preludes:
            selectors = split_selectors(prelude)
            for dead_selector, pattern in dead_selectors:
                if any(pattern.search(selector) for selector in selectors):
                    problems.append(f"{name} 仍保留无消费者 selector：{dead_selector}")
                    break
            else:
                continue
            break
    return problems


def component_problems(component: str) -> list[str]:
    errors: list[str] = []
    for fragment in COMPONENT_FRAGMENTS:
        if fragment not in component:
            errors.append("组件契约缺失：" + fragment[:60])
    if component.count('import "../styles/settings-general.css";') != 1:
        errors.append("settings-general.css 导入必须唯一")
    if component.count('import "../styles/settings-notifications.css";') != 1:
        errors.append("settings-notifications.css 导入必须唯一")
    if component.count('className="settings-general-surface"') != 1:
        errors.append("settings-general-surface marker 必须唯一")
    if component.count('className="settings-notifications-surface"') != 1:
        errors.append("settings-notifications-surface marker 必须唯一")
    general = re.search(
        r'section === "general" && \(\s*<div className="settings-general-surface">(.*?)</div>\s*\)',
        component,
        re.S,
    )
    if general is None:
        errors.append("常规分区缺少 settings-general-surface 包装")
    notifications = re.search(
        r'section === "notifications" && \(\s*<div className="settings-notifications-surface">(.*?)</div>\s*\)',
        component,
        re.S,
    )
    if notifications is None:
        errors.append("通知分区缺少 settings-notifications-surface 包装")
    else:
        block = notifications.group(1)
        if 'data-settings-notification-test' not in block:
            errors.append("测试通知按钮契约缺失")
        if block.count('className="settings-static-value"') != 3:
            errors.append("通知静态值数量应为 3")
    return errors


def validate(
    general_css: str,
    notifications_css: str,
    settings_css: str,
    settings_surface_css: str,
    app_css: str,
    replica_css: str,
    component: str,
    docs: str,
    manifest: str,
) -> tuple[int, int]:
    structures = 0
    behaviors = 0
    structures += expect(not css_problems(general_css, GENERAL_SCOPE), "常规分区 CSS 安全边界失败")
    structures += expect(not css_problems(notifications_css, NOTIFICATIONS_SCOPE), "通知分区 CSS 安全边界失败")
    structures += expect(not component_problems(component), "；".join(component_problems(component)))
    legacy_sources = {
        "settings.css": settings_css,
        "settings-surface.css": settings_surface_css,
        "app.css": app_css,
        "replica.css": replica_css,
    }
    structures += expect(not legacy_problems(legacy_sources), "旧级联不得回流分区旧 selector")
    structures += expect(not dead_selector_problems(legacy_sources), "Settings 不得回流无消费者 selector")
    general_decls = declared_declarations(general_css, GENERAL_SCOPE)
    notifications_decls = declared_declarations(notifications_css, NOTIFICATIONS_SCOPE)
    structures += expect(GENERAL_REQUIRED_SELECTORS <= set(general_decls), "常规分区 scoped selector 缺失")
    structures += expect(NOTIFICATIONS_REQUIRED_SELECTORS <= set(notifications_decls), "通知分区 scoped selector 缺失")
    for required, declared, label in (
        (GENERAL_REQUIRED_DECLARATIONS, general_decls, "常规"),
        (NOTIFICATIONS_REQUIRED_DECLARATIONS, notifications_decls, "通知"),
    ):
        for selector, expected_items in required.items():
            actual = declared.get(selector, {})
            for prop, expected in expected_items:
                structures += expect(actual.get(prop) == expected, f"{label}声明契约缺失：{selector} {prop}: {expected}")
    structures += expect(all(token in general_css for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-surface", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast", "--ui-font-size")), "常规分区 CPUI token 不完整")
    structures += expect(all(token in notifications_css for token in REQUIRED_TOKENS), "通知分区 CPUI token 不完整")
    structures += expect(any(media == REDUCED for media, _, _ in parse(general_css)), "常规分区缺少 reduced-motion 规则")
    structures += expect(any(media == REDUCED for media, _, _ in parse(notifications_css)), "通知分区缺少 reduced-motion 规则")
    structures += expect(SCRIPT in manifest and "scripts/check_settings_sections_visual.py" in manifest, "manifest 未接线")
    structures += expect("check_settings_sections_visual.py" in docs, "技术参考缺少守卫说明")
    structures += 1  # 守卫本体
    behaviors += 1  # 正常路径

    general_mutations = (
        (general_css + "\nbody { color: var(--cpui-foreground); }", "body selector"),
        (general_css.replace(GENERAL_SCOPE, GENERAL_SCOPE + "-evil", 1), "scope prefix"),
        (general_css.replace("var(--cpui-border)", "var(--text-main)", 1), "legacy var"),
        (general_css.replace("var(--cpui-muted)", "var(--text-muted)", 1), "legacy muted var"),
        (general_css + "\n" + "@supports (display: grid) { " + GENERAL_SCOPE + " { color: var(--cpui-foreground); } }", "at-rule"),
        (general_css.replace("0.01ms", "0s", 1), "zero motion"),
        (general_css + "\n" + GENERAL_SCOPE + " { color: #fff; }", "hex color"),
        (general_css + "\n" + GENERAL_SCOPE + " .settings-static-value { content: \"x\"; }", "content"),
        (general_css.replace("color: var(--cpui-foreground);", "color: var(--cpui-foreground) !important;", 1), "important"),
        (general_css.replace("cursor: pointer;", "cursor: pointer; background: url(x);", 1), "external resource"),
        (general_css.replace(UI_FONT_SIZE, "12px", 1), "fixed font size"),
        (general_css + "\n" + GENERAL_SCOPE + " { \\63 olor: var(--cpui-foreground); }", "css escape property"),
        (general_css + "\n" + GENERAL_SCOPE + " { color: rebeccapurple; }", "extended named color"),
        (general_css + "\n" + GENERAL_SCOPE + " { color: CanvasText; }", "system color"),
        (general_css + "\n" + GENERAL_SCOPE + " .settings-static-value { position: fixed; }", "position declaration"),
        (general_css.replace("transition: color var(--cpui-motion-fast);", "transition: color 0.2s;", 1), "raw motion duration"),
    )
    for mutated, label in general_mutations:
        if mutated == general_css:
            raise ValueError("CSS 变异未生效：" + label)
        behaviors += expect(bool(css_problems(mutated, GENERAL_SCOPE)), f"常规 CSS mutation 未拒绝：{label}")

    notifications_mutations = (
        (notifications_css + "\nbody { color: var(--cpui-foreground); }", "body selector"),
        (notifications_css.replace(NOTIFICATIONS_SCOPE, NOTIFICATIONS_SCOPE + "-evil", 1), "scope prefix"),
        (notifications_css.replace("var(--cpui-accent)", "var(--btn-primary-bg)", 1), "legacy accent var"),
        (notifications_css.replace('border-color: var(--cpui-accent);', 'border-color: var(--cpui-accent) !important;', 1), "important"),
        (notifications_css.replace(UI_FONT_SIZE, "11px", 1), "fixed font size"),
        (notifications_css + "\n" + NOTIFICATIONS_SCOPE + ' .settings-switch[aria-checked="true"]::after { content: ""; }', "content"),
        (notifications_css + "\n" + NOTIFICATIONS_SCOPE + " { color: white; }", "named color"),
        (notifications_css + "\n" + NOTIFICATIONS_SCOPE + " .settings-switch { transition: background 140ms; }", "raw motion duration"),
    )
    for mutated, label in notifications_mutations:
        if mutated == notifications_css:
            raise ValueError("CSS 变异未生效：" + label)
        behaviors += expect(bool(css_problems(mutated, NOTIFICATIONS_SCOPE)), f"通知 CSS mutation 未拒绝：{label}")

    legacy_mutations = (
        "\n.settings-static-value { color: var(--text-muted); }\n",
        "\n.settings-switch[aria-checked=\"true\"] { background: var(--btn-primary-bg); }\n",
        "\n@media (max-width: 620px) { .settings-intro { margin: 0; } }\n",
        "\n[class~=settings-static-value] { display: none; }\n",
        "\n.foo, .settings-text-button { display: none; }\n",
        "\n.settings-general-surface .settings-button { color: var(--cpui-foreground); }\n",
    )
    for mutation in legacy_mutations:
        behaviors += expect(bool(legacy_problems({**legacy_sources, "settings.css": settings_css + mutation})), "旧规则回流 mutation 未拒绝：" + mutation.strip()[:48])
    for name in ("settings-surface.css", "app.css", "replica.css"):
        behaviors += expect(bool(legacy_problems({**legacy_sources, name: legacy_sources[name] + legacy_mutations[0]})), f"{name} 旧规则回流 mutation 未拒绝")
    dead_selector_mutations = (
        (settings_css + f"\n{DEAD_SECONDARY_VALUE_SELECTOR} {{ color: var(--cpui-muted); }}\n", "settings.css dead selector"),
        (settings_surface_css + f"\n{DEAD_SECONDARY_VALUE_SELECTOR} {{ color: var(--cpui-muted); }}\n", "settings-surface.css dead selector"),
        (settings_css + f"\n{DEAD_CODEX_COMPOSER_INPUT_SELECTOR} {{ color: var(--cpui-muted); }}\n", "settings.css Composer input selector"),
        (settings_surface_css + f"\n{DEAD_CODEX_COMPOSER_INPUT_SELECTOR} {{ color: var(--cpui-muted); }}\n", "settings-surface.css Composer input selector"),
    )
    for mutated, label in dead_selector_mutations:
        mutated_sources = {**legacy_sources, "settings.css": mutated} if label.startswith("settings.css") else {**legacy_sources, "settings-surface.css": mutated}
        behaviors += expect(bool(dead_selector_problems(mutated_sources)), f"无消费者 selector 回流 mutation 未拒绝：{label}")
    benign_dead_selector = (
        "\n.settings-secondary-value-note { color: var(--cpui-muted); }"
        "\n.settings-secondary-value-copy { content: \".settings-secondary-value\"; }\n"
        "\n.codex-composer__input-note { color: var(--cpui-muted); }"
        "\n.codex-composer__input-copy { content: \".codex-composer__input\"; }\n"
    )
    structures += expect(not dead_selector_problems({key: value + benign_dead_selector for key, value in legacy_sources.items()}), "相似 secondary selector 或声明值不应误报")
    benign = "\n.settings-static-value-note { color: var(--text-muted); }\n.settings-introduce { margin: 0; }"
    behaviors += expect(not legacy_problems({key: value + benign for key, value in legacy_sources.items()}), "相似 class 不应误报")

    component_mutations = (
        (component.replace('import "../styles/settings-general.css";\n', "", 1), "remove general import"),
        (component.replace('import "../styles/settings-notifications.css";\n', "", 1), "remove notifications import"),
        (component.replace('<div className="settings-general-surface">', '<div className="settings-general-surface-evil">', 1), "remove general marker"),
        (component.replace('<div className="settings-notifications-surface">', "<div>", 1), "remove notifications marker"),
        (component.replace('data-settings-notification-test onClick={() => void sendTestNotification()} disabled={testBusy}', 'onClick={() => void sendTestNotification()}', 1), "remove notification test contract"),
        (component.replace('<SettingsSwitch label="审批提示音"', '<SettingsSwitch label="提示音"', 1), "approval sound label mutation"),
        (component.replace('{testBusy ? "正在发送…" : "发送测试通知"}', '{testBusy ? "发送中" : "发送测试通知"}', 1), "test busy copy mutation"),
    )
    for mutated, label in component_mutations:
        if mutated == component:
            raise ValueError("组件变异未生效：" + label)
        behaviors += expect(bool(component_problems(mutated)), "组件 mutation 未拒绝：" + label)

    return structures, behaviors


def main() -> int:
    try:
        component = read(COMPONENT)
        general_css = read(GENERAL_STYLE)
        notifications_css = read(NOTIFICATIONS_STYLE)
        settings_css = read(SETTINGS)
        settings_surface_css = read(SETTINGS_SURFACE)
        app_css = read(APP_STYLE)
        replica_css = read(REPLICA_STYLE)
        docs = read(DOCS)
        manifest = read(MANIFEST)
        structures, behaviors = validate(
            general_css,
            notifications_css,
            settings_css,
            settings_surface_css,
            app_css,
            replica_css,
            component,
            docs,
            manifest,
        )
        require_documented_counts(docs, str(DOCS.relative_to(ROOT)), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"Settings sections visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Settings sections visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
