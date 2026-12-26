#!/usr/bin/env python3
"""核对首页 starter prompt 建议卡的 CPUI scoped 视觉切片。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/HomeView.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/home-starter-prompts.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.home-screen[data-screen-label="新聊天"] .starter-prompts'
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 1399px)",
    "@media (max-width: 1199px)",
    "@media (max-width: 899px)",
    "@media (max-width: 699px)",
    "@media (max-height: 680px)",
    "@media (prefers-reduced-motion: reduce)",
))
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " > button",
    SCOPE + " > button:hover",
    SCOPE + " > button:active",
    SCOPE + " > button:focus-visible",
    SCOPE + " > button > svg",
    SCOPE + " > button:hover > svg",
    SCOPE + " > button:focus-visible > svg",
    SCOPE + " > button > strong",
    SCOPE + " > button > span",
))
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def _split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(": depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0: raise ValueError("CSS selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if depth != 0: raise ValueError("CSS selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result

def _matching_brace(css: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if css[index] == "{": depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def _parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = _strip_comments(css)
    rules: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = _matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if contexts:
                    raise ValueError("禁止嵌套媒体条件")
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized.lower() not in {media.lower() for media in ALLOWED_MEDIA}:
                    raise ValueError("不允许的媒体条件：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if any(char in body for char in ("'", '"', "\\")):
                    raise ValueError("不支持 CSS 字符串或转义")
                if any("*" in selector for selector in selectors):
                    raise ValueError("禁止通配 selector")
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                rules.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return rules

def _rules(css: str) -> list[str]:
    return [selector for prelude, _, _ in _parse_rules(css) for selector in _split_selectors(prelude)]

def _style_errors(css: str) -> list[str]:
    cleaned = _strip_comments(css)
    try: rules = _parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not rules: errors.append("缺少 CSS 规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b", cleaned, re.I):
        errors.append("无效动效")
    for _, body, _ in rules:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS: errors.append("硬编码命名颜色")
            if re.search(r"\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", value, re.I) and re.search(r"(?:transition|animation)(?:-duration|-delay)?\s*:", declaration, re.I):
                errors.append("无效动效时长")
    motion_rules = [(prelude, body, contexts) for prelude, body, contexts in rules
        if re.search(r"\b(?:transition|animation)(?:-duration|-delay)?\s*:", body, re.I)]
    reduced_rules = [(selector, body) for prelude, body, contexts in rules
        if any("prefers-reduced-motion" in context for context in contexts)
        for selector in _split_selectors(prelude)]
    for prelude, body, contexts in motion_rules:
        if any("prefers-reduced-motion" in context for context in contexts): continue
        for selector in _split_selectors(prelude):
            matching = [candidate_body for candidate_selector, candidate_body in reduced_rules if candidate_selector == selector]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", candidate, re.I) for candidate in matching):
                errors.append("动效未受 reduced-motion 限制")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms")
    return errors

def _assert_rejected(css: str, label: str, expected: str) -> None:
    errors = _style_errors(css)
    if not any(expected in error for error in errors):
        raise ValueError("CSS mutation 未命中目标诊断：" + label + "；诊断=" + str(errors))

def _replace_once(css: str, old: str, new: str, label: str) -> str:
    if old not in css: raise ValueError("mutation 基线缺失：" + label)
    return css.replace(old, new, 1)

def _check_mutations(css: str) -> int:
    expect(not _style_errors(css), "当前样式不是合法 mutation 基线")
    mutations = (
        (
            _replace_once(css, SCOPE + " {", SCOPE + "-bypass {", "selector prefix"),
            "selector prefix",
            "selector",
        ),
        (
            _replace_once(css, SCOPE + " > button {", SCOPE + " button {", "broad descendant"),
            "broad descendant",
            "selector",
        ),
        (
            _replace_once(css, SCOPE + " > button > svg {", SCOPE + " > button > * {", "wildcard selector"),
            "wildcard selector",
            "selector",
        ),
        (
            _replace_once(css, "@media (max-width: 1199px)", "@media (max-width: 1200px)", "media condition"),
            "media condition",
            "媒体条件",
        ),
        (
            _replace_once(css, SCOPE + " > button {\n  min-width: 0;", SCOPE + " > button {\n  min-width: 0; &:hover { color: red; }", "nested rule"),
            "nested rule",
            "嵌套 CSS",
        ),
        (
            _replace_once(css, "gap: var(--cpui-space-3);", "gap: var(--cpui-space-3); background-image: url(https://example.invalid/x);", "external resource"),
            "external resource",
            "外部资源",
        ),
        (
            _replace_once(css, "gap: var(--cpui-space-3);", "gap: var(--cpui-space-3) !important;", "important declaration"),
            "important declaration",
            "important",
        ),
        (
            _replace_once(css, "gap: var(--cpui-space-3);", "gap: var(--cpui-space-3); color: #fff;", "hard-coded color"),
            "hard-coded color",
            "硬编码颜色",
        ),
        (
            _replace_once(css, "gap: var(--cpui-space-3);", "gap: var(--cpui-space-3); color: red;", "named color"),
            "named color",
            "硬编码命名颜色",
        ),
        (
            _replace_once(css, "gap: var(--cpui-space-3);", "gap: var(--cpui-space-3); color: rgb(1 2 3);", "functional color"),
            "functional color",
            "硬编码颜色",
        ),
        (
            _replace_once(css, "transition: border-color var(--cpui-motion-fast), background-color var(--cpui-motion-fast), box-shadow var(--cpui-motion-fast);", "transition: none;", "disabled motion"),
            "disabled motion",
            "无效动效",
        ),
        (
            _replace_once(css, "transition-duration: 0.01ms;", "transition-duration: 0ms;", "zero motion duration"),
            "zero motion duration",
            "无效动效时长",
        ),
        (
            _replace_once(css, "transition-duration: 0.01ms;", "", "missing reduced motion duration"),
            "missing reduced motion duration",
            "动效未受 reduced-motion 限制",
        ),
        (
            _replace_once(css, "@media (prefers-reduced-motion: reduce)", "@media (max-height: 680px)", "reduced motion guard"),
            "reduced motion guard",
            "reduced-motion",
        ),
    )
    for mutation, label, expected in mutations:
        _assert_rejected(mutation, label, expected)
    return len(mutations)

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        docs = read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/home-starter-prompts.css";') == 1, "样式导入必须唯一")
        structures += expect('<div className="home-screen home-surface" data-screen-label="新聊天">' in component, "首页根节点契约缺失")
        structures += expect('<div className="starter-prompts">' in component and 'key={item.title}' in component, "建议卡列表契约缺失")
        structures += expect('onClick={() => applySuggestion(item.prompt)}' in component and '<item.icon size={18} />' in component, "建议卡回调或图标缺失")
        structures += expect(all(fragment in component for fragment in ('data-home-suggestion-confirm', 'data-home-template-confirm', 'data-home-new-task-confirm', 'useInlineConfirmFocus')), "确认条或焦点契约缺失")
        structures += expect(all(token in style for token in ('--cpui-surface', '--cpui-border', '--cpui-foreground', '--cpui-muted', '--cpui-accent', '--cpui-focus-ring-color', '--cpui-motion-fast')), "CPUI token 不完整")
        structures += expect(all(marker in style for marker in ('@media (max-width: 1199px)', '@media (max-width: 899px)', '@media (max-width: 699px)', '@media (max-height: 680px)', '@media (prefers-reduced-motion: reduce)')), "响应式或 reduced-motion 断点缺失")
        structures += expect(len(_rules(style)) >= 15, "建议卡视觉规则不足")
        structures += expect(not _style_errors(style), "样式 CSS 守卫失败：" + "；".join(_style_errors(style)))
        structures += expect(_check_mutations(style) == 14, "CSS mutation matrix 不完整")
        behaviors = 0
        behaviors += expect(all(fragment in component for fragment in ('suggestionFillIntent(draftRef.current.text, prompt)', 'draftBusyNow()', 'withDraftText(previous, text)', 'ref.current?.focus()', 'role="alert"', 'disabled={draftBusy}')), "草稿确认/忙碌/焦点行为缺失")
        behaviors += expect(not re.search(r'(?:window\.boss|ipcRenderer|fetch\(|dangerouslySetInnerHTML|innerHTML)', component), "新增危险运行时能力")
        behaviors += expect(not re.search(r'@import\b|\burl\s*\(|!important|transition\s*:\s*none\b', style, re.I), "样式包含外部资源或无效动效")
        behaviors += expect(not re.search(r'#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(', style, re.I), "样式硬编码颜色")
        behaviors += expect(all(selector.startswith(SCOPE) for selector in _rules(style)), "样式越界选择器")
        behaviors += expect(':focus-visible' in style and 'outline:' in style, "焦点可见规则缺失")
        behaviors += expect('transition-duration: 0.01ms' in style, "reduced-motion 未使用近零时长")
        behaviors += expect('check_home_starter_prompts_visual.py' in docs and '首页建议卡' in docs, "技术参考缺少 visual guard 说明")
        behaviors += expect('grid-template-columns: minmax(0, 1fr)' in style, "窄窗未切换单列")
    except (OSError, ValueError) as error:
        print(f"首页建议卡视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"首页建议卡视觉边界一致：{structures} 项结构、{behaviors} 项行为")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
