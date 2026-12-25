#!/usr/bin/env python3
"""核对模型重试与被放弃分支摘要提示的 CPUI 纯视觉切片与既有焦点/播报契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RETRY = "apps/desktop/src/renderer/src/components/ModelRetryNotice.tsx"
SUMMARY = "apps/desktop/src/renderer/src/components/BranchSummaryNotice.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/notices.css"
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

def _check_structures(retry: str, summary: str, style: str) -> int:
    count = 0
    retry_fragments = (
        'import "../styles/notices.css";',
        "retry-notice-surface",
        'data-retry-phase={status.phase}',
        'role="status" aria-live="polite"',
        'data-retry-dismiss aria-label="关闭重试提示"',
        "retryRemainingSeconds",
    )
    count += sum(_expect(fragment in retry, f"ModelRetryNotice 缺少 {fragment}") for fragment in retry_fragments)
    summary_fragments = (
        'import "../styles/notices.css";',
        "summary-marker-surface",
        "retry-notice-surface",
        'data-branch-summary={summary.entryId}',
        'role="note"',
        "data-branch-summary-toggle",
        "aria-expanded={open}",
        "aria-controls={bodyId}",
        'data-branch-summary-body',
        'data-branch-summary-cancel ref={cancelButtonRef}',
        'data-branch-summary-dismiss ref={dismissButtonRef}',
        'data-branch-summary-job={job.status}',
        "readBranchSummary",
    )
    count += sum(_expect(fragment in summary, f"BranchSummaryNotice 缺少 {fragment}") for fragment in summary_fragments)
    scoped_roots = (".retry-notice-surface", ".summary-marker-surface")
    count += sum(_expect(root in style, f"CSS 未限定 {root} 作用域") for root in scoped_roots)
    scoped = all(
        any(root in line for root in scoped_roots)
        for line in style.splitlines()
        if re.search(r"\.(?:model-retry-|branch-summary-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在两个提示作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(retry: str, summary: str, style: str) -> int:
    checks = (
        ("保留重试阶段播报", 'role="status" aria-live="polite"' in retry),
        ("保留重试关闭回执", 'data-retry-dismiss aria-label="关闭重试提示"' in retry),
        ("保留摘要展开语义", "aria-expanded={open}" in summary and "aria-controls={bodyId}" in summary),
        ("保留摘要按需读取", "readBranchSummary(threadId, summary.entryId)" in summary),
        ("保留摘要错误脱敏截断", "BRANCH_SUMMARY_ERROR_LIMIT" in summary and "sliceCodePoints" in summary),
        ("保留任务状态标记", "data-branch-summary-job={job.status}" in summary),
        ("保留取消与关闭回执接线", "data-branch-summary-cancel ref={cancelButtonRef}" in summary and "data-branch-summary-dismiss ref={dismissButtonRef}" in summary),
        ("不新增危险 DOM", all(all(value not in source for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")) for source in (retry, summary))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把回执数据写入新属性", not re.search(r"href=|src=|data-(?!branch-summary|retry-phase)[a-z-]+=\{", retry + summary)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        retry = _read(RETRY)
        summary = _read(SUMMARY)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(retry, summary, style)
        behaviors = _check_behaviors(retry, summary, style)
        _expect("check_notices_visual.py" in docs, "技术文档缺少 Notices guard 说明")
    except (OSError, ValueError) as error:
        print(f"Notices visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Notices visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
