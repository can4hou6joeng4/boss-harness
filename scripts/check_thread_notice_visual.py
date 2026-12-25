#!/usr/bin/env python3
"""核对会话区续接提示与查找栏的 CPUI 纯视觉切片与既有播报/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/thread-notice-surface.css"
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
        'import "../styles/thread-notice-surface.css";',
        '<section className="turn-continuation-notice turn-continuation-surface" aria-label="中断回合续接状态">',
        '<div className="turn-continuation-heading">',
        '<p className="turn-continuation-warning">',
        '<p className="turn-continuation-error" role="alert">',
        'data-continuation-action="continue"',
        '<div className="thread-find-bar thread-find-surface" role="search" aria-label="在当前聊天中查找">',
        '<label className="thread-find-details"',
        '<span className="thread-find-count" role="status"',
        'className="thread-find-close"',
        '<div className="message-edit-confirm thread-notice-surface" role="alert" data-message-edit-confirm>',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    count += _expect(".turn-continuation-surface" in style and ".thread-find-surface" in style, "CSS 未限定两个作用域根 class")
    scoped = all(
        (".turn-continuation-surface" in line or ".thread-find-surface" in line)
        for line in style.splitlines()
        if re.search(r"\.(?:turn-continuation|thread-find)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在两个作用域内")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留续接提示根标记", component.count('<section className="turn-continuation-notice turn-continuation-surface" aria-label="中断回合续接状态">') == 1),
        ("保留续接操作回执标记", component.count('data-continuation-action="continue"') == 1),
        ("保留续接焦点结算", "shouldFocusContinuationTarget" in component and "continuationFocus.current" in component),
        ("保留查找栏语义", 'role="search" aria-label="在当前聊天中查找"' in component),
        ("保留匹配计数播报", '<span className="thread-find-count" role="status"' in component),
        ("保留错误与状态告警", '<p className="turn-continuation-error" role="alert">' in component),
        ("保留查找关闭焦点回执", "findCloseFocusPlan" in component and "findReturnFocus" in component),
        ("保留消息编辑确认回执", component.count('data-message-edit-confirm') == 1 and 'className="message-edit-confirm thread-notice-surface"' in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把会话数据写入新属性", not re.search(r"href=|src=|data-[a-z-]+=\{[^}]*(?:threadId|itemId|findQuery)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_thread_notice_visual.py" in docs, "技术文档缺少 ThreadNotice guard 说明")
    except (OSError, ValueError) as error:
        print(f"ThreadNotice visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ThreadNotice visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
