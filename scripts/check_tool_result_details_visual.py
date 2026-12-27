#!/usr/bin/env python3
"""核对工具结果详情区的 CPUI 纯视觉切片与既有读取/复制/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ToolResultDetails.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/tool-result-details.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
LEGACY = "apps/desktop/src/renderer/src/styles/replica.css"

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
        'import "../styles/tool-result-details.css";',
        'className="tool-source-output tool-result-details"',
        'className="tool-source-output tool-result-segments tool-result-details"',
        '查看结构化结果',
        '查看完整结构化结果（分段）',
        'data-tool-page="first"',
        'data-tool-page="prev"',
        'data-tool-page="next"',
        'data-tool-copy',
        'disabled={loading || copying}',
        'role="status"',
        'role="alert"',
        'shouldFocusToolPage',
        'shouldFocusToolCopy',
        'harnessErrorText',
        'tool-result-copy-feedback',
    )
    count = sum(_expect(fragment in component, f"ToolResultDetails 缺少 {fragment}") for fragment in fragments)
    count += _expect(".tool-result-details" in style, "CSS 未限定 tool-result-details 作用域")
    scoped = all(
        ".tool-result-details" in line
        for line in style.splitlines()
        if re.search(r"\.(?:tool-result-controls|tool-result-note|summary)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在工具结果详情作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留分段分页按钮", all(value in component for value in ('data-tool-page="first"', 'data-tool-page="prev"', 'data-tool-page="next"'))),
        ("保留整体复制与取消", 'data-tool-copy' in component and "cancelCopy" in component),
        ("保留复制禁用条件", "disabled={loading || copying || copyTooLarge}" in component),
        ("保留错误脱敏", "harnessErrorText" in component),
        ("保留读取与复制焦点回执", "shouldFocusToolPage" in component and "shouldFocusToolCopy" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把引用写入新属性", not re.search(r"(?:href|src)=|data-[a-z-]*=\{reference", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        legacy = _read(LEGACY)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        behaviors += _expect(all(token not in legacy for token in (".tool-source-output", ".tool-result-controls", ".tool-result-segments [role=\"alert\"]", ".tool-result-note")), "replica.css 残留工具结果旧规则")
        behaviors += _expect("style=" not in component, "复制反馈不得保留内联样式")
        behaviors += _expect("--cpui-success" in style, "复制反馈缺少成功令牌")
        _expect("check_tool_result_details_visual.py" in docs, "技术文档缺少 ToolResultDetails guard 说明")
    except (OSError, ValueError) as error:
        print(f"ToolResultDetails visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ToolResultDetails visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
