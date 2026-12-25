#!/usr/bin/env python3
"""核对资料库页的 CPUI 纯视觉切片与既有筛选、复制和空态契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/library-page.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.workspace-page[data-screen-label="资料库"]'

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
    count = _expect('import "../styles/library-page.css";' in component, "WorkspacePages 缺少 library-page.css 导入")
    count += _expect(f'{SCOPE} .page-heading h1 {{' in style, "样式缺少资料库标题作用域")
    count += _expect(f'{SCOPE} .library-grid > button {{' in style, "样式缺少资料库卡片作用域")
    count += _expect(f'{SCOPE} .library-source-list > li {{' in style, "样式缺少来源列表作用域")
    count += _expect(f'{SCOPE} .page-empty {{' in style, "样式缺少空态作用域")
    for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-success", "--cpui-motion-fast"):
        count += _expect(token in style, f"CSS 未使用 {token} 令牌")
    scoped = all(
        SCOPE in line
        for line in style.splitlines()
        if re.search(r"\.(?:page-|library-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在资料库页作用域内")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("outline: none" not in style and "outline:none" not in style, "不得移除筛选输入焦点环")
    return count

def _check_behaviors(component: str, style: str) -> int:
    data_attributes = sorted(set(re.findall(r"data-[a-z-]+", component)))
    checks = (
        ("保留资料库页面标记", '<div className="workspace-page" data-screen-label="资料库">' in component),
        ("保留筛选与清除契约", 'aria-label="筛选资料"' in component and "data-library-search-clear" in component),
        ("保留空态分支标记", 'data-library-empty="no-match"' in component and 'data-library-empty="no-source-match"' in component),
        ("保留复制回执语义", "copyLibraryText" in component and 'className="library-copy-note" role="status"' in component),
        ("data 属性集合未扩大", data_attributes == ["data-library-empty", "data-library-search-clear", "data-recents-empty", "data-recents-search-clear", "data-screen-label", "data-tool-catalog-refresh"]),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style) and "rgba(" not in style and "rgb(" not in style),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不改写筛选与复制行为", not re.search(r"filterLibrary|copyLibraryText", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_library_page_visual.py" in docs, "技术文档缺少资料库页视觉 guard 说明")
    except (OSError, ValueError) as error:
        print(f"LibraryPage visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LibraryPage visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
