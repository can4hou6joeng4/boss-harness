#!/usr/bin/env python3
"""核对 BranchDialog 的 CPUI scoped visual contract 与分支交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import (  # noqa: E402
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    split_css_declarations,
    unescape_css,
)

COMPONENT = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/branch-dialog.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
APP_STYLE = "apps/desktop/src/renderer/src/styles/app.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"
SCRIPT = "check_branch_dialog_visual.py"
SURFACE = ".branch-dialog-surface"
ROOT_SELECTOR = ".branch-dialog.branch-dialog-surface"
NARROW = "@media (max-width: 700px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = (NARROW, REDUCED)
BASE_SELECTORS = frozenset((
    ROOT_SELECTOR,
    SURFACE + " .dialog-form",
    SURFACE + " .context-panel-owner",
    SURFACE + " .context-panel-owner strong",
    SURFACE + " .context-panel-owner code",
    SURFACE + " .context-panel-note",
    SURFACE + " .dialog-form > p",
    SURFACE + " .dialog-form p.branch-block",
    SURFACE + " .dialog-form p.branch-error",
    SURFACE + " .dialog-form .branch-summary-issues",
    SURFACE + " .dialog-form .branch-summary-issues ul",
    SURFACE + " .dialog-form .branch-summary-issues li",
    SURFACE + " .dialog-form .branch-summary-issues code",
    SURFACE + " .branch-section",
    SURFACE + " .branch-section-heading",
    SURFACE + " .branch-section-heading span",
    SURFACE + " .branch-section-heading .secondary-button",
    SURFACE + " .rewind-points",
    SURFACE + " .rewind-points > p",
    SURFACE + " .branch-row",
    SURFACE + " .branch-row.current",
    SURFACE + " .branch-row.selected",
    SURFACE + " .branch-row-copy",
    SURFACE + " .branch-row-copy small",
    SURFACE + " .branch-row-copy strong",
    SURFACE + " .branch-row .secondary-button",
    SURFACE + " .branch-row .secondary-button:disabled",
    SURFACE + " .branch-badge",
    SURFACE + " .branch-badge.muted",
    SURFACE + " .branch-confirm",
    SURFACE + " .dialog-form p.branch-confirm-target",
    SURFACE + " .dialog-form label.branch-summary-option",
    SURFACE + " .dialog-form label.branch-summary-option input",
    SURFACE + " .dialog-form p.branch-summary-cost",
    SURFACE + " .secondary-button",
    SURFACE + " .secondary-button:hover",
    SURFACE + " .secondary-button:focus-visible",
    SURFACE + " .branch-row .secondary-button:focus-visible",
    SURFACE + " .branch-summary-option input:focus-visible",
    SURFACE + " .dialog-actions",
    SURFACE + " .dialog-actions button",
    SURFACE + " .dialog-actions button.secondary-button",
    SURFACE + " .dialog-actions button.secondary-button:hover",
    SURFACE + " .dialog-actions button.solid-button",
    SURFACE + " .dialog-actions button.solid-button:hover",
    SURFACE + " .dialog-actions button:focus-visible",
    SURFACE + " .dialog-actions button:disabled",
    SURFACE + " .dialog-actions button.solid-button:disabled",
))
NARROW_SELECTORS = frozenset((SURFACE + " .branch-row",))
REDUCED_SELECTORS = frozenset((SURFACE + " .branch-row", SURFACE + " .dialog-actions button"))
ALLOWED_VARS = frozenset(("--radius-md", "--radius-sm", "--font-mono"))
TOKENS = (
    "--cpui-accent", "--cpui-background", "--cpui-border", "--cpui-control-height-md",
    "--cpui-danger", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-focus-ring-width", "--cpui-foreground", "--cpui-motion-fast", "--cpui-muted",
    "--cpui-ring", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-success", "--cpui-warning",
)
LEGACY_TOKENS = (
    "branch-dialog", "branch-section", "branch-section-heading", "branch-row",
    "branch-row-copy", "branch-badge", "branch-block", "branch-error",
    "branch-confirm", "branch-confirm-target", "branch-summary-cost",
    "branch-summary-issues",
)
LEGACY_PATTERNS = {
    token: re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")
    for token in LEGACY_TOKENS
}
SHARED_RULES = (
    ".dialog-form",
    ".dialog-actions",
    ".secondary-button",
    ".solid-button",
    ".rewind-dialog",
    ".rewind-points",
    ".dialog-form label.branch-summary-option",
    ".dialog-form label.branch-summary-option input",
    '.dialog-form label.branch-summary-option input[type="radio"]',
)
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
INSET_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
ROW_FOCUS_SELECTOR = SURFACE + " .branch-row .secondary-button:focus-visible"
FOCUS_DECLARATIONS = {
    ROW_FOCUS_SELECTOR: {
        "outline": FOCUS_OUTLINE,
        "outline-offset": INSET_OFFSET,
    },
    SURFACE + " .secondary-button:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": POSITIVE_OFFSET,
    },
    SURFACE + " .branch-summary-option input:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": POSITIVE_OFFSET,
    },
    SURFACE + " .dialog-actions button:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": POSITIVE_OFFSET,
        "border-color": "var(--cpui-ring)",
    },
}
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
    "--accent-cyan": (":root", "html:not(.dark)"),
}
RUNTIME = re.compile(
    r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(|"
    r"window\.boss|window\.require|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|"
    r"insertAdjacentHTML|document\.(?:querySelector|querySelectorAll|createElement|write|execCommand)|"
    r"\b(?:eval|Function)\s*\(|\bimport\s*\(",
    re.I,
)
COLOR = re.compile(
    r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(",
    re.I,
)
NAMED_COLORS = frozenset((
    "aliceblue", "antiquewhite", "aqua", "aquamarine", "azure", "beige", "bisque",
    "black", "blanchedalmond", "blue", "blueviolet", "brown", "burlywood",
    "cadetblue", "chartreuse", "chocolate", "coral", "cornflowerblue", "cornsilk",
    "crimson", "cyan", "darkblue", "darkcyan", "darkgoldenrod", "darkgray",
    "darkgreen", "darkgrey", "darkkhaki", "darkmagenta", "darkolivegreen",
    "darkorange", "darkorchid", "darkred", "darksalmon", "darkseagreen",
    "darkslateblue", "darkslategray", "darkslategrey", "darkturquoise",
    "darkviolet", "deeppink", "deepskyblue", "dimgray", "dimgrey", "dodgerblue",
    "firebrick", "floralwhite", "forestgreen", "fuchsia", "gainsboro",
    "ghostwhite", "gold", "goldenrod", "gray", "green", "greenyellow", "grey",
    "honeydew", "hotpink", "indianred", "indigo", "ivory", "khaki", "lavender",
    "lavenderblush", "lawngreen", "lemonchiffon", "lightblue", "lightcoral",
    "lightcyan", "lightgoldenrodyellow", "lightgray", "lightgreen", "lightgrey",
    "lightpink", "lightsalmon", "lightseagreen", "lightskyblue",
    "lightslategray", "lightslategrey", "lightsteelblue", "lightyellow", "lime",
    "limegreen", "linen", "magenta", "maroon", "mediumaquamarine", "mediumblue",
    "mediumorchid", "mediumpurple", "mediumseagreen", "mediumslateblue",
    "mediumspringgreen", "mediumturquoise", "mediumvioletred", "midnightblue",
    "mintcream", "mistyrose", "moccasin", "navajowhite", "navy", "oldlace",
    "olive", "olivedrab", "orange", "orangered", "orchid", "palegoldenrod",
    "palegreen", "paleturquoise", "palevioletred", "papayawhip", "peachpuff",
    "peru", "pink", "plum", "powderblue", "purple", "rebeccapurple", "red",
    "rosybrown", "royalblue", "saddlebrown", "salmon", "sandybrown", "seagreen",
    "seashell", "sienna", "silver", "skyblue", "slateblue", "slategray",
    "slategrey", "snow", "springgreen", "steelblue", "tan", "teal", "thistle",
    "tomato", "turquoise", "violet", "wheat", "white", "whitesmoke", "yellow",
    "yellowgreen",
))
VALUE_IDENTIFIER = re.compile(r"(?<![\w-])-?[A-Za-z][A-Za-z0-9-]*")

REQUIRED_COMPONENT = (
    ('import "../styles/branch-dialog.css";', 1, "专属样式导入缺失"),
    ('className="rewind-dialog branch-dialog branch-dialog-surface"', 1, "surface marker 缺失"),
    ('<div className="dialog-form" ref={rootRef}>', 1, "表单与既有刷新焦点容器契约缺失"),
    ('title="会话分支"', 1, "ModalSurface 标题缺失"),
    ("closeDisabled={state.switching}", 1, "ModalSurface 切换禁用契约缺失"),
    ("data-branch-owner={owner.threadId}", 1, "固定分支来源会话标记缺失"),
    ("data-branch-refresh", 2, "刷新回执标记数量不符"),
    ('data-branch-switch="cancel"', 1, "取消切换标记缺失"),
    ('data-branch-switch="confirm"', 1, "确认切换标记缺失"),
    ("data-branch-endpoint={endpoint.turnId}", 1, "分支端点列表标记缺失"),
    ('data-branch-turn="root"', 1, "会话开头标记缺失"),
    ("data-branch-turn={turn.turnId}", 1, "当前分支回合标记缺失"),
    ("data-branch-block", 1, "阻断提示标记缺失"),
    ("data-branch-stale", 1, "旧列表提示标记缺失"),
    ("data-branch-summary-issues", 1, "摘要问题标记缺失"),
    ("data-branch-turns-truncated", 1, "回合截断提示标记缺失"),
    ('role="alert"', 2, "错误播报语义数量不符"),
    ('role="status"', 6, "状态播报语义数量不符"),
    ("shouldFocusBranchRefresh", 2, "刷新焦点结算助手缺失"),
    ("shouldFocusBranchSwitch", 2, "切换焦点结算助手缺失"),
    ("useInlineConfirmFocus", 3, "行内确认焦点钩子缺失"),
    ("checked={summarize && !summaryBlocked}", 1, "摘要选项门禁缺失"),
    ("onSwitch(target.turnId, summarize && !summaryBlocked)", 1, "切换调用契约缺失"),
    ("onRefresh()", 1, "刷新回调缺失"),
    ("formatIsoDateTime", 2, "时间格式化契约缺失"),
    ("timeOf(", 5, "坏时间兜底调用缺失"),
    ("aria-pressed={target?.turnId === endpoint.turnId}", 1, "端点选择语义缺失"),
    ('aria-current={endpoint.isLeaf ? "location" : undefined}', 1, "当前位置语义缺失"),
    ("summaryBlocked", 5, "摘要阻断状态缺失"),
    ("isSettledTurn", 2, "已结束回合过滤缺失"),
    ("compactTitle", 2, "标题裁剪契约缺失"),
    ('"分支端点"', 1, "分支端点分区标题缺失"),
    ('"从这里重新开始"', 3, "重新开始文案缺失"),
    ('"确认切换"', 2, "确认切换文案缺失"),
    ('"正在切换…"', 1, "切换中状态文案缺失"),
)
REQUIRED_STYLE_FRAGMENTS = (
    "width: min(620px, 94vw);",
    "max-height: 88vh;",
    "max-height: 28vh;",
    "overflow-wrap: anywhere;",
    "overscroll-behavior: contain;",
    "transition-duration: 0.01ms;",
)


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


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
    return selectors


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = strip_comments(css)
    result: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 存在未闭合规则")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            body = cleaned[opening + 1:closing].strip()
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                allowed = (
                    BASE_SELECTORS if media is None
                    else NARROW_SELECTORS if media == NARROW
                    else REDUCED_SELECTORS
                )
                if "," in prelude or "*" in prelude or prelude not in allowed:
                    raise ValueError(f"未允许 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现嵌套样式块：{prelude}")
                result.append((media, prelude, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        found.append((name.strip().lower(), value.strip()))
    return found


def style_problems(style: str) -> list[str]:
    cleaned = strip_comments(style)
    problems: list[str] = []
    if re.search(r"\\|!\s*important\b|(?:^|[;{}])\s*content\s*:|\battr\s*\(|::[A-Za-z-]+|\burl\s*\(|@import\b", cleaned, re.I):
        problems.append("CSS 包含转义、属性内容、伪元素、外部资源或 !important")
    if re.search(r"\b(?:transition|animation)\s*:\s*none\b|\b(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:\.0+)?(?:ms|s)\b", cleaned, re.I):
        problems.append("CSS 使用了禁止的零时长或 none 动效")
    if COLOR.search(cleaned):
        problems.append("CSS 包含硬编码颜色")
    for name in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", cleaned):
        if not name.startswith("--cpui-") and name not in ALLOWED_VARS:
            problems.append(f"样式使用未登记变量：{name}")
    try:
        rules = parse_rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    seen: set[tuple[str | None, str]] = set()
    base_motion: set[tuple[str, str]] = set()
    reduced_motion: set[tuple[str, str]] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen:
            problems.append(f"重复 selector：{selector}")
        seen.add(key)
        for name, value in declarations(body):
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS:
                problems.append(f"未登记 CSS 变量：{name}")
            for token in (match.group(0) for match in VALUE_IDENTIFIER.finditer(value)):
                if token.lower() in NAMED_COLORS:
                    problems.append(f"CSS 包含硬编码命名颜色：{token}")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I):
                problems.append("存在零时长动效")
            if name.startswith("transition") or name.startswith("animation"):
                family = name.split("-", 1)[0]
                if media is None:
                    base_motion.add((selector, family))
                elif media == REDUCED:
                    if name != f"{family}-duration" or value != "0.01ms":
                        problems.append("reduced-motion 动效时长错误")
                    reduced_motion.add((selector, family))
                else:
                    problems.append("窄窗规则不得加入动效")
    for motion in base_motion:
        if motion not in reduced_motion:
            problems.append(f"基础动效未被 reduced-motion 覆盖：{motion[0]}")
    return problems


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
            statement = source.find(";", cursor, end)
            if statement >= 0 and (opening < 0 or statement < opening):
                prelude = source[cursor:statement].strip()
                if prelude.startswith("@"):
                    cursor = statement + 1
                    continue
                raise ValueError("CSS 缺少规则块")
            if opening < 0:
                raise ValueError("CSS 存在未闭合规则")
            prelude = source[cursor:opening].strip()
            closing = matching_brace(source, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                result.extend(split_selectors(prelude))
            cursor = closing + 1

    walk(0, len(source))
    return result


def legacy_problems(css: str, source: str) -> list[str]:
    problems: list[str] = []
    for selector in selector_preludes(css):
        if "\\" in selector:
            problems.append(f"{source} 的 selector 含 CSS 转义：{selector.strip()}")
            continue
        for token, pattern in LEGACY_PATTERNS.items():
            if pattern.search(selector):
                problems.append(f"{source} 残留 BranchDialog 旧 selector：{selector.strip()}（{token}）")
                break
    return problems


def shared_rule_problems(replica: str) -> list[str]:
    problems: list[str] = []
    for rule in SHARED_RULES:
        pattern = rf"(?m)^\s*{re.escape(rule)}\s*\{{"
        if re.search(pattern, replica) is None:
            problems.append(f"replica.css 缺失仍被共享的规则：{rule}")
    return problems


def _focus_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip().lower()
        if not separator or not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs or None


def _normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())


def _forbidden_focus_names(body: str) -> list[str]:
    pairs = _focus_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKEN_SELECTORS))
    )


def _rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))


def _mentions_branch_scope(selector: str) -> bool:
    cleaned = unescape_css(selector)
    return (
        selector_mentions_class(cleaned, "branch-dialog-surface")
        or selector_mentions_class(cleaned, "branch-row")
        or selector_mentions_class(cleaned, "rewind-points")
    )


def _locked_focus_rule(rule, selector: str) -> bool:
    return not rule.contexts and _normalized_selector(rule.selector) == selector


def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    """锁定分支弹窗滚动列表行按钮焦点环完全内缩，拒绝回流正向偏移或跨表覆盖。"""
    documents = dict(style_documents)
    documents["branch-dialog.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]
    for selector, expected in FOCUS_DECLARATIONS.items():
        matches = [rule for rule in rules if _locked_focus_rule(rule, selector)]
        if len(matches) != 1:
            problems.append(f"branch-dialog.css: {selector} 必须且只能声明一次，实际 {len(matches)} 条")
            continue
        pairs = _focus_pairs(matches[0].body)
        if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
            problems.append(f"branch-dialog.css: {selector} 焦点声明集合失配")
    for filename, css in documents.items():
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if filename == "branch-dialog.css" and any(
                _locked_focus_rule(rule, selector) for selector in FOCUS_DECLARATIONS
            ):
                continue
            scope = _rule_scope_text(rule)
            if not (_mentions_branch_scope(scope) and ":focus" in scope):
                continue
            forbidden = _forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(f"{filename}: {scope} 不得声明 " + "、".join(forbidden))
    problems.extend(
        protected_theme_token_problems(
            documents,
            token_filename="tokens.css",
            allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
        )
    )
    return problems


def component_problems(component: str) -> list[str]:
    problems: list[str] = []
    for fragment, expected, message in REQUIRED_COMPONENT:
        actual = component.count(fragment)
        if actual != expected:
            problems.append(f"{message}（{fragment} 数量 {actual}，预期 {expected}）")
    if RUNTIME.search(component):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def validate() -> tuple[int, int]:
    component, style, replica, app_style, docs, manifest = (
        read(path) for path in (COMPONENT, STYLE, REPLICA, APP_STYLE, DOCS, MANIFEST)
    )
    style_documents = {path.name: read(str(path.relative_to(ROOT))) for path in sorted(STYLES_DIR.glob("*.css"))}
    components = component_problems(component)
    if components:
        raise ValueError("；".join(components))
    styles = style_problems(style)
    if styles:
        raise ValueError("样式契约失败：" + "；".join(styles))
    focus_problems = focus_errors(style, style_documents)
    if focus_problems:
        raise ValueError("分支弹窗焦点环边界失败：" + "；".join(focus_problems))
    legacy = legacy_problems(replica, "replica.css")
    if legacy:
        raise ValueError("；".join(legacy))
    app_legacy = legacy_problems(app_style, "app.css")
    if app_legacy:
        raise ValueError("；".join(app_legacy))
    shared = shared_rule_problems(replica)
    if shared:
        raise ValueError("；".join(shared))
    for token in TOKENS:
        if token not in style:
            raise ValueError(f"CSS 缺少 CPUI token：{token}")
    for fragment in REQUIRED_STYLE_FRAGMENTS:
        if fragment not in style:
            raise ValueError(f"样式缺少关键声明：{fragment}")
    if f"Verify BranchDialog visual contract  scripts/{SCRIPT}" not in manifest or SCRIPT not in docs:
        raise ValueError("manifest/技术参考未登记 guard")

    rules = parse_rules(style)
    base_rules = {selector for media, selector, _ in rules if media is None}
    narrow_rules = {selector for media, selector, _ in rules if media == NARROW}
    reduced_rules = {selector for media, selector, _ in rules if media == REDUCED}
    structures = 0
    structures += expect(not components, "组件契约失败")
    structures += expect(not styles, "样式契约失败")
    structures += expect(not legacy, "replica.css 残留 BranchDialog 旧规则")
    structures += expect(not app_legacy, "app.css 残留 BranchDialog 旧规则")
    structures += expect(not shared, "replica.css 共享规则被误删")
    structures += expect(base_rules == BASE_SELECTORS, "基础 selector 集合与契约不一致")
    structures += expect(narrow_rules == NARROW_SELECTORS, "窄窗 selector 集合与契约不一致")
    structures += expect(reduced_rules == REDUCED_SELECTORS, "reduced-motion selector 集合与契约不一致")
    structures += len(TOKENS)
    structures += len(REQUIRED_STYLE_FRAGMENTS)
    structures += len(SHARED_RULES)
    structures += len(rules)
    structures += 1  # 焦点环边界扫描
    structures += 2  # manifest / docs registration

    behaviors = 0
    component_mutations = (
        (component.replace("branch-dialog-surface", "branch-dialog-outside", 1), "surface marker"),
        (component.replace('import "../styles/branch-dialog.css";', "", 1), "style import"),
        (component.replace("shouldFocusBranchRefresh", "shouldFocusBrokenRefresh"), "refresh focus"),
        (component.replace("shouldFocusBranchSwitch", "shouldFocusBrokenSwitch"), "switch focus"),
        (component.replace("checked={summarize && !summaryBlocked}", "checked={summarize}"), "summary gate"),
        (component.replace('role="alert"', 'role="status"', 1), "alert role"),
        (component.replace("data-branch-refresh", "data-branch-reload", 1), "refresh marker"),
        (component.replace("timeOf(", "brokenTimeOf(", 1), "time fallback"),
        (component + "\nwindow.boss.request('x');", "runtime injection"),
        (component + "\nconst timer = setTimeout(() => {}, 1);", "timer injection"),
    )
    for mutated, label in component_mutations:
        behaviors += expect(bool(component_problems(mutated)), "组件 mutation 未拒绝：" + label)

    style_mutations = (
        (style + "\n.branch-dialog-surface .outside { color: var(--cpui-foreground); }", "out of scope selector"),
        (style.replace(ROOT_SELECTOR + " {", ROOT_SELECTOR + ", body {", 1), "comma selector"),
        (style.replace("var(--cpui-foreground)", "var(--legacy-foreground)", 1), "legacy variable"),
        (style.replace("border: 1px solid var(--cpui-border);", "border: 1px solid #fff;", 1), "hardcoded color"),
        (style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1), "zero duration"),
        (style.replace(NARROW, "@media (max-width: 800px)", 1), "unregistered media"),
        (style.replace(".branch-dialog-surface .branch-row {", ".branch-dialog-surface * {", 1), "wildcard selector"),
        (style.replace("@media (prefers-reduced-motion: reduce)", "@media (prefers-color-scheme: dark)", 1), "media replacement"),
        (style + "\n@import url('x.css');", "external resource"),
        (style + "\n.branch-dialog-surface .dialog-form .evil { color: var(--cpui-foreground); }", "unknown selector"),
        (style.replace("max-height: 28vh;", "max-height: 28vh !important;", 1), "important"),
    )
    for mutated, label in style_mutations:
        behaviors += expect(bool(style_problems(mutated)), "样式 mutation 未拒绝：" + label)
    named_mutation = style.replace("color: var(--cpui-foreground);", "color: rebeccapurple;", 1)
    behaviors += expect(
        any("命名颜色" in problem for problem in style_problems(named_mutation)),
        "样式 mutation 未按命名颜色拒绝：named color",
    )

    legacy_mutations = (
        (replica + "\n.branch-row { color: red; }", "branch-row"),
        (replica + "\n.branch-row > .branch-row-copy { margin: 0; }", "descendant combinator"),
        (replica + "\n.branch-section-heading:hover span { color: red; }", "pseudo variant"),
        (replica + "\n.branch-confirm[data-x] { padding: 0; }", "attribute variant"),
        (replica + "\n.branch-row, .other { color: red; }", "comma variant"),
        (replica + "\n@media (max-width: 700px) { .branch-row { flex-direction: column; } }", "media variant"),
        (replica + '\n[class~="branch-badge"] { color: red; }', "attribute selector"),
        (replica + "\n.branch-summary-issues { color: red; }", "summary issues"),
    )
    for mutated, label in legacy_mutations:
        behaviors += expect(bool(legacy_problems(mutated, "replica.css")), "legacy mutation 未拒绝：" + label)
    escape_mutation = replica + "\n.branch\\2d row { color: red; }"
    behaviors += expect(
        any("CSS 转义" in problem for problem in legacy_problems(escape_mutation, "replica.css")),
        "legacy mutation 未按 CSS 转义拒绝：css escape",
    )
    app_mutation = app_style + "\n.branch-row { color: red; }"
    behaviors += expect(
        any("app.css" in problem for problem in legacy_problems(app_mutation, "app.css")),
        "app.css legacy mutation 未拒绝：branch-row",
    )

    shared_mutations = (
        (replica.replace(".rewind-dialog {", ".rewind-dialog-removed {", 1), "shared rewind-dialog"),
        (replica.replace(".dialog-actions {", ".dialog-actions-removed {", 1), "shared dialog-actions"),
        (replica.replace(".dialog-form label.branch-summary-option {", ".dialog-form label.branch-summary-option-removed {", 1), "shared summary option"),
    )
    for mutated, label in shared_mutations:
        behaviors += expect(bool(shared_rule_problems(mutated)), "共享规则 mutation 未拒绝：" + label)

    row_rule = ROW_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + INSET_OFFSET + ";\n}"
    expect(row_rule in style, "行内按钮焦点规则文本基线缺失")
    focus_rejections = (
        (style.replace(row_rule, row_rule.replace(FOCUS_OUTLINE + ";\n  outline-offset: " + INSET_OFFSET + ";", FOCUS_OUTLINE + ";\n  outline-offset: " + POSITIVE_OFFSET + ";"), 1), "行内按钮焦点不得回流正向偏移"),
        (style + "\n" + ROW_FOCUS_SELECTOR + " { outline: none; }", "行内按钮焦点规则不得重复回流"),
        (style + "\n" + SURFACE + " .branch-row .secondary-button:focus-visible { all: unset; }", "行内按钮焦点规则不得使用 all 重置"),
        (style.replace(row_rule, row_rule.replace("outline-offset: " + INSET_OFFSET + ";", "outline-offset: " + INSET_OFFSET + ";\n  outline-width: 0;"), 1), "行内按钮焦点规则不得追加 outline longhand"),
    )
    for mutated, label in focus_rejections:
        if mutated == style:
            raise ValueError("焦点 mutation 未改变输入：" + label)
        mutated_documents = dict(style_documents)
        mutated_documents["branch-dialog.css"] = mutated
        behaviors += expect(bool(focus_errors(mutated, mutated_documents)), "焦点变异未拒绝：" + label)
    cross_file = dict(style_documents)
    cross_file["app.css"] = style_documents["app.css"] + "\n" + SURFACE + " .branch-row .secondary-button:focus-visible { outline: none; }"
    behaviors += expect(bool(focus_errors(style, cross_file)), "其他样式表不得覆盖分支弹窗焦点环")
    safe_cross_file = dict(style_documents)
    safe_cross_file["app.css"] = style_documents["app.css"] + "\n.unrelated-surface .branch-note { color: var(--cpui-muted); }"
    behaviors += expect(not focus_errors(style, safe_cross_file), "非焦点跨样式表规则不应误判")

    require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = validate()
    except (OSError, ValueError) as error:
        print(f"BranchDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"BranchDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
