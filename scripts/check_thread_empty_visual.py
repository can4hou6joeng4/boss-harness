#!/usr/bin/env python3
"""核对会话空态与加载态的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
CHILD = ROOT / "apps/desktop/src/renderer/src/components/ConversationEmptyState.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-empty.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".thread-empty-surface"
LOADING_MARKER = '<div className="conversation-empty conversation-loading thread-empty-surface">'
EMPTY_MARKER = '<div className="conversation-empty thread-empty-surface">'
ALLOWED_SELECTORS = frozenset((
    ".thread-empty-surface",
    ".thread-empty-surface > svg",
    ".thread-empty-surface > p",
    ".thread-empty-surface > span",
))
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgrey darkgreen darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray grey green greenyellow honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgrey lightgreen lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(",
    r"(?:innerHTML|outerHTML|insertAdjacentHTML|dangerouslySetInnerHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(",
    r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
    r"\buse[A-Z]\w*\s*\(", r"\bon[A-Z]\w*\s*=",
    r"\buseRef\b", r"\b(?:window|document)\b",
)
LEGACY_PROPERTY_ROOTS = frozenset((
    "align", "background", "border", "box-shadow", "color", "column-gap",
    "display", "flex", "gap", "justify", "margin", "opacity", "outline",
    "padding", "place", "row-gap", "transition",
))
LEGACY_SELECTOR_TOKENS = ("conversation-empty", "conversation-loading", "thread-empty-surface")
LEGACY_CLASS_TOKENS = {
    token: re.compile(rf"(?<!\\)\.{re.escape(token)}(?![\w-])")
    for token in LEGACY_SELECTOR_TOKENS
}
LEGACY_CLASS_ATTRIBUTES = {
    token: re.compile(
        rf'\[\s*class\s*(?:~=|=)\s*([\"\'])'
        rf'{re.escape(token)}\1\s*\]',
        re.I,
    )
    for token in LEGACY_SELECTOR_TOKENS
}
CSS_STRINGS = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"")
THREAD_EMPTY_GEOMETRY = {
    "margin": "auto",
    "display": "flex",
    "flex-direction": "column",
    "gap": "12px",
    "align-items": "center",
    "padding": "40px",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    index = opening + 1
    while index < end:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _split_selectors(prelude: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    for index, char in enumerate(prelude):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("CSS selector 括号不匹配")
        elif char == "," and depth == 0:
            parts.append(prelude[start:index].strip())
            start = index + 1
    if depth != 0:
        raise ValueError("CSS selector 括号不匹配")
    parts.append(prelude[start:].strip())
    return parts


def _parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = _strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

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
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).lower()
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError("不允许的媒体条件：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                result.extend((selector, body, contexts) for selector in selectors)
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def _legacy_rules(css: str) -> list[tuple[str, str]]:
    cleaned = _strip_comments(css)
    rules: list[tuple[str, str]] = []

    def walk(start: int, end: int) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                return
            prefix = cleaned[cursor:opening]
            semicolon = prefix.rfind(";")
            if semicolon >= 0:
                cursor += semicolon + 1
                prefix = cleaned[cursor:opening]
            prelude = prefix.strip()
            if not prelude:
                cursor = opening + 1
                continue
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("旧样式 CSS 花括号不完整")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                rules.append((prelude, body))
                if "{" in body or "}" in body:
                    walk(opening + 1, closing)
            cursor = closing + 1

    walk(0, len(cleaned))
    return rules


def _selector_targets_legacy_empty(selector: str) -> bool:
    if any(pattern.search(selector) for pattern in LEGACY_CLASS_ATTRIBUTES.values()):
        return True
    without_strings = CSS_STRINGS.sub("", selector)
    return any(pattern.search(without_strings) for pattern in LEGACY_CLASS_TOKENS.values())


def _legacy_property_matches(name: str) -> bool:
    return any(name == root or name.startswith(root + "-") for root in LEGACY_PROPERTY_ROOTS)


def _legacy_cascade_errors(css: str) -> list[str]:
    errors: list[str] = []
    for prelude, body in _legacy_rules(css):
        offending = [
            selector for selector in _split_selectors(prelude)
            if _selector_targets_legacy_empty(selector)
        ]
        if not offending:
            continue
        properties = {
            declaration.split(":", 1)[0].strip().lower()
            for declaration in body.split(";")
            if ":" in declaration
        }
        forbidden = sorted(name for name in properties if name and _legacy_property_matches(name))
        if forbidden or offending:
            suffix = ", ".join(forbidden) if forbidden else "selector"
            errors.append(f"{', '.join(offending)} -> {suffix}")
    return errors


def _declarations(body: str) -> dict[str, str]:
    return {
        declaration.split(":", 1)[0].strip().lower(): declaration.split(":", 1)[1].strip()
        for declaration in body.split(";")
        if ":" in declaration
    }


def _thread_empty_geometry_errors(css: str) -> list[str]:
    errors: list[str] = []
    try:
        rules = _parse_rules(css)
    except ValueError:
        return []
    roots = [(body, contexts) for selector, body, contexts in rules if selector == SCOPE and not contexts]
    if len(roots) != 1:
        return ["基础 root 规则数量异常"]
    declarations = _declarations(roots[0][0])
    for name, value in THREAD_EMPTY_GEOMETRY.items():
        if declarations.get(name) != value:
            errors.append(f"缺少或错误的 {name}: {value}")
    base_index = next((index for index, (selector, _, contexts) in enumerate(rules) if selector == SCOPE and not contexts), -1)
    narrow_index = next((index for index, (_, _, contexts) in enumerate(rules) if "@media (max-width: 640px)" in contexts), -1)
    reduced_index = next((index for index, (_, _, contexts) in enumerate(rules) if "@media (prefers-reduced-motion: reduce)" in contexts), -1)
    if narrow_index <= base_index:
        errors.append("640px 覆盖必须位于基础 root 规则之后")
    if reduced_index <= base_index:
        errors.append("reduced-motion 规则必须位于基础 root 规则之后")
    return errors


def _token_errors(css: str) -> list[str]:
    return [
        token for token in re.findall(r"var\(\s*(--[\w-]+)", css)
        if not token.startswith("--cpui-")
    ]


def _style_errors(css: str) -> list[str]:
    cleaned = _strip_comments(css)
    errors: list[str] = []
    try:
        rules = _parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    if not rules:
        errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    zero = r"[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b"
    if re.search(rf"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)\s*:\s*[^;{{}}]*?\b{zero}|(?:transition|animation)(?:-duration|-delay)\s*:\s*{zero}", cleaned, re.I):
        errors.append("无效动效时长")
    for selector, body, contexts in rules:
        declarations = [item.strip() for item in body.split(";") if item.strip()]
        motion = any(re.match(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", item, re.I) for item in declarations)
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        if motion and not reduced:
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in rules
                if selector == candidate_selector
                and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", body, re.I) for body in overrides):
                errors.append("动效规则未限定 reduced-motion")
        for declaration in declarations:
            if ":" not in declaration:
                errors.append("CSS 声明格式无效")
                continue
            _, value = declaration.split(":", 1)
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms")
    return errors


def _extract_empty_block(child: str, marker: str) -> str:
    if child.count(marker) != 1:
        raise ValueError("空态 marker 必须唯一：" + marker)
    start = child.index(marker)
    depth = 0
    tag_pattern = re.compile(r"</?div\b[^>]*>", re.I)
    for match in tag_pattern.finditer(child, start):
        if match.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                return child[start:match.end()]
        else:
            depth += 1
    raise ValueError("空态 JSX 区块未闭合")


def _inject_empty_runtime(child: str, marker: str, mutation: str) -> str:
    if child.count(marker) != 1:
        raise ValueError("空态 marker 必须唯一：" + marker)
    return child.replace(marker, marker + mutation, 1)


def _replace_in_block(child: str, marker: str, old: str, new: str, label: str) -> str:
    block = _extract_empty_block(child, marker)
    if block.count(old) != 1:
        raise ValueError("变异基线不唯一：" + label)
    return child.replace(block, block.replace(old, new, 1), 1)


def _child_contract(child: str) -> tuple[str, str]:
    loading = _extract_empty_block(child, LOADING_MARKER)
    empty = _extract_empty_block(child, EMPTY_MARKER)
    if child.count("export interface ConversationEmptyStateProps") != 1:
        raise ValueError("空态 props 接口必须唯一")
    if child.count("loading: boolean") != 1:
        raise ValueError("空态 loading props 类型缺失或重复")
    if child.count("export function ConversationEmptyState({ loading }: ConversationEmptyStateProps)") != 1:
        raise ValueError("空态组件签名缺失或重复")
    for label, block in (("加载态", loading), ("空态", empty)):
        if block.count("<IconSparkles size={25} />") != 1:
            raise ValueError(label + "图标契约缺失")
        if block.count("<p>") != 1 or block.count("</p>") != 1:
            raise ValueError(label + " p 直接子级契约缺失")
        if block.count("<span>") != 1 or block.count("</span>") != 1:
            raise ValueError(label + " span 直接子级契约缺失")
        if "role=" in block or "aria-" in block:
            raise ValueError(label + "不得新增 role/ARIA")
    if "正在加载会话历史" not in loading or "读取完成前不会把会话显示为空。" not in loading:
        raise ValueError("加载态文案契约缺失")
    if "开始这个聊天" not in empty or "在下方输入你的招聘任务。" not in empty:
        raise ValueError("空态文案契约缺失")
    if _runtime_errors(loading + empty):
        raise ValueError("空态组件不得包含 runtime 能力")
    return loading, empty


def _runtime_errors(markup: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, markup, re.I)]


def _assert_rejected(css: str, label: str, expected: str) -> None:
    errors = _style_errors(css)
    if not any(expected in error for error in errors):
        raise ValueError(f"变异未命中目标诊断：{label}；诊断={errors}")


def _assert_geometry_rejected(css: str, label: str) -> None:
    errors = _thread_empty_geometry_errors(css)
    if not errors:
        raise ValueError(f"几何变异未命中目标诊断：{label}")


def _assert_token_rejected(css: str, label: str) -> None:
    errors = _token_errors(css)
    if not errors:
        raise ValueError(f"token 变异未命中目标诊断：{label}")


def _replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) != 1:
        raise ValueError("变异基线不唯一：" + label)
    return source.replace(old, new, 1)


def main() -> int:
    try:
        component = _read(COMPONENT)
        child = _read(CHILD)
        loading_markup, empty_markup = _child_contract(child)
        style = _read(STYLE)
        app_style = _read(APP_STYLE)
        legacy_style = _read(LEGACY_STYLE)
        docs = _read(DOCS)
        structures = 0
        structures += _expect(component.count('import "../styles/thread-empty.css";') == 1, "样式导入必须唯一")
        structures += _expect(component.count('import { ConversationEmptyState } from "../components/ConversationEmptyState";') == 1, "空态组件导入必须唯一")
        structures += _expect(component.count('<ConversationEmptyState loading={loadingHistory} />') == 1, "空态组件挂载必须唯一")
        structures += _expect('{!messages.length && !running && <ConversationEmptyState loading={loadingHistory} />}' in component, "空态门禁缺失")
        structures += _expect(LOADING_MARKER not in component and EMPTY_MARKER not in component, "父层不得残留空态 inline JSX")
        structures += _expect(child.count(LOADING_MARKER) == 1 and child.count(EMPTY_MARKER) == 1, "子组件空态 marker 必须唯一")
        structures += _expect(len(_parse_rules(style)) == 9, "空态视觉规则数量异常")
        structures += _expect(not _thread_empty_geometry_errors(style), "空态基础几何或规则顺序异常：" + "；".join(_thread_empty_geometry_errors(style)))
        structures += _expect(all(token in style for token in ("--cpui-muted", "--cpui-foreground", "--cpui-accent", "--cpui-space-5")), "CPUI token 不完整")
        structures += _expect(not _token_errors(style), "样式只能使用 CPUI token：" + ", ".join(_token_errors(style)))
        structures += _expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += _expect(not _style_errors(style), "样式存在安全边界问题")
        legacy_problems = [
            f"app.css: {problem}" for problem in _legacy_cascade_errors(app_style)
        ] + [
            f"replica.css: {problem}" for problem in _legacy_cascade_errors(legacy_style)
        ]
        structures += _expect(
            not legacy_problems,
            "app.css / replica.css 不得保留 ThreadEmpty 旧级联声明：" + "；".join(legacy_problems),
        )
        behaviors = 0
        behaviors += _expect("loadingHistory" in component and "!messages.length && !running" in component, "加载态优先分支缺失")
        behaviors += _expect("读取完成前不会把会话显示为空。" in loading_markup, "加载态文案缺失")
        behaviors += _expect("开始这个聊天" in empty_markup and "在下方输入你的招聘任务。" in empty_markup, "空态引导文案缺失")
        behaviors += _expect("!messages.length && !running" in component, "运行中空态保护缺失")
        behaviors += _expect(not _runtime_errors(loading_markup + empty_markup), "空态 JSX 包含危险 runtime 能力")
        behaviors += _expect("check_thread_empty_visual.py" in docs, "技术参考缺少 guard 说明")
        semantic_mutations = (
            (_replace_once(child, "loading: boolean", "loading: string", "loading props 类型"), "loading props 类型"),
            (_replace_once(child, LOADING_MARKER, LOADING_MARKER.replace("conversation-loading", "conversation-loading-evil"), "加载态 marker"), "加载态 marker"),
            (_replace_in_block(child, LOADING_MARKER, "<IconSparkles size={25} />", "<IconSparkles size={24} />", "图标尺寸"), "图标尺寸"),
            (_replace_in_block(child, LOADING_MARKER, "<p>", "<div>", "p 元素"), "p 元素"),
            (_replace_in_block(child, LOADING_MARKER, "<span>", "<div>", "span 元素"), "span 元素"),
            (_replace_in_block(child, LOADING_MARKER, "正在加载会话历史", "加载中", "加载态文案"), "加载态文案"),
            (_inject_empty_runtime(child, LOADING_MARKER, "{useMemo(() => 1, [])}"), "hook"),
            (_inject_empty_runtime(child, LOADING_MARKER, " onClick={() => undefined}"), "event"),
            (_inject_empty_runtime(child, LOADING_MARKER, "{useRef(null)}"), "ref"),
        )
        for mutated, label in semantic_mutations:
            try:
                _child_contract(mutated)
            except ValueError:
                behaviors += 1
            else:
                raise ValueError("空态语义 mutation 未拒绝：" + label)
        mutations = (
            (style + "\n@media (orientation: portrait) { .thread-empty-surface { color: var(--cpui-muted); } }", "任意媒体条件", "不允许的媒体条件"),
            (_replace_once(style, ".thread-empty-surface > p {", ".thread-empty-surface body {", "宽泛元素"), "宽泛元素", "越界或未登记 selector"),
            (_replace_once(style, ".thread-empty-surface > p {", ".thread-empty-surface-evil > p {", "恶意前缀"), "恶意前缀", "越界或未登记 selector"),
            (_replace_once(style, ".thread-empty-surface > p {", ".thread-empty-surface * {", "通配后代"), "通配后代", "越界或未登记 selector"),
            (style + "\n.thread-empty-surface { & body { color: var(--cpui-muted); } }", "嵌套 CSS", "禁止嵌套 CSS"),
            (_replace_once(style, "color: var(--cpui-foreground);", "color: rebeccapurple;", "命名颜色"), "命名颜色", "硬编码命名颜色"),
            (_replace_once(style, "animation-duration: 0.01ms;", "animation: spin 0ms linear;", "0ms shorthand"), "0ms shorthand", "无效动效时长"),
            (_replace_once(style, "animation-duration: 0.01ms;", "animation-duration: 0s;", "0s duration"), "0s duration", "无效动效时长"),
            (_replace_once(style, "color: var(--cpui-foreground);", "color: rgb(0, 0, 0);", "RGB color"), "RGB color", "硬编码颜色"),
            (_replace_once(style, "color: var(--cpui-foreground);", "color: var(--cpui-foreground) !IMPORTANT;", "important"), "important", "外部资源或 important"),
            (_replace_once(style, "color: var(--cpui-foreground);", "color: var(--cpui-foreground); background: URL(https://example.test/a);", "URL"), "URL", "外部资源或 important"),
        )
        for mutated, label, expected in mutations:
            _assert_rejected(mutated, label, expected)
            behaviors += 1
        _assert_geometry_rejected(
            _replace_once(style, "  gap: 12px;", "", "根节点 gap"),
            "删除根节点 gap",
        )
        behaviors += 1
        _assert_token_rejected(
            _replace_once(
                style,
                "  color: var(--cpui-foreground);",
                "  color: var(--text-faint);",
                "旧主题 token",
            ),
            "旧主题 token",
        )
        behaviors += 1
        legacy_mutations = (
            (legacy_style + "\n.shell .conversation-empty { color: var(--text-faint); }", True, "祖先 selector"),
            (legacy_style + "\n.other, .conversation-empty { padding: 40px; }", True, "混合 comma selector"),
            (legacy_style + "\n.conversation-empty { border: 1px solid var(--border-color); }", True, "border shorthand"),
            (legacy_style + "\n.conversation-empty { display: flex; flex-direction: column; }", True, "几何声明"),
            (legacy_style + "\n@media (max-width: 640px) { .conversation-empty { margin: auto; } }", True, "媒体内嵌套规则"),
            (app_style + "\n.conversation-empty[class~=\"conversation-empty\"] { gap: 12px; }", True, "属性 selector"),
            (legacy_style + "\n.conversation-empty-extra { color: red; }", False, "相似 class 不误报"),
            (legacy_style + "\n.other[data-label=\".conversation-empty\"] { color: red; }", False, "属性值不误报"),
        )
        for mutated, should_reject, label in legacy_mutations:
            detected = bool(_legacy_cascade_errors(mutated))
            if should_reject:
                behaviors += _expect(detected, "旧级联 mutation 未拒绝：" + label)
            else:
                behaviors += _expect(not detected, "旧级联边界误报：" + label)
        for mutation, label in (
            ("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "IPC bridge"),
            ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"),
            ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"),
            ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import"),
            ("dangerouslySetInnerHTML", "raw HTML"),
        ):
            loading_mutated = _inject_empty_runtime(child, LOADING_MARKER, mutation)
            empty_mutated = _inject_empty_runtime(child, EMPTY_MARKER, mutation)
            if not _runtime_errors(_extract_empty_block(loading_mutated, LOADING_MARKER)) or not _runtime_errors(_extract_empty_block(empty_mutated, EMPTY_MARKER)):
                raise ValueError("runtime mutation 未拒绝：" + label)
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"ThreadEmpty visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ThreadEmpty visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
