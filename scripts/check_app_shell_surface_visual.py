#!/usr/bin/env python3
"""核对壳层布局分区的 CPUI 纯视觉切片与既有弹窗、确认条和状态流契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/app-shell-surface.css"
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
    count = _expect('import "../styles/app-shell-surface.css";' in component, "AppShell 缺少 app-shell-surface.css 导入")
    style_fragments = (
        ".app-container .workspace-surface {",
        "border-color: var(--cpui-border);",
        ".app-container .conversation-preview-badge {",
        ".app-container .workspace-leave-confirm {",
        "background: color-mix(in srgb, var(--cpui-warning) 6%, transparent);",
    )
    count += sum(_expect(fragment in style, f"壳层样式缺少 {fragment}") for fragment in style_fragments)
    scoped = all(
        ".app-container" in line
        for line in style.splitlines()
        if re.search(r"\.(?:workspace-|conversation-|main-canvas)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 app-container 作用域内")
    for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-warning", "--cpui-motion-fast"):
        count += _expect(token in style, f"CSS 未使用 {token} 令牌")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    pinned = (
        '<ModalSurface title="更改显示名称"',
        '<ModalSurface title="更改项目显示名称"',
        "删除聊天",
    )
    count += sum(_expect(fragment in component, f"AppShell 钉死行缺失 {fragment}") for fragment in pinned)
    count += _expect(not re.search(r"transform\s*:|position\s*:|z-index\s*:", style), "视觉层不得改写定位与层级")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留离开确认语义", 'role="alert" data-workspace-leave-confirm' in component),
        ("保留示例预览徽标", '<div className="conversation-preview-badge">示例会话 · 交互预览</div>' in component),
        ("保留主画布结构", '<main className="main-canvas">' in component and '<div className="workspace-surface">' in component),
        ("data 属性集合未扩大", data_attributes == ["data-delete-chat-action", "data-delete-cleanup", "data-rename-action", "data-workspace-leave-confirm"]),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不改写审批计数状态流", "approvalReadFailed" not in style and "setApprovalCounts" not in style),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_app_shell_surface_visual.py" in docs, "技术文档缺少壳层布局分区视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"AppShellSurface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"AppShellSurface visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
