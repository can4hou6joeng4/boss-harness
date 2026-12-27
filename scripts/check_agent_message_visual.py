#!/usr/bin/env python3
"""核对助手消息行的 CPUI outline surface 与既有子表面契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
DIFF_CARD = ROOT / "apps/desktop/src/renderer/src/shell/DiffCard.tsx"
QUESTION_CARD = ROOT / "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/agent-message.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
SETTINGS_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".agent-message-surface"
ALLOWED = {
    f"{SCOPE}.is-find-current",
    f"{SCOPE}.is-focus-target",
}
FORBIDDEN_STYLE = (
    re.compile(r"!\s*important\b|\burl\s*\(", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I),
    re.compile(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0+(?:\.0+)?\s*(?:s|ms)\b", re.I),
    re.compile(r"\b(?:red|blue|green|black|white|yellow|orange|purple|gray|grey)\b", re.I),
)
LEGACY_SELECTORS = frozenset((
    ".msg-row-agent.is-find-current",
    ".msg-row-agent.is-focus-target",
))
LEGACY_PROPERTIES = frozenset(("outline", "outline-color", "outline-offset", "border", "border-radius"))

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def css_rules(style: str) -> list[tuple[str, str]]:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    return [(match.group(1).strip(), match.group(2)) for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", cleaned)]

def selector_errors(style: str) -> list[str]:
    errors: list[str] = []
    for prelude, _ in css_rules(style):
        if prelude.startswith("@"):
            continue
        for selector in (part.strip() for part in prelude.split(",")):
            if selector and selector not in ALLOWED:
                errors.append(selector)
    return errors

def legacy_errors(css: str) -> list[str]:
    errors: list[str] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        selectors = [selector.strip() for selector in match.group(1).split(",") if selector.strip()]
        if not any(selector in LEGACY_SELECTORS for selector in selectors):
            continue
        declarations = {
            declaration.split(":", 1)[0].strip().lower()
            for declaration in match.group(2).split(";")
            if ":" in declaration
        }
        forbidden = declarations & LEGACY_PROPERTIES
        if forbidden:
            errors.append(f"旧助手消息行 outline 声明回流：{', '.join(selectors)}: {', '.join(sorted(forbidden))}")
    return errors

def main() -> int:
    component, diff_card, question_card = read(COMPONENT), read(DIFF_CARD), read(QUESTION_CARD)
    style, app_style, replica_style, settings_style = read(STYLE), read(APP_STYLE), read(REPLICA_STYLE), read(SETTINGS_STYLE)
    docs = read(DOCS)
    structural = 0
    structural += expect(component.count('import "../styles/agent-message.css";') == 1, "样式导入必须唯一")
    structural += expect(component.count("msg-row-agent agent-message-surface") == 1, "助手消息 surface marker 必须唯一")
    structural += expect(all(selector in style for selector in ALLOWED), "查找/焦点 selector 不完整")
    structural += expect(all(token in style for token in ("--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--radius-lg")), "CPUI focus token 不完整")
    structural += expect(not selector_errors(style), "助手消息 CSS 含越界 selector")
    structural += expect(not any(pattern.search(style) for pattern in FORBIDDEN_STYLE), "助手消息 CSS 含危险样式")
    structural += expect(not legacy_errors(app_style + "\n" + replica_style), "app.css/replica.css 不得保留旧 outline 主题")
    structural += expect(".msg-row-agent { display: flex;" in app_style or ".msg-row-agent {\n  display: flex;" in app_style, "必须保留助手消息布局基础")
    structural += expect(".msg-row-agent { gap: 13px;" in replica_style, "必须保留消息间距与文本基础")
    structural += expect('html[data-density="compact"] .msg-row-agent' in settings_style and "margin-bottom: 0" in settings_style, "必须保留紧凑密度行为")
    behaviors = 0
    row_contracts = (
        'id={"message-" + item.id}',
        'findMatch ? " is-find-match"',
        'currentFindId === item.id ? " is-find-current"',
        'focusFlash === item.id ? " is-focus-target"',
        "thinking-block-surface", "plan-card-surface", "tool-block-surface",
        "approval-card-surface", "msg-toolbar-surface", "<QuestionCard", "<DiffCard",
    )
    for fragment in row_contracts:
        behaviors += expect(fragment in component, f"消息行契约缺失：{fragment}")
    behaviors += expect('className={"msg-row-agent agent-message-surface" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")}' in component, "根节点状态拼接契约缺失")
    behaviors += expect("question-card-surface" in question_card, "QuestionCard 子 surface 缺失")
    behaviors += expect("codex-diff-card-surface" in diff_card, "DiffCard 子 surface 缺失")
    behaviors += expect(".msg-row-agent:hover .msg-action-toolbar" in app_style, "工具栏 hover 行为必须保留")
    mutations = (
        (style + f"\n{SCOPE}, body {{ outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color); }}", "逗号外部 selector"),
        (style + f"\n{SCOPE}-extra.is-find-current {{ outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color); }}", "相似 class"),
        (style + f"\n.thread-workspace {SCOPE}.is-find-current {{ outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color); }}", "祖先 selector"),
        (style + f"\n{SCOPE}.is-find-current, .foo {{ outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color); }}", "混合 selector"),
        (style + f"\n.thread-workspace .agent-message-surface.is-find-current {{ outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color); }}", "祖先 selector"),
        (style + f"\n{SCOPE}.is-find-current {{ outline: 1px solid red; }}", "硬编码 outline 颜色"),
    )
    for mutated, label in mutations:
        behaviors += expect(bool(selector_errors(mutated) or any(pattern.search(mutated) for pattern in FORBIDDEN_STYLE)), f"mutation 未拒绝：{label}")
    legacy_mutations = (
        (app_style + "\n.msg-row-agent.is-find-current { outline: 2px solid var(--accent-cyan); }", "find outline"),
        (replica_style + "\n.msg-row-agent.is-focus-target { border-radius: 8px; }", "focus radius"),
        (replica_style + "\n.msg-row-agent.is-find-current { border: 1px solid var(--accent-cyan); }", "outline border shorthand"),
        (replica_style + "\n.msg-row-agent.is-find-current, .foo { outline-offset: 4px; }", "混合旧 selector"),
        (replica_style + "\n.msg-row-agent.is-focus-target-extra { outline: 0; }", "相似旧 class"),
    )
    for mutated, label in legacy_mutations:
        if label == "相似旧 class":
            behaviors += expect(not legacy_errors(mutated), f"旧级联边界误报：{label}")
        else:
            behaviors += expect(bool(legacy_errors(mutated)), f"旧级联变异未拒绝：{label}")
    print(f"Agent message visual: {structural} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Agent message visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
