#!/usr/bin/env python3
"""核对聊天工具块与思考块的 CPUI 纯视觉切片与既有展开/定位契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/chat-blocks.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "../styles/chat-blocks.css";',
        'className="thinking-block thinking-block-surface"',
        'className="tool-block tool-block-surface"',
        'onToggle={event => rememberBlock(item.id, "thinking", event.currentTarget.open)}',
        'onToggle={event => rememberBlock(item.id, "tool", event.currentTarget.open)}',
        'className="tool-summary"',
        'className="tool-code-preview"',
        'className="tool-source-reference"',
        "tool-outcome-badge",
        "tool-outcome-meta",
        "<ToolResultDetails",
        "<ToolTiming",
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    count += _expect(".tool-block-surface" in style and ".thinking-block-surface" in style, "CSS 未限定两个块作用域")
    scoped = all(
        any(root in line for root in (".tool-block-surface", ".thinking-block-surface"))
        for line in style.splitlines()
        if re.search(r"\.(?:tool-|thinking-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在工具块与思考块作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留展开状态记忆", 'rememberBlock(item.id, "thinking", event.currentTarget.open)' in component and 'rememberBlock(item.id, "tool", event.currentTarget.open)' in component),
        ("保留定位锚点选择器", 'reveal("details.tool-block", folded.tool)' in component and 'reveal("details.thinking-block", folded.thinking)' in component),
        ("保留折叠恢复扫描", 'querySelectorAll<HTMLDetailsElement>("details.tool-block, details.thinking-block")' in component),
        ("保留工具结果与耗时子组件", "<ToolResultDetails" in component and "<ToolTiming" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把工具数据写入新属性", not re.search(r"href=|src=|data-[a-z-]*=\{[^}]*(?:resultRef|sha256)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_chat_blocks_visual.py" in docs, "技术文档缺少 ChatBlocks guard 说明")
    except (OSError, ValueError) as error:
        print(f"ChatBlocks visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ChatBlocks visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
