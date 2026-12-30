#!/usr/bin/env python3
"""核对工具耗时摘要的 CPUI scoped 视觉边界。"""
from __future__ import annotations
from pathlib import Path
import re
import sys
ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ToolTiming.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/tool-timing.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
CHAT_BLOCKS_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/chat-blocks.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".tool-timing-surface"
ALLOWED_SELECTORS = frozenset((SCOPE,))
RUNTIME_PATTERNS = (re.compile(r"\bfetch\s*\(", re.I), re.compile(r"window\.boss|ipcRenderer|\b(?:ipc|rpc)\.invoke", re.I), re.compile(r"\b(?:localStorage|sessionStorage)\b", re.I), re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I), re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), re.compile(r"\b(?:eval|Function)\s*\(", re.I))
def read(path: Path) -> str: return path.read_text(encoding="utf-8")
def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1
def strip_comments(css: str) -> str: return re.sub(r"/\*.*?\*/", "", css, flags=re.S)
def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1
def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css); rules: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip(); body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}: raise ValueError("不允许的媒体条件：" + prelude)
                if contexts: raise ValueError("不允许嵌套媒体条件：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = tuple(part.strip() for part in prelude.split(","))
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors): raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body: raise ValueError("禁止嵌套 CSS 规则")
                rules.extend((selector, body, contexts) for selector in selectors)
            cursor = closing + 1
    walk(0, len(cleaned), ()); return rules
def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: rules = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not rules: errors.append("缺少样式规则")
    if chr(92) in cleaned or re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源、转义或 important")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I): errors.append("硬编码颜色")
    zero_time = r"[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b"
    if re.search(rf"(?:transition|animation)\s*:\s*(?:none|[^;{{}}]*\b{zero_time})", cleaned, re.I) or re.search(rf"(?:transition|animation)-(?:duration|delay)\s*:\s*{zero_time}", cleaned, re.I): errors.append("无效动效时长")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"transition-duration\s*:\s*0\.01ms\b", cleaned, re.I): errors.append("缺少 0.01ms")
    for selector, body, contexts in rules:
        if re.search(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", body, re.I) and not any("prefers-reduced-motion" in context for context in contexts):
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in rules if candidate_selector == selector and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", candidate, re.I) for candidate in overrides): errors.append("动效规则未限定 reduced-motion")
    return errors
def runtime_diagnostics(source: str) -> list[str]: return [pattern.pattern for pattern in RUNTIME_PATTERNS if pattern.search(source)]
def bridge_errors(style: str) -> list[str]:
    rules = re.findall(r"(?m)^\s*\.tool-block-surface \.tool-timing-surface \+ \.tool-outcome-badge\s*\{([^{}]*)\}", strip_comments(style))
    values = [re.findall(r"(?m)(?:^|;)\s*margin-left\s*:\s*([^;]+)", body) for body in rules]
    if len(rules) != 1 or len(values[0]) != 1 or values[0][0].strip() != "0": return ["ChatBlocks 高优先级徽标桥接声明漂移"]
    return []
def main() -> int:
    try:
        component, style, app_css, docs, chat_blocks_style = map(read, (COMPONENT, STYLE, APP_CSS, DOCS, CHAT_BLOCKS_STYLE)); structural = 0
        structural += expect(component.count('import "../styles/tool-timing.css";') == 1, "样式导入必须唯一")
        structural += expect(component.count('className="tool-timing tool-timing-surface"') == 1, "surface marker 必须唯一")
        structural += expect(len(parse_rules(style)) == 3, "视觉规则数量异常")
        structural += expect(all(token in style for token in ("--cpui-muted", "--cpui-motion-fast")), "CPUI token 不完整")
        structural += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        structural += expect(".tool-timing {" not in app_css and ".tool-timing + .tool-outcome-badge" not in app_css, "app.css 残留旧工具耗时规则")
        structural += expect(not bridge_errors(chat_blocks_style), "ChatBlocks 高优先级结果徽标桥接缺失")
        behavior = 0
        behavior += expect("const running = toolUse.endedAt === undefined && toolUse.durationMs === undefined;" in component, "运行状态判定缺失")
        behavior += expect("const now = useLocalNow(running, 1_000);" in component, "本机时间 hook 契约缺失")
        behavior += expect("toolTimingLabel(toolUse, now)" in component, "耗时文案函数缺失")
        behavior += expect("return text ?" in component and ": null;" in component, "空文案隐藏契约缺失")
        behavior += expect(not runtime_diagnostics(component), "组件存在新增危险 runtime 能力")
        behavior += expect("check_tool_timing_visual.py" in docs and "工具耗时摘要" in docs, "技术参考缺少 visual guard 说明")
        for mutated, label in ((re.sub(r"(?m)^\s*\.tool-block-surface \.tool-timing-surface \+ \.tool-outcome-badge\s*\{[^{}]*\}\s*", "", chat_blocks_style, count=1), "deletion"), (chat_blocks_style.replace("margin-left: 0;", "margin-left: auto;", 1), "value change")):
            behavior += expect(mutated != chat_blocks_style and bool(bridge_errors(mutated)), "ChatBlocks 桥接 mutation 未拒绝：" + label)
        mutations = ((style.replace(SCOPE + " {", SCOPE + ", body {", 1), "越界或未登记 selector"), (style.replace(SCOPE + " {", SCOPE + "-evil {", 1), "越界或未登记 selector"), (style.replace("@media (max-width: 640px) {", "@media (orientation: portrait) {", 1), "不允许的媒体条件"), (style.replace("color: var(--cpui-muted);", "color: rgb(0,0,0);", 1), "硬编码颜色"), (style.replace("transition-duration: 0.01ms;", "transition: none;", 1), "无效动效时长"), (style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1), "无效动效时长"), (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "外部资源、转义或 important"), (style.replace("color: var(--cpui-muted);", "color: URL(https://example.test/a);", 1), "外部资源、转义或 important"))
        for mutated, expected in mutations: behavior += expect(any(expected in diagnostic for diagnostic in style_errors(mutated)), "mutation 未触发守卫")
    except (OSError, ValueError) as error:
        print("ToolTiming visual 检查失败：" + str(error), file=sys.stderr); return 1
    print(f"ToolTiming visual: {structural} structural checks, {behavior} behavior checks passed"); return 0
if __name__ == "__main__": raise SystemExit(main())
