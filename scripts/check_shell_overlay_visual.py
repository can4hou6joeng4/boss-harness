#!/usr/bin/env python3
"""核对 AppShell 浮层确认与示例会话预览徽标的 CPUI scoped 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import parse_rules, selector_mentions_class, strip_comments  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/AppShell.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/shell-overlay.css"
STYLES = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_shell_overlay_visual.py"

SCOPE = ".app-shell-surface"
CONFIRM = f"{SCOPE} .workspace-leave-confirm"
BADGE = f"{SCOPE} .conversation-preview-badge"
SUMMARY_BADGE = f"{SCOPE}.with-summary .conversation-preview-badge"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = frozenset((NARROW, REDUCED))
ALLOWED_SELECTORS = {
    None: frozenset((
        CONFIRM,
        CONFIRM + " > button",
        CONFIRM + " > button:hover",
        CONFIRM + " > button:focus-visible",
        CONFIRM + " > button:last-of-type",
        CONFIRM + " > button:disabled",
        BADGE,
        SUMMARY_BADGE,
    )),
    NARROW: frozenset((CONFIRM,)),
    REDUCED: frozenset((CONFIRM + " > button",)),
}
REQUIRED_DECLARATIONS = {
    (None, CONFIRM): (
        ("display", "flex"),
        ("align-items", "center"),
        ("justify-content", "center"),
        ("flex-wrap", "wrap"),
        ("gap", "var(--cpui-space-2)"),
        ("margin-top", "0"),
        ("padding", "var(--cpui-space-2) var(--cpui-space-3)"),
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "var(--radius-md)"),
        ("background", "var(--cpui-surface)"),
        ("color", "var(--cpui-muted)"),
        ("font-size", "11px"),
        ("line-height", "1.45"),
        ("overflow-wrap", "anywhere"),
        ("position", "absolute"),
        ("top", "10px"),
        ("left", "50%"),
        ("transform", "translateX(-50%)"),
        ("z-index", "6"),
        ("max-width", "calc(100% - 48px)"),
        ("box-shadow", "var(--shadow-popup)"),
    ),
    (None, CONFIRM + " > button"): (
        ("min-height", "var(--cpui-control-height-sm)"),
        ("padding", "0 var(--cpui-space-3)"),
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "var(--radius-sm)"),
        ("background", "transparent"),
        ("color", "var(--cpui-foreground)"),
        ("font-size", "11px"),
        ("cursor", "pointer"),
        (
            "transition",
            "background-color var(--cpui-motion-fast), border-color var(--cpui-motion-fast), "
            "color var(--cpui-motion-fast)",
        ),
    ),
    (None, CONFIRM + " > button:hover"): (("background", "var(--cpui-background)"),),
    (None, CONFIRM + " > button:focus-visible"): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    (None, CONFIRM + " > button:last-of-type"): (
        ("color", "var(--cpui-muted)"),
        ("border-color", "transparent"),
    ),
    (None, CONFIRM + " > button:disabled"): (
        ("opacity", ".5"),
        ("cursor", "default"),
        ("background", "transparent"),
    ),
    (None, BADGE): (
        ("position", "absolute"),
        ("left", "20px"),
        ("top", "11px"),
        ("color", "var(--cpui-muted)"),
        ("background", "var(--cpui-background)"),
        ("font-size", "10px"),
        ("border-radius", "var(--radius-sm)"),
        ("padding", "3px 6px"),
        ("z-index", "5"),
    ),
    (None, SUMMARY_BADGE): (("top", "12px"),),
    (NARROW, CONFIRM): (
        ("max-width", "calc(100% - 24px)"),
        ("padding", "var(--cpui-space-2)"),
    ),
    (REDUCED, CONFIRM + " > button"): (("transition-duration", "0.01ms"),),
}
ALLOWED_VARS = frozenset(("--radius-sm", "--radius-md", "--shadow-popup"))
REQUIRED_TOKENS = (
    "--cpui-background",
    "--cpui-border",
    "--cpui-control-height-sm",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-focus-ring-width",
    "--cpui-foreground",
    "--cpui-motion-fast",
    "--cpui-muted",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-surface",
)
OLD_VAR = re.compile(r"--(?:bg-|text-|panel-|border-|btn-|accent-|composer-|elevation-|shadow-)")
VAR_REFERENCE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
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
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 !important"),
    (re.compile(r"@import\b|@font-face\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\\"), "样式包含 CSS 转义"),
    (re.compile(r"::[A-Za-z-]+"), "样式包含伪元素"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "样式禁用动效"),
    (
        re.compile(
            r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?"
            r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b",
            re.I,
        ),
        "样式使用零时长动效",
    ),
    (
        re.compile(
            r"(?:^|[;{}\s])(?:content|pointer-events|user-select|filter|clip-path|visibility)\s*:",
            re.I,
        ),
        "样式包含禁止的布局或内容属性",
    ),
    (re.compile(r"(?:^|[;{}\s])display\s*:\s*none\b", re.I), "样式隐藏必需内容"),
)
RUNTIME = re.compile(
    r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame|"
    r"requestIdleCallback|eval|Function|postMessage)\s*\("
    r"|\b(?:window\.boss|ipcRenderer|localStorage|sessionStorage|document\.cookie)\b"
    r"|dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML",
    re.I,
)
CONFIRM_BLOCK = re.compile(
    r'\{pendingWorkspaceLeave && page === "skills" && '
    r'<div className="home-suggestion-confirm workspace-leave-confirm" '
    r'role="alert" data-workspace-leave-confirm>.*?</div>\}',
    re.S,
)
BADGE_BLOCK = re.compile(
    r'\{props\.simulateLocal && <div className="conversation-preview-badge">'
    r'示例会话 · 交互预览</div>\}',
)
CONFIRM_FRAGMENTS = (
    ("workspaceInstructionsSavingState ? <>", "离开确认条缺少保存中分支"),
    ("工作区常驻说明正在保存；完成前不能离开「技能与工具」页。", "离开确认条保存中文案改变"),
    (
        "onClick={() => setPendingWorkspaceLeave(null)}>知道了</button>",
        "离开确认条「知道了」回调或文案改变",
    ),
    (
        "工作区常驻说明还有未保存的修改；离开「技能与工具」页会丢弃它们。",
        "离开确认条未保存文案改变",
    ),
    (
        "onClick={() => resolveWorkspaceLeave(true)}>丢弃并离开</button>",
        "离开确认条「丢弃并离开」回调或文案改变",
    ),
    (
        "onClick={() => resolveWorkspaceLeave(false)}>继续编辑</button>",
        "离开确认条「继续编辑」回调或文案改变",
    ),
)
FOCUS_FRAGMENTS = (
    (
        'useInlineConfirmFocus(pendingWorkspaceLeave !== null && page === "skills" ? '
        "pendingWorkspaceLeave.kind : null, () =>",
        "离开确认条焦点 hook 接线缺失",
    ),
    (
        'document.querySelector<HTMLElement>("#workspace-instructions-text:not(:disabled)")',
        "离开确认条文本域焦点回退缺失",
    ),
    (
        '?? document.querySelector<HTMLElement>(".context-panel-instructions-editor")',
        "离开确认条编辑器容器焦点回退缺失",
    ),
    ("?? sidebarMainHeadingRef.current);", "离开确认条侧栏标题焦点回退缺失"),
)
STATE_FRAGMENTS = (
    ("const workspaceLeaveBlocked = (): boolean =>", "离开保护判定函数缺失"),
    (
        'page === "skills" && (workspaceInstructionsDirty.current || '
        "workspaceInstructionsSaving.current) && !workspaceLeaveBypass.current;",
        "离开保护判定条件改变",
    ),
    ("if (workspaceInstructionsSaving.current) return;", "保存中禁止离开的保护缺失"),
    ("workspaceLeaveBypass.current = true;", "确认后重放放行标记缺失"),
    ("workspaceLeaveBypass.current = false;", "重放后恢复保护标记缺失"),
    ("loginEntry(pending.direct, true)", "登录入口确认后重放契约缺失"),
    ('kind: "route"', "离开意图缺少 route"),
    ('kind: "history"', "离开意图缺少 history"),
    ('kind: "new-task"', "离开意图缺少 new-task"),
    ('kind: "template"', "离开意图缺少 template"),
    ('kind: "skill"', "离开意图缺少 skill"),
    ('kind: "login"', "离开意图缺少 login"),
)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}: {error}") from None


def expect(condition: bool, message: str, counts: list[int], *, behavior: bool = False) -> None:
    if not condition:
        raise ValueError(message)
    counts[1 if behavior else 0] += 1


def matching_brace(text: str, opening: int, end: int) -> int:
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


def style_rules(css: str) -> list[tuple[str | None, str, str, int]]:
    cleaned = strip_comments(css)
    result: list[tuple[str | None, str, str, int]] = []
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
            prelude = " ".join(cleaned[cursor:opening].split())
            closing = matching_brace(cleaned, opening, end)
            if closing < 0 or closing > end:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None:
                    raise ValueError(f"禁止嵌套媒体查询：{prelude}")
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "," in prelude:
                    raise ValueError(f"禁止逗号分组 selector：{prelude}")
                if "*" in prelude or "\\" in prelude or "[" in prelude or re.search(
                    r":(?:is|where|has)\(", prelude, re.I
                ):
                    raise ValueError(f"selector 含禁止的宽泛或绕过形式：{prelude}")
                if prelude not in ALLOWED_SELECTORS.get(media, frozenset()):
                    raise ValueError(f"越界或未登记 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"禁止嵌套 CSS 规则：{prelude}")
                result.append((media, prelude, body.strip(), order))
                order += 1
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        name = name.strip().lower()
        if name:
            result.append((name, " ".join(value.split())))
    return result


def color_problems(parsed: list[tuple[str | None, str, str, int]]) -> list[str]:
    problems: list[str] = []
    for _, selector, body, _ in parsed:
        for _, value in declarations(body):
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                problems.append(f"{selector} 使用硬编码颜色")
                break
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS:
                problems.append(f"{selector} 使用硬编码颜色")
                break
    return problems


def variable_problems(cleaned: str) -> list[str]:
    problems: list[str] = []
    for name in VAR_REFERENCE.findall(cleaned):
        if name.startswith("--cpui-") or name in ALLOWED_VARS:
            continue
        if OLD_VAR.match(name):
            problems.append(f"样式残留旧主题变量：{name}")
        else:
            problems.append(f"样式使用未登记变量：{name}")
    return problems


def motion_problems(parsed: list[tuple[str | None, str, str, int]]) -> list[str]:
    problems: list[str] = []
    base: dict[str, tuple[int, set[str]]] = {}
    overrides: dict[str, list[tuple[int, str]]] = {}
    for media, selector, body, order in parsed:
        pairs = declarations(body)
        if media is None:
            kinds: set[str] = set()
            for name, value in pairs:
                if name == "transition" or name.startswith("transition-"):
                    kinds.add("transition")
                if name == "animation" or name.startswith("animation-"):
                    kinds.add("animation")
                if name in ("transition", "animation") and re.search(r"\bnone\b", value, re.I):
                    problems.append(f"{selector} 禁止禁用动效")
                if name.startswith(("transition", "animation")) and re.search(
                    r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", value, re.I
                ):
                    problems.append(f"{selector} 动效使用零时长")
            if kinds:
                previous = base.get(selector)
                if previous is None:
                    base[selector] = (order, kinds)
                else:
                    base[selector] = (max(previous[0], order), previous[1] | kinds)
            continue
        if media != REDUCED:
            continue
        if not pairs:
            problems.append("reduced-motion 缺少精确 duration 声明")
            continue
        for name, value in pairs:
            if name not in ("transition-duration", "animation-duration"):
                problems.append(f"reduced-motion 只允许精确 duration 声明：{name}")
                continue
            if value != "0.01ms":
                problems.append(f"reduced-motion 时长必须精确 0.01ms：{name}: {value}")
                continue
            kind = "transition" if name == "transition-duration" else "animation"
            overrides.setdefault(selector, []).append((order, kind))
    for selector, (base_order, kinds) in base.items():
        entries = overrides.get(selector, [])
        if not entries:
            problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
            continue
        if any(order <= base_order for order, _ in entries):
            problems.append(f"reduced-motion 覆盖必须位于基础动效之后：{selector}")
        covered = {kind for _, kind in entries}
        if kinds - covered:
            problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
        if len(entries) != len(covered):
            problems.append(f"reduced-motion 存在重复覆盖：{selector}")
    for selector in overrides:
        if selector not in base:
            problems.append(f"reduced-motion selector 没有对应基础动效：{selector}")
    return problems


def style_problems(css: str) -> list[str]:
    cleaned = strip_comments(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)]
    problems += variable_problems(cleaned)
    try:
        parsed = style_rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    problems += color_problems(parsed)
    problems += motion_problems(parsed)
    expected_keys = set(REQUIRED_DECLARATIONS)
    actual_keys = {(media, selector) for media, selector, _, _ in parsed}
    if actual_keys != expected_keys or len(parsed) != len(expected_keys):
        problems.append("scoped selector 或媒体上下文集合漂移")
    for media, selector, body, _ in parsed:
        expected = REQUIRED_DECLARATIONS.get((media, selector))
        if expected is None:
            continue
        actual = declarations(body)
        if len(actual) != len(expected) or set(actual) != set(expected):
            problems.append(f"{selector} 声明集合发生漂移")
    if not all(token in cleaned for token in REQUIRED_TOKENS):
        problems.append("CPUI 令牌不完整")
    if cleaned.count("position:") != 2 or cleaned.count("z-index:") != 2:
        problems.append("浮层定位或层级声明数量改变")
    return problems


def component_contract_checks(component: str) -> list[tuple[bool, str]]:
    checks: list[tuple[bool, str]] = []
    checks.append((component.count("app-container app-shell-surface") == 1, "AppShell 根 marker 必须唯一"))
    checks.append((
        component.count('className="home-suggestion-confirm workspace-leave-confirm"') == 1,
        "离开确认条 marker 必须唯一",
    ))
    checks.append((component.count("data-workspace-leave-confirm") == 1, "离开确认条 data 标记必须唯一"))
    confirm = CONFIRM_BLOCK.search(component)
    checks.append((confirm is not None, "离开确认条结构、ARIA 或状态门禁契约缺失"))
    confirm_snippet = confirm.group(0) if confirm else ""
    checks.append((
        confirm_snippet.count('role="alert"') == 1,
        "离开确认条必须保留唯一 role=alert",
    ))
    checks.append((
        confirm_snippet.count("<button") == 3 and confirm_snippet.count('type="button"') == 3,
        "离开确认条按钮集合改变",
    ))
    for fragment, message in CONFIRM_FRAGMENTS:
        checks.append((fragment in confirm_snippet, message))
    checks.append((not RUNTIME.search(confirm_snippet), "离开确认条包含危险 runtime"))
    badge = BADGE_BLOCK.search(component)
    checks.append((badge is not None, "预览徽标条件、文案或结构契约缺失"))
    badge_snippet = badge.group(0) if badge else ""
    checks.append((
        component.count('className="conversation-preview-badge"') == 1,
        "预览徽标 marker 必须唯一",
    ))
    checks.append(("props.simulateLocal &&" in badge_snippet, "预览徽标必须受 simulateLocal 门禁"))
    checks.append(("示例会话 · 交互预览" in badge_snippet, "预览徽标文案改变"))
    checks.append((
        not re.search(r'role=|aria-|tabIndex=|onClick=|<button', badge_snippet),
        "预览徽标不得新增交互或 ARIA",
    ))
    checks.append((not RUNTIME.search(badge_snippet), "预览徽标包含危险 runtime"))
    pane_at = component.find('<div className="conversation-pane">')
    badge_at = component.find('{props.simulateLocal && <div className="conversation-preview-badge">')
    error_at = component.find('<ErrorBoundary key={props.activeSession?.id')
    checks.append((0 <= pane_at < badge_at < error_at, "预览徽标必须位于会话区 ErrorBoundary 之前"))
    for fragment, message in FOCUS_FRAGMENTS:
        checks.append((fragment in component, message))
    for fragment, message in STATE_FRAGMENTS:
        checks.append((fragment in component, message))
    checks.append(("simulateLocal={props.simulateLocal}" in component, "ConversationArea simulateLocal 透传缺失"))
    checks.append(("preview={props.simulateLocal ?? true}" in component, "RightPanel simulateLocal 透传缺失"))
    return checks


def component_problems(component: str) -> list[str]:
    return [message for ok, message in component_contract_checks(component) if not ok]


def legacy_css_problems(styles: dict[str, str]) -> list[str]:
    problems: list[str] = []
    for name, css in styles.items():
        if name == STYLE.name:
            continue
        try:
            parsed = parse_rules(css)
        except ValueError as error:
            problems.append(f"{name}: {error}")
            continue
        for rule in parsed:
            if selector_mentions_class(rule.selector, "workspace-leave-confirm") or selector_mentions_class(
                rule.selector, "conversation-preview-badge"
            ):
                context = " ".join(rule.contexts)
                prefix = f"{context} " if context else ""
                problems.append(f"{name} 回流旧级联：{prefix}{rule.selector}")
    return problems


def validate() -> tuple[int, int]:
    component = read(COMPONENT)
    main = read(MAIN)
    style = read(STYLE)
    docs = read(DOCS)
    manifest = read(MANIFEST)
    styles = {path.name: read(path) for path in sorted(STYLES.glob("*.css"))}
    counts = [0, 0]
    for ok, message in component_contract_checks(component):
        expect(ok, message, counts)
    app_index = main.find('import "./styles/app.css";')
    replica_index = main.find('import "./styles/replica.css";')
    shell_index = main.find('import "./styles/shell-surface.css";')
    overlay_index = main.find('import "./styles/shell-overlay.css";')
    expect(
        0 <= app_index < replica_index < shell_index < overlay_index
        and main.count('import "./styles/shell-overlay.css";') == 1,
        "shell-overlay.css 必须在 app / replica / shell-surface 后唯一导入",
        counts,
    )
    problems = style_problems(style)
    expect(not problems, "样式契约失败：" + "；".join(problems), counts)
    parsed = style_rules(style)
    expect(len(parsed) == len(REQUIRED_DECLARATIONS), "样式规则数量不符合登记范围", counts)
    expect(all(token in style for token in REQUIRED_TOKENS), "CPUI token 不完整", counts)
    expect(f"{CONFIRM} > button:focus-visible" in style, "确认按钮缺少 focus-visible 规则", counts)
    expect(NARROW in style and REDUCED in style, "缺少 640px 窄窗或 reduced-motion 规则", counts)
    legacy_problems = legacy_css_problems(styles)
    expect(not legacy_problems, "旧样式回流：" + "；".join(legacy_problems), counts)
    expect(
        f"### `{SCRIPT}`" in docs and f"(#{SCRIPT[:-3].replace('_', '_')}py)" in docs,
        "技术参考缺少 check_shell_overlay_visual.py 索引或小节",
        counts,
    )
    expect(
        f"Verify Shell overlay visual contract  scripts/{SCRIPT}" in manifest,
        "manifest 未接线 shell overlay 守卫",
        counts,
    )

    # 组件行为 mutation：每个变异都必须触发结构或 runtime 诊断。
    component_mutations = (
        (
            component.replace("home-suggestion-confirm workspace-leave-confirm", "home-suggestion-confirm", 1),
            "确认条 marker 变异",
        ),
        (
            component.replace('role="alert" data-workspace-leave-confirm', "data-workspace-leave-confirm", 1),
            "确认条 role=alert 变异",
        ),
        (
            component.replace("工作区常驻说明正在保存；完成前不能离开「技能与工具」页。", "", 1),
            "保存中文案变异",
        ),
        (
            component.replace("resolveWorkspaceLeave(true)", "resolveWorkspaceLeave(false)", 1),
            "丢弃按钮回调变异",
        ),
        (
            component.replace("resolveWorkspaceLeave(false)", "resolveWorkspaceLeave(true)", 1),
            "继续编辑按钮回调变异",
        ),
        (
            component.replace("data-workspace-leave-confirm", "data-workspace-leave-confirm-missing", 1),
            "确认条 data 标记变异",
        ),
        (
            component.replace("{props.simulateLocal && <div", "{<div", 1),
            "预览徽标 simulateLocal 门禁变异",
        ),
        (
            component.replace("示例会话 · 交互预览", "示例会话", 1),
            "预览徽标文案变异",
        ),
        (
            component.replace(
                'className="conversation-preview-badge">',
                'className="conversation-preview-badge" role="status">',
                1,
            ),
            "预览徽标新增 ARIA 变异",
        ),
        (
            component.replace(">知道了</button>", ">知道了</button>{window.boss.request('x')}", 1),
            "确认条危险 runtime 变异",
        ),
        (
            component.replace("useInlineConfirmFocus(pendingWorkspaceLeave", "useInlineConfirmFocus(null", 1),
            "离开确认焦点 hook 变异",
        ),
        (
            component.replace("if (workspaceInstructionsSaving.current) return;", "if (false) return;", 1),
            "保存中禁止离开变异",
        ),
    )
    for mutated, label in component_mutations:
        expect(bool(component_problems(mutated)), f"组件 mutation 未拒绝：{label}", counts, behavior=True)

    # 旧级联回流 mutation。
    legacy_mutations = (
        ("replica.css", "\n.workspace-leave-confirm { color: var(--cpui-muted); }", True, "replica 裸规则回流"),
        (
            "replica.css",
            "\n.with-summary .conversation-preview-badge { top: 12px; }",
            True,
            "with-summary 预览徽标回流",
        ),
        ("app.css", "\n.conversation-preview-badge { top: 11px; }", True, "app.css 预览徽标回流"),
        (
            "replica.css",
            '\n[class~="workspace-leave-confirm"] { color: var(--cpui-muted); }',
            True,
            "属性选择器回流",
        ),
        (
            "replica.css",
            "\n:where(.conversation-preview-badge) { top: 11px; }",
            True,
            ":where 回流",
        ),
        (
            "replica.css",
            "\n.workspace\\-leave\\-confirm { color: var(--cpui-muted); }",
            True,
            "CSS 转义回流",
        ),
        (
            "replica.css",
            "\n.shell .workspace-leave-confirm, body { color: var(--cpui-muted); }",
            True,
            "祖先与逗号回流",
        ),
        (
            "replica.css",
            "\n.workspace-leave-confirm .child { color: var(--cpui-muted); }",
            True,
            "祖先位置回流",
        ),
        (
            "replica.css",
            "\n.workspace-leave-confirm-extra { color: var(--cpui-muted); }",
            False,
            "相似 class 不误报",
        ),
        (
            "replica.css",
            "\n.other-conversation-preview-badge { top: 11px; }",
            False,
            "相似预览徽标 class 不误报",
        ),
    )
    for name, addition, should_reject, label in legacy_mutations:
        mutated_styles = dict(styles)
        mutated_styles[name] = mutated_styles[name] + addition
        rejected = bool(legacy_css_problems(mutated_styles))
        expect(rejected == should_reject, f"旧级联 mutation 结果不符：{label}", counts, behavior=True)

    # scoped 样式 mutation。
    style_mutations = (
        ("\n.workspace-leave-confirm { color: var(--cpui-muted); }", "未作用域 selector"),
        ("\n.shell .workspace-leave-confirm { color: var(--cpui-muted); }", "错误祖先 selector"),
        ("\n.app-shell-surface .workspace-leave-confirm, body { color: var(--cpui-muted); }", "逗号越界"),
        ("\n.app-shell-surface .workspace-leave-confirm-extra { color: var(--cpui-muted); }", "相似 class"),
        ("\n.app-shell-surface .workspace-leave-confirm .child { color: var(--cpui-muted); }", "越界后代 selector"),
        ("\n.with-summary .conversation-preview-badge { top: 12px; }", "未作用域 with-summary"),
        (
            "\n.app-shell-surface .with-summary .conversation-preview-badge { top: 12px; }",
            "with-summary 错误层级",
        ),
        (
            "\n.app-shell-surface.with-summary .conversation-preview-badge { top: 11px; }",
            "with-summary 声明漂移",
        ),
        ("\n.app-shell-surface * { color: var(--cpui-muted); }", "通配后代"),
        (
            '\n.app-shell-surface [class~="workspace-leave-confirm"] { color: var(--cpui-muted); }',
            "属性 selector",
        ),
        (
            "\n.app-shell-surface .conversation-preview-badge::before { content: \"\"; }",
            "伪元素",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: #fff; }",
            "硬编码 hex 颜色",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { background: rgba(0, 0, 0, .08); }",
            "硬编码 rgb 颜色",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: red; }",
            "命名颜色",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: var(--text-main); }",
            "旧主题变量",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: var(--legacy-surface); }",
            "未登记变量",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: var(--cpui-muted) !important; }",
            "!important",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm { background: url(https://example.invalid/x); }",
            "外部 URL",
        ),
        ("\n@import url(https://example.invalid/a.css);", "@import"),
        (
            "\n.app-shell-surface .workspace-leave-confirm { color: \\72 ed; }",
            "CSS 转义",
        ),
        (
            "\n@media (max-width: 699px) { .app-shell-surface .workspace-leave-confirm { padding: 0; } }",
            "未登记媒体",
        ),
        (
            "\n@media (max-width: 640px) { @media (prefers-reduced-motion: reduce) "
            "{ .app-shell-surface .workspace-leave-confirm > button { transition-duration: 0.01ms; } } }",
            "嵌套媒体",
        ),
        (
            "\n.app-shell-surface .workspace-leave-confirm > button { transition: none; }",
            "transition none",
        ),
        (
            "\n.app-shell-surface .conversation-preview-badge { transition: color 0s; }",
            "零时长动效",
        ),
        (
            "\n.app-shell-surface .conversation-preview-badge { transition: color var(--cpui-motion-fast); }",
            "缺少 reduced-motion 覆盖",
        ),
        (
            "\n.app-shell-surface .conversation-preview-badge { pointer-events: none; }",
            "禁止布局属性",
        ),
    )
    for mutation, label in style_mutations:
        expect(bool(style_problems(style + mutation)), f"样式 mutation 未拒绝：{label}", counts, behavior=True)

    # reduced-motion 时长、顺序与非 duration 声明变异。
    reduced_order = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{CONFIRM} > button {{ transition-duration: 0.01ms; }} }}\n" + style
    )
    expect(bool(style_problems(reduced_order)), "reduced-motion 顺序错误未拒绝", counts, behavior=True)
    expect(
        bool(style_problems(style.replace("transition-duration: 0.01ms;", "transition-duration: 0.01s;", 1))),
        "reduced-motion 时长错误未拒绝",
        counts,
        behavior=True,
    )
    expect(
        bool(style_problems(style.replace(
            "transition-duration: 0.01ms;",
            "color: var(--cpui-muted); transition-duration: 0.01ms;",
            1,
        ))),
        "reduced-motion 非 duration 属性未拒绝",
        counts,
        behavior=True,
    )

    require_documented_counts(docs, str(DOCS), SCRIPT, counts[0], counts[1])
    return counts[0], counts[1]


def main() -> int:
    try:
        structures, behaviors = validate()
    except (OSError, ValueError) as error:
        print(f"Shell overlay visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Shell overlay visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
