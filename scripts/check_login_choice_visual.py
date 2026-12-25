#!/usr/bin/env python3
"""核对登录选项面板的 CPUI 纯视觉切片：作用域令牌样式与键盘/焦点契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/LoginChoice.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-choice.css"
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
        'import "../styles/login-choice.css";',
        'className="login-choice login-choice-surface is-choosing"',
        "const statusPanel = <section className={`login-choice login-choice-surface is-status",
    )
    count = sum(_expect(fragment in component, f"LoginChoice 缺少 {fragment}") for fragment in fragments)
    rules = re.findall(r"^\.login-choice-surface[^\n{]*\{", style, re.M)
    count += _expect(len(rules) >= 25, f"作用域规则过少：{len(rules)}")
    count += _expect(all(rule.startswith(".login-choice-surface") for rule in rules), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-danger", "--cpui-success")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留 radiogroup 语义", 'role="radiogroup"' in component and "aria-orientation" in component),
        ("保留 roving tabindex", "tabIndex={choice === option.id ? 0 : -1}" in component),
        ("保留意图纯函数判定", "const intent = loginChoiceIntent(optionIds, choice, focused, event.key, event.repeat);" in component),
        ("保留忙碌过渡态锁定", "if (busy || advancing || timer.current !== null) return;" in component),
        ("保留忙碌焦点落到状态区", "busyStatus.current.focus({ preventScroll: true });" in component),
        ("保留状态播报", 'aria-live="polite" aria-atomic="true"' in component),
        ("保留外部点击收起", 'document.addEventListener("pointerdown", handleOutsidePointer, true);' in component),
        ("保留数字快捷键", '/^[1-9]$/.test(event.key)' in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", component + style)),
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
        _expect("check_login_choice_visual.py" in docs, "技术文档缺少 LoginChoice guard 说明")
    except (OSError, ValueError) as error:
        print(f"LoginChoice visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LoginChoice visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
