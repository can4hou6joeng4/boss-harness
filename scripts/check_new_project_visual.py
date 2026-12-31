#!/usr/bin/env python3
"""核对新建项目弹窗的 CPUI scoped 视觉与行为契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/ProjectDialogs.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/new-project.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_new_project_visual.py"

SCOPE = ".new-project-surface"
FORM = SCOPE + " .new-project-form"
LABEL = FORM + " > label"
INPUT = LABEL + " > input"
WARNING = FORM + " > .context-panel-warning"
BUTTON = FORM + " > .solid-button"
INPUT_FOCUS = INPUT + ":focus-visible"
BUTTON_HOVER = BUTTON + ":hover"
BUTTON_DISABLED = BUTTON + ":disabled"
BUTTON_FOCUS = BUTTON + ":focus-visible"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = frozenset((NARROW, REDUCED))
EXPECTED_RULES = frozenset((
    (None, FORM),
    (None, LABEL),
    (None, INPUT),
    (None, INPUT_FOCUS),
    (None, FORM + " > p"),
    (None, WARNING),
    (None, BUTTON),
    (None, BUTTON_HOVER),
    (None, BUTTON_DISABLED),
    (None, BUTTON_FOCUS),
    (NARROW, FORM),
    (NARROW, BUTTON),
    (REDUCED, INPUT),
    (REDUCED, BUTTON),
))
ALLOWED_SELECTORS = frozenset(selector for _, selector in EXPECTED_RULES)
ALLOWED_VARS = frozenset(("--radius-sm",))
REQUIRED_TOKENS = (
    "--cpui-foreground",
    "--cpui-muted-foreground",
    "--cpui-surface",
    "--cpui-border",
    "--cpui-danger",
    "--cpui-accent",
    "--cpui-background",
    "--cpui-ring",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-5",
    "--cpui-space-6",
    "--cpui-control-height-lg",
    "--cpui-control-height-md",
    "--cpui-motion-fast",
)
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "var(--cpui-focus-ring-offset)"
FOCUS_RULES = {
    INPUT_FOCUS: {"outline": FOCUS_OUTLINE, "outline-offset": FOCUS_OFFSET},
    BUTTON_FOCUS: {"outline": FOCUS_OUTLINE, "outline-offset": FOCUS_OFFSET},
}
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
NAMED_COLORS = frozenset("""aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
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
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen""".split())
RUNTIME_PATTERNS = (
    r"\bfetch\s*\(",
    r"\bsetTimeout\s*\(|\bsetInterval\s*\(|\bqueueMicrotask\s*\(|\brequestAnimationFrame\s*\(|\brequestIdleCallback\s*\(",
    r"ipcRenderer|window\.boss|window\.require|\b(?:ipc|rpc)\.invoke\b|\.invoke\s*\(",
    r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie",
    r"\bpostMessage\s*\(|\bWebSocket\b|\bEventSource\b|\bXMLHttpRequest\b",
    r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML",
    r"\b(?:eval|Function)\s*\(|\bimport\s*\(",
    r"\bhref\s*=|\bsrc\s*=|\bwindow\.open\b",
    r"navigator\.clipboard|document\.(?:querySelector|querySelectorAll|getElementById|createElement|write|execCommand)",
)
REQUIRED_FRAGMENTS = (
    'import "../styles/new-project.css";',
    'title="新建项目" onClose={onCloseNewProject} className="compact-dialog new-project-surface"',
    'className="dialog-form new-project-form" onSubmit={event => { event.preventDefault(); onCreateProject(); }}',
    '<label>项目名称<input autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2} value={projectName} onChange={event => onProjectNameChange(event.target.value)} placeholder="例如：核心产研团队招聘" /></label>',
    '<p>{preferencesSaveFailed ? "创建一个项目分组；本机存储不可用，重启后不会保留。" : "创建一个保存在此设备上的项目分组。"}</p>',
    '{projectNameTooLong && <p className="context-panel-warning" role="alert">项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符</p>}',
    '<button className="solid-button" disabled={!projectName.trim() || projectNameTooLong}>创建项目</button>',
)


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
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


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = strip_comments(css)
    result: list[tuple[str | None, str, str]] = []
    seen: set[tuple[str | None, str]] = set()

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "," in prelude:
                    raise ValueError(f"禁止逗号分组 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError("发现嵌套样式")
                if prelude not in ALLOWED_SELECTORS:
                    raise ValueError(f"未允许 selector：{prelude}")
                key = (media, prelude)
                if key in seen:
                    raise ValueError(f"重复 selector：{prelude}")
                seen.add(key)
                result.append((media, prelude, body.strip()))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if not chunk.strip():
            continue
        if ":" not in chunk:
            raise ValueError(f"样式声明缺少冒号：{chunk.strip()}")
        name, value = chunk.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def style_errors(css: str) -> list[str]:
    source = strip_comments(css)
    if not source.strip():
        return ["缺少样式规则"]
    problems: list[str] = []
    if "\\" in source:
        problems.append("CSS 包含转义")
    if re.search(r"!\s*important\b|@import\b|@font-face\b|\burl\s*\(", source, re.I):
        problems.append("样式包含外部资源或 important")
    if re.search(r"(?:^|[;{}])\s*content\s*:|\battr\s*\(|::[A-Za-z-]+", source, re.I):
        problems.append("样式包含属性内容或伪元素")
    if re.search(r"\b(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:\.0+)?(?:ms|s)\b", source, re.I):
        problems.append("样式使用禁止的零时长或 none 动效")
    if HEX_COLOR.search(source) or COLOR_FUNCTION.search(source):
        problems.append("样式包含硬编码颜色")
    for word in re.findall(r"(?<![-_A-Za-z])([A-Za-z]+)(?![-_A-Za-z])", source.lower()):
        if word in NAMED_COLORS:
            problems.append(f"样式包含命名颜色：{word}")
            break
    if re.search(r"var\(\s*--cpui-(?:muted|subtle)\s*\)", source):
        problems.append("--cpui-muted / --cpui-subtle 不得用于新增文字颜色")
    for name in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", source):
        if not name.startswith("--cpui-") and name not in ALLOWED_VARS:
            problems.append(f"样式使用未登记变量：{name}")
    if re.search(r"(?:^|[;{])\s*--[a-z0-9-]+\s*:", source, re.I):
        problems.append("样式不得声明 CSS 自定义属性")
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return problems + [str(error)]
    if not rules:
        problems.append("缺少样式规则")
    keys = {(media, selector) for media, selector, _ in rules}
    for media, selector in sorted(EXPECTED_RULES, key=lambda item: (item[0] or "", item[1])):
        if (media, selector) not in keys:
            problems.append(f"缺少契约规则：{selector}")
    for key in sorted(keys - EXPECTED_RULES, key=lambda item: (item[0] or "", item[1])):
        problems.append(f"未登记规则：{key[1]}")
    by_key: dict[tuple[str | None, str], dict[str, str]] = {}
    base_motion: set[str] = set()
    reduced_motion: set[str] = set()
    for media, selector, body in rules:
        try:
            items = declarations(body)
        except ValueError as error:
            problems.append(str(error))
            continue
        values = dict(items)
        by_key[(media, selector)] = values
        for name, value in items:
            if media == REDUCED:
                if name == "animation-iteration-count":
                    if value != "1":
                        problems.append("减少动效迭代次数必须为 1")
                elif name in ("transition-duration", "animation-duration"):
                    if value != "0.01ms":
                        problems.append("减少动效必须使用 0.01ms")
                else:
                    problems.append("减少动效区块只允许时长与迭代次数")
            elif media == NARROW:
                if name.startswith("transition") or name.startswith("animation"):
                    problems.append("窄窗区块不得修改动效")
            else:
                if name in ("transition", "animation"):
                    if "var(--cpui-motion-" not in value:
                        problems.append("基础动效必须使用 CPUI 动效令牌")
                    base_motion.add(selector)
                elif name.startswith("transition-") or name.startswith("animation-"):
                    base_motion.add(selector)
        if media == REDUCED and selector in {
            key[1] for key in EXPECTED_RULES if key[0] == REDUCED
        }:
            if values.get("transition-duration") == "0.01ms":
                reduced_motion.add(selector)
    if base_motion and not base_motion.issubset(reduced_motion):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    for selector, expected in FOCUS_RULES.items():
        actual = by_key.get((None, selector))
        if actual is None:
            problems.append(f"缺少焦点规则：{selector}")
            continue
        for name, value in expected.items():
            if actual.get(name) != value:
                problems.append(f"焦点规则 {selector} 的 {name} 漂移")
    return problems


def component_problems(component: str, docs: str) -> list[str]:
    problems: list[str] = []
    for fragment in REQUIRED_FRAGMENTS:
        if fragment not in component:
            problems.append(f"组件缺少契约：{fragment}")
    if component.count("new-project-surface") != 1:
        problems.append("new-project-surface marker 必须唯一")
    if component.count("new-project-form") != 1:
        problems.append("new-project-form marker 必须唯一")
    if component.count("<ModalSurface") != 3:
        problems.append("项目弹窗数量漂移")
    if component.count('className="compact-dialog"') != 2:
        problems.append("其余项目弹窗必须保留 compact-dialog")
    for pattern in RUNTIME_PATTERNS:
        if re.search(pattern, component, re.I):
            problems.append(f"组件出现未登记 runtime：{pattern}")
    if f"`{SCRIPT}`" not in docs:
        problems.append("技术参考缺少守卫小节")
    return problems


def check_style(style: str) -> int:
    problems = style_errors(style)
    if problems:
        raise ValueError("样式契约失败：" + "；".join(problems))
    cleaned = strip_comments(style)
    structures = 0
    structures += expect(len(parse_rules(cleaned)) == len(EXPECTED_RULES), "样式规则数量漂移")
    for token in REQUIRED_TOKENS:
        structures += expect(token in cleaned, f"缺少 CPUI token：{token}")
    structures += expect(
        NARROW in cleaned and REDUCED in cleaned and "transition-duration: 0.01ms;" in cleaned,
        "缺少窄窗或 reduced-motion 规则",
    )
    structures += expect("align-self: stretch;" in cleaned, "缺少窄窗按钮拉伸规则")
    structures += expect(
        "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);" in cleaned,
        "缺少 CPUI 焦点环声明",
    )
    return structures


def check_component(component: str, docs: str) -> int:
    problems = component_problems(component, docs)
    if problems:
        raise ValueError("组件契约失败：" + "；".join(problems))
    structures = len(REQUIRED_FRAGMENTS) + len(RUNTIME_PATTERNS) + 5
    return structures


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if old not in source:
        raise ValueError(f"样式 mutation 基线缺失：{label}")
    return source.replace(old, new, 1)


def check_behaviors(component: str, style: str, docs: str) -> int:
    behaviors = 0
    component_mutations = (
        ("缺少样式导入", component.replace('import "../styles/new-project.css";', "", 1)),
        ("根 marker 丢失", component.replace("compact-dialog new-project-surface", "compact-dialog", 1)),
        ("表单 marker 丢失", component.replace("dialog-form new-project-form", "dialog-form", 1)),
        ("表单阻止默认提交丢失", component.replace("event.preventDefault(); onCreateProject();", "onCreateProject();", 1)),
        ("空名称禁用条件弱化", component.replace("disabled={!projectName.trim() || projectNameTooLong}", "disabled={projectNameTooLong}", 1)),
        ("超限播报丢失", component.replace('className="context-panel-warning" role="alert"', 'className="context-panel-warning"', 1)),
        ("名称长度上限丢失", component.replace("maxLength={PROJECT_NAME_MAX_LENGTH * 2}", "maxLength={PROJECT_NAME_MAX_LENGTH}", 1)),
        ("创建回调丢失", component.replace("onCreateProject(); }}", "}}", 1)),
        ("根 marker 重复", component.replace("compact-dialog", "compact-dialog new-project-surface", 1)),
        ("网络能力注入", component + '\nconst probe = fetch("/x");'),
        ("定时器注入", component + "\nsetTimeout(() => {}, 1);"),
    )
    for label, mutated in component_mutations:
        if mutated == component:
            raise ValueError(f"组件 mutation 基线缺失：{label}")
        if not component_problems(mutated, docs):
            raise ValueError(f"组件 mutation 未拒绝：{label}")
        behaviors += 1
    style_mutations = (
        ("逗号分组", style + "\n.new-project-surface .new-project-form, body { color: var(--cpui-foreground); }"),
        ("前缀越界", style + "\n.new-project-surface-evil { color: var(--cpui-foreground); }"),
        ("通配后代", style + "\n.new-project-surface * { color: var(--cpui-foreground); }"),
        ("未作用域", style + "\n.dialog-form { color: var(--cpui-foreground); }"),
        ("未登记媒体查询", replace_once(style, NARROW, "@media (min-width: 1px)", "未登记媒体查询")),
        ("嵌套媒体查询", style + "\n@media (max-width: 640px) { @media (prefers-reduced-motion: reduce) { .new-project-surface .new-project-form { color: var(--cpui-foreground); } } }"),
        ("硬编码十六进制色", replace_once(style, "background: var(--cpui-surface);", "background: #fff;", "十六进制色")),
        ("硬编码函数色", replace_once(style, "color: var(--cpui-muted-foreground);", "color: hsl(0 0% 0%);", "函数色")),
        ("命名颜色", replace_once(style, "color: var(--cpui-foreground);", "color: rebeccapurple;", "命名色")),
        ("未登记变量", replace_once(style, "var(--cpui-foreground)", "var(--text-main)", "未登记变量")),
        ("muted 旧文字令牌", replace_once(style, "var(--cpui-muted-foreground)", "var(--cpui-muted)", "muted 令牌")),
        ("important", replace_once(style, "cursor: default;", "cursor: default !important;", "important")),
        ("外部 url", replace_once(style, "background: var(--cpui-surface);", "background: url(https://example.test/x);", "url")),
        ("零时长动效", replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0s;", "零时长动效")),
        ("transition none", replace_once(style, "transition: border-color var(--cpui-motion-fast);", "transition: none;", "transition none")),
        ("animation none", replace_once(style, "cursor: default;", "cursor: default; animation: none;", "animation none")),
        ("减少动效时长漂移", replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0.02ms;", "减少动效时长")),
        ("焦点环弱化", replace_once(style, "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);", "outline: none;", "焦点环")),
        ("减少动效缺失", replace_once(style, REDUCED, "@media (prefers-reduced-motion: no-preference)", "减少动效缺失")),
        ("CSS 转义", style + "\n.new-project-surface .new-project-form > label\\:x { color: var(--cpui-foreground); }"),
    )
    for label, mutated in style_mutations:
        if mutated == style:
            raise ValueError(f"样式 mutation 基线缺失：{label}")
        if not style_errors(mutated):
            raise ValueError(f"样式 mutation 未拒绝：{label}")
        behaviors += 1
    return behaviors


def check() -> tuple[int, int]:
    component = read(COMPONENT)
    style = read(STYLE)
    docs = read(DOCS)
    structures = check_style(style) + check_component(component, docs)
    behaviors = check_behaviors(component, style, docs)
    require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = check()
    except (OSError, ValueError) as error:
        print(f"NewProject visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"NewProject visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
