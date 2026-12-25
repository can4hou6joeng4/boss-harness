#!/usr/bin/env python3
"""核对外科执行计划卡的 CPUI 纯视觉切片：作用域令牌样式与计划编辑契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/plan-card.css"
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
        'import "../styles/plan-card.css";',
        '<div className="plan-card plan-card-surface">',
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.plan-card-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 10, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".plan-card-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-accent")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留状态徽标分支", 'item.plan.status === "approved" ? "已批准"' in component),
        ("保留计划展开语义", "<summary className=\"plan-disclosure\">查看执行计划</summary>" in component),
        ("保留示例编辑草稿绑定", "planDrafts[item.id] ?? item.plan.content" in component),
        ("保留选项单选组", 'type="radio"' in component and "selectedOption" in component),
        ("保留示例限定按钮", "仅修改示例计划，不执行招聘操作。" in component),
        ("保留 Markdown 渲染路径", "<RichMarkdown content={item.plan.content} />" in component),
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
        _expect("check_plan_card_visual.py" in docs, "技术文档缺少 PlanCard guard 说明")
    except (OSError, ValueError) as error:
        print(f"PlanCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"PlanCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
