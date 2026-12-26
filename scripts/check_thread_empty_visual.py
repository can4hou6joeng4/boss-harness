#!/usr/bin/env python3
"""核对会话空态与加载态的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-empty.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".thread-empty-surface"

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _matching_brace(text: str, opening: int) -> int:
    depth = 1
    index = opening + 1
    while index < len(text):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1

def _selectors(css: str) -> list[str]:
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found: list[str] = []
    def walk(start: int, end: int) -> None:
        cursor = start
        while cursor < end:
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                return
            closing = _matching_brace(cleaned[:end], opening)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude_start = cursor
            nested = cleaned.rfind("}", cursor, opening)
            if nested >= 0:
                prelude_start = nested + 1
            prelude = cleaned[prelude_start:opening].strip()
            if prelude and not prelude.startswith("@"):
                found.extend(part.strip() for part in prelude.split(",") if part.strip())
            walk(opening + 1, closing)
            cursor = closing + 1
    walk(0, len(cleaned))
    return found

def _selector_errors(css: str) -> list[str]:
    errors: list[str] = []
    for selector in _selectors(css):
        if selector != SCOPE and not selector.startswith(f"{SCOPE} ") and not selector.startswith(f"{SCOPE} >") and not selector.startswith(f"{SCOPE}:") and not selector.startswith(f"{SCOPE}["):
            errors.append(f"越界选择器：{selector}")
        if "*" in selector:
            errors.append(f"禁止通配后代：{selector}")
    return errors

def _style_errors(css: str) -> list[str]:
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    errors = _selector_errors(cleaned)
    forbidden = (
        (r"@import\b|@font-face\b|\burl\s*\(", "外部资源"),
        (r"!important\b", "important"),
        (r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(", "硬编码颜色"),
        (r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)-(?:duration|delay)\s*:\s*0s\b", "无效动效"),
    )
    for pattern, label in forbidden:
        if re.search(pattern, cleaned, re.I):
            errors.append(f"{label}")
    return errors

def _assert_rejected(css: str, label: str) -> None:
    if not _style_errors(css):
        raise ValueError(f"变异未被拒绝：{label}")

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = 0
        structures += _expect(component.count('import "../styles/thread-empty.css";') == 1, "样式导入必须唯一")
        structures += _expect('<div className="conversation-empty conversation-loading thread-empty-surface">' in component, "加载态 marker 缺失")
        structures += _expect('<div className="conversation-empty thread-empty-surface">' in component, "空态 marker 缺失")
        structures += _expect(style.count(SCOPE) >= 8, "空态 scoped 规则不足")
        structures += _expect(all(token in style for token in ("--cpui-muted", "--cpui-foreground", "--cpui-accent", "--cpui-space-5")), "CPUI token 不完整")
        structures += _expect("@media (max-width: 640px)" in style, "窄窗规则缺失")
        structures += _expect("@media (prefers-reduced-motion: reduce)" in style, "reduced-motion 规则缺失")
        structures += _expect(not _selector_errors(style), "存在越界或通配 selector")
        behaviors = 0
        behaviors += _expect("{!messages.length && !running && (loadingHistory" in component, "加载态优先分支缺失")
        behaviors += _expect("读取完成前不会把会话显示为空。" in component, "加载态文案缺失")
        behaviors += _expect("开始这个聊天" in component and "在下方输入你的招聘任务。" in component, "空态引导文案缺失")
        behaviors += _expect("!running && (loadingHistory" in component, "运行中空态保护缺失")
        behaviors += _expect("transition-duration: 0.01ms" in style and "animation-duration: 0.01ms" in style, "reduced-motion 未使用近零时长")
        behaviors += _expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "新增危险 DOM")
        behaviors += _expect(not _style_errors(style), "样式存在安全边界问题")
        behaviors += _expect("check_thread_empty_visual.py" in docs, "技术参考缺少 guard 说明")
        _assert_rejected(f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector")
        _assert_rejected(f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "前缀绕过")
        _assert_rejected(f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "媒体内越界 selector")
        _assert_rejected(f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代")
        _assert_rejected(f"{SCOPE} {{ transition: none; }}", "transition none")
        _assert_rejected(f"{SCOPE} {{ background: URL(https://example.test/a); }}", "大写 URL")
    except (OSError, ValueError) as error:
        print(f"ThreadEmpty visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ThreadEmpty visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
