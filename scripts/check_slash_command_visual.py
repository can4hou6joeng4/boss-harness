#!/usr/bin/env python3
"""核对 SlashCommandList 的 CPUI scoped surface 与键盘菜单契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SlashCommandList.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/slash-command-surface.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_slash_command_visual.py"
SURFACE = ".slash-command-surface"
MEDIA = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"

BASE = frozenset((
    SURFACE,
    SURFACE + " > .popup-command-header",
    SURFACE + " > .popup-command-list",
    SURFACE + " .popup-command-item",
    SURFACE + " .popup-command-item:hover",
    SURFACE + " .popup-command-item.selected",
    SURFACE + " .popup-command-left",
    SURFACE + " .popup-command-left > div",
    SURFACE + " .popup-command-icon",
    SURFACE + " .popup-command-title",
    SURFACE + " .popup-command-name",
    SURFACE + " .popup-command-label",
    SURFACE + " .popup-command-desc",
    SURFACE + " .popup-command-empty",
))
NARROW = frozenset((
    SURFACE,
    SURFACE + " > .popup-command-header",
    SURFACE + " .popup-command-item",
    SURFACE + " .popup-command-title",
    SURFACE + " .popup-command-desc",
))
REDUCED_SET = frozenset((SURFACE, SURFACE + " .popup-command-item"))
ALLOWED = {None: BASE, MEDIA: NARROW, REDUCED: REDUCED_SET}
TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-border",
    "--cpui-foreground", "--cpui-muted", "--cpui-accent",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-row-height", "--cpui-motion-fast",
)
ALLOWED_VARS = {"--radius-md", "--radius-lg", "--font-mono", "--shadow-popup"}
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
RUNTIME = re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(|window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML", re.I)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 缺少规则花括号")
            prelude = re.sub(r"\s+", " ", text[cursor:opening]).strip()
            depth = 1
            index = opening + 1
            while index < end and depth:
                if text[index] == "{": depth += 1
                elif text[index] == "}": depth -= 1
                index += 1
            if depth:
                raise ValueError("CSS 花括号不匹配")
            body = text[opening + 1:index - 1].strip()
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, index - 1, prelude)
            else:
                if media not in ALLOWED or prelude not in ALLOWED[media]:
                    raise ValueError(f"未允许的 selector：{prelude}")
                if "," in prelude or "{" in body or "}" in body:
                    raise ValueError("禁止逗号分组或嵌套样式")
                rules.append((media, prelude, body))
            cursor = index
    walk(0, len(text), None)
    return rules

def style_problems(css: str) -> list[str]:
    source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    problems: list[str] = []
    if re.search(r"!\s*important|@import|\burl\s*\(|\\|(?<!-)\bcontent\s*:|\battr\s*\(", source, re.I):
        problems.append("样式包含禁止能力")
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return [str(error)]
    seen: set[tuple[str | None, str]] = set()
    motions: set[tuple[str, str]] = set()
    overrides: set[tuple[str, str]] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen: problems.append("重复 selector")
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and name not in ALLOWED_VARS and not name.startswith("--cpui-"):
                problems.append("未登记变量")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value):
                if variable not in ALLOWED_VARS and not variable.startswith("--cpui-"):
                    problems.append("引用未登记变量")
            if COLOR.search(value): problems.append("硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I): problems.append("零时长动效")
            if name in ("animation-iteration-count",):
                if media == REDUCED and value != "1": problems.append("reduced-motion 动效错误")
                continue
            if name.startswith("transition") or name.startswith("animation"):
                kind = name.split("-", 1)[0]
                if media is None: motions.add((selector, kind))
                elif media == REDUCED:
                    if name not in ("transition-duration", "animation-duration") or value != "0.01ms":
                        problems.append("reduced-motion 动效错误")
                    overrides.add((selector, kind))
                else:
                    problems.append("窄窗不得声明动效")
    for motion in motions:
        if motion not in overrides: problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems

def component_problems(component: str) -> list[str]:
    required = (
        'import "../styles/slash-command-surface.css";',
        'className="popup-command-menu slash-command-surface"',
        "export function slashMenuVisible",
        "export function filterSlashCommands",
        "export const SLASH_COMMANDS",
        "role={filtered.length ? \"listbox\" : undefined}",
        "role=\"option\"", "tabIndex={-1}", "aria-selected={isSelected}",
        "role=\"status\"", "onClick={() => onSelect(item)}",
        '".popup-command-item.selected"',
        "document.addEventListener(\"mousedown\"",
    )
    return ["组件契约缺失" for fragment in required if fragment not in component] + (["出现危险 runtime"] if RUNTIME.search(component) else [])

def check() -> tuple[int, int]:
    component, style = read(COMPONENT), read(STYLE)
    if (problems := component_problems(component)):
        raise ValueError("；".join(problems))
    rules = parse_rules(style)
    if {(media, selector) for media, selector, _ in rules} != {(media, selector) for media, selectors in ALLOWED.items() for selector in selectors}:
        raise ValueError("CSS selector/media 集合漂移")
    if (problems := style_problems(style)):
        raise ValueError("样式契约失败：" + "；".join(problems))
    if re.search(r"\.popup-command-", read(APP_CSS) + read(REPLICA)):
        raise ValueError("旧 popup-command 规则未清理")
    for token in TOKENS:
        if token not in style: raise ValueError(f"缺少 CPUI token：{token}")
    for fragment in ("min-width: 0;", "max-width: 100%;", "animation-duration: 0.01ms;", "transition-duration: 0.01ms;"):
        if fragment not in style: raise ValueError(f"缺少关键声明：{fragment}")
    structures = len(component_problems(component + "\n" + "".join(TOKENS))) + len(rules) + len(TOKENS) + 5
    behaviors = 0
    for source in (
        component.replace("slash-command-surface", "slash-command-outside", 1),
        component.replace("role=\"option\"", "role=\"button\"", 1),
        component.replace("tabIndex={-1}", "tabIndex={0}", 1),
        component + "\nwindow.boss.request('x');",
    ):
        if not component_problems(source): raise ValueError("组件变异未拒绝")
        behaviors += 1
    for source in (
        style + "\n.slash-command-surface .outside { color: var(--cpui-foreground); }",
        style.replace("background: var(--cpui-surface);", "background: #fff;", 1),
        style.replace("var(--cpui-surface)", "var(--legacy-surface)", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style.replace(MEDIA, "@media (max-width: 700px)", 1),
    ):
        if not style_problems(source): raise ValueError("样式变异未拒绝")
        behaviors += 1
    docs = read(DOCS)
    if SCRIPT not in read(MANIFEST) or f"`{SCRIPT}`" not in docs:
        raise ValueError("guard 未接入 manifest 或技术文档")
    require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
    return structures, behaviors

if __name__ == "__main__":
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"SlashCommandList visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
    print(f"SlashCommandList visual: {structure} structural checks, {behavior} behavior checks passed")
