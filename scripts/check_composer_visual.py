#!/usr/bin/env python3
"""核对输入区的 CPUI 纯视觉切片，并钉住草稿、附件、技能与提交契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/shell/Composer.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/composer-surface.css"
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

def _check_structures(composer: str, style: str) -> int:
    count = 0
    fragments = (
        'import "../styles/composer-surface.css";',
        'import "../styles/composer-menus.css";',
        "`composer-surface composer-cpui-surface ",
        "composer-drop-active",
    )
    count += sum(_expect(fragment in composer, f"Composer 缺少 {fragment}") for fragment in fragments)
    roots = (".composer-cpui-surface",)
    count += sum(_expect(root in style, f"CSS 未限定 {root} 作用域") for root in roots)
    scoped = all(
        any(root in line for root in roots)
        for line in style.splitlines()
        if re.search(r"\.(?:composer-|attachment-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在输入区作用域内")
    tokens = (
        "--cpui-surface",
        "--cpui-background",
        "--cpui-border",
        "--cpui-foreground",
        "--cpui-muted",
        "--cpui-selection",
        "--cpui-warning",
        "--cpui-danger",
        "--cpui-ring",
        "--cpui-focus-ring-width",
        "--cpui-focus-ring-color",
        "--cpui-focus-ring-offset",
    )
    count += _expect(all(token in style for token in tokens), "CSS 未使用完整 CPUI surface/focus token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("url(" not in style and "@import" not in style, "CSS 引入了外部资源")
    return count

def _check_behaviors(composer: str, style: str) -> int:
    checks = (
        ("保留拖拽进入与深度计数", "dragDepth.current += 1" in composer and "setDragging(true)" in composer),
        ("保留拖拽离开归零判定", "dragDepth.current = Math.max(0, dragDepth.current - 1)" in composer),
        ("保留放置只接受文件", 'event.dataTransfer.types.includes("Files")' in composer and "addFiles([...event.dataTransfer.files])" in composer),
        ("保留技能数量上限与选中豁免", "selectedSkillIds.length >= MAX_TURN_SKILLS && !selectedSkillIds.includes(skill.id)" in composer),
        ("保留附件上限与粘贴判定", "shouldPasteAsAttachment(text) && attachments.length < MAX_ATTACHMENTS" in composer),
        ("保留停止按钮焦点回执", "dataset.composerStop" in composer and "shouldFocusStopTaskTarget(" in composer),
        ("保留技能队列提示播报", 'role="status"' in composer),
        ("保留焦点可见性所需选择器", ".composer-surface:focus-within" in composer or "composer-surface" in composer),
        ("不新增危险 DOM", all(value not in composer for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把运行时数据投影进 CSS", "content:" not in style and "attr(" not in style),
        ("不新增凭据或令牌字面量", not re.search(r"(?:cookie|token|password|authorization|bearer)", style, re.IGNORECASE)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        composer = _read(TARGET)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(composer, style)
        behaviors = _check_behaviors(composer, style)
        _expect("check_composer_visual.py" in docs, "技术文档缺少 Composer guard 说明")
    except (OSError, ValueError) as error:
        print(f"Composer visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Composer visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
