#!/usr/bin/env python3
"""核对连接与模型设置分区的 CPUI 纯视觉切片与既有动作/回执契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/connection.css"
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
        'import "../styles/connection.css";',
        '<div className="connection-surface">',
        'data-connection-action="reconnect"',
        'data-connection-action="refresh"',
        'data-connection-action="manual"',
        'data-model-action="reload"',
        'data-model-action="reset"',
        'data-model-action="restart"',
        "shouldFocusConnectionAction",
        'role="status"',
        'role="alert"',
    )
    count = sum(_expect(fragment in component, f"ConnectionSettings 缺少 {fragment}") for fragment in fragments)
    count += _expect(component.count("data-connection-action") == 4, "data-connection-action 数量变化")
    count += _expect(".connection-surface" in style, "CSS 未限定 connection-surface 作用域")
    scoped = all(
        ".connection-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:settings-|connection-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在连接分区作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-success", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留动作焦点回执", "shouldFocusConnectionAction" in component and "actionFocus" in component),
        ("保留模型重载与重置回执", 'data-model-action="reload"' in component and 'data-model-action="reset"' in component),
        ("保留重启确认", "modelRestartArmed" in component and "modelRestartNeedsConfirm" in component),
        ("保留状态与告警播报", 'role="status"' in component and 'role="alert"' in component),
        ("保留登录状态区分", "connection-login-status" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把端点或凭据写入新属性", not re.search(r"href=|src=|data-(?!connection-action|model-action|model-restart|model-reset|model-load|model-test|model-pending|model-recovery|model-loading|model-draft)[a-z-]+=\{", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_connection_visual.py" in docs, "技术文档缺少 Connection guard 说明")
    except (OSError, ValueError) as error:
        print(f"Connection visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Connection visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
