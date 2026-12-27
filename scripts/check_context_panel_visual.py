#!/usr/bin/env python3
"""核对会话上下文面板的 CPUI scoped 视觉、ARIA 与运行时边界。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ContextPanel.tsx"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/context-panel.css"
SCOPED_CSS = ROOT / "apps/desktop/src/renderer/src/styles/context-panel-surface.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MARKER = ".context-panel-surface"
ROOT_SELECTOR = ".context-panel-surface"
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (max-width: 520px)",
    "@media (prefers-reduced-motion: reduce)",
))
ALLOWED_NON_CPUI_VARS = frozenset((
    "--radius-md",
    "--radius-2xl",
    "--shadow-popup",
    "--font-display",
))
SENSITIVE_FIELDS = frozenset((
    "threadId",
    "repoRoot",
    "browserId",
    "baseUrl",
    "apiKey",
    "cookie",
    "userAgent",
    "phone",
    "email",
))
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk
crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki
darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue
dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite
gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen
lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen
magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen
steelblue tan teal thistle tomato turquoise violet wheat whitesmoke yellow yellowgreen
""".split())
# 旧主题变量族：颜色与主题语义令牌。--btn-secondary-bg 等结构令牌仍允许，
# 因为 tokens.css 没有为它们提供 --cpui-* 别名。
LEGACY_THEME_VAR = re.compile(
    r"var\(\s*--(?:bg|panel|border|text|accent|scrollbar|highlight|user-bubble|composer|elevation)-",
    re.I,
)

RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b", re.I), "network"),
    (re.compile(r"ipcRenderer|window\.boss|window\.require|\b(?:ipc|rpc)\.invoke", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:WebSocket|EventSource)\b", re.I), "socket"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b|document\.cookie", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "HTML injection"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
)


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


