#!/usr/bin/env python3
from pathlib import Path
import re
ROOT = Path(__file__).resolve().parents[1]
component = (ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx").read_text()
style = (ROOT / "apps/desktop/src/renderer/src/styles/library-grid.css").read_text()
docs = (ROOT / "docs/TECHNICAL_REFERENCE.md").read_text()
def need(value, message):
    if not value:
        raise SystemExit(message)
    return 1
s = 0
for fragment in ('import "../styles/library-grid.css";', '<div className="library-grid library-grid-surface">', '<ul className="library-source-list library-grid-surface">'):
    s += need(fragment in component, "组件作用域接线缺失")
selectors = re.findall(r"^\s*(\.[^\n{]+)\s*\{", style, re.M)
s += need(selectors and all(".library-grid-surface" in selector for selector in selectors), "存在未作用域选择器")
for fragment in (".library-grid-surface.library-grid > button {", ".library-grid-surface.library-grid > button:focus-visible", ".library-grid-surface.library-source-list > li {", "--cpui-border", "--cpui-foreground", "--cpui-muted", "@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"):
    s += need(fragment in style, "网格视觉契约缺失")
b = 0
for value, message in (("setFile(item.path)", "文件打开回调缺失"), ("formatCount(item.additions)", "新增计数缺失"), ("formatCount(item.deletions)", "删除计数缺失"), ("data-library-search-clear", "筛选清除缺失"), ("clearLibraryFilter", "筛选焦点缺失"), ("library-copy-note", "复制回执缺失")):
    b += need(value in component, message)
b += need(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "危险 DOM")
b += need(not re.search(r"@import|url\(|#[0-9a-fA-F]{3,8}|rgba?\(", style), "外部资源或硬编码颜色")
b += need("!important" not in style and "0s" not in style and ".library-grid-surface *" not in style, "宽泛或零时长规则")
need("check_library_grid_visual.py" in docs, "文档未登记 guard")
print(f"LibraryGrid visual: {s} structural checks, {b} behavior checks passed")

