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
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
ALLOWED_MEDIA = frozenset(("@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"))
ALLOWED_SELECTORS = frozenset((
    SCOPE + " .page-search", SCOPE + " .page-search:focus-within",
    SCOPE + " .page-empty", SCOPE + " .page-empty h2",
))
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(", re.I), "fetch"),
    (re.compile(r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "HTML injection"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), "DOM mutation/query"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\(", re.I), "network socket"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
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
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
            if depth < 0:
                raise ValueError("CSS selector 括号不匹配")
        elif char == "," and depth == 0:
            result.append(prelude[start:index].strip())
            start = index + 1
    result.append(prelude[start:].strip())
    if depth or quote or escaped:
        raise ValueError("CSS selector 括号不匹配")
    return [selector for selector in result if selector]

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
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA or contexts:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"越界或通配 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError("不允许嵌套 CSS 规则")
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
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important", cleaned, re.I):
        errors.append("样式安全边界失败")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                errors.append("存在硬编码颜色")
            words = {word.lower() for word in re.findall(r"(?<![-\w])([A-Za-z]+)(?![-\w])", value)}
            if words & NAMED_COLORS:
                errors.append("存在命名颜色")
    if re.search(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?\bnone\b", cleaned, re.I):
        errors.append("禁止 none 动效")
    if re.search(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?\b(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("禁止零时长动效")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms 动效约束")
    return errors

def assert_rejected(css: str, label: str) -> None:
    baseline = f"{SCOPE} {{ color: var(--cpui-muted); }} @media (prefers-reduced-motion: reduce) {{ {SCOPE} {{ transition-duration: 0.01ms; }} }}"
    if not style_errors(baseline + "\n" + css):
        raise ValueError(f"mutation 未拒绝：{label}")

def library_block(source: str) -> str:
    start = source.find('  if (page === "library") {')
    end = source.find('  return <div className="workspace-page workspace-pages-surface" data-screen-label="技能与工具"', start)
    if start < 0 or end < 0:
        raise ValueError("无法定位资料库页面 JSX 区块")
    return source[start:end]

def runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/library-page.css";') == 1, "页面样式导入必须唯一")
        for fragment in (SCOPE + " .page-heading h1 {", SCOPE + " .page-search {", SCOPE + " .page-search:focus-within {", SCOPE + " .page-empty {", SCOPE + " .page-empty h2 {"):
            if ".page-heading" in fragment:
                structures += expect(fragment not in style, "标题样式应由共享 CPUI 页面壳层提供")
            else:
                structures += expect(fragment in style, "页面选择器缺失")
        structures += expect(len(parse_rules(style)) >= 5, "CSS 规则解析不完整")
        for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-motion-fast"):
            structures += expect(token in style, "CPUI token 缺失")
        structures += expect("@media (max-width: 640px)" in style, "窄窗规则缺失")
        structures += expect("@media (prefers-reduced-motion: reduce)" in style, "reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        replica = read(ROOT / "apps/desktop/src/renderer/src/styles/replica.css")
        structures += expect(not any(selector in replica for selector in (".page-search {", ".page-search input {", ".page-search:focus-within {")), "replica.css 仍保留已迁移搜索框规则")
        behaviors = 0
        for value, message in (("data-library-search-clear", "筛选清除缺失"), ("clearLibraryFilter", "筛选焦点回退缺失"), ("data-library-empty=", "空态标记缺失"), ("copyLibraryText", "复制契约缺失"), ("library-copy-note", "复制回执缺失")):
            behaviors += expect(value in component, message)
        library_source = library_block(component)
        behaviors += expect(not runtime_diagnostics(library_source), "资料库页面出现危险 runtime")
        behaviors += expect(".library-grid" not in style and ".library-source-list" not in style, "页面样式侵入网格")
        behaviors += expect("check_library_page_visual.py" in docs, "文档未登记 guard")
        mutations = (
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "comma"),
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "evil prefix"),
            (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media escape"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "wildcard"),
            (f"{SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl"),
            (f"{SCOPE} {{ color: rebeccapurple; }}", "named color"),
            (f"{SCOPE} {{ background: color(display-p3 0 0 0); }}", "color function"),
            (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important"),
            (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "url"),
            (f"{SCOPE} {{ transition: opacity 0s; }}", "transition 0s"),
            (f"{SCOPE} {{ transition-duration: 0ms; }}", "transition 0ms"),
            (f"{SCOPE} {{ animation: pulse 0s; }}", "animation 0s"),
            (f"{SCOPE} {{ animation-duration: 0ms; }}", "animation 0ms"),
            (f"{SCOPE} {{ animation: none; }}", "animation none"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "broad descendant"),
            (f"@media (min-width: 1px) {{ {SCOPE} .page-search {{ color: var(--cpui-muted); }} }}", "media condition"),
            (f"{SCOPE} .page-search {{ & body {{ color: var(--cpui-muted); }} }}", "nested css"),
        )
        for mutation, label in mutations:
            assert_rejected(mutation, label)
            behaviors += 1
        for mutation, category in (("fetch(\"https://example.test\")", "fetch"), ("window.boss.request(\"x\")", "IPC/RPC"), ("localStorage.setItem(\"x\", \"y\")", "storage"), ("setTimeout(() => {}, 1)", "timer"), ("element.innerHTML = value", "HTML injection"), ("document.querySelector(\"x\")", "DOM mutation/query"), ("new WebSocket(\"wss://example.test\")", "network socket"), ("eval(\"x\")", "dynamic code")):
            if category not in runtime_diagnostics(library_source + "\n" + mutation):
                raise ValueError(f"runtime mutation 未触发目标守卫：{category}")
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"LibraryPage visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LibraryPage visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