def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if depth:
        raise ValueError("selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result


def scoped_selector(selector: str) -> bool:
    if selector == ROOT_SELECTOR:
        return True
    if not selector.startswith(MARKER):
        return False
    if len(selector) > len(MARKER) and selector[len(MARKER)] not in " >.[":
        return False
    if "*" in selector or re.search(r"(?:^|\s)(?:html|body|script)(?:\b|[.#:\[]|$)", selector, re.I):
        return False
    if re.search(r"\b(?:window|document)\b", selector, re.I):
        return False
    return True


def parse_rules(css: str) -> list[tuple[tuple[str, ...], str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[tuple[str, ...], str, tuple[str, ...]]] = []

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
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError("不允许的媒体条件：" + prelude)
                if contexts:
                    raise ValueError("不允许嵌套媒体条件：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = tuple(split_selectors(prelude))
                if not selectors or any(not scoped_selector(selector) for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                result.append((selectors, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def declaration_pairs(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for declaration in body.split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        rules = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if "\\" in cleaned:
        errors.append("CSS 转义不允许")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    motion_base: set[str] = set()
    motion_override: set[str] = set()
    for selectors, body, contexts in rules:
        if any(re.search(r"::(?:before|after|marker|selection)\b", selector, re.I) for selector in selectors):
            errors.append("禁止伪元素，避免属性内容泄露")
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        for name, value in declaration_pairs(body):
            if name == "content" or re.search(r"\battr\s*\(", value, re.I):
                errors.append("禁止 content/attr 属性内容")
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_NON_CPUI_VARS:
                errors.append("未登记 CSS 变量")
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_NON_CPUI_VARS:
                    errors.append("未登记 CSS 变量")
            if name.startswith("transition") or name.startswith("animation"):
                if not reduced:
                    motion_base.update(selectors)
                else:
                    motion_override.update(selectors)
                    if name not in {"transition-duration", "animation-duration"} or value != "0.01ms":
                        errors.append("reduced-motion 只允许精确 0.01ms duration")
            if re.search(r"(?:transition|animation)\s*:\s*none\b", f"{name}: {value}", re.I):
                errors.append("禁止 transition/animation: none")
            if re.search(r"(?<![\w.])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", value, re.I):
                errors.append("禁止零时长动效")
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    missing = motion_base - motion_override
    if missing:
        errors.append("动效缺少 reduced-motion 覆盖")
    return errors


def runtime_errors(source: str) -> list[str]:
    return [label for pattern, label in RUNTIME_PATTERNS if pattern.search(source)]


def sensitive_attribute_errors(component: str) -> list[str]:
    errors: list[str] = []
    attribute = re.compile(r"\b(?:aria-label|aria-describedby|aria-labelledby|title|data-[\w-]+)\s*=\s*(?:\{([^}]*)\}|\"([^\"]*)\"|'([^']*)')")
    for expression, quoted_double, quoted_single in attribute.findall(component):
        value = expression or quoted_double or quoted_single
        if any(re.search(rf"\b{re.escape(field)}\b", value) for field in SENSITIVE_FIELDS):
            errors.append("敏感字段不得扩散到 ARIA/title/data 属性")
    return errors


def load_scoped_style() -> str:
    if not SCOPED_CSS.exists():
        raise ValueError("缺少 context-panel-surface.css 专属样式文件")
    return SCOPED_CSS.read_text(encoding="utf-8")


def replace_once(source: str, old: str, new: str) -> str:
    if old not in source:
        raise ValueError("mutation 基线缺失")
    return source.replace(old, new, 1)


def rejected(style: str, expected: str) -> None:
    if not any(expected in problem for problem in style_errors(style)):
        raise ValueError("style mutation 未命中：" + expected)


def main() -> int:
    try:
        component = COMPONENT.read_text(encoding="utf-8")
        style = load_scoped_style()
        base_style = LEGACY_STYLE.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8")
        structures = 0
        structures += expect('className="context-panel context-panel-surface"' in component, "缺少 context-panel-surface 根标记")
        structures += expect(component.count('import "../styles/context-panel.css";') == 1, "基础样式导入必须唯一")
        structures += expect(component.count('import "../styles/context-panel-surface.css";') == 1, "CPUI scoped 样式导入必须唯一")
        structures += expect("ModalSurface" in component, "ModalSurface 作用域缺失")
        for action in ("refresh", "plan", "start", "cancel", "recheck"):
            structures += expect(component.count(f'data-context-panel-action="{action}"') == 1, f"{action} 动作缺失")
        structures += expect('role="meter"' in component and 'aria-valuemin={0}' in component and 'aria-valuemax={100}' in component, "预算 meter ARIA 缺失")
        structures += expect(all(f'aria-labelledby="context-{name}-heading"' in component for name in ("budget", "auto", "plan")), "section labelledby 缺失")
        structures += expect("WorkspaceInstructionsEditor" in component and "instructionsEditButton" in component, "工作区说明编辑焦点契约缺失")
        structures += expect("actionFocus" in component and "shouldFocusContextPanelAction" in component, "动作焦点回执缺失")
        rules = parse_rules(style)
        structures += expect(len(rules) >= 8, "CPUI scoped CSS 规则过少")
        structures += expect(all(MARKER in selector for selectors, _, _ in rules for selector in selectors), "存在未带 marker 的 CPUI selector")
        structures += expect(not style_errors(style), "CPUI scoped CSS 安全边界失败：" + ";".join(style_errors(style)))
        structures += expect("@media (max-width: 640px)" in style or "@media (max-width: 520px)" in style, "缺少窄窗规则")
        structures += expect(not LEGACY_THEME_VAR.search(strip_comments(base_style)), "共享基座 context-panel.css 回流旧主题变量")
        if re.search(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", style, re.I):
            structures += expect("@media (prefers-reduced-motion: reduce)" in style and "0.01ms" in style, "动效缺少 reduced-motion 0.01ms")

        behaviors = 0
        behaviors += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color")), "CPUI token 不完整")
        behaviors += expect(all(name in component for name in ("onRefresh", "onPlan", "onStart", "onCancel")), "动作回调契约缺失")
        behaviors += expect("onClose={closeEditor}" in component and "onSaved={props.onRefresh}" in component, "编辑器回调契约缺失")
        behaviors += expect('role="status"' in component and 'role="alert"' in component, "动态状态语义缺失")
        behaviors += expect("<details>" in component and "<summary>模型用量与检查点</summary>" in component, "details 语义缺失")
        behaviors += expect('min="1"' in component and 'step="1"' in component, "数字输入边界缺失")
        behaviors += expect(not runtime_errors(component), "ContextPanel 存在未登记 runtime 能力：" + ",".join(runtime_errors(component)))
        behaviors += expect(not sensitive_attribute_errors(component), "ContextPanel 敏感字段进入 ARIA/title/data 属性")
        behaviors += expect("check_context_panel_visual.py" in docs or "check_context_panel_cpui_visual.py" in docs, "技术参考缺少 ContextPanel visual guard 说明")
        mutations = (
            (replace_once(style, MARKER, MARKER + "-evil"), "越界或未登记 selector"),
            (replace_once(style, ROOT_SELECTOR, ROOT_SELECTOR + ", body"), "越界或未登记 selector"),
            (replace_once(style, MARKER, MARKER + " *"), "越界或未登记 selector"),
            (replace_once(style, "@media (max-width: 640px)", "@media (max-width: 700px)"), "不允许的媒体条件"),
            (replace_once(style, "background: var(--cpui-surface);", "background: #fff;"), "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rebeccapurple;"), "硬编码命名颜色"),
            (replace_once(style, "background: var(--cpui-surface);", "background: url(https://example.test/a);"), "外部资源或 important"),
            (replace_once(style, "color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;"), "外部资源或 important"),
            (replace_once(style, "background: var(--cpui-surface);", "background: var(--legacy-surface);"), "未登记 CSS 变量"),
            (replace_once(style, "color: var(--cpui-foreground);", "content: attr(data-secret);"), "禁止 content/attr 属性内容"),
            (replace_once(style, MARKER, MARKER + "::before"), "越界或未登记 selector"),
        )
        for mutated, expected in mutations:
            rejected(mutated, expected)
            behaviors += 1
        base_legacy = replace_once(base_style, "color: var(--cpui-muted);", "color: var(--text-muted);")
        behaviors += expect(LEGACY_THEME_VAR.search(strip_comments(base_legacy)), "共享基座旧主题变量 mutation 未命中")
        behaviors += expect(not LEGACY_THEME_VAR.search(strip_comments(base_style)), "共享基座旧主题变量回流")
        for mutation in ('fetch("x")', 'window.boss.request("x")', 'new WebSocket("wss://x")', 'localStorage.setItem("x", "y")', 'setTimeout(() => {}, 1)', 'document.cookie', 'element.innerHTML = value', 'eval("x")'):
            behaviors += expect(runtime_errors(component + mutation), "runtime mutation 未拒绝：" + mutation)
        sensitive_mutation = component.replace('aria-labelledby="context-budget-heading"', 'aria-label={props.threadId}', 1)
        behaviors += expect(sensitive_attribute_errors(sensitive_mutation), "敏感 ARIA mutation 未拒绝")
    except (OSError, ValueError) as error:
        print(f"ContextPanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ContextPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

