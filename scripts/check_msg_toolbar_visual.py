#!/usr/bin/env python3
"""核对消息底部快捷工具栏的 CPUI 纯视觉切片：作用域令牌样式与图标按钮无障碍契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/msg-toolbar.css"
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
        'import "../styles/msg-toolbar.css";',
        '<div className="msg-action-toolbar msg-toolbar-surface">',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.msg-toolbar-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 5, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".msg-toolbar-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-muted", "--cpui-foreground", "--cpui-accent")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留复制按钮无障碍名", 'aria-label="复制"' in component),
        ("保留反馈切换按压语义", 'aria-pressed={feedback[item.id] === "up"}' in component and 'aria-pressed={feedback[item.id] === "down"}' in component),
        ("保留复制回执播报", 'role="status"' in component and "已复制" in component),
        ("保留引用回填焦点", "textareaRef.current?.focus();" in component),
        ("保留重试禁用原因", "disabled={retryBlocked !== null}" in component),
        ("不扩大图标按钮类名匹配面", component.count('className="msg-action-btn"') + component.count("className={`msg-action-btn ") == 6),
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
        _expect("check_msg_toolbar_visual.py" in docs, "技术文档缺少 MsgToolbar guard 说明")
    except (OSError, ValueError) as error:
        print(f"MsgToolbar visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"MsgToolbar visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
