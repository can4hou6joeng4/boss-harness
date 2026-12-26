#!/usr/bin/env python3
"""核对 UnifiedDiffModal 的 CPUI scoped surface 与变更审阅契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

SCRIPT = "check_diff_review_visual.py"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/UnifiedDiffModal.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/diff-review.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
GUIDE = ROOT / "docs/DESKTOP_GUIDE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"

SURFACE = ".diff-review-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog.diff-review-dialog"
HEADING = SURFACE + " > .surface-heading"
HEADING_CLOSE = HEADING + " > button"
TOOLBAR = SURFACE + " .diff-review-toolbar"
SEGMENT_BUTTON = SURFACE + " .segmented-control button"
COPY_BUTTON = TOOLBAR + " .titlebar-btn"
FILE_BUTTON = SURFACE + " .diff-file-list button"
FOOTER_BUTTON = SURFACE + " .diff-review-footer button"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"

BASE = frozenset((
    ROOT_SELECTOR,
    HEADING,
    HEADING + " h2",
    HEADING_CLOSE,
    HEADING_CLOSE + ":hover",
    HEADING_CLOSE + ":focus-visible",
    TOOLBAR,
    TOOLBAR + " .segmented-control",
    SURFACE + " .segmented-control",
    SEGMENT_BUTTON,
    SEGMENT_BUTTON + ":hover:not(.selected)",
    SEGMENT_BUTTON + ".selected",
    SEGMENT_BUTTON + ":focus-visible",
    SURFACE + " .diff-added",
    SURFACE + " .diff-deleted",
    COPY_BUTTON,
    COPY_BUTTON + ":hover:not(:disabled)",
    COPY_BUTTON + ":disabled",
    COPY_BUTTON + ":focus-visible",
    SURFACE + " .diff-copy-feedback",
    SURFACE + " .diff-review-layout",
    SURFACE + " .diff-file-list",
    FILE_BUTTON,
    FILE_BUTTON + ":hover",
    FILE_BUTTON + ".selected",
    FILE_BUTTON + ":focus-visible",
    FILE_BUTTON + " > svg",
    FILE_BUTTON + " > span",
    FILE_BUTTON + " small",
    SURFACE + " .diff-review-content",
    SURFACE + " .diff-file-heading",
    SURFACE + " .diff-preview-note",
    SURFACE + " .diff-code",
    SURFACE + " .diff-code header",
    SURFACE + " .diff-code.split",
    SURFACE + " .diff-code.split > div:first-child",
    SURFACE + " .diff-code > div > div",
    SURFACE + " .diff-code > div > div > span",
    SURFACE + " .diff-code > div > div > code",
    SURFACE + " .diff-line-added",
    SURFACE + " .diff-line-deleted",
    SURFACE + " .diff-unavailable",
    SURFACE + " .diff-unavailable p",
    SURFACE + " .diff-review-footer",
    SURFACE + " .diff-review-footer > span",
    SURFACE + " .diff-review-footer > div",
    FOOTER_BUTTON,
    FOOTER_BUTTON + ".secondary-button",
    FOOTER_BUTTON + ".secondary-button:hover",
    FOOTER_BUTTON + ".solid-button",
    FOOTER_BUTTON + ".solid-button:hover",
    FOOTER_BUTTON + ":focus-visible",
))
NARROW_640 = frozenset((
    ROOT_SELECTOR,
    HEADING,
    TOOLBAR,
    SURFACE + " .diff-review-layout",
    SURFACE + " .diff-file-list",
    SURFACE + " .diff-file-heading",
    SURFACE + " .diff-preview-note",
    SURFACE + " .diff-review-footer",
))
REDUCED_SELECTORS = frozenset((
    HEADING_CLOSE,
    SEGMENT_BUTTON,
    COPY_BUTTON,
    FILE_BUTTON,
    FOOTER_BUTTON,
))
ALLOWED = {None: BASE, MEDIA_640: NARROW_640, REDUCED: REDUCED_SELECTORS}

ALLOWED_VARS = frozenset((
    "--radius-sm",
    "--radius-md",
    "--radius-lg",
    "--radius-xl",
    "--font-mono",
))
TOKENS = (
    "--cpui-background",
    "--cpui-surface",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-border",
    "--cpui-accent",
    "--cpui-success",
    "--cpui-danger",
    "--cpui-warning",
    "--cpui-ring",
    "--cpui-space-1",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-5",
    "--cpui-space-6",
    "--cpui-control-height-sm",
    "--cpui-control-height-md",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
KEY_DECLARATIONS = (
    "width: min(1120px, calc(100vw - 32px));",
    "height: min(730px, calc(100dvh - 40px));",
    "flex-direction: column;",
    "min-height: 0;",
    "overflow: hidden;",
    "overflow: auto;",
    "overscroll-behavior: contain;",
    "min-width: 640px;",
    "grid-template-columns: 1fr 1fr;",
    "white-space: pre-wrap;",
    "overflow-wrap: anywhere;",
)

REQUIRED = (
    'import "../styles/diff-review.css";',
    '<ModalSurface title={preview ? "变更审阅 · 示例" : "变更审阅"} onClose={onClose} className="diff-review-dialog diff-review-surface">',
    'const [visit, setVisit] = useState<DiffReviewVisit>(() => ({ open: isOpen, selected: 0, mode: "unified" }));',
    "if (visit.open !== isOpen) setVisit(syncDiffReviewVisit(visit, isOpen));",
    "const selected = visit.selected, mode: DiffReviewMode = visit.mode;",
    "const setSelected = (next: number) => setVisit(current => withDiffReviewFile(current, next));",
    "const setMode = (next: DiffReviewMode) => setVisit(current => withDiffReviewMode(current, next));",
    "const clipboard = useClipboardCopy();",
    "if (!isOpen) return null;",
    "const summary = [...messages].reverse().find(message => message.diffSummary)?.diffSummary;",
    "const files = [...(summary?.initialFiles ?? []), ...(summary?.extraFiles ?? [])], file = files[selected] ?? files[0];",
    "const copyFeedback = file && clipboard.feedback?.key === file.name ? clipboard.feedback : null;",
    "const copied = copyFeedback?.ok === true;",
    "const content = preview && file ? PREVIEW_LINES[file.name] : undefined;",
    '"profiles/大模型算法专家_JD.md":',
    '"prompts/候选人初筛匹配门禁.ts":',
    '"templates/个性化打招呼邀约话术.txt":',
    '"configs/招聘策略_精准对齐.json":',
    '<div className="diff-review-toolbar"><div className="segmented-control" role="group" aria-label="差异模式">',
    'aria-pressed={mode === "unified"} onClick={() => setMode("unified")}>统一差异</button>',
    'aria-pressed={mode === "split"} onClick={() => setMode("split")}>并排对比</button>',
    '<span className="diff-added">+{formatCount(summary?.additions ?? 0)}</span><span className="diff-deleted">−{formatCount(summary?.deletions ?? 0)}</span>',
    'disabled={!file} aria-label="复制文件路径" title={copyFeedback && !copyFeedback.ok ? `复制失败：${copyFeedback.reason}` : "复制文件路径"}',
    "onClick={() => { if (file) void clipboard.copy(file.name, file.name); }}",
    '<span role="status" className="diff-copy-feedback">复制失败</span>',
    '<div className="diff-review-layout"><div className="diff-file-list" role="group" aria-label="变更文件">',
    'className={file?.name === item.name ? "selected" : ""} aria-pressed={file?.name === item.name} key={item.name} onClick={() => { setSelected(index); clipboard.reset(); }}',
    '<span>{item.name}</span><small className="diff-added">+{formatCount(item.additions)}</small><small className="diff-deleted">−{formatCount(item.deletions)}</small>',
    '<div className="diff-review-content">{file && <div className="diff-file-heading">{file.name}</div>}',
    '<p className="diff-preview-note">招聘内容预览片段 · 未写入文件</p>',
    '<div className={`diff-code ${mode}`}>',
    'mode === "split" ? <>{[content.before, content.after].map',
    '<header>{index ? "变更后" : "变更前"}</header>',
    '<div className={index ? "diff-line-added" : "diff-line-deleted"} key={n}><span>{n + 1}</span><code>{line}</code></div>',
    "<div><header>@@ 招聘内容预览 @@</header>",
    "[...content.before.map(text => ({ text, add: false })), ...content.after.map(text => ({ text, add: true }))]",
    '<div className="diff-unavailable"><IconDiffFiles size={28} /><p>{file ? "当前内核尚未提供逐行差异。" : "当前聊天没有文件变更。"}</p></div>',
    '<div className="diff-review-footer"><span>{preview ? "所有内容均为招聘任务示例" : "以本地内核返回的变更为准"}</span>',
    '{preview && file && onRevertChanges && <button className="secondary-button" onClick={onRevertChanges}>重置示例变更</button>}',
    '<button className="solid-button" onClick={onClose}>完成审阅</button>',
    "clipboard.feedback?.key === file.name",
    "file?.name === item.name",
)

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
    (r"display\s*:\s*none\b", "隐藏审阅状态"),
    (r"visibility\s*:\s*hidden\b", "隐藏审阅状态"),
)
RUNTIME = re.compile(
    r"dangerouslySetInnerHTML|innerHTML|outerHTML|\bfetch\s*\(|ipcRenderer|"
    r"window\.boss|localStorage|sessionStorage|navigator\.clipboard|"
    r"new\s+WebSocket|new\s+EventSource|\bsetTimeout\s*\(|\bsetInterval\s*\(|"
    r"\brequestAnimationFrame\s*\(|\beval\s*\(|\bimport\s*\(",
    re.I,
)
LEGACY_DIFF = re.compile(
    r"\.diff-review-(?:dialog|surface|toolbar|layout|content|footer)\b|"
    r"\.diff-file-list\b|\.diff-file-heading\b|\.diff-preview-note\b|"
    r"\.diff-code\b|\.diff-unavailable\b|\.segmented-control\b"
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


def global_style_problems(css: str) -> list[str]:
    if LEGACY_DIFF.search(css):
        return ["全局样式残留或泄漏变更审阅规则"]
    return []


def component_problems(component: str) -> list[str]:
    problems = ["组件缺少契约片段：" + item for item in REQUIRED if item not in component]
    if component.count('import "../styles/diff-review.css";') != 1:
        problems.append("diff-review.css 必须恰好导入一次")
    if re.findall(r"data-[a-z-]+", component):
        problems.append("组件不得新增 data 属性")
    if component.count('role="group"') != 2:
        problems.append("差异模式与文件列表必须保留两个 group")
    if component.count('role="status"') != 1:
        problems.append("复制失败必须保留唯一 status 播报")
    if component.count("aria-pressed") != 3:
        problems.append("模式与文件按钮必须保留三个 aria-pressed")
    if component.count("aria-label") != 3:
        problems.append("两个分组和复制按钮必须保留三个 aria-label")
    if component.count('className="segmented-control"') != 1:
        problems.append("差异模式分组 class 契约发生变化")
    if component.count('className="diff-file-list"') != 1:
        problems.append("变更文件分组 class 契约发生变化")
    if component.count("clipboard.copy(file.name, file.name)") != 1:
        problems.append("文件路径复制必须保留唯一调用")
    if component.count("clipboard.reset()") != 1:
        problems.append("切换文件必须保留一次复制回执重置")
    if re.search(r"\bstyle\s*=", component):
        problems.append("组件不得保留内联样式")
    if RUNTIME.search(component):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def interface_problems(
    component: str,
    style: str,
    replica: str,
    app_style: str,
    docs: str,
    guide: str,
    manifest: str,
) -> list[str]:
    problems: list[str] = []
    if "diff-review-surface" not in component:
        problems.append("缺少 diff review surface marker")
    problems.extend(global_style_problems(replica))
    problems.extend(global_style_problems(app_style))
    if f"### `{SCRIPT}`" not in docs or "#check_diff_review_visualpy" not in docs:
        problems.append("技术参考缺少 UnifiedDiffModal 守卫小节或索引")
    if "变更审阅弹窗" not in guide or "CPUI 0.4.3" not in guide:
        problems.append("桌面指南缺少变更审阅弹窗 CPUI 视觉说明")
    expected_line = f"Verify DiffReview visual contract  scripts/{SCRIPT}"
    if expected_line not in manifest.splitlines():
        problems.append("manifest 缺少 UnifiedDiffModal visual 接线")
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
    app_style = read(APP_STYLE)
    replica = read(REPLICA)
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
        component, style, replica, app_style, docs, guide, manifest
    )
    if errors:
        raise ValueError("；".join(errors))

    rules = parse_rules(style)
    structure = len(REQUIRED) + len(TOKENS) + len(KEY_DECLARATIONS) + len(rules)
    behavior = 0

    component_mutations = (
        component.replace('import "../styles/diff-review.css";\n', ""),
        component.replace(
            'className="diff-review-dialog diff-review-surface"',
            'className="diff-review-dialog diff-review-outside"',
            1,
        ),
        component.replace(
            "if (visit.open !== isOpen) setVisit(syncDiffReviewVisit(visit, isOpen));",
            "",
            1,
        ),
        component.replace(
            'aria-pressed={mode === "unified"}', "aria-pressed={true}", 1
        ),
        component.replace("key={item.name}", "key={index}", 1),
        component.replace(
            "setSelected(index); clipboard.reset();",
            "clipboard.reset(); setSelected(index);",
            1,
        ),
        component.replace(
            "clipboard.copy(file.name, file.name)",
            'clipboard.copy(file.name, "other")',
            1,
        ),
        component.replace("disabled={!file}", "disabled={false}", 1),
        component.replace(
            '<span role="status" className="diff-copy-feedback">复制失败</span>',
            '<span className="diff-copy-feedback">复制失败</span>',
            1,
        ),
        component.replace("当前内核尚未提供逐行差异。", "没有差异。", 1),
        component.replace(
            "{preview && file && onRevertChanges &&",
            "{preview && file &&",
            1,
        ),
        component.replace(
            '<button className="solid-button" onClick={onClose}>完成审阅</button>',
            '<button className="solid-button">完成审阅</button>',
            1,
        ),
        component.replace("if (!isOpen) return null;", "if (!isOpen) return <div />;", 1),
        component.replace(
            'className="diff-copy-feedback"',
            'className="diff-copy-feedback" style={{ color: "#fff" }}',
            1,
        ),
        component.replace(
            'className="diff-review-toolbar"',
            'className="diff-review-toolbar" data-file={file?.name}',
            1,
        ),
        component.replace(
            'role="group" aria-label="差异模式"',
            'aria-label="差异模式"',
            1,
        ),
        component + '\nvoid fetch("https://example.invalid");',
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
        style.replace(
            "background: var(--cpui-surface);",
            "background: var(--cpui-surface) !important;",
            1,
        ),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style.replace(MEDIA_640, "@media (max-width: 700px)", 1),
        style.replace("transition-duration: 0.01ms;", "", 1),
        style
        + "\n"
        + SURFACE
        + " .diff-code { position: sticky; content: attr(title); }",
        style + "\n" + SURFACE + " .diff-unavailable { display: none; }",
        style
        + "\n/* ignored */ "
        + SURFACE
        + " .diff-review-layout { background: var(--unknown-token); }",
        style + "\n@import url('https://example.invalid/style.css');",
        style.replace(
            "transition: border-color var(--cpui-motion-fast), background-color var(--cpui-motion-fast), color var(--cpui-motion-fast);",
            "transition: none;",
            1,
        ),
        style.replace("overflow-wrap: anywhere;", "overflow-wrap: any\\where;", 1),
        style + "\n" + SURFACE + " .diff-preview-note { display: block; }",
    )
    for mutated in style_mutations:
        if not style_problems(mutated):
            raise ValueError("样式 mutation 未被拒绝")
        behavior += 1

    global_mutations = (
        replica + "\n.diff-review-dialog { color: var(--cpui-foreground); }",
        app_style + "\n.segmented-control { display: flex; }",
        replica + "\n.diff-review-surface .diff-code { color: var(--cpui-foreground); }",
    )
    for mutated in global_mutations:
        if not global_style_problems(mutated):
            raise ValueError("全局样式 mutation 未被拒绝")
        behavior += 1

    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"UnifiedDiffModal visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(
        f"UnifiedDiffModal visual: {structure} structural checks, "
        f"{behavior} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
