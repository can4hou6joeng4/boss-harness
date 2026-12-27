#!/usr/bin/env python3
from __future__ import annotations
from pathlib import Path
import re
import sys
ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/RightPanel.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/summary-panel.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
ROOT_SCOPE = ".summary-panel.summary-panel-surface"
SCOPE = ".summary-panel-surface"
ALLOWED = frozenset((ROOT_SCOPE, SCOPE, SCOPE + " .summary-panel-header", SCOPE + " .summary-panel-header > span", SCOPE + " .summary-diff-row", SCOPE + " .summary-diff-row > span", SCOPE + " .summary-diff-row b", SCOPE + " .summary-diff-row:disabled", SCOPE + " .diff-added", SCOPE + " .diff-deleted", SCOPE + " .summary-muted", SCOPE + " .summary-sources-heading", SCOPE + " .summary-source", SCOPE + " .summary-source > span:last-child", SCOPE + " .source-icon", SCOPE + " .summary-show-all", SCOPE + " .summary-details", SCOPE + " .summary-details > div", SCOPE + " .summary-details svg", SCOPE + " .summary-preview-label", SCOPE + " .titlebar-btn", SCOPE + " .titlebar-btn:focus-visible", SCOPE + " .summary-diff-row:focus-visible", SCOPE + " .summary-source:focus-visible", SCOPE + " .summary-show-all:focus-visible", ".ui-popover.ui-popover-portal.summary-panel-popover[data-popover]", ".ui-popover.ui-popover-portal.summary-panel-popover [role^=\"menuitem\"]:focus-visible", SCOPE + " .summary-diff-row", SCOPE + " .summary-source", SCOPE + " .summary-show-all"))
ALLOWED = ALLOWED | frozenset((".ui-popover.ui-popover-portal.summary-panel-popover[data-popover]", ".ui-popover.ui-popover-portal.summary-panel-popover [role^=\"menuitem\"]:focus-visible"))
ALLOWED = ALLOWED | frozenset((SCOPE + " .summary-show-all[aria-expanded=\"true\"] .summary-panel-chevron",))
ALLOWED = ALLOWED | frozenset((SCOPE + " .summary-diff-row:hover:not(:disabled)", SCOPE + " .summary-source:hover", SCOPE + " .summary-show-all:hover"))
NAMED = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen".split())
RUNTIME = (r"fetch\s*\(|\bXMLHttpRequest\b", r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke", r"(?:localStorage|sessionStorage)|document\.cookie", r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", r"postMessage\s*\(", r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", r"(?:querySelector|querySelectorAll|createElement)\s*\(", r"\b(?:WebSocket|EventSource)\s*\(", r"\b(?:eval|Function)\s*\(", r"\bimport\s*\(")
MOTION_PROPERTY = re.compile(r"^(?:transition|animation)(?:-[a-z-]+)?$", re.I)
MOTION_TIME = re.compile(r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:s|ms)\b", re.I)
MOTION_NONE = re.compile(r"^(?:transition|animation)\s*:\s*none(?:\s|$)", re.I)

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1
def strip_comments(css: str) -> str: return re.sub(r"/\*.*?\*/", "", css, flags=re.S)
def split_selectors(prelude: str) -> list[str]:
    result, buffer, depth = [], [], 0
    for char in prelude:
        if char == "(": depth += 1
        elif char == ")": depth -= 1
        if char == "," and depth == 0: result.append("".join(buffer).strip()); buffer = []
        else: buffer.append(char)
    if depth != 0: raise ValueError("CSS selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result
def matching_brace(text: str, opening: int, end: int) -> int:
    depth, quote, escaped = 1, "", False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped: escaped = False
        elif char == chr(92): escaped = True
        elif quote:
            if char == quote: quote = ""
        elif char in ("'", '"'): quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1
def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned, result = strip_comments(css), []
    media = {"@media (min-width: 1800px)", "@media (max-width: 1399px)", "@media (max-width: 1199px)", "@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude, body = cleaned[cursor:opening].strip(), cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in media: raise ValueError("不允许的 at-rule：" + prelude)
                if contexts: raise ValueError("不允许嵌套 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED for selector in selectors): raise ValueError("越界或未登记 selector：" + prelude)
                if any("*" in selector or re.search(r"(?:^|\s)(?:html|body|script)(?:\b|[.#:\[]|$)", selector, re.I) for selector in selectors): raise ValueError("禁止宽泛 selector")
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result
def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if chr(92) in cleaned: errors.append("CSS 转义不允许")
    if re.search(r"var\(--(?:text|bg|border|btn|panel|accent)-", cleaned, re.I): errors.append("旧主题变量不允许")
    seen: set[tuple[tuple[str, ...], str]] = set()
    for prelude, _, contexts in parsed:
        for selector in split_selectors(prelude):
            key = (contexts, selector)
            if key in seen: errors.append("重复 selector：" + selector)
            else: seen.add(key)
    for _, body, contexts in parsed:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            property_name, value = declaration.split(":", 1)
            property_name, value = property_name.strip(), value.strip()
            if MOTION_PROPERTY.fullmatch(property_name):
                times = MOTION_TIME.findall(value)
                if any(re.fullmatch(r"[-+]?0+(?:\.0+)?\s*(?:s|ms)", duration, re.I) or re.fullmatch(r"[-+]?\.0+\s*(?:s|ms)", duration, re.I) for duration in times): errors.append("无效动效时长")
                if MOTION_NONE.match(declaration.strip()): errors.append("无效动效时长")
                if reduced:
                    if any(not re.fullmatch(r"0\.01ms", duration.strip(), re.I) for duration in times): errors.append("reduced-motion 时长必须为 0.01ms")
                    if property_name.lower() in ("transition-duration", "animation-duration") and (not times or any(not re.fullmatch(r"0\.01ms", duration.strip(), re.I) for duration in times)):
                        errors.append("reduced-motion 时长必须为 0.01ms")
                else:
                    cpui_motion = re.search(r"var\(--cpui-motion-(?:fast|normal)\)", value, re.I) is not None
                    shorthand = property_name.lower() in ("transition", "animation")
                    if not (shorthand and cpui_motion and not times):
                        errors.append("动效规则未限定 reduced-motion")
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not any(
        any("prefers-reduced-motion" in context for context in contexts)
        and any(
            ":" in declaration
            and declaration.split(":", 1)[0].strip().lower() in ("transition-duration", "animation-duration")
            and re.fullmatch(r"0\.01ms", declaration.split(":", 1)[1].strip(), re.I)
            for declaration in body.split(";")
        )
        for _, body, contexts in parsed
    ): errors.append("缺少 reduced-motion 0.01ms")
    return errors
def runtime_errors(source: str) -> list[str]: return [pattern for pattern in RUNTIME if re.search(pattern, source, re.I)]
def disclosure_accessibility_errors(component: str, style: str) -> list[str]:
    errors: list[str] = []
    use_id = component.find("useId()")
    early_return = component.find("if (!isOpen) return null")
    if use_id < 0 or early_return < 0 or use_id > early_return:
        errors.append("useId 必须在提前返回前调用")
    if 'import { useId, useState } from "react";' not in component:
        errors.append("缺少 useId 导入")
    source_disclosure = next((line for line in component.splitlines() if '<button className="summary-source"' in line), "")
    all_disclosure = next((line for line in component.splitlines() if '<button className="summary-show-all"' in line), "")
    for label, line in (("来源", source_disclosure), ("查看全部", all_disclosure)):
        if 'aria-expanded={expanded}' not in line or 'aria-controls={expanded ? detailsId : undefined}' not in line:
            errors.append(label + "缺少条件 aria-controls 关联")
    if component.count('aria-controls={expanded ? detailsId : undefined}') != 2:
        errors.append("两个展开控制必须共享同一个条件 aria-controls 绑定")
    details = next((line for line in component.splitlines() if 'className="summary-details"' in line), "")
    if component.count('className="summary-details"') != 1 or 'id={detailsId}' not in details:
        errors.append("summary-details 必须唯一且绑定 detailsId")
    if "rotate-down" in component:
        errors.append("Chevron 不得依赖全局 rotate-down")
    if 'className="summary-panel-chevron"' not in component:
        errors.append("Chevron 缺少 scoped class")
    chevron_selector = SCOPE + ' .summary-show-all[aria-expanded="true"] .summary-panel-chevron'
    chevron_bodies = [body for prelude, body, _ in parse_rules(style) if prelude == chevron_selector]
    if not chevron_bodies:
        errors.append("缺少 scoped Chevron 旋转规则")
    elif not any(re.search(r"transform\s*:\s*rotate\(90deg\)\s*;?", body) for body in chevron_bodies):
        errors.append("Chevron 旋转角度必须为 90deg")
    return errors
def replace_once(source: str, old: str, new: str) -> str:
    if old not in source: raise ValueError("mutation 基线缺失")
    return source.replace(old, new, 1)
def replace_last(source: str, old: str, new: str) -> str:
    if old not in source: raise ValueError("mutation 基线缺失")
    index = source.rfind(old)
    return source[:index] + new + source[index + len(old):]
def rejected(css: str, expected: str) -> None:
    if not any(expected in error for error in style_errors(css)): raise ValueError("mutation 未命中：" + expected)
def main() -> int:
    try:
        component, style, docs = COMPONENT.read_text(encoding="utf-8"), STYLE.read_text(encoding="utf-8"), DOCS.read_text(encoding="utf-8")
        structures = 0
        structures += expect(component.count('import "../styles/summary-panel.css";') == 1, "样式导入必须唯一")
        structures += expect('className="summary-panel summary-panel-surface"' in component, "根标记缺失")
        structures += expect(len(parse_rules(style)) >= 20, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-success", "--cpui-danger", "--cpui-ring", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-3", "--cpui-motion-fast", "--cpui-control-height-sm", "--cpui-control-height-md")), "CPUI token 不完整")
        structures += expect("className=\"summary-panel-popover\"" in component and ".ui-popover.ui-popover-portal.summary-panel-popover" in style, "Popover portal 作用域缺失")
        structures += expect("@media (max-width: 640px)" in style and "max-width: calc(100% - var(--cpui-space-3))" in style and "min-height: var(--cpui-control-height-md)" in style, "640px 窄窗规则缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        source_disclosure = next((line for line in component.splitlines() if '<button className="summary-source"' in line), "")
        all_disclosure = next((line for line in component.splitlines() if '<button className="summary-show-all"' in line), "")
        contracts = (("aria", '<aside className="summary-panel summary-panel-surface" aria-label="项目摘要">' in component), ("closed", "if (!isOpen) return null" in component), ("latest summary", "[...messages].reverse().find(item => item.diffSummary)?.diffSummary" in component), ("unique tools", "[...new Set(messages.flatMap" in component), ("format count", "formatCount(summary.additions)" in component and "formatCount(summary.deletions)" in component), ("review", "onClick={onReviewChanges}" in component and "disabled={!summary}" in component), ("menu", 'aria-label="摘要选项"' in component and "aria-expanded={menu}" in component), ("popover", "<Popover open={menu}" in component and "onOpenSettings(); setMenu(false)" in component), ("source disclosure", 'aria-expanded={expanded}' in source_disclosure and 'onClick={() => setExpanded(!expanded)}' in source_disclosure), ("all sources disclosure", 'aria-expanded={expanded}' in all_disclosure and 'onClick={() => setExpanded(!expanded)}' in all_disclosure), ("expanded", component.count("aria-expanded={expanded}") == 2 and component.count("setExpanded(!expanded)") == 2), ("preview", "招聘工具 · 示例" in component and "本地招聘 Harness" in component and "示例会话" in component), ("fallback", "工具结果会在运行后列于此处" in component and "示例数据，仅用于界面预览" in component), ("format import", 'import { formatCount } from "@boss-harness/shared";' in component))
        behaviors = 0
        for label, condition in contracts: behaviors += expect(condition, label + " 契约缺失")
        disclosure_errors = disclosure_accessibility_errors(component, style)
        behaviors += expect(not disclosure_errors, "展开语义契约失败：" + "；".join(disclosure_errors))
        behaviors += expect(not runtime_errors(component), "RightPanel JSX 存在新增危险 runtime 能力")
        behaviors += expect("check_summary_panel_visual.py" in docs, "技术参考缺少 guard 说明")
        mutations = (
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + ", body {"), "越界或未登记 selector"),
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + "-evil {"), "越界或未登记 selector"),
            (replace_once(style, ".summary-panel-surface .summary-diff-row {", ".summary-panel-surface .summary-diff-row body {"), "越界或未登记 selector"),
            (replace_once(style, ".summary-panel-surface .summary-details > div {", ".summary-panel-surface .summary-details * {"), "越界或未登记 selector"),
            (replace_once(style, "@media (max-width: 640px) {", "@media (min-width: 641px) {"), "不允许的 at-rule"),
            (replace_once(style, "@media (prefers-reduced-motion: reduce) {", "@media (min-width: 641px) {"), "不允许的 at-rule"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition: none;"), "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition: color 0s;"), "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0ms;"), "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "animation: none;"), "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "animation: fade 0s;"), "无效动效时长"),
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + " { transition-property: color;"), "动效规则未限定 reduced-motion"),
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + " { animation-name: pulse;"), "动效规则未限定 reduced-motion"),
            (replace_once(style, "@media (prefers-reduced-motion: reduce) {", "@media (max-width: 640px) {"), "动效规则未限定 reduced-motion"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0.01s;"), "reduced-motion 时长必须为 0.01ms"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rgb(0,0,0);"), "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rebeccapurple;"), "硬编码命名颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: r\\65 d;"), "CSS 转义不允许"),
            (replace_once(style, "color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;"), "外部资源或 important"),
            (replace_once(style, "background: color-mix(in srgb, var(--cpui-ring) 28%, var(--cpui-background));", "background: url(https://example.test/a);"), "外部资源或 important"),
            (replace_once(style, "background: color-mix(in srgb, var(--cpui-foreground) 8%, transparent);", "background: var(--btn-ghost-hover);"), "旧主题变量不允许"),
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + " { box-sizing: border-box; }\n" + ROOT_SCOPE + " {"), "重复 selector"),
            (replace_once(style, ROOT_SCOPE + " {", ROOT_SCOPE + " {\n  & body { color: red; }"), "CSS 规则体包含嵌套区块"),
        )
        for mutation, expected in mutations:
            rejected(mutation, expected)
            behaviors += 1
        for mutation in ("fetch(\"x\")", "XMLHttpRequest", "window.boss.request(\"x\")", "setTimeout(() => {}, 1)", "requestAnimationFrame(callback)", "localStorage.getItem(\"x\")", "document.cookie", "document.querySelector(\"x\")", "new WebSocket(\"wss://x\")", "dangerouslySetInnerHTML", "eval(\"x\")", "import(\"x\")"): behaviors += expect(bool(runtime_errors(component + mutation)), "runtime mutation 未拒绝")
        component_mutations = (
            (replace_once(component, ' aria-controls={expanded ? detailsId : undefined}', ''), "来源缺少条件 aria-controls 关联"),
            (replace_last(component, ' aria-controls={expanded ? detailsId : undefined}', ' aria-controls="summary-details"'), "查看全部缺少条件 aria-controls 关联"),
            (replace_once(component, ' id={detailsId}', ''), "summary-details 必须唯一且绑定 detailsId"),
            (replace_once(component, 'className="summary-panel-chevron"', 'className={expanded ? "rotate-down" : ""}'), "Chevron 不得依赖全局 rotate-down"),
            (replace_once(component, "  const detailsId = useId();\n", "").replace("  if (!isOpen) return null;\n", "  if (!isOpen) return null;\n  const detailsId = useId();\n"), "useId 必须在提前返回前调用"),
        )
        for mutation, expected in component_mutations:
            mutation_errors = disclosure_accessibility_errors(mutation, style)
            behaviors += expect(any(expected in error for error in mutation_errors), "无障碍 mutation 未命中：" + expected)
        rotated_errors = disclosure_accessibility_errors(component, replace_once(style, "transform: rotate(90deg);", "transform: rotate(180deg);"))
        behaviors += expect(any("Chevron 旋转角度必须为 90deg" in error for error in rotated_errors), "Chevron 角度 mutation 未命中")
    except (OSError, ValueError) as error:
        print("SummaryPanel visual 检查失败：" + str(error), file=sys.stderr); return 1
    print("SummaryPanel visual: {} structural checks, {} behavior checks passed".format(structures, behaviors)); return 0
if __name__ == "__main__": raise SystemExit(main())
