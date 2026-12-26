#!/usr/bin/env python3
"""核对资料库页面的 CPUI scoped 视觉边界。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/library-page.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.workspace-page[data-screen-label="资料库"]'
ALLOWED_SELECTORS = frozenset((
    SCOPE + " .page-heading h1",
    SCOPE + " .page-heading p",
    SCOPE + " .page-search",
    SCOPE + " .page-search:focus-within",
    SCOPE + " .page-empty",
    SCOPE + " .page-empty h2",
))
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(",
    r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == chr(92):
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '\"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    start = depth = 0
    quote = ""
    escaped = False
    for index, char in enumerate(prelude):
        if escaped:
            escaped = False
        elif char == chr(92):
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '\"'):
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            result.append(prelude[start:index].strip())
            start = index + 1
    result.append(prelude[start:].strip())
    if quote or depth != 0:
        raise ValueError("CSS selector 括号或引号不匹配")
    return [selector for selector in result if selector]

def selector_is_scoped(selector: str) -> bool:
    return selector in ALLOWED_SELECTORS

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                if cleaned[cursor:end].strip():
                    raise ValueError("CSS 声明块缺少花括号")
                return
            previous = cleaned.rfind("}", start, opening)
            prelude_start = max(start, previous + 1)
            prelude = cleaned[prelude_start:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip().lower()
                allowed_media = (
                    re.fullmatch(r"@media\s*\(\s*max-width\s*:\s*640px\s*\)", normalized),
                    re.fullmatch(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", normalized),
                )
                if not any(allowed_media):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                if "{" in body or "}" in body:
                    raise ValueError("CSS 普通规则中不允许嵌套块")
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"越界、宽泛或未登记 selector：{prelude}")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    if not parsed:
        errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b|#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I):
        errors.append("样式安全边界失败")
    has_reduced_motion = any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts)
    if not has_reduced_motion:
        errors.append("缺少 reduced-motion")
    has_near_zero = False
    for selector, body, contexts in parsed:
        in_reduced_motion = any("prefers-reduced-motion" in context for context in contexts)
        declarations = [part.strip() for part in body.split(";") if " :" in part or ":" in part]
        motion_declarations = []
        for declaration in declarations:
            property_name, value = declaration.split(":", 1)
            property_name = property_name.strip().lower()
            value = value.strip()
            if property_name in ("transition", "animation", "transition-duration", "animation-duration", "transition-delay", "animation-delay"):
                motion_declarations.append((property_name, value))
                if re.search(r"(?:^|\s)none(?:\s|$)", value, re.I):
                    errors.append("不允许 none 动效")
                if re.search(r"(?<![\w.])(?:0+(?:\.0+)?|\.0+)\s*(?:ms|s)\b|(?<![\w.])0(?![\w.])", value, re.I):
                    errors.append("不允许零时长动效")
                if in_reduced_motion and re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", declaration, re.I):
                    has_near_zero = True
            value_words = {word.lower() for word in re.findall(r"(?<![-\w])([A-Za-z]+)(?![-\w])", value)}
            if value_words & NAMED_COLORS:
                errors.append("存在命名颜色")
        if motion_declarations and not in_reduced_motion:
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in parsed
                if candidate_selector == selector
                and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", override, re.I) for override in overrides):
                errors.append("动效缺少 reduced-motion 近零时长覆盖")
    if not has_near_zero:
        errors.append("缺少 0.01ms 动效约束")
    return errors

def library_block(source: str) -> str:
    start = source.find('if (page === "library") {')
    end = source.find('\n  return <div className="workspace-page" data-screen-label="技能与工具">', start) if start >= 0 else -1
    if start < 0 or end < 0:
        raise ValueError("资料库页面 JSX 区块缺失")
    return source[start:end]

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def assert_rejected(css: str, label: str, expected: str) -> None:
    baseline = f"{SCOPE} .page-search {{ transition: border-color var(--cpui-motion-fast); }} @media (prefers-reduced-motion: reduce) {{ {SCOPE} .page-search {{ transition-duration: 0.01ms; }} }}"
    errors = style_errors(baseline + "\n" + css)
    if not any(expected in error for error in errors):
        raise ValueError(f"mutation 未命中目标诊断：{label}；诊断={errors}")

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        page_block = library_block(component)
        structures = 0
        structures += expect(component.count('import "../styles/library-page.css";') == 1, "页面样式导入必须唯一")
        for fragment in (SCOPE + " .page-heading h1 {", SCOPE + " .page-search {", SCOPE + " .page-search:focus-within {", SCOPE + " .page-empty {", SCOPE + " .page-empty h2 {"):
            structures += expect(fragment in style, "页面选择器缺失")
        structures += expect(len(parse_rules(style)) >= 5, "CSS 规则解析不完整")
        for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-motion-fast"):
            structures += expect(token in style, "CPUI token 缺失")
        structures += expect("@media (max-width: 640px)" in style, "窄窗规则缺失")
        structures += expect("@media (prefers-reduced-motion: reduce)" in style, "reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        behaviors = 0
        for value, message in (("data-library-search-clear", "筛选清除缺失"), ("clearLibraryFilter", "筛选焦点回退缺失"), ("data-library-empty=", "空态标记缺失"), ("copyLibraryText", "复制契约缺失"), ("library-copy-note", "复制回执缺失")):
            behaviors += expect(value in component, message)
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "危险 DOM")
        behaviors += expect(".library-grid" not in style and ".library-source-list" not in style, "页面样式侵入网格")
        behaviors += expect("check_library_page_visual.py" in docs, "文档未登记 guard")
        mutations = (
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "comma", "selector"),
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "evil prefix", "selector"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "wide descendant", "selector"),
            (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media escape", "selector"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "wildcard", "selector"),
            (f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "nested css", "嵌套块"),
            ("@media (orientation: portrait) { " + SCOPE + " .page-search { color: var(--cpui-muted); } }", "arbitrary media", "不允许的 at-rule"),
            (f"{SCOPE} .page-search {{ color: hsl(0 0% 0%); }}", "hsl", "安全边界"),
            (f"{SCOPE} .page-search {{ color: darkred; }}", "named color", "命名颜色"),
            (f"{SCOPE} .page-search {{ background: color(display-p3 0 0 0); }}", "color function", "安全边界"),
            (f"{SCOPE} .page-search {{ color: var(--cpui-muted) !IMPORTANT; }}", "important", "安全边界"),
            (f"{SCOPE} .page-search {{ background: URL(https://example.test/a); }}", "url", "安全边界"),
            (f"{SCOPE} .page-search {{ transition: opacity 0s; }}", "transition 0s", "零时长"),
            (f"{SCOPE} .page-search {{ transition-duration: 0ms; }}", "transition 0ms", "零时长"),
            (f"{SCOPE} .page-search {{ animation: pulse 0s; }}", "animation 0s", "零时长"),
            (f"{SCOPE} .page-search {{ animation-duration: 0ms; }}", "animation 0ms", "零时长"),
            (f"{SCOPE} .page-search {{ animation: none; }}", "animation none", "none 动效"),
        )
        for mutation, label, expected in mutations:
            assert_rejected(mutation, label, expected)
            behaviors += 1
        behaviors += expect(not runtime_errors(page_block), "资料库 JSX 引入危险 runtime 能力")
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(page_block + mutation)), "runtime mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print(f"LibraryPage visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LibraryPage visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
