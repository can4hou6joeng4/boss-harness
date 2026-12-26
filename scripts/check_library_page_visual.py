#!/usr/bin/env python3
from pathlib import Path
import re
ROOT = Path(__file__).resolve().parents[1]
component = (ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx").read_text()
style = (ROOT / "apps/desktop/src/renderer/src/styles/library-page.css").read_text()
docs = (ROOT / "docs/TECHNICAL_REFERENCE.md").read_text()
scope = '.workspace-page[data-screen-label="资料库"]'
def need(value, message):
    if not value:
        raise SystemExit(message)
    return 1
s = 0
s += need('import "../styles/library-page.css";' in component, "缺少页面样式导入")
for fragment in (scope + " .page-heading h1 {", scope + " .page-search {", scope + " .page-search:focus-within {", scope + " .page-empty {", scope + " .page-empty h2 {"):
    s += need(fragment in style, "页面选择器缺失")
for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-motion-fast"):
    s += need(token in style, "CPUI token 缺失")
s += need("@media (max-width: 640px)" in style, "窄窗规则缺失")
s += need("@media (prefers-reduced-motion: reduce)" in style, "reduced-motion 缺失")
b = 0
for value, message in (("data-library-search-clear", "筛选清除缺失"), ("clearLibraryFilter", "筛选焦点回退缺失"), ("data-library-empty=", "空态标记缺失"), ("copyLibraryText", "复制契约缺失"), ("library-copy-note", "复制回执缺失")):
    b += need(value in component, message)
b += need(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "危险 DOM")
b += need(not re.search(r"@import|url\(|#[0-9a-fA-F]{3,8}|rgba?\(", style), "外部资源或硬编码颜色")
b += need("!important" not in style and "transition-duration: 0s" not in style, "禁止 0s 或 important")
b += need(".library-grid" not in style and ".library-source-list" not in style, "页面样式侵入网格")
need("check_library_page_visual.py" in docs, "文档未登记 guard")
print(f"LibraryPage visual: {s} structural checks, {b} behavior checks passed")

