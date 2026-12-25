#!/usr/bin/env python3
"""核对提示浮层的 CPUI 纯视觉切片与既有无障碍、定位和指针契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/Tooltip.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/tooltip-surface.css"
LEGACY_STYLE = "apps/desktop/src/renderer/src/styles/tooltip.css"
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
        'import "../styles/tooltip-surface.css";',
        'className="tooltip-anchor"',
    )
    style_fragments = (
        ".tooltip-anchor .ui-tooltip {",
        "background: var(--cpui-surface);",
        "color: var(--cpui-foreground);",
        "border: 1px solid var(--cpui-border);",
    )
    count = sum(_expect(fragment in component, f"Tooltip 组件缺少 {fragment}") for fragment in component_fragments)
    count += sum(_expect(fragment in style, f"Tooltip 样式缺少 {fragment}") for fragment in style_fragments)
    count += _expect(style.count(".tooltip-anchor .ui-tooltip") >= 2, "CSS 缺少浮层后代选择器覆盖")
    scoped = all(
        ".tooltip-anchor" in line
        for line in style.splitlines()
        if re.search(r"\.ui-tooltip", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 tooltip-anchor 作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    legacy = _read(LEGACY_STYLE)
    count += _expect("prefers-reduced-motion" in legacy, "旧 tooltip.css 的减少动效块被改动")
    count += _expect("position" not in style, "视觉层不得改写定位行为")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留提示锚点标记", 'className="tooltip-anchor"' in component),
        ("保留浮层无障碍契约", 'className="ui-tooltip"' in component and 'aria-hidden="true"' in component),
        ("保留常驻描述节点", 'className="visually-hidden" role="tooltip"' in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把提示内容写入新属性", not re.search(r"href=|src=", component)),
        ("不给浮层新增 data 属性", not re.search(r"data-tooltip|data-ui-tooltip", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_tooltip_visual.py" in docs, "技术文档缺少 Tooltip 视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"Tooltip visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Tooltip visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
