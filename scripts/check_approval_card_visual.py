#!/usr/bin/env python3
"""核对敏感操作审批卡的 CPUI 纯视觉切片：作用域令牌样式与审批提交契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/approval-card.css"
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
        'import "../styles/approval-card.css";',
        '<div className="approval-card approval-card-surface" tabIndex={-1}>',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.approval-card-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 15, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".approval-card-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-danger", "--cpui-warning")), "CSS 未使用完整 CPUI token")
    count += _expect("--cpui-focus-ring-width" in style and "--cpui-focus-ring-color" in style, "键盘焦点描边未使用 CPUI focus 令牌")
    count += _expect("tabular-nums" in style, "倒计时未使用等宽数字")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留卡片可聚焦语义", 'className="approval-card approval-card-surface" tabIndex={-1}' in component),
        ("保留批准提交入口", 'data-approval-approve={item.id}' in component),
        ("保留拒绝按钮", 'className="approval-btn deny"' in component),
        ("保留记住选择开关", "item.approval.consequential" in component and "approvalSubmission.setRemember" in component),
        ("保留归档说明播报", '<p className="approval-archived-note" role="status">' in component),
        ("保留倒计时组件挂载", "<ApprovalDeadline deadline={item.approval.deadline} />" in component),
        ("保留决定文案纯函数", "approvalDecisionText(" in component),
        ("不扩大 data 属性集合", component.count("data-approval-approve=") == 1),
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
        _expect("check_approval_card_visual.py" in docs, "技术文档缺少 ApprovalCard guard 说明")
    except (OSError, ValueError) as error:
        print(f"ApprovalCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ApprovalCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
