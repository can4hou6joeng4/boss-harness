#!/usr/bin/env python3
"""核对快速提问浮窗的 CPUI 纯视觉切片与既有提交/焦点/提示契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/SideChatModal.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/sidechat.css"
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
        'import "../styles/sidechat.css";',
        'className="sidechat-floating-window sidechat-surface"',
        'role="dialog"',
        'className="sidechat-header sidechat-header-surface"',
        'className="sidechat-messages sidechat-messages-surface"',
        'className="sidechat-composer sidechat-composer-surface"',
        'className="sidechat-note" role="note"',
        'className="sidechat-notice" role="status"',
        'className="sidechat-notice" role="alert"',
        "data-side-chat-send",
        "shouldFocusSideChatComposer",
        "sendFocus.current",
        "MAX_MESSAGE_TEXT_LENGTH",
        'aria-label={live ? (submitting ? "正在创建会话" : "发送提问") : "发送示例提问"}',
    )
    count = sum(_expect(fragment in component, f"SideChatModal 缺少 {fragment}") for fragment in fragments)
    count += _expect(".sidechat-surface" in style, "CSS 未限定 sidechat-surface 作用域")
    scoped = all(
        ".sidechat-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:sidechat-|send-arrow-btn|titlebar-btn)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在快速提问浮窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留发送焦点回执", "shouldFocusSideChatComposer" in component and 'sendFocus.current = "wait"' in component),
        ("保留提交禁用与回执标记", "data-side-chat-send" in component and "disabled={!canSubmit}" in component),
        ("保留长度上限提示", "MAX_MESSAGE_TEXT_LENGTH" in component and 'role="alert"' in component),
        ("保留连接与状态播报", 'role="status"' in component and "连接本地内核后才能提问。" in component),
        ("保留输入法候选保护", "isComposing" in component and "keyCode === 229" in component),
        ("保留预览示例标注", "快速提问 · 示例" in component and "PREVIEW_REPLY" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_sidechat_visual.py" in docs, "技术文档缺少 SideChatModal guard 说明")
    except (OSError, ValueError) as error:
        print(f"SideChatModal visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SideChatModal visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
