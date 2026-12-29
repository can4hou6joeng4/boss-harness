#!/usr/bin/env python3
"""核对 WorkspaceSkills 的 CPUI scoped surface 与既有技能目录契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/workspace-skills.css"
SURFACE = ".workspace-skills-surface"
ALLOWED_MEDIA = {"@media (max-width: 699px)"}
ALLOWED_SELECTORS = {
    SURFACE + suffix for suffix in (
        " .workspace-skill-layout", " .workspace-skill-list",
        " .workspace-skill-row", " .workspace-skill-row:hover",
        " .workspace-skill-row.is-selected", " .workspace-skill-row:focus-visible",
        " .workspace-skill-row > span:nth-child(2)", " .workspace-skill-row .skill-icon",
        " .workspace-skill-row strong", " .workspace-skill-row small",
        " .workspace-skill-row p", " .workspace-skill-detail",
        " .workspace-skill-detail .page-section-head", " .workspace-skill-meta",
        " .workspace-skill-description", " .workspace-skill-content",
        " .workspace-skill-actions", " .workspace-skill-hint",
        " .workspace-skill-tools", " .workspace-skill-search",
        " .workspace-skill-source", " .workspace-skill-problems",
        " .workspace-skill-problems strong", " .workspace-skill-problems p",
        " .workspace-skill-problems ul", " .workspace-skill-source code",
        " .page-tool-empty", " .page-empty-note",
        " .workspace-skill-actions > button",
    )
}
ALLOWED_VARS = {"--radius-md", "--radius-lg", "--font-mono"}
TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted",
    "--cpui-border", "--cpui-ring", "--cpui-warning", "--cpui-space-1",
    "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-6",
    "--cpui-control-height-md", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
)
FORBIDDEN_RUNTIME = (
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b|window\.boss|ipcRenderer|window\.require", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|\b(?:eval|Function)\s*\(", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage)\b|document\.cookie|\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(", re.I),
)
FORBIDDEN_CSS = (re.compile(r"!\s*important\b|@import\b|\burl\s*\(", re.I), re.compile(r"#(?:[0-9a-f]{3,8})\b|(?<![A-Za-z-])(?:red|blue|green|black|white|yellow|orange|purple)(?![A-Za-z-])", re.I))
REQUIRED_DECLARATIONS = {
    SURFACE + " .workspace-skill-row": {
        "display": "flex", "align-items": "flex-start", "gap": "var(--cpui-space-3)",
        "min-width": "0", "padding": "var(--cpui-space-3)",
        "border": "1px solid var(--cpui-border)", "border-radius": "var(--radius-lg)",
        "background": "transparent", "color": "var(--cpui-foreground)",
    },
    SURFACE + " .workspace-skill-row:hover": {"background": "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)"},
    SURFACE + " .workspace-skill-row.is-selected": {"background": "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)", "border-color": "var(--cpui-ring)"},
    SURFACE + " .workspace-skill-row:focus-visible": {
        "outline": "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)",
        "outline-offset": "var(--cpui-focus-ring-offset)",
    },
    SURFACE + " .workspace-skill-detail": {
        "min-width": "0", "min-height": "140px", "padding": "var(--cpui-space-4)",
        "border": "1px solid var(--cpui-border)", "border-radius": "var(--radius-lg)",
        "background": "var(--cpui-surface)",
    },
    SURFACE + " .workspace-skill-content": {
        "max-height": "360px", "min-width": "0", "overflow": "auto",
        "margin": "var(--cpui-space-3) 0", "padding": "var(--cpui-space-3)",
        "border": "1px solid var(--cpui-border)", "border-radius": "var(--radius-md)",
        "background": "var(--cpui-background)", "color": "var(--cpui-foreground)",
    },
}

def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")

def clean(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def brace(text: str, opening: int, end: int) -> int:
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

def selectors(prelude: str) -> list[str]:
    return [part.strip() for part in prelude.split(",")]

def declaration_map(css: str) -> dict[str, dict[str, str]]:
    actual: dict[str, dict[str, str]] = {}
    for media, found, body in parse(css):
        if media is not None:
            continue
        values = {match.group(1): re.sub(r"\s+", " ", match.group(2).strip()) for match in re.finditer(r"([\w-]+)\s*:\s*([^;{}]+)\s*;?", body)}
        for selector in found:
            actual.setdefault(selector, {}).update(values)
    return actual

def declaration_errors(css: str) -> list[str]:
    try:
        actual = declaration_map(css)
    except ValueError as error:
        return [str(error)]
    return [f"声明缺失或漂移：{selector}" for selector, expected in REQUIRED_DECLARATIONS.items() if any(actual.get(selector, {}).get(name) != value for name, value in expected.items())]

def remove_declaration(css: str, selector: str, property_name: str) -> str:
    text = clean(css)
    cursor = 0
    while True:
        opening = text.find("{", cursor)
        if opening < 0:
            return css
        prelude_start = text.rfind("}", 0, opening) + 1
        prelude = re.sub(r"\s+", " ", text[prelude_start:opening].strip())
        closing = brace(text, opening, len(text))
        if closing < 0:
            return css
        if selector in selectors(prelude):
            body = css[opening + 1:closing]
            changed, count = re.subn(rf"\s*{re.escape(property_name)}\s*:[^;]+;", "", body, count=1)
            if count:
                return css[:opening + 1] + changed + css[closing:]
        cursor = closing + 1

def parse(css: str) -> list[tuple[str | None, list[str], str]]:
    text = clean(css)
    output: list[tuple[str | None, list[str], str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = brace(text, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = re.sub(r"\s+", " ", text[cursor:opening].strip())
            body = text[opening + 1:closing]
            if prelude.startswith("@"):
                if media or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"未允许的媒体查询：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                found = selectors(prelude)
                if any(item not in ALLOWED_SELECTORS for item in found):
                    raise ValueError(f"未允许的 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError("发现嵌套样式")
                output.append((media, found, body))
            cursor = closing + 1
    walk(0, len(text), None)
    return output

def check() -> tuple[int, int]:
    component = read(COMPONENT)
    style = read(STYLE)
    structural = 0
    checks = (
        component.count("workspace-skills-surface") == 1,
        component.count('import "../styles/workspace-skills.css";') == 1,
        "workspace-skill-layout" in component and "workspace-skill-detail" in component,
        "data-skill-id" in component and "aria-pressed" in component,
        "data-skill-refresh" in component and "onRefresh" in component,
        "data-skill-reload" in component and "重新读取" in component,
        "data-skill-edit" in component and "data-skill-create" in component,
        "data-skill-id" in component and "data-skill-delete" not in component,
        "onUseSkill(selected.id)" in component,
        "readSkill(selectedId)" in component,
        "props.onOpenDialog" in component and "skillSourceSummary" in component,
        "role=\"status\"" in component and "role=\"alert\"" in component,
        not any(pattern.search(component) for pattern in FORBIDDEN_RUNTIME),
    )
    for ok in checks:
        if not ok:
            raise ValueError("WorkspaceSkills 结构契约失败")
        structural += 1
    parsed = parse(style)
    if len(parsed) < 24:
        raise ValueError("WorkspaceSkills scoped CSS 规则不完整")
    structural += 1
    declaration_failures = declaration_errors(style)
    if declaration_failures:
        raise ValueError("WorkspaceSkills 声明契约失败：" + "；".join(declaration_failures))
    structural += 1
    for token in TOKENS:
        if token not in style:
            raise ValueError(f"缺少 CPUI token：{token}")
        structural += 1
    for pattern in FORBIDDEN_CSS:
        if pattern.search(clean(style)):
            raise ValueError("WorkspaceSkills 样式含未允许颜色或资源")
    for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", style):
        if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
            raise ValueError(f"使用未登记变量：{variable}")
    structural += 2
    mutations = (
        (style + "\n.workspace-skills-surface body { color: var(--cpui-foreground); }", "selector"),
        (style + "\n@media (max-width: 640px) { .workspace-skills-surface .workspace-skill-row { gap: var(--cpui-space-1); } }", "media"),
        (style + "\n.workspace-skills-surface .workspace-skill-row { color: #fff; }", "color"),
    )
    behavior = 0
    for mutation, kind in mutations:
        try:
            parse(mutation)
            if any(pattern.search(clean(mutation)) for pattern in FORBIDDEN_CSS):
                raise ValueError("forbidden CSS mutation")
        except ValueError:
            behavior += 1
            continue
        raise ValueError("WorkspaceSkills 样式 mutation 未拒绝")
    for selector, property_name in (
        (SURFACE + " .workspace-skill-row", "padding"),
        (SURFACE + " .workspace-skill-row", "border"),
        (SURFACE + " .workspace-skill-row", "border-radius"),
        (SURFACE + " .workspace-skill-row", "background"),
        (SURFACE + " .workspace-skill-detail", "background"),
        (SURFACE + " .workspace-skill-content", "overflow"),
    ):
        mutated = remove_declaration(style, selector, property_name)
        if mutated == style:
            raise ValueError(f"WorkspaceSkills declaration mutation 未改变输入：{selector} {property_name}")
        if not declaration_errors(mutated):
            raise ValueError(f"WorkspaceSkills declaration mutation 未触发契约：{selector} {property_name}")
        behavior += 1
    if not any(pattern.search(component) for pattern in FORBIDDEN_RUNTIME):
        behavior += 1
    return structural, behavior

if __name__ == "__main__":
    try:
        structural, behavior = check()
    except (OSError, ValueError) as error:
        print(f"WorkspaceSkills visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
    print(f"WorkspaceSkills visual: {structural} structural checks, {behavior} behavior checks passed")
