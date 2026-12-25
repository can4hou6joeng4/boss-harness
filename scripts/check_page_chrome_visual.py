#!/usr/bin/env python3
"""核对工作区页面壳层（页头、搜索、章节标题、空态）的 CPUI 纯视觉切片：作用域令牌样式与筛选、焦点契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/page-chrome.css"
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
        'import "../styles/page-chrome.css";',
        '<div className="workspace-page page-chrome-surface" data-screen-label="最近聊天">',
        '<div className="workspace-page page-chrome-surface" data-screen-label="技能与工具">',
    )
    count = sum(_expect(fragment in component, f"WorkspacePages 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.page-chrome-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 10, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".page-chrome-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-accent")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留最近聊天筛选输入语义", 'aria-label="筛选最近聊天"' in component),
        ("保留资料库筛选输入语义", 'aria-label="筛选资料"' in component),
        ("保留筛选清除回执属性", "data-recents-search-clear" in component and "data-library-search-clear" in component),
        ("保留归档空态焦点锚点", 'ref={archivedHeading} tabIndex={-1}' in component),
        ("保留空态数据属性", 'data-recents-empty="archived"' in component and 'data-recents-empty="none"' in component),
        ("保留会话行打开回调", "onClick={() => onSelect(session)}" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_page_chrome_visual.py" in docs, "技术文档缺少 PageChrome guard 说明")
    except (OSError, ValueError) as error:
        print(f"PageChrome visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"PageChrome visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
