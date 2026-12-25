#!/usr/bin/env python3
"""核对重置确认、键盘快捷键与会话回溯弹窗的 CPUI 纯视觉切片与既有交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
REVERT = "apps/desktop/src/renderer/src/components/RevertConfirmModal.tsx"
SHORTCUTS = "apps/desktop/src/renderer/src/components/KeyboardShortcutsModal.tsx"
REWIND = "apps/desktop/src/renderer/src/components/RewindOverlay.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/small-dialogs.css"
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

def _check_structures(revert: str, shortcuts: str, rewind: str, style: str) -> int:
    count = 0
    revert_fragments = (
        'import "../styles/small-dialogs.css";',
        'className="compact-dialog revert-confirm-surface"',
        'className="dialog-form revert-confirm-form"',
        'title="重置示例变更"',
        "重置示例",
    )
    count += sum(_expect(fragment in revert, f"RevertConfirmModal 缺少 {fragment}") for fragment in revert_fragments)
    shortcuts_fragments = (
        'import "../styles/small-dialogs.css";',
        'className="shortcuts-dialog shortcuts-surface"',
        'className="shortcuts-content shortcuts-content-surface"',
        'title="键盘快捷键"',
        "shortcutKeyLabel(keys, platform)",
        "currentCommandPlatform",
    )
    count += sum(_expect(fragment in shortcuts, f"KeyboardShortcutsModal 缺少 {fragment}") for fragment in shortcuts_fragments)
    rewind_fragments = (
        'import "../styles/small-dialogs.css";',
        'className="rewind-dialog rewind-overlay-surface"',
        'className="dialog-form rewind-overlay-form"',
        'className="rewind-points rewind-points-surface"',
        'data-rewind-owner',
        'type="radio" name="rewind-point"',
        'checked={selected === index}',
        "onConfirmRewind(point.count)",
        "当前没有可回溯的消息。",
    )
    count += sum(_expect(fragment in rewind, f"RewindOverlay 缺少 {fragment}") for fragment in rewind_fragments)
    scoped_roots = (".revert-confirm-surface", ".shortcuts-surface", ".rewind-overlay-surface")
    count += sum(_expect(root in style, f"CSS 未限定 {root} 作用域") for root in scoped_roots)
    scoped = all(
        any(root in line for root in scoped_roots)
        for line in style.splitlines()
        if re.search(r"\.(?:revert-confirm-form|shortcuts-content-surface|shortcut-row|rewind-point|rewind-points-surface|context-panel-|dialog-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在三个弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(revert: str, shortcuts: str, rewind: str, style: str) -> int:
    checks = (
        ("保留重置确认回调", "onConfirm(); onClose();" in revert),
        ("保留平台快捷键标签", "shortcutKeyLabel(keys, platform)" in shortcuts and "currentCommandPlatform()" in shortcuts),
        ("保留回溯目标固定标记", "data-rewind-owner" in rewind),
        ("保留单选选中态", 'checked={selected === index}' in rewind and "setSelected(index)" in rewind),
        ("保留空列表提示", "当前没有可回溯的消息。" in rewind),
        ("保留确认回调与禁用", "onConfirmRewind(point.count)" in rewind and "disabled={!points[selected]}" in rewind),
        ("不新增危险 DOM", all(all(value not in source for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")) for source in (revert, shortcuts, rewind))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把会话数据写入新属性", not re.search(r"href=|src=|data-(?!rewind-owner)[a-z-]+=\{[^}]*(?:sha256|threadId)", rewind)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        revert = _read(REVERT)
        shortcuts = _read(SHORTCUTS)
        rewind = _read(REWIND)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(revert, shortcuts, rewind, style)
        behaviors = _check_behaviors(revert, shortcuts, rewind, style)
        _expect("check_small_dialogs_visual.py" in docs, "技术文档缺少 SmallDialogs guard 说明")
    except (OSError, ValueError) as error:
        print(f"SmallDialogs visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SmallDialogs visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
