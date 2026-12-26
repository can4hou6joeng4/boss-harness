#!/usr/bin/env python3
"""核对 QuestionCard 的 CPUI 作用域、动效边界与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/question-card.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".question-card-surface"
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " > .question-prompt",
    SCOPE + " > .question-options-row",
    SCOPE + " > .question-options-row > .question-opt-btn",
    SCOPE + " > .question-options-row > .question-opt-btn:hover",
    SCOPE + " > .question-options-row > .question-opt-btn.picked",
    SCOPE + " > .question-options-row > .question-opt-btn:disabled",
    SCOPE + " > .question-options-row > .question-opt-btn:disabled:hover",
    SCOPE + " > .question-options-row > .question-opt-btn.picked:disabled:hover",
    SCOPE + " > .question-options-row > .question-opt-btn:focus-visible",
    SCOPE + " > .question-actions",
    SCOPE + " > .question-actions:empty",
    SCOPE + " > .question-status",
    SCOPE + " > .question-status.is-submitted",
    SCOPE + " > .question-status.is-error",
    SCOPE + " > .question-status:focus-visible",
))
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
    "lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid "
    "mediumpurple mediumseagreen mediumslateblue mediumspringgreen "
    "mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite "
    "navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple "
    "rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell "
    "sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan "
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen"
).split())
RUNTIME_PATTERNS = (
    r"\bfetch\s*\(", r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke",
    r"\b(?:localStorage|sessionStorage)\b", r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"\bpostMessage\s*\(", r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)",
    r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", r"\b(?:WebSocket|EventSource)\s*\(",
    r"\b(?:eval|Function)\s*\(|\bimport\s*\(",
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
    result: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char in "([{": depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0: raise ValueError("selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(buffer).strip()); buffer = []
        else:
            buffer.append(char)
    if depth: raise ValueError("selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    parsed: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            depth = 1; closing = opening + 1
            while closing < end and depth:
                if cleaned[closing] == "{": depth += 1
                elif cleaned[closing] == "}": depth -= 1
                closing += 1
            if depth: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip(); body = cleaned[opening + 1:closing - 1]
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError("不允许的 at-rule：" + prelude)
                if contexts:
                    raise ValueError("不允许嵌套 at-rule：" + prelude)
                walk(opening + 1, closing - 1, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                parsed.append((prelude, body, contexts))
            cursor = closing
    walk(0, len(cleaned), ())
    return parsed

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if "\\" in cleaned: errors.append("CSS 转义不允许")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"--btn-[\w-]+", cleaned): errors.append("旧按钮颜色令牌")
    declarations_by_rule: list[tuple[list[str], list[tuple[str, str]], bool]] = []
    for selector, body, contexts in parsed:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        declarations: list[tuple[str, str]] = []
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            property_name, value = declaration.split(":", 1)
            property_name, value = property_name.strip().lower(), value.strip()
            declarations.append((property_name, value))
            motion_property = property_name == "transition" or property_name.startswith("transition-") or property_name == "animation" or property_name.startswith("animation-")
            if property_name in ("transition", "animation") and re.search(r"\bnone\b|(?:^|[\s,])[-+]?(?:0+(?:\.0+)?|\.0+)(?:s|ms)\b", value, re.I):
                errors.append("无效动效时长")
            if property_name in ("transition-duration", "transition-delay", "animation-duration", "animation-delay") and re.search(r"^[-+]?(?:0+(?:\.0+)?|\.0+)(?:s|ms)$", value, re.I):
                errors.append("无效动效时长")
            if reduced and property_name in ("transition-duration", "animation-duration") and value.lower() != "0.01ms":
                errors.append("reduced-motion 时长必须为 0.01ms")
            if not reduced and property_name in ("transition-duration", "animation-duration") and value.lower() == "0.01ms":
                errors.append("0.01ms 只能位于 reduced-motion")
            if reduced and property_name == "animation-iteration-count" and value != "1":
                errors.append("reduced-motion animation iteration 必须为 1")
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if set(re.findall(r"(?<![-\w])([a-z]+)(?![-\w])", value, re.I)) & NAMED_COLORS: errors.append("硬编码命名颜色")
        declarations_by_rule.append((split_selectors(selector), declarations, reduced))
    reduced_rules = [(selectors, declarations) for selectors, declarations, reduced in declarations_by_rule if reduced]
    for selectors, declarations, reduced in declarations_by_rule:
        if reduced: continue
        for property_name, _ in declarations:
            if not (property_name == "transition" or property_name.startswith("transition-") or property_name == "animation" or property_name.startswith("animation-")): continue
            duration_name = "animation-duration" if property_name == "animation" or property_name.startswith("animation-") else "transition-duration"
            if not any(set(selectors).intersection(reduced_selectors) and any(name == duration_name and value.lower() == "0.01ms" for name, value in reduced_declarations) for reduced_selectors, reduced_declarations in reduced_rules):
                errors.append("动效规则缺少同 selector 的 reduced-motion 覆盖")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not any(name in ("transition-duration", "animation-duration") and value.lower() == "0.01ms" for _, declarations in reduced_rules for name, value in declarations): errors.append("缺少 reduced-motion 0.01ms")
    return errors

def runtime_errors(source: str) -> list[str]:
    errors = [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]
    query_pattern = re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*(?:<[^>]*>)?\s*\(", re.I)
    query_matches = list(query_pattern.finditer(source))
    allowed_query = ".querySelectorAll<HTMLButtonElement>('[role=\"radio\"]')"
    if query_matches and (len(query_matches) != 1 or source.count(allowed_query) != 1):
        errors.append("unapproved DOM query")
    return errors

def reject(style: str, expected: str, label: str) -> None:
    diagnostics = style_errors(style)
    if not any(expected in diagnostic for diagnostic in diagnostics): raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={diagnostics}")

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/question-card.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="question-card question-card-surface"') == 1, "surface marker 必须唯一")
        structures += expect(len(parse_rules(style)) >= 15, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        behaviors = 0
        contracts = (
            ("questionRadioTabIndex(index, picked.indexOf(option), question.options.length)" in component, "roving tabindex"),
            ("questionOptionStep(index, question.options.length, event.key)" in component, "键盘步进"),
            ('role={allowMultiple ? "group" : "radiogroup"}' in component and 'aria-pressed={allowMultiple ? isPicked : undefined}' in component, "单多选语义"),
            ('role={failed ? "alert" : "status"}' in component and 'aria-live={failed ? "assertive" : "polite"}' in component, "状态播报"),
            ("questionFocusTarget(effectiveStatus, previous, activeState)" in component and "statusRef.current?.focus" in component and "submitRef.current?.focus" in component, "焦点接管"),
            ("disabled={submitDisabled}" in component and "aria-busy={submitting || undefined}" in component, "提交状态"),
            (not runtime_errors(component), "组件不得新增 runtime 能力"),
            ("check_question_card_visual.py" in docs, "技术文档缺少 guard"),
        )
        for condition, label in contracts: behaviors += expect(condition, label + "契约缺失")
        mutations = (
            (style.replace(SCOPE + " {", SCOPE + ", body {", 1), "越界或未登记 selector", "逗号外部 selector"),
            (style.replace(SCOPE + " {", SCOPE + "-evil {", 1), "越界或未登记 selector", "恶意前缀"),
            (style.replace(SCOPE + " > .question-prompt {", SCOPE + " > body {", 1), "越界或未登记 selector", "宽泛后代"),
            (style.replace("@media (max-width: 640px) {", "@media (orientation: portrait) {", 1), "不允许的 at-rule", "越界 media"),
            (style.replace("color: var(--cpui-muted);", "color: rgb(0,0,0);", 1), "硬编码颜色", "RGB color"),
            (style.replace("color: var(--cpui-muted);", "color: rebeccapurple;", 1), "硬编码命名颜色", "named color"),
            (style.replace("color: var(--cpui-muted);", "color: cornflowerblue;", 1), "硬编码命名颜色", "expanded named color"),
            (style.replace("transition-duration: 0.01ms;", "transition: none;", 1), "无效动效时长", "transition none"),
            (style.replace("transition-duration: 0.01ms;", "transition-duration: 0ms;", 1), "无效动效时长", "zero duration"),
            (style.replace(SCOPE + " > .question-prompt {", SCOPE + " > .question-prompt {\n  transition-property: opacity;", 1), "动效规则缺少同 selector 的 reduced-motion 覆盖", "transition-property without reduced override"),
            (style.replace(SCOPE + " > .question-prompt {", SCOPE + " > .question-prompt {\n  animation-name: pulse;", 1), "动效规则缺少同 selector 的 reduced-motion 覆盖", "animation-name without reduced override"),
            (style.replace(SCOPE + " > .question-prompt {", SCOPE + " > .question-prompt {\n  transition-duration: 0.01ms;", 1), "0.01ms 只能位于 reduced-motion", "reduced duration outside media"),
            (style.replace("color: var(--cpui-muted);", "color: r\\65 d;", 1), "CSS 转义不允许", "escaped named color"),
            (style.replace("color: var(--cpui-muted);", "color: darkred;", 1), "硬编码命名颜色", "dark named color"),
            (style.replace("color: var(--cpui-muted);", "color: var(--btn-primary-text);", 1), "旧按钮颜色令牌", "old button token"),
            (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "外部资源或 important", "important"),
            (style.replace("color: var(--cpui-muted);", "color: URL(https://example.test/a);", 1), "外部资源或 important", "URL"),
            (style.replace(SCOPE + " > .question-prompt {", SCOPE + " { & body {", 1), "CSS 花括号不完整", "nested CSS"),
        )
        for mutation, expected, label in mutations: reject(mutation, expected, label); behaviors += 1
        for injected, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(runtime_errors(component + injected), "runtime mutation 未拒绝：" + label)
        behaviors += expect(not runtime_errors(component), "既有 roving-focus 查询应明确允许")
        behaviors += expect(bool(runtime_errors(component + "\nparent.querySelectorAll<HTMLButtonElement>('button')")), "泛型 DOM 查询变异未拒绝")
    except (OSError, ValueError) as error:
        print("QuestionCard visual 检查失败：" + str(error), file=sys.stderr); return 1
    print(f"QuestionCard visual: {structures} structural checks, {behaviors} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
