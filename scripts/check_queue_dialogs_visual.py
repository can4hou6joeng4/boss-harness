#!/usr/bin/env python3
"""核对排队消息编辑、撤回与批量撤回弹窗的 CPUI 纯视觉切片与既有契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/queue-dialogs.css"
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
        'import "../styles/queue-dialogs.css";',
        'className="queue-edit-surface"',
        'className="dialog-form queue-input-dialog queue-edit-form"',
        'title="编辑排队消息"',
        'className="queue-remove-dialog queue-remove-surface"',
        'className="dialog-form queue-input-dialog queue-remove-form"',
        'title="撤回排队消息"',
        'className="queue-remove-dialog queue-batch-remove-dialog queue-batch-remove-surface"',
        'className="dialog-form queue-input-dialog queue-batch-remove-form"',
        'title="撤回暂停消息"',
        'data-queue-remove-input',
        "queue-input-editor",
        "confirmEditClose",
        "saveEdit",
        "confirmRemove",
        "removeAll",
    )
    count = sum(_expect(fragment in component, f"QueuePanel 缺少 {fragment}") for fragment in fragments)
    scoped_roots = (".queue-edit-surface", ".queue-remove-surface", ".queue-batch-remove-surface")
    count += sum(_expect(root in style, f"CSS 未限定 {root} 作用域") for root in scoped_roots)
    scoped = all(
        any(root in line for root in scoped_roots)
        for line in style.splitlines()
        if re.search(r"\.(?:queue-|turn-queue-|dialog-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在排队弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留编辑保存回调", "saveEdit" in component and "confirmEditClose" in component),
        ("保留撤回与批量撤回回调", "confirmRemove" in component and "removeAll" in component),
        ("保留未保存关闭确认", "有未保存的修改；再次关闭将丢弃。" in component),
        ("保留正文预览标记", "data-queue-remove-input" in component),
        ("保留忙碌禁用", "closeDisabled={saving}" in component and "closeDisabled={removeBusy" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把队列数据写入新属性", not re.search(r"href=|src=|data-(?!queue-)[a-z-]+=", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_queue_dialogs_visual.py" in docs, "技术文档缺少 QueueDialogs guard 说明")
    except (OSError, ValueError) as error:
        print(f"QueueDialogs visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"QueueDialogs visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
