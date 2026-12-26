#!/usr/bin/env python3
"""核对工具结果内联块的 CPUI scoped 视觉边界。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/tool-result-inline.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".tool-result-surface"
ALLOWED_SELECTORS = frozenset((
    ".tool-result-surface",
    ".tool-result-surface > .tool-result-inline",
))
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
NAMED_COLORS = frozenset("""aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen""".split())

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    for part in prelude.split(","):
        normalized = " ".join(part.split())
        if normalized: result.append(normalized)
    return result

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            opening = cleaned.find("{", cursor, end)
            if opening < 0: return
            closing = matching_brace(cleaned[:end], opening)
            if closing < 0 or closing > end: raise ValueError("CSS 花括号不完整")
            prelude_start = cursor
            previous = cleaned.rfind("}", cursor, opening)
            if previous >= 0: prelude_start = previous + 1
            prelude = cleaned[prelude_start:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA: raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors): raise ValueError(f"越界或通配 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套 CSS：{prelude}")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [f"CSS scope: {error}"]
    if not parsed: errors.append("缺少样式规则")
    values = " ".join(part.split(":", 1)[1] for part in cleaned.split(";") if ":" in part)
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", values)}
    if re.search(r"@import|@font-face|\burl\s*\(", cleaned, re.I): errors.append("external resource: URL and imports are forbidden")
    if re.search(r"!\s*important\b", cleaned, re.I): errors.append("important: declarations are forbidden")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", values, re.I) or words & NAMED_COLORS: errors.append("color: hard-coded colors are forbidden")
    zero_time = r"[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b"
    if re.search(rf"(?:transition|animation)\s*:\s*[^;{{}}]*\bnone\b", cleaned, re.I) or re.search(rf"(?:transition|animation)\s*:\s*[^;{{}}]*\b{zero_time}", cleaned, re.I) or re.search(rf"(?:transition|animation)-(?:duration|delay)\s*:\s*{zero_time}", cleaned, re.I): errors.append("motion: none and zero-duration transitions/animations are forbidden")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned): errors.append("缺少 0.01ms")
    return errors

def assert_rejected(baseline: str, mutation: str, label: str, expected_diagnostic: str) -> None:
    errors = style_errors(baseline + "\n" + mutation)
    if not any(error.startswith(expected_diagnostic) for error in errors):
        raise ValueError(f"mutation 未由目标诊断拒绝：{label}；diagnostics={errors}")

def runtime_diagnostics(source: str) -> list[str]:
    diagnostics: list[str] = []
    checks = (
        (r"dangerouslySetInnerHTML|\binnerHTML\b", "runtime: raw HTML insertion is forbidden"),
        (r"\bfetch\s*\(|\b(?:XMLHttpRequest|WebSocket|EventSource)\b", "runtime: direct network access is forbidden"),
        (r"\bipcRenderer\b|\bwindow\.boss\b", "runtime: direct IPC access is forbidden"),
        (r"\b(?:localStorage|sessionStorage)\b|\bdocument\.cookie\b", "runtime: persistence access is forbidden"),
        (r"\b(?:setTimeout|setInterval|requestAnimationFrame)\s*\(|\bpostMessage\s*\(", "runtime: timers and cross-window messaging are forbidden"),
        (r"\bdocument\.(?:querySelector|querySelectorAll|getElementById|createElement)\s*\(|\bwindow\.document\b", "runtime: direct DOM access is forbidden"),
        (r"\b(?:eval|Function)\s*\(", "runtime: dynamic code execution is forbidden"),
    )
    for pattern, diagnostic in checks:
        if re.search(pattern, source):
            diagnostics.append(diagnostic)
    return diagnostics

def assert_runtime_rejected(component_slice: str, mutation: str, label: str, expected_diagnostic: str) -> None:
    diagnostics = runtime_diagnostics(component_slice + chr(10) + mutation)
    if not any(diagnostic.startswith(expected_diagnostic) for diagnostic in diagnostics):
        raise ValueError(f"runtime mutation 未由目标诊断拒绝：{label}；diagnostics={diagnostics}")

def extract_tool_block(component: str) -> str:
    tool_start = component.find('{item.toolUse && (')
    result_end = component.find('<ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />', tool_start)
    if tool_start < 0 or result_end < 0:
        raise ValueError("无法提取 ToolResultInline runtime 检查片段")
    return component[tool_start:result_end]

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        tool_block = extract_tool_block(component)
        structures = 0
        structures += expect(component.count('import "../styles/tool-result-inline.css";') == 1, "样式导入必须唯一")
        structures += expect(re.search(r'<details className="(?=[^"]*\btool-block\b)(?=[^"]*\btool-result-surface\b)(?=[^"]*\btool-block-surface\b)[^"]*" onToggle=\{event => rememberBlock\(item\.id, \"tool\", event\.currentTarget\.open\)\}>', component) is not None, "tool surface marker 缺失")
        structures += expect('<div className="tool-result-inline">' in component, "result class 缺失")
        structures += expect(component.count("{item.toolUse.result}") == 1, "结果文本契约缺失")
        structures += expect(all(token in style for token in ("--cpui-muted", "--cpui-surface", "--cpui-border", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        behaviors = 0
        behaviors += expect("{item.toolUse.result && (" in component, "结果条件挂载缺失")
        behaviors += expect("<ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />" in component, "ToolResultDetails 契约缺失")
        behaviors += expect("rememberBlock(item.id, \"tool\", event.currentTarget.open)" in component, "details onToggle 契约缺失")
        behaviors += expect("rgba(255, 255, 255, 0.02)" not in component and "var(--text-muted)" not in style, "旧内联视觉残留")
        behaviors += expect(not runtime_diagnostics(tool_block), "危险 runtime")
        behaviors += expect("check_tool_result_inline_visual.py" in docs, "技术参考缺少 guard")
        css_mutations = (
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号 selector", "CSS scope:"),
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "恶意 selector 前缀", "CSS scope:"),
            (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media selector 越界", "CSS scope:"),
            (f"@media (min-width: 641px) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}", "未允许的 media 条件", "CSS scope:"),
            (f"@media (orientation: portrait) {{ {SCOPE} {{ color: var(--cpui-muted); }} }}", "任意 media 条件", "CSS scope:"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "wildcard selector", "CSS scope:"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "宽泛 body 后代", "CSS scope:"),
            (f"{SCOPE} script {{ color: var(--cpui-muted); }}", "宽泛 script 后代", "CSS scope:"),
            (f"{SCOPE} > body {{ color: var(--cpui-muted); }}", "宽泛 body 直接子代", "CSS scope:"),
            (f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "嵌套 CSS", "CSS scope:"),
            (f"{SCOPE} {{ transition: none; }}", "transition none", "motion:"),
            (f"{SCOPE} {{ animation: none; }}", "animation none", "motion:"),
            (f"{SCOPE} {{ transition: all 0s ease; }}", "transition shorthand 0s", "motion:"),
            (f"{SCOPE} {{ transition: all 0ms ease; }}", "transition shorthand 0ms", "motion:"),
            (f"{SCOPE} {{ animation: spin 0s linear; }}", "animation shorthand 0s", "motion:"),
            (f"{SCOPE} {{ animation: spin 0ms linear; }}", "animation shorthand 0ms", "motion:"),
            (f"{SCOPE} {{ transition-duration: 0s; }}", "transition duration 0s", "motion:"),
            (f"{SCOPE} {{ transition-duration: 0ms; }}", "transition duration 0ms", "motion:"),
            (f"{SCOPE} {{ animation-delay: 0s; }}", "animation delay 0s", "motion:"),
            (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important case variant", "important:"),
            (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "URL case variant", "external resource:"),
            (f"{SCOPE} {{ color: RGB(0,0,0); }}", "rgb function", "color:"),
            (f"{SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl function", "color:"),
            (f"{SCOPE} {{ color: reD; }}", "named color", "color:"),
            (f"{SCOPE} {{ color: rebeccapurple; }}", "rebeccapurple named color", "color:"),
            (f"{SCOPE} {{ color: aliceblue; }}", "aliceblue named color", "color:"),
        )
        for mutation, label, expected_diagnostic in css_mutations:
            assert_rejected(style, mutation, label, expected_diagnostic); behaviors += 1
        runtime_mutations = (
            ('<div dangerouslySetInnerHTML={{ __html: "x" }} />', "raw HTML", "runtime: raw HTML insertion"),
            ('fetch("https://example.test")', "fetch", "runtime: direct network access"),
            ('ipcRenderer.invoke("x")', "ipc", "runtime: direct IPC access"),
            ('window.boss.request("x")', "window bridge", "runtime: direct IPC access"),
            ('localStorage.setItem("x", "y")', "storage", "runtime: persistence access"),
            ('setTimeout(() => {}, 0)', "timer", "runtime: timers and cross-window messaging"),
            ('postMessage("x")', "postMessage", "runtime: timers and cross-window messaging"),
            ('document.querySelector("body")', "DOM query", "runtime: direct DOM access"),
            ('new Function("return 1")()', "dynamic code", "runtime: dynamic code execution"),
        )
        for mutation, label, expected_diagnostic in runtime_mutations:
            assert_runtime_rejected(tool_block, mutation, label, expected_diagnostic); behaviors += 1
    except (OSError, ValueError) as error:
        print(f"ToolResultInline visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"ToolResultInline visual: {structures} structural checks, {behaviors} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
