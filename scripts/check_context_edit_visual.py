#!/usr/bin/env python3
"""核对 ContextEditDialog 的 CPUI scoped surface 与上下文编辑契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/ContextEditDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/context-edit.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_context_edit_visual.py"
SURFACE = ".context-edit-surface"
ROOT_SELECTOR = ".context-edit-surface.surface-dialog.context-edit-dialog"
REDUCED = "@media (prefers-reduced-motion: reduce)"
NARROW = "@media (max-width: 640px)"
ALLOWED_AT_RULES = frozenset((REDUCED, NARROW))
ALLOWED_SELECTORS = frozenset((
    ROOT_SELECTOR,
    SURFACE + " .context-edit-body",
    SURFACE + " .context-edit-note",
    SURFACE + " .context-edit-state span",
    SURFACE + " .context-edit-owner",
    SURFACE + " .context-edit-state",
    SURFACE + " .context-edit-state strong",
    SURFACE + " .context-edit-source",
    SURFACE + " .context-edit-source h3",
    SURFACE + " .context-edit-label",
    SURFACE + " .context-edit-source pre",
    SURFACE + " .context-edit-label textarea",
    SURFACE + " .context-edit-label textarea:focus-visible",
    SURFACE + " .context-edit-warning",
    SURFACE + " .context-edit-status",
    SURFACE + " .context-edit-actions",
    SURFACE + " .context-edit-actions > button",
    SURFACE + " > .surface-heading > button",
    SURFACE + " .context-edit-actions > button:focus-visible",
    SURFACE + " > .surface-heading > button:focus-visible",
    SURFACE + " .context-edit-badge",
    SURFACE + " .context-edit-badge.excluded",
    SURFACE + " .context-edit-badge.replaced",
))
ALLOWED_NON_CPUI_VARS = frozenset(("--radius-sm", "--radius-md", "--font-mono"))
REQUIRED_TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-border", "--cpui-foreground",
    "--cpui-muted", "--cpui-accent", "--cpui-danger", "--cpui-ring",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4",
    "--cpui-control-height-md", "--cpui-focus-ring-width", "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset", "--cpui-motion-fast",
)
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 !important"),
    (re.compile(r"@import\b|\burl\s*\(", re.I), "样式引入外部资源"),
    (re.compile(r"\\"), "CSS 转义绕过检查"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "禁止禁用动效"),
)
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\b(?:XMLHttpRequest|WebSocket|EventSource)\b", re.I), "network"),
    (re.compile(r"window\.boss|ipcRenderer|\b(?:ipc|rpc)\.invoke\b|window\.require", re.I), "IPC/RPC"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "HTML injection"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b|document\.cookie", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "timer"),
)
COLOR_FUNCTIONS = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset("red blue green black white yellow orange purple".split())
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
TEXTAREA_FOCUS_SELECTOR = SURFACE + " .context-edit-label textarea:focus-visible"
TEXTAREA_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
    "border-color": "var(--cpui-ring)",
}
ACTIONS_FOCUS_SELECTORS = (
    SURFACE + " .context-edit-actions > button:focus-visible",
    SURFACE + " > .surface-heading > button:focus-visible",
)
ACTIONS_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": POSITIVE_OFFSET,
}


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    depth = 0
    current: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            result.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    result.append("".join(current).strip())
    return result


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


def rules(css: str) -> list[tuple[str | None, tuple[str, ...], str, int]]:
    cleaned = without_comments(css)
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
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None:
                    raise ValueError("不允许嵌套 at-rule")
                if normalized not in ALLOWED_AT_RULES:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                selectors = tuple(split_selectors(prelude))
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现未允许 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式：{prelude}")
                result.append((media, selectors, body.strip(), order))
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
        result.append((name.strip().lower(), value.strip()))
    return result


def style_problems(css: str) -> list[str]:
    cleaned = without_comments(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)]
    for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", cleaned):
        if not variable.startswith("--cpui-") and variable not in ALLOWED_NON_CPUI_VARS:
            problems.append(f"使用未登记变量：{variable}")
    parsed = rules(cleaned)
    for _, selectors, body, _ in parsed:
        for _, value in declarations(body):
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value):
                problems.append(f"硬编码颜色：{selectors[0]}")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                problems.append(f"命名颜色：{selectors[0]}")
    base: dict[str, tuple[int, set[str]]] = {}
    reduced: dict[str, list[tuple[int, str]]] = {}
    for media, selectors, body, order in parsed:
        kinds = {"transition" for name, _ in declarations(body) if name == "transition" or name.startswith("transition-")}
        if media is None and kinds:
            for selector in selectors:
                base[selector] = (order, kinds)
        if media == REDUCED:
            for name, value in declarations(body):
                if name != "transition-duration" or value != "0.01ms":
                    problems.append("reduced-motion 只允许 transition-duration: 0.01ms")
                for selector in selectors:
                    reduced.setdefault(selector, []).append((order, "transition"))
    for selector, (order, _) in base.items():
        entries = reduced.get(selector, [])
        if not entries or any(item_order <= order for item_order, _ in entries):
            problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
    return problems


def component_problems(component: str) -> list[str]:
    problems: list[str] = []
    render = component[component.index("return <ModalSurface"):]
    if any(pattern.search(component) for pattern, _ in RUNTIME_PATTERNS):
        problems += [category for pattern, category in RUNTIME_PATTERNS if pattern.search(component)]
    if any(pattern.search(render) for pattern, _ in RUNTIME_PATTERNS):
        problems += [f"render:{category}" for pattern, category in RUNTIME_PATTERNS if pattern.search(render)]
    return problems


def _focus_pairs(body: str) -> list[tuple[str, str]] | None:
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
    documents["context-edit.css"] = style
    problems: list[str] = []
    try:
        parsed = rules(documents["context-edit.css"])
    except ValueError as error:
        return [str(error)]
    registered = {TEXTAREA_FOCUS_SELECTOR: TEXTAREA_FOCUS_DECLARATIONS}
    for selector, declarations in ((selector, ACTIONS_FOCUS_DECLARATIONS) for selector in ACTIONS_FOCUS_SELECTORS):
        registered[selector] = declarations
    seen: set[str] = set()
    for media, selectors, body, _ in parsed:
        if media is not None:
            continue
        for selector in selectors:
            if selector not in registered:
                continue
            if selector in seen:
                problems.append(f"context-edit.css: {selector} 焦点规则重复声明")
                continue
            seen.add(selector)
            pairs = _focus_pairs(body)
            expected = registered[selector]
            if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
                problems.append(f"context-edit.css: {selector} 焦点声明集合失配")
    for selector in registered:
        if selector not in seen:
            problems.append(f"context-edit.css: 缺少 {selector} 焦点规则")
    for filename, css in documents.items():
        if filename == "context-edit.css":
            continue
        source = without_comments(css)
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", source):
            selector, body = match.group(1).strip(), match.group(2)
            if ":focus" not in selector:
                continue
            if not re.search(r"context-edit-surface|context-edit-label|context-edit-body|context-edit-actions", selector):
                continue
            pairs = _focus_pairs(body)
            names = {name for name, _ in (pairs or ())}
            if names & {"outline", "all"} or any(name.startswith("outline-") for name in names):
                problems.append(f"{filename}: {selector} 不得声明焦点几何")
    return problems


def main() -> int:
    component = read(COMPONENT)
    style = read(STYLE)
    structural = 0
    behavioral = 0
    checks = (
        (component.count("context-edit-dialog context-edit-surface") == 1, "surface marker 必须唯一"),
        (component.count('import "../styles/context-edit.css";') == 1, "样式导入必须唯一"),
        ("<ModalSurface title={title} onClose={close} closeDisabled={saving}" in component, "ModalSurface 行为接线缺失"),
        ("ref={bodyRef}" in component and "context-edit-body" in component, "body ref 契约缺失"),
        ("readContextEdit(threadId, itemId)" in component and "writeContextEdit({ threadId, itemId, sourceDigest: record.sourceDigest" in component, "读写 RPC 契约缺失"),
        ("sourceDigest" in component and "writeContextEdit" in component, "来源摘要并发校验缺失"),
        ("readContextEditDraft" in component and "writeContextEditDraft" in component and "clearContextEditDraft" in component, "草稿持久化契约缺失"),
        ("shouldFocusContextEditAction" in component and "actionFocus.current" in component, "焦点回执契约缺失"),
        ("role=" + '"status"' in component and "role=" + '"alert"' in component, "状态播报契约缺失"),
        ("data-context-edit-action=" + '"restore"' in component and "data-context-edit-action=" + '"exclude"' in component and "data-context-edit-action=" + '"replace"' in component, "动作标记缺失"),
        ("data-context-edit-reload" in component and "重新读取状态" in component, "刷新动作缺失"),
        ("disabled={saving}" in component and "disabled={blocked" in component, "忙碌禁用契约缺失"),
        ("context-edit-source" in component and "context-edit-label" in component, "内容分区缺失"),
        (not component_problems(component), "组件不得新增危险 runtime 能力"),
    )
    for condition, message in checks:
        if not condition:
            raise ValueError(message)
        structural += 1
    parsed = rules(style)
    if len(parsed) < 24:
        raise ValueError("ContextEditDialog scoped CSS 规则不完整")
    structural += 1
    for token in REQUIRED_TOKENS:
        if token not in style:
            raise ValueError(f"缺少 CPUI token：{token}")
        structural += 1
    problems = style_problems(style)
    if problems:
        raise ValueError("样式契约失败：" + "；".join(problems))
    structural += 4
    style_documents = {path.name: read(str(STYLES_DIR / path.name)) for path in sorted(STYLES_DIR.glob("*.css"))}
    focus_problems = focus_errors(style, style_documents)
    if focus_problems:
        raise ValueError("上下文编辑焦点环边界失败：" + "；".join(focus_problems))
    structural += 1
    mutations = (
        (style + "\n.context-edit-surface .outside { color: var(--cpui-foreground); }", "未允许 selector"),
        (style + "\n.context-edit-surface .context-edit-body, body { color: var(--cpui-foreground); }", "逗号越界 selector"),
        (style + "\n@media (max-width: 500px) { .context-edit-surface .context-edit-body { gap: var(--cpui-space-1); } }", "未登记媒体查询"),
        (style + "\n.context-edit-surface .context-edit-body { color: #fff; }", "硬编码颜色"),
        (style + "\n.context-edit-surface .context-edit-body { transition: none; }", "禁用动效"),
    )
    for mutated, expected in mutations:
        try:
            if expected == "未允许 selector" or expected == "逗号越界 selector" or expected == "未登记媒体查询":
                rules(without_comments(mutated))
            else:
                style_problems(mutated)
        except ValueError:
            behavioral += 1
            continue
        if expected in ("硬编码颜色", "禁用动效") and style_problems(mutated):
            behavioral += 1
            continue
        raise ValueError(f"样式变异未拒绝：{expected}")
    if component_problems(component):
        raise ValueError("runtime 变异检查失败")
    behavioral += 1
    focus_rejections = (
        (style.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1), "textarea 焦点不得回流正向偏移"),
        (style + "\n" + TEXTAREA_FOCUS_SELECTOR + " { outline: none; }", "textarea 焦点规则不得重复回流"),
        (style + "\n" + ACTIONS_FOCUS_SELECTORS[0] + " { all: unset; }", "动作按钮焦点规则不得使用 all 重置"),
        (style.replace(
            "outline-offset: " + FOCUS_OFFSET + "; border-color: var(--cpui-ring); }",
            "outline-offset: " + FOCUS_OFFSET + "; border-color: var(--cpui-ring); outline-width: 0; }",
            1), "textarea 焦点规则不得追加 outline longhand"),
        (style.replace(
            "outline-offset: " + POSITIVE_OFFSET + "; }",
            "outline-offset: " + FOCUS_OFFSET + "; }",
            1), "动作按钮焦点不得改为内嵌偏移"),
    )
    for source, label in focus_rejections:
        if source == style:
            raise ValueError("上下文编辑焦点 mutation 未改变输入：" + label)
        mutated_documents = dict(style_documents)
        mutated_documents["context-edit.css"] = source
        if not focus_errors(source, mutated_documents):
            raise ValueError("上下文编辑焦点变异未拒绝：" + label)
        behavioral += 1
    cross_file = dict(style_documents)
    cross_file["app.css"] = style_documents["app.css"] + "\n" + SURFACE + " .context-edit-label textarea:focus-visible { outline: none; }"
    if not focus_errors(style, cross_file):
        raise ValueError("其他样式表不得覆盖上下文编辑焦点环")
    behavioral += 1
    safe_cross_file = dict(style_documents)
    safe_cross_file["app.css"] = style_documents["app.css"] + "\n.unrelated-surface .context-note { color: var(--cpui-muted); }"
    if focus_errors(style, safe_cross_file):
        raise ValueError("非焦点跨样式表规则不应误判")
    behavioral += 1
    require_documented_counts(read(DOCS), DOCS, SCRIPT, structural, behavioral)
    print(f"ContextEdit visual: {structural} structural checks, {behavioral} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"ContextEdit visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
