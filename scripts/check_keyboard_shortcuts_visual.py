#!/usr/bin/env python3
"""核对 KeyboardShortcutsModal 的 CPUI scoped surface 与纯展示契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/KeyboardShortcutsModal.tsx"
LIST_COMPONENT = "apps/desktop/src/renderer/src/components/KeyboardShortcutList.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/keyboard-shortcuts.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_keyboard_shortcuts_visual.py"
SURFACE = ".keyboard-shortcuts-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog.shortcuts-dialog"
HEADING = SURFACE + " > .surface-heading"
HEADING_TITLE = HEADING + " h2"
CLOSE_BUTTON = HEADING + " > button"
CLOSE_FOCUS = CLOSE_BUTTON + ":focus-visible"
CONTENT = SURFACE + " .shortcuts-content"
SECTION = CONTENT + " section"
SECTION_TITLE = CONTENT + " h3"
ROW = SURFACE + " .shortcut-row"
ROW_LABEL = ROW + " > span"
KEYCAP = ROW + " kbd"
NOTE = SURFACE + " .dialog-note"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_AT_RULES = frozenset((NARROW, REDUCED))
BASE_SELECTORS = frozenset((
    ROOT_SELECTOR, HEADING, HEADING_TITLE, CLOSE_BUTTON, CLOSE_FOCUS,
    CONTENT, SECTION, SECTION_TITLE, ROW, ROW_LABEL, KEYCAP, NOTE,
))
NARROW_SELECTORS = frozenset((
    ROOT_SELECTOR, HEADING, CONTENT, SECTION, ROW,
))
REDUCED_SELECTORS = frozenset((CLOSE_BUTTON,))
ALLOWED_IN_MEDIA = {
    None: BASE_SELECTORS,
    NARROW: NARROW_SELECTORS,
    REDUCED: REDUCED_SELECTORS,
}
ALLOWED_NON_CPUI_VARS = frozenset(("--radius-sm", "--radius-md", "--font-sans"))
REQUIRED_TOKENS = (
    "--cpui-background",
    "--cpui-surface",
    "--cpui-border",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-ring",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-5",
    "--cpui-control-height-sm",
    "--cpui-control-height-md",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
STYLE_FRAGMENTS = (
    "width: min(560px, calc(100vw - 28px));",
    "max-height: min(90vh, 760px);",
    "display: grid;",
    "min-width: 0;",
    "min-height: 0;",
    "overflow: auto;",
    "overflow-wrap: anywhere;",
    "background: color-mix(in srgb, var(--cpui-background) 55%, transparent);",
    "transition-duration: 0.01ms;",
)
EXPECTED_SHORTCUTS = (
    '["⌘ K", "搜索聊天"]',
    '["⌘ ⇧ A", "通知与待审批"]',
    '["⌘ F", "在当前聊天中查找"]',
    '["⌘ N", "新聊天"]',
    '["⌘ B", "切换项目侧栏"]',
    '["⌘ ⌥ B", "切换聊天摘要"]',
    '["⌘ [ / ⌘ ]", "后退 / 前进"]',
    '["⌘ ,", "打开设置"]',
    '["⌘ /", "键盘快捷键"]',
    '["Enter", "发送消息"]',
    '["⇧ Enter", "换行"]',
    '["/", "选择快捷指令"]',
    '["↑ / ↓", "选择菜单项"]',
    '["Esc", "关闭菜单或弹窗"]',
    '["⌘ ⇧ K", "运行状态"]',
    '["⌘ ;", "快速提问"]',
    '["Esc Esc", "会话回溯 / 新建分支"]',
)
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 !important"),
    (re.compile(r"@import\b|\burl\s*\(", re.I), "样式引入外部资源"),
    (re.compile(r"\\"), "CSS 转义绕过检查"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "禁止 transition/animation: none"),
)
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\b(?:XMLHttpRequest|WebSocket|EventSource)\b", re.I), "network"),
    (re.compile(r"window\.boss|ipcRenderer|\b(?:ipc|rpc)\.invoke\b|window\.require", re.I), "IPC/RPC"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "HTML injection"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
    (re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(|\bwindow\.open\s*\(|navigator\.clipboard|document\.(?:write|execCommand)", re.I), "browser side effect"),
)
SENSITIVE_FIELDS = frozenset((
    "threadId", "itemId", "repoRoot", "apiKey", "token", "cookie",
    "password", "email", "phone", "userAgent", "baseUrl",
))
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
steelblue tan teal thistle tomato turquoise violet wheat whitesmoke yellow yellowgreen
""".split())


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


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


