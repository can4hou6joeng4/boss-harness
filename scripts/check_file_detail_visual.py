#!/usr/bin/env python3
"""核对资料库文件引用详情弹窗的 CPUI 纯视觉切片与既有复制/回执契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/file-detail.css"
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
        'import "../styles/file-detail.css";',
        'className="file-detail-surface"',
        'className="file-reference-detail file-reference-detail-surface"',
        "复制路径",
        "返回资料库",
        'className="library-copy-note" role="status"',
        "copyLibraryText(selected.path",
        "这是会话中的文件变更引用。",
    )
    count = sum(_expect(fragment in component, f"WorkspacePages 缺少 {fragment}") for fragment in fragments)
    count += _expect(".file-detail-surface" in style, "CSS 未限定 file-detail-surface 作用域")
    scoped = all(
        ".file-detail-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:file-reference-detail|library-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在文件引用详情作用域内")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留复制路径回调", "copyLibraryText(selected.path" in component),
        ("保留返回资料库回调", "setFile(null)" in component),
        ("保留复制回执播报", 'className="library-copy-note" role="status"' in component),
        ("保留只读说明", "内核尚未提供文件读取接口" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把文件路径写入新属性", not re.search(r"href=|src=", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_file_detail_visual.py" in docs, "技术文档缺少 FileDetail guard 说明")
    except (OSError, ValueError) as error:
        print(f"FileDetail visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"FileDetail visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
