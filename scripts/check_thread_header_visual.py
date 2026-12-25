#!/usr/bin/env python3
"""核对会话区顶栏与模式分段的 CPUI 纯视觉切片与既有模式切换契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/thread-header-surface.css"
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
        'import "../styles/thread-header-surface.css";',
        '<div className="thread-header-bar thread-header-surface">',
        '<div className="thread-header-title" title={firstUserMsg || "会话详情"}>',
        '<div className="mode-segmented-control">',
        'className={`mode-segment-btn ${currentMode === "plan" ? "active" : ""}`}',
        'className={`mode-segment-btn ${currentMode === "ask" ? "active" : ""}`}',
        'className={`mode-segment-btn ${currentMode === "agent" ? "active" : ""}`}',
        'onClick={() => onModeChange("plan")}',
        'onClick={() => onModeChange("ask")}',
        'onClick={() => onModeChange("agent")}',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    count += _expect(".thread-header-surface" in style, "CSS 未限定 thread-header-surface 作用域")
    scoped = all(
        ".thread-header-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:thread-header|mode-segment)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在顶栏作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-background", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留顶栏根标记", component.count('<div className="thread-header-bar thread-header-surface">') == 1),
        ("保留三个模式切换按钮", all(component.count(f'onModeChange("{mode}")') == 1 for mode in ("plan", "ask", "agent"))),
        ("保留模式激活态绑定", 'currentMode === "plan" ? "active" : ""' in component and 'currentMode === "agent" ? "active" : ""' in component),
        ("保留预览禁用说明", 'disabled={!simulateLocal}' in component and "当前连接暂不支持 Plan 模式" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把会话数据写入新属性", not re.search(r"href=|src=|data-[a-z-]+=\{[^}]*(?:threadId|itemId|firstUserMsg)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_thread_header_visual.py" in docs, "技术文档缺少 ThreadHeader guard 说明")
    except (OSError, ValueError) as error:
        print(f"ThreadHeader visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ThreadHeader visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