def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    depth = 0
    current: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if depth:
        raise ValueError("selector 括号不匹配")
    result.append("".join(current).strip())
    return result


def parse_rules(css: str) -> list[tuple[str | None, str, str, int]]:
    cleaned = without_comments(css)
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
            prelude = cleaned[cursor:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None:
                    raise ValueError("不允许嵌套 at-rule")
                if normalized not in ALLOWED_AT_RULES:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                selectors = split_selectors(prelude)
                if len(selectors) != 1:
                    raise ValueError(f"禁止逗号分组 selector：{prelude}")
                selector = selectors[0]
                if selector not in ALLOWED_IN_MEDIA[media]:
                    raise ValueError(f"未允许 selector：{selector}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式：{prelude}")
                result.append((media, selector, body.strip(), order))
                order += 1
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declaration_pairs(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def rule_problems(css: str) -> list[str]:
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return [str(error)]
    problems: list[str] = []
    seen: set[tuple[str | None, str]] = set()
    counts = {None: 0, NARROW: 0, REDUCED: 0}
    for media, selector, _, _ in rules:
        key = (media, selector)
        if key in seen:
            problems.append(f"重复 selector：{selector}")
        seen.add(key)
        counts[media] += 1
    for media, expected in ALLOWED_IN_MEDIA.items():
        actual = {selector for rule_media, selector, _, _ in rules if rule_media == media}
        missing = sorted(expected - actual)
        if missing:
            problems.append(f"缺少 {media or '基础'} selector：{missing[0]}")
        extra = sorted(actual - expected)
        if extra:
            problems.append(f"多出 {media or '基础'} selector：{extra[0]}")
        if counts[media] != len(expected):
            problems.append(f"{media or '基础'} 规则数量异常")
    return problems


def style_problems(css: str) -> list[str]:
    cleaned = without_comments(css)
    problems = [
        message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)
    ]
    problems.extend(rule_problems(cleaned))
    try:
        rules = parse_rules(cleaned)
    except ValueError:
        return problems
    base_transitions: dict[str, tuple[int, set[str]]] = {}
    reduced_overrides: dict[str, list[tuple[int, str]]] = {}
    for media, selector, body, order in rules:
        for name, value in declaration_pairs(body):
            if name == "content" or re.search(r"\battr\s*\(", value, re.I):
                problems.append("禁止 content/attr 属性内容")
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_NON_CPUI_VARS:
                problems.append(f"未登记 CSS 变量：{name}")
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_NON_CPUI_VARS:
                    problems.append(f"未登记 CSS 变量：{variable}")
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value):
                problems.append(f"硬编码颜色：{selector}")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                problems.append(f"硬编码命名颜色：{selector}")
            if re.search(r"(?<![\w.])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", value, re.I):
                problems.append("禁止零时长动效")
            if name.startswith("transition") or name.startswith("animation"):
                if media is None:
                    base_transitions.setdefault(selector, (order, set()))[1].add(name.split("-", 1)[0])
                elif media == REDUCED:
                    if name not in {"transition-duration", "animation-duration"} or value != "0.01ms":
                        problems.append("reduced-motion 只允许精确 0.01ms duration")
                    reduced_overrides.setdefault(selector, []).append((order, name.split("-", 1)[0]))
                else:
                    problems.append("窄窗规则不得加入动效")
    for selector, (base_order, kinds) in base_transitions.items():
        overrides = reduced_overrides.get(selector, [])
        for kind in kinds:
            matching = [order for order, override_kind in overrides if override_kind == kind]
            if not matching or any(order <= base_order for order in matching):
                problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
    return problems


