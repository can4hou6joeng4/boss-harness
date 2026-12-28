#!/usr/bin/env python3
"""核对导航栏个人菜单 Popover 的 CPUI 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
PROFILE_COMPONENT = "apps/desktop/src/renderer/src/components/NavigationRailProfileMenu.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/profile-menu.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-menus.css"
SCOPE = ".ui-popover.ui-popover-portal.profile-menu.profile-menu-surface[data-popover]"
BUTTON_SCOPE = ".ui-popover.profile-menu.profile-menu-surface[data-popover]"
SURFACE = ".profile-menu-surface"
REDUCED_MEDIA = "@media (prefers-reduced-motion: reduce)"
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    BUTTON_SCOPE + " > button",
    BUTTON_SCOPE + " > button:hover",
    BUTTON_SCOPE + " > button:focus-visible",
    BUTTON_SCOPE + " > button:disabled",
    BUTTON_SCOPE + ' > button[aria-checked="true"]',
    SURFACE + " .profile-menu-identity",
    SURFACE + " .profile-avatar",
    SURFACE + " .profile-menu-identity strong",
    SURFACE + " .profile-menu-identity small",
    SURFACE + " .menu-text-icon",
    SURFACE + " > .menu-back",
    SURFACE + " > .menu-back:hover",
    SURFACE + " > .menu-back:focus-visible",
    SURFACE + " .menu-divider",
    SURFACE + " .menu-shortcut",
    SURFACE + " .menu-check",
    SURFACE + ' > button[aria-checked="true"] .menu-check',
))
ALLOWED_AT_RULES = frozenset((REDUCED_MEDIA,))
ALLOWED_NON_CPUI_VARS = frozenset(("--radius-md", "--radius-full"))
REQUIRED_TOKENS = (
    "--cpui-surface",
    "--cpui-border",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-success",
    "--cpui-background",
    "--cpui-space-1",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-5",
    "--cpui-control-height-md",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\\"), "CSS 转义绕过颜色检查"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "动效禁用 transition/animation"),
    (
        re.compile(
            r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?"
            r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b",
            re.I,
        ),
        "动效使用零时长",
    ),
)
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b", re.I), "fetch/network"),
    (
        re.compile(
            r"ipcRenderer|\bwindow\.boss\b|\bwindow\.require\b|\brequire\s*\("
            r"|\b(?:ipc|rpc)\.invoke\b",
            re.I,
        ),
        "IPC/RPC",
    ),
    (re.compile(r"\b(?:WebSocket|EventSource)\b", re.I), "network socket"),
    (
        re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I),
        "HTML injection",
    ),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
    (
        re.compile(r"\b(?:localStorage|sessionStorage)\b|\bdocument\.cookie\b", re.I),
        "storage",
    ),
    (
        re.compile(
            r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame"
            r"|requestIdleCallback)\s*\(",
            re.I,
        ),
        "timer",
    ),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (
        re.compile(
            r"\b(?:querySelector(?:All)?)(?:\s*<[^>]*>)?\s*\(|\bcreateElement\s*\(",
            re.I,
        ),
        "DOM mutation/query",
    ),
    (re.compile(r"\b(?:window\.)?document\s*\.\s*(?:body|documentElement)\b", re.I), "window document"),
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


def _rules(css: str) -> list[tuple[str | None, tuple[str, ...], str, int]]:
    cleaned = _without_comments(css)
    result: list[tuple[str | None, tuple[str, ...], str, int]] = []
    order = 0

    def walk(start: int, end: int, media: str | None) -> None:
        nonlocal order
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            prelude = cleaned[cursor:opening].strip()
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                if normalized not in ALLOWED_AT_RULES:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                if not prelude:
                    raise ValueError("样式缺少 selector")
                selectors = tuple(_split_selectors(prelude))
                if not selectors or any(not selector or selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现个人菜单外的未允许选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                result.append((media, selectors, body.strip(), order))
                order += 1
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def _declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        name = name.strip().lower()
        if name:
            result.append((name, value.strip()))
    return result


def _forbidden_style_problems(cleaned: str) -> list[str]:
    return [message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)]


def _variable_problems(cleaned: str) -> list[str]:
    problems: list[str] = []
    for name in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", cleaned):
        if not name.startswith("--cpui-") and name not in ALLOWED_NON_CPUI_VARS:
            problems.append(f"样式使用未登记变量：{name}")
    return problems


def _color_problems(rules: list[tuple[str | None, tuple[str, ...], str, int]]) -> list[str]:
    problems: list[str] = []
    for _, selectors, body, _ in rules:
        for _, value in _declarations(body):
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value):
                problems.append(f"{selectors[0]} 使用了硬编码颜色")
                break
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS:
                problems.append(f"{selectors[0]} 使用了硬编码颜色")
                break
    return problems


def _motion_problems(rules: list[tuple[str | None, tuple[str, ...], str, int]]) -> list[str]:
    problems: list[str] = []
    base_motion: dict[str, tuple[int, set[str]]] = {}
    overrides: dict[str, list[tuple[int, str]]] = {}

    for media, selectors, body, order in rules:
        declarations = _declarations(body)
        if media is None:
            kinds: set[str] = set()
            for name, _ in declarations:
                if name == "transition" or name.startswith("transition-"):
                    kinds.add("transition")
                if name == "animation" or name.startswith("animation-"):
                    kinds.add("animation")
            if kinds:
                for selector in selectors:
                    if selector in base_motion:
                        previous_order, previous_kinds = base_motion[selector]
                        base_motion[selector] = (max(previous_order, order), previous_kinds | kinds)
                    else:
                        base_motion[selector] = (order, set(kinds))
            continue

        if not declarations:
            problems.append(f"reduced-motion 缺少精确 duration 声明：{', '.join(selectors)}")
            continue
        for name, value in declarations:
            if name not in ("transition-duration", "animation-duration"):
                problems.append(f"reduced-motion 只允许精确 duration 声明：{name}")
                continue
            if value != "0.01ms":
                problems.append(f"reduced-motion 时长必须精确 0.01ms：{name}: {value}")
                continue
            kind = "transition" if name == "transition-duration" else "animation"
            for selector in selectors:
                overrides.setdefault(selector, []).append((order, kind))

    for selector, (base_order, kinds) in base_motion.items():
        entries = overrides.get(selector, [])
        covered = {kind for _, kind in entries}
        if not entries:
            problems.append(
                f"reduced-motion 缺少同 selector 覆盖：{selector}（{', '.join(sorted(kinds))}）"
            )
            continue
        for order, _ in entries:
            if order <= base_order:
                problems.append(f"reduced-motion 覆盖必须位于基础动效之后：{selector}")
                break
        missing = kinds - covered
        if missing:
            problems.append(
                f"reduced-motion 缺少同 selector 覆盖：{selector}（{', '.join(sorted(missing))}）"
            )
        if len(entries) != len(covered):
            problems.append(f"reduced-motion 存在重复覆盖：{selector}")
    for selector in overrides:
        if selector not in base_motion:
            problems.append(f"reduced-motion selector 没有对应基础动效：{selector}")
    return problems


def _style_problems(css: str) -> list[str]:
    cleaned = _without_comments(css)
    problems = _forbidden_style_problems(cleaned)
    problems += _variable_problems(cleaned)
    try:
        rules = _rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    problems += _color_problems(rules)
    problems += _motion_problems(rules)
    return problems


def _runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]


def _profile_parts(component: str, profile: str) -> tuple[str, str, str]:
    trigger_marker = '<button className="rail-avatar"'
    if component.count(trigger_marker) != 1:
        raise ValueError("个人菜单触发器必须且只能有一个")
    start = component.index(trigger_marker)
    popover_marker = '<Popover open={menu === "profile"}'
    popover_start = component.find(popover_marker, start)
    if popover_start < 0:
        raise ValueError("个人菜单 Popover 缺失")
    popover_end = component.find("</Popover>", popover_start)
    if popover_end < 0:
        raise ValueError("个人菜单 Popover 未闭合")
    popover_end += len("</Popover>")
    return component[start:popover_start], component[popover_start:popover_end], profile


def _assert_style_rejected(baseline: str, mutation: str, label: str, expected: str) -> None:
    problems = _style_problems(baseline + "\n" + mutation)
    if not any(expected in problem for problem in problems):
        raise ValueError(f"行为变异未按预期拒绝：{label}；诊断={problems}")


def _assert_rules_rejected(css: str, label: str, expected: str) -> None:
    try:
        _rules(_without_comments(css))
    except ValueError as error:
        if expected in str(error):
            return
        raise ValueError(f"selector 变异诊断不匹配：{label}；诊断={error}") from None
    raise ValueError(f"selector 变异未被拒绝：{label}")


def check_structure(component: str, profile: str, style: str) -> int:
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    trigger, popover, section = _profile_parts(component, profile)
    base_bodies: dict[str, list[str]] = {}
    for media, selectors, body, _ in rules:
        if media is not None:
            continue
        for selector in selectors:
            base_bodies.setdefault(selector, []).append(body)
    reduced_rules = [rule for rule in rules if rule[0] == REDUCED_MEDIA]
    import_line = 'import "../styles/profile-menu.css";'
    button_rule = BUTTON_SCOPE + " > button"
    focus_rule = button_rule + ":focus-visible"
    checked_rule = SURFACE + ' > button[aria-checked="true"] .menu-check'
    focus_bodies = base_bodies[focus_rule]

    checks = (
        (component.count(import_line) == 1, "个人菜单样式导入必须唯一"),
        (
            component.find(import_line) < component.find('import "../styles/navigation-rail.css";'),
            "个人菜单样式导入顺序不符合壳层加载顺序",
        ),
        ('className="profile-menu"' not in component, "仍存在缺少 surface 的旧个人菜单根标记"),
        (
            popover.count('className="profile-menu profile-menu-surface"') == 1,
            "个人菜单 Popover 必须只有一个 profile-menu profile-menu-surface 根标记",
        ),
        (
            'open={menu === "profile"}' in popover
            and 'onClose={() => setMenu(null)}' in popover
            and 'label="个人菜单"' in popover,
            "个人菜单 Popover 开关、关闭回调或标签缺失",
        ),
        (
            'aria-label="打开个人菜单"' in trigger
            and 'aria-haspopup="menu"' in trigger
            and 'aria-expanded={menu === "profile"}' in trigger,
            "个人菜单触发器 ARIA 契约缺失",
        ),
        (
            'setMenu(menu === "profile" ? null : "profile")' in trigger,
            "个人菜单触发器开关行为改变",
        ),
        (
            'profileView === "main"' in section and 'profileView === "appearance"' in section,
            "个人菜单主视图或外观分支缺失",
        ),
        (section.count('onProfileViewChange("main")') == 2, "个人菜单返回主视图入口数量改变"),
        (section.count('onProfileViewChange("appearance")') == 1, "个人菜单外观视图入口数量改变"),
        (section.count('onProfileViewChange("help")') == 1, "个人菜单帮助视图入口数量改变"),
        (
            section.count('aria-haspopup="menu" aria-expanded={profileViewAriaState === "appearance"}') == 1
            and section.count('aria-haspopup="menu" aria-expanded={profileViewAriaState === "help"}') == 1,
            "个人菜单平铺视图入口 aria-expanded 必须绑定对应子视图",
        ),
        (section.count("data-menu-keep-open") == 4, "个人菜单视图切换保持打开契约改变"),
        (
            section.count('role="menuitemradio"') == 2
            and "aria-checked={!isDark}" in section
            and "aria-checked={isDark}" in section,
            "个人菜单主题单选项语义缺失",
        ),
        (
            trigger.count('aria-haspopup="menu"') == 1
            and section.count('aria-haspopup="menu"') == 2,
            "个人菜单 aria-haspopup 契约改变",
        ),
        (
            section.count('<span className="profile-avatar" aria-hidden="true">BO</span>') == 1,
            "个人菜单装饰头像必须隐藏于无障碍树",
        ),
        (
            len(re.findall(r'<span className="menu-text-icon" aria-hidden="true">[^<]*</span>', section)) == 3,
            "个人菜单装饰文字图标必须全部隐藏于无障碍树",
        ),
        (
            all(
                fragment in section
                for fragment in (
                    "openSettings()",
                    'openSettings("about")',
                    'openSettings("appearance")',
                    'openSettings("connections")',
                )
            ),
            "个人菜单设置入口回调缺失",
        ),
        ("onClick={onOpenCustomize}" in section, "个人菜单自定导航栏回调缺失"),
        (section.count("onOpenShortcuts()") == 2, "个人菜单快捷键入口契约改变"),
        (section.count("onToggleTheme()") == 2, "个人菜单主题切换回调契约改变"),
        (
            "harnessUp" in section and "onOpenHelp()" in section,
            "个人菜单连接状态或使用说明入口缺失",
        ),
        (not LEGACY_STYLE.exists(), "navigation-menus.css 应已退役"),
        (len(rules) == 18, "个人菜单样式规则数量不符"),
        (
            {selector for _, selectors, _, _ in rules for selector in selectors} == ALLOWED_SELECTORS,
            "个人菜单 selector 集合与白名单不一致",
        ),
        (
            len(reduced_rules) == 1 and reduced_rules[0][1] == (button_rule,),
            "个人菜单 reduced-motion 规则数量或 selector 不符",
        ),
        (all(token in cleaned for token in REQUIRED_TOKENS), "个人菜单 CPUI 令牌不完整"),
        (
            "width: 252px;" in base_bodies[SCOPE][0]
            and "max-width: calc(100vw - var(--cpui-space-5));" in base_bodies[SCOPE][0],
            "个人菜单宽度或窄屏上限契约缺失",
        ),
        (
            all(
                fragment in base_bodies[SURFACE + " .profile-avatar"][0]
                for fragment in (
                    "background: var(--cpui-success);",
                    "color: var(--cpui-background);",
                    "width: var(--cpui-control-height-md);",
                    "height: var(--cpui-control-height-md);",
                )
            ),
            "个人菜单头像 CPUI 样式契约缺失",
        ),
        (
            any(
                "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);"
                in body
                and "outline-offset: calc(var(--cpui-focus-ring-offset) * -1);" in body
                for body in focus_bodies
            ),
            "个人菜单焦点环令牌契约缺失",
        ),
        (
            "color: var(--cpui-success);" in base_bodies[checked_rule][0],
            "个人菜单选中项勾选颜色缺失",
        ),
        (
            re.sub(r"\s+", " ", reduced_rules[0][2]).strip() == "transition-duration: 0.01ms;",
            "个人菜单 reduced-motion 必须仅使用精确 0.01ms transition-duration",
        ),
    )
    return sum(expect(condition, message) for condition, message in checks)


def check_behavior(component: str, profile: str, style: str) -> int:
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    _, _, section = _profile_parts(component, profile)
    checks = (
        (not _forbidden_style_problems(cleaned), "个人菜单样式包含禁止内容"),
        (not _color_problems(rules), "个人菜单样式使用硬编码颜色"),
        (not _variable_problems(cleaned), "个人菜单样式使用未登记变量"),
        (not _motion_problems(rules), "个人菜单 reduced-motion 覆盖不完整"),
        (
            all(
                legacy not in cleaned
                for legacy in ("--text-", "--border-", "--panel-", "--accent-", "--btn-")
            ),
            "个人菜单样式残留旧主题变量",
        ),
        (not _runtime_diagnostics(section), "个人菜单区块新增未登记 runtime 能力"),
    )
    passed = sum(expect(condition, message) for condition, message in checks)

    baseline = "\n".join((
        f"{SCOPE} {{ color: var(--cpui-foreground); transition: opacity var(--cpui-motion-fast); }}",
        f"@media (prefers-reduced-motion: reduce) {{ {SCOPE} {{ transition-duration: 0.01ms; }} }}",
    ))
    if _style_problems(baseline):
        raise ValueError(f"mutation baseline 必须是合法样式：{_style_problems(baseline)}")
    passed += 1

    selector_mutations = (
        (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号越界 selector", "未允许选择器"),
        (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "类名前缀越界 selector", "未允许选择器"),
        (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代 selector", "未允许选择器"),
        (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "宽泛后代 selector", "未允许选择器"),
        (
            f"@media (max-width: 640px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}",
            "未允许的窄窗媒体查询",
            "不允许的 at-rule",
        ),
        (
            f"@media (prefers-reduced-motion: reduce) {{ @media (max-width: 640px) "
            f"{{ {SCOPE} {{ color: var(--cpui-muted); }} }} }}",
            "嵌套媒体查询",
            "不允许嵌套媒体查询",
        ),
        (
            f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}",
            "嵌套 CSS",
            "未解析的嵌套样式块",
        ),
    )
    for mutation, label, expected in selector_mutations:
        _assert_rules_rejected(style + "\n" + mutation, label, expected)
        passed += 1

    style_mutations = (
        (f"{SCOPE} {{ background: URL(https://example.invalid/a.png); }}", "外部 URL", "样式引入外部 URL"),
        (f"{SCOPE} {{ color: #000; }}", "hex 颜色", "硬编码颜色"),
        (f"{SCOPE} {{ color: rgb(0, 0, 0); }}", "rgb 颜色", "硬编码颜色"),
        (f"{SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl 颜色", "硬编码颜色"),
        (f"{SCOPE} {{ color: rebeccapurple; }}", "命名颜色", "硬编码颜色"),
        (f"{SCOPE} {{ color: fuchsia; }}", "扩展命名颜色", "硬编码颜色"),
        (f"{SCOPE} {{ background: color(display-p3 0 0 0); }}", "color 函数", "硬编码颜色"),
        (f"{SCOPE} {{ color: r\\65 d; }}", "CSS 转义", "CSS 转义绕过颜色检查"),
        (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important", "样式使用 important"),
        (f"{SCOPE} {{ transition: none; }}", "transition none", "动效禁用 transition/animation"),
        (f"{SCOPE} {{ animation: none; }}", "animation none", "动效禁用 transition/animation"),
        (f"{SCOPE} {{ transition: opacity 0s ease; }}", "transition 0s", "动效使用零时长"),
        (f"{SCOPE} {{ transition-duration: 0ms; }}", "duration 0ms", "动效使用零时长"),
        (f"{SCOPE} {{ transition: opacity 0.0s ease; }}", "transition 0.0s", "动效使用零时长"),
        (f"{SCOPE} {{ color: var(--text-main); }}", "旧主题变量", "未登记变量"),
        ("@import url(\"https://example.invalid/a.css\");", "import", "样式引入外部资源"),
    )
    for mutation, label, expected in style_mutations:
        problems = _style_problems(style + "\n" + mutation)
        if not any(expected in problem for problem in problems):
            raise ValueError(f"样式变异未按预期拒绝：{label}；诊断={problems}")
        passed += 1

    motion_mutations = (
        (
            style.replace("transition-duration: 0.01ms", "transition-duration: 0.02ms", 1),
            "错误 reduced-motion 时长",
            "reduced-motion 时长必须精确 0.01ms",
        ),
        (
            style.replace("transition-duration: 0.01ms", "transition-duration: 0.010ms", 1),
            "reduced-motion 时长精度",
            "reduced-motion 时长必须精确 0.01ms",
        ),
    )
    media_marker = "@media (prefers-reduced-motion: reduce)"
    media_index = style.index(media_marker)
    media_block = style[media_index:]
    base_block = style[:media_index]
    motion_mutations += (
        (base_block, "缺少 reduced-motion 覆盖", "缺少同 selector 覆盖"),
        (
            media_block + "\n" + base_block,
            "reduced-motion 覆盖早于基础动效",
            "覆盖必须位于基础动效之后",
        ),
        (
            base_block.replace(
                "transition: background-color var(--cpui-motion-fast), color var(--cpui-motion-fast);",
                "color: var(--cpui-muted);",
                1,
            ) + media_block,
            "reduced-motion 覆盖缺少基础 transition",
            "没有对应基础动效",
        ),
        (
            style + f"\n{SURFACE} .menu-check {{ transition: opacity var(--cpui-motion-fast); }}",
            "缺少新增 selector 的 reduced-motion 覆盖",
            "缺少同 selector 覆盖",
        ),
    )
    for mutated, label, expected in motion_mutations:
        problems = _style_problems(mutated)
        if not any(expected in problem for problem in problems):
            raise ValueError(f"动效变异未按预期拒绝：{label}；诊断={problems}")
        passed += 1

    comments = style + "\n/* url(https://example.invalid) and #fff are inert */"
    if _style_problems(comments):
        raise ValueError(f"注释中的 inert URL 或颜色不应误报：{_style_problems(comments)}")
    passed += 1

    runtime_mutations = (
        ('fetch("x")', "fetch/network"),
        ("new XMLHttpRequest()", "fetch/network"),
        ('ipcRenderer.invoke("x")', "IPC/RPC"),
        ('window.boss.request("x")', "IPC/RPC"),
        ('window.require("fs")', "IPC/RPC"),
        ('require("fs")', "IPC/RPC"),
        ('localStorage.setItem("x", "y")', "storage"),
        ("document.cookie", "storage"),
        ("setTimeout(() => {}, 1)", "timer"),
        ("requestAnimationFrame(() => {})", "timer"),
        ('postMessage("x")', "postMessage"),
        ("element.innerHTML = value", "HTML injection"),
        ('document.querySelector<HTMLElement>("x")', "DOM mutation/query"),
        ('document.createElement("div")', "DOM mutation/query"),
        ("window.document.body", "window document"),
        ('new WebSocket("wss://example.test")', "network socket"),
        ('new EventSource("https://example.test/events")', "network socket"),
        ('eval("x")', "dynamic code"),
        ('new Function("return 1")', "dynamic code"),
        ('import("x")', "dynamic code"),
    )
    for mutation, expected in runtime_mutations:
        diagnostics = _runtime_diagnostics(section + "\n" + mutation)
        if expected not in diagnostics:
            raise ValueError(f"runtime 变异未被拒绝：{mutation}；诊断={diagnostics}")
        passed += 1
    aria_mutations = (
        (
            profile.replace(
                'aria-expanded={profileViewAriaState === "appearance"}',
                'aria-expanded={false}',
                1,
            ),
            "外观入口硬编码 aria-expanded",
        ),
        (
            profile.replace(
                'aria-expanded={profileViewAriaState === "help"}',
                'aria-expanded={profileViewAriaState === "appearance"}',
                1,
            ),
            "帮助入口错误复用外观状态",
        ),
    )
    for mutated, label in aria_mutations:
        _, _, mutated_section = _profile_parts(component, mutated)
        if (
            mutated_section.count('aria-haspopup="menu" aria-expanded={profileViewAriaState === "appearance"}') != 1
            or mutated_section.count('aria-haspopup="menu" aria-expanded={profileViewAriaState === "help"}') != 1
        ):
            passed += 1
            continue
        raise ValueError(f"ARIA 变异未被拒绝：{label}")
    return passed


def main() -> int:
    try:
        component = _without_ts_comments(read(ROOT / COMPONENT))
        profile = _without_ts_comments(read(ROOT / PROFILE_COMPONENT))
        style = read(STYLE)
        structures = check_structure(component, profile, style)
        behaviors = check_behavior(component, profile, style)
    except (OSError, ValueError) as error:
        print(f"Profile menu visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Profile menu visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

