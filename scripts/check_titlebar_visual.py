#!/usr/bin/env python3
"""核对标题栏 CPUI 视觉切片、作用域样式与既有交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import section  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/titlebar.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".titlebar-surface"
LEGACY_DECLARATIONS = (
    ("apps/desktop/src/renderer/src/styles/app.css", ".titlebar", "background", "var(--bg-sidebar)"),
    ("apps/desktop/src/renderer/src/styles/app.css", ".titlebar", "border-bottom", "1px solid var(--border-color)"),
    ("apps/desktop/src/renderer/src/styles/replica.css", ".titlebar", "background", "var(--bg-app)"),
    ("apps/desktop/src/renderer/src/styles/replica.css", ".titlebar", "border", "0"),
    ("apps/desktop/src/renderer/src/styles/replica.css", ".titlebar-thread", "color", "var(--text-main)"),
    ("apps/desktop/src/renderer/src/styles/replica.css", ".titlebar-separator", "background", "var(--border-color)"),
)
LEGACY_RETAINED = (
    ("app.css", ".titlebar", "height", "var(--height-titlebar)"),
    ("app.css", ".titlebar", "display", "flex"),
    ("app.css", ".titlebar", "align-items", "center"),
    ("app.css", ".titlebar", "justify-content", "space-between"),
    ("app.css", ".titlebar", "padding", "0 14px"),
    ("app.css", ".titlebar", "z-index", "50"),
    ("app.css", ".titlebar", "-webkit-app-region", "drag"),
    ("replica.css", ".titlebar", "flex", "0 0 var(--height-titlebar)"),
    ("replica.css", ".titlebar", "min-height", "var(--height-titlebar)"),
    ("replica.css", ".titlebar", "padding", "0 10px 0 14px"),
    ("replica.css", ".titlebar", "gap", "12px"),
    ("replica.css", ".titlebar", "justify-content", "flex-start"),
)

COMPONENT_FRAGMENTS = (
    'import "../styles/titlebar.css";',
    '<header className="titlebar titlebar-surface">',
)

STYLE_SELECTORS = (
    ".titlebar.titlebar-surface",
    ".titlebar-surface .titlebar-btn",
    ".titlebar-surface .titlebar-btn:hover",
    ".titlebar-surface .titlebar-btn.active",
    '.titlebar-surface .titlebar-btn[aria-pressed="true"]',
    ".titlebar-surface .titlebar-btn:disabled:hover",
    ".titlebar-surface .titlebar-btn:focus-visible",
    ".titlebar-surface .titlebar-thread",
    ".titlebar-surface .titlebar-separator",
)

REQUIRED_TOKENS = (
    "--cpui-background",
    "--cpui-border",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-ring",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)

BUTTON_CONTRACT_FRAGMENTS = (
    'aria-label="后退" disabled={!props.canGoBack} onClick={props.onBack}',
    'aria-label="前进" disabled={!props.canGoForward} onClick={props.onForward}',
    'aria-label="切换侧边栏" aria-pressed={props.isSidebarOpen} onClick={props.onToggleSidebar}',
    'aria-label="会话分支" disabled={!props.hasConversation} onClick={props.onOpenBranches}',
    'aria-label="打开会话浏览器" aria-pressed={props.browserOpen} disabled={!props.hasConversation} onClick={props.onOpenBrowser}',
    'aria-label="聊天选项" aria-haspopup="menu" aria-expanded={menu}',
    'aria-label="切换摘要面板" aria-pressed={props.hasConversation && props.summaryAvailable && props.isSummaryOpen} disabled={!props.hasConversation || !props.summaryAvailable} onClick={props.onToggleSummary}',
    'aria-label="新聊天" onClick={props.onNewTask}',
)

ARIA_FRAGMENTS = (
    'showsTrafficLightDots(currentCommandPlatform()) && <div className="titlebar-window-controls" aria-hidden="true"><i /><i /><i /></div>',
    'aria-label="后退"',
    'aria-label="前进"',
    'aria-label="切换侧边栏"',
    'aria-label="会话分支"',
    'aria-label="打开会话浏览器"',
    'aria-label="聊天选项"',
    'label="当前聊天选项"',
    'aria-label="切换摘要面板"',
    'aria-label="新聊天"',
)

MENU_ACTION_FRAGMENTS = (
    "props.onRename()",
    "props.onPin()",
    "props.onDelete()",
    "props.onOpenExport?.()",
    "props.onExport()",
    "props.onOpenRewind()",
    "props.onOpenContext?.()",
    "props.onOpenBranches?.()",
    "props.onOpenUsage?.()",
    "props.onOpenSettings()",
)

COPY_LIVE_FRAGMENTS = (
    'copyState === "copied" && <div className="menu-note" role="status">聊天标题已复制</div>',
    'copyState === "failed" && <div className="menu-note" role="status">无法访问剪贴板，请检查权限后重试。</div>',
)

COPY_BUSY_FRAGMENTS = (
    "ref={copyButton} data-title-copy data-menu-keep-open",
    'disabled={!props.hasConversation || copyState === "pending"}',
    'copyState === "pending" ? "正在复制…"',
)

COPY_FOCUS_FRAGMENTS = (
    "shouldFocusTitleCopyTarget(",
    "dataset.titleCopy",
    "copyButton.current?.focus();",
)

FORBIDDEN_PATTERNS = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
)

FORBIDDEN_RUNTIME = (
    "window.boss",
    "window.require",
    "ipcRenderer",
    "fetch(",
    "XMLHttpRequest",
    "localStorage",
    "sessionStorage",
    "document.cookie",
)

DANGEROUS_DOM = (
    "dangerouslySetInnerHTML",
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
)

COLOR_FUNCTIONS = re.compile(
    r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I
)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset(
    """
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
""".split()
)

NARROW_MEDIA = re.compile(r"^@media\s*\(\s*max-width\s*:\s*640px\s*\)$", re.I)
REDUCED_MEDIA = re.compile(
    r"^@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)$", re.I
)
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
MOTION_PROPERTY = re.compile(r"^(?:transition|animation)(?:-[a-z-]+)?$", re.I)
ZERO_DURATION = re.compile(r"(?<![.\d])0+(?:\.0+)?\s*(?:s|ms)\b", re.I)
FUNCTION_CALL = re.compile(r"\b(?:cubic-bezier|steps|linear)\([^)]*\)", re.I)
BARE_ZERO = re.compile(r"(?:^|[\s,])0+(?:\.0+)?(?=$|[\s,])")
LEGACY_VAR = re.compile(r"var\(\s*--(?!cpui-)[A-Za-z0-9_-]+", re.I)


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
        if char in ("'", '"', "`"):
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


def _normalize_media(prelude: str) -> str:
    return re.sub(r"\s+", " ", prelude.strip())


def _rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    rules: list[tuple[str, str, tuple[str, ...]]] = []

    def parse(source: str, contexts: tuple[str, ...]) -> None:
        index = 0
        buffer: list[str] = []
        scope_pattern = re.compile(
            r"^(?:\.titlebar)?\.titlebar-surface(?=$|[\s.:#>+~])"
        )
        while index < len(source):
            char = source[index]
            if char == "{":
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
                    raise ValueError("样式花括号不匹配")
                body = source[index + 1:end - 1]
                if prelude.startswith("@"):
                    at_name = prelude.split(None, 1)[0].lower()
                    if at_name != "@media":
                        raise ValueError(f"发现不允许的 at-rule：{prelude}")
                    normalized = _normalize_media(prelude)
                    if normalized not in ALLOWED_MEDIA:
                        raise ValueError(f"发现不允许的媒体查询：{prelude}")
                    if contexts:
                        raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                    parse(body, contexts + (normalized,))
                else:
                    selectors = _split_selectors(prelude)
                    if not selectors or any(
                        not selector or scope_pattern.match(selector) is None
                        for selector in selectors
                    ):
                        raise ValueError(f"发现标题栏外的未作用域选择器：{prelude}")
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

    parse(css, ())
    return rules


def _rules_for_media(
    rules: list[tuple[str, str, tuple[str, ...]]], pattern: re.Pattern[str]
) -> list[tuple[str, str, tuple[str, ...]]]:
    return [
        rule
        for rule in rules
        if any(pattern.match(context) for context in rule[2])
    ]


def _narrow_problems(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    narrow_rules = _rules_for_media(rules, NARROW_MEDIA)
    if not narrow_rules:
        return ["缺少 640px 窄窗媒体查询及作用域规则"]
    if not any(
        "gap:" in body and "var(--cpui-space-1)" in body
        for _, body, _ in narrow_rules
    ):
        return ["窄窗规则必须收紧 gap 并使用 CPUI spacing 令牌"]
    return []


def _motion_problems(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    reduced_rules = _rules_for_media(rules, REDUCED_MEDIA)
    if not reduced_rules:
        return ["缺少 prefers-reduced-motion: reduce 媒体查询及作用域规则"]
    problems: list[str] = []
    base_last_index: dict[tuple[str, str], int] = {}
    reduced_last_index: dict[tuple[str, str], int] = {}
    invalid_reduced_selectors: set[str] = set()
    for index, (prelude, body, contexts) in enumerate(rules):
        reduced = any(REDUCED_MEDIA.match(context) for context in contexts)
        selectors = [selector for selector in _split_selectors(prelude) if selector]
        if reduced:
            rule_kinds: set[str] = set()
            invalid_reduced_motion = False
            for declaration in body.split(";"):
                if ":" not in declaration:
                    continue
                prop, value = declaration.split(":", 1)
                prop = prop.strip().lower()
                value = value.strip()
                if not MOTION_PROPERTY.match(prop):
                    continue
                if (
                    prop in ("transition-duration", "animation-duration")
                    and re.sub(r"\s+", "", value).lower() == "0.01ms"
                ):
                    rule_kinds.add(prop.split("-", 1)[0])
                    continue
                invalid_reduced_motion = True
                problems.append(
                    f"{prelude} 的 reduced-motion 动效声明无效：{prop}: {value}"
                )
            if invalid_reduced_motion:
                invalid_reduced_selectors.update(selectors)
            elif not rule_kinds:
                problems.append(
                    f"{prelude} 的 reduced-motion 规则必须包含精确 "
                    "transition-duration: 0.01ms 或 animation-duration: 0.01ms"
                )
            else:
                for selector in selectors:
                    for kind in rule_kinds:
                        reduced_last_index[(selector, kind)] = index
            continue
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = declaration.split(":", 1)
            prop = prop.strip().lower()
            value = value.strip()
            if not MOTION_PROPERTY.match(prop):
                continue
            if re.search(r"\bnone\b", value, re.I) or _zero_motion_value(value):
                problems.append(f"{prelude} 使用无效的动效时长或 none：{prop}: {value}")
            kind = "transition" if prop.startswith("transition") else "animation"
            for selector in selectors:
                base_last_index[(selector, kind)] = index
    for (selector, kind), base_index in sorted(base_last_index.items()):
        reduced_index = reduced_last_index.get((selector, kind))
        if reduced_index is None:
            if selector in invalid_reduced_selectors:
                continue
            problems.append(
                f"基础 {kind} 动效缺少同名 reduced-motion 覆盖：{selector}"
            )
        elif reduced_index <= base_index:
            problems.append(
                f"reduced-motion {kind} 覆盖必须位于同名基础动效之后：{selector}"
            )
    return problems


def _zero_motion_value(value: str) -> bool:
    stripped = FUNCTION_CALL.sub("", value)
    return bool(ZERO_DURATION.search(stripped) or BARE_ZERO.search(stripped))


def _declaration_colors(
    rules: list[tuple[str, str, tuple[str, ...]]]
) -> list[str]:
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


def _legacy_token_problems(text: str) -> list[str]:
    return sorted(set(LEGACY_VAR.findall(text)))


def _selector_declarations(css: str, selector: str) -> dict[str, str]:
    declarations: dict[str, str] = {}
    pattern = re.compile(rf"(?m)^{re.escape(selector)}\s*\{{([^{{}}]*)\}}")
    for match in pattern.finditer(_without_comments(css)):
        for item in match.group(1).split(";"):
            if ":" not in item:
                continue
            prop, value = item.split(":", 1)
            declarations[prop.strip().lower()] = re.sub(r"\s+", " ", value.strip())
    return declarations


def _legacy_contract_errors(app_css: str, replica_css: str) -> list[str]:
    sources = {"app.css": app_css, "replica.css": replica_css}
    errors: list[str] = []
    for filename, selector, prop, value in LEGACY_RETAINED:
        actual = _selector_declarations(sources[filename], selector).get(prop)
        if actual != value:
            errors.append(f"{filename} {selector} 缺少或修改 {prop}: {value}")
    for filename, selector, prop, value in LEGACY_DECLARATIONS:
        actual = _selector_declarations(sources[filename.split("/")[-1]], selector).get(prop)
        if actual == value:
            errors.append(f"{filename} {selector} 回流旧声明 {prop}: {value}")
    return errors


def _assert_legacy_contract_rejected(app_css: str, replica_css: str, label: str) -> None:
    if not _legacy_contract_errors(app_css, replica_css):
        raise ValueError(f"行为变异未被拒绝：{label}")


def _assert_rules_rejected(css: str, label: str) -> None:
    try:
        _rules(_without_comments(css))
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def check_structure(component: str, style: str) -> int:
    cleaned = _without_comments(style)
    app_css = read("apps/desktop/src/renderer/src/styles/app.css")
    replica_css = read("apps/desktop/src/renderer/src/styles/replica.css")
    rules = _rules(cleaned)
    ordinary_rules = [rule for rule in rules if not rule[2]]
    narrow_problems = _narrow_problems(rules)
    motion_problems = _motion_problems(rules)
    checks = (
        (all(fragment in component for fragment in COMPONENT_FRAGMENTS), "缺少 TitleBar 样式导入或根作用域标记"),
        (len(ordinary_rules) >= len(STYLE_SELECTORS), f"标题栏普通作用域规则过少：{len(ordinary_rules)}"),
        (all(selector in cleaned for selector in STYLE_SELECTORS), "缺少必需的标题栏视觉选择器"),
        (all(token in cleaned for token in REQUIRED_TOKENS), "未使用完整的 CPUI 标题栏令牌"),
        (not narrow_problems, "；".join(narrow_problems)),
        (not motion_problems, "；".join(motion_problems)),
        (not _legacy_contract_errors(app_css, replica_css), "TitleBar legacy 级联契约漂移或旧主题声明回流"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def _check_component_behaviors(component: str) -> int:
    checks = (
        (component.count("titlebar-surface") == 1, "titlebar-surface 根标记必须唯一"),
        (all(fragment in component for fragment in ARIA_FRAGMENTS), "标题栏 ARIA 或交通灯条件挂载缺失"),
        (all(fragment in component for fragment in BUTTON_CONTRACT_FRAGMENTS), "按钮禁用条件、按压语义或回调缺失"),
        (component.count("currentShortcutLabel(") >= 6, "快捷键标签数量减少"),
        (all(fragment in component for fragment in MENU_ACTION_FRAGMENTS), "聊天菜单动作缺失"),
        (
            all(fragment in component for fragment in COPY_LIVE_FRAGMENTS)
            and component.count('role="status"') == 2
            and 'aria-live="assertive"' not in component
            and 'role="alert"' not in component,
            "复制成功与失败 live region 语义缺失或数量变化",
        ),
        (
            all(fragment in component for fragment in COPY_BUSY_FRAGMENTS)
            and component.count("data-title-copy") == 1,
            "复制期间禁用条件或唯一菜单项标记缺失",
        ),
        (all(fragment in component for fragment in COPY_FOCUS_FRAGMENTS), "复制结束后的焦点回执接线缺失"),
        (all(value not in component for value in DANGEROUS_DOM), "新增危险 DOM"),
        (all(value not in component for value in FORBIDDEN_RUNTIME), "组件新增 IPC、存储或网络调用"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def _check_style_behaviors(style: str) -> int:
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    checks = (
        (not _forbidden_problems(cleaned), "样式包含外部资源、URL 或 important"),
        (not _declaration_colors(rules), "样式存在硬编码颜色"),
        (not _legacy_token_problems(cleaned), "样式使用了非 CPUI 变量令牌"),
    )
    passed = sum(expect(condition, message) for condition, message in checks)

    _assert_rules_rejected(
        f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号选择器绕过作用域"
    )
    passed += 1
    _assert_rules_rejected(
        f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}",
        "媒体查询内绕过作用域",
    )
    passed += 1
    _assert_rules_rejected(
        f"{SCOPE}x {{ color: var(--cpui-muted); }}", "作用域类名前缀绕过"
    )
    passed += 1
    _assert_rules_rejected(
        f"@supports (display: grid) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}",
        "非媒体 at-rule 绕过",
    )
    passed += 1
    _assert_rules_rejected(f"{SCOPE} {{ color: var(--cpui-muted); ", "未闭合样式块")
    passed += 1

    for value, label in (
        ("rgb(0, 0, 0)", "rgb 颜色"),
        ("hsl(0 0% 0%)", "hsl 颜色"),
        ("red", "命名颜色"),
    ):
        if not _declaration_colors([(SCOPE, f"color: {value};", ())]):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    if not _forbidden_problems("background: URL(https://example.invalid/a.png);"):
        raise ValueError("行为变异未被拒绝：大写 URL")
    passed += 1
    if not _forbidden_problems("color: red ! important;"):
        raise ValueError("行为变异未被拒绝：带空格 important")
    passed += 1
    if not _legacy_token_problems("color: var(--text-muted);"):
        raise ValueError("行为变异未被拒绝：遗留变量令牌")
    passed += 1

    missing_motion = _rules(
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition: none; } }"
    )
    if not _motion_problems(missing_motion):
        raise ValueError("行为变异未被拒绝：减少动效使用 none")
    passed += 1

    motion_baseline = (
        ".titlebar-surface .titlebar-btn { transition: color var(--cpui-motion-fast); }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition-duration: 0.01ms; } }"
    )
    if _motion_problems(_rules(motion_baseline)):
        raise ValueError("动效 mutation baseline 必须合法")
    passed += 1
    for value, label in (
        ("0.01s", "reduced 0.01s"),
        ("0.1s", "reduced 0.1s"),
        ("1s", "reduced 1s"),
        ("0", "reduced 0"),
        ("0ms", "reduced 0ms"),
        ("none", "reduced none"),
    ):
        candidate = _rules(
            ".titlebar-surface .titlebar-btn { transition: color var(--cpui-motion-fast); }\n"
            "@media (prefers-reduced-motion: reduce) { "
            f".titlebar-surface .titlebar-btn {{ transition-duration: {value}; }} }}"
        )
        if not _motion_problems(candidate):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    shorthand_reduced = _rules(
        ".titlebar-surface .titlebar-btn { transition: color var(--cpui-motion-fast); }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition: color 0.01ms; } }"
    )
    if not _motion_problems(shorthand_reduced):
        raise ValueError("行为变异未被拒绝：reduced 使用 transition 简写")
    passed += 1
    uncovered_motion = _rules(
        ".titlebar-surface .titlebar-btn { transition: color 1s; }"
    )
    if not _motion_problems(uncovered_motion):
        raise ValueError("行为变异未被拒绝：基础动效缺少 reduced-motion 覆盖")
    passed += 1
    wrong_selector_override = _rules(
        ".titlebar-surface .titlebar-btn { transition: color 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-thread { transition-duration: 0.01ms; } }"
    )
    if not _motion_problems(wrong_selector_override):
        raise ValueError("行为变异未被拒绝：reduced-motion 覆盖了错误 selector")
    passed += 1
    reduced_before_base = _rules(
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition-duration: 0.01ms; } }\n"
        ".titlebar-surface .titlebar-btn { transition: color 1s; }"
    )
    if not any(
        "之后" in problem for problem in _motion_problems(reduced_before_base)
    ):
        raise ValueError("行为变异未被拒绝：reduced-motion 覆盖位于基础动效之前")
    passed += 1
    animation_missing_override = _rules(
        ".titlebar-surface .titlebar-btn { animation: fade 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition-duration: 0.01ms; } }"
    )
    if not any(
        "缺少同名 reduced-motion 覆盖" in problem
        for problem in _motion_problems(animation_missing_override)
    ):
        raise ValueError("行为变异未被拒绝：animation 仅由 transition-duration 覆盖")
    passed += 1
    animation_override = _rules(
        ".titlebar-surface .titlebar-btn { animation: fade 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { animation-duration: 0.01ms; } }"
    )
    if _motion_problems(animation_override):
        raise ValueError("合法 animation reduced-motion 覆盖被误拒绝")
    passed += 1
    animation_shorthand_reduced = _rules(
        ".titlebar-surface .titlebar-btn { animation: fade 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { animation: fade 0.01ms; } }"
    )
    if not _motion_problems(animation_shorthand_reduced):
        raise ValueError("行为变异未被拒绝：reduced 使用 animation 简写")
    passed += 1
    animation_wrong_duration = _rules(
        ".titlebar-surface .titlebar-btn { animation: fade 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { animation-duration: 0.01s; } }"
    )
    if not _motion_problems(animation_wrong_duration):
        raise ValueError("行为变异未被拒绝：reduced animation-duration 0.01s")
    passed += 1
    combined_motion = _rules(
        ".titlebar-surface .titlebar-btn { transition: color var(--cpui-motion-fast); animation: fade 1s; }\n"
        "@media (prefers-reduced-motion: reduce) { "
        ".titlebar-surface .titlebar-btn { transition-duration: 0.01ms; animation-duration: 0.01ms; } }"
    )
    if _motion_problems(combined_motion):
        raise ValueError("合法 transition + animation reduced-motion 覆盖被误拒绝")
    passed += 1
    _assert_rules_rejected(
        f"@media (min-width: 1px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}",
        "媒体条件越界",
    )
    passed += 1
    _assert_rules_rejected(
        f"@media (max-width: 640px) {{ @media (prefers-reduced-motion: reduce) {{ "
        f"{SCOPE} {{ color: var(--cpui-muted); }} }} }}",
        "嵌套媒体查询",
    )
    passed += 1

    _assert_rules_rejected(
        f"@media (max-width: 699px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}",
        "未登记媒体条件",
    )
    passed += 1
    wrong_narrow = [(
        SCOPE,
        "gap: var(--cpui-space-1);",
        ("@media (max-width: 699px)",),
    )]
    if not _narrow_problems(wrong_narrow):
        raise ValueError("行为变异未被拒绝：窄窗断点错误")
    passed += 1

    app_css = read("apps/desktop/src/renderer/src/styles/app.css")
    replica_css = read("apps/desktop/src/renderer/src/styles/replica.css")
    _assert_legacy_contract_rejected(
        app_css.replace("  height: var(--height-titlebar);", "", 1), replica_css, "删除 app.css TitleBar height"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css, replica_css.replace("padding: 0 10px 0 14px;", "padding: 0 10px 0 14px; background: var(--bg-app);", 1), "回流 replica.css TitleBar background"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css.replace("  height: var(--height-titlebar);", "  height: var(--height-titlebar); background: var(--bg-sidebar);", 1), replica_css, "回流 app.css TitleBar background"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css.replace("  height: var(--height-titlebar);", "  height: var(--height-titlebar); border-bottom: 1px solid var(--border-color);", 1), replica_css, "回流 app.css TitleBar border"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css, replica_css.replace("padding: 0 10px 0 14px;", "padding: 0 10px 0 14px; border: 0;", 1), "回流 replica.css TitleBar border"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css, replica_css.replace("min-width: 0; -webkit-app-region", "min-width: 0; color: var(--text-main); -webkit-app-region", 1), "回流 replica.css thread color"
    )
    passed += 1
    _assert_legacy_contract_rejected(
        app_css, replica_css.replace("width: 1px; height: 16px; margin", "width: 1px; height: 16px; background: var(--border-color); margin", 1), "回流 replica.css separator background"
    )
    passed += 1
    return passed


def check_behavior(component: str, style: str) -> int:
    return _check_component_behaviors(component) + _check_style_behaviors(style)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = read(DOCS)
    body = section(docs, "check_titlebar_visual.py", DOCS)
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in body:
        raise ValueError(
            f"{DOCS} 的 check_titlebar_visual.py 小节需说明检查 {structure} 项结构、{behavior} 项行为"
        )


def main() -> int:
    try:
        component = _without_ts_comments(read(COMPONENT))
        style = read(STYLE)
        structure = check_structure(component, style)
        behavior = check_behavior(component, style)
        _check_documentation(structure, behavior)
    except (OSError, ValueError) as error:
        print(f"TitleBar visual 检查失败：{error}", file=sys.stderr)
        return 2
    print(
        f"TitleBar visual: {structure} structural checks, "
        f"{behavior} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