def component_problems(component: str) -> list[str]:
    problems: list[str] = []
    fragments = (
        'import { currentCommandPlatform } from "../data/shortcuts";',
        'import { ModalSurface } from "./ModalSurface";',
        'import { KeyboardShortcutList, type KeyboardShortcutGroup } from "./KeyboardShortcutList";',
        'import "../styles/keyboard-shortcuts.css";',
        'const GROUPS: KeyboardShortcutGroup[] = [',
        '{ title: "工作区", shortcuts: [',
        '{ title: "输入", shortcuts: [',
        '{ title: "项目扩展", shortcuts: [',
        'const FOOTER = "运行中的任务可通过输入框右侧的停止按钮中断。";',
        'export function KeyboardShortcutsModal({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) {',
        "if (!isOpen) return null;",
        "const platform = currentCommandPlatform();",
        '<ModalSurface title="键盘快捷键" onClose={onClose} className="shortcuts-dialog keyboard-shortcuts-surface">',
        '<KeyboardShortcutList groups={GROUPS} platform={platform} /><p className="dialog-note">{platform === "mac" ? "macOS 使用 ⌘ 作为主修饰键；Ctrl 组合保留给输入框文本编辑。" : "Windows / Linux 使用 Ctrl 作为主修饰键，Alt 与 Shift 分别对应 macOS 的 ⌥ 与 ⇧。"}{FOOTER}</p>',
        "</ModalSurface>;",
    )
    for fragment in fragments:
        if component.count(fragment) != 1:
            problems.append(f"组件契约片段缺失或重复：{fragment[:64]}")
    for pattern, category in RUNTIME_PATTERNS:
        if pattern.search(component):
            problems.append(f"组件出现未登记 runtime 能力：{category}")
    attribute = re.compile(
        r"\b(?:aria-label|aria-describedby|aria-labelledby|title|data-[\w-]+)\s*=\s*(?:\{([^}]*)\}|\"([^\"]*)\"|'([^']*)')"
    )
    for expression, quoted_double, quoted_single in attribute.findall(component):
        value = expression or quoted_double or quoted_single
        if any(re.search(rf"\b{re.escape(field)}\b", value) for field in SENSITIVE_FIELDS):
            problems.append("敏感字段不得进入 ARIA/title/data 属性")
    return problems


def shortcut_list_problems(component: str, data_source: str | None = None) -> list[str]:
    problems: list[str] = []
    fragments = (
        'import { shortcutKeyLabel } from "../data/shortcutLabels";',
        'import type { CommandPlatform } from "../data/shortcuts";',
        'export type KeyboardShortcutGroup = {',
        'export interface KeyboardShortcutListProps {',
        'export function KeyboardShortcutList({ groups, platform }: KeyboardShortcutListProps) {',
        '<div className="shortcuts-content">{groups.map(group => <section key={group.title}><h3>{group.title}</h3>',
        '{group.shortcuts.map(([keys, description]) => <div className="shortcut-row" key={keys}><span>{description}</span><kbd>{shortcutKeyLabel(keys, platform)}</kbd></div>)}',
    )
    for fragment in fragments:
        if component.count(fragment) != 1:
            problems.append(f"列表契约片段缺失或重复：{fragment[:64]}")
    searchable = data_source if data_source is not None else component
    for shortcut in EXPECTED_SHORTCUTS:
        if shortcut not in searchable:
            problems.append(f"快捷键数据缺失：{shortcut}")
    for pattern, category in RUNTIME_PATTERNS:
        if pattern.search(component):
            problems.append(f"组件出现未登记 runtime 能力：{category}")
    attribute = re.compile(
        r"\b(?:aria-label|aria-describedby|aria-labelledby|title|data-[\w-]+)\s*=\s*(?:\{([^}]*)\}|\"([^\"]*)\"|'([^']*)')"
    )
    for expression, quoted_double, quoted_single in attribute.findall(component):
        value = expression or quoted_double or quoted_single
        if any(re.search(rf"\b{re.escape(field)}\b", value) for field in SENSITIVE_FIELDS):
            problems.append("敏感字段不得进入 ARIA/title/data 属性")
    return problems


def replica_problems(replica: str) -> list[str]:
    return [
        f"replica.css 残留旧快捷键选择器：{selector}"
        for selector in (".shortcuts-dialog", ".shortcuts-content", ".shortcut-row")
        if selector in replica
    ]


def rejected_style(style: str, expected: str) -> None:
    problems = style_problems(style)
    if not any(expected in problem for problem in problems):
        raise ValueError(f"样式变异未命中：{expected}；实际：{problems}")


