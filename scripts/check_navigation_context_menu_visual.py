#!/usr/bin/env python3
"""核对 NavigationRail context Popover 的 CPUI scoped 视觉与行为边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-context-menu.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
APP = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
POPOVER = ROOT / "apps/desktop/src/renderer/src/components/Popover.tsx"
SCOPE = ".navigation-context-menu-surface"
ROOT_SELECTOR = ".ui-popover.ui-popover-portal.navigation-context-menu.navigation-context-menu-surface[data-popover]"
FORBIDDEN = (
    re.compile(r"!\s*important\b|\burl\s*\(", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I),
    re.compile(r"\b(?:--text|--btn|--border|--accent|--bg-window)", re.I),
    re.compile(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0+(?:\.0+)?\s*(?:s|ms)\b", re.I),
    re.compile(r"\b(?:red|blue|green|black|white|yellow|orange|purple|gray|grey)\b", re.I),
)
RUNTIME = re.compile(r"fetch\s*\(|ipcRenderer|window\.boss|localStorage|sessionStorage|innerHTML|outerHTML|querySelector|createElement|WebSocket\s*\(|eval\s*\(|import\s*\(", re.I)


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def css_rules(style: str) -> list[tuple[str, str]]:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    return [(match.group(1).strip(), match.group(2)) for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", cleaned)]


def selector_errors(style: str) -> list[str]:
    allowed = {
        ROOT_SELECTOR,
        f"{SCOPE} > button",
        f"{SCOPE} > button:hover",
        f"{SCOPE} > button:focus-visible",
    }
    errors: list[str] = []
    for prelude, _ in css_rules(style):
        if prelude.startswith("@media"):
            continue
        for selector in (part.strip() for part in prelude.split(",")):
            if selector and selector not in allowed:
                errors.append(selector)
    return errors


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    replica = REPLICA.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    popover = POPOVER.read_text(encoding="utf-8")
    structural = 0
    behavior = 0

    structural += expect('../styles/navigation-context-menu.css' in component, "缺少 context 菜单样式导入")
    structural += expect('className="navigation-context-menu navigation-context-menu-surface"' in component, "缺少 context 菜单 marker")
    structural += expect(ROOT_SELECTOR in style, "context root selector 未完整作用域化")
    structural += expect(f"{SCOPE} > button" in style and f"{SCOPE} > button:hover" in style and f"{SCOPE} > button:focus-visible" in style, "context 按钮状态 selector 不完整")
    structural += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "缺少窄窗或 reduced-motion")
    structural += expect("transition-duration: 0.01ms" in style, "reduced-motion 必须使用 0.01ms")
    structural += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-space-1", "--cpui-space-2", "--cpui-control-height-md", "--cpui-motion-fast")), "缺少 CPUI token")
    context_focus_rules = [
        body for prelude, body in css_rules(style)
        if prelude == f"{SCOPE} > button:focus-visible"
    ]
    structural += expect(
        len(context_focus_rules) == 1 and "outline" not in context_focus_rules[0],
        "context 菜单不得复制共享 Popover 焦点几何",
    )
    structural += expect(not any(pattern.search(style) for pattern in FORBIDDEN), "context CSS 含旧变量、硬编码颜色或危险动效")
    structural += expect(not selector_errors(style), "context CSS 含越界 selector")
    structural += expect(not re.search(r"\.navigation-context-menu-extra\b", style), "context CSS 不得接受相似 class")
    structural += expect(not re.search(r"\.navigation-context-menu[^{}]*,", style), "context CSS 不得使用混合 selector")
    structural += expect(not re.search(r"navigation-context-menu", app), "app.css 不得保留 context 专属旧规则")
    structural += expect(not re.search(r"navigation-context-menu", replica), "replica.css 不得保留 context 专属旧规则")

    behavior += expect('open={menu === "context"}' in component and 'onClose={() => setMenu(null)}' in component, "context Popover 生命周期契约缺失")
    behavior += expect('anchorPoint={contextPoint}' in component and 'label="导航栏选项"' in component, "anchorPoint/ARIA label 契约缺失")
    behavior += expect('event.preventDefault()' in component and 'setContextPoint({ x: event.clientX, y: event.clientY })' in component and 'setMenu("context")' in component, "右键打开行为缺失")
    behavior += expect('onClick={openCustomize}' in component, "自定导航栏回调缺失")
    behavior += expect('setLayout({ order: DEFAULT_ORDER, pinned: DEFAULT_ORDER }); setMenu(null)' in component, "重置导航栏回调缺失")
    behavior += expect('role="menu"' in popover and 'data-popover' in popover and 'aria-label={label}' in popover, "Popover role/portal/ARIA 契约缺失")
    behavior += expect('anchorPoint' in popover and 'pointerdown' in popover and 'focusin' in popover and 'Escape' in popover and 'ResizeObserver' in popover and 'MutationObserver' in popover, "Popover 定位/关闭/观察器契约缺失")
    context_start = component.find('<Popover open={menu === "context"}')
    context_end = component.find('</Popover>', context_start)
    context_block = component[context_start:context_end if context_end >= 0 else len(component)]
    behavior += expect(context_start >= 0 and not RUNTIME.search(context_block), "context Popover 新增运行时能力")
    behavior += expect("ui-popover" in replica and ".ui-popover>button" in replica, "共享 Popover 几何必须保留")

    mutations = (
        (style + f"\n{ROOT_SELECTOR} {{ color: red; }}", "硬编码颜色"),
        (style + f"\n{SCOPE}-extra > button {{ color: var(--cpui-muted); }}", "相似 class"),
        (style + f"\n{ROOT_SELECTOR}, body {{ color: var(--cpui-muted); }}", "混合 selector"),
        (style + f"\n{ROOT_SELECTOR} {{ transition: opacity 0s; }}", "零时长动效"),
        (style + f"\n{ROOT_SELECTOR} {{ background: url(https://example.test/a); }}", "外部 URL"),
    )
    for mutated, label in mutations:
        if label == "相似 class":
            expect(any("navigation-context-menu-surface-extra" in selector for selector in selector_errors(mutated)), f"mutation 未拒绝：{label}")
        elif label == "混合 selector":
            expect(any(selector == "body" for selector in selector_errors(mutated)), f"mutation 未拒绝：{label}")
        else:
            expect(any(pattern.search(mutated) for pattern in FORBIDDEN), f"mutation 未触发：{label}")
        behavior += 1

    print(f"Navigation context menu visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Navigation context menu visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
