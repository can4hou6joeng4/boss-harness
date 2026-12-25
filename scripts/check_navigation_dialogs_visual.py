#!/usr/bin/env python3
"""核对导航栏弹窗（自定导航栏与使用说明）的 CPUI 纯视觉切片与既有排序/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/navigation-dialogs.css"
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
        'import "../styles/navigation-dialogs.css";',
        'import "../styles/navigation-menus.css";',
        'title="自定导航栏"',
        'className="navigation-customize-dialog"',
        'title="使用 BOSS Harness"',
        'className="workspace-help-dialog"',
        'onClose={closeCustomize}',
        'openCustomize',
        'finishReorder',
        'pickReorder',
        'moveGrabbed',
        'setLayout',
        'reorderStatus',
        'role="status"',
        'aria-live="polite"',
        'aria-atomic="true"',
        'aria-checked={layout.pinned.includes(item.id)}',
        'aria-pressed={grabbed === item.id}',
        'aria-describedby={reorderHintId}',
        'props.onOpenShortcuts()',
        '恢复默认',
    )
    count = sum(_expect(fragment in component, f"NavigationRail 缺少 {fragment}") for fragment in fragments)
    count += _expect(".navigation-customize-dialog" in style, "自定导航栏 CSS 未限定作用域")
    count += _expect(".workspace-help-dialog" in style, "使用说明 CSS 未限定作用域")
    scoped = all(
        ".navigation-customize-dialog" in line or ".workspace-help-dialog" in line
        for line in style.splitlines()
        if re.search(r"\.(?:navigation-reorder-hint|navigation-customize-row|workspace-help-content|navigation-customize-content|navigation-customize-footer|navigation-customize-fixed|navigation-reorder-status|navigation-visibility-toggle|navigation-drag-handle|navigation-storage-warning)", line)
    )
    count += _expect(scoped, "CSS 选择器未全部限定在弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留拖放与键盘排序", all(value in component for value in ("onDragStart", "onDrop", "pickReorder", "moveGrabbed"))),
        ("保留固定开关", 'aria-checked={layout.pinned.includes(item.id)}' in component),
        ("保留排序状态播报", 'role="status"' in component and 'aria-live="polite"' in component and 'aria-atomic="true"' in component),
        ("保留恢复默认与完成", "恢复默认" in component and "closeCustomize" in component),
        ("保留使用说明快捷键入口", "props.onOpenShortcuts()" in component),
        ("保留键盘排序提示", "排序柄支持空格或回车拿起" in component),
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
        _expect("check_navigation_dialogs_visual.py" in docs, "技术文档缺少 NavigationRail 弹窗 guard 说明")
    except (OSError, ValueError) as error:
        print(f"NavigationRail 弹窗 visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"NavigationRail dialogs visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
