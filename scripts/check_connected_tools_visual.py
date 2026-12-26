#!/usr/bin/env python3
"""核对已连接工具区的 CPUI 视觉作用域与交互契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"
STYLES = ROOT / "apps/desktop/src/renderer/src/styles/connected-tools.css"

COMPONENT_FRAGMENTS = (
    'import "../styles/connected-tools.css";',
    'className="connected-tools-surface"',
    'data-connected-tools-section',
    'data-tool-catalog-refresh',
    'aria-label="重新读取工具清单"',
    'data-tool-catalog-state={state}',
    'role={state === "error" ? "alert" : "status"}',
    'className="connected-tools-list"',
    'className="connected-tools-card"',
    'className="connected-tools-name"',
    'className="connected-tools-description"',
)
STYLE_FRAGMENTS = (
    ".connected-tools-surface",
    "var(--cpui-surface)",
    "var(--cpui-border)",
    "var(--cpui-foreground)",
    "var(--cpui-muted)",
    "var(--cpui-focus-ring-color)",
    "var(--cpui-control-height-sm)",
    "var(--cpui-motion-fast)",
    ".connected-tools-refresh:focus-visible",
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
    "overflow-wrap: anywhere",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def check_structure(component: str, styles: str) -> int:
    missing = [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in component]
    missing.extend(fragment for fragment in STYLE_FRAGMENTS if fragment not in styles)
    if missing:
        raise ValueError("缺少视觉契约：" + "、".join(missing))
    return len(COMPONENT_FRAGMENTS) + len(STYLE_FRAGMENTS)


def check_behavior(component: str, styles: str) -> int:
    checks = (
        (component.count("data-tool-catalog-refresh"), 1, "刷新标记必须唯一"),
        (component.count("data-connected-tools-section"), 1, "区域标记必须唯一"),
        (styles.count(".connected-tools-surface"), 22, "样式选择器必须限定在区域作用域内"),
        (styles.count("var(--cpui-"), 19, "样式必须使用 CPUI 语义令牌"),
    )
    passed = 0
    for actual, expected, message in checks:
        if actual < expected:
            raise ValueError(f"{message}，实际 {actual}，至少需要 {expected}")
        passed += 1

    for raw in re.findall(r"(?m)^[ \t]*([^@{}\n][^{\n]*)\{", styles):
        raw = raw.strip()
        if not raw.startswith(".connected-tools-surface"):
            raise ValueError(f"发现未作用域选择器：{raw}")
    forbidden = ("!important", "@import", "url(", "ipcRenderer", "fetch(", "window.boss")
    if any(fragment in styles for fragment in forbidden):
        raise ValueError("视觉样式包含禁止的外部资源或运行时能力")
    if "transition: none" in styles:
        raise ValueError("减少动效应使用有效时长令牌，不应写无效的 transition: none")
    return passed + 3


def main() -> int:
    try:
        component = read(COMPONENT)
        styles = read(STYLES)
        structure = check_structure(component, styles)
        behavior = check_behavior(component, styles)
    except (OSError, ValueError) as error:
        print(f"已连接工具区视觉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"已连接工具区视觉一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
