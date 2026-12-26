#!/usr/bin/env python3
"""核对工具结果内联块的 CPUI scoped 视觉边界。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/tool-result-inline.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".tool-result-surface"
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey".split())

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    for part in prelude.split(","):
        if part.strip(): result.append(part.strip())
    return result

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            opening = cleaned.find("{", cursor, end)
            if opening < 0: return
            closing = matching_brace(cleaned[:end], opening)
            if closing < 0 or closing > end: raise ValueError("CSS 花括号不完整")
            prelude_start = cursor
            previous = cleaned.rfind("}", cursor, opening)
            if previous >= 0: prelude_start = previous + 1
            prelude = cleaned[prelude_start:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\([^)]*\)", prelude, re.I): raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not (selector == SCOPE or selector.startswith(f"{SCOPE} ") or selector.startswith(f"{SCOPE} >") or selector.startswith(f"{SCOPE}:") or selector.startswith(f"{SCOPE}[")) or "*" in selector for selector in selectors): raise ValueError(f"越界或通配 selector：{prelude}")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    if not parsed: errors.append("缺少样式规则")
    values = " ".join(part.split(":", 1)[1] for part in cleaned.split(";") if ":" in part)
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", values)}
    if re.search(r"@import|@font-face|\burl\s*\(|!important|#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(|(?:transition|animation)\s*:\s*none\b|(?:transition|animation)-(?:duration|delay)\s*:\s*0s\b", cleaned, re.I) or words & NAMED_COLORS: errors.append("样式安全边界失败")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned): errors.append("缺少 0.01ms")
    return errors

def assert_rejected(css: str, label: str) -> None:
    if not style_errors(css): raise ValueError(f"mutation 未拒绝：{label}")

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/tool-result-inline.css";') == 1, "样式导入必须唯一")
        structures += expect(re.search(r'<details className="(?=[^"]*\btool-block\b)(?=[^"]*\btool-result-surface\b)(?=[^"]*\btool-block-surface\b)[^"]*" onToggle=\{event => rememberBlock\(item\.id, \"tool\", event\.currentTarget\.open\)\}>', component) is not None, "tool surface marker 缺失")
        structures += expect('<div className="tool-result-inline">' in component, "result class 缺失")
        structures += expect(component.count("{item.toolUse.result}") == 1, "结果文本契约缺失")
        structures += expect(all(token in style for token in ("--cpui-muted", "--cpui-surface", "--cpui-border", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        behaviors = 0
        behaviors += expect("{item.toolUse.result && (" in component, "结果条件挂载缺失")
        behaviors += expect("<ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />" in component, "ToolResultDetails 契约缺失")
        behaviors += expect("rememberBlock(item.id, \"tool\", event.currentTarget.open)" in component, "details onToggle 契约缺失")
        behaviors += expect("rgba(255, 255, 255, 0.02)" not in component and "var(--text-muted)" not in style, "旧内联视觉残留")
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|fetch\(|ipcRenderer|window\.boss|postMessage", component), "危险 runtime")
        behaviors += expect("check_tool_result_inline_visual.py" in docs, "技术参考缺少 guard")
        for mutation, label in ((f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号"), (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "前缀"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media"), (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "wildcard"), (f"{SCOPE} {{ transition: none; }}", "none"), (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "url"), (f"{SCOPE} {{ color: rgb(0,0,0); }}", "color")):
            assert_rejected(mutation, label); behaviors += 1
        for mutation, label in (("fetch(\"https://example.test\")", "fetch"), ("ipcRenderer.invoke(\"x\")", "ipc"), ("window.boss.request(\"x\")", "window bridge"), ("element.innerHTML = value", "innerHTML"), ("postMessage(\"x\")", "postMessage")):
            if not re.search(r"dangerouslySetInnerHTML|innerHTML|fetch\(|ipcRenderer|window\.boss|postMessage", mutation): raise ValueError(f"mutation 未拒绝：{label}")
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"ToolResultInline visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"ToolResultInline visual: {structures} structural checks, {behaviors} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
