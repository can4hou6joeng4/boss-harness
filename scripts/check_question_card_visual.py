#!/usr/bin/env python3
"""核对结构化提问卡的 CPUI 纯视觉切片与既有选中、键盘与焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/question-card.css"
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
        'import "../styles/question-card.css";',
        'className="question-card question-card-surface"',
        'role={allowMultiple ? "group" : "radiogroup"}',
        'aria-pressed={allowMultiple ? isPicked : undefined}',
        "questionRadioTabIndex(index, picked.indexOf(option), question.options.length)",
        "data-question-submit={messageId}",
        'role={failed ? "alert" : "status"}',
        "data-question-phase={effectiveStatus}",
        "questionFocusTarget(effectiveStatus, previous, activeState)",
    )
    count = sum(_expect(fragment in component, f"QuestionCard 缺少 {fragment}") for fragment in fragments)
    count += _expect(".question-card-surface" in style, "CSS 未限定 question-card-surface 作用域")
    scoped = all(
        ".question-card-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:question-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在提问卡作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留单选 roving tabindex", "questionRadioTabIndex(index, picked.indexOf(option), question.options.length)" in component),
        ("保留选项键盘步进", "questionOptionStep(index, question.options.length, event.key)" in component),
        ("保留提交焦点接管", "questionFocusTarget(effectiveStatus, previous, activeState)" in component and "statusRef.current?.focus" in component and "submitRef.current?.focus" in component),
        ("保留状态播报语义", 'role={failed ? "alert" : "status"}' in component and 'aria-live={failed ? "assertive" : "polite"}' in component),
        ("保留提交禁用与忙碌", "disabled={submitDisabled}" in component and "aria-busy={submitting || undefined}" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把消息数据写入新属性", not re.search(r"href=|src=|data-(?!question-submit|question-status|question-phase)[a-z-]+=\{", component)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_question_card_visual.py" in docs, "技术文档缺少 QuestionCard guard 说明")
    except (OSError, ValueError) as error:
        print(f"QuestionCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"QuestionCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
