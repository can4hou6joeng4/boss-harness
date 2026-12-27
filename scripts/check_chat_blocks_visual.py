#!/usr/bin/env python3
"""核对聊天工具块与思考块的 CPUI scoped 视觉边界和展开契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/chat-blocks.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
THINKING = ".thinking-block-surface"
TOOL = ".tool-block-surface"
ROOTS = (THINKING, TOOL)
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(",
    r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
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
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    result.append("".join(buffer).strip())
    return result

def selector_is_scoped(selector: str) -> bool:
    root = next((root for root in ROOTS if selector.startswith(root)), None)
    if root is None or selector == root:
        return selector in ROOTS
    remainder = selector[len(root):]
    if not remainder or remainder[0] not in " .:[]>+~#	":
        return False
    if re.search(r"(?:^|[ >+~])(?:body|html|main|section|article|button)(?=$|[ >+~.#:\[])", remainder, re.I):
        return False
    if re.search(r":(?:is|where|has)\s*\(", remainder, re.I):
        return False
    safe_elements = {"strong", "code", "span", "svg"}
    if re.search(r"\b(?:strong|code|span|svg)\b", remainder, re.I):
        remainder = re.sub(r"(?<![.#:])\b(?:strong|code|span|svg)\b", ".safe-element", remainder, flags=re.I)
    compounds = [part for part in re.split(r"\s*(?:>|\+|~|\s)\s*", remainder.strip()) if part]
    return all(compound and (compound[0] in ".:#[" or compound.lower() in safe_elements) for compound in compounds)

def matching_brace(text: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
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
            closing = matching_brace(cleaned, opening)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"越界 selector：{prelude}")
                if any("*" in selector for selector in selectors):
                    raise ValueError(f"禁止通配 selector：{prelude}")
                result.append((prelude, cleaned[opening + 1:closing], contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.[0]+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned):
        errors.append("缺少 0.01ms")
    return errors

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def marker_block(component: str, marker: str) -> str:
    start = component.find(marker)
    if start < 0:
        raise ValueError(f"缺少 marker：{marker}")
    end = component.find("</details>", start)
    if end < 0:
        raise ValueError(f"marker 未闭合：{marker}")
    return component[start:end]

def main() -> int:
    try:
        component, style, legacy, docs = read(COMPONENT), read(STYLE), read(LEGACY), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/chat-blocks.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="thinking-block thinking-block-surface"') == 1, "思考块 marker 必须唯一")
        structures += expect(component.count('className="tool-block tool-result-surface tool-block-surface"') == 1, "工具块 marker 必须唯一")
        structures += expect(not re.search(r"(?m)^\s*\.tool-source-reference(?:\s|[.{:#\[])", legacy), "replica.css 残留工具来源引用旧规则")
        parsed = parse_rules(style)
        structures += expect(len(parsed) >= 15, f"视觉规则过少：{len(parsed)}")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        thinking_block = marker_block(component, 'className="thinking-block thinking-block-surface"')
        tool_block = marker_block(component, 'className="tool-block tool-result-surface tool-block-surface"')
        behaviors = 0
        for fragment, message in (("rememberBlock(item.id, \"thinking\", event.currentTarget.open)", "思考块展开记忆缺失"), ("rememberBlock(item.id, \"tool\", event.currentTarget.open)", "工具块展开记忆缺失"), ("reveal(\"details.thinking-block\", folded.thinking)", "思考块定位缺失"), ("reveal(\"details.tool-block\", folded.tool)", "工具块定位缺失"), ("querySelectorAll<HTMLDetailsElement>(\"details.tool-block, details.thinking-block\")", "折叠恢复扫描缺失"), ("<ToolTiming toolUse={item.toolUse} />", "ToolTiming 接线缺失"), ("<ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />", "ToolResultDetails 接线缺失"), ("item.toolUse.source", "来源元数据契约缺失"), ("item.toolUse.errorCode", "错误元数据契约缺失"), ("item.toolUse.recoveryAction", "恢复元数据契约缺失"), ("item.toolUse.result", "工具结果契约缺失")):
            behaviors += expect(fragment in component, message)
        behaviors += expect(not runtime_errors(thinking_block), "思考块新增危险 runtime")
        behaviors += expect(not runtime_errors(tool_block), "工具块新增危险 runtime")
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "新增危险 DOM")
        behaviors += expect("check_chat_blocks_visual.py" in docs, "技术参考缺少 ChatBlocks guard")
        for mutation, label in ((f"{THINKING}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector"), (f"{TOOL}-evil {{ color: var(--cpui-muted); }}", "前缀绕过"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media 越界"), (f"{TOOL} * {{ color: var(--cpui-muted); }}", "通配后代"), (f"{TOOL} {{ transition: all 0s ease; }}", "transition shorthand"), (f"{THINKING} {{ animation: spin 0ms linear; }}", "animation shorthand"), (f"{TOOL} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important"), (f"{TOOL} {{ background: URL(https://example.test/a); }}", "URL"), (f"{TOOL} {{ color: RGB(0,0,0); }}", "RGB"), (f"{TOOL} {{ color: reD; }}", "named color")):
            behaviors += expect(bool(style_errors(mutation)), f"mutation 未拒绝：{label}")
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(mutation)), f"runtime mutation 未拒绝：{label}")
        behaviors += expect(bool(runtime_errors(thinking_block + " fetch(\"x\")")), "runtime mutation matrix 缺失")
    except (OSError, ValueError) as error:
        print(f"ChatBlocks visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ChatBlocks visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
