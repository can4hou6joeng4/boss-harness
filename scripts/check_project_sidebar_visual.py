#!/usr/bin/env python3
"""核对项目侧栏壳层的 CPUI scoped 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/project-sidebar.css"
SCOPE = ".project-sidebar-surface"
FORBIDDEN = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"(?:transition|animation)\s*:\s*none\b", re.I), "样式禁用了动效"),
    (re.compile(r"(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*?\b0(?:\.0+)?(?:s|ms)\b", re.I), "样式使用零时长动效"),
)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset((
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue "
    "blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue "
    "cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey "
    "darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon "
    "darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet "
    "deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen "
    "fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew "
    "hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon "
    "lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey "
    "lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey "
    "lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine "
    "mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen "
    "mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite "
    "navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple "
    "rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell "
    "sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan "
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen").split())
ALLOWED_MEDIA = frozenset(("@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)"))
GLOBAL_ELEMENT = re.compile(r"(?<![A-Za-z0-9_-])(?:html|body|head|script|style|iframe|object|embed)(?=$|[\s.:#\[{()])", re.I)
UNSAFE_PSEUDO_GLOBAL = re.compile(r":(?:is|where|has)\([^)]*\b(?:html|body|head|script|style|iframe|object|embed)\b", re.I)
ATTRIBUTE_SELECTOR = re.compile(r"\[\s*([A-Za-z_][A-Za-z0-9_-]*)\b[^]]*\]")
ALLOWED_ATTRIBUTES = frozenset(("aria-expanded",))
CSS_BASELINE = """
.project-sidebar-surface { color: var(--cpui-foreground); transition: background var(--cpui-motion-fast); }
.project-sidebar-surface .sidebar-folder { color: var(--cpui-foreground); }
@media (prefers-reduced-motion: reduce) {
  .project-sidebar-surface { transition-duration: 0.01ms; }
}
"""
FORBIDDEN_RUNTIME = (
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b", re.I),
    re.compile(r"\b(?:window\s*\.\s*boss|window\s*\.\s*require|ipcRenderer|require|(?:ipc|rpc)\s*\.\s*(?:invoke|send|call))\b", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s*\.\s*cookie\b", re.I),
    re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback|requestAnimationFrame)\s*\(", re.I),
    re.compile(r"\bpostMessage\s*\(", re.I),
    re.compile(r"\b(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)\b", re.I),
    re.compile(r"\b(?:querySelector(?:All)?(?:\s*<[^>]+>)?|createElement)\s*\(", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
    re.compile(r"navigator\s*\.\s*clipboard|document\s*\.\s*getElementById\s*\(|\bDOMParser\s*\(", re.I),
    re.compile(r"(?:globalThis|window)\s*\[\s*['\"](?:setTimeout|setInterval|requestAnimationFrame|queueMicrotask|boss|require)['\"]\s*\]\s*\(", re.I),
)
ALLOWED_RUNTIME_COUNTS = (0, 0, 2, 3, 0, 0, 5, 0, 1, 0)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}: {error}") from None


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    depth = 0
    buffer: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors


def selector_is_scoped(selector: str) -> bool:
    selector = selector.strip()
    if "*" in selector or GLOBAL_ELEMENT.search(selector) or not selector.startswith(SCOPE):
        return False
    if UNSAFE_PSEUDO_GLOBAL.search(selector):
        return False
    if not (len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#[]>+~"):
        return False
    return all(attribute in ALLOWED_ATTRIBUTES for attribute in ATTRIBUTE_SELECTOR.findall(selector))


def rules(css: str, media_depth: int = 0) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    index = 0
    buffer: list[str] = []
    while index < len(css):
        char = css[index]
        if char == "{":
            prelude = "".join(buffer).strip()
            buffer = []
            depth = 1
            end = index + 1
            while end < len(css) and depth:
                if css[end] == "{":
                    depth += 1
                elif css[end] == "}":
                    depth -= 1
                end += 1
            if depth:
                raise ValueError("样式花括号不匹配")
            body = css[index + 1:end - 1]
            if prelude.startswith("@"):
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"at-rule 不在白名单: {prelude}")
                if media_depth:
                    raise ValueError(f"不允许嵌套媒体查询: {prelude}")
                result.extend(rules(body, media_depth + 1))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"selector 未限定在 CPUI surface: {prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套 CSS: {prelude}")
                result.append((prelude, body))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return result


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def colors_found(parsed: list[tuple[str, str]]) -> bool:
    for _, body in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                return True
            if set(re.findall(r"[A-Za-z-]+", value.lower())) & NAMED_COLORS:
                return True
    return False


def rejection_reason(css: str) -> str | None:
    try:
        parsed = rules(strip_comments(css))
    except ValueError as error:
        return str(error)
    if any(pattern.search(css) for pattern, _ in FORBIDDEN):
        return "样式包含禁止内容"
    if colors_found(parsed):
        return "样式硬编码颜色"
    return None


def assert_rejected(baseline: str, mutation: str, label: str, expected: str) -> None:
    reason = rejection_reason(baseline + "\n" + mutation)
    if reason is None or expected not in reason:
        raise ValueError(f"行为变异未按预期拒绝：{label}（原因：{reason or '未拒绝'}）")


def assert_runtime_rejected(component: str, mutation: str, label: str, pattern_index: int) -> None:
    if pattern_index >= len(FORBIDDEN_RUNTIME):
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")
    pattern = FORBIDDEN_RUNTIME[pattern_index]
    current_count = len(pattern.findall(component))
    mutated_count = len(pattern.findall(component + mutation))
    if current_count != ALLOWED_RUNTIME_COUNTS[pattern_index] or mutated_count <= ALLOWED_RUNTIME_COUNTS[pattern_index]:
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")


def main() -> int:
    try:
        sidebar = read(SIDEBAR)
        main_source = read(MAIN)
        style = read(STYLE)
        cleaned = strip_comments(style)
        parsed = rules(cleaned)
        structures = 0
        structures += expect(sidebar.count("project-sidebar project-sidebar-surface") == 1, "侧栏壳层标记必须唯一")
        structures += expect('aria-label="项目与聊天"' in sidebar and 'aria-hidden={!props.isOpen}' in sidebar, "侧栏 ARIA 契约缺失")
        structures += expect(all(fragment in sidebar for fragment in ("workspace-brand", "sidebar-header-actions", "sidebar-new-chat", "sidebar-scroll", "sidebar-section-heading", "sidebar-project-row", "sidebar-recents", "sidebar-footer-link", "sidebar-feedback")), "侧栏壳层结构缺失")
        structures += expect(all(fragment in sidebar for fragment in ("mainHeading", "archivedHeading", "markSessionFocus", "markArchiveFocus", "sidebarSessionFocusTarget", "sidebarArchiveFocusTarget")), "侧栏焦点契约缺失")
        structures += expect('import "./styles/project-sidebar.css";' in main_source and main_source.count('import "./styles/project-sidebar.css";') == 1, "侧栏样式导入必须唯一")
        structures += expect(len(parsed) >= 25, "侧栏视觉规则不足")
        structures += expect(all(token in cleaned for token in ("--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-motion-normal")), "CPUI 令牌不完整")
        structures += expect(":focus-visible" in cleaned and "@media (max-width: 699px)" in cleaned and "@media (prefers-reduced-motion: reduce)" in cleaned and "transition-duration: 0.01ms" in cleaned, "焦点、窄窗或减少动效契约缺失")
        behaviors = 0
        behaviors += expect(rejection_reason(CSS_BASELINE) is None, "合法 CSS 基线不得先触发拒绝原因")
        behaviors += expect(not any(pattern.search(cleaned) for pattern, _ in FORBIDDEN), "样式包含禁止内容")
        behaviors += expect(not colors_found(parsed), "样式硬编码颜色")
        behaviors += expect(not any(legacy in cleaned for legacy in ("--text-", "--accent-", "--border-", "--panel-", "--btn-", "#0003")), "样式残留旧令牌或硬编码阴影")
        behaviors += expect(all(selector.startswith(SCOPE) for selector, _ in parsed), "样式存在越界选择器")
        component_marker = "export function ProjectSidebar(props: Props) {"
        behaviors += expect(
            sidebar.count(component_marker) == 1,
            "ProjectSidebar runtime mutation 组件定位标记必须唯一",
        )
        component_start = sidebar.find(component_marker)
        sidebar_component = sidebar[component_start:]
        runtime_counts = tuple(len(pattern.findall(sidebar_component)) for pattern in FORBIDDEN_RUNTIME)
        behaviors += expect(runtime_counts == ALLOWED_RUNTIME_COUNTS, "组件存在未登记 runtime 能力：" + str(runtime_counts))
        runtime_mutations = (
            ("fetch(\"x\")", "fetch", 0),
            ("window.boss.request(\"x\")", "bridge", 1),
            ("window.require(\"fs\")", "window.require", 1),
            ("new XMLHttpRequest()", "XMLHttpRequest", 0),
            ("new WebSocket(\"wss://example.test\")", "WebSocket", 0),
            ("new EventSource(\"https://example.test/events\")", "EventSource", 0),
            ("setTimeout(() => {}, 1)", "timer", 3),
            ("requestAnimationFrame(() => {})", "animation frame", 3),
            ("document.cookie", "cookie", 2),
            ("postMessage(\"x\")", "postMessage", 4),
            ("document.querySelector<HTMLElement>(\"x\")", "generic DOM query", 6),
            ("element.innerHTML = value", "HTML injection", 5),
            ("new Function(\"return 1\")", "dynamic Function", 7),
            ("import(\"x\")", "dynamic import", 7),
            ("eval(\"x\")", "dynamic code", 7),
            ("navigator.clipboard.writeText(\"x\")", "clipboard", 8),
            ("document.getElementById(\"x\")", "DOM id query", 8),
            ("globalThis[\"setTimeout\"](() => {}, 1)", "bracket timer", 9),
            ("window[\"boss\"](\"x\")", "bracket bridge", 9),
            ("window[\"require\"](\"fs\")", "bracket require", 9),
            ("new DOMParser()", "DOM parser", 8),
            ("globalThis[\"queueMicrotask\"](() => {})", "bracket microtask", 9),
        )
        for mutation, label, pattern_index in runtime_mutations:
            assert_runtime_rejected(sidebar_component, mutation, label, pattern_index)
            behaviors += 1
        css_mutations = (
            (f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号越界 selector", "selector 未限定"),
            (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "类名前缀越界 selector", "selector 未限定"),
            ("@media (max-width: 699px) { body { color: var(--cpui-muted); } }", "媒体内越界 selector", "selector 未限定"),
            (".project-sidebar-surface :is(body) { color: var(--cpui-muted); }", "is 全局元素", "selector 未限定"),
            (".project-sidebar-surface :where(script) { color: var(--cpui-muted); }", "where 全局元素", "selector 未限定"),
            (".project-sidebar-surface :has(body) { color: var(--cpui-muted); }", "has 全局元素", "selector 未限定"),
            (".project-sidebar-surface [data-x] { color: var(--cpui-muted); }", "未登记属性选择器", "selector 未限定"),
            ("@media (min-width: 1px) { .project-sidebar-surface { color: var(--cpui-muted); } }", "未允许的最小宽度媒体查询", "at-rule 不在白名单"),
            ("@media (orientation: portrait) { .project-sidebar-surface { color: var(--cpui-muted); } }", "未允许的方向媒体查询", "at-rule 不在白名单"),
            (f"@media (max-width: 699px) {{ @media (prefers-reduced-motion: reduce) {{ {SCOPE} {{ color: var(--cpui-muted); }} }} }}", "嵌套媒体查询", "不允许嵌套媒体查询"),
            (f"{SCOPE} body {{ color: var(--cpui-muted); }}", "body 宽泛后代", "selector 未限定"),
            (f"{SCOPE} script {{ color: var(--cpui-muted); }}", "script 宽泛后代", "selector 未限定"),
            (f"{SCOPE} > body {{ color: var(--cpui-muted); }}", "body 直接后代", "selector 未限定"),
            (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代", "selector 未限定"),
            (f"{SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "嵌套 CSS", "不允许嵌套 CSS"),
            (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "外部 URL", "样式包含禁止内容"),
            (f"{SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl 颜色", "样式硬编码颜色"),
            (f"{SCOPE} {{ color: blue; }}", "命名颜色", "样式硬编码颜色"),
            (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition: none; }}", "transition none", "样式包含禁止内容"),
            (f"{SCOPE} {{ animation: none; }}", "animation none", "样式包含禁止内容"),
            (f"{SCOPE} {{ animation: spin 0s linear; }}", "animation 0s", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition-duration: 0ms; }}", "transition 0ms", "样式包含禁止内容"),
            (f"{SCOPE} {{ transition: opacity 0.0s ease; }}", "transition shorthand 0.0s", "样式包含禁止内容"),
        )
        for mutation, label, expected in css_mutations:
            assert_rejected(CSS_BASELINE, mutation, label, expected)
            behaviors += 1
        for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("#123456", "hex 颜色"), ("rebeccapurple", "命名颜色"), ("fuchsia", "扩展命名颜色")):
            assert_rejected(CSS_BASELINE, f"{SCOPE} {{ color: {value}; }}", label, "样式硬编码颜色")
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"Project sidebar visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Project sidebar visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
