#!/usr/bin/env python3
"""核对 RightPanel 的 CPUI 纯视觉切片与既有数据/交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PANEL = "apps/desktop/src/renderer/src/shell/RightPanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/right-panel.css"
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

def _check_structures(panel: str, style: str) -> int:
    fragments = (
        'import "../styles/right-panel.css";',
        'className="summary-panel right-panel"',
        'aria-label="项目摘要"',
        'aria-label="摘要选项"',
        'aria-label="管理来源"',
        'aria-expanded={menu}', 'aria-expanded={expanded}',
        'id="summary-source"', 'aria-controls="summary-details"',
        'id="summary-details"', 'role="region"',
        'aria-labelledby="summary-source"',
        'className="summary-show-all"',
        'disabled={!summary}', 'onReviewChanges', 'onOpenSettings',
        'const summary = [...messages].reverse().find(item => item.diffSummary)?.diffSummary;',
        'const tools = [...new Set(messages.flatMap(item => item.toolUse ? [item.toolUse.name] : []))];',
        'if (!isOpen) return null;', 'syncSummaryPanelVisit',
        'withSummaryPanelExpanded', 'withSummaryPanelMenu',
        'preview ? "招聘工具 · 示例" : "本地招聘 Harness"',
    )
    count = sum(_expect(fragment in panel, f"RightPanel 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".summary-panel.right-panel") >= 12, "RightPanel CSS 未保持作用域")
    count += _expect("--cpui-surface" in style and "--cpui-border" in style, "CSS 未使用 CPUI surface/border token")
    count += _expect("--cpui-focus-ring-width" in style and "--cpui-focus-ring-color" in style, "CSS 未定义 focus ring token")
    count += _expect("@media (min-width: 1800px)" in style, "缺少宽屏断点")
    count += _expect("@media (max-width: 1399px)" in style, "缺少收窄断点")
    count += _expect("@media (max-width: 1199px), (max-width: 899px)" in style, "缺少隐藏断点")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(panel: str, style: str) -> int:
    checks = (
        ("禁止原始工具输入投影", not re.search(r"toolUse\.(?:input|output|result|source)", panel)),
        ("禁止审批参数投影", "approval.params" not in panel),
        ("禁止危险 DOM", "dangerouslySetInnerHTML" not in panel and "innerHTML" not in panel),
        ("禁止外部样式资源", "@import" not in style and "url(" not in style),
        ("禁止硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("禁止 important", "!important" not in style),
        ("保持现有 summary class", "summary-panel" in panel),
        ("保持工具名称纯文本", "<span>{tool}</span>" in panel),
        ("来源展开控制关联", 'id="summary-source"' in panel and panel.count('aria-controls="summary-details"') == 2),
        ("来源详情区域语义", 'id="summary-details"' in panel and 'role="region"' in panel and 'aria-labelledby="summary-source"' in panel),
        ("查看全部同步展开状态", panel.count('aria-expanded={expanded}') == 2),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        panel = _read(PANEL)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(panel, style)
        behaviors = _check_behaviors(panel, style)
        _expect("check_right_panel_visual.py" in docs, "技术文档缺少 RightPanel guard 说明")
    except (OSError, ValueError) as error:
        print(f"RightPanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"RightPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
