#!/usr/bin/env python3
"""核对快捷指令菜单的 CPUI 纯视觉切片与既有列表框、键盘与滚动契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/SlashCommandList.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/slash-menu.css"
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
        'import "../styles/slash-menu.css";',
        'className="popup-command-menu slash-menu-surface"',
        'id={listboxId}',
        'role={filtered.length ? "listbox" : undefined}',
        'role="option"',
        "aria-selected={isSelected}",
        'className={`popup-command-item ${isSelected ? "selected" : ""}`}',
        "filterSlashCommands(search)",
        "slashMenuVisible",
        '.popup-command-item.selected")?.scrollIntoView({ block: "nearest" })',
    )
    count = sum(_expect(fragment in component, f"SlashCommandList 缺少 {fragment}") for fragment in fragments)
    count += _expect(".slash-menu-surface" in style, "CSS 未限定 slash-menu-surface 作用域")
    scoped = all(
        ".slash-menu-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:popup-command-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在快捷指令菜单作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留列表框语义", 'role={filtered.length ? "listbox" : undefined}' in component and 'role="option"' in component),
        ("保留选中态与 aria-selected", "aria-selected={isSelected}" in component),
        ("保留选中项滚入视口", 'scrollIntoView({ block: "nearest" })' in component),
        ("保留外部点击关闭", "handleOutsideClick" in component and "document.addEventListener(\"mousedown\", handleOutsideClick)" in component),
        ("保留空态播报", 'role="status"' in component and "未找到匹配的命令" in component),
        ("保留命令过滤单一来源", "filterSlashCommands(search)" in component),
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
        _expect("check_slash_menu_visual.py" in docs, "技术文档缺少 SlashMenu guard 说明")
    except (OSError, ValueError) as error:
        print(f"SlashMenu visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SlashMenu visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
