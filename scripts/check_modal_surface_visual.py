#!/usr/bin/env python3
"""核对弹窗基座的 CPUI 纯视觉切片，并钉住焦点、栈、键盘与遮罩契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/modal-surface.css"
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

def _check_structures(surface: str, style: str) -> int:
    count = 0
    fragments = (
        'import "../styles/modal-surface.css";',
        '"surface-backdrop modal-surface-backdrop"',
        'import { isTopModal, popModal, pushModal } from "../data/modalStack";',
        'const modalId = useRef(Symbol("modal-surface"));',
        'role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}',
    )
    count += sum(_expect(fragment in surface, f"ModalSurface 缺少 {fragment}") for fragment in fragments)
    roots = (".modal-surface-backdrop",)
    count += sum(_expect(root in style, f"CSS 未限定 {root} 作用域") for root in roots)
    scoped = all(
        any(root in line for root in roots)
        for line in style.splitlines()
        if re.search(r"\.(?:surface-|titlebar-btn)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在弹窗基座作用域内")
    tokens = (
        "--cpui-scrim",
        "--cpui-surface",
        "--cpui-border",
        "--cpui-foreground",
        "--cpui-muted",
        "--cpui-selection",
        "--cpui-space-3",
        "--cpui-space-4",
        "--cpui-space-5",
        "--cpui-space-6",
        "--cpui-control-height-md",
        "--cpui-focus-ring-width",
        "--cpui-focus-ring-color",
        "--cpui-focus-ring-offset",
        "--cpui-motion-fast",
    )
    count += _expect(all(token in style for token in tokens), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("@keyframes modal-surface-enter" in style, "缺少入场动效定义")
    return count

def _check_behaviors(surface: str, style: str) -> int:
    checks = (
        ("保留对话框语义", 'role="dialog" aria-modal="true" aria-label={title}' in surface),
        ("保留焦点陷阱与首次聚焦", "focusFirst()" in surface and "pickFocusTarget(focusable()) ?? ref.current" in surface),
        ("保留 Tab 循环边界", 'event.key === "Tab"' in surface and "items[items.length - 1]" in surface),
        ("保留 Escape 关闭与输入法放行", 'event.key === "Escape"' in surface and "event.keyCode === 229" in surface),
        ("保留浮层栈登记与出栈", "pushModal(modalId.current, backdropRef.current)" in surface and "popModal(modalId.current)" in surface),
        ("保留顶层判定后再处理键盘", "if (!isTopModal(modalId.current)) return;" in surface),
        ("保留 inert 背景裁决", "closest(\"[inert]\")" in surface),
        ("保留遮罩点击关闭与禁用短路", "if (e.target === e.currentTarget && !closeDisabled) onClose();" in surface),
        ("保留关闭按钮禁用态", "onClick={onClose} disabled={closeDisabled}" in surface),
        ("保留触发元素焦点回执", "modalReturnTarget(triggerUsable, fallback !== null)" in surface),
        ("不新增危险 DOM", all(value not in surface for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把标题或会话数据写入新属性", not re.search(r"href=|src=|title=\{", style) and "data-modal-title" not in surface),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        surface = _read(SURFACE)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(surface, style)
        behaviors = _check_behaviors(surface, style)
        _expect("check_modal_surface_visual.py" in docs, "技术文档缺少 ModalSurface guard 说明")
    except (OSError, ValueError) as error:
        print(f"ModalSurface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ModalSurface visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
