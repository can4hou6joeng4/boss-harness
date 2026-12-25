#!/usr/bin/env python3
"""核对队列完整输入弹窗的 CPUI 纯视觉切片与既有复制/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/QueueInputDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/queue-input-dialog.css"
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
        'import "../styles/queue-input-dialog.css";',
        'className="dialog-form queue-input-dialog queue-input-view-dialog"',
        'ModalSurface',
        'title="队列消息完整输入"',
        'onClose={props.onClose}',
        'returnFocus={props.returnFocus}',
        'queuePauseDetail(item, retryAvailable)',
        'queueStatusLabel(item)',
        '只读展示持久化正文，关闭不会重新提交或修改队列',
        'queue-input-facts',
        'compactionLabel(item.autoCompaction)',
        '<pre className="turn-queue-full-input">{input || "（空输入）"}</pre>',
        'copyFeedback.ok ? "queue-input-copy-status" : "queue-input-copy-error"',
        'role="status"',
        'disabled={!input}',
        'title="复制持久化正文，不会重新提交或修改队列"',
        'onClick={onCopy}',
        '复制完整输入',
    )
    count = sum(_expect(fragment in component, f"QueueInputDialog 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".queue-input-view-dialog") >= 14, "队列完整输入 CSS 未保持完整作用域")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留正文纯文本投影", '<pre className="turn-queue-full-input">{input || "（空输入）"}</pre>' in component),
        ("保留复制回执状态区", 'role="status"' in component and "copyFeedback" in component),
        ("保留复制禁用条件", "disabled={!input}" in component),
        ("保留复制回调", "onClick={onCopy}" in component),
        ("保留弹窗焦点回执", "returnFocus={props.returnFocus}" in component),
        ("保留状态与暂停说明", "queuePauseDetail" in component and "queueStatusLabel" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", component)),
        ("不把正文写入新属性", not re.search(r"data-[a-z-]*=\{input", component) and not re.search(r"(?:href|src)=", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_queue_input_dialog_visual.py" in docs, "技术文档缺少 QueueInputDialog guard 说明")
    except (OSError, ValueError) as error:
        print(f"QueueInputDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"QueueInputDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
