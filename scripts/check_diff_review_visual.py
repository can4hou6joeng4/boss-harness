#!/usr/bin/env python3
"""核对变更审阅弹窗的 CPUI 纯视觉切片与既有审阅/复制/复位契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/UnifiedDiffModal.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/diff-review.css"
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
        'import "../styles/diff-review.css";',
        'className="diff-review-dialog diff-review-surface"',
        'title={preview ? "变更审阅 · 示例" : "变更审阅"}',
        'className="diff-review-toolbar"',
        'className="segmented-control" role="group" aria-label="差异模式"',
        'className="diff-file-list" role="group" aria-label="变更文件"',
        'aria-pressed={mode === "unified"}',
        'aria-pressed={mode === "split"}',
        'aria-pressed={file?.name === item.name}',
        'disabled={!file}',
        'aria-label="复制文件路径"',
        'clipboard.copy(file.name, file.name)',
        'copyFeedback',
        'role="status"',
        'className="diff-review-footer"',
        "重置示例变更",
        "完成审阅",
        "PREVIEW_LINES",
    )
    count = sum(_expect(fragment in component, f"UnifiedDiffModal 缺少 {fragment}") for fragment in fragments)
    count += _expect(".diff-review-surface" in style, "CSS 未限定 diff-review-surface 作用域")
    scoped = all(
        ".diff-review-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:diff-|segmented-control)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在变更审阅弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留渲染期复位派生", all(value in component for value in ("syncDiffReviewVisit", "withDiffReviewFile", "withDiffReviewMode"))),
        ("保留目标会话固定绑定", 'const selected = visit.selected, mode: DiffReviewMode = visit.mode;' in component),
        ("保留模式与文件选中态", 'aria-pressed={mode === "unified"}' in component and 'aria-pressed={file?.name === item.name}' in component),
        ("保留复制回执链路", 'clipboard.copy(file.name, file.name)' in component and "clipboard.feedback?.key === file.name" in component),
        ("保留复制失败播报", 'copyFeedback && !copyFeedback.ok' in component and 'role="status"' in component),
        ("保留示例数据与预览标注", "PREVIEW_LINES" in component and "招聘内容预览片段 · 未写入文件" in component),
        ("保留重置与完成回调", "onRevertChanges" in component and "重置示例变更" in component and "完成审阅" in component),
        ("保留不可用状态区分", "当前内核尚未提供逐行差异。" in component and "当前聊天没有文件变更。" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把变更数据写入新属性", not re.search(r"href=|src=|data-[a-z-]*=\{[^}]*(?:sha256|threadId|digest)", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_diff_review_visual.py" in docs, "技术文档缺少 UnifiedDiffModal guard 说明")
    except (OSError, ValueError) as error:
        print(f"UnifiedDiffModal visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"UnifiedDiffModal visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
