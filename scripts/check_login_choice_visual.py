#!/usr/bin/env python3
"""核对登录选项面板的 CPUI 作用域样式与键盘/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/LoginChoice.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-choice.css"
LEGACY = "apps/desktop/src/renderer/src/styles/login-sidebar.css"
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

def _selectors(css: str) -> list[str]:
    return [match.group(1).strip() for match in re.finditer(r"([^{}]+)\{", css)]

def _selector_has(css: str, selector: str, declaration: str) -> bool:
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = {" ".join(item.split()) for item in match.group(1).split(",")}
        if selector in selectors and declaration in match.group(2):
            return True
    return False

def _check_structures(component: str, style: str, legacy: str) -> int:
    fragments = (
        'import "../styles/login-choice.css";',
        'className="login-choice login-choice-surface is-choosing"',
        "const statusPanel = <section className={`login-choice login-choice-surface is-status",
    )
    count = sum(_expect(fragment in component, f"LoginChoice 缺少 {fragment}") for fragment in fragments)
    selectors = _selectors(style)
    count += _expect(len(selectors) >= 24, f"作用域规则过少：{len(selectors)}")
    count += _expect(all(selector.startswith(".login-choice-surface") or selector.startswith("@media") for selector in selectors), "存在未限定在作用域内的选择器")
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-danger", "--cpui-success", "--cpui-focus-ring-color")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("animation-duration: 0.01ms" in style and "transition-duration: 0.01ms" in style, "减少动效必须使用 0.01ms")
    border = "border: 1px solid var(--cpui-border)"
    count += _expect(_selector_has(style, ".login-choice-surface", border), "登录卡片缺少 1px 边框")
    count += _expect(_selector_has(style, ".login-choice-surface .login-option-number", border), "选项序号缺少 1px 边框")
    count += _expect(_selector_has(style, ".login-choice-surface .login-choice-recommendation", border), "推荐标签缺少 1px 边框")
    for selector in (
        ".login-choice-surface .login-choice-close",
        ".login-choice-surface .login-choice-option",
        ".login-choice-surface .login-options-trigger",
        ".login-choice-surface .login-choice-secondary",
    ):
        count += _expect(_selector_has(style, selector, "background: transparent"), f"{selector} 缺少透明按钮背景")
    reduced = style.split("@media (prefers-reduced-motion: reduce)", 1)[1]
    count += _expect(
        ".login-choice-surface .login-status-symbol.is-loading" in reduced
        and "animation-duration: 0.01ms" in reduced,
        "reduced-motion 必须覆盖加载指示器的高优先级选择器",
    )
    count += _expect(".login-choice-surface" not in legacy, "旧 login-sidebar.css 不得声明 CPUI surface")
    count += _expect(not re.search(r"^\.login-choice(?:\s|\{|\.)", legacy, re.M) is None, "旧登录选择规则缺失，无法确认迁移边界")
    count += _expect(not any(re.search(r"^\.login-choice(?:\s|\{|\.)", selector) for selector in selectors), "存在未加 surface 作用域的 login-choice 选择器")
    count += _expect(not re.search(r"^\.(?:login-choice|is-status|is-connected)\b[^{}]*\{[^{}]*(?:--text-|--accent-|--btn-|--border-color|--composer-bg|--bg-(?:sidebar|window))", legacy, re.M), "login-sidebar.css 仍保留 LoginChoice 旧主题 token")
    return count

def _check_behaviors(component: str, style: str, legacy: str) -> int:
    checks = (
        ("保留 radiogroup 语义", 'role="radiogroup"' in component and "aria-orientation" in component),
        ("保留 roving tabindex", "tabIndex={choice === option.id ? 0 : -1}" in component),
        ("保留意图纯函数判定", "const intent = loginChoiceIntent(optionIds, choice, focused, event.key, event.repeat);" in component),
        ("保留忙碌过渡态锁定", "if (busy || advancing || timer.current !== null) return;" in component),
        ("保留忙碌焦点落到状态区", "busyStatus.current.focus({ preventScroll: true });" in component),
        ("保留状态播报", 'aria-live="polite" aria-atomic="true"' in component),
        ("保留外部点击收起", 'document.addEventListener("pointerdown", handleOutsidePointer, true);' in component),
        ("保留数字快捷键", "/^[1-9]$/.test(event.key)" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", component + style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
    )
    count = sum(_expect(condition, message) for message, condition in checks)
    mutations = (
        (".login-choice { color: var(--text-main); }", "legacy root"),
        (".login-choice-option:hover { color: var(--text-main); }", "legacy option"),
        (".login-choice-submit { background: var(--btn-primary-bg); }", "legacy submit"),
        (".login-choice-secondary:focus-visible { color: var(--text-main); }", "legacy secondary"),
        (".login-choice-extra { color: var(--text-main); }", "similar class"),
    )
    for mutation, label in mutations:
        combined = legacy + "\n" + mutation
        found = bool(re.search(r"\.login-choice(?:-option|-submit|-secondary)?(?:\s|:|\{|$)", mutation))
        if label == "similar class":
            count += _expect(not found and ".login-choice-extra" in mutation, "相似 class mutation 被错误视为目标")
        else:
            count += _expect(found and "login-choice-surface" not in mutation and re.search(r"(?:color|background)\s*:\s*var\(--(?:text|btn)-", mutation), f"{label} mutation 构造失败")
    count += _expect(".login-choice-extra" not in style and ".login-choice-extra" not in component, "相似 class 泄漏")
    return count

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        legacy = _read(LEGACY)
        docs = _read(DOCS)
        structures = _check_structures(component, style, legacy)
        behaviors = _check_behaviors(component, style, legacy)
        _expect("check_login_choice_visual.py" in docs, "技术文档缺少 LoginChoice guard 说明")
    except (OSError, ValueError) as error:
        print(f"LoginChoice visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LoginChoice visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
