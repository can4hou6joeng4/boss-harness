#!/usr/bin/env python3
"""核对弹出菜单的 CPUI 纯视觉切片与既有焦点、定位和菜单行为契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/Popover.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/popover-surface.css"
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
        'import "../styles/popover-surface.css";',
        "ui-popover ui-popover-portal popover-surface",
    )
    count = sum(_expect(fragment in component, f"Popover 组件缺少 {fragment}") for fragment in component_fragments)
    style_fragments = (
        ".ui-popover.ui-popover-portal.popover-surface {",
        "background: var(--cpui-surface);",
        "color: var(--cpui-foreground);",
        "border: 1px solid var(--cpui-border);",
        "box-shadow: var(--shadow-popup);",
    )
    count += sum(_expect(fragment in style, f"Popover 样式缺少 {fragment}") for fragment in style_fragments)
    scoped = all(
        ".ui-popover.ui-popover-portal.popover-surface" in line
        for line in style.splitlines()
        if re.search(r"\.ui-popover", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 popover-surface 作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect(not re.search(r"position\s*:|z-index\s*:|pointer-events\s*:", style), "视觉层不得改写定位、层级或指针行为")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留菜单语义", 'role="menu"' in component and "data-popover=" in component),
        ("保留侧栏方向标记", "data-side={position?.side ?? side ?? (above ? \"top\" : \"bottom\")}" in component),
        ("保留菜单项行为标记", "data-menu-keep-open" in component and "data-menu-row" in component),
        ("data 属性集合未扩大", data_attributes == ["data-menu-autofocus", "data-menu-keep-open", "data-menu-row", "data-popover", "data-side"]),
        ("保留焦点结算逻辑", "focusFirst(menu, focusOnOpen)" in component and "repositionRef.current?.()" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把菜单内容写入新属性", "href=" not in component and "src=" not in component),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_popover_visual.py" in docs, "技术文档缺少 Popover 视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"Popover visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Popover visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
