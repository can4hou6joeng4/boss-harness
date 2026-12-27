#!/usr/bin/env python3
"""核对 ProjectSidebar 行补充、portal context menu 与反馈样式的 CPUI 迁移。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/sidebar-menu-cpui.css"
LEGACY = "apps/desktop/src/renderer/src/styles/sidebar-menus.css"
PROJECT_STYLE = "apps/desktop/src/renderer/src/styles/project-sidebar.css"
RECENT_STYLE = "apps/desktop/src/renderer/src/styles/recent-sessions.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_sidebar_menu_visual.py"
SCOPE = ".project-sidebar-surface"
PORTAL = ".ui-popover.ui-popover-portal.sidebar-context-menu"
MEDIA = {"@media (prefers-reduced-motion: reduce)"}
SELECTORS = frozenset((
    f"{SCOPE} .sidebar-project-row",
    f"{SCOPE} .sidebar-project-row .sidebar-folder",
    f"{SCOPE} .sidebar-project-row .sidebar-folder > span:nth-last-child(2)",
    f"{SCOPE} .project-overflow",
    f"{SCOPE} .sidebar-project-row:hover .project-overflow",
    f"{SCOPE} .sidebar-project-row:focus-within .project-overflow",
    f'{SCOPE} .project-overflow[aria-expanded="true"]',
    f"{SCOPE} .sidebar-section-actions",
    f"{SCOPE} .sidebar-section-heading:focus-within .titlebar-btn",
    f'{SCOPE} .sidebar-section-heading .titlebar-btn[aria-expanded="true"]',
    f"{SCOPE} .sidebar-session > .session-overflow",
    f"{SCOPE} .sidebar-feedback",
    PORTAL,
    f"{PORTAL} > .menu-back",
    f"{PORTAL} .menu-label",
    f"{PORTAL} > button > span:not(.menu-shortcut)",
))
TOKENS = ("--cpui-muted", "--cpui-focus-ring-color")
LEGACY_SELECTORS = (".sidebar-project-row", ".project-overflow", ".sidebar-section-actions", ".sidebar-session > .session-overflow", ".ui-popover.sidebar-context-menu", ".sidebar-recent-section .sidebar-recents", ".sidebar-feedback")
FORBIDDEN = re.compile(r"!\s*important\b|@import\b|@font-face\b|\burl\s*\(|(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:s|ms)\b", re.I)
LEGACY_VARS = re.compile(r"var\(--(?:text|accent|border|panel|btn)-", re.I)

def read(relative: str) -> str:
    path = ROOT / relative
    return path.read_text(encoding="utf-8") if path.exists() else ""

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching(text: str, opening: int, end: int) -> int:
    depth = 1; quote = ""; escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped: escaped = False
        elif char == "\\": escaped = True
        elif quote:
            if char == quote: quote = ""
        elif char in "'\"": quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse(css: str) -> list[tuple[str | None, str, str]]:
    source = strip_comments(css); result: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = source.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 未闭合")
            closing = matching(source, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不匹配")
            prelude = source[cursor:opening].strip(); body = source[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if media is not None or normalized not in MEDIA: raise ValueError("不允许的 at-rule")
                walk(opening + 1, closing, normalized)
            else:
                if "{" in body or "}" in body or "," in prelude: raise ValueError("禁止分组或嵌套 CSS")
                if prelude not in SELECTORS: raise ValueError(f"未允许 selector：{prelude}")
                result.append((media, prelude, body.strip()))
            cursor = closing + 1
    walk(0, len(source), None); return result

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def migration_problems(sidebar: str, style: str, legacy: str, project: str, recent: str) -> list[str]:
    problems: list[str] = []
    if (ROOT / LEGACY).exists(): problems.append("旧 sidebar-menus.css 文件仍存在")
    if 'import "../styles/sidebar-menu-cpui.css";' not in sidebar: problems.append("组件未导入新 scoped 样式")
    if 'import "../styles/sidebar-menus.css";' in sidebar: problems.append("组件仍导入旧 sidebar-menus.css")
    if any(selector in legacy for selector in LEGACY_SELECTORS): problems.append("旧 sidebar-menus.css 仍有残留 selector")
    if ".sidebar-project-row .sidebar-folder" in project and "flex: 1" not in project: problems.append("项目文件夹 flex 声明缺失")
    parsed = parse(style)
    declarations = {(selector, declaration.strip()) for _, selector, body in parsed for declaration in body.split(";") if (":" in declaration) for declaration in (declaration,)}
    required = (
        (f"{SCOPE} .sidebar-project-row", "display: flex"),
        (f"{SCOPE} .sidebar-project-row .sidebar-folder", "flex: 1"),
        (f"{SCOPE} .sidebar-project-row .sidebar-folder", "min-width: 0"),
        (f"{SCOPE} .project-overflow", "opacity: 0"),
        (f"{SCOPE} .sidebar-section-actions", "display: flex"),
        (f"{SCOPE} .sidebar-feedback", "position: absolute"),
        (PORTAL, "min-width: 226px"),
        (PORTAL, "max-width: min(300px, calc(100vw - 20px))"),
        (f"{PORTAL} > .menu-back", "color: var(--cpui-muted)"),
        (f"{PORTAL} > .menu-back", "font-weight: 500"),
    )
    for selector, declaration in required:
        if not any(current == selector and declaration in body for _, current, body in parsed): problems.append(f"迁移声明缺失：{selector} / {declaration}")
    if any(current.startswith(".ui-popover.sidebar-context-menu") for _, current, _ in parsed): problems.append("portal selector 未带 ui-popover-portal")
    if LEGACY_VARS.search(style) or FORBIDDEN.search(style): problems.append("scoped 样式包含旧变量或禁止能力")
    return problems

def main() -> int:
    try:
        sidebar, style, legacy, project, recent, docs = (read(path) for path in (SIDEBAR, STYLE, LEGACY, PROJECT_STYLE, RECENT_STYLE, DOCS))
        errors = migration_problems(sidebar, style, legacy, project, recent)
        if errors: raise ValueError("侧栏菜单迁移失败：" + "；".join(errors))
        parsed = parse(style)
        structures = 0
        structures += expect('className="sidebar-context-menu"' in sidebar and 'aria-haspopup="menu"' in sidebar, "context menu/ARIA 契约缺失")
        structures += expect("markSessionFocus" in sidebar and "markArchiveFocus" in sidebar and 'role="status"' in sidebar, "焦点或反馈契约缺失")
        structures += expect(all(token in (style + project) for token in TOKENS), "CPUI token 缺失")
        structures += len(parsed) + 2
        behavior = 0
        behavior += expect("toggle(key)" in sidebar and "rightClick" in sidebar and "navigator.clipboard" in sidebar, "侧栏 menu runtime 契约缺失")
        behavior += expect(not LEGACY_VARS.search(style) and not FORBIDDEN.search(style), "样式包含旧变量或禁止能力")
        behavior += expect(f"{PORTAL} > .menu-back" in style, "portal menu-back 返回键作用域缺失")
        for mutation, label in ((
            style + "\nbody { color: var(--cpui-muted); }",
            "body",
        ), (
            style.replace(PORTAL, ".project-sidebar-surface .sidebar-context-menu", 1),
            "非 portal selector",
        ), (
            style.replace("display: flex;", "", 1),
            "缺失布局声明",
        ), (
            style.replace(PORTAL + " {", PORTAL + " {\n  color: var(--text-main);", 1),
            "旧返回键主题 token",
        ), (
            style + "\n.project-sidebar-surface-evil { color: var(--cpui-muted); }",
            "前缀绕过",
        ), (
            style + "\n.ui-popover.sidebar-context-menu { min-width: 226px; }",
            "旧 portal selector",
        )):
            try: parse(mutation)
            except ValueError: behavior += 1
            else:
                if migration_problems(sidebar, mutation, legacy, project, recent):
                    behavior += 1
                else:
                    raise ValueError(f"侧栏菜单 mutation 未拒绝：{label}")
        require_documented_counts(docs, DOCS, SCRIPT, structures, behavior)
    except (OSError, ValueError) as error:
        print(f"Sidebar menu visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"Sidebar menu visual: {structures} structural checks, {behavior} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
