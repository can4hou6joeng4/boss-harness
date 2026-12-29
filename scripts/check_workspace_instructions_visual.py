#!/usr/bin/env python3
"""核对工作区常驻说明 section 的 CPUI 纯视觉切片。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/workspace-instructions.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def _split_selectors(prelude: str) -> list[str]:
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
            continue
        buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors

_ALLOWED_SELECTORS = frozenset((
    ".workspace-instructions-section",
    ".workspace-instructions-section .page-section-head",
    ".workspace-instructions-section .page-section-title",
    ".workspace-instructions-section .subtle-button",
    ".workspace-instructions-section .subtle-button:hover:not(:disabled)",
    ".workspace-instructions-section .subtle-button:disabled",
    ".workspace-instructions-section .workspace-instructions-status",
    ".workspace-instructions-section .page-empty-note",
    ".workspace-instructions-section .page-tool-empty",
    ".workspace-instructions-section .workspace-instructions-status code",
    ".workspace-instructions-section [role=\"alert\"]",
    ".workspace-instructions-section > .context-panel-instructions-editor",
    ".workspace-instructions-section :is(button, textarea):focus-visible",
    ".workspace-instructions-section > .page-section-head",
    ".workspace-instructions-section > .context-panel-instructions-editor",
    ".workspace-instructions-section > .page-empty-note",
    ".workspace-instructions-section > .workspace-instructions-status",
    ".workspace-instructions-section > .page-tool-empty",
    ".workspace-pages-surface .workspace-instructions-section .page-section-head",
    ".workspace-pages-surface .workspace-instructions-section .page-section-title",
    ".workspace-pages-surface .workspace-instructions-section .workspace-instructions-status",
    ".workspace-pages-surface .workspace-instructions-section .page-empty-note",
    ".workspace-pages-surface .workspace-instructions-section .page-tool-empty",
    ".workspace-pages-surface .workspace-instructions-section > .page-section-head",
    ".workspace-pages-surface .workspace-instructions-section > .page-empty-note",
    ".workspace-pages-surface .workspace-instructions-section > .page-tool-empty",
))
_ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
_NAMED_COLORS = frozenset(
    (
        "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen"
    ).split()
)

def _matching_brace(css: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(css)):
        if css[index] == "{":
            depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def _rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    rules: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (css[cursor].isspace() or css[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = css.find("{", cursor, end)
            if opening < 0:
                if css[cursor:end].strip():
                    raise ValueError("样式存在未闭合内容")
                return
            closing = _matching_brace(css[:end], opening)
            if closing < 0 or closing > end:
                raise ValueError("样式花括号不匹配")
            prelude = css[cursor:opening].strip()
            body = css[opening + 1:closing]
            if prelude.startswith("@"):
                if prelude not in _ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                if contexts:
                    raise ValueError(f"发现嵌套媒体查询：{prelude}")
                walk(opening + 1, closing, contexts + (prelude,))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(selector not in _ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现未登记或未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(css), ())
    return rules

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _style_errors(style: str) -> list[str]:
    cleaned = _without_comments(style)
    try:
        rules = _rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not rules:
        errors.append("缺少样式规则")
    if "\\" in cleaned:
        errors.append("CSS identifier escape 不允许")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*[^;{}]*\bnone\b|(?:transition|animation)(?:-duration|-delay)?\s*:\s*[^;{}]*\b(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    color_function = re.compile(r"\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
    named_colors = _NAMED_COLORS
    reduced_duration_properties: set[str] = set()
    base_motion_selectors: set[str] = set()
    reduced_motion_selectors: set[str] = set()
    for selector, body, contexts in rules:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            property_name, value = declaration.split(":", 1)
            property_name = property_name.strip().lower()
            value = value.strip()
            if re.fullmatch(r"(?:transition|animation)(?:-[a-z-]+)?", property_name):
                if reduced:
                    if property_name.endswith("-duration") and value.lower() == "0.01ms":
                        reduced_motion_selectors.add(selector)
                else:
                    base_motion_selectors.add(selector)
                if property_name.endswith("-duration") and value.lower() != "0.01ms":
                    if reduced:
                        errors.append("减少动效时长必须为 0.01ms")
                if reduced and property_name in ("transition-duration", "animation-duration") and value.lower() == "0.01ms":
                    reduced_duration_properties.add(property_name)
            if re.search(r"#[0-9a-f]{3,8}\b", value, re.I) or color_function.search(value):
                errors.append("硬编码颜色")
            words = {word.lower() for word in re.findall(r"[a-z]+", value, re.I)}
            if words & named_colors:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts):
        errors.append("缺少 reduced-motion")
    if not base_motion_selectors <= reduced_motion_selectors:
        errors.append("动效规则未限定 reduced-motion：缺少同一 selector 覆盖")
    if reduced_duration_properties != {"transition-duration", "animation-duration"}:
        errors.append("缺少 0.01ms 动效约束")
    return errors

def _assert_rejected(style: str, expected: str, label: str) -> None:
    errors = _style_errors(style)
    if not any(expected in error for error in errors):
        raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={errors}")

def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "../styles/workspace-instructions.css";',
        'className="workspace-instructions-section"',
        'aria-labelledby="workspace-instructions-heading"',
        'id="workspace-instructions-heading"',
        'readWorkspaceInstructions()',
        'setReload(previous => previous + 1)',
        'data-instructions-edit',
        'shouldFocusInstructionsEntry',
        'WorkspaceInstructionsEditor',
        'onDirtyChange={reportDirty}',
        'onSavingChange={props.onSavingChange}',
        'role="alert"',
        '工作区常驻说明',
        '不改变工具权限、审批要求或只读限制',
    )
    count = sum(_expect(fragment in component, f"WorkspaceInstructionsSection 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".workspace-instructions-section") >= 14, "工作区说明 CSS 未保持完整作用域")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color")), "CSS 未使用完整 CPUI surface/focus token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect(".workspace-pages-surface .workspace-instructions-section .page-section-head" in style, "说明区 page-section-head 必须提高作用域 specificity")
    count += _expect(".workspace-pages-surface .workspace-instructions-section .page-section-title" in style, "说明区 page-section-title 必须提高作用域 specificity")
    count += _expect(".workspace-pages-surface .workspace-instructions-section .page-empty-note" in style, "说明区 page-empty-note 必须提高作用域 specificity")
    count += _expect(".workspace-pages-surface .workspace-instructions-section .page-tool-empty" in style, "说明区 page-tool-empty 必须提高作用域 specificity")
    count += _expect(not re.search(r"(?m)^\\.workspace-instructions-section \\.page-section-(?:head|title) \\{", style), "说明区 page-section 覆盖不得退回低 specificity")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留能力与连接状态", all(value in component for value in ("props.editable", "props.connected", "props.preview"))),
        ("保留读取和刷新链路", "readWorkspaceInstructions()" in component and "reload" in component),
        ("保留状态校验", all(value in component for value in ("workspaceInstructionStatusOf", "workspaceInstructionBytesOf", "workspaceInstructionDigestOf", "limitBytes"))),
        ("保留焦点回执", "closeFocus" in component and "shouldFocusInstructionsEntry" in component),
        ("保留编辑器回调", all(value in component for value in ("onClose={() =>", "onSaved={() =>", "onDirtyChange={reportDirty}", "onSavingChange={props.onSavingChange}"))),
        ("保留路径与状态投影", "生效文件：" in component and "STATUS_TEXT[info.status]" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", not re.search(r"@import\b|\burl\s*\(", style, re.I)),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(|(?<![-\w])(?:red|blue|green|yellow|orange|purple|black|white|rebeccapurple|aliceblue)\b", style, re.IGNORECASE)),
        ("不使用 important", "!important" not in style),
        ("减少动效保持可结算时长", "animation-duration: 0.01ms" in style and "transition-duration: 0.01ms" in style and not re.search(r"(?:transition|animation)\s*:\s*none\b|(?:duration|delay)\s*:\s*0s\b", style, re.I)),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", component)),
        ("不新增外部 URL 属性", not re.search(r"(?:href|src)=", component) and "data-instructions-edit" in component),
    )
    passed = sum(_expect(condition, message) for message, condition in checks)
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    _expect(len(rules) >= 14, "工作区说明 CSS 规则不足")
    _expect(not re.search(r"!\s*important", cleaned, re.I), "样式使用 important")
    _expect(not re.search(r"(?:transition|animation)\s*:\s*none\b", cleaned, re.I), "样式使用无效的 none 动效")
    _expect(not _style_errors(cleaned), "样式安全边界失败：" + str(_style_errors(cleaned)))
    baseline = (
        ".workspace-instructions-section .subtle-button { color: var(--cpui-muted); }\n"
        "@media (prefers-reduced-motion: reduce) { .workspace-instructions-section .subtle-button { transition-duration: 0.01ms; animation-duration: 0.01ms; } }"
    )
    _expect(not _style_errors(baseline), "mutation baseline 必须是合法样式")
    mutations = (
        (".workspace-instructions-section, body { color: var(--cpui-muted); }", "未登记或未作用域选择器", "逗号外部 selector"),
        (".workspace-instructions-section-evil .subtle-button { color: var(--cpui-muted); }", "未登记或未作用域选择器", "恶意前缀"),
        ("@media (min-width: 1px) { .workspace-instructions-section .subtle-button { color: var(--cpui-muted); } }", "不允许的 at-rule", "媒体条件越界"),
        ("@media (max-width: 640px) { @media (prefers-reduced-motion: reduce) { .workspace-instructions-section .subtle-button { color: var(--cpui-muted); } } }", "嵌套媒体查询", "嵌套媒体条件"),
        (".workspace-instructions-section .subtle-button * { color: var(--cpui-muted); }", "未登记或未作用域选择器", "通配后代"),
        (".workspace-instructions-section .subtle-button { color: hsl(0 0% 0%); }", "硬编码颜色", "hsl 颜色"),
        (".workspace-instructions-section .subtle-button { color: rebeccapurple; }", "硬编码命名颜色", "命名颜色"),
        (".workspace-instructions-section .subtle-button { color: cornflowerblue; }", "硬编码命名颜色", "扩展命名颜色"),
        (".workspace-instructions-section .subtle-button { color: darkred; }", "硬编码命名颜色", "完整命名颜色覆盖"),
        (".workspace-instructions-section .subtle-button { color: r\\65 d; }", "CSS identifier escape 不允许", "CSS escaped identifier"),
        (".workspace-instructions-section .subtle-button { transition: opacity 0s; }", "无效动效时长", "transition 0s"),
        (".workspace-instructions-section .subtle-button { animation: pulse 0ms; }", "无效动效时长", "animation 0ms"),
        (".workspace-instructions-section .subtle-button { transition: none; }", "无效动效时长", "transition none"),
        (".workspace-instructions-section .page-section-title { transition-property: opacity; }", "动效规则未限定 reduced-motion", "transition-property outside reduce"),
        (".workspace-instructions-section .page-section-title { animation-name: pulse; }", "动效规则未限定 reduced-motion", "animation-name outside reduce"),
        (".workspace-instructions-section .page-section-title { transition-duration: 0.01ms; }", "动效规则未限定 reduced-motion", "near-zero duration outside reduce"),
        (".workspace-instructions-section .page-section-title { transition-property: opacity; } @media (prefers-reduced-motion: reduce) { .workspace-instructions-section .subtle-button { transition-duration: 0.01ms; animation-duration: 0.01ms; } }", "动效规则未限定 reduced-motion", "base motion despite reduced block"),
        (".workspace-instructions-section .subtle-button { color: var(--cpui-muted) !IMPORTANT; }", "外部资源或 important", "important"),
        (".workspace-instructions-section .subtle-button { background: url(https://example.test/a); }", "外部资源或 important", "URL"),
    )
    for injection, expected, label in mutations:
        _assert_rejected(baseline + "\n" + injection, expected, label)
        passed += 1
    return passed + 4

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        replica = _read(REPLICA)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect(".workspace-instructions-status" not in replica, "replica.css 不得回流工作区说明状态块裸规则")
        _expect("font-size: 12px" in style, "工作区说明状态块必须保留 12px 字号")
        _expect("check_workspace_instructions_visual.py" in docs, "技术文档缺少工作区说明 visual guard 说明")
    except (OSError, ValueError) as error:
        print(f"WorkspaceInstructions visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"WorkspaceInstructions visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
