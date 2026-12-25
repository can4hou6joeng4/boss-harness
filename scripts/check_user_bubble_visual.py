#!/usr/bin/env python3
"""核对用户消息气泡的 CPUI 纯视觉切片：作用域令牌样式与会话消息行为契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/user-bubble.css"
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
        'import "../styles/user-bubble.css";',
        '<div className="user-bubble user-bubble-surface">{item.content}</div>',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".user-bubble-surface") >= 4, "气泡作用域规则过少")
    count += _expect("user-bubble-surface" in style and ":has(" in style, "行内子元素未通过 :has 限定在气泡作用域内")
    count += _expect(all(token in style for token in ("--cpui-accent", "--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-danger")), "CSS 未使用完整 CPUI token")
    count += _expect("--cpui-focus-ring-width" in style and "--cpui-focus-ring-color" in style, "查找/焦点高亮未使用 CPUI focus 令牌")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留消息 DOM id", 'id={"message-" + item.id}' in component),
        ("保留查找匹配状态类", '" is-find-match"' in component and '" is-find-current"' in component),
        ("保留焦点闪现状态类", '" is-focus-target"' in component),
        ("保留技能 chips 播报", "aria-label={`本回合技能：" in component),
        ("保留上下文编辑徽标分支", 'className={`context-edit-badge ${item.contextEdit?.excluded ? "excluded" : "replaced"}`}' in component),
        ("保留行内操作按钮语义", 'data-restart-turn={item.turnId}' in component and "aria-label=\"编辑消息\"" in component),
        ("保留消息可选中文本", "white-space: pre-wrap" not in style),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_user_bubble_visual.py" in docs, "技术文档缺少 UserBubble guard 说明")
    except (OSError, ValueError) as error:
        print(f"UserBubble visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"UserBubble visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
