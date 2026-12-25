#!/usr/bin/env python3
"""核对首页 CPUI 纯视觉切片与既有草稿确认、焦点与播报契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/HomeView.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/home-surface.css"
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
        'import "../styles/home-surface.css";',
        '<div className="home-screen home-surface" data-screen-label="新聊天">',
    )
    count = sum(_expect(fragment in component, f"HomeView 缺少 {fragment}") for fragment in component_fragments)
    style_fragments = (
        ".home-surface .home-emblem {",
        "color: var(--cpui-accent);",
        ".home-surface .home-suggestion-confirm {",
        "border: 1px solid color-mix(in srgb, var(--cpui-warning) 35%, var(--cpui-border));",
        ".home-surface .status-dot {",
        "background: var(--cpui-success);",
        ".home-surface .status-dot.preview {",
        ".home-surface .workspace-status {",
        "color: var(--cpui-muted);",
        ".home-surface .home-project-picker>button {",
        "transition: color var(--cpui-motion-fast), background var(--cpui-motion-fast);",
    )
    count += sum(_expect(fragment in style, f"首页表面样式缺少 {fragment}") for fragment in style_fragments)
    scoped = all(
        ".home-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:home-|status-|workspace-status)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 home-surface 作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留建议卡确认文案", "<span>建议会替换当前未发送的草稿。</span>" in component),
        ("保留模板确认文案", "<span>{templateConfirmText(props.draft)}</span>" in component),
        ("保留新任务确认按钮", '<button type="button" disabled={draftBusy} onClick={() => { props.onResolveNewTask?.(true); ref.current?.focus(); }}>丢弃草稿并开始</button>' in component),
        ("保留建议焦点回执", "setValue(pendingSuggestion); ref.current?.focus();" in component),
        ("保留草稿忙判定", "const draftBusyNow = () => draftRef.current.pendingReads > 0 || draftRef.current.submitting;" in component),
        ("保留工作区状态播报", '<div className="workspace-status" role="status">' in component),
        ("保留只读默认边界", 'props.harnessUp ? "已连接本地招聘 Harness" : "本地招聘 Harness 未连接"' in component and "对外操作由你确认" in component and "新会话默认只读" in component),
        ("保留项目选择语义", 'aria-haspopup="menu"' in component and 'role="menuitemradio"' in component),
        ("data 属性集合未扩大", data_attributes == ["data-home-new-task-confirm", "data-home-suggestion-confirm", "data-home-template-confirm", "data-screen-label"]),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不改写布局与滚动容器", not re.search(r"home-content\s*\{|position\s*:|z-index\s*:", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_home_visual.py" in docs, "技术文档缺少首页视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"Home visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Home visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
