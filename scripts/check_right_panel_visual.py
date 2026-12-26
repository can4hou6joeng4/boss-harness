#!/usr/bin/env python3
"""核对 RightPanel 的 CPUI scoped 视觉边界与状态契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/RightPanel.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/right-panel.css"
SCOPE = ".summary-panel-surface"
ALLOWED_MEDIA = frozenset(("@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"))
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " .summary-panel-header",
    SCOPE + " .summary-panel-header > span",
    SCOPE + " .summary-diff-row",
    SCOPE + " .summary-diff-row:hover:not(:disabled)",
    SCOPE + " .summary-diff-row:focus-visible",
    SCOPE + " .summary-diff-row:disabled",
    SCOPE + " .summary-sources-heading",
    SCOPE + " .summary-source",
    SCOPE + " .summary-source:hover",
    SCOPE + " .summary-source:focus-visible",
    SCOPE + " .source-icon",
    SCOPE + " .summary-details",
    SCOPE + " .summary-show-all",
    SCOPE + " .summary-show-all:hover",
    SCOPE + " .summary-show-all:focus-visible",
    SCOPE + " .summary-preview-label",
))
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
RUNTIME_PATTERNS = (
    r"\bfetch\s*\(", r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke",
    r"\b(?:localStorage|sessionStorage)\b",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"\bpostMessage\s*\(",
    r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML",
    r"\b(?:querySelector|querySelectorAll|createElement)\s*\(",
    r"\b(?:WebSocket|EventSource)\s*\(", r"\b(?:eval|Function)\s*\(|\bimport\s*\(",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote = ""
    escaped = False
    for char in prelude:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
            if depth < 0:
                raise ValueError("CSS selector 括号不匹配")
        if char == "," and depth == 0 and not quote:
            selectors.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if depth or quote or escaped:
        raise ValueError("CSS selector 括号不匹配")
    selectors.append("".join(buffer).strip())
    return selectors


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


def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    parsed: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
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
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA or contexts:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("CSS 规则体包含嵌套区块")
                parsed.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return parsed


def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms")
    return errors


def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]


def assert_rejected(css: str, label: str, expected: str) -> None:
    errors = style_errors(css)
    if not any(expected in error for error in errors):
        raise ValueError(f"mutation 未触发目标诊断：{label}；诊断={errors}")


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) != 1:
        raise ValueError("mutation 基线不唯一：" + label)
    return source.replace(old, new, 1)


def main() -> int:
    try:
        component, style = read(COMPONENT), read(STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/right-panel.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="summary-panel summary-panel-surface"') == 1, "surface marker 必须唯一")
        structures += expect(len(parse_rules(style)) >= 18, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-space-6")), "CPUI token 不完整")
        structures += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        behaviors = 0
        contracts = (
            ('<aside className="summary-panel summary-panel-surface" aria-label="项目摘要">', "aside aria contract"),
            ("if (!isOpen) return null;", "closed panel early return"),
            ("syncSummaryPanelVisit(visit, isOpen)", "visit sync"),
            ("withSummaryPanelMenu(current, next)", "menu state"),
            ("withSummaryPanelExpanded(current, next)", "expanded state"),
            ("setExpanded(true); setMenu(false);", "expand all source action"),
            ("onReviewChanges", "review callback"),
            ("onOpenSettings", "settings callback"),
            ('aria-expanded={menu}', "menu expanded aria"),
            ('aria-expanded={expanded}', "source expanded aria"),
            ('summary ? <span><b className="diff-added">+{formatCount(summary.additions)}</b><b className="diff-deleted">−{formatCount(summary.deletions)}</b></span>', "diff summary projection"),
            ('preview ? "招聘工具 · 示例" : "本地招聘 Harness"', "preview source label"),
            ('tools.length ? tools.map(tool =>', "tool projection"),
            ('preview && <span className="summary-preview-label">示例会话</span>', "preview marker"),
        )
        for fragment, label in contracts:
            behaviors += expect(fragment in component, label + " 契约缺失")
        behaviors += expect(not runtime_errors(component), "RightPanel 存在新增危险 runtime 能力")
        mutations = (
            (replace_once(style, SCOPE + " {\n  border:", SCOPE + ", body {\n  border:", "comma selector"), "comma selector", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {\n  border:", SCOPE + "-evil {\n  border:", "evil prefix"), "evil prefix", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {\n  border:", SCOPE + " * {\n  border:", "wildcard selector"), "wildcard selector", "越界或未登记 selector"),
            (replace_once(style, "@media (max-width: 640px) {", "@media (min-width: 641px) {", "media boundary"), "media boundary", "不允许的 at-rule"),
            (replace_once(style, "transition: color var(--cpui-motion-fast)", "transition: none", "transition none"), "transition none", "无效动效时长"),
            (replace_once(style, ".summary-panel-surface .summary-panel-header {\n  color: var(--cpui-muted);", ".summary-panel-surface .summary-panel-header {\n  color: rebeccapurple;", "named color"), "named color", "硬编码命名颜色"),
            (replace_once(style, ".summary-panel-surface .summary-panel-header {\n  color: var(--cpui-muted);", ".summary-panel-surface .summary-panel-header {\n  color: rgb(0,0,0);", "rgb color"), "rgb color", "硬编码颜色"),
            (replace_once(style, ".summary-panel-surface .summary-panel-header {\n  color: var(--cpui-muted);", ".summary-panel-surface .summary-panel-header {\n  color: var(--cpui-muted) !IMPORTANT;", "important"), "important", "外部资源或 important"),
            (replace_once(style, "background: var(--cpui-surface);", "background: URL(https://example.test/a);", "url"), "url", "外部资源或 important"),
            (replace_once(style, SCOPE + " {\n  border:", SCOPE + " {\n  & body { color: red; }\n  border:", "nested css"), "nested css", "CSS 规则体包含嵌套区块"),
        )
        for mutation, label, expected in mutations:
            assert_rejected(mutation, label, expected)
            behaviors += 1
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(component + mutation)), "runtime mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print("RightPanel visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print(f"RightPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
