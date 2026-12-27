#!/usr/bin/env python3
"""核对 ProjectSidebar session-overflow 的 CPUI scoped 视觉迁移。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/session-overflow-cpui.css"
LEGACY = (
    ROOT / "apps/desktop/src/renderer/src/styles/replica.css",
    ROOT / "apps/desktop/src/renderer/src/styles/recent-sessions.css",
)
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_session_overflow_visual.py"
SCOPE = ".project-sidebar-surface"
ALLOWED_MEDIA = {"@media (prefers-reduced-motion: reduce)"}
ALLOWED = {
    f"{SCOPE} .sidebar-session > .session-overflow",
    f"{SCOPE} .sidebar-session:hover > .session-overflow",
    f"{SCOPE} .sidebar-session > .session-overflow:focus-visible",
    f'{SCOPE} .sidebar-session > .session-overflow[aria-expanded="true"]',
    f"{SCOPE} .sidebar-session > .session-overflow:hover",
}
FORBIDDEN = re.compile(
    r"!\s*important\b|@(?:import|font-face)\b|\burl\s*\(|"
    r"(?:transition|animation)(?:-[a-z-]+)?\s*:[^;{}]*(?:\bnone\b|\b0(?:\.0+)?(?:s|ms)\b)",
    re.I,
)
LEGACY_VAR = re.compile(r"var\(--(?:text|accent|border|panel|btn)-", re.I)
RUNTIME = re.compile(
    r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|fetch\s*\(|ipcRenderer|localStorage|sessionStorage|"
    r"setTimeout\s*\(|setInterval\s*\(|eval\s*\(|new\s+Function|navigator\.clipboard)",
    re.I,
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def matching(text: str, opening: int, end: int) -> int:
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


def parse(css: str) -> list[tuple[str, str, str | None]]:
    source = strip_comments(css)
    if "\\" in source:
        raise ValueError("样式包含 CSS escape")
    result: list[tuple[str, str, str | None]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = source.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 未闭合")
            closing = matching(source, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = source[cursor:opening].strip()
            body = source[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "," in prelude or "{" in body or "}" in body or prelude not in ALLOWED:
                    raise ValueError(f"未允许 selector：{prelude}")
                result.append((prelude, body.strip(), media))
            cursor = closing + 1

    walk(0, len(source), None)
    return result


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def main() -> int:
    try:
        sidebar = read(SIDEBAR)
        style = read(STYLE)
        legacy = "\n".join(read(path) for path in LEGACY)
        parsed = parse(style)
        structural = sum(expect(condition, message) for condition, message in (
            ('import "../styles/session-overflow-cpui.css";' in sidebar, "组件未导入 session-overflow scoped 样式"),
            ('className="session-overflow titlebar-btn"' in sidebar, "session-overflow class 契约缺失"),
            ('aria-haspopup="menu"' in sidebar and "aria-expanded={context?.key === key}" in sidebar, "菜单 ARIA 契约缺失"),
            ("onClick={() => toggle(key)}" in sidebar and "open={context?.key === key}" in sidebar, "toggle / Popover 契约缺失"),
            (not re.search(r"(?:replica|recent-sessions)\.css", style), "样式错误引用旧文件"),
            (not re.search(r"session-overflow", legacy), "旧样式仍残留 session-overflow selector"),
            (len(parsed) == 8, "session-overflow selector 数量不符合预期"),
            (all(token in style for token in ("--cpui-muted", "--cpui-foreground", "--cpui-focus-ring-color", "--cpui-control-height-sm", "--cpui-space-1")), "CPUI token 缺失"),
            ("@media (prefers-reduced-motion: reduce)" in style and "transition-duration: 0.01ms" in style, "reduced-motion 契约缺失"),
            (not FORBIDDEN.search(style) and not LEGACY_VAR.search(style), "样式包含禁止能力或旧变量"),
        ))
        behavior = sum(expect(condition, message) for condition, message in (
            ("onClose={close}" in sidebar and 'label="聊天选项"' in sidebar, "Popover close / label 契约缺失"),
            ("aria-label={" + '"会话选项："' in sidebar and "rightClick" in sidebar, "会话按钮标签与右键契约缺失"),
            ("navigator.clipboard" in sidebar and "markSessionFocus" in sidebar and "markArchiveFocus" in sidebar, "菜单焦点与剪贴板契约缺失"),
            (not RUNTIME.search(sidebar[sidebar.find("className=\"session-overflow") - 500:sidebar.find("className=\"session-overflow") + 1000]), "session overflow section 引入危险 runtime"),
        ))
        for mutation, label in (
            (style.replace(SCOPE, SCOPE + "-evil", 1), "前缀绕过"),
            (style + "\n.sidebar-session .session-overflow { opacity: 0; }", "未作用域 selector"),
            (style + "\n.project-sidebar-surface .sidebar-session > .session-overflow { color: var(--text-main); }", "旧变量"),
            (style + "\n.project-sidebar-surface .sidebar-session > .session-overflow { transition: opacity 0s; }", "零时长动效"),
        ):
            try:
                if FORBIDDEN.search(mutation) or LEGACY_VAR.search(mutation):
                    raise ValueError("forbidden mutation")
                parse(mutation)
            except ValueError:
                behavior += 1
            else:
                raise ValueError(f"mutation 未拒绝：{label}")
        from doc_counts import require_documented_counts
        require_documented_counts(read(DOCS), str(DOCS), SCRIPT, structural, behavior)
    except (OSError, ValueError) as error:
        print(f"Session overflow visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Session overflow visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
