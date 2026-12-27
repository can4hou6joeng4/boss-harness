#!/usr/bin/env python3
"""核对 NavigationRail Explore portal 菜单的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-explore-menu.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/navigation-menus.css"

SCOPE = ".rail-explore-menu-surface"
REQUIRED_SELECTORS = (
    ".ui-popover.rail-explore-menu.rail-explore-menu-surface[data-popover]",
    f"{SCOPE} .menu-label",
    f"{SCOPE} .explore-menu-row",
    f"{SCOPE} .explore-menu-row:hover",
    f"{SCOPE} .explore-menu-row:focus-within",
    f"{SCOPE} .explore-menu-row > button",
    f"{SCOPE} .explore-menu-row > button:first-child",
    f"{SCOPE} .explore-menu-row > button:first-child > span",
    f"{SCOPE} .explore-menu-row > button:hover",
    f"{SCOPE} .explore-menu-row > button:focus-visible",
    f"{SCOPE} .explore-menu-row .explore-pin",
    f"{SCOPE} .explore-menu-row:hover .explore-pin",
    f"{SCOPE} .explore-menu-row:focus-within .explore-pin",
    f"{SCOPE} .explore-menu-row .explore-pin.is-pinned",
)
REQUIRED_TOKENS = (
    "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-5",
    "--cpui-control-height-md", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast",
)
FORBIDDEN = (
    re.compile(r"!\s*important\b", re.I),
    re.compile(r"@import\b|\burl\s*\(", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I),
    re.compile(r"\b(?:var\(\s*)?--(?:text|btn|border|accent|bg-window)", re.I),
    re.compile(r"\b(?:transition|animation)\s*:\s*none\b|\b(?:transition|animation)(?:-duration)?\s*:\s*0+(?:\.0+)?(?:s|ms)\b", re.I),
)


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    legacy = LEGACY.read_text(encoding="utf-8")
    structural = 0
    behavior = 0

    structural += expect('../styles/navigation-explore-menu.css' in component, "缺少 Explore 菜单样式导入")
    structural += expect('className="rail-explore-menu rail-explore-menu-surface"' in component, "缺少 Explore 菜单 marker")
    structural += expect(style.count(SCOPE) >= len(REQUIRED_SELECTORS), "Explore 样式作用域不完整")
    structural += expect(all(selector in style for selector in REQUIRED_SELECTORS), "缺少精确 scoped selector")
    structural += expect('@media (prefers-reduced-motion: reduce)' in style, "缺少 reduced-motion 覆盖")
    structural += expect('transition-duration: 0.01ms' in style, "reduced-motion 时长错误")
    structural += expect(all(token in style for token in REQUIRED_TOKENS), "缺少 CPUI token")
    structural += expect('rail-explore-menu' not in legacy and 'explore-menu-row' not in legacy, "navigation-menus.css 残留 Explore 旧规则")
    structural += expect(not any(pattern.search(style) for pattern in FORBIDDEN), "Explore CSS 含旧变量、硬编码颜色或危险动效")
    structural += expect('content:' not in style and 'attr(' not in style, "Explore CSS 不得使用 content/attr")

    behavior += expect('label="探索"' in component and 'initialFocus={exploreFocus}' in component, "Popover 焦点契约缺失")
    behavior += expect('contentRef={setExploreRef}' in component and 'onPointerEnter=' in component and 'onPointerLeave=' in component, "hover corridor 接线缺失")
    behavior += expect('data-menu-row' in component and 'role="menuitem"' in component, "菜单行语义缺失")
    behavior += expect('role="menuitemcheckbox"' in component and 'data-menu-keep-open' in component and 'aria-checked=' in component, "固定入口菜单契约缺失")
    behavior += expect('onClick={() => act(item.id)}' in component and 'onClick={() => pin(item.id)}' in component, "导航/固定回调缺失")
    behavior += expect('exploreMode.current = "hover"' in component and 'exploreMode.current = "keyboard"' in component, "hover/keyboard 模式缺失")
    behavior += expect('inTriangle(point' in component and 'scheduleHoverClose' in component, "Popover hover corridor 逻辑缺失")
    behavior += expect('event.isComposing' in component and 'event.keyCode === 229' in component, "IME 键盘保护缺失")
    behavior += expect('setMenu(null)' in component and 'closeExplore' in component, "菜单关闭回执缺失")
    behavior += expect('aria-current={item.page === props.page ? "page" : undefined}' in component, "当前页面 aria 契约缺失")
    behavior += expect('explore-pin.is-pinned' in style and 'opacity: 0' in style and 'opacity: 1' in style, "固定入口视觉状态缺失")
    behavior += expect(style.count('@media (prefers-reduced-motion: reduce)') == 1, "reduced-motion 区块应唯一")

    print(f"Navigation Explore menu visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Navigation Explore menu visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
