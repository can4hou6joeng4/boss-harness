#!/usr/bin/env python3
"""核对会话区只读子表面的 CPUI scoped 视觉切片与既有交互契约。"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-sub-surface.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SURFACE = ".thread-sub-surface"
MEDIA_699 = "@media (max-width: 699px)"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
BASE_SELECTORS = frozenset({
    f"{SURFACE} .thread-header-bar", f"{SURFACE} .thread-header-title",
    f"{SURFACE} .mode-segmented-control", f"{SURFACE} .mode-segment-btn",
    f"{SURFACE} .mode-segment-btn:hover", f"{SURFACE} .mode-segment-btn:disabled",
    f"{SURFACE} .mode-segment-btn:disabled:hover", f"{SURFACE} .mode-segment-btn.active",
    f"{SURFACE} .mode-segment-btn:focus-visible", f"{SURFACE} .continuation-surface",
    f"{SURFACE} .continuation-surface p", f"{SURFACE} .turn-continuation-heading",
    f"{SURFACE} .turn-continuation-heading strong", f"{SURFACE} .turn-continuation-heading span",
    f"{SURFACE} .turn-continuation-boundary", f"{SURFACE} .turn-continuation-warning",
    f"{SURFACE} .turn-continuation-error", f"{SURFACE} .turn-continuation-action",
    f"{SURFACE} .turn-continuation-action:disabled", f"{SURFACE} .find-surface",
    f"{SURFACE} .find-surface input", f"{SURFACE} .find-surface input:focus-visible",
    f"{SURFACE} .thread-find-count", f"{SURFACE} .thread-find-details",
    f"{SURFACE} .thread-find-details input", f"{SURFACE} .find-surface button",
    f"{SURFACE} .find-surface button:hover:not(:disabled)", f"{SURFACE} .find-surface button:disabled",
    f"{SURFACE} .find-surface button:focus-visible", f"{SURFACE} .thread-find-close",
})
MEDIA_SELECTORS = {
    MEDIA_699: frozenset({f"{SURFACE} .thread-header-bar", f"{SURFACE} .find-surface"}),
    MEDIA_640: frozenset({f"{SURFACE} .thread-header-bar", f"{SURFACE} .thread-header-title", f"{SURFACE} .mode-segmented-control", f"{SURFACE} .find-surface", f"{SURFACE} .find-surface input", f"{SURFACE} .thread-find-details"}),
    REDUCED: frozenset({f"{SURFACE} .mode-segment-btn"}),
}
ALLOWED = {None: BASE_SELECTORS, **MEDIA_SELECTORS}
ALLOWED_VARS = frozenset({"--statsbar-height", "--radius-xs", "--radius-sm"})
TOKENS = ("--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-danger", "--cpui-warning", "--cpui-ring", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-5", "--cpui-control-height-sm", "--cpui-control-height-md", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast")
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
ZERO_TIME = re.compile(r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I)
NAMED_COLORS = frozenset("""aliceblue antiquewhite aqua aquamarine azure beige bisque black blue brown coral crimson cyan gold gray green indigo ivory khaki lavender lime magenta maroon navy olive orange orchid pink plum purple red salmon silver tan teal tomato turquoise violet white yellow rebeccapurple""".split())

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)

def matching_brace(text: str, opening: int) -> int:
    depth = 1; quote = None; escaped = False
    for index in range(opening + 1, len(text)):
        char = text[index]
        if quote:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == quote: quote = None
            continue
        if char in ("'", '"'): quote = char; continue
        if char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def normalize_media(text: str) -> str:
    text = " ".join(text.split())
    text = re.sub(r"\(\s*", "(", text)
    text = re.sub(r"\s*\)", ")", text)
    return re.sub(r"\s*:\s*", ": ", text)

def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    rules: list[tuple[str | None, str, str]] = []
    seen_media: set[str] = set(); seen_selectors: set[tuple[str | None, str]] = set()
    def walk(start: int, end: int, context: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (css[cursor].isspace() or css[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = css.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(css, opening)
            if closing < 0 or closing > end: raise ValueError("CSS 花括号不完整")
            prelude = css[cursor:opening].strip(); body = css[opening + 1:closing]
            if prelude.startswith("@"):
                media = normalize_media(prelude)
                if context is not None or media not in ALLOWED or media in seen_media: raise ValueError("不允许或重复的媒体区块：" + prelude)
                seen_media.add(media); walk(opening + 1, closing, media)
            else:
                if "{" in body or "}" in body: raise ValueError("禁止嵌套 CSS 规则")
                if "," in prelude: raise ValueError("禁止逗号 selector")
                selector = " ".join(prelude.split())
                allowed = ALLOWED.get(context, frozenset())
                if selector not in allowed or "*" in selector or "::" in selector: raise ValueError("越界或未登记 selector：" + selector)
                key = (context, selector)
                if key in seen_selectors: raise ValueError("重复 selector：" + selector)
                seen_selectors.add(key); rules.append((context, selector, body))
            cursor = closing + 1
    walk(0, len(css), None)
    return rules

def style_errors(style: str) -> list[str]:
    css = strip_comments(style); errors: list[str] = []
    if re.search(r"@import|@font-face|\burl\s*\(|!important|(?:^|[;{}\s])content\s*:|\battr\s*\(", css, re.I) or "\\" in css: errors.append("危险 CSS 属性或外部资源")
    try: rules = parse_rules(css)
    except ValueError as error: return [str(error)]
    motions: dict[tuple[str, str], int] = {}; overrides: dict[tuple[str, str], int] = {}
    for ordinal, (context, selector, body) in enumerate(rules):
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            prop, value = (part.strip() for part in declaration.split(":", 1)); prop = prop.lower()
            if prop.startswith("--") and not prop.startswith("--cpui-") and prop not in ALLOWED_VARS: errors.append("未登记自定义属性 " + prop)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS: errors.append("未登记变量 " + variable)
            if COLOR.search(value) or {word.lower() for word in re.findall(r"[A-Za-z]+", value)} & NAMED_COLORS: errors.append("硬编码颜色")
            if context == REDUCED:
                if prop not in ("transition-duration", "animation-duration") or value != "0.01ms": errors.append("reduced-motion 只允许精确 0.01ms")
                else: overrides[(selector, prop.split("-", 1)[0])] = ordinal
            elif prop.startswith("transition") or prop.startswith("animation"):
                if context in (MEDIA_699, MEDIA_640) or ZERO_TIME.search(value) or re.search(r"\bnone\b", value): errors.append("非法基础动效")
                motions[(selector, prop.split("-", 1)[0])] = ordinal
    for key, ordinal in motions.items():
        if key not in overrides: errors.append("基础动效缺少 reduced 覆盖：" + key[0])
        elif overrides[key] <= ordinal: errors.append("reduced 覆盖顺序错误：" + key[0])
    for key in overrides:
        if key not in motions: errors.append("reduced 覆盖无基础动效：" + key[0])
    present = defaultdict(set)
    for context, selector, _ in rules: present[context].add(selector)
    for context, allowed in ALLOWED.items():
        if present[context] != allowed: errors.append("selector 集合漂移：" + str(context))
    for token in TOKENS:
        if token not in css: errors.append("缺少 CPUI token " + token)
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", css): errors.append("存在旧变量")
    return errors

def component_ok(component: str) -> bool:
    required = ('import "../styles/thread-sub-surface.css";', 'className="thread-workspace thread-sub-surface thread-canvas-surface"', '<section className="turn-continuation-notice continuation-surface"', '<div className="thread-find-bar find-surface"', 'className={`mode-segment-btn')
    return all(fragment in component for fragment in required)

def main() -> int:
    try:
        component = COMPONENT.read_text(encoding="utf-8"); style = STYLE.read_text(encoding="utf-8")
        app_css = APP_CSS.read_text(encoding="utf-8"); replica = REPLICA.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8"); manifest = MANIFEST.read_text(encoding="utf-8")
        structures = expect(all(fragment in component for fragment in ('import "../styles/thread-sub-surface.css";', 'className="thread-workspace thread-sub-surface thread-canvas-surface"', '<section className="turn-continuation-notice continuation-surface"', '<div className="thread-find-bar find-surface"', 'className={`mode-segment-btn')), "组件契约或实际模板字符串缺失")
        errors = style_errors(style)
        structures += expect(not errors, "CSS 视觉边界失败：" + "；".join(errors))
        structures += expect(not re.search(r"\\b(?:thread-header-bar|turn-continuation-notice|thread-find-bar)\\b", app_css), "app.css 残留旧规则")
        structures += expect(not re.search(r"\\b(?:thread-header-bar|turn-continuation-notice|thread-find-bar)\\b", replica), "replica.css 残留旧规则")
        structures += expect("check_thread_sub_visual.py" in docs and "check_thread_sub_visual.py" in manifest, "文档或 manifest 未接线")
        behavior = 0
        for label, fragments in (("Esc 关闭查找", ('if (event.key === "Escape") { event.preventDefault(); closeFind(); }',)), ("Enter 查找步进", ('if (event.key === "Enter") { event.preventDefault(); stepFind(event.shiftKey ? -1 : 1); }',)), ("IME 保护", ('event.nativeEvent.isComposing || event.keyCode === 229',)), ("续接播报", ('<p role="status">正在核对持久检查点…</p>',)), ("续接错误告警", ('className="turn-continuation-error" role="alert"',)), ("续接焦点回执", ('data-continuation-action="continue"', 'continuationFocus.current = "wait"')), ("查找计数播报", ('className="thread-find-count" role="status"',))):
            behavior += expect(all(fragment in component for fragment in fragments), label)
        expected_data = ["data-approval-approve", "data-continuation-action", "data-focus-miss", "data-focus-miss-dismiss", "data-message-edit-confirm", "data-restart-turn"]
        behavior += expect(sorted(set(re.findall(r"data-[a-z-]+", component))) == expected_data, "数据属性集合漂移")
        behavior += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(|ipcRenderer|window\.boss", component), "组件包含危险 runtime")
        behavior += expect(not re.search(r"messages-container|messages-inner|position\s*:|z-index\s*:", style), "改写消息滚动容器")
        css_mutations = ((style + "\\nbody { color: var(--cpui-muted); }", "body selector"), (style.replace("transition-duration: 0.01ms", "transition-duration: 0s"), "reduced motion"), (style.replace("var(--cpui-foreground)", "var(--legacy-surface)", 1), "legacy variable"))
        for mutated, label in css_mutations: behavior += expect(bool(style_errors(mutated)), label + " 未被拒绝")
        render_mutations = ((component + '\\nfetch("x")', "fetch mutation"), (component.replace("thread-sub-surface", "thread-sub-surface-evil", 1), "surface marker mutation"), (component.replace("continuation-surface", "continuation-surface-evil", 1), "continuation marker mutation"))
        for mutated, label in render_mutations:
            valid = component_ok(mutated) and not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(|ipcRenderer|window\.boss", mutated)
            behavior += expect(not valid, label + " 未被拒绝")
        print(f"ThreadSub visual: {structures} structural checks, {behavior} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"ThreadSub visual 检查失败：{error}", file=sys.stderr); return 1

if __name__ == "__main__": raise SystemExit(main())

