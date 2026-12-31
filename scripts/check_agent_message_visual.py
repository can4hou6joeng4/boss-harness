#!/usr/bin/env python3
"""核对助手消息行的 CPUI outline surface 与既有子表面契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from legacy_cascade import legacy_declarations, selector_mentions_class  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
TOOLBAR = ROOT / "apps/desktop/src/renderer/src/components/MessageActionToolbar.tsx"
THINKING_BLOCK = ROOT / "apps/desktop/src/renderer/src/components/ThinkingBlock.tsx"
CONTEXT_BADGE = ROOT / "apps/desktop/src/renderer/src/components/ContextEditBadge.tsx"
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
LEGACY_TOKENS = ("is-find-current", "is-focus-target")
LEGACY_PROPERTY_ROOTS = ("outline", "border", "border-radius")
CONTEXT_BADGE_TAG = '<span className={`context-edit-badge ${variant}`}>{label}</span>'
CONTEXT_BADGE_EDIT = '<ContextEditBadge variant={item.contextEdit.excluded ? "excluded" : "replaced"} label={item.contextEdit.excluded ? "后续模型上下文已排除；原始记录保留" : "后续模型上下文已替换；原始记录保留"} />'
RUNTIME_PATTERNS = (
    re.compile(r"fetch\s*\(|window\.boss|ipcRenderer|localStorage|sessionStorage|postMessage\s*\(|WebSocket\s*\(", re.I),
    re.compile(r"setTimeout\s*\(|setInterval\s*\(|queueMicrotask\s*\(|requestIdleCallback\s*\(", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|createElement\s*\(|querySelector(?:All)?\s*\(", re.I),
    re.compile(r"\beval\s*\(|\bFunction\s*\(|\bimport\s*\(", re.I),
)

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


def runtime_errors(source: str) -> list[str]:
    return [pattern.pattern for pattern in RUNTIME_PATTERNS if pattern.search(source)]


def context_badge_errors(source: str) -> list[str]:
    errors: list[str] = []
    props = re.search(r"export interface ContextEditBadgeProps\s*\{(.*?)\}", source, re.S)
    fields = ("label: string;", 'variant: "excluded" | "replaced";')
    if not props or not all(field in props.group(1) for field in fields):
        errors.append("上下文编辑徽标 props 契约缺失")
    if source.count(CONTEXT_BADGE_TAG) != 1:
        errors.append("上下文编辑徽标根节点契约缺失或重复")
    if re.search(r"\b(?:MessageItem|contextEdit|harnessNotice|item)\b", source):
        errors.append("上下文编辑徽标不得接收业务对象或状态")
    if re.search(r"\b(?:useState|useReducer|useEffect|useRef|useMemo|useCallback|useLayoutEffect)(?:\s*<[^>]*>)?\s*\(", source):
        errors.append("上下文编辑徽标不得使用状态 hooks")
    if runtime_errors(source):
        errors.append("上下文编辑徽标新增危险 runtime")
    return errors


def legacy_errors(css: str) -> list[str]:
    matches = legacy_declarations(
        css,
        lambda selector: any(selector_mentions_class(selector, token) for token in LEGACY_TOKENS),
        LEGACY_PROPERTY_ROOTS,
    )
    return [
        f"旧助手消息行 outline 声明回流：{rule.selector}: {', '.join(properties)}"
        for rule, properties in matches
    ]

def main() -> int:
    component, diff_card, question_card, thinking_block, context_badge = read(COMPONENT), read(DIFF_CARD), read(QUESTION_CARD), read(THINKING_BLOCK), read(CONTEXT_BADGE)
    toolbar = read(TOOLBAR)
    message_source = component + "\n" + toolbar + "\n" + thinking_block + "\n" + context_badge
    style, app_style, replica_style, settings_style = read(STYLE), read(APP_STYLE), read(REPLICA_STYLE), read(SETTINGS_STYLE)
    docs = read(DOCS)
    structural = 0
    structural += expect(component.count('import "../styles/agent-message.css";') == 1, "样式导入必须唯一")
    structural += expect(component.count("msg-row-agent agent-message-surface") == 1, "助手消息 surface marker 必须唯一")
    structural += expect(component.count("<ThinkingBlock") == 1, "ThinkingBlock 挂载必须唯一")
    structural += expect(thinking_block.count("thinking-block thinking-block-surface") == 1, "ThinkingBlock 子 surface 必须唯一")
    structural += expect('import { ContextEditBadge } from "../components/ContextEditBadge";' in component, "上下文编辑徽标组件导入缺失")
    structural += expect(component.count("<ContextEditBadge") == 3, "上下文编辑徽标挂载必须唯一且覆盖三处")
    structural += expect("context-edit-badge" not in component, "旧上下文编辑徽标 JSX 应从父层移除")
    structural += expect(context_badge.count("export interface ContextEditBadgeProps") == 1, "上下文编辑徽标 props 接口必须唯一")
    structural += expect(context_badge.count(CONTEXT_BADGE_TAG) == 1, "上下文编辑徽标根节点契约必须唯一")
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
        "context-edit-badge", "<ContextEditBadge",
        "approval-card-surface", "msg-toolbar-surface", "<QuestionCard", "<DiffCard",
    )
    for fragment in row_contracts:
        behaviors += expect(fragment in message_source, f"消息行契约缺失：{fragment}")
    behaviors += expect("const MessageRow = React.memo(function MessageRow(" in component and "<MessageRow" in component, "单条消息必须由 React.memo 行组件渲染")
    behaviors += expect('className={"msg-row-agent agent-message-surface" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")}' in component, "根节点状态拼接契约缺失")
    behaviors += expect('import { ThinkingBlock } from "../components/ThinkingBlock";' in component, "ThinkingBlock 导入缺失")
    behaviors += expect('onToggle={open => rememberBlock(item.id, "thinking", open)}' in component, "ThinkingBlock 展开记忆接线缺失")
    behaviors += expect(component.count(CONTEXT_BADGE_EDIT) == 2, "上下文编辑徽标父层门禁与文案派生缺失")
    behaviors += expect(
        '{item.status === "failed" && !item.contextEdit && (' in component
        and '<ContextEditBadge\n                    variant="excluded"\n                    label={item.harnessNotice' in component
        and '? "失败或阻断提示，不会进入后续模型上下文"' in component
        and ': "未完成的模型输出，不会进入后续模型上下文"}' in component,
        "失败或阻断提示徽标门禁、变体或文案缺失",
    )
    behaviors += expect(not context_badge_errors(context_badge), "上下文编辑徽标纯展示边界失败")
    context_badge_mutations = (
        (context_badge.replace("label: string;", "label?: string;", 1), "props label", "props 契约"),
        (context_badge.replace('variant: "excluded" | "replaced";', "variant: string;", 1), "props variant", "props 契约"),
        (context_badge.replace(CONTEXT_BADGE_TAG, '<div className={`context-edit-badge ${variant}`}>{label}</div>', 1), "根节点", "根节点契约"),
        (context_badge.replace(">{label}</span>", ">{variant}</span>", 1), "文本节点", "根节点契约"),
        (context_badge.replace("label: string;", "label: string;\n  item: unknown;", 1), "业务字段", "业务对象"),
        (context_badge + "\nconst value = useState(false);", "hooks", "状态 hooks"),
        (context_badge + "\nfetch(\"x\");", "network", "危险 runtime"),
        (context_badge + "\nconst html = { dangerouslySetInnerHTML: { __html: label } };", "dangerous DOM", "危险 runtime"),
    )
    for mutation, label, expected_error in context_badge_mutations:
        errors = context_badge_errors(mutation)
        behaviors += expect(any(expected_error in error for error in errors), f"上下文编辑徽标 mutation 未拒绝：{label}，得到 {errors}")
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
        (app_style + "\n.msg-row-agent.is-find-current { outline: 2px solid var(--accent-cyan); }", "find outline", True),
        (replica_style + "\n.msg-row-agent.is-focus-target { border-radius: 8px; }", "focus radius", True),
        (replica_style + "\n.msg-row-agent.is-find-current { border: 1px solid var(--accent-cyan); }", "outline border shorthand", True),
        (replica_style + "\n.msg-row-agent.is-find-current, .foo { outline-offset: 4px; }", "混合旧 selector", True),
        (app_style + "\n.thread-workspace .msg-row-agent.is-find-current { outline-color: var(--accent-cyan); }", "祖先 selector 与 outline 长属性", True),
        (replica_style + "\n.msg-row-agent.is-find-current.is-extra { border-color: var(--accent-cyan); }", "复合连写 class 与 border 长属性", True),
        (app_style + "\n.msg-row-agent:is(.is-find-current) { outline: 2px solid var(--accent-cyan); }", ":is 函数 selector", True),
        (app_style + "\n:where(.msg-row-agent.is-focus-target) { outline: 0; }", ":where 函数 selector", True),
        (replica_style + "\n.thread-workspace:has(.is-focus-target) { border: 1px solid var(--accent-cyan); }", ":has 祖先 selector", True),
        (replica_style + '\n[class~="is-find-current"] { outline: 2px solid var(--accent-cyan); }', "属性 selector 带引号 ~=", True),
        (app_style + "\n[class~=is-focus-target] { border-radius: 8px; }", "属性 selector 无引号 ~=", True),
        (app_style + '\n[class^="is-find"] { outline: 2px solid var(--accent-cyan); }', "属性 selector ^= 前缀", True),
        (replica_style + '\n[class*="is-focus-target"] { border-color: var(--accent-cyan); }', "属性 selector *= 子串", True),
        (app_style + "\n.msg-row-agent.is-find-current::after { border: 1px solid var(--accent-cyan); }", "伪元素 selector", True),
        (replica_style + "\n@media (min-width: 1px) { .msg-row-agent.is-find-current { outline: 2px solid var(--accent-cyan); } }", "单行媒体查询嵌套", True),
        (app_style + "\n.msg-row-agent.is-find-curren\\74 { outline: 2px solid var(--accent-cyan); }", "转义 class", True),
        (replica_style + "\n.msg-row-agent.is-focus-target { outline-color: var(--accent-cyan); }", "outline-color 长属性", True),
        (replica_style + "\n.msg-row-agent.is-find-current { border-color: var(--accent-cyan); }", "border-color 长属性", True),
        (replica_style + "\n.msg-row-agent.is-focus-target-extra { outline: 0; }", "相似旧 class", False),
        (app_style + "\n.msg-row-agent.is-find-current-extra { border: 1px solid var(--accent-cyan); }", "相似 find class", False),
        (app_style + "\n.msg-row-agent:hover .msg-action-toolbar { outline: 1px solid var(--accent-cyan); }", "不含状态 class 的工具栏规则", False),
        (replica_style + '\n[class~="is-find-current-extra"] { outline: 0; }', "属性 selector 相似 class", False),
    )
    for mutated, label, should_reject in legacy_mutations:
        if should_reject:
            behaviors += expect(bool(legacy_errors(mutated)), f"旧级联变异未拒绝：{label}")
        else:
            behaviors += expect(not legacy_errors(mutated), f"旧级联边界误报：{label}")
    print(f"Agent message visual: {structural} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"Agent message visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
