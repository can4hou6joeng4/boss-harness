#!/usr/bin/env python3
"""核对工作区常驻说明 section 的 CPUI 纯视觉切片。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/workspace-instructions.css"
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
        'import "../styles/workspace-instructions.css";',
        'className="workspace-instructions-section"',
        'aria-labelledby="workspace-instructions-heading"',
        'id="workspace-instructions-heading"',
        'readWorkspaceInstructions()',
        'setReload(previous => previous + 1)',
        'data-instructions-edit',
        'shouldFocusInstructionsEntry',
        'WorkspaceInstructionsEditor',
        'onDirtyChange={reportDirty}',
        'onSavingChange={props.onSavingChange}',
        'role="alert"',
        '工作区常驻说明',
        '不改变工具权限、审批要求或只读限制',
    )
    count = sum(_expect(fragment in component, f"WorkspaceInstructionsSection 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".workspace-instructions-section") >= 14, "工作区说明 CSS 未保持完整作用域")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    selectors = re.findall(r"([^{}]+)\{", style)
    scoped_selectors = all(
        selector.strip().startswith((".workspace-instructions-section", "@media"))
        or all(part.strip().startswith(".workspace-instructions-section") for part in selector.split(","))
        for selector in selectors
    )
    checks = (
        ("保留能力与连接状态", all(value in component for value in ("props.editable", "props.connected", "props.preview"))),
        ("保留读取和刷新链路", "readWorkspaceInstructions()" in component and "reload" in component),
        ("保留状态校验", all(value in component for value in ("workspaceInstructionStatusOf", "workspaceInstructionBytesOf", "workspaceInstructionDigestOf", "limitBytes"))),
        ("保留焦点回执", "closeFocus" in component and "shouldFocusInstructionsEntry" in component),
        ("保留编辑器回调", all(value in component for value in ("onClose={() =>", "onSaved={() =>", "onDirtyChange={reportDirty}", "onSavingChange={props.onSavingChange}"))),
        ("保留路径与状态投影", "生效文件：" in component and "STATUS_TEXT[info.status]" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}|\b(?:rgb|rgba|hsl|hsla)\s*\(|\b(?:red|blue|green|yellow|orange|purple|black|white)\b", style, re.IGNORECASE)),
        ("不使用 important", "!important" not in style),
        ("减少动效保持可结算时长", "animation-duration: 0.01s" in style and "transition-duration: 0.01s" in style and "animation-duration: 0s" not in style and "transition-duration: 0s" not in style),
        ("视觉规则保持局部作用域", scoped_selectors),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", component)),
        ("不新增外部 URL 属性", not re.search(r"(?:href|src)=", component) and "data-instructions-edit" in component),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_workspace_instructions_visual.py" in docs, "技术文档缺少工作区说明 visual guard 说明")
    except (OSError, ValueError) as error:
        print(f"WorkspaceInstructions visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"WorkspaceInstructions visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
