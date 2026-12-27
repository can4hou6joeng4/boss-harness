#!/usr/bin/env python3
"""核对执行计划卡的 CPUI 作用域样式与计划交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/plan-card.css"
APP_CSS = "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"
SCRIPT = "check_plan_card_visual.py"
SCOPE = ".plan-card-surface"
ALLOWED = {
    SCOPE,
    SCOPE + " .plan-head", SCOPE + " .plan-title", SCOPE + " .plan-title span",
    SCOPE + " .plan-status-badge", SCOPE + " .plan-disclosure",
    SCOPE + " .plan-disclosure:hover", SCOPE + " .plan-disclosure:focus-visible",
    SCOPE + " details > .agent-markdown", SCOPE + " .plan-options-grid",
    SCOPE + " .plan-option-label", SCOPE + " .plan-option-label.active",
    SCOPE + " .plan-option-label input", SCOPE + " .plan-option-label div",
    SCOPE + " .plan-options-grid strong", SCOPE + " .plan-options-grid p",
    SCOPE + " .approval-edit-textarea", SCOPE + " .approval-edit-textarea:focus-visible",
    SCOPE + " .plan-preview-note",
}
MEDIA = {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}

def _read(path: str) -> str:
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}") from error

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _css_rules(style: str) -> list[tuple[str | None, str, str]]:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    rules: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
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
                raise ValueError("CSS 花括号不匹配")
            closing -= 1
            selector = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            body = cleaned[opening + 1:closing]
            if selector.startswith("@"):
                if media is not None or selector not in MEDIA:
                    raise ValueError("不允许的 PlanCard at-rule：" + selector)
                walk(opening + 1, closing, selector)
            else:
                if media is None and selector not in ALLOWED:
                    raise ValueError("未允许的 PlanCard selector：" + selector)
                if media == "@media (max-width: 640px)" and selector not in {SCOPE, SCOPE + " .plan-head", SCOPE + " .plan-status-badge"}:
                    raise ValueError("窄窗 selector 越界：" + selector)
                if media == "@media (prefers-reduced-motion: reduce)" and selector not in {SCOPE + " .plan-disclosure", SCOPE + " .plan-option-label"}:
                    raise ValueError("reduced-motion selector 越界：" + selector)
                if "," in selector or "*" in selector or "::" in selector:
                    raise ValueError("PlanCard CSS selector 不得使用分组、通配或伪元素")
                if "{" in body or "}" in body:
                    raise ValueError("CSS 规则体包含嵌套区块")
                rules.append((media, selector, body))
            cursor = closing + 1
    walk(0, len(cleaned), None)
    return rules

def _style_contract(style: str) -> int:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    checks = (
        ("CPUI tokens", all(token in style for token in ("--cpui-border", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-focus-ring-color"))),
        ("no legacy vars", not re.search(r"--(?:btn|text|border|panel|bg|accent|transition)-", cleaned)),
        ("no hardcoded colors", not re.search(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned)),
        ("no dangerous CSS", not re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b|(?:^|[;{}])\s*(?:position|z-index|content|visibility)\s*:", cleaned, re.I | re.M)),
        ("no zero motion", not re.search(r"(?:transition|animation)(?:-[a-z-]+)?\s*:[^;{}]*\b0+(?:\.0+)?(?:s|ms)\b|animation\s*:[^;{}]*\bnone\b", cleaned, re.I)),
    )
    count = sum(_expect(ok, label) for label, ok in checks)
    rules = _css_rules(style)
    base_motion = {selector for media, selector, body in rules if media is None and re.search(r"(?:^|;)\s*transition(?:-[a-z-]+)?\s*:", body)}
    reduced_motion = {selector for media, selector, body in rules if media == "@media (prefers-reduced-motion: reduce)" and re.search(r"transition-duration\s*:", body)}
    count += _expect(base_motion <= reduced_motion, "基础 transition 缺少 reduced-motion 覆盖")
    count += _expect(all("transition-duration: 0.01ms" in body for media, _, body in rules if media == "@media (prefers-reduced-motion: reduce)"), "reduced-motion 必须使用 0.01ms")
    return count + len(rules)

def _component_contract(component: str) -> int:
    fragments = (
        'import "../styles/plan-card.css";', '<div className="plan-card plan-card-surface">',
        'item.plan.status === "approved" ? "已批准"', '<summary className="plan-disclosure">查看执行计划</summary>',
        "planDrafts[item.id] ?? item.plan.content", 'type="radio"', "selectedOption",
        "保存示例计划", "仅修改示例计划，不执行招聘操作。", "<RichMarkdown content={item.plan.content} />",
    )
    count = sum(_expect(fragment in component, f"ConversationArea 缺少 {fragment}") for fragment in fragments)
    count += _expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|window\.boss|fetch\(|ipcRenderer", component), "组件引入危险 runtime")
    return count

def _legacy_contract(app_css: str, replica: str) -> int:
    count = 0
    count += _expect(not re.search(r"(?m)^\s*\.plan-(?:card|head|title|status-badge|options-grid|option-label|disclosure|preview-note)\b", app_css), "app.css 残留 PlanCard 专属规则")
    count += _expect(not re.search(r"(?m)^\s*\.plan-", replica), "replica.css 残留 PlanCard 专属规则")
    return count

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        app_css = _read(APP_CSS)
        replica = _read(REPLICA)
        docs = _read(DOCS)
        manifest = _read(MANIFEST)
        component_count = _component_contract(component)
        style_count = _style_contract(style)
        legacy_count = _legacy_contract(app_css, replica)
        structures = component_count + style_count + legacy_count
        behaviors = 0
        for label, condition in (
            ("manifest 接线", f"{SCRIPT}" in manifest),
            ("技术文档接线", f"{SCRIPT}" in docs),
            ("行为原样保留", all(value in component for value in ("planEditing[item.id]", "setPlanEditing", "setMessages"))),
        ):
            behaviors += _expect(condition, label)
        require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"PlanCard visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"PlanCard visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

