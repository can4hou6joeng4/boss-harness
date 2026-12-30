#!/usr/bin/env python3
"""核对 RewindOverlay 的 CPUI scoped visual contract。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import parse_rules as parse_legacy_rules, selector_mentions_class  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/RewindOverlay.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/rewind-overlay.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_rewind_overlay_visual.py"
LEGACY_REWIND_CLASSES = ("rewind-point",)
SURFACE = ".rewind-overlay-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = (NARROW, REDUCED)
BASE_SELECTORS = frozenset((
    SURFACE,
    SURFACE + " .rewind-overlay-form",
    SURFACE + " .context-panel-owner",
    SURFACE + " .context-panel-owner strong",
    SURFACE + " .context-panel-owner code",
    SURFACE + " .context-panel-note",
    SURFACE + " .rewind-overlay-form > p",
    SURFACE + " .rewind-points-surface",
    SURFACE + " .rewind-point",
    SURFACE + " .rewind-point.selected",
    SURFACE + " .rewind-point input",
    SURFACE + " .rewind-point input:focus-visible",
    SURFACE + " .rewind-point span",
    SURFACE + " .rewind-point strong",
    SURFACE + " .rewind-point small",
    SURFACE + " .rewind-overlay-empty",
    SURFACE + " .dialog-actions",
    SURFACE + " .dialog-actions button",
    SURFACE + " .dialog-actions button:focus-visible",
    SURFACE + " .dialog-actions button:disabled",
))
NARROW_SELECTORS = frozenset((
    SURFACE + ".rewind-dialog",
    SURFACE + " .rewind-overlay-form",
    SURFACE + " .rewind-points-surface",
    SURFACE + " .dialog-actions",
    SURFACE + " .dialog-actions button",
))
REDUCED_SELECTORS = frozenset((
    SURFACE + " .rewind-point",
    SURFACE + " .dialog-actions button",
))
ALLOWED_VARS = {"--radius-md"}
TOKENS = (
    "--cpui-foreground", "--cpui-muted", "--cpui-border",
    "--cpui-focus-ring-color", "--cpui-focus-ring-width",
    "--cpui-focus-ring-offset", "--cpui-motion-fast",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-6", "--cpui-control-height-sm",
)
RUNTIME = re.compile(
    r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(|"
    r"window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|"
    r"document\.(?:querySelector|createElement|write|execCommand)",
    re.I,
)
COLOR = re.compile(
    r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(",
    re.I,
)
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
POINT_FOCUS_SELECTOR = SURFACE + " .rewind-point input:focus-visible"
POINT_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
ACTIONS_FOCUS_SELECTOR = SURFACE + " .dialog-actions button:focus-visible"
ACTIONS_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": POSITIVE_OFFSET,
}


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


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
                allowed = BASE_SELECTORS if media is None else NARROW_SELECTORS if media == NARROW else REDUCED_SELECTORS
                if "," in prelude or prelude not in allowed:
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
    if re.search(r"\\|!\s*important\b|(?:^|[;{}])\s*content\s*:|\battr\s*\(|::[A-Za-z-]+|\burl\s*\(", cleaned, re.I):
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


def _focus_declaration_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        normalized = name.strip().lower()
        if not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs or None


def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    documents = dict(style_documents)
    documents["rewind-overlay.css"] = style
    problems: list[str] = []
    try:
        rules = parse_rules(documents["rewind-overlay.css"])
    except ValueError as error:
        return [str(error)]
    registered = {
        POINT_FOCUS_SELECTOR: (POINT_FOCUS_DECLARATIONS, None),
        ACTIONS_FOCUS_SELECTOR: (ACTIONS_FOCUS_DECLARATIONS, None),
    }
    for (media, selector, body), (expected, _) in (
        ((media, selector, body), registered.get(selector, (None, None)))
        for media, selector, body in rules
    ):
        if expected is None:
            continue
        pairs = _focus_declaration_pairs(body)
        if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
            problems.append(f"rewind-overlay.css: {selector} 焦点声明集合失配")
    for filename, css in documents.items():
        if filename == "rewind-overlay.css":
            continue
        cleaned = strip_comments(css)
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", cleaned):
            selector, body = match.group(1).strip(), match.group(2)
            if ":focus" not in selector:
                continue
            if not re.search(r"rewind-overlay-surface|rewind-point|rewind-points", selector):
                continue
            pairs = _focus_declaration_pairs(body)
            names = {name for name, _ in (pairs or ())}
            if names & {"outline", "all"} or any(name.startswith("outline-") for name in names):
                problems.append(f"{filename}: {selector} 不得声明焦点几何")
    return problems


def component_problems(component: str) -> list[str]:
    required = (
        'import "../styles/rewind-overlay.css";',
        'className="rewind-dialog rewind-overlay-surface"',
        'className="dialog-form rewind-overlay-form"',
        'className="rewind-points rewind-points-surface"',
        "data-rewind-owner={target.threadId}",
        'type="radio" name="rewind-point"',
        "checked={selected === index}",
        "onConfirmRewind(point.count)",
        "当前没有可回溯的消息。",
        'type="button" className="secondary-button"',
        'type="button" className="solid-button"',
    )
    problems = [f"组件契约缺失：{fragment}" for fragment in required if component.count(fragment) != 1]
    if RUNTIME.search(component):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def legacy_errors(replica_css: str) -> list[str]:
    return [
        f"replica.css 残留 RewindOverlay 旧 selector：{rule.selector}"
        for rule in parse_legacy_rules(replica_css)
        if any(selector_mentions_class(rule.selector, token) for token in LEGACY_REWIND_CLASSES)
    ]


def check() -> tuple[int, int]:
    component, style, replica, docs, manifest = (read(path) for path in (COMPONENT, STYLE, REPLICA, DOCS, "scripts/check_manifest.txt"))
    component_errors = component_problems(component)
    if component_errors:
        raise ValueError("；".join(component_errors))
    if SURFACE in replica or "rewind-points-surface" in replica:
        raise ValueError("replica.css 残留 Rewind scoped selector")
    legacy = legacy_errors(replica)
    if legacy:
        raise ValueError("；".join(legacy))
    style_errors = style_problems(style)
    if style_errors:
        raise ValueError("样式契约失败：" + "；".join(style_errors))
    rules = parse_rules(style)
    for token in TOKENS:
        if token not in style:
            raise ValueError(f"CSS 缺少 CPUI token：{token}")
    for fragment in (
        "width: min(560px, 94vw);", "max-height: 42vh;", "max-height: 32vh;",
        "overflow-wrap: anywhere;", "overscroll-behavior: contain;",
        "transition-duration: 0.01ms;",
        ".rewind-overlay-surface.rewind-dialog",
    ):
        if fragment not in style:
            raise ValueError(f"样式缺少关键声明：{fragment}")
    if f"Verify RewindOverlay visual contract  scripts/{SCRIPT}" not in manifest or SCRIPT not in docs:
        raise ValueError("manifest/技术参考未登记 guard")
    style_documents = {
        path.name: (ROOT / "apps/desktop/src/renderer/src/styles" / path.name).read_text(encoding="utf-8")
        for path in sorted((ROOT / "apps/desktop/src/renderer/src/styles").glob("*.css"))
    }
    focus_problems = focus_errors(style, style_documents)
    if focus_problems:
        raise ValueError("回溯点焦点环边界失败：" + "；".join(focus_problems))
    structures = 12 + len(TOKENS) + 6 + len(rules) + 3
    behavior = 0
    for source in (
        component.replace("rewind-overlay-surface", "rewind-overlay-outside", 1),
        component.replace('type="button" className="solid-button"', 'className="solid-button"', 1),
        component + "\nwindow.boss.request('x');",
    ):
        if not component_problems(source):
            raise ValueError("组件变异未拒绝")
        behavior += 1
    mutations = (
        style + "\n.rewind-overlay-surface .outside { color: var(--cpui-foreground); }",
        style.replace(SURFACE + " {", SURFACE + ", body {", 1),
        style.replace("var(--cpui-foreground)", "var(--legacy-foreground)", 1),
        style.replace("background: color-mix(in srgb, var(--cpui-foreground) 7%, transparent);", "background: #fff;", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style.replace(REDUCED, "@media (max-width: 700px)", 1),
        style.replace(".rewind-overlay-surface .rewind-point {", ".rewind-overlay-surface * {", 1),
    )
    for source in mutations:
        if not style_problems(source):
            raise ValueError("样式变异未拒绝")
        behavior += 1
    focus_rejections = (
        (
            style.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1),
            "回溯点焦点不得回流正向偏移",
        ),
        (
            style + "\n" + POINT_FOCUS_SELECTOR + " { outline: none; }",
            "回溯点焦点规则不得重复回流",
        ),
        (
            style.replace(
                POINT_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n}",
                POINT_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  outline-width: 0;\n}",
                1,
            ),
            "回溯点焦点规则不得追加 outline longhand",
        ),
        (
            style.replace(ACTIONS_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + POSITIVE_OFFSET + ";\n}",
                        ACTIONS_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n}", 1),
            "页脚按钮焦点不得改为内嵌偏移",
        ),
    )
    for source, label in focus_rejections:
        if source == style:
            raise ValueError("回溯点焦点 mutation 未改变输入：" + label)
        mutated_documents = dict(style_documents)
        mutated_documents["rewind-overlay.css"] = source
        if not focus_errors(source, mutated_documents):
            raise ValueError("回溯点焦点变异未拒绝：" + label)
        behavior += 1
    cross_file = dict(style_documents)
    cross_file["app.css"] = style_documents["app.css"] + "\n" + SURFACE + " .rewind-point input:focus-visible { outline: none; }"
    if not focus_errors(style, cross_file):
        raise ValueError("其他样式表不得覆盖回溯点焦点环")
    behavior += 1
    safe_cross_file = dict(style_documents)
    safe_cross_file["app.css"] = style_documents["app.css"] + "\n.unrelated-surface .rewind-note { color: var(--cpui-muted); }"
    if focus_errors(style, safe_cross_file):
        raise ValueError("非焦点跨样式表规则不应误判")
    behavior += 1
    legacy_mutations = (
        (replica + "\n.rewind-point { display: flex; }", True),
        (replica + "\n.rewind-point.selected { background: transparent; }", True),
        (replica + "\n.rewind-point input { width: auto; }", True),
        (replica + "\n.rewind-point span { display: flex; }", True),
        (replica + "\n[class~=\"rewind-point\"] { display: flex; }", True),
        (replica + "\n:where(.rewind-point) { display: flex; }", True),
        (replica + "\n.rewind\\2d point { display: flex; }", True),
        (replica + "\n.rewind-point-extra { display: flex; }", False),
    )
    for source, should_reject in legacy_mutations:
        if bool(legacy_errors(source)) != should_reject:
            raise ValueError("旧级联 selector mutation 未按预期处理")
        behavior += 1
    require_documented_counts(docs, DOCS, SCRIPT, structures, behavior)
    return structures, behavior


def main() -> int:
    try:
        structures, behavior = check()
    except (OSError, ValueError) as error:
        print(f"RewindOverlay visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"RewindOverlay visual: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
