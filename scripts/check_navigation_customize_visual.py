#!/usr/bin/env python3
"""核对导航自定与工作区帮助弹窗的 CPUI scoped 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-customize.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/navigation-menus.css"
MEDIA = {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}
PREFIXES = (
    ".navigation-customize-surface",
    ".workspace-help-surface",
    ".surface-dialog.navigation-customize-dialog.navigation-customize-surface",
    ".surface-dialog.workspace-help-dialog.workspace-help-surface",
)
FORBIDDEN = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "动效禁用 transition/animation"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:[^;{}]*?(?<![\w.-])0+(?:\.0+)?\s*(?:s|ms)\b", re.I), "动效使用零时长"),
)
COLOR = re.compile(r"(?:#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(|\b(?:white|black|red|blue|green|yellow|purple|orange)\b)", re.I)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def clean(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(text: str) -> list[str]:
    result: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            result.append(text[start:index].strip())
            start = index + 1
    result.append(text[start:].strip())
    return result


def matching(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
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


def rules(css: str) -> list[tuple[str, str]]:
    text = clean(css)
    found: list[tuple[str, str]] = []

    def walk(start: int, end: int, nested_media: bool = False) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            closing = matching(text, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = text[cursor:opening].strip()
            body = text[opening + 1:closing]
            if prelude.startswith("@"):
                if prelude not in MEDIA or nested_media:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, True)
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not any(item.startswith(prefix) for prefix in PREFIXES) for item in selectors):
                    raise ValueError(f"发现弹窗外的未作用域选择器：{prelude}")
                if any(re.search(r"\s+(?:html|body|:root)\b", item) for item in selectors):
                    raise ValueError(f"发现弹窗外的未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                found.append((prelude, body))
            cursor = closing + 1

    walk(0, len(text))
    return found


def style_problems(css: str) -> list[str]:
    text = clean(css)
    problems = [message for pattern, message in FORBIDDEN if pattern.search(text)]
    try:
        parsed = rules(text)
    except ValueError as error:
        return problems + [str(error)]
    for selector, body in parsed:
        if COLOR.search(body):
            problems.append(f"{selector} 使用了硬编码颜色")
    return problems


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        legacy = clean(read(LEGACY))
        parsed = rules(style)
        structural = sum(expect(condition, message) for condition, message in (
            ('../styles/navigation-customize.css' in component, "缺少导航弹窗样式导入"),
            ('navigation-customize-surface' in component and 'workspace-help-surface' in component, "缺少两个弹窗 surface marker"),
            (len(parsed) >= 16, "导航弹窗作用域规则不足"),
            (all(token in style for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-accent", "--cpui-focus-ring-color", "--cpui-space-5")), "未使用完整 CPUI 令牌"),
            ('@media (max-width: 640px)' in style, "缺少窄窗规则"),
            ('@media (prefers-reduced-motion: reduce)' in style and 'transition-duration: 0.01ms' in style, "缺少 reduced-motion 规则"),
            (not any(name in legacy for name in ("navigation-customize-", "navigation-visibility-toggle", "navigation-drag-handle", "navigation-reorder-", "workspace-help-", "navigation-storage-warning")), "旧菜单样式仍残留导航弹窗规则"),
            (not style_problems(style), "样式包含禁止的资源、颜色、动效或作用域问题"),
        ))
        behavior = sum(expect(condition, message) for condition, message in (
            ('role="switch"' in component and 'aria-checked={layout.pinned.includes(item.id)}' in component, "可见性开关语义缺失"),
            ('draggable' in component and 'aria-pressed={grabbed === item.id}' in component and 'aria-describedby={reorderHintId}' in component, "拖拽柄语义缺失"),
            ('role="status"' in component and 'aria-live="polite"' in component and 'aria-atomic="true"' in component, "排序状态播报缺失"),
            ('event.key === " "' in component and 'event.key === "Enter"' in component and 'ArrowUp' in component and 'ArrowDown' in component and 'event.key === "Escape"' in component, "键盘排序契约缺失"),
            ('setHelp(false); props.onOpenShortcuts()' in component, "帮助快捷键回调缺失"),
            ('onClose={closeCustomize}' in component and 'onClose={() => setHelp(false)}' in component, "弹窗关闭回调缺失"),
            (not any(token in component for token in ('dangerouslySetInnerHTML', 'innerHTML', 'outerHTML')), "新增危险 DOM"),
            (not any(token in style for token in ('var(--text-', 'var(--border-', 'var(--btn-', 'var(--accent-')), "仍使用旧主题令牌"),
        ))
        for mutation, message in (
            ('.navigation-customize-surface body { color: var(--cpui-muted); }', "scope mutation"),
            ('.navigation-customize-surface { color: #000; }', "color mutation"),
            ('.navigation-customize-surface { transition: opacity 0s; }', "motion mutation"),
        ):
            try:
                if message == "scope mutation":
                    rules(mutation)
                else:
                    style_problems(mutation)
            except ValueError:
                behavior += 1
                continue
            if message == "scope mutation" or not style_problems(mutation):
                raise ValueError(f"{message} 未被拒绝")
            behavior += 1
    except (OSError, ValueError) as error:
        print(f"Navigation customize visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Navigation customize visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
