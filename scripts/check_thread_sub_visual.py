#!/usr/bin/env python3
"""核对会话区只读子表面（顶栏、续接提示、查找栏）的 CPUI 纯视觉切片与既有键盘、焦点与播报契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/thread-sub-surface.css"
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
    component_fragments = (
        'import "../styles/thread-sub-surface.css";',
        '<div className="thread-workspace thread-sub-surface">',
        '<section className="turn-continuation-notice continuation-surface" aria-label="中断回合续接状态">',
        '<div className="thread-find-bar find-surface" role="search" aria-label="在当前聊天中查找">',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in component_fragments)
    style_fragments = (
        ".thread-sub-surface .thread-header-bar {",
        "border-bottom: 1px solid var(--cpui-border);",
        ".thread-sub-surface .continuation-surface {",
        "background: color-mix(in srgb, var(--cpui-warning) 6%, transparent);",
        ".thread-sub-surface .find-surface input:focus-visible {",
        "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
    )
    count += sum(_expect(fragment in style, f"会话区子表面样式缺少 {fragment}") for fragment in style_fragments)
    scoped = all(
        ".thread-sub-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:thread-|turn-|mode-|find-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 thread-sub-surface 作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留查找栏键盘链", 'if (event.key === "Escape") { event.preventDefault(); closeFind(); }' in component and 'if (event.key === "Enter") { event.preventDefault(); stepFind(event.shiftKey ? -1 : 1); }' in component),
        ("保留续接播报与告警", '<p role="status">正在核对持久检查点…</p>' in component and 'className="turn-continuation-error" role="alert"' in component),
        ("保留续接焦点回执", 'data-continuation-action="continue"' in component and 'continuationFocus.current = "wait"' in component),
        ("保留查找计数播报", 'className="thread-find-count" role="status"' in component),
        ("data 属性集合未扩大", data_attributes == ["data-approval-approve", "data-continuation-action", "data-focus-miss", "data-focus-miss-dismiss", "data-message-edit-confirm", "data-restart-turn"]),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不改写布局与滚动容器", not re.search(r"messages-container|messages-inner|position\s*:|z-index\s*:", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_thread_sub_visual.py" in docs, "技术文档缺少 ConversationArea 子表面视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"ThreadSub visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ThreadSub visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
