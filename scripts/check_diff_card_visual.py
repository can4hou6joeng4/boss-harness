#!/usr/bin/env python3
"""核对 DiffCard 的 CPUI 纯视觉切片与现有交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/DiffCard.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/diff-card.css"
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
        'import "../styles/diff-card.css";',
        'className="codex-diff-card"',
        'role="region"',
        'aria-label="文件变更统计卡片"',
        'className="codex-diff-card__header"',
        'className="codex-diff-card__header-left"',
        'className="codex-diff-card__title-row"',
        'className="codex-diff-card__stats-row"',
        'className="codex-diff-card__header-right"',
        'className="codex-diff-card__btn"',
        'onClick={onRevertChanges}',
        'onClick={onReviewChanges}',
        'className="codex-diff-card__file-list"',
        'initialFiles.map((file, idx)',
        'expanded &&',
        'extraFiles.map((file, idx)',
        'className="codex-diff-card__footer"',
        'className="codex-diff-card__more-btn"',
        'onClick={() => setExpanded(!expanded)}',
        '收起文件列表',
        '再显示 ${formatCount(extraFiles.length)} 个文件',
        'transform: expanded ? "rotate(180deg)" : "none"',
    )
    count = sum(_expect(fragment in component, f"DiffCard 缺少 {fragment}") for fragment in fragments)
    count += _expect(style.count(".codex-diff-card") >= 20, "DiffCard CSS 未保持完整作用域")
    count += _expect(".codex-diff-card .codex-diff-stat--add" in style, "新增统计样式未限定 DiffCard 作用域")
    count += _expect(".codex-diff-card .codex-diff-stat--del" in style, "删除统计样式未限定 DiffCard 作用域")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-focus-ring-width", "--cpui-focus-ring-color")), "CSS 未使用 CPUI surface/border/foreground/focus token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留文件名纯文本投影", component.count("{file.name}") == 2),
        ("保留增删统计", component.count("formatCount(file.additions)") == 2 and component.count("formatCount(file.deletions)") == 2),
        ("保留外层回调", component.count("onClick={onRevertChanges}") == 1 and component.count("onClick={onReviewChanges}") == 1),
        ("保留展开状态", component.count("useState(false)") == 1 and "setExpanded(!expanded)" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增路径或 URL 属性", not re.search(r"(?:href|src|data-[^=]+)=", component)),
        ("不新增 RPC 或网络调用", not re.search(r"(?:fetch|window\.boss|ipcRenderer|read[A-Z])", component)),
        ("保留键盘按钮类型", component.count('type="button"') == 3),
        ("保留动画 token", "var(--cpui-motion-fast)" in style),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_diff_card_visual.py" in docs, "技术文档缺少 DiffCard guard 说明")
    except (OSError, ValueError) as error:
        print(f"DiffCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"DiffCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
