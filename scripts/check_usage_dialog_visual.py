#!/usr/bin/env python3
"""核对会话用量弹窗的 CPUI 纯视觉边界。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/UsageDialog.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/usage-dialog.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
GUIDE = "docs/DESKTOP_GUIDE.md"
MANIFEST = "scripts/check_manifest.txt"

COMPONENT_FRAGMENTS = (
    'import "../styles/usage-dialog.css";',
    '<ModalSurface title="会话用量" onClose={onClose} className="context-panel usage-dialog">',
    'const clipboard = useClipboardCopy();',
    'buildUsageCsv(data, { turnLabel: turnLabelById, inputOf })',
    'clipboard.copy(buildUsageCsv(data, { turnLabel: turnLabelById, inputOf }), "usage-csv")',
    'data-usage-refresh',
    'shouldFocusUsageRefresh',
    'const next = usageViewStep(state.view, event.key);',
    'event.repeat',
    'if (event.repeat) return;',
    'role="radiogroup"',
    'role="radio"',
    'aria-checked={state.view === view}',
    'data-usage-owner={target.threadId}',
    'data-usage-copy',
)
HOOK_FRAGMENTS = (
    'const refreshFocus = useRef<"wait" | "loading" | null>(null);',
    'const bodyRef = useRef<HTMLDivElement>(null);',
    'useLayoutEffect(() => {',
    'USAGE_VIEWS.map(view =>',
    'onViewChange(next)',
)
CSS_FRAGMENTS = (
    '.surface-dialog.context-panel.usage-dialog {',
    'width: min(760px, calc(100vw - 32px));',
    '.usage-dialog > .surface-heading {',
    '.usage-dialog .context-panel-body {',
    '.usage-dialog .context-panel-owner {',
    '.usage-dialog .usage-toolbar {',
    'position: sticky;',
    '.usage-dialog .usage-view .secondary-button.active {',
    '.usage-dialog .usage-table-wrap {',
    'overflow: auto;',
    '.usage-dialog .usage-table th {',
    '.usage-dialog .context-panel-warning {',
    '@media (max-width: 699px) {',
    '@media (prefers-reduced-motion: reduce) {',
    'transition: none;',
)
REPLICA_FRAGMENTS = (
    '.usage-toolbar { margin-top: 4px; }',
    '.usage-view { display: flex; gap: 6px; }',
    '.usage-actions { display: flex; align-items: center; gap: 6px; }',
    '.usage-facts { grid-template-columns: 88px minmax(0, 1fr); }',
    '.usage-table-wrap { overflow-x: auto; border: 1px solid var(--border-color); border-radius: 8px; }',
)
SCOPES = (".surface-dialog.context-panel.usage-dialog", ".usage-dialog")
FORBIDDEN = (
    (re.compile(r"@import\b"), "@import"),
    (re.compile(r"!important\b"), "!important"),
    (re.compile(r"url\s*\("), "外部资源"),
    (re.compile(r"#[0-9a-fA-F]{3,8}\b"), "硬编码颜色"),
    (re.compile(r"(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\("), "rgb/hsl 字面量"),
    (re.compile(r"content\s*:\s*(?![\"']{2})"), "伪元素文案"),
    (re.compile(r"\bdisplay\s*:\s*none\b"), "隐藏用量状态"),
    (re.compile(r"\bvisibility\s*:\s*hidden\b"), "隐藏用量状态"),
)

def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")

def missing(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label} 缺少：{fragment}" for fragment in fragments if fragment not in text]

def rules(styles: str) -> list[str]:
    clean = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    return [" ".join(match.group(1).split()) for match in re.finditer(r"([^{}]+)\{[^{}]*\}", clean)]

def style_problems(styles: str, replica: str) -> list[str]:
    found = missing(styles, CSS_FRAGMENTS, STYLES)
    for pattern, label in FORBIDDEN:
        if pattern.search(styles):
            found.append(f"{STYLES} 不得包含 {label}")
    for selector in rules(styles):
        if selector.startswith("@"):
            continue
        for item in selector.split(","):
            candidate = " ".join(item.split())
            if candidate and not any(candidate == scope or candidate.startswith(scope + " " ) or candidate.startswith(scope + ":") for scope in SCOPES):
                found.append(f"选择器未限定在用量弹窗作用域：{candidate}")
    if "usage-dialog.css" in replica:
        found.append(f"{REPLICA} 不得导入 usage-dialog.css")
    found.extend(missing(replica, REPLICA_FRAGMENTS, REPLICA))
    return found

def component_problems(component: str) -> list[str]:
    found = missing(component, COMPONENT_FRAGMENTS + HOOK_FRAGMENTS, COMPONENT)
    if component.count('import "../styles/usage-dialog.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次 usage-dialog.css")
    return found

def expect_clean(problems: list[str], label: str) -> int:
    if problems:
        details = "；".join(problems)
        raise ValueError(f"用量弹窗守卫变化 {label}：{details}")
    return 1

def expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"用量弹窗守卫变化 {label} 未检出")
    return 1

def structure() -> int:
    component, styles, replica = read(COMPONENT), read(STYLES), read(REPLICA)
    problems = component_problems(component) + style_problems(styles, replica)
    if problems:
        raise ValueError("用量弹窗纯视觉边界不一致：" + "；".join(problems))
    return len(COMPONENT_FRAGMENTS) + len(HOOK_FRAGMENTS) + len(CSS_FRAGMENTS) + len(REPLICA_FRAGMENTS) + 1

def behaviors() -> int:
    component, styles, replica = read(COMPONENT), read(STYLES), read(REPLICA)
    checked = expect_clean(component_problems(component), "干净组件")
    checked += expect_clean(style_problems(styles, replica), "干净样式")
    checked += expect_detected(component_problems(component.replace('import "../styles/usage-dialog.css";\n', "")), "缺少样式导入")
    checked += expect_detected(component_problems(component.replace('data-usage-refresh', 'data-refresh')), "改动刷新焦点标记")
    checked += expect_detected(component_problems(component.replace('const next = usageViewStep(state.view, event.key);', 'const next = null;')), "改动视图键盘行为")
    checked += expect_detected(component_problems(component.replace('event.repeat', 'event.repeated')), "移除重复键保护")
    checked += expect_detected(style_problems(styles + "\n.usage-table { color: red; }\n", replica), "新增未限定选择器")
    checked += expect_detected(style_problems(styles.replace('background: var(--panel-bg);', 'background: #ffff00;'), replica), "硬编码用量颜色")
    checked += expect_detected(style_problems(styles + "\n.usage-dialog .usage-table { content: 'x'; }\n", replica), "伪元素文案")
    checked += expect_detected(style_problems(styles + "\n.usage-dialog .usage-table { transition: all 1s !important; }\n", replica), "important")
    checked += expect_detected(style_problems(styles, replica + "\n.usage-dialog.css\n"), "修改旧样式表边界")
    return checked

def documentation(structure_count: int, behavior_count: int) -> None:
    docs = read(DOCS)
    require_documented_counts(docs, DOCS, "check_usage_dialog_visual.py", structure_count, behavior_count)
    if "#check_usage_dialog_visualpy" not in docs or "UsageDialog" not in docs:
        raise ValueError(f"{DOCS} 缺少用量弹窗视觉说明或索引")
    if "会话用量弹窗" not in read(GUIDE) or "CPUI 0.4.3" not in read(GUIDE):
        raise ValueError(f"{GUIDE} 缺少会话用量弹窗 CPUI 视觉说明")
    if "Verify usage dialog visual  scripts/check_usage_dialog_visual.py" not in read(MANIFEST):
        raise ValueError(f"{MANIFEST} 缺少会话用量弹窗视觉守卫")

def main() -> int:
    try:
        structure_count = structure()
        behavior_count = behaviors()
        documentation(structure_count, behavior_count)
    except (OSError, ValueError) as error:
        print(f"会话用量弹窗视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"会话用量弹窗视觉边界一致：{structure_count} 项结构、{behavior_count} 项行为")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
