#!/usr/bin/env python3
"""核对结构化提问卡的 CPUI 纯视觉切片与既有选中、键盘、焦点与播报契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
CARD = "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/question-card.css"
GUARD = "scripts/check_question_card.py"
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

def _check_structures(card: str, style: str) -> int:
    fragments = (
        'import "../styles/question-card.css";',
        'className="question-card question-card-surface"',
        'role={allowMultiple ? "group" : "radiogroup"}',
        'aria-pressed={allowMultiple ? isPicked : undefined}',
        'aria-checked={allowMultiple ? undefined : isPicked}',
        "questionRadioTabIndex(index, picked.indexOf(option), question.options.length)",
        "data-question-submit={messageId}",
        'role={failed ? "alert" : "status"}',
        'aria-live={failed ? "assertive" : "polite"}',
        "data-question-phase={effectiveStatus}",
    )
    count = sum(_expect(fragment in card, f"QuestionCard 缺少 {fragment}") for fragment in fragments)
    count += _expect(".question-card-surface" in style, "CSS 未限定 question-card-surface 作用域")
    scoped = all(
        ".question-card-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:question-|approval-btn)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在提问卡作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(card: str, style: str, guard: str) -> int:
    checks = (
        ("保留 roving tabindex", "questionRadioTabIndex" in card and "questionOptionStep" in card),
        ("保留选中与键盘切换", "onToggle(next, false)" in card and "onToggle(option, allowMultiple)" in card),
        ("保留提交回执标记", "data-question-submit={messageId}" in card and "data-question-status={messageId}" in card),
        ("保留状态播报语义", 'role={failed ? "alert" : "status"}' in card and 'aria-live={failed ? "assertive" : "polite"}' in card),
        ("保留焦点接管", "questionFocusTarget(effectiveStatus, previous, activeState)" in card),
        ("守卫已兼容样式导入", "question-card-css-stub.cjs" in guard),
        ("不新增危险 DOM", all(value not in card for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不把提问数据写入新属性", not re.search(r"href=|src=|data-(?!question-submit|question-status|question-phase)[a-z-]+=\{", card)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        card = _read(CARD)
        style = _read(STYLE)
        guard = _read(GUARD)
        docs = _read(DOCS)
        structures = _check_structures(card, style)
        behaviors = _check_behaviors(card, style, guard)
        _expect("check_question_card_visual.py" in docs, "技术文档缺少 QuestionCard guard 说明")
    except (OSError, ValueError) as error:
        print(f"QuestionCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"QuestionCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
