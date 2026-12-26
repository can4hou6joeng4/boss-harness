#!/usr/bin/env python3
"""核对导航栏壳层的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/navigation-rail.css"


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def check_structure(component: str, style: str) -> int:
    checks = (
        ('import "../styles/navigation-rail.css";' in component, "缺少导航栏样式导入"),
        (len(re.findall(r"^\.navigation-rail[^\n{]*\{", style, re.MULTILINE)) >= 8, "导航栏作用域规则不足"),
        (all(line.strip().startswith(".navigation-rail") for line in re.findall(r"^[^@\n][^\n{]*\{", style, re.MULTILINE)), "存在导航栏外的未作用域选择器"),
        (all(token in style for token in ("--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color")), "未使用完整 CPUI 导航令牌"),
        ("@media (max-width: 640px)" in style, "缺少窄窗规则"),
        ("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则"),
        ("outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)" in style, "缺少焦点环令牌"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def check_behavior(component: str, style: str) -> int:
    checks = (
        ('aria-label="快捷导航"' in component, "导航栏缺少无障碍名称"),
        ('aria-current={props.page === "home" ? "page" : undefined}' in component, "主页缺少当前页语义"),
        ('aria-haspopup="menu"' in component and 'aria-expanded={menu === "explore"}' in component, "探索菜单语义缺失"),
        ('role="menuitemcheckbox"' in component and "aria-checked={layout.pinned.includes(item.id)}" in component, "固定导航菜单语义缺失"),
        ('role="status"' in component and "STORAGE_WARNING" in component, "存储状态语义缺失"),
        ("setMenu(null)" in component and "onNavigate" in component, "导航回调契约缺失"),
        (all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")), "新增危险 DOM"),
        (not re.search(r"window\.boss|fetch\(|ipcRenderer", style), "样式新增 IPC 或网络调用"),
        ("@import" not in style and "url(" not in style, "样式引入外部资源"),
        (not re.search(r"#[0-9a-fA-F]{3,8}", style), "样式硬编码颜色"),
        ("!important" not in style, "样式使用 important"),
        (".project-sidebar" not in style and ".titlebar" not in style, "切片越界修改项目侧栏或标题栏"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        structures = check_structure(component, style)
        behaviors = check_behavior(component, style)
    except (OSError, ValueError) as error:
        print(f"Navigation rail visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Navigation rail visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