def check() -> tuple[int, int]:
    component = read(COMPONENT)
    list_component = read(LIST_COMPONENT)
    style = read(STYLE)
    replica = read(REPLICA)
    docs = read(DOCS)
    structure = 0
    behavior = 0

    clean_component = component_problems(component)
    clean_list = shortcut_list_problems(list_component, component + "\n" + list_component)
    if clean_component or clean_list:
        raise ValueError("；".join(clean_component + clean_list))
    structure += 1
    clean_replica = replica_problems(replica)
    if clean_replica:
        raise ValueError("；".join(clean_replica))
    structure += 1
    if "keyboard-shortcuts.css" not in component or "keyboard-shortcuts-surface" not in component:
        raise ValueError("组件缺少 keyboard-shortcuts surface 接线")
    structure += 1

    clean_style = style_problems(style)
    if clean_style:
        raise ValueError("样式契约失败：" + "；".join(clean_style))
    structure += 1
    for fragment in STYLE_FRAGMENTS:
        if fragment not in style:
            raise ValueError(f"样式缺少关键声明：{fragment}")
        structure += 1
    for token in REQUIRED_TOKENS:
        if token not in style:
            raise ValueError(f"缺少 CPUI token：{token}")
        structure += 1
    rules = parse_rules(style)
    if len(rules) != 18:
        raise ValueError(f"scoped CSS 规则数量应为 18，实际 {len(rules)}")
    structure += 1

    mutations = (
        (component.replace("keyboard-shortcuts-surface", "keyboard-shortcuts-outside", 1), component_problems, "组件契约片段"),
        (component.replace("onClose={onClose}", "onClose={() => {}}", 1), component_problems, "组件契约片段"),
        (component.replace("<KeyboardShortcutList groups={GROUPS} platform={platform} />", "<div />", 1), component_problems, "组件契约片段"),
        (component.replace("if (!isOpen) return null;", "", 1), component_problems, "组件契约片段"),
        (list_component.replace("key={keys}", "key={description}", 1), shortcut_list_problems, "列表契约片段"),
        (list_component.replace("shortcutKeyLabel(keys, platform)", "keys", 1), shortcut_list_problems, "列表契约片段"),
        (list_component + '\nfetch("/api");', shortcut_list_problems, "runtime 能力：network"),
        (list_component + "\nwindow.boss.request('x');", shortcut_list_problems, "runtime 能力：IPC/RPC"),
        (list_component + '\nlocalStorage.setItem("x", "y");', shortcut_list_problems, "runtime 能力：storage"),
        (list_component + "\nsetTimeout(() => {}, 1);", shortcut_list_problems, "runtime 能力：timer"),
        (list_component + '\naria-label={threadId}', shortcut_list_problems, "敏感字段"),
    )
    for source, validator, expected in mutations:
        if not any(expected in problem for problem in validator(source)):
            raise ValueError(f"组件变异未拒绝：{expected}")
        behavior += 1

    style_mutations = (
        (style + "\n.keyboard-shortcuts-surface .outside { color: var(--cpui-foreground); }", "未允许 selector"),
        (style + "\n.keyboard-shortcuts-surface .shortcut-row, body { color: var(--cpui-foreground); }", "禁止逗号"),
        (style + "\n@media (max-width: 700px) { .keyboard-shortcuts-surface .shortcut-row { color: var(--cpui-foreground); } }", "不允许的 at-rule"),
        (style.replace("background: var(--cpui-surface);", "background: #fff;", 1), "硬编码颜色"),
        (style.replace("color: var(--cpui-muted);", "color: rebeccapurple;", 1), "硬编码命名颜色"),
        (style.replace("background: var(--cpui-surface);", "background: url(https://example.invalid/a);", 1), "外部资源"),
        (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "important"),
        (style.replace("background: var(--cpui-surface);", "background: var(--legacy-surface);", 1), "未登记 CSS 变量"),
        (style.replace("color: var(--cpui-muted);", "content: attr(data-secret);", 1), "content/attr"),
        (style.replace("var(--cpui-surface)", "var(--cp\\75 i-surface)", 1), "CSS 转义"),
        (style.replace("transition: border-color var(--cpui-motion-fast), background-color var(--cpui-motion-fast), color var(--cpui-motion-fast);", "transition: none;", 1), "transition/animation: none"),
        (style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1), "零时长动效"),
        (style.replace("transition-duration: 0.01ms;", "transition-duration: 0.02s;", 1), "reduced-motion 只允许精确 0.01ms"),
        (style.replace("    transition-duration: 0.01ms;\n", "", 1), "reduced-motion 未覆盖基础动效"),
        (style.replace("@media (prefers-reduced-motion: reduce)", "@media (prefers-reduced-motion: no-preference)", 1), "不允许的 at-rule"),
    )
    for mutated, expected in style_mutations:
        rejected_style(mutated, expected)
        behavior += 1
    legacy_mutation = replica + "\n.shortcuts-dialog { width: 560px; }\n"
    if not replica_problems(legacy_mutation):
        raise ValueError("replica 旧选择器变异未拒绝")
    behavior += 1

    if f"`{SCRIPT}`" not in docs:
        raise ValueError(f"{DOCS} 缺少 {SCRIPT} 小节")
    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"KeyboardShortcutsModal visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(
        f"KeyboardShortcutsModal visual: {structure} structural checks, "
        f"{behavior} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
