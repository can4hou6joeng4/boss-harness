#!/usr/bin/env python3
"""核对资料库文件网格与来源列表的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
LIBRARY = ROOT / "apps/desktop/src/renderer/src/components/WorkspaceLibrary.tsx"
FILE_ROW = ROOT / "apps/desktop/src/renderer/src/components/LibraryFileRow.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-library.css"
PAGE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-pages.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".library-grid-surface"
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
ALLOWED_MEDIA = frozenset(("@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)"))
ALLOWED_SELECTORS = frozenset((
    SCOPE + ".library-grid > button",
    SCOPE + ".library-grid > button:hover",
    SCOPE + ".library-grid > button:focus-visible",
    SCOPE + ".library-source-list > li:focus-within",
    SCOPE + ".library-grid > button .library-file-preview",
    SCOPE + ".library-grid > button .library-file-preview > span",
    SCOPE + ".library-grid > button strong",
    SCOPE + ".library-grid > button small",
    SCOPE + ".library-source-list",
    SCOPE + ".library-source-list > li small",
    SCOPE + ".library-source-list > li",
    SCOPE + ".library-source-list > li > span",
    SCOPE + ".library-source-list > li code",
    SCOPE + ".library-source-list > li .library-copy-note",
    SCOPE + ".library-grid",
))
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
FORBIDDEN_STYLE = (
    (re.compile(r"@import\b|@font-face\b|\burl\s*\(", re.I), "外部资源"),
    (re.compile(r"!\s*important\b", re.I), "important"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?\bnone\b", re.I), "none motion"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?\b(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I), "zero motion"),
)
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(", re.I), "fetch"),
    (re.compile(r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I), "HTML injection"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), "DOM mutation/query"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\(", re.I), "network socket"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
)

def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}: {error}") from None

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
        elif char == chr(92):
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]}":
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
        elif char == chr(92):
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

def selector_error(selector: str) -> str | None:
    if not selector:
        return "空 selector"
    if selector not in ALLOWED_SELECTORS:
        return "selector 越界"
    return None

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
            prelude = cleaned[max(start, previous + 1):opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA or contexts:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                failures = [selector_error(selector) for selector in selectors]
                if not selectors or any(failures):
                    reason = next((failure for failure in failures if failure), "缺少 selector")
                    raise ValueError(f"{reason}：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError("不允许嵌套 CSS 规则")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(css: str) -> list[str]:
    cleaned = strip_comments(css)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    for pattern, category in FORBIDDEN_STYLE:
        if pattern.search(cleaned):
            errors.append(category)
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                errors.append("颜色值")
            if set(re.findall(r"(?<![-\w])([a-z]+)(?![-\w])", value, re.I)) & NAMED_COLORS:
                errors.append("命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms 动效约束")
    return errors

def parse_error(css: str) -> str | None:
    try:
        parse_rules(css)
    except ValueError as error:
        return str(error)
    return None

def expect_diagnostic(css: str, expected: str, label: str) -> None:
    diagnostics = style_errors(css)
    if not any(expected in diagnostic for diagnostic in diagnostics):
        raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={diagnostics}")

def reject_injection(baseline: str, injected: str, expected: str, label: str) -> None:
    expect_diagnostic(baseline + "\n" + injected, expected, label)

def runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]

def main() -> int:
    try:
        component, library, file_row, style, page_style, replica_style, docs = (
            read(COMPONENT),
            read(LIBRARY),
            read(FILE_ROW),
            read(STYLE),
            read(PAGE_STYLE),
            read(REPLICA_STYLE),
            read(DOCS),
        )
        structures = 0
        structures += expect(library.count('import "../styles/workspace-library.css";') == 1 and 'library-grid.css' not in library, "样式导入必须唯一")
        structures += expect(component.count("library-grid-surface") == 0 and component.count("LibraryFileRow") == 0, "WorkspacePages 不得保留资料库展示结构")
        structures += expect(library.count('<div className="library-grid library-grid-surface">') == 1, "文件网格 surface 必须唯一")
        structures += expect(library.count('<ul className="library-source-list library-grid-surface">') == 1, "来源列表 surface 必须唯一")
        structures += expect(library.count('<LibraryFileRow key={item.path} file={item} onOpenFile={onOpenFile} />') == 1, "文件行组件接线必须唯一")
        structures += expect(file_row.count("export interface LibraryFileRowProps {") == 1 and file_row.count("export function LibraryFileRow(") == 1, "文件行组件定义缺失")
        parsed = parse_rules(style)
        structures += expect(bool(parsed), "缺少视觉规则")
        for fragment in (
            ".library-grid-surface.library-grid > button {",
            ".library-grid-surface.library-grid > button:focus-visible",
            ".library-grid-surface.library-source-list > li {",
            "--cpui-border", "--cpui-foreground", "--cpui-muted-foreground",
            "@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)",
        ):
            structures += expect(fragment in style, "网格视觉契约缺失：" + fragment)
        structures += expect(
            not re.search(r"\.workspace-page\s+\.library-(?:grid|file-preview|source-list)", page_style),
            "workspace-pages.css 不得覆盖资料库网格专属样式",
        )
        structures += expect(
            not re.search(r"\.library-(?:grid|file-preview|source-list)", page_style),
            "workspace-pages.css 不得残留资料库网格选择器",
        )
        structures += expect(
            not re.search(r"\.library-(?:grid|file-preview|source-list)", replica_style),
            "replica.css 不得残留资料库网格选择器",
        )
        structures += expect(not style_errors(style), "样式守卫失败：" + str(style_errors(style)))
        behavior_checks = (
            ("data-library-search-clear", "筛选清除缺失"),
            ("clearLibraryFilter", "筛选焦点缺失"),
            ("library-copy-note", "复制回执缺失"),
        )
        behaviors = 0
        for fragment, message in behavior_checks:
            behaviors += expect(fragment in component, message)
        for fragment, message in (("onClick={() => onOpenFile(file.path)}", "文件打开回调缺失"), ("formatCount(file.additions)", "新增计数缺失"), ("formatCount(file.deletions)", "删除计数缺失"), ("file.occurrences > 1", "出现次数文案缺失"), ("<IconFolder size={32} />", "文件图标缺失")):
            behaviors += expect(fragment in file_row, message)
        behaviors += expect(not runtime_diagnostics(file_row), "文件行组件出现危险 runtime")
        behaviors += expect("onOpenFile={setFile}" in component, "文件打开接线缺失")
        for fragment, message in (
            ("<WorkspaceLibraryFiles files={visibleFiles} onOpenFile={setFile} />", "文件网格接线缺失"),
            ("<WorkspaceLibrarySources sources={visibleSources}", "来源列表接线缺失"),
        ):
            behaviors += expect(fragment in component, message)
        for fragment, message in (
            ("key={source.ref}", "来源 key 缺失"),
            ("{source.ref}", "来源引用缺失"),
            ("{source.tool}", "来源工具缺失"),
            ("formatSourceQueriedAt(source.queriedAt)", "来源时间缺失"),
            ("shortLibraryId(source.turnId)", "来源回合缺失"),
            ("onClick={() => onCopySource(source.ref)}", "来源复制回调缺失"),
            ("aria-label={`复制来源 ${source.ref}`}", "来源复制可访问名称缺失"),
            ('role="status"', "来源复制回执状态缺失"),
        ):
            behaviors += expect(fragment in library, message)
        behaviors += expect(not runtime_diagnostics(library), "资料库展示组件出现危险 runtime")
        behaviors += expect("check_library_grid_visual.py" in docs, "文档未登记 guard")

        baseline = (
            f"{SCOPE}.library-grid > button {{ color: var(--cpui-foreground); transition: opacity var(--cpui-motion-fast); }}\n"
            f"@media (prefers-reduced-motion: reduce) {{ {SCOPE}.library-grid > button {{ transition-duration: 0.01ms; }} }}"
        )
        behaviors += expect(not style_errors(baseline), "mutation baseline 必须是合法样式")
        selector_mutations = (
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "selector 越界", "evil prefix"),
            (f"@media (max-width: 699px) {{ body {{ color: var(--cpui-muted); }} }}", "selector 越界", "media escape"),
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "selector 越界", "comma escape"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "selector 越界", "wildcard"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "selector 越界", "broad descendant"),
            (f"@media (min-width: 1px) {{ {SCOPE}.library-grid > button {{ color: var(--cpui-muted); }} }}", "不允许的 at-rule", "media condition"),
            (f"{SCOPE}.library-grid > button {{ & body {{ color: var(--cpui-muted); }} }}", "不允许嵌套 CSS 规则", "nested css"),
        )
        for injected, category, label in selector_mutations:
            reject_injection(baseline, injected, category, label)
            behaviors += 1
        style_mutations = (
            ("color: hsl(0 0% 0%);", "颜色值", "hsl color"),
            ("color: rebeccapurple;", "命名颜色", "named color"),
            ("background: color(display-p3 0 0 0);", "颜色值", "color function"),
            ("color: var(--cpui-muted) !IMPORTANT;", "important", "important"),
            ("background: URL(https://example.test/a);", "外部资源", "url"),
            ("transition: opacity 0s ease;", "zero motion", "transition 0s"),
            ("transition-duration: 0ms;", "zero motion", "transition 0ms"),
            ("animation: pulse 0s linear;", "zero motion", "animation 0s"),
            ("animation-duration: 0ms;", "zero motion", "animation 0ms"),
            ("animation: none;", "none motion", "animation none"),
        )
        for declaration, category, label in style_mutations:
            reject_injection(baseline, f"{SCOPE}.library-grid > button {{ {declaration} }}", category, label)
            behaviors += 1

        runtime_baseline = library
        for mutation, category in (("fetch(\"https://example.test\")", "fetch"), ("ipcRenderer.invoke(\"x\")", "IPC/RPC"), ("window.boss.request(\"x\")", "IPC/RPC"), ("localStorage.setItem(\"x\", \"y\")", "storage"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("element.innerHTML = value", "HTML injection"), ("document.querySelector(\"x\")", "DOM mutation/query"), ("document.createElement(\"div\")", "DOM mutation/query"), ("new WebSocket(\"wss://example.test\")", "network socket"), ("eval(\"x\")", "dynamic code"), ("import(\"./module.js\")", "dynamic code")):
            if category not in runtime_diagnostics(runtime_baseline + "\n" + mutation):
                raise ValueError(f"runtime mutation 未触发目标守卫：{category}")
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"LibraryGrid visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LibraryGrid visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
