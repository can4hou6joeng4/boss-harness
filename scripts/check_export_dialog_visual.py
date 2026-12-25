#!/usr/bin/env python3
"""核对导出会话弹窗的 CPUI 纯视觉切片与既有导出、回执和焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/export-dialog.css"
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
        'import "../styles/export-dialog.css";',
        '<ModalSurface title="导出会话" onClose={requestClose} className="context-panel export-dialog" closeDisabled={saving}>',
        '<div className="dialog-form" ref={rootRef}>',
        'data-export-owner',
        'data-export-include',
        'data-export-ack',
        'data-export-risk',
        'data-export-save',
        'data-export-status="saved"',
        'shouldFocusExportSave',
        'aria-label="导出范围"',
        'aria-label="导出格式"',
    )
    count = sum(_expect(fragment in component, f"ExportDialog 缺少 {fragment}") for fragment in fragments)
    count += _expect(".export-dialog" in style, "CSS 未限定 export-dialog 作用域")
    scoped = all(
        ".export-dialog" in line
        for line in style.splitlines()
        if re.search(r"\.(?:context-panel-|export-|branch-summary-option|dialog-actions)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在导出弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留导出保存焦点回执", 'data-export-save disabled={blocked}' in component and "shouldFocusExportSave" in component),
        ("保留明文包含确认链路", "data-export-include" in component and "data-export-ack" in component and "setIncludeToolResults(event.target.checked); setAcknowledged(false);" in component),
        ("保留风险与状态播报", 'data-export-risk' in component and 'role="alert"' in component and 'data-export-status="saved"' in component),
        ("保留脱敏说明与拒绝兜底", "内核默认脱敏" in component and "内核拒绝了导出请求" in component),
        ("不新增导出回执属性", component.count("data-export-") == 19),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把导出内容写入新属性", not re.search(r"href=|src=|data-(?!export-(?:owner|note|include|ack|risk|save|status|reveal|copy))[a-z-]+=\{[^}]*(?:sha256|threadId)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_export_dialog_visual.py" in docs, "技术文档缺少 ExportDialog guard 说明")
    except (OSError, ValueError) as error:
        print(f"ExportDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ExportDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
