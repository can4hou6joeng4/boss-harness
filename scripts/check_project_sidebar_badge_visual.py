#!/usr/bin/env python3
"""核对 ProjectSidebar 待审批徽标的 CPUI 视觉作用域与行为契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/project-sidebar.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
SCOPE = ".project-sidebar-surface"
SELECTORS = (
    SCOPE + " .sidebar-header-actions .titlebar-btn.has-badge",
    SCOPE + " .sidebar-header-actions .notification-badge",
)
FORBIDDEN = (
    re.compile(r"!\s*important\b", re.I),
    re.compile(r"@import\b|\burl\s*\(", re.I),
    re.compile(r"(?:transition|animation)\s*:\s*none\b", re.I),
    re.compile(r"(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*?\b0(?:\.0+)?(?:s|ms)\b", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\s*\(|(?<![-\w])(?:red|blue|white|black|fuchsia)(?![-\w])", re.I),
)


def fail(message: str) -> None:
    raise ValueError(message)


def expect(condition: bool, message: str) -> int:
    if not condition:
        fail(message)
    return 1


def clean(value: str) -> str:
    return re.sub(r"/\*.*?\*/", "", value, flags=re.S)


def parse_rules(css: str) -> list[tuple[str, str]]:
    css = clean(css)
    result: list[tuple[str, str]] = []
    allowed_media = {"@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)"}

    def walk(start: int, end: int, nested: bool = False) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (css[cursor].isspace() or css[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = css.find("{", cursor, end)
            if opening < 0:
                fail("CSS 花括号不完整")
            prelude = css[cursor:opening].strip()
            depth = 1
            closing = opening + 1
            while closing < end and depth:
                if css[closing] == "{":
                    depth += 1
                elif css[closing] == "}":
                    depth -= 1
                closing += 1
            if depth:
                fail("CSS 花括号不完整")
            body = css[opening + 1:closing - 1]
            if prelude.startswith("@"):
                if prelude not in allowed_media or nested:
                    fail("徽标样式 at-rule 不在白名单")
                walk(opening + 1, closing - 1, True)
            else:
                if not prelude.startswith(SCOPE):
                    cursor = closing
                    continue
                if "{" in body or "}" in body:
                    fail("徽标样式不允许嵌套 CSS")
                result.append((prelude, body))
            cursor = closing

    walk(0, len(css))
    return result


def main() -> int:
    try:
        sidebar = SIDEBAR.read_text(encoding="utf-8")
        style = STYLE.read_text(encoding="utf-8")
        legacy = LEGACY.read_text(encoding="utf-8")
        css = clean(style)
        parsed = parse_rules(css)
        structures = 0
        structures += expect(sidebar.count("className={\"titlebar-btn\" + (props.pendingApprovals ? \" has-badge\" : \"\")}") == 1, "通知按钮徽标门禁缺失")
        structures += expect('aria-label={approvalTitle} title={approvalTitle}' in sidebar, "通知标题契约缺失")
        structures += expect('className="notification-badge" aria-hidden="true"' in sidebar, "徽标 ARIA 契约缺失")
        structures += expect('approvalBadgeText(props.pendingApprovals)' in sidebar, "徽标文本投影缺失")
        structures += expect(sidebar.count("notification-badge") == 1, "徽标 class 必须只有一处")
        badge_rules = [item for item in parsed if item[0] in SELECTORS]
        structures += expect(len(badge_rules) == 2, "徽标必须只有两条专属样式")
        structures += expect(all(selector in [item[0] for item in badge_rules] for selector in SELECTORS), "徽标 selector 缺失或越界")
        structures += expect(all(token in css for token in ("--cpui-danger", "--cpui-scrim", "--cpui-space-1", "--radius-full")), "徽标 CPUI 令牌缺失")
        behaviors = 0
        behaviors += expect(".notification-badge" not in legacy and ".titlebar-btn.has-badge" not in legacy, "replica.css 残留徽标旧规则")
        behaviors += expect(all(not pattern.search(css) for pattern in FORBIDDEN), "徽标样式包含禁止内容")
        behaviors += expect("position: relative" in css and "position: absolute" in css and "pointer-events: none" in css, "徽标定位或指针契约缺失")
        behaviors += expect("background: var(--cpui-danger)" in css and "color: var(--cpui-scrim)" in css, "徽标语义颜色令牌缺失")
        generated_text_pattern = r"(?m)(?:^|[;{}])\s*content\s*:\s*[^;{}]+"
        generated_text = re.search(generated_text_pattern, css, re.I)
        behaviors += expect(generated_text is None and "attr(" not in css, "徽标不得通过 CSS 生成文本")
        generated_text_mutation = css + '\n.project-sidebar-surface .notification-badge::before { content: "x"; }'
        behaviors += expect(re.search(generated_text_pattern, generated_text_mutation, re.I) is not None, "首声明生成文本变异未检出")
        print(f"Project sidebar badge visual: {structures} structural checks, {behaviors} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"Project sidebar badge visual 检查失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
