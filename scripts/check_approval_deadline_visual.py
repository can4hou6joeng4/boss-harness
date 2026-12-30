#!/usr/bin/env python3
"""核对审批倒计时的 CPUI scoped 视觉边界。"""
from __future__ import annotations
from pathlib import Path
import re
import sys
ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ApprovalDeadline.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/approval-deadline.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".approval-deadline-surface"
ALLOWED = frozenset((SCOPE, SCOPE + ".is-soon", SCOPE + ".is-expired"))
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
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())
MOTION_PROPERTY = re.compile(r"^(?:transition(?:-[a-z-]+)?|animation(?:-[a-z-]+)?)$", re.I)
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(", re.I), "fetch"),
    (re.compile(r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I), "HTML injection"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), "DOM query"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\(", re.I), "network socket"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
)
def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")
def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)
def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1
def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if contexts: raise ValueError("不允许嵌套 at-rule：" + prelude)
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I): raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (prelude,))
            else:
                selectors = tuple(part.strip() for part in prelude.split(","))
                if any(selector not in ALLOWED for selector in selectors): raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                rules.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return rules
def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: rules = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not rules: errors.append("缺少样式规则")
    if chr(92) in cleaned: errors.append("CSS identifier escape 不允许")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    reduced_duration = False
    for _, body, contexts in rules:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            property_name, value = declaration.split(":", 1)
            property_name, value = property_name.strip(), value.strip()
            if MOTION_PROPERTY.fullmatch(property_name) and not reduced:
                errors.append("动效规则未限定 reduced-motion")
            if property_name.lower() == "transition-duration" and re.fullmatch(r"0\.01ms", value, re.I):
                if not reduced: errors.append("0.01ms 必须位于 reduced-motion")
                else: reduced_duration = True
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if set(re.findall(r"(?<![-\w])([a-z]+)(?![-\w])", value, re.I)) & NAMED_COLORS: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts): errors.append("缺少 reduced-motion")
    if not reduced_duration: errors.append("缺少 reduced-motion 0.01ms")
    return errors
def runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]
def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1
def reject(style: str, expected: str, label: str) -> None:
    diagnostics = style_errors(style)
    if not any(expected in diagnostic for diagnostic in diagnostics): raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={diagnostics}")
def declaration_value(style: str, selector: str, property_name: str) -> str | None:
    matches = [body for rule_selector, body, contexts in parse_rules(style) if rule_selector == selector and not contexts]
    values: list[str] = []
    for body in matches:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = declaration.split(":", 1)
            if name.strip().lower() == property_name:
                values.append(" ".join(value.split()))
    if len(values) > 1: raise ValueError("基础倒计时声明重复：" + property_name)
    return values[0] if values else None
def declaration_contract_errors(style: str) -> list[str]:
    try:
        actual = declaration_value(style, SCOPE, "font-variant-numeric")
    except ValueError as error:
        return [str(error)]
    if actual != "tabular-nums": return ["等宽数字声明快照不匹配"]
    return []
def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        structural = 0
        structural += expect(component.count('import "../styles/approval-deadline.css";') == 1, "样式导入必须唯一")
        structural += expect(component.count("approval-deadline approval-deadline-surface") == 1, "surface marker 缺失")
        structural += expect("approvalRemainingText(deadline, now)" in component and "approvalUrgency(deadline, now)" in component, "倒计时逻辑缺失")
        structural += expect(len(parse_rules(style)) == 5, "视觉规则数量异常")
        structural += expect(all(token in style for token in ("--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-space-1")), "CPUI token 不完整")
        structural += expect("min-width: 0;" in style and "white-space: normal;" in style, "窄窗倒计时必须允许收缩和换行")
        structural += expect(not declaration_contract_errors(style), "等宽数字声明快照发生漂移")
        structural += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        behavior = 0
        behavior += expect("is-soon" in style and "is-expired" in style and "is-${urgency}" in component, "紧急等级 class 缺失")
        behavior += expect("urgency === \"unknown\"" in component and "return null" in component, "未知期限处理缺失")
        behavior += expect(not runtime_diagnostics(component), "组件存在危险 runtime 能力")
        behavior += expect("check_approval_deadline_visual.py" in docs and "审批卡倒计时" in docs, "技术参考缺少 visual guard 说明")
        mutations = (
            (style.replace(SCOPE + " {", SCOPE + ", body {", 1), "越界或未登记 selector", "逗号外部 selector"),
            (style.replace(SCOPE + " {", SCOPE + "-evil {", 1), "越界或未登记 selector", "恶意前缀"),
            (style.replace("@media (max-width: 640px) {", "@media (orientation: portrait) {", 1), "不允许的 at-rule", "越界 media"),
            (style.replace("@media (max-width: 640px) {", "@media (max-width: 640px) {\n  @media (prefers-reduced-motion: reduce) {", 1).replace("  }\n}\n\n@media (prefers-reduced-motion: reduce)", "  }\n  }\n}\n\n@media (prefers-reduced-motion: reduce)", 1), "不允许嵌套 at-rule", "nested media"),
            (style.replace("color: var(--cpui-muted);", "color: rgb(0,0,0);", 1), "硬编码颜色", "RGB color"),
            (style.replace("color: var(--cpui-warning);", "color: rebeccapurple;", 1), "硬编码命名颜色", "named color"),
            (style.replace("color: var(--cpui-warning);", "color: darkred;", 1), "硬编码命名颜色", "complete named color list"),
            (style.replace("color: var(--cpui-muted);", "color: r\\65 d;", 1), "CSS identifier escape 不允许", "escaped named color"),
            (style.replace("white-space: nowrap;", "white-space: nowrap;\n  transition-property: color;", 1), "动效规则未限定 reduced-motion", "motion property outside reduced motion"),
            (style.replace("white-space: nowrap;", "white-space: nowrap;\n  transition-duration: 0.01ms;", 1), "0.01ms 必须位于 reduced-motion", "zero motion duration outside reduced motion"),
            (style.replace("transition-duration: 0.01ms;", "transition: none;", 1), "无效动效时长", "transition none"),
            (style.replace("transition-duration: 0.01ms;", "transition-duration: 0ms;", 1), "无效动效时长", "zero duration"),
            (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "外部资源或 important", "important"),
            (style.replace("color: var(--cpui-muted);", "color: URL(https://example.test/a);", 1), "外部资源或 important", "URL"),
            (style.replace(SCOPE + ".is-soon { color: var(--cpui-warning); }", SCOPE + ".is-soon { & body { color: var(--cpui-warning); } }", 1), "CSS 规则体包含嵌套区块", "nested CSS"),
        )
        for mutation, expected, label in mutations:
            reject(mutation, expected, label); behavior += 1
        for replacement, label in (("", "deletion"), ("font-variant-numeric: proportional-nums;", "value change")):
            mutated = re.sub(r"(?m)(^|;)\s*font-variant-numeric\s*:\s*[^;]+;?", replacement, style, count=1)
            if mutated == style or not declaration_contract_errors(mutated):
                raise ValueError("等宽数字声明 mutation 未触发守卫：" + label)
            behavior += 1
        for injected, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("document.querySelector(\"x\")", "DOM query"), ("eval(\"x\")", "eval")):
            behavior += expect(bool(runtime_diagnostics(component + injected)), "runtime mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print("Approval deadline visual 检查失败：" + str(error), file=sys.stderr); return 1
    print(f"Approval deadline visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0
if __name__ == "__main__": raise SystemExit(main())
