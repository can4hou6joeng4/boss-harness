#!/usr/bin/env python3
"""核对 Tooltip 的 CPUI scoped 视觉层与既有定位、无障碍契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/Tooltip.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/tooltip-surface.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import legacy_declarations, selector_mentions_class  # noqa: E402

BASE = ".tooltip-anchor .tooltip-surface"
MEDIA = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
MOTION_SELECTOR = "html[data-motion=\"reduced\"]"
ALLOWED = {
    None: {BASE},
    MEDIA: {BASE},
    REDUCED: {BASE},
    MOTION_SELECTOR: {BASE},
}
LEGACY_THEME_ROOTS = ("background", "color", "box-shadow")
BASE_DECLARATIONS = {
    "position": "fixed",
    "z-index": "1700",
    "max-width": "min(280px, calc(100vw - 16px))",
    "margin": "0",
    "padding": "6px 9px",
    "border": "1px solid var(--cpui-border)",
    "border-radius": "var(--radius-md)",
    "font-family": "var(--font-sans)",
    "font-size": "12px",
    "font-style": "normal",
    "font-weight": "400",
    "line-height": "1.45",
    "text-align": "left",
    "white-space": "normal",
    "overflow-wrap": "anywhere",
    "pointer-events": "none",
    "animation": "tooltip-enter 90ms ease-out",
}
THEME_DECLARATIONS = {
    "background": "var(--cpui-surface)",
    "color": "var(--cpui-foreground)",
    "box-shadow": "0 8px 24px color-mix(in srgb, var(--cpui-scrim) 16%, transparent)",
}
MOTION_DECLARATIONS = {
    "animation-duration": "0.01ms",
    "animation-iteration-count": "1",
}

def fail(message: str) -> None:
    raise ValueError(message)

def legacy_theme_errors(css: str) -> list[str]:
    errors: list[str] = []
    for rule, forbidden in legacy_declarations(
        css,
        lambda selector: selector_mentions_class(selector, "ui-tooltip")
        or selector_mentions_class(selector, "tooltip-surface"),
        LEGACY_THEME_ROOTS,
    ):
        errors.append(f"旧 Tooltip 主题声明回流：{rule.selector}: {', '.join(forbidden)}")
    return errors

def strip_comments(value: str) -> str:
    return re.sub(r"/\*.*?\*/", "", value, flags=re.S)

def matching_brace(text: str, opening: int) -> int:
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    text = strip_comments(css)
    rules: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                fail("CSS 缺少左括号对应的规则")
            prelude = re.sub(r"\s+", " ", text[cursor:opening]).strip()
            closing = matching_brace(text, opening)
            if closing < 0 or closing >= end:
                fail("CSS 花括号不匹配")
            body = text[opening + 1:closing].strip()
            if prelude.startswith("@"):
                if media is not None or (prelude not in (MEDIA, REDUCED) and not prelude.startswith("@keyframes tooltip-enter")):
                    fail(f"不允许的 at-rule：{prelude}")
                if prelude.startswith("@keyframes"):
                    if not re.search(r"\b(?:from|to)\s*\{", text[opening + 1:closing]):
                        fail("keyframes 缺少 from/to")
                else:
                    walk(opening + 1, closing, prelude)
            elif prelude.startswith("@keyframes"):
                fail("keyframes 不应出现在顶层之外")
            else:
                motion_prefixed = prelude.startswith("html[data-motion=\"reduced\"] ")
                selector = prelude.removeprefix("html[data-motion=\"reduced\"] ").strip() if motion_prefixed else prelude
                bucket = MOTION_SELECTOR if motion_prefixed else media
                if bucket not in ALLOWED or selector not in ALLOWED[bucket]:
                    fail(f"未允许的 selector：{prelude}")
                if "{" in body or "}" in body or "," in selector:
                    fail("禁止嵌套、逗号分组 selector")
                rules.append((bucket, selector, body))
            cursor = closing + 1

    walk(0, len(text), None)
    return rules

def declarations_of(body: str) -> dict[str, str]:
    declarations: dict[str, str] = {}
    for declaration in body.split(";"):
        if not declaration.strip():
            continue
        name, separator, value = declaration.partition(":")
        if not separator or name.strip() in declarations:
            fail("声明格式无效或重复")
        declarations[name.strip()] = value.strip()
    return declarations

def check() -> tuple[int, int]:
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    app_style = APP_STYLE.read_text(encoding="utf-8")
    replica_style = REPLICA_STYLE.read_text(encoding="utf-8")
    docs = DOCS.read_text(encoding="utf-8")
    manifest = MANIFEST.read_text(encoding="utf-8")

    structures = 0
    for fragment in (
        'import "../styles/tooltip-surface.css";',
        'className="tooltip-anchor"',
        'className="ui-tooltip tooltip-surface"',
        'aria-hidden="true"',
        'className="visually-hidden" role="tooltip"',
        'onMouseEnter={showTooltip}',
        'onMouseLeave={hideTooltip}',
        'window.addEventListener("scroll", hide, true)',
        'aria-describedby": tooltipDescribedBy(',
    ):
        if fragment not in component:
            fail(f"Tooltip 组件缺少 {fragment}")
        structures += 1
    if 'import "../styles/tooltip.css";' in component:
        fail("旧 tooltip 基础层 import 不得回流")
    structures += 1
    rules = parse_rules(style)
    expected_pairs = {(media, selector) for media, selectors in ALLOWED.items() for selector in selectors}
    if {(media, selector) for media, selector, _ in rules} != expected_pairs:
        fail("Tooltip CSS selector/media 集合漂移")
    structures += 4
    by_group: dict[tuple[str | None, str], str] = {}
    for media, selector, body in rules:
        by_group.setdefault((media, selector), body)
    if declarations_of(by_group[(None, BASE)]) != BASE_DECLARATIONS:
        fail("Tooltip 基础层声明集合漂移")
    structures += 1
    if declarations_of(by_group[(None, BASE)]) .get("animation") != "tooltip-enter 90ms ease-out":
        fail("Tooltip 基础动效契约漂移")
    structures += 1
    for media in (REDUCED, MOTION_SELECTOR):
        if declarations_of(by_group[(media, BASE)]) != MOTION_DECLARATIONS:
            fail(f"Tooltip {media} 减少动效声明漂移")
        structures += 1
    if declarations_of(by_group[(MEDIA, BASE)]) != {"max-width": "min(220px, calc(100vw - 12px))"}:
        fail("Tooltip 640px 窄窗宽度漂移")
    structures += 1
    for fragment in (
        "border: 1px solid var(--cpui-border);",
        "background: var(--cpui-surface);",
        "color: var(--cpui-foreground);",
        "animation-duration: 0.01ms;",
        "animation-iteration-count: 1;",
    ):
        if fragment not in style:
            fail(f"Tooltip CSS 缺少 {fragment}")
        structures += 1
    if "check_tooltip_visual.py" not in manifest or "check_tooltip_visual.py" not in docs:
        fail("Tooltip visual guard 未接入 manifest 或技术文档")
    forbidden = ("!important", "@import", "url(", "content:", "attr(", "animation: none")
    if any(token in style for token in forbidden) or re.search(
        r"#(?![0-9a-fA-F]*[g-zA-Z])[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\s*\(|(?<![\d.])0(?:\.0+)?(?:s|ms)\b", style):
        fail("Tooltip CSS 含禁用的外部资源、硬编码颜色或无效动效")
    if re.search(r"\b(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)\b|\b(?:fetch|WebSocket|EventSource|ipcRenderer)\b|\b(?:localStorage|sessionStorage|indexedDB)\b", component + style):
        fail("Tooltip 切片新增危险 runtime")
    if re.search(r"data-(?:tooltip|ui-tooltip)|(?:href|src)=", component):
        fail("Tooltip 不得新增敏感属性或外部链接")
    behaviors = 0
    for condition, message in (
        ("const GAP = 8;" in component, "保留安全间距"),
        ("setVisible(false)" in component, "保留收起行为"),
        ('window.addEventListener("resize", update)' in component, "保留视口测量"),
        ("useEffect(() => clearTimer, [])" in component, "保留定时器清理"),
        ('position = "top"' in component and "delay = 400" in component, "保留默认位置与延迟"),
        ("tooltipShift(tooltipBox(nextAnchor, size, position)" in component, "保留视口钳制"),
        ("tooltipDescribedBy(" in component, "保留描述关联"),
    ):
        if not condition:
            fail(message)
        behaviors += 1
    for source_name, source in (("app.css", app_style), ("replica.css", replica_style)):
        if legacy_theme_errors(source):
            fail(f"{source_name} 不得保留已迁移的 Tooltip 主题声明")
    legacy_theme_mutations = (
        (replica_style + "\n.tooltip-anchor .tooltip-surface { background: var(--panel-glass); }", "background 旧级联回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface { color: var(--text-main); }", "color 旧级联回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface { box-shadow: var(--shadow-popup); }", "box-shadow 旧级联回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface-extra { color: var(--text-main); }", "相似 class 不应误报"),
        (replica_style + "\n.foo, .tooltip-anchor .tooltip-surface { color: var(--text-main); }", "混合 selector 回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface { background-color: var(--panel-glass); }", "长属性回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface.foo { color: var(--text-main); }", "复合 class 回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface:hover { box-shadow: var(--shadow-popup); }", "伪类回流"),
        (replica_style + '\n[class~="tooltip-surface"] { background: var(--panel-glass); }', "引号属性选择器回流"),
        (replica_style + "\n[class~=tooltip-surface] { color: var(--text-main); }", "无引号属性选择器回流"),
        (replica_style + '\n[class^="tooltip-surface"] { box-shadow: var(--shadow-popup); }', "前缀属性选择器回流"),
        (replica_style + "\n:is(.tooltip-surface) { background: var(--panel-glass); }", ":is 函数 selector 回流"),
        (replica_style + "\n:where(.tooltip-surface) { background: var(--panel-glass); }", ":where 函数 selector 回流"),
        (replica_style + "\n:has(.tooltip-surface) { background: var(--panel-glass); }", ":has 函数 selector 回流"),
        (replica_style + "\n.tooltip-surface::after { color: var(--text-main); }", "伪元素回流"),
        (replica_style + "\n@media (min-width: 1px) { .tooltip-anchor .tooltip-surface { background: var(--panel-glass); } }", "单行媒体查询回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-s\\75 rface { color: var(--text-main); }", "转义 class 回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface .child { color: var(--text-main); }", "后代 selector 回流"),
        (replica_style + '\n[class~="tooltip-surface-extra"] { color: var(--text-main); }', "属性相似 class 不应误报"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface { border: 1px solid var(--cpui-border); }", "保留 border 几何不应误报"),
        (app_style + "\n.tooltip-surface { background: var(--panel-glass); }", "app.css 回流"),
        (replica_style + "\n:is(.tooltip-surface) { color: var(--text-main); }", "replica.css 回流"),
        (app_style + '\n[class~="tooltip-surface"] { box-shadow: var(--shadow-popup); }', "app.css 属性选择器回流"),
        (replica_style + "\n.tooltip-anchor .tooltip-surface { background-color: var(--panel-glass); }", "replica.css 祖先 + 长属性回流"),
        (app_style + "\n.tooltip-surface-extra { color: var(--text-main); }", "app.css 相似 class 不应误报"),
        (replica_style + "\n.tooltip-surface { border: 1px solid var(--border-color); }", "replica.css 保留 border 几何不应误报"),
    )
    no_false_positive = {
        "相似 class 不应误报",
        "属性相似 class 不应误报",
        "保留 border 几何不应误报",
        "app.css 相似 class 不应误报",
        "replica.css 保留 border 几何不应误报",
    }
    for mutated, label in legacy_theme_mutations:
        if label in no_false_positive:
            if legacy_theme_errors(mutated):
                fail(f"旧级联边界误报：{label}")
        else:
            if not legacy_theme_errors(mutated):
                fail(f"旧级联变异未拒绝：{label}")
        behaviors += 1
    return structures, behaviors

if __name__ == "__main__":
    try:
        structural, behavioral = check()
    except (OSError, ValueError) as error:
        print(f"Tooltip visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
    print(f"Tooltip visual: {structural} structural checks, {behavioral} behavior checks passed")
