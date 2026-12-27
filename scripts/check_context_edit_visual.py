#!/usr/bin/env python3
"""核对 ContextEditDialog 的 CPUI scoped surface 与上下文编辑契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ContextEditDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/context-edit.css"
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
    print(f"ContextEdit visual: {structural} structural checks, {behavioral} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"ContextEdit visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
