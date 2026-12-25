#!/usr/bin/env python3
"""核对搜索弹窗 CPUI 纯视觉重构的边界。

SearchDialog 继续拥有搜索请求、最近搜索存储、归档能力门禁、键盘导航、
焦点恢复和所有搜索文案；本次只新增一次独立样式导入与作用域 CSS。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/search-dialog.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
GUIDE = "docs/DESKTOP_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"

COMPONENT_FRAGMENTS = (
    'import "../styles/search-dialog.css";',
    'return <ModalSurface title="搜索聊天" onClose={onClose} className="search-dialog">',
    '<div className="search-field">',
    '<div className="search-results" ref={resultsRef}>',
    '<div className="search-recent" role="group" aria-label="最近搜索" ref={recentRef}>',
    '<p className="search-message-heading" role="presentation">',
    '<div id={listId} role="listbox" aria-label="聊天与消息搜索结果">',
    '<div className="search-footer">',
    'aria-label="搜索聊天和项目"',
    'aria-activedescendant={options.length ? `${listId}-${selected}` : undefined}',
    'onClick: () => openOption(option),',
    'window.setTimeout(() => {',
    'window.clearTimeout(timer)',
    'searchThreadMessages(needle, MESSAGE_SEARCH_LIMIT, includeArchivedScope)',
    'rememberRecentSearch(query)',
    'clearRecentSearches(); setRecent([])',
    'onChange={event => updateIncludeArchived(event.target.checked)}',
    'aria-describedby={archivedHint ? `${statusId} ${hintId}` : archivedEmpty ? `${statusId} ${emptyId}` : statusId}',
)

HOOK_COUNTS = {
    "useState": 9,
    "useRef": 5,
    "useEffect": 2,
    "useLayoutEffect": 3,
    "useId": 5,
}

SEMANTIC_FRAGMENTS = (
    'role="combobox"',
    'role="status"',
    'role="listbox"',
    'role: "option" as const',
    'aria-selected',
    'aria-controls={listId}',
    'onKeyDown={event => {',
    'event.key === "ArrowDown"',
    'event.key === "ArrowUp"',
    'event.key === "Enter"',
    'event.nativeEvent.isComposing',
)

CSS_FRAGMENTS = (
    '.surface-dialog.search-dialog {',
    'width: min(680px, calc(100vw - 32px));',
    'overflow: hidden;',
    '.search-dialog > .surface-heading {',
    'font-family: var(--font-display);',
    '.search-dialog > .surface-heading .titlebar-btn:focus-visible,',
    '.search-dialog button:focus-visible {',
    'outline: 2px solid var(--accent-cyan);',
    '.search-dialog .search-field {',
    '.search-dialog .search-field:focus-within {',
    'box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent-cyan) 20%, transparent)',
    '.search-dialog .search-results {',
    'overscroll-behavior: contain;',
    '.search-dialog .search-result {',
    '.search-dialog .search-result:hover,',
    '.search-dialog .search-result.highlighted {',
    '.search-dialog .search-result:focus-visible {',
    '.search-dialog .search-recent {',
    '.search-dialog .search-recent-item {',
    '.search-dialog .search-recent-undo {',
    '.search-dialog .search-message-heading {',
    '.search-dialog .search-archived-hint {',
    '.search-dialog .search-truncated,',
    '.search-dialog .search-branch-badge {',
    '.search-dialog .search-match {',
    'background: var(--highlight-search-match-bg);',
    '.search-dialog .search-empty {',
    '.search-dialog .search-footer {',
    '.search-dialog .search-archived-toggle {',
    '@media (max-width: 699px) {',
    'width: calc(100vw - 20px);',
    '@media (prefers-reduced-motion: reduce) {',
    'transition: none;',
)

REPLICA_FRAGMENTS = (
    '.search-dialog { width: 620px; }',
    '.search-field { display: flex;',
    '.search-results { padding: 4px 10px 10px;',
    '.search-result { display: flex;',
    '.search-footer { padding: 12px 20px;',
)

ALLOWED_SCOPE_PREFIXES = (
    '.surface-dialog.search-dialog',
    '.search-dialog',
)

FORBIDDEN_STYLE_PATTERNS = (
    (re.compile(r'@import\b'), '@import'),
    (re.compile(r'!important\b'), '!important'),
    (re.compile(r'url\s*\('), '外部资源'),
    (re.compile(r'#[0-9a-fA-F]{3,8}\b'), '硬编码颜色'),
    (re.compile(r'(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\('), 'rgb/hsl 字面量'),
    (re.compile(r'content\s*:\s*(?!["\']{2})'), '伪元素文案'),
    (re.compile(r'\bdisplay\s*:\s*none\b'), '隐藏必要搜索状态'),
    (re.compile(r'\bvisibility\s*:\s*hidden\b'), '隐藏必要搜索状态'),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragments(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label} 缺少：{fragment}" for fragment in fragments if fragment not in text]


def _rules(styles: str) -> list[tuple[str, str]]:
    text = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    return [(" ".join(m.group(1).split()), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text)]


def _style_problems(styles: str, replica: str) -> list[str]:
    found = _fragments(styles, CSS_FRAGMENTS, STYLES)
    for pattern, label in FORBIDDEN_STYLE_PATTERNS:
        if pattern.search(styles):
            found.append(f"{STYLES} 不得包含 {label}")
    for selector, _body in _rules(styles):
        if selector.startswith("@"):
            continue
        for item in selector.split(","):
            candidate = " ".join(item.split())
            if candidate and not any(candidate == prefix or candidate.startswith(prefix + " " ) or candidate.startswith(prefix + ":") for prefix in ALLOWED_SCOPE_PREFIXES):
                found.append(f"选择器未限定在搜索弹窗作用域：{candidate}")
    if "search-dialog.css" in replica:
        found.append(f"{REPLICA} 不得导入 search-dialog.css")
    found.extend(_fragments(replica, REPLICA_FRAGMENTS, REPLICA))
    return found


def _component_problems(component: str) -> list[str]:
    found = _fragments(component, COMPONENT_FRAGMENTS, COMPONENT)
    found.extend(_fragments(component, SEMANTIC_FRAGMENTS, COMPONENT))
    if component.count('import "../styles/search-dialog.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次 search-dialog.css")
    for token, expected in HOOK_COUNTS.items():
        actual = component.count(token)
        if actual != expected:
            found.append(f"{COMPONENT} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    return found


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"搜索弹窗守卫变化 {label} 未检出")
    return 1


def _expect_clean(problems: list[str], label: str) -> int:
    if problems:
        details = "；".join(problems)
        raise ValueError(f"搜索弹窗守卫变化 {label}：{details}")
    return 1


def _structure() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    problems = _component_problems(component) + _style_problems(styles, replica)
    if problems:
        raise ValueError("搜索弹窗纯视觉边界不一致：" + "；".join(problems))
    return len(COMPONENT_FRAGMENTS) + len(SEMANTIC_FRAGMENTS) + len(HOOK_COUNTS) + len(CSS_FRAGMENTS) + len(REPLICA_FRAGMENTS) + 1


def _behaviors() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    checked = 0
    checked += _expect_clean(_component_problems(component), "干净组件")
    checked += _expect_clean(_style_problems(styles, replica), "干净样式")
    checked += _expect_detected(_component_problems(component.replace('import "../styles/search-dialog.css";\n', "")), "缺少样式导入")
    checked += _expect_detected(_component_problems(component.replace('aria-label="搜索聊天和项目"', 'aria-label="搜索"')), "改动搜索输入 ARIA")
    checked += _expect_detected(_component_problems(component.replace('event.key === "ArrowDown"', 'event.key === "Down"')), "改动方向键行为")
    checked += _expect_detected(_style_problems(styles + "\n.search-result { color: red; }\n", replica), "新增未限定选择器")
    checked += _expect_detected(_style_problems(styles.replace('background: var(--highlight-search-match-bg);', 'background: #ffff00;'), replica), "硬编码搜索高亮颜色")
    checked += _expect_detected(_style_problems(styles.replace('@media (max-width: 699px) {', '@media (max-width: 699px) {\n  .search-result { display: none; }\n'), replica), "隐藏搜索结果")
    checked += _expect_detected(_style_problems(styles + "\n.search-dialog .search-result { content: 'x'; }\n", replica), "伪元素文案")
    checked += _expect_detected(_style_problems(styles + "\n.search-dialog .search-result { transition: all 1s !important; }\n", replica), "important 或硬编码过渡")
    checked += _expect_detected(_style_problems(styles, replica + "\n.search-dialog.css\n"), "修改旧样式表边界")
    return checked


def _documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    require_documented_counts(docs, DOCS, "check_search_dialog_visual.py", structure, behavior)
    if "check_search_dialog_visual.py" not in docs or "#check_search_dialog_visualpy" not in docs:
        raise ValueError(f"{DOCS} 缺少搜索弹窗视觉守卫说明或索引")
    if "搜索弹窗" not in _read(GUIDE) or "CPUI 0.4.3" not in _read(GUIDE):
        raise ValueError(f"{GUIDE} 缺少搜索弹窗 CPUI 视觉说明")
    if "Verify search dialog visual  scripts/check_search_dialog_visual.py" not in _read(MANIFEST):
        raise ValueError(f"{MANIFEST} 缺少搜索弹窗视觉守卫")


def main() -> int:
    try:
        structure = _structure()
        behavior = _behaviors()
        _documentation(structure, behavior)
    except (OSError, ValueError) as error:
        print(f"搜索弹窗视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"搜索弹窗视觉边界一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
