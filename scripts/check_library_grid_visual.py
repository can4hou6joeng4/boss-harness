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

SCOPE = ".library-grid-surface"
SCOPE_PATTERN = re.compile(rf"^{re.escape(SCOPE)}(?=$|[\s.:#>+~[])")

def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def split_selectors(prelude):
    selectors, buffer, depth = [], [], 0
    for char in prelude:
        if char == "(": depth += 1
        elif char == ")": depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip()); buffer = []
        else:
            buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors

def parse_rules(css):
    cleaned = strip_comments(css)
    result = []

    def parse(source):
        index, buffer = 0, []
        while index < len(source):
            char = source[index]
            if char == "{":
                prelude = "".join(buffer).strip(); buffer = []
                depth, end = 1, index + 1
                while end < len(source) and depth:
                    if source[end] == "{": depth += 1
                    elif source[end] == "}": depth -= 1
                    end += 1
                if depth: raise ValueError("CSS 花括号不匹配")
                body = source[index + 1:end - 1]
                if prelude.startswith("@"):
                    if not re.fullmatch(r"@media\s*\([^)]*\)", prelude, re.I):
                        raise ValueError(f"不允许的 at-rule：{prelude}")
                    parse(body)
                else:
                    selectors = split_selectors(prelude)
                    if not selectors or any(not selector or SCOPE_PATTERN.match(selector) is None or "*" in selector for selector in selectors):
                        raise ValueError(f"越界或通配 selector：{prelude}")
                    if "{" in body or "}" in body: raise ValueError("发现嵌套样式块")
                    result.append((prelude, body))
                index = end; continue
            if char == "}": raise ValueError("CSS 花括号不匹配")
            buffer.append(char); index += 1
        if "".join(buffer).strip(): raise ValueError("CSS 存在未闭合内容")
    parse(cleaned)
    return result

def assert_rejected(css, label):
    try:
        parse_rules(css)
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")
s = 0
for fragment in ('import "../styles/library-grid.css";', '<div className="library-grid library-grid-surface">', '<ul className="library-source-list library-grid-surface">'):
    s += need(fragment in component, "组件作用域接线缺失")
try:
    parsed = parse_rules(style)
except ValueError as error:
    raise SystemExit(f"样式作用域解析失败：{error}")
s += need(parsed, "缺少视觉规则")
for fragment in (".library-grid-surface.library-grid > button {", ".library-grid-surface.library-grid > button:focus-visible", ".library-grid-surface.library-source-list > li {", "--cpui-border", "--cpui-foreground", "--cpui-muted", "@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"):
    s += need(fragment in style, "网格视觉契约缺失")
b = 0
for value, message in (("setFile(item.path)", "文件打开回调缺失"), ("formatCount(item.additions)", "新增计数缺失"), ("formatCount(item.deletions)", "删除计数缺失"), ("data-library-search-clear", "筛选清除缺失"), ("clearLibraryFilter", "筛选焦点缺失"), ("library-copy-note", "复制回执缺失")):
    b += need(value in component, message)
b += need(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "危险 DOM")
b += need(not re.search(r"@import|url\(|#[0-9a-fA-F]{3,8}|rgba?\(", style), "外部资源或硬编码颜色")
b += need("!important" not in style and "0s" not in style and ".library-grid-surface *" not in style, "宽泛或零时长规则")
assert_rejected(f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "恶意前缀 selector")
assert_rejected(f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media 越界 selector")
assert_rejected(f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector")
need("check_library_grid_visual.py" in docs, "文档未登记 guard")
print(f"LibraryGrid visual: {s} structural checks, {b} behavior checks passed")

