#!/usr/bin/env python3
"""核对会话运行与定位提示的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
CHILD = ROOT / "apps/desktop/src/renderer/src/components/AgentRunningIndicator.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-status.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".thread-status-surface"
INDICATOR_MARKER = '<div className="agent-running-indicator" role="status">'
ALLOWED_SELECTORS = frozenset((
    ".thread-status-surface .agent-running-indicator",
    ".thread-status-surface .agent-running-indicator > span",
    ".thread-status-surface .agent-running-indicator > p",
    ".thread-status-surface .focus-miss-notice",
    ".thread-status-surface .focus-miss-notice > p",
    ".thread-status-surface .focus-miss-notice > button",
    ".thread-status-surface .focus-miss-notice > button:hover",
    ".thread-status-surface .focus-miss-notice > button:focus-visible",
))
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple fuchsia aqua".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(",
    r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
)
PURE_DISPLAY_PATTERNS = (
    r"\buse[A-Z]\w*\s*\(", r"\bon[A-Z]\w*\s*=", r"\bref\s*=",
    r"dangerouslySetInnerHTML", r"\b(?:window|document)\b",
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
        if char == "(": depth += 1
        elif char == ")": depth -= 1
        if char == "," and depth == 0:
            result.append("".join(buffer).strip()); buffer = []
        else:
            buffer.append(char)
    if depth != 0:
        raise ValueError("CSS selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result

def matching_brace(text: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned[:end], opening)
            if closing < 0 or closing > end: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if any("*" in selector for selector in selectors): raise ValueError("禁止通配 selector")
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    for selector, body, contexts in parsed:
        has_motion = re.search(r"\b(?:transition|animation)(?:-duration|-delay|-iteration-count|-name)?\s*:", body, re.I) is not None
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        if has_motion and not reduced:
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in parsed
                if selector in split_selectors(candidate_selector)
                and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", override, re.I) for override in overrides):
                errors.append("动效规则未限定 reduced-motion")
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned): errors.append("缺少 0.01ms")
    return errors

def legacy_theme_errors(style: str) -> list[str]:
    errors = []
    pattern = re.compile(r"([^{}]+)\{([^{}]*)\}")
    for match in pattern.finditer(strip_comments(style)):
        selector, body = match.group(1).strip(), match.group(2)
        if selector.startswith("@"):
            continue
        declaration_values = {part.split(":", 1)[0].strip().lower(): part.split(":", 1)[1].strip().lower() for part in body.split(";") if ":" in part}
        declarations = set(declaration_values)
        for item in split_selectors(selector):
            notice_root = re.search(r"\.focus-miss-notice(?:[.#][\w-]+|:[\w-]+|\[[^]]+\])*\s*$", item)
            notice_button = re.search(r"\.focus-miss-notice.*(?:^|[\s>+~])button(?=$|[\s:#.\[])", item)
            running_root = re.search(r"\.agent-running-indicator(?:[.#][\w-]+|:[\w-]+|\[[^]]+\])*\s*$", item)
            running_dot = re.search(r"\.agent-running-indicator.*(?:^|[\s>+~])span(?=$|[\s>+~:#.\[])", item)
            blocked_notice = declarations.intersection({"background", "background-color", "color", "border-color"})
            if declaration_values.get("border") not in (None, "1px solid transparent") and "border" in declarations:
                blocked_notice.add("border")
            if notice_root and blocked_notice:
                errors.append("旧 ThreadStatus 主题声明回流")
            if notice_button and declarations.intersection({"color"}):
                errors.append("旧 ThreadStatus 主题声明回流")
            if running_root and declarations.intersection({"color"}):
                errors.append("旧 ThreadStatus 主题声明回流")
            if running_dot and declarations.intersection({"background", "background-color"}):
                errors.append("旧 ThreadStatus 主题声明回流")
    return errors

GEOMETRY_PROPERTIES = {
    "focus_root": ("display", "align-items", "flex-wrap", "gap", "row-gap", "column-gap", "margin", "padding", "border", "border-radius", "font-size", "line-height", "overflow-wrap"),
    "focus_paragraph": ("margin",),
    "focus_button": ("padding", "border", "background", "font", "font-size", "text-decoration", "cursor", "display", "line-height"),
    "focus_other": ("display", "align-items", "flex-wrap", "gap", "margin", "padding", "border", "border-radius", "font-size", "line-height", "overflow-wrap"),
    "running_root": ("display", "align-items", "gap", "padding", "font-size"),
    "running_dot": ("width", "height", "border-radius"),
    "running_paragraph": ("padding-left", "padding", "margin"),
    "running_other": ("display", "align-items", "gap", "padding", "margin", "width", "height", "border-radius", "font-size"),
}
CLASS_TOKEN = re.compile(r"\.([A-Za-z_][\w-]*)")

def walk_legacy_rules(css: str) -> list[tuple[str, str]]:
    cleaned = strip_comments(css)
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
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned[:end], opening)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                rules.append((prelude, cleaned[opening + 1:closing]))
            cursor = closing + 1
    walk(0, len(cleaned))
    return rules

def selector_compounds(selector: str) -> list[str]:
    compounds: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in selector:
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        if depth == 0 and (char.isspace() or char in ">+~"):
            if buffer:
                compounds.append("".join(buffer))
                buffer = []
            continue
        buffer.append(char)
    if buffer:
        compounds.append("".join(buffer))
    return compounds

def class_names(compound: str) -> set[str]:
    return {match.group(1) for match in CLASS_TOKEN.finditer(compound)}

def element_name(compound: str) -> str | None:
    match = re.match(r"([A-Za-z][\w-]*|\*)", compound)
    return match.group(1).lower() if match else None

def property_matches(prop: str, roots: tuple[str, ...]) -> bool:
    return any(prop == root or prop.startswith(root + "-") for root in roots)

def legacy_geometry_errors(style: str) -> list[str]:
    errors: list[str] = []
    for prelude, body in walk_legacy_rules(style):
        declarations = [part.split(":", 1)[0].strip().lower() for part in body.split(";") if ":" in part]
        for item in split_selectors(prelude):
            compounds = selector_compounds(item)
            if not compounds:
                continue
            if any("thread-status-surface" in class_names(compound) for compound in compounds):
                continue
            last = compounds[-1]
            ancestor_classes: set[str] = set()
            for compound in compounds[:-1]:
                ancestor_classes.update(class_names(compound))
            last_classes = class_names(last)
            targets: set[str] = set()
            if "focus-miss-notice" in last_classes:
                targets.add("focus_root")
            if "focus-miss-notice" in ancestor_classes:
                element = element_name(last)
                if element == "p":
                    targets.add("focus_paragraph")
                elif element == "button":
                    targets.add("focus_button")
                else:
                    targets.add("focus_other")
            if "agent-running-indicator" in last_classes:
                targets.add("running_root")
            if "agent-running-indicator" in ancestor_classes:
                element = element_name(last)
                if element == "span":
                    targets.add("running_dot")
                elif element == "p":
                    targets.add("running_paragraph")
                else:
                    targets.add("running_other")
            if not targets:
                continue
            for target in targets:
                if any(property_matches(prop, GEOMETRY_PROPERTIES[target]) for prop in declarations):
                    errors.append("旧 ThreadStatus 几何声明回流")
                    break
    return errors

def matching_expression_end(source: str, opening: int) -> int:
    depth = 1
    quote: str | None = None
    escaped = False
    for index in range(opening + 1, len(source)):
        char = source[index]
        if quote is not None:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == quote: quote = None
            continue
        if char in ("'", '"', "`"):
            quote = char; continue
        if char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def extract_focus_block(source: str) -> str:
    start = source.find('{focusMiss && <div className="focus-miss-notice" data-focus-miss>')
    end = matching_expression_end(source, start) if start >= 0 else -1
    if start < 0 or end < 0:
        raise ValueError("定位提示 JSX 区块缺失")
    return source[start:end + 1]

def extract_indicator_block(source: str) -> str:
    start = source.find(INDICATOR_MARKER)
    if start < 0:
        raise ValueError("运行指示器 marker 缺失")
    end = source.find("</div>", start)
    if end < 0:
        raise ValueError("运行指示器 JSX 区块未闭合")
    return source[start:end + len("</div>")]

def inject_indicator_runtime(source: str, mutation: str) -> str:
    start = source.find(INDICATOR_MARKER)
    if start < 0:
        raise ValueError("运行指示器 marker 缺失")
    return source[:start] + source[start:].replace(INDICATOR_MARKER, INDICATOR_MARKER + mutation, 1)

def indicator_contract_ok(source: str) -> bool:
    try:
        block = extract_indicator_block(source)
    except ValueError:
        return False
    return (source.count(INDICATOR_MARKER) == 1 and source.count("label: string") == 1
            and block.count('role="status"') == 1 and block.count("<span />") == 3
            and block.count("<p>{label}</p>") == 1)

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def pure_display_errors(source: str) -> list[str]:
    return [pattern for pattern in PURE_DISPLAY_PATTERNS if re.search(pattern, source, re.I)]

def assert_rejected(css: str, label: str, expected: str) -> None:
    errors = style_errors(css)
    if not any(expected in error for error in errors): raise ValueError("mutation 未命中目标诊断：" + label + "；诊断=" + str(errors))

def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) < 1: raise ValueError("mutation 基线缺失：" + label)
    return source.replace(old, new, 1)

def main() -> int:
    try:
        component, child, style, docs, legacy_style = read(COMPONENT), read(CHILD), read(STYLE), read(DOCS), read(LEGACY_STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/thread-status.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="messages-container thread-status-surface" ref={scrollerRef} onScroll={handleScroll}') == 1, "滚动容器 marker / handlers 不完整")
        structures += expect(component.count('import { AgentRunningIndicator } from "../components/AgentRunningIndicator";') == 1, "运行指示器 import 必须唯一")
        structures += expect(component.count("<AgentRunningIndicator " ) == 1 and component.count('className="agent-running-indicator"') == 0, "运行指示器挂载必须唯一且不得内联")
        structures += expect(child.count(INDICATOR_MARKER) == 1, "运行指示器 marker 必须唯一")
        structures += expect(indicator_contract_ok(child), "运行指示器展示契约不完整")
        structures += expect(len(parse_rules(style)) >= 8, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-muted", "--cpui-foreground", "--cpui-warning", "--cpui-surface", "--cpui-border", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-3")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_theme_errors(legacy_style), "replica.css 不得保留 ThreadStatus 主题声明")
        structures += expect(not legacy_geometry_errors(legacy_style), "replica.css 不得保留 ThreadStatus 几何声明")
        focus_block = extract_focus_block(component)
        indicator = extract_indicator_block(child)
        behaviors = 0
        contracts = (
            ("running 条件", "{running && <AgentRunningIndicator" in component), ("retry 文案", "currentModelRetry?.phase === \"waiting\" ? \"等待模型重试…\" : \"正在处理任务…\"" in component),
            ("focus miss data marker", "className=\"focus-miss-notice\" data-focus-miss" in focus_block),
            ("branch message", "focusOffBranch" in focus_block and "被放弃的分支上" in focus_block), ("not-found message", "没有找到要定位的消息" in focus_block),
            ("dismiss data marker", "data-focus-miss-dismiss" in focus_block), ("focus return receipt", "focusMissDismissFocus.current = threadId ?? \"\"" in focus_block),
            ("dismiss state", "setFocusMiss(false)" in focus_block), ("focus callback", "onFocusMessage?.()" in focus_block),
            ("running role=status", 'role="status"' in indicator), ("running label", "<p>{label}</p>" in indicator),
        )
        for label, condition in contracts: behaviors += expect(condition, label + " 契约缺失")
        behaviors += expect(not runtime_errors(focus_block), "定位提示 JSX 存在新增危险 runtime 能力")
        behaviors += expect(not runtime_errors(indicator) and not pure_display_errors(indicator), "运行指示器存在新增 runtime 或交互能力")
        behaviors += expect("check_thread_status_visual.py" in docs, "技术参考缺少 guard 说明")
        mutations = (
            (replace_once(style, ".thread-status-surface .agent-running-indicator {", ".thread-status-surface, body {", "逗号外部 selector"), "逗号外部 selector", "越界或未登记 selector"),
            (replace_once(style, ".thread-status-surface .agent-running-indicator {", ".thread-status-surface-evil .agent-running-indicator {", "恶意前缀"), "恶意前缀", "越界或未登记 selector"),
            (replace_once(style, ".thread-status-surface .agent-running-indicator {", "body {", "media 越界"), "media 越界", "越界或未登记 selector"),
            (replace_once(style, ".thread-status-surface .focus-miss-notice > p {", ".thread-status-surface .focus-miss-notice * {", "通配后代"), "通配后代", "越界或未登记 selector"),
            (replace_once(style, "animation-duration: 0.01ms;", "transition: none;", "transition none"), "transition none", "无效动效时长"),
            (replace_once(style, "animation-iteration-count: 1;", "animation: pulse 0s infinite;", "zero shorthand"), "zero shorthand", "无效动效时长"),
            (replace_once(style, "animation-duration: 0.01ms;", "animation-duration: 0ms;", "zero duration"), "zero duration", "无效动效时长"),
            (replace_once(style, "@media (prefers-reduced-motion: reduce) {", "@media (max-width: 640px) {", "reduced motion scope"), "reduced motion scope", "动效规则未限定 reduced-motion"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rgb(0,0,0);", "RGB color"), "RGB color", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: reD;", "named color"), "named color", "硬编码命名颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", "important"), "important", "外部资源或 important"),
            (replace_once(style, "background: color-mix(in srgb, var(--cpui-warning) 7%, var(--cpui-surface));", "background: URL(https://example.test/a);", "URL"), "URL", "外部资源或 important"),
        )
        for mutation, label, expected in mutations: assert_rejected(mutation, label, expected); behaviors += 1
        semantic_mutations = (
            (child.replace(' role="status"', "", 1), "缺少 status role"),
            (child.replace("<span /><span /><span />", "<span /><span />", 1), "状态点数量"),
            (child.replace("<p>{label}</p>", "<p>固定文案</p>", 1), "label 插值"),
        )
        for mutation, label in semantic_mutations:
            behaviors += expect(not indicator_contract_ok(mutation), "运行指示器语义 mutation 未拒绝：" + label)
        legacy_mutations = (
            ("\n.focus-miss-notice { background: var(--panel-bg); }", "notice background"),
            ("\n.container .focus-miss-notice { background: var(--panel-bg); }", "ancestor notice background"),
            ("\n.focus-miss-notice, .other { background: var(--panel-bg); }", "combined notice selector"),
            ("\n.focus-miss-notice { border: 1px solid red; }", "notice border shorthand"),
            ("\n.focus-miss-notice button { color: var(--text-main); }", "button foreground"),
            ("\n.focus-miss-notice:hover button { color: red; }", "nested button foreground"),
            ("\n.focus-miss-notice > div button { color: red; }", "descendant button foreground"),
            ("\n.focus-miss-notice button:hover { color: var(--accent-cyan); }", "button hover color"),
            ("\n.agent-running-indicator { color: var(--text-muted); }", "running foreground"),
            ("\n.agent-running-indicator > span { background: var(--text-muted); }", "indicator color"),
            ("\n.agent-running-indicator span { background: red; }", "descendant indicator color"),
        )
        for mutation, label in legacy_mutations:
            behaviors += expect(bool(legacy_theme_errors(legacy_style + mutation)), "legacy cascade mutation 未拒绝：" + label)
        legacy_geometry_mutations = (
            ("\n.focus-miss-notice { display: flex; }", "notice display"),
            ("\n.focus-miss-notice p { margin: 0; }", "notice paragraph margin"),
            ("\n.focus-miss-notice > p { margin: 0; }", "notice direct paragraph margin"),
            ("\n.focus-miss-notice button { padding: 0; }", "notice button padding"),
            ("\n.focus-miss-notice > button { padding: 0; }", "notice direct button padding"),
            ("\n.focus-miss-notice>button{padding:0}", "notice compact direct button padding"),
            ("\n.focus-miss-notice[data-focus-miss] > p { margin: 0; }", "notice attribute paragraph margin"),
            ("\n.focus-miss-notice:hover > button { padding: 0; }", "notice pseudo button padding"),
            ("\n.other, .focus-miss-notice > p { margin: 0; }", "notice combined direct paragraph margin"),
            ("\n.container .focus-miss-notice > button { padding: 0; }", "notice ancestor direct button padding"),
            ("\n@media (max-width: 640px) { .focus-miss-notice > p { margin: 0; } }", "notice media paragraph margin"),
            ("\n.agent-running-indicator { gap: 4px; }", "running gap"),
            ("\n.agent-running-indicator > span { width: 4px; }", "indicator width"),
            ("\n.agent-running-indicator > p { padding-left: 6px; }", "running direct paragraph padding"),
            ("\n.agent-running-indicator>p{padding:6px}", "running compact direct paragraph padding"),
            ("\n@media (max-width: 640px) { .agent-running-indicator > p { padding-left: 6px; } }", "running media paragraph padding"),
        )
        for mutation, label in legacy_geometry_mutations:
            behaviors += expect(bool(legacy_geometry_errors(legacy_style + mutation)), "legacy geometry mutation 未拒绝：" + label)
        behaviors += expect(not legacy_geometry_errors(".thread-status-surface .focus-miss-notice > p { margin: 0; }"), "合法 scoped 规则被误报")
        behaviors += expect(not legacy_geometry_errors(".agent-running-indicator>span { animation: agent-pulse 1.3s infinite; }"), "合法动画规则被误判为几何")
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            mutated_indicator = extract_indicator_block(inject_indicator_runtime(child, mutation))
            behaviors += expect(bool(runtime_errors(mutated_indicator)), "运行指示器 runtime mutation 未拒绝：" + label)
        for mutation, label in (("{useMemo(() => null)}", "hook"), (" onClick={() => null}", "event"), (" ref={null}", "ref"), (" dangerouslySetInnerHTML={{ __html: label }}", "dynamic html")):
            mutated_indicator = extract_indicator_block(inject_indicator_runtime(child, mutation))
            behaviors += expect(bool(pure_display_errors(mutated_indicator)), "纯展示 mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print("ThreadStatus visual 检查失败：" + str(error), file=sys.stderr); return 1
    print("ThreadStatus visual: {} structural checks, {} behavior checks passed".format(structures, behaviors)); return 0

if __name__ == "__main__": raise SystemExit(main())
