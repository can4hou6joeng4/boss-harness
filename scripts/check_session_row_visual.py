#!/usr/bin/env python3
"""核对侧栏会话行的 CPUI 纯视觉切片：作用域令牌样式与焦点、徽标播报契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/session-row.css"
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

def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "../styles/session-row.css";',
        '<button className="session-select session-row-surface" onClick={() => props.onSelectSession(session)}',
    )
    count = sum(_expect(fragment in component, f"ProjectSidebar 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.session-row-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 12, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".session-row-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-warning", "--cpui-danger", "--cpui-success")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留当前会话标记", 'aria-current={selected ? "page" : undefined}' in component),
        ("保留状态点分支", 'session.status === "running" ? " running"' in component and '" interrupted"' in component and '" failed"' in component),
        ("保留隐藏与归档徽标", "session-hidden-badge" in component and "session-archived-badge" in component),
        ("保留待审批与队列徽标千分位", "formatCount(queuePaused)" in component and "formatCount(queueActive)" in component),
        ("保留暂停徽标分支", '" has-paused"' in component),
        ("保留焦点恢复选择器", 'querySelector<HTMLElement>(".session-select")' in component),
        ("不扩大徽标类名匹配面", component.count("session-row-surface") == 1),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_session_row_visual.py" in docs, "技术文档缺少 SessionRow guard 说明")
    except (OSError, ValueError) as error:
        print(f"SessionRow visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SessionRow visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
