#!/usr/bin/env python3
"""核对悬浮「回到底部」按钮的 CPUI scoped 视觉边界与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/scroll-bottom.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
LOGIN_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/login-sidebar.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".scroll-bottom-surface"
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\bsetTimeout\s*\(", r"\bsetInterval\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(", r"WebSocket\s*\(",
    r"\beval\s*\(", r"\bimport\s*\(",
)

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import legacy_declarations, selector_mentions_class  # noqa: E402

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def split_selectors(prelude: str) -> list[str]:
    selectors = [part.strip() for part in prelude.split(",") if part.strip()]
    if not selectors:
        raise ValueError("规则缺少 selector")
    return selectors

def selector_is_scoped(selector: str) -> bool:
    if not selector.startswith(SCOPE):
        return False
    remainder = selector[len(SCOPE):]
    if remainder and remainder[0] not in ".:[]>+~ 	":
        return False
    compounds = [part for part in re.split(r"\s*(?:>|\+|~|\s)\s*", remainder.strip()) if part] if remainder.strip() else []
    for compound in compounds:
        if not compound or compound[0] not in ".:[":
            return False
    return True

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                for selector in selectors:
                    if "*" in selector:
                        raise ValueError(f"禁止通配 selector：{selector}")
                    if not selector_is_scoped(selector):
                        raise ValueError(f"越界 selector：{selector}")
                rules.append((prelude, cleaned[opening + 1:closing], contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return rules

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    if not parsed:
        errors.append("缺少样式规则")
    values = " ".join(body for _, body, _ in parsed)
    words = {word.lower() for word in re.findall(r"(?<![-_])[A-Za-z]+(?![-_])", values)}
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important|#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(|(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("样式安全边界失败")
    if words & NAMED_COLORS:
        errors.append("样式包含硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned):
        errors.append("缺少 0.01ms reduced-motion 时长")
    return errors

def assert_rejected(css: str, label: str) -> None:
    if not style_errors(css):
        raise ValueError(f"mutation 未拒绝：{label}")

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def assert_runtime_rejected(source: str, label: str) -> None:
    if not runtime_errors(source):
        raise ValueError(f"runtime mutation 未拒绝：{label}")

LEGACY_TOKENS = ("scroll-to-bottom-btn", "scroll-to-bottom-count")
LEGACY_THEME_PROPERTIES = ("background", "border", "color", "box-shadow")

def legacy_surface_errors(css: str) -> list[str]:
    errors: list[str] = []
    for token in LEGACY_TOKENS:
        for rule, forbidden in legacy_declarations(
            css,
            lambda selector, target=token: selector_mentions_class(selector, target),
            LEGACY_THEME_PROPERTIES,
            exclude={"border-radius"},
        ):
            errors.append(f"旧 ScrollBottom 主题声明回流：{rule.selector}: {', '.join(forbidden)}")
    return errors

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        app_style, replica_style, login_style = read(APP_STYLE), read(REPLICA_STYLE), read(LOGIN_STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/scroll-bottom.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count("scroll-to-bottom-btn scroll-bottom-surface") == 2, "ScrollBottom marker 必须只出现在两个状态分支")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-muted", "--cpui-foreground", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color")), "CSS 未使用完整 CPUI token")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_surface_errors(app_style + "\n" + replica_style), "app.css/replica.css 不得保留 ScrollBottom 主题声明")
        structures += expect(".with-browser .scroll-to-bottom-btn" in login_style, "必须保留 with-browser 定位变体")
        structures += expect(".scroll-to-bottom-count" in replica_style and "pointer-events: none" in replica_style, "必须保留未读计数徽标几何")
        behaviors = 0
        behaviors += expect("{showScrollBottom && (" in component, "条件挂载缺失")
        behaviors += expect("unseenBelow > 0 ?" in component and "unseenBelowLabel" in component, "未读计数分支缺失")
        behaviors += expect("title={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : \"回到底部\"}" in component, "title 未读文案契约缺失")
        behaviors += expect("aria-label={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : \"回到底部\"}" in component, "ARIA 未读文案契约缺失")
        behaviors += expect("onClick={scrollToBottom}" in component, "滚动回调缺失")
        behaviors += expect("<span className=\"scroll-to-bottom-count\">{unseenBelowLabel}</span>" in component, "未读计数元素缺失")
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", component), "新增危险 DOM")
        behaviors += expect(not re.search(r"window\.boss|fetch\(|ipcRenderer|localStorage|sessionStorage", component), "新增运行时能力")
        for mutation, label in ((f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector"), (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "前缀绕过"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "媒体内越界 selector"), (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代"), (f"{SCOPE} {{ transition: none; }}", "transition none"), (f"{SCOPE} {{ animation-duration: 0s; }}", "animation 0s"), (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "大写 URL"), (f"{SCOPE} {{ color: RGB(1, 2, 3); }}", "RGB 颜色"), (f"{SCOPE} {{ color: red; }}", "命名颜色"), (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important"), (f"{SCOPE} {{ transition: all 0s ease; }}", "transition shorthand 0s"), (f"{SCOPE} {{ animation: spin 0ms linear; }}", "animation shorthand 0ms")):
            assert_rejected(mutation, label)
            behaviors += 1
        for mutation, label in (("fetch(\"https://example.test\")", "fetch"), ("ipcRenderer.invoke(\"x\")", "ipcRenderer"), ("window.boss.request(\"x\")", "window bridge"), ("localStorage.setItem(\"x\", \"y\")", "storage"), ("setTimeout(() => {}, 1)", "setTimeout"), ("setInterval(() => {}, 1)", "setInterval"), ("postMessage(\"x\")", "postMessage"), ("element.innerHTML = value", "innerHTML"), ("root.querySelector(\".x\")", "querySelector"), ("document.createElement(\"div\")", "createElement"), ("new WebSocket(\"wss://example.test\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            assert_runtime_rejected(mutation, label)
            behaviors += 1
        expect("check_scroll_bottom_visual.py" in docs and "app.css" in docs and "replica.css" in docs, "技术文档缺少 ScrollBottom 跨文件级联说明")
        legacy_mutations = (
            (app_style + "\n.scroll-to-bottom-btn { background: var(--panel-bg); }", "app.css 背景回流"),
            (app_style + "\n.scroll-to-bottom-btn { background-color: var(--panel-bg); }", "app.css 背景 longhand 回流"),
            (app_style + "\n.scroll-to-bottom-btn { border: 1px solid var(--border-color); }", "app.css 边框回流"),
            (app_style + "\n.scroll-to-bottom-btn { border-color: var(--border-color); }", "app.css 边框颜色回流"),
            (app_style + "\n.scroll-to-bottom-btn { color: var(--text-main); }", "app.css 颜色回流"),
            (app_style + "\n.scroll-to-bottom-btn { box-shadow: none; }", "app.css 投影回流"),
            (app_style + "\n.scroll-to-bottom-btn:hover { color: var(--text-main); }", "app.css hover 颜色回流"),
            (app_style + "\n.thread-workspace .scroll-to-bottom-btn { color: var(--text-main); }", "祖先 selector 回流"),
            (app_style + "\n.scroll-to-bottom-btn.has-unseen { color: var(--text-main); }", "复合 class 回流"),
            (app_style + "\n:is(.scroll-to-bottom-btn) { color: var(--text-main); }", "is() selector 回流"),
            (app_style + "\n:where(.scroll-to-bottom-btn) { color: var(--text-main); }", "where() selector 回流"),
            (app_style + "\n:has(.scroll-to-bottom-btn) { color: var(--text-main); }", "has() selector 回流"),
            (app_style + "\n[class~=\"scroll-to-bottom-btn\"] { color: var(--text-main); }", "引号 class 属性回流"),
            (app_style + "\n[class~=scroll-to-bottom-btn] { color: var(--text-main); }", "无引号 class 属性回流"),
            (app_style + "\n[class^=\"scroll-to-bottom-btn\"] { color: var(--text-main); }", "前缀 class 属性回流"),
            (app_style + "\n@media (max-width: 640px) { .scroll-to-bottom-btn { color: var(--text-main); } }", "单行 media 回流"),
            (app_style + "\n.scroll-to-bottom-btn::before { background: var(--panel-bg); }", "伪元素回流"),
            (app_style + "\n.foo, .scroll-to-bottom-btn { color: var(--text-main); }", "逗号 selector 回流"),
            (app_style + "\n.scroll-to-botto\\6d -btn { color: var(--text-main); }", "转义 class 回流"),
            (replica_style + "\n.scroll-to-bottom-btn.has-unseen { border-color: var(--accent-green); }", "replica.css 未读边框回流"),
            (replica_style + "\n.scroll-to-bottom-btn.has-unseen { color: var(--accent-green); }", "replica.css 未读颜色回流"),
            (replica_style + "\n.scroll-to-bottom-count { background: var(--accent-green); }", "replica.css 计数背景回流"),
            (replica_style + "\n.scroll-to-bottom-count { color: var(--bg-window); }", "replica.css 计数颜色回流"),
            (replica_style + "\n.scroll-to-bottom-btn-extra { color: red; }", "相似 class 不应误报"),
            (replica_style + "\n.scroll-to-bottom-count-extra { color: red; }", "计数相似 class 不应误报"),
            (replica_style + "\n.foo, .scroll-to-bottom-btn { color: var(--text-main); }", "混合 selector 回流"),
            (replica_style + "\n.scroll-to-bottom-count { border-radius: 4px; }", "计数圆角属保留几何不应误报"),
        )
        for mutated, label in legacy_mutations:
            detected = bool(legacy_surface_errors(mutated))
            if label in {"相似 class 不应误报", "计数相似 class 不应误报", "计数圆角属保留几何不应误报"}:
                expect(not detected, f"旧级联边界误报：{label}")
            else:
                expect(detected, f"旧级联变异未拒绝：{label}")
            behaviors += 1
    except (OSError, ValueError) as error:
        print(f"ScrollBottom visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ScrollBottom visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
