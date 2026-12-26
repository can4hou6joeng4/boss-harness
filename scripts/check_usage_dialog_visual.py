#!/usr/bin/env python3
"""核对 UsageDialog 的 CPUI scoped surface 与只读用量契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

SCRIPT = "check_usage_dialog_visual.py"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/UsageDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/usage-dialog.css"
SHARED_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/context-panel.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
GUIDE = ROOT / "docs/DESKTOP_GUIDE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"

SURFACE = ".usage-dialog-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog.usage-dialog"
HEADING = SURFACE + " > .surface-heading"
CLOSE = HEADING + " > button"
TOOLBAR_BUTTON = SURFACE + " .usage-toolbar .secondary-button"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"

BASE = frozenset((
    ROOT_SELECTOR,
    HEADING,
    HEADING + " h2",
    CLOSE,
    CLOSE + ":hover",
    CLOSE + ":focus-visible",
    SURFACE + " .context-panel-body",
    SURFACE + " .context-panel-owner",
    SURFACE + " .context-panel-owner strong",
    SURFACE + " .context-panel-owner code",
    SURFACE + " .context-panel-source",
    SURFACE + " .usage-toolbar",
    SURFACE + " .usage-view",
    SURFACE + " .usage-actions",
    TOOLBAR_BUTTON,
    TOOLBAR_BUTTON + ":hover:not(:disabled)",
    SURFACE + " .usage-view .secondary-button.active",
    TOOLBAR_BUTTON + ":focus-visible",
    TOOLBAR_BUTTON + ":disabled",
    SURFACE + " .usage-copy-feedback",
    SURFACE + " .context-panel-warning",
    SURFACE + " .context-panel-section",
    SURFACE + " .context-panel-section h3",
    SURFACE + " .usage-facts",
    SURFACE + " .usage-facts dd",
    SURFACE + " .usage-count",
    SURFACE + " .usage-active-badge",
    SURFACE + " .usage-table-wrap",
    SURFACE + " .usage-table",
    SURFACE + " .usage-table th",
    SURFACE + " .usage-table td",
    SURFACE + " .usage-table th:nth-child(-n+2)",
    SURFACE + " .usage-table td:nth-child(-n+2)",
    SURFACE + " .usage-table tbody tr:last-child td",
    SURFACE + " .usage-table td small",
))
NARROW_640 = frozenset((
    ROOT_SELECTOR,
    HEADING,
    SURFACE + " .context-panel-body",
    SURFACE + " .usage-toolbar",
    SURFACE + " .usage-facts",
))
REDUCED_SELECTORS = frozenset((CLOSE, TOOLBAR_BUTTON))
ALLOWED = {None: BASE, MEDIA_640: NARROW_640, REDUCED: REDUCED_SELECTORS}

ALLOWED_VARS = frozenset((
    "--radius-sm",
    "--radius-md",
    "--radius-lg",
    "--radius-xl",
    "--radius-full",
))
TOKENS = (
    "--cpui-background",
    "--cpui-surface",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-border",
    "--cpui-ring",
    "--cpui-warning",
    "--cpui-space-1",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-5",
    "--cpui-space-6",
    "--cpui-control-height-md",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
KEY_DECLARATIONS = (
    "width: min(760px, calc(100vw - 32px));",
    "overflow-x: auto;",
    "overscroll-behavior-x: contain;",
    "min-width: 640px;",
    "grid-template-columns: 88px minmax(0, 1fr);",
    "overflow-wrap: anywhere;",
)

REQUIRED = (
    'import "../styles/context-panel.css";',
    'import "../styles/usage-dialog.css";',
    '<ModalSurface title="会话用量" onClose={onClose} className="context-panel usage-dialog usage-dialog-surface">',
    'const clipboard = useClipboardCopy();',
    'const data = state.data?.view === state.view ? state.data : undefined;',
    'const refreshFocus = useRef<"wait" | "loading" | null>(null);',
    'const bodyRef = useRef<HTMLDivElement>(null);',
    'if (!isOpen) { refreshFocus.current = null; return; }',
    'if (state.loading) { refreshFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    'const onTrigger = active instanceof HTMLElement && active.dataset.usageRefresh !== undefined;',
    'const button = bodyRef.current?.querySelector<HTMLButtonElement>("[data-usage-refresh]") ?? null;',
    'if (!shouldFocusUsageRefresh(button !== null, active === null || active === document.body, onTrigger)) return;',
    'button?.focus();',
    'const next = usageViewStep(state.view, event.key);',
    'if (event.repeat) return;',
    'if (next !== state.view) onViewChange(next);',
    'viewGroup.current?.querySelector<HTMLButtonElement>(`[data-usage-view="${next}"]`)?.focus();',
    'role="radiogroup" aria-label="用量范围"',
    'role="radio" aria-checked={state.view === view}',
    'tabIndex={state.view === view ? 0 : -1}',
    'data-usage-owner={target.threadId}',
    'data-usage-source',
    'data-usage-copy disabled={!data}',
    'data-usage-refresh onClick={() => { refreshFocus.current = "wait"; onRefresh(); }}',
    'disabled={!connected || state.loading}',
    'buildUsageCsv(data, { turnLabel: turnLabelById, inputOf })',
    '"usage-csv"',
    'role="status" className="usage-copy-feedback" data-usage-copy-feedback',
    '本地内核未连接，暂不能读取用量。',
    '读取用量失败：{state.error}',
    '正在读取用量…',
    '还没有模型用量记录。',
    'data-usage-bucket={label}',
    'data-usage-field="requests"',
    'data-usage-summary-job={job.jobId}',
    'data-usage-turn={turn.turnId}',
    'data-usage-unreported',
)
EXPECTED_DATA_ATTRIBUTES = [
    "data-usage-bucket",
    "data-usage-copy",
    "data-usage-copy-feedback",
    "data-usage-field",
    "data-usage-owner",
    "data-usage-refresh",
    "data-usage-source",
    "data-usage-summary-job",
    "data-usage-turn",
    "data-usage-unreported",
    "data-usage-view",
]

COLOR = re.compile(
    r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(",
    re.I,
)
NAMED_COLORS = frozenset(
    """aliceblue antiquewhite aqua aquamarine azure beige bisque black
    blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse
    chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
    darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta
    darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
    darkslateblue darkslategray darkslategrey darkturquoise darkviolet
    deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite
    forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green
    greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender
    lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
    lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
    lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue
    lightyellow lime limegreen linen magenta maroon mediumaquamarine
    mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
    mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
    mistyrose moccasin navajowhite navy oldlace olive olivedrab orange
    orangered orchid palegoldenrod palegreen paleturquoise palevioletred
    papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red
    rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell
    sienna silver skyblue slateblue slategray slategrey snow springgreen
    steelblue tan teal thistle tomato turquoise violet wheat white
    whitesmoke yellow yellowgreen""".split()
)
ZERO_TIME = re.compile(
    r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b",
    re.I,
)
FORBIDDEN_SOURCE = (
    (r"!\s*important\b", "!important"),
    (r"@import\b", "@import"),
    (r"\burl\s*\(", "外部资源"),
    (r"\\", "CSS 转义"),
    (r"(?:^|[;{}\s])content\s*:", "content 文案"),
    (r"\battr\s*\(", "attr 注入"),
    (r"display\s*:\s*none\b", "隐藏用量状态"),
    (r"visibility\s*:\s*hidden\b", "隐藏用量状态"),
)
RUNTIME = re.compile(
    r"dangerouslySetInnerHTML|innerHTML|outerHTML|\bfetch\s*\(|ipcRenderer|"
    r"window\.boss|localStorage|sessionStorage|navigator\.clipboard|"
    r"new\s+WebSocket|new\s+EventSource|\bsetTimeout\s*\(|\bsetInterval\s*\(|"
    r"\brequestAnimationFrame\s*\(|\beval\s*\(|\bimport\s*\(",
    re.I,
)
LEGACY_USAGE = re.compile(
    r"\.usage-(?:toolbar|view|actions|copy-feedback|facts|count|active-badge|"
    r"table-wrap|table)\b|\.usage-dialog-surface\b"
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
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
                raise ValueError("样式存在未闭合内容")
            prelude = " ".join(source[cursor:opening].strip().split())
            depth, quote, escaped, index = 1, "", False, opening + 1
            while index < end and depth:
                char = source[index]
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
                index += 1
            if depth:
                raise ValueError("样式花括号不匹配")
            body = source[opening + 1 : index - 1].strip()
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, index - 1, prelude)
            else:
                if media not in ALLOWED:
                    raise ValueError("未登记媒体上下文")
                if "," in prelude or "*" in prelude or "::" in prelude:
                    raise ValueError("selector 分组、通配或伪元素不允许")
                selector = prelude
                if selector not in ALLOWED[media]:
                    raise ValueError("未允许 selector：" + selector)
                if "{" in body or "}" in body:
                    raise ValueError("嵌套样式不允许")
                result.append((media, selector, body))
            cursor = index

    walk(0, len(source), None)
    return result


def style_problems(css: str) -> list[str]:
    source = strip_comments(css)
    problems: list[str] = []
    for pattern, label in FORBIDDEN_SOURCE:
        if re.search(pattern, source, re.I):
            problems.append("样式包含禁止能力：" + label)
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", source):
        problems.append("存在旧主题变量")
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return problems + [str(error)]

    seen: set[tuple[str | None, str]] = set()
    motions: dict[tuple[str, str], int] = {}
    overrides: dict[tuple[str, str], int] = {}
    for ordinal, (media, selector, body) in enumerate(rules):
        key = (media, selector)
        if key in seen:
            problems.append("重复 selector：" + selector)
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            name, value = (part.strip() for part in declaration.split(":", 1))
            name = name.lower()
            value_lower = value.lower()
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS:
                problems.append("未登记 CSS 变量：" + name)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    problems.append("未登记 CSS 变量：" + variable)
            if COLOR.search(value):
                problems.append("硬编码颜色：" + value)
            words = {word.lower() for word in re.findall(r"[A-Za-z]+", value)}
            named = words & NAMED_COLORS
            if named:
                problems.append("命名颜色：" + ",".join(sorted(named)))
            if name in {"position", "z-index"}:
                problems.append("越界定位属性：" + name)
            if ZERO_TIME.search(value):
                problems.append("零时长动效：" + value)
            if name.startswith("transition") or name.startswith("animation"):
                kind = name.split("-", 1)[0]
                if media is None:
                    if "none" in words:
                        problems.append("非法动效 none")
                    motions[(selector, kind)] = ordinal
                elif media == REDUCED:
                    if name not in {"transition-duration", "animation-duration"}:
                        problems.append("reduced-motion 仅允许时长声明")
                    elif value_lower != "0.01ms":
                        problems.append("reduced-motion 动效时长必须为 0.01ms")
                    overrides[(selector, kind)] = ordinal
                else:
                    problems.append("窄窗规则不得加入动效")
    for motion, ordinal in motions.items():
        if motion not in overrides:
            problems.append("reduced-motion 未覆盖基础动效：" + motion[0])
        elif overrides[motion] <= ordinal:
            problems.append("reduced-motion 覆盖顺序错误：" + motion[0])
    return problems


def component_problems(component: str) -> list[str]:
    problems = ["组件缺少契约片段：" + item for item in REQUIRED if item not in component]
    if component.count('import "../styles/usage-dialog.css";') != 1:
        problems.append("usage-dialog.css 必须恰好导入一次")
    attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    if attributes != EXPECTED_DATA_ATTRIBUTES:
        problems.append("data 属性集合发生变化")
    if component.count("data-usage-refresh") != 2:
        problems.append("data-usage-refresh 必须仅出现于按钮和查询选择器")
    if component.count('"usage-csv"') != 2:
        problems.append("usage-csv 必须同时绑定复制回执与剪贴板 key")
    if "refreshFocus.current = \"wait\";" in component:
        wait = component.index("refreshFocus.current = \"wait\";")
        refresh = component.index("onRefresh();", wait)
        if refresh <= wait:
            problems.append("刷新焦点回执必须先于 onRefresh")
    if "if (event.repeat) return;" in component:
        repeat = component.index("if (event.repeat) return;")
        change = component.index("onViewChange(next);", repeat)
        if change <= repeat:
            problems.append("重复键保护必须先于视图切换")
    if RUNTIME.search(component):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def interface_problems(
    component: str,
    style: str,
    replica: str,
    shared_style: str,
    docs: str,
    guide: str,
    manifest: str,
) -> list[str]:
    problems: list[str] = []
    if "usage-dialog-surface" not in component:
        problems.append("缺少 usage dialog surface marker")
    if "usage-dialog.css" in replica or LEGACY_USAGE.search(replica):
        problems.append("replica.css 残留 UsageDialog 旧规则")
    if SURFACE in shared_style:
        problems.append("usage surface 泄漏到共享 context-panel.css")
    if f"### `{SCRIPT}`" not in docs or "#check_usage_dialog_visualpy" not in docs:
        problems.append("技术参考缺少 UsageDialog 守卫小节或索引")
    if "会话用量弹窗" not in guide or "CPUI 0.4.3" not in guide:
        problems.append("桌面指南缺少会话用量弹窗 CPUI 视觉说明")
    expected_line = f"Verify UsageDialog visual contract  scripts/{SCRIPT}"
    if expected_line not in manifest.splitlines():
        problems.append("manifest 缺少 UsageDialog visual 接线")
    for declaration in KEY_DECLARATIONS:
        if declaration not in style:
            problems.append("样式缺少关键声明：" + declaration)
    for token in TOKENS:
        if token not in style:
            problems.append("缺少 CPUI token：" + token)
    return problems


def check() -> tuple[int, int]:
    component = read(COMPONENT)
    style = read(STYLE)
    replica = read(REPLICA)
    shared_style = read(SHARED_STYLE)
    docs = read(DOCS)
    guide = read(GUIDE)
    manifest = read(MANIFEST)

    errors = component_problems(component)
    if errors:
        raise ValueError("；".join(errors))
    errors = style_problems(style)
    if errors:
        raise ValueError("样式边界失败：" + "；".join(errors))
    errors = interface_problems(
        component, style, replica, shared_style, docs, guide, manifest
    )
    if errors:
        raise ValueError("；".join(errors))

    rules = parse_rules(style)
    structure = len(REQUIRED) + len(TOKENS) + len(KEY_DECLARATIONS) + len(rules)
    behavior = 0

    component_mutations = (
        component.replace('import "../styles/usage-dialog.css";\n', ""),
        component.replace("usage-dialog-surface", "usage-dialog-outside", 1),
        component.replace("data-usage-refresh", "data-refresh", 1),
        component.replace("disabled={!connected || state.loading}", "disabled={false}", 1),
        component.replace('"usage-csv"', '"other-csv"', 1),
        component.replace("if (event.repeat) return;", "", 1),
        component.replace('role="radio" aria-checked', 'role="radio" aria-pressed', 1),
        component.replace("button?.focus();", "", 1),
        component + '\nvoid fetch("https://example.invalid");',
        component.replace("data-usage-copy disabled={!data}", "data-usage-copy data-leak={target.threadId} disabled={!data}", 1),
    )
    for mutated in component_mutations:
        if not component_problems(mutated):
            raise ValueError("组件 mutation 未被拒绝")
        behavior += 1

    style_mutations = (
        style + "\n.outside { color: var(--cpui-foreground); }",
        style.replace(ROOT_SELECTOR + " {", ROOT_SELECTOR + ", body {", 1),
        style.replace("var(--cpui-surface)", "var(--legacy-surface)", 1),
        style.replace("var(--cpui-surface)", "#fff", 1),
        style.replace("var(--cpui-border)", "red", 1),
        style.replace("background: var(--cpui-surface);", "background: var(--cpui-surface) !important;", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style.replace(MEDIA_640, "@media (max-width: 700px)", 1),
        style.replace("transition-duration: 0.01ms;", "", 1),
        style + "\n" + SURFACE + " .usage-table { position: sticky; content: attr(title); }",
        style + "\n" + SURFACE + " .context-panel-warning { display: none; }",
        style + "\n/* ignored */ " + SURFACE + " .usage-table-wrap { background: var(--unknown-token); }",
    )
    for mutated in style_mutations:
        if not style_problems(mutated):
            raise ValueError("样式 mutation 未被拒绝")
        behavior += 1

    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"UsageDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(
        f"UsageDialog visual: {structure} structural checks, "
        f"{behavior} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
