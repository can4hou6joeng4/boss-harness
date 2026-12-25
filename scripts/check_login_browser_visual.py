#!/usr/bin/env python3
"""核对内置浏览器面板的 CPUI 纯视觉切片：作用域令牌样式与登录状态机契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PANEL = "apps/desktop/src/renderer/src/shell/LoginBrowserPanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-browser-surface.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _check_structures(panel: str, style: str) -> int:
    panel_fragments = (
        'import "../styles/login-browser-surface.css";',
        'className="login-browser-panel login-browser-surface"',
        'aria-label="当前会话的内置浏览器"',
    )
    count = sum(_expect(fragment in panel, f"LoginBrowserPanel 缺少 {fragment}") for fragment in panel_fragments)
    rules = re.findall(r"^\.login-browser-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 18, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".login-browser-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-background", "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-danger")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(panel: str, style: str) -> int:
    checks = (
        ("保留会话作用域错误绑定", "const controlMessage = controlError?.scope === scope ? controlError.message : \"\";" in panel),
        ("保留遮挡状态受可用性约束", "const coveredNow = covered && available;" in panel),
        ("保留控制请求序号防迟到回执", "if (controlAttempt.current !== request) return;" in panel),
        ("保留官方域名地址栏展示", "<span>www.zhipin.com</span>" in panel and "官方页面" in panel),
        ("保留布局同步失败不静默", "浏览器位置未能同步" in panel),
        ("保留页脚状态文案分支", '"正在验证账号…"' in panel and '"账号连接已完成"' in panel and '"登录未完成"' in panel),
        ("不新增危险 DOM", all(value not in panel for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用点", panel.count("window.boss.platformLogin(") == 3 and panel.count("window.boss") == 4),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("样式不携带行为逻辑", not re.search(r"(?:window\.boss|fetch|ipcRenderer|invoke)", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        panel = _read(PANEL)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(panel, style)
        behaviors = _check_behaviors(panel, style)
        _expect("check_login_browser_visual.py" in docs, "技术文档缺少 LoginBrowserPanel guard 说明")
    except (OSError, ValueError) as error:
        print(f"LoginBrowserPanel visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LoginBrowserPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
