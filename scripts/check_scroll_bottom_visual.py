#!/usr/bin/env python3
"""核对悬浮「回到底部」按钮的 CPUI scoped 视觉边界与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/scroll-bottom.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".scroll-bottom-surface"
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey".split())

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def split_selectors(prelude: str) -> list[str]:
    selectors = [part.strip() for part in prelude.split(",") if part.strip()]
    if not selectors:
        raise ValueError("规则缺少 selector")
    return selectors

def selector_is_scoped(selector: str) -> bool:
    if not selector.startswith(SCOPE):
        return False
    remainder = selector[len(SCOPE):]
    if remainder and remainder[0] not in ".:[]>+~ 	":
        return False
    compounds = [part for part in re.split(r"\s*(?:>|\+|~|\s)\s*", remainder.strip()) if part] if remainder.strip() else []
    for compound in compounds:
        if not compound or compound[0] not in ".:[":
            return False
    return True

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str, str, tuple[str, ...]]] = []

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
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                for selector in selectors:
                    if "*" in selector:
                        raise ValueError(f"禁止通配 selector：{selector}")
                    if not selector_is_scoped(selector):
                        raise ValueError(f"越界 selector：{selector}")
                rules.append((prelude, cleaned[opening + 1:closing], contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return rules

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    if not parsed:
        errors.append("缺少样式规则")
    values = " ".join(body for _, body, _ in parsed)
    words = {word.lower() for word in re.findall(r"(?<![-_])[A-Za-z]+(?![-_])", values)}
    if re.search(r"@import|@font-face|\burl\s*\(|!important|#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(|(?:transition|animation)\s*:\s*none\b|(?:transition|animation)-(?:duration|delay)\s*:\s*0(?:s|ms)\b", cleaned, re.I):
        errors.append("样式安全边界失败")
    if words & NAMED_COLORS:
        errors.append("样式包含硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned):
        errors.append("缺少 0.01ms reduced-motion 时长")
    return errors

def assert_rejected(css: str, label: str) -> None:
    if not style_errors(css):
        raise ValueError(f"mutation 未拒绝：{label}")

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/scroll-bottom.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count("scroll-to-bottom-btn scroll-bottom-surface") == 2, "ScrollBottom marker 必须只出现在两个状态分支")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-muted", "--cpui-foreground", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color")), "CSS 未使用完整 CPUI token")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        behaviors = 0
        behaviors += expect("{showScrollBottom && (" in component, "条件挂载缺失")
        behaviors += expect("unseenBelow > 0 ?" in component and "unseenBelowLabel" in component, "未读计数分支缺失")
        behaviors += expect("title={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : \"回到底部\"}" in component, "title 未读文案契约缺失")
        behaviors += expect("aria-label={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : \"回到底部\"}" in component, "ARIA 未读文案契约缺失")
        behaviors += expect("onClick={scrollToBottom}" in component, "滚动回调缺失")
        behaviors += expect("<span className=\"scroll-to-bottom-count\">{unseenBelowLabel}</span>" in component, "未读计数元素缺失")
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "新增危险 DOM")
        behaviors += expect(not re.search(r"window\.boss|fetch\(|ipcRenderer|localStorage|sessionStorage", component), "新增运行时能力")
        assert_rejected(f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector")
        assert_rejected(f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "前缀绕过")
        assert_rejected(f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "媒体内越界 selector")
        assert_rejected(f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代")
        assert_rejected(f"{SCOPE} {{ transition: none; }}", "transition none")
        assert_rejected(f"{SCOPE} {{ animation-duration: 0s; }}", "animation 0s")
        assert_rejected(f"{SCOPE} {{ background: URL(https://example.test/a); }}", "大写 URL")
        assert_rejected(f"{SCOPE} {{ color: RGB(1, 2, 3); }}", "RGB 颜色")
        assert_rejected(f"{SCOPE} {{ color: red; }}", "命名颜色")
        assert_rejected(f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important")
        expect("check_scroll_bottom_visual.py" in docs, "技术文档缺少 ScrollBottom guard 说明")
    except (OSError, ValueError) as error:
        print(f"ScrollBottom visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ScrollBottom visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
