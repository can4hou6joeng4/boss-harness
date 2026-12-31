#!/usr/bin/env python3
"""核对敏感操作审批卡的 CPUI 纯视觉切片与审批契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/approval-card.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".approval-card-surface"
ALLOWED_SELECTORS = frozenset({
    SCOPE, SCOPE + ":focus-visible", SCOPE + " .approval-head",
    SCOPE + " .approval-description",
    SCOPE + " .approval-payload", SCOPE + " .approval-remember-label",
    SCOPE + " .approval-actions", SCOPE + " .approval-archived-note",
    SCOPE + " .approval-decision", SCOPE + " .approval-decision.is-approved",
    SCOPE + " .approval-decision.is-rejected", SCOPE + " .approval-btn",
    SCOPE + " .approval-btn.approve", SCOPE + " .approval-btn.approve:hover",
    SCOPE + " .approval-btn.secondary", SCOPE + " .approval-btn.secondary:hover",
    SCOPE + " .approval-btn.deny", SCOPE + " .approval-btn.deny:hover",
    SCOPE + " .approval-btn:disabled",
})
RUNTIME = re.compile(r"fetch\s*\(|window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|document\.|querySelector|querySelectorAll|setTimeout|setInterval|localStorage|sessionStorage|eval\s*\(|new WebSocket|@import|url\s*\(", re.I)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def split_selectors(prelude: str) -> list[str]:
    return [part.strip() for part in prelude.split(",")]

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            depth = 1
            closing = opening + 1
            while closing < end and depth:
                if cleaned[closing] == "{": depth += 1
                elif cleaned[closing] == "}": depth -= 1
                closing += 1
            if depth:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing - 1]
            if prelude.startswith("@"):
                if prelude not in {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}:
                    raise ValueError("不允许的媒体条件：" + prelude)
                walk(opening + 1, closing - 1, contexts + (prelude,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                rules.extend((selector, body, contexts) for selector in selectors)
            cursor = closing
    walk(0, len(cleaned), ())
    return rules

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    errors: list[str] = []
    try:
        rules = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    if not rules:
        errors.append("缺少样式规则")
    if re.search(r"!\s*important|url\s*\(|@import", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I):
        errors.append("硬编码颜色")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0+(?:\.0+)?(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    for selector, body, contexts in rules:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        motion = bool(re.search(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", body, re.I))
        if motion and not reduced:
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in rules if candidate_selector == selector and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", candidate, re.I) for candidate in overrides):
                errors.append("动效规则未限定 reduced-motion")
    if not any("prefers-reduced-motion" in context for _, _, contexts in rules for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"transition-duration\s*:\s*0\.01ms\b", cleaned, re.I):
        errors.append("缺少 0.01ms")
    return errors

def main() -> int:
    try:
        component, style, app_css, replica, docs = map(read, (COMPONENT, STYLE, APP_CSS, REPLICA, DOCS))
        structures = 0
        structures += expect(component.count('import "../styles/approval-card.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('className="approval-card approval-card-surface" tabIndex={-1}') == 1, "surface marker 必须唯一")
        structures += expect(len(parse_rules(style)) >= 22, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-success", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        structures += expect(".approval-card" not in app_css.split("/* ApprovalCard base styles", 1)[0][-400:], "旧审批卡规则残留")
        structures += expect(".approval-card" not in replica, "replica.css 不得残留审批卡规则")
        behaviors = 0
        for selector in (SCOPE + " .approval-deadline", SCOPE + " .approval-deadline.is-soon", SCOPE + " .approval-deadline.is-expired"):
            deadline_legacy = style + f"\n{selector} {{ color: var(--cpui-muted); }}\n"
            behaviors += expect(any("越界或未登记 selector" in error for error in style_errors(deadline_legacy)), "倒计时旧级联回流未拒绝：" + selector)
        contracts = (("data-approval-approve={item.id}" in component, "批准提交入口"), ("item.approval.onlineDecision === false" in component and "approval/respond RPC" in component, "非双向只读播报"), ("className=\"approval-btn deny\"" in component, "拒绝按钮"), ("item.approval.consequential" in component and "approvalSubmission.setRemember" in component, "记住选择开关"), ('<p className="approval-archived-note" role="status">' in component, "归档播报"), ("<ApprovalDeadline deadline={item.approval.deadline} />" in component, "倒计时挂载"), ("approvalDecisionText(" in component, "决定文案纯函数"), (component.count("data-approval-approve=") == 1, "data 属性集合稳定"), ("approval-card" in component and "tabIndex={-1}" in component, "焦点语义"), (not RUNTIME.search(style), "样式不得新增 runtime"), ("dangerouslySetInnerHTML" not in component and "innerHTML" not in component, "不得引入危险 HTML"))
        for condition, label in contracts:
            behaviors += expect(condition, label + "契约缺失")
        mutations = ((style.replace(SCOPE + " {", SCOPE + ", body {", 1), "越界或未登记 selector", "逗号外部 selector"), (style.replace(SCOPE + " {", SCOPE + "-evil {", 1), "越界或未登记 selector", "恶意作用域"), (style.replace("@media (max-width: 640px)", "@media (orientation: portrait)", 1), "不允许的媒体条件", "非法媒体"), (style.replace("color: var(--cpui-muted);", "color: rgb(0,0,0);", 1), "硬编码颜色", "硬编码颜色"), (style.replace("transition-duration: 0.01ms;", "transition: none;", 1), "无效动效时长", "none 动效"), (style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1), "无效动效时长", "零时长"), (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "外部资源或 important", "important"), (style.replace("color: var(--cpui-muted);", "color: URL(https://example.test/a);", 1), "外部资源或 important", "URL"))
        for mutated, expected, label in mutations:
            diagnostics = style_errors(mutated)
            behaviors += expect(any(expected in diagnostic for diagnostic in diagnostics), "mutation 未触发守卫：" + label)
    except (OSError, ValueError) as error:
        print("ApprovalCard visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print(f"ApprovalCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
