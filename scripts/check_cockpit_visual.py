#!/usr/bin/env python3
"""核对运行状态弹窗的 CPUI scoped 视觉边界与既有只读交互契约。"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

SCRIPT = "check_cockpit_visual.py"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/cockpit.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCOPE = ".cockpit-surface"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"

BASE_SELECTORS = frozenset((
    SCOPE, SCOPE + " .cockpit-toolbar", SCOPE + " .cockpit-tabs-row",
    SCOPE + " .cockpit-tab-btn", SCOPE + " .cockpit-tab-btn.active",
    SCOPE + " .cockpit-tab-btn:focus-visible", SCOPE + " .cockpit-refresh",
    SCOPE + " .cockpit-refresh:hover:not(:disabled)", SCOPE + " .cockpit-refresh:disabled",
    SCOPE + " .cockpit-refresh:focus-visible", SCOPE + " .cockpit-body",
    SCOPE + " .cockpit-notice", SCOPE + " .cockpit-panel:focus-visible",
    SCOPE + " .cockpit-grid", SCOPE + " .cockpit-card", SCOPE + " .cockpit-card h3",
    SCOPE + " .cockpit-subheading", SCOPE + " .cockpit-facts",
    SCOPE + " .cockpit-fact", SCOPE + " .cockpit-fact-label",
    SCOPE + " .cockpit-fact-value", SCOPE + " .cockpit-stack",
    SCOPE + " .cockpit-list", SCOPE + " .cockpit-row",
    SCOPE + " .cockpit-row:hover", SCOPE + " .cockpit-row-attention",
    SCOPE + " .cockpit-row-main", SCOPE + " .cockpit-row-title",
    SCOPE + " .cockpit-row-sub", SCOPE + " .cockpit-row-alert-text",
    SCOPE + " .cockpit-row-actions", SCOPE + " .cockpit-badges",
    SCOPE + " .cockpit-badge", SCOPE + " .cockpit-badge-warn",
    SCOPE + " .cockpit-empty", SCOPE + " .cockpit-error",
))
ALLOWED = {
    None: BASE_SELECTORS,
    MEDIA_640: frozenset((SCOPE + " .cockpit-grid", SCOPE + " .cockpit-badges", SCOPE + " .cockpit-body")),
    REDUCED: frozenset((SCOPE + " .cockpit-tab-btn", SCOPE + " .cockpit-refresh", SCOPE + " .cockpit-row")),
}
ALLOWED_VARS = frozenset(("--radius-sm", "--radius-md", "--radius-full"))
TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted",
    "--cpui-border", "--cpui-danger", "--cpui-warning", "--cpui-ring",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4",
    "--cpui-space-5", "--cpui-control-height-sm", "--cpui-control-height-md",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
ZERO_TIME = re.compile(r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I)
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blue brown coral crimson cyan gold gray green indigo ivory khaki lavender lime magenta maroon navy olive orange orchid pink plum purple red salmon silver tan teal tomato turquoise violet white yellow rebeccapurple".split())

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
        elif char in ("'", '"'):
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
    rules: list[tuple[str | None, str, str]] = []
    seen: set[tuple[str | None, str]] = set()

    def walk(start: int, end: int, context: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                media = " ".join(prelude.split())
                if context is not None or media not in ALLOWED:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, media)
            else:
                if "," in prelude or "*" in prelude or "::" in prelude:
                    raise ValueError("禁止逗号、通配或伪元素 selector")
                selector = " ".join(prelude.split())
                if selector not in ALLOWED.get(context, frozenset()):
                    raise ValueError("越界或未登记 selector：" + selector)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                key = (context, selector)
                if key in seen:
                    raise ValueError("重复 selector：" + selector)
                seen.add(key)
                rules.append((context, selector, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return rules

def style_errors(style: str) -> list[str]:
    css = strip_comments(style)
    errors: list[str] = []
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return [str(error)]
    if re.search(r"@import|@font-face|\burl\s*\(|!important|(?:^|[;{}\s])content\s*:", css, re.I):
        errors.append("禁止外部资源、important 或动态 content")
    motions: dict[tuple[str, str], int] = {}
    reduced: dict[tuple[str, str], int] = {}
    for ordinal, (context, selector, body) in enumerate(rules):
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = (part.strip() for part in declaration.split(":", 1))
            prop = prop.lower()
            if prop.startswith("--") and not prop.startswith("--cpui-") and prop not in ALLOWED_VARS:
                errors.append("未登记自定义属性 " + prop)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    errors.append("未登记变量 " + variable)
            if COLOR.search(value) or {word.lower() for word in re.findall(r"[A-Za-z]+", value)} & NAMED_COLORS:
                errors.append("硬编码颜色")
            if context == REDUCED:
                if prop != "transition-duration" or value != "0.01ms":
                    errors.append("reduced-motion 必须只使用 transition-duration: 0.01ms")
                else:
                    reduced[(selector, "transition")] = ordinal
            elif prop.startswith("transition") or prop.startswith("animation"):
                if ZERO_TIME.search(value) or re.search(r"\bnone\b", value):
                    errors.append("基础动效禁止零时长或 none")
                motions[(selector, "transition")] = ordinal
    for key, ordinal in motions.items():
        if key not in reduced:
            errors.append("基础动效缺少 reduced-motion 覆盖：" + key[0])
        elif reduced[key] <= ordinal:
            errors.append("reduced-motion 覆盖顺序错误：" + key[0])
    if set(motions) != set(reduced):
        errors.append("reduced-motion 覆盖集合漂移")
    if any(token not in css for token in TOKENS):
        errors.append("CPUI token 不完整")
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", css):
        errors.append("存在旧变量")
    return errors

def main() -> int:
    try:
        component = COMPONENT.read_text(encoding="utf-8")
        style = STYLE.read_text(encoding="utf-8")
        app_css = APP_CSS.read_text(encoding="utf-8")
        replica = REPLICA.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8")
        manifest = MANIFEST.read_text(encoding="utf-8")
        structures = 0
        for fragment in (
            'import "../styles/cockpit.css";',
            'className="cockpit-dialog cockpit-surface"',
            '<div className="cockpit-toolbar" ref={toolbarRef}>',
            'role="tablist" aria-label="运行状态分区"',
            'role="tabpanel" id={cockpitTabPanelId(activeTab)}',
            'data-cockpit-refresh disabled={!harnessUp || loading}',
            'data-cockpit-task-check disabled={checking}',
        ):
            structures += expect(fragment in component, "组件契约缺失：" + fragment)
        structures += expect(not style_errors(style), "CSS 视觉边界失败：" + "；".join(style_errors(style)))
        structures += expect(not re.search(r"\.(?:cockpit-(?:modal|dialog|toolbar|tabs-row|tab-btn|body|panel|refresh|grid|card|subheading|facts|fact|stack|list|row|badge|empty|error|notice))\b", app_css), "app.css 残留 Cockpit 规则")
        structures += expect(not re.search(r"\.(?:cockpit-(?:dialog|body|notice))\b", replica), "replica.css 残留 Cockpit 规则")
        structures += expect(SCRIPT in docs and SCRIPT in manifest, "文档或 manifest 未接线")
        behavior = 0
        for label, condition in (
            ("保留 tabs 键盘", "onTabKeyDown" in component and "cockpitTabIndexForKey" in component),
            ("保留 tabs 焦点", "tabRefs.current[targetIndex]?.focus()" in component),
            ("保留刷新焦点", "refreshFocus.current = \"wait\"" in component and "shouldFocusCockpitRefresh" in component),
            ("保留 task 核对焦点", "checkFocus.current = \"wait\"" in component and "shouldFocusTaskCheck" in component),
            ("保留只读接口", all(name in component for name in ("readConfig()", "readRuntimeResources()", "listPendingApprovals(APPROVAL_LIMIT)", "listTools()", "configuredModels()", "readTaskStatus(params)"))),
            ("保留加载播报", 'role="status">正在读取内核状态…' in component),
            ("保留 stale epoch", "if (run !== epoch.current) return;" in component),
            ("保留 debounce 清理", "REFRESH_DEBOUNCE_MS" in component and "clearTimeout(timer)" in component),
            ("数据属性稳定", sorted(set(re.findall(r"data-[a-z-]+", component))) == ["data-cockpit-refresh", "data-cockpit-task-check"]),
            ("无危险 DOM", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(", component)),
            ("无 CSS runtime", not re.search(r"@import|url\s*\(|!important|position\s*:|z-index\s*:", style)),
        ):
            behavior += expect(condition, label)
        mutated = style.replace("transition-duration: 0.01ms", "transition-duration: 0s", 1)
        behavior += expect(bool(style_errors(mutated)), "reduced motion mutation 未被拒绝")
        mutated = style.replace("var(--cpui-foreground)", "var(--legacy-surface)", 1)
        behavior += expect(bool(style_errors(mutated)), "旧变量 mutation 未被拒绝")
        mutated = style.replace(SCOPE + " {", SCOPE + ", body {", 1)
        behavior += expect(bool(style_errors(mutated)), "越界 selector mutation 未被拒绝")
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behavior)
        print(f"Cockpit visual: {structures} structural checks, {behavior} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"Cockpit visual 检查失败：{error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
