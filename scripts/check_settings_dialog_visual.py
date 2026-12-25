#!/usr/bin/env python3
"""核对设置弹窗的 CPUI 纯视觉切片与既有焦点、分区和保存契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/settings-surface.css"
FOCUS_STYLE = "apps/desktop/src/renderer/src/styles/settings.css"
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
        'import "../styles/settings-surface.css";',
        '<div className="settings-dialog settings-surface" ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>',
    )
    count = sum(_expect(fragment in component, f"SettingsDialog 缺少 {fragment}") for fragment in fragments)
    style_fragments = (
        ".settings-dialog.settings-surface {",
        "border: 1px solid var(--cpui-border);",
        "color: var(--cpui-foreground);",
        ".settings-dialog.settings-surface .settings-navigation-item {",
        "transition: color var(--cpui-motion-fast), background var(--cpui-motion-fast);",
    )
    count += sum(_expect(fragment in style, f"设置弹窗样式缺少 {fragment}") for fragment in style_fragments)
    scoped = all(
        ".settings-dialog.settings-surface" in line
        for line in style.splitlines()
        if re.search(r"\.settings-", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 settings-surface 作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    focus_style = _read(FOCUS_STYLE)
    count += _expect('.settings-dialog :is(button, select, a, input):focus-visible' in focus_style, "settings.css 的共享焦点环选择器被改动")
    count += _expect(not re.search(r"^\s*background(?:-color)?:", style, re.MULTILINE), "视觉层不得改写面板背景与输入底色基准")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留弹窗语义", 'role="dialog" aria-modal="true"' in component),
        ("保留分区导航契约", "data-settings-section={item.id}" in component and "aria-current={section === item.id ? \"page\" : undefined}" in component),
        ("保留保存与回执标记", "data-settings-compaction-save" in component and "data-settings-notification-test" in component),
        ("data 属性集合未扩大", data_attributes == ["data-model-draft-guard", "data-settings-compaction-reload", "data-settings-compaction-save", "data-settings-draft-dirty", "data-settings-draft-guard", "data-settings-notification-test", "data-settings-section"]),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把设置数据写入新属性", "href=" not in component and component.count("src=") == 2),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_settings_dialog_visual.py" in docs, "技术文档缺少 SettingsDialog 视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"SettingsDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SettingsDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
