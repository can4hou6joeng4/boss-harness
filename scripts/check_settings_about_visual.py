#!/usr/bin/env python3
"""核对 SettingsDialog 关于分区的 CPUI scoped surface 与旧级联清理。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-about.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
CONNECTION = ROOT / "apps/desktop/src/renderer/src/styles/connection.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_about_visual.py"
SCOPE = ".settings-about-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = {NARROW, REDUCED}
CPUI_TOKENS = frozenset((
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-accent", "--cpui-danger", "--cpui-success",
    "--cpui-warning", "--cpui-ring", "--cpui-scrim", "--cpui-selection",
    "--cpui-modal-surface", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-space-6", "--cpui-row-height",
    "--cpui-focus-ring-width", "--cpui-focus-ring-offset", "--cpui-focus-ring-color",
    "--cpui-motion-fast", "--cpui-motion-normal",
))
STRUCTURAL_TOKENS = frozenset(("--font-display", "--font-mono", "--radius-sm", "--radius-md"))
PREFERENCE_TOKENS = frozenset(("--ui-font-size",))
ALLOWED_VARS = CPUI_TOKENS | STRUCTURAL_TOKENS | PREFERENCE_TOKENS
REQUIRED_TOKENS = (
    "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-surface",
    "--cpui-warning", "--cpui-success", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast",
    "--ui-font-size",
)
UI_FONT_SIZE = "calc(var(--ui-font-size, 13px) - 1px)"
FONT_SIZE_SELECTORS = (
    ".settings-about-surface .settings-about-brand p",
    ".settings-about-surface .settings-about-description",
    ".settings-about-surface .settings-about-field dd",
    ".settings-about-surface .settings-about-protocol",
    ".settings-about-surface .settings-about-copy",
)
REQUIRED_SELECTORS = frozenset((
    ".settings-about-surface",
    ".settings-about-surface .settings-about-brand",
    ".settings-about-surface .settings-about-logo",
    ".settings-about-surface .settings-about-brand h3",
    ".settings-about-surface .settings-about-brand p",
    ".settings-about-surface .settings-about-description",
    ".settings-about-surface .settings-about-fields",
    ".settings-about-surface .settings-about-field",
    ".settings-about-surface .settings-about-field dt",
    ".settings-about-surface .settings-about-field dd",
    ".settings-about-surface .settings-about-protocol",
    ".settings-about-surface .settings-about-actions",
    ".settings-about-surface .settings-about-copy",
    ".settings-about-surface .settings-about-copy.is-error",
    ".settings-about-surface .settings-button",
    ".settings-about-surface .settings-button:focus-visible",
    ".settings-about-surface .settings-about-fields",
))
LEGACY_ABOUT_TOKENS = (
    "settings-about-brand", "settings-about-logo", "settings-about-description",
    "settings-about-fields", "settings-about-field", "settings-about-protocol",
    "settings-about-actions", "settings-about-copy",
)
LEGACY_CLASS = re.compile(
    r"(?<![\w-])\." + "(?:" + "|".join(re.escape(token) for token in LEGACY_ABOUT_TOKENS) + r")(?![\w-])"
)
LEGACY_ATTRIBUTE = re.compile(
    r"\[\s*class\s*[~|^$*]?=\s*(?:(['\"])(" + "|".join(re.escape(token) for token in LEGACY_ABOUT_TOKENS) + r")\1|(" + "|".join(re.escape(token) for token in LEGACY_ABOUT_TOKENS) + r"))\s*\]",
    re.I,
)
OLD_VARS = re.compile(
    r"var\(\s*--(?:text|border|panel|bg-|btn-|accent-|shadow|font-size|ui-font(?!-size\b))",
    re.I,
)
FORBIDDEN = re.compile(
    r"!\s*important\b|@import\b|@font-face\b|@supports\b|@layer\b|@container\b|@keyframes\b|"
    r"\burl\s*\(|\b(?:-webkit-)?image-set\s*\(|\bexpression\s*\(|(?:^|[;{])\s*behavior\s*:|"
    r"(?:^|[;{])\s*-moz-binding\s*:|(?<![-\w])content\s*:|\battr\s*\(|"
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
COMPONENT_FRAGMENTS = (
    'import "../styles/settings-about.css";',
    'className="settings-about-surface"',
    'className="settings-about-fields" aria-label="运行环境"',
    '{aboutProtocolNotice && <p className="settings-about-protocol" role="status">{aboutProtocolNotice}</p>}',
    'aboutClipboard.feedback?.key === "about-diagnostics"',
    'aboutClipboard.copy(aboutDiagnostics(aboutEnvironment), "about-diagnostics")',
    'className={`settings-about-copy${aboutCopy.ok ? "" : " is-error"}`} role="status"',
    '这是 BOSS Harness 的界面实现，参考本机应用的布局与交互。它不提供 OpenAI 服务，模型与招聘能力由本项目的 Harness 接入。',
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
    return [item for item in selectors if item]


def scoped(selector: str) -> bool:
    return selector.startswith(SCOPE) and (len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#>+~[")


def parse(css: str) -> list[tuple[str | None, str, str]]:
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
                if not selectors or any(not scoped(item) for item in selectors):
                    raise ValueError(f"越界 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套：{prelude}")
                result.append((media, prelude, body.strip()))
            cursor = closing + 1

    walk(0, len(source), None)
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


def declarations_by_selector(
    rules: list[tuple[str | None, str, str]],
) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for media, prelude, body in rules:
        if media is not None:
            continue
        for selector in split_selectors(prelude):
            result.setdefault(selector, {}).update(parse_declarations(body))
    return result


def font_size_problems(rules: list[tuple[str | None, str, str]]) -> list[str]:
    declarations = declarations_by_selector(rules)
    problems: list[str] = []
    for selector in FONT_SIZE_SELECTORS:
        if declarations.get(selector, {}).get("font-size") != UI_FONT_SIZE:
            problems.append(f"文本字号必须响应字体偏好：{selector}")
    return problems


def css_problems(css: str) -> list[str]:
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
        declarations = parse_declarations(body)
        for name, value in declarations:
            stripped = value
            previous = None
            while previous != stripped:
                previous = stripped
                stripped = re.sub(r"var\([^()]*\)", " ", stripped)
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
    problems.extend(font_size_problems(rules))
    return problems


def declared_selectors(rules: list[tuple[str | None, str, str]]) -> set[str]:
    return {selector for _, prelude, _ in rules for selector in split_selectors(prelude)}


def legacy_problems(settings_css: str, app_css: str = "", replica_css: str = "") -> list[str]:
    problems: list[str] = []
    for name, source in (
        ("settings.css", settings_css),
        ("app.css", app_css),
        ("replica.css", replica_css),
    ):
        cleaned = strip_comments(source)
        if LEGACY_CLASS.search(cleaned):
            problems.append(f"{name} 仍保留 About 旧 selector")
        if LEGACY_ATTRIBUTE.search(cleaned):
            problems.append(f"{name} 仍保留 About 旧属性 selector")
    return problems


def component_problems(component: str) -> list[str]:
    return [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in component]


def connection_problems(connection_css: str) -> list[str]:
    cleaned = strip_comments(connection_css)
    problems: list[str] = []
    base_selector = r"\.connection-surface\s+\.settings-about-copy"
    base_rules = re.findall(base_selector + r"\s*\{([^}]*)\}", cleaned)
    if not base_rules:
        problems.append("连接分区缺少共享复制回执样式")
    else:
        if len(base_rules) != 1:
            problems.append("连接分区共享复制回执样式必须唯一")
        for body in base_rules:
            declarations = dict(parse_declarations(body))
            if declarations.get("font-size") != UI_FONT_SIZE:
                problems.append("连接分区共享复制回执字号必须响应字体偏好")
    if re.search(base_selector + r"\.is-error\s*\{", cleaned) is None:
        problems.append("连接分区缺少错误复制回执样式")
    return problems


def validate(
    css: str,
    settings_css: str,
    app_css: str,
    replica_css: str,
    component: str,
    connection_css: str,
    docs: str,
    manifest: str,
) -> tuple[list[tuple[str | None, str, str]], int, int]:
    rules = parse(css)
    structures = 0
    behaviors = 0
    structures += expect(not css_problems(css), "CSS 安全边界失败")
    structures += expect(component.count('import "../styles/settings-about.css";') == 1, "样式导入必须唯一")
    structures += expect(component.count('className="settings-about-surface"') == 1, "settings-about-surface marker 必须唯一")
    structures += expect(component.count("section === \"about\"") >= 1, "关于分区分支缺失")
    structures += expect(not legacy_problems(settings_css, app_css, replica_css), "旧级联不得回流 About selector")
    structures += expect(not connection_problems(connection_css), "连接分区复制回执样式不得回退")
    structures += expect(len(component_problems(component)) == 0, "关于分区组件契约缺失")
    structures += expect(all(token in css for token in REQUIRED_TOKENS), "CPUI token 不完整")
    structures += expect(REQUIRED_SELECTORS <= declared_selectors(rules), "必需的 scoped selector 缺失")
    structures += expect(any(media == NARROW for media, _, _ in rules), "缺少 640px 窄窗规则")
    structures += expect(any(media == REDUCED for media, _, _ in rules), "缺少 reduced-motion 规则")
    structures += expect(SCRIPT in manifest and "scripts/check_settings_about_visual.py" in manifest, "manifest 未接线")
    structures += expect("check_settings_about_visual.py" in docs, "技术参考缺少守卫说明")
    structures += 1  # 守卫本体
    behaviors += 1  # 正常路径
    for mutation, label in (
        (css + "\nbody { color: var(--cpui-foreground); }", "body selector"),
        (css.replace(SCOPE, SCOPE + "-evil", 1), "scope prefix"),
        (css.replace("var(--cpui-border)", "var(--text-main)", 1), "legacy var"),
        (css + "\n" + "@supports (display: grid) { " + SCOPE + " { color: var(--cpui-foreground); } }", "at-rule"),
        (css.replace("0.01ms", "0s", 1), "zero motion"),
        (css + "\n" + SCOPE + " { color: #fff; }", "hex color"),
        (css + "\n" + SCOPE + " .settings-about-copy { content: \"x\"; }", "content"),
        (css + "\n" + SCOPE + " .settings-button { transition: background 0.2s; }", "raw motion duration"),
        (css.replace(UI_FONT_SIZE, "12px", 1), "fixed font size"),
        (css + "\n" + SCOPE + " { \\63 olor: var(--cpui-foreground); }", "css escape property"),
        (css + "\n" + SCOPE + " .settings-about-\\66 ields { color: var(--cpui-foreground); }", "css escape selector"),
        (css + "\n" + SCOPE + " { color: rebeccapurple; }", "extended named color"),
        (css + "\n" + SCOPE + " { color: CanvasText; }", "system color"),
    ):
        behaviors += expect(bool(css_problems(mutation)), f"CSS mutation 未拒绝：{label}")
    legacy_mutations = (
        ("\n.settings-about-fields { border: 1px solid var(--cpui-border); }", "legacy class"),
        ("\n@media (max-width: 640px) { .settings-about-copy { color: var(--cpui-muted); } }", "legacy media"),
        ("\n[class~=settings-about-fields] { display: none; }", "legacy attribute"),
        ("\n.foo, .settings-about-actions { display: none; }", "legacy comma"),
    )
    for mutation, label in legacy_mutations:
        behaviors += expect(bool(legacy_problems(settings_css + mutation)), f"legacy mutation 未拒绝：{label}")
    for name, legacy in (("app.css", app_css), ("replica.css", replica_css)):
        for mutation, label in legacy_mutations:
            behaviors += expect(bool(legacy_problems("", legacy + mutation)), f"{name} legacy mutation 未拒绝：{label}")
    benign = "\n.settings-about-fields-extra { display: none; }"
    behaviors += expect(not legacy_problems(settings_css + benign, app_css + benign, replica_css + benign), "相似 class 不应误报")
    for old, new, label in (
        ('import "../styles/settings-about.css";', "", "remove import"),
        ('className="settings-about-surface"', 'className="settings-about-surface-evil"', "remove marker"),
        ('aria-label="运行环境"', 'aria-label="环境"', "remove aria label"),
        ('{aboutProtocolNotice && <p className="settings-about-protocol" role="status">{aboutProtocolNotice}</p>}',
         '{aboutProtocolNotice && <p className="settings-about-protocol" role="note">{aboutProtocolNotice}</p>}',
         "remove live status"),
        ('aboutClipboard.copy(aboutDiagnostics(aboutEnvironment), "about-diagnostics")',
         'aboutClipboard.copy(aboutDiagnostics(aboutEnvironment), "about-diagnostics-other")',
         "clipboard key"),
        ('aboutClipboard.feedback?.key === "about-diagnostics"',
         'aboutClipboard.feedback?.key === "about-diagnostics-other"',
         "clipboard feedback key"),
    ):
        mutated = component.replace(old, new, 1)
        behaviors += expect(mutated != component and bool(component_problems(mutated)), f"组件 mutation 未拒绝：{label}")
    behaviors += expect(bool(connection_problems(connection_css.replace(".connection-surface .settings-about-copy", ".connection-surface .other", 1))), "连接分区回执 mutation 未拒绝")
    behaviors += expect(
        bool(connection_problems(connection_css.replace(
            "  color: var(--cpui-success);\n  font-size: calc(var(--ui-font-size, 13px) - 1px);\n",
            "  color: var(--cpui-success);\n",
            1,
        ))),
        "连接分区回执字号补偿 mutation 未拒绝",
    )
    behaviors += expect(
        bool(connection_problems(connection_css.replace(
            "  color: var(--cpui-success);\n  font-size: calc(var(--ui-font-size, 13px) - 1px);\n",
            "  color: var(--cpui-success);\n  font-size: 12px;\n",
            1,
        ))),
        "连接分区回执字体偏好 mutation 未拒绝",
    )
    require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
    return rules, structures, behaviors


def main() -> int:
    try:
        css = read(STYLE)
        settings_css = read(SETTINGS)
        app_css = read(APP_STYLE)
        replica_css = read(REPLICA_STYLE)
        component = read(COMPONENT)
        connection_css = read(CONNECTION)
        docs = read(DOCS)
        manifest = read(MANIFEST)
        _, structures, behaviors = validate(css, settings_css, app_css, replica_css, component, connection_css, docs, manifest)
    except (OSError, ValueError) as error:
        print(f"Settings About visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Settings About visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
