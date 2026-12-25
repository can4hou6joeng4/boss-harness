#!/usr/bin/env python3
"""核对任务队列面板的 CPUI 纯视觉切片与既有队列焦点/live-region 契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/queue-panel-surface.css"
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
        'import "../styles/queue-panel-surface.css";',
        '<section className="turn-queue turn-queue-surface" aria-label="任务队列">',
        '<span className="visually-hidden" role="status">{liveStatus}</span>',
        '<div className="turn-queue-heading">',
        '<p className="turn-queue-stale" role="status">',
        '<p className="turn-queue-note" role="status">',
        '<p className="turn-queue-error" role="status">',
        '<div className="turn-queue-batch">',
        '<div className="turn-queue-item-copy">',
        'className="turn-queue-refresh"',
        'className="turn-queue-show-all"',
        'className="turn-queue-expand"',
        'className="turn-queue-edit"',
        'className="turn-queue-steer"',
        'className="turn-queue-retry"',
        'className="turn-queue-batch-remove"',
        'className="turn-queue-batch-stop"',
    )
    count = sum(_expect(fragment in component, f"QueuePanel 缺少 {fragment}") for fragment in fragments)
    count += _expect(".turn-queue-surface" in style, "CSS 未限定 turn-queue-surface 作用域")
    scoped = all(
        ".turn-queue-surface" in line
        for line in style.splitlines()
        if re.search(r"\.turn-queue", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在任务队列作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-success", "--cpui-danger", "--cpui-warning", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留队列根标记", component.count('<section className="turn-queue turn-queue-surface" aria-label="任务队列">') == 1),
        ("保留队列摘要 live region", '<span className="visually-hidden" role="status">{liveStatus}</span>' in component),
        ("保留待处理计数标记", "data-queue-pending={pendingCount}" in component),
        ("保留有界投影标记", "data-queue-total={total}" in component and 'data-queue-truncated={kernelHidden ? "true" : "false"}' in component),
        ("保留逐项操作标记", all(f"data-queue-{name}={{item.id}}" in component for name in ("view", "edit", "steer", "retry"))),
        ("保留焦点回归目标", 'closest<HTMLElement>(".turn-queue")' in component),
        ("不改动 data-queue 标记数量", component.count("data-queue-") == 25),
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
        _expect("check_queue_panel_visual.py" in docs, "技术文档缺少 QueuePanel guard 说明")
    except (OSError, ValueError) as error:
        print(f"QueuePanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"QueuePanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
