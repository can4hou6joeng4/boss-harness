#!/usr/bin/env python3
"""核对通知弹窗的 CPUI 纯视觉重构边界。

NotificationsDialog 继续拥有读取、轮询、重试、键盘导航、焦点恢复、ARIA 与回调；
本切片只增加一次作用域样式导入和通知弹窗 className。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/NotificationsDialog.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/notifications-dialog.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
GUIDE = "docs/DESKTOP_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"

COMPONENT_FRAGMENTS = (
    'import "../styles/notifications-dialog.css";',
    '<ModalSurface title="通知" onClose={onClose} className="notifications-dialog">',
    'const refresh = createSingleFlightReload(',
    'const timer = window.setInterval(refreshIfVisible, 15_000);',
    'const onListKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {',
    'key !== "ArrowDown" && key !== "ArrowUp"',
    'key === "Home"',
    'key === "End"',
    '<div ref={listRef} onKeyDown={onListKeyDown}>',
    'onClick={() => { if (!session) return;',
    'onOpenMessage(session, approval.itemId);',
    'onSelect(session);',
    'onClose();',
)

HOOK_FRAGMENTS = (
    'const [state, setState] = useState<PendingState>({ status: "loading" });',
    'const [refreshNotice, setRefreshNotice] = useState("");',
    'const listRef = useRef<HTMLDivElement>(null);',
    'const rowIds = useRef<string[]>([]);',
    'const focusedBeforeRefresh = useRef<string | undefined>(undefined);',
    'const initialFocusDone = useRef(false);',
    'const restoreAfterReload = useRef(false);',
    'useEffect(() => {',
    'useLayoutEffect(() => {',
    'const retry = useCallback(() => {',
)

CSS_FRAGMENTS = (
    '.surface-dialog.notifications-dialog {',
    'width: min(620px, calc(100vw - 32px));',
    'overflow: hidden;',
    '.notifications-dialog > .surface-heading {',
    '.notifications-dialog > .surface-heading h2 {',
    '.notifications-dialog > .surface-heading .titlebar-btn:focus-visible,',
    '.notifications-dialog button:focus-visible {',
    '.notifications-dialog .notification-empty {',
    '.notifications-dialog .notification-refresh-stale {',
    '.notifications-dialog .notification-toolbar {',
    '.notifications-dialog .notification-list {',
    'overscroll-behavior: contain;',
    '.notifications-dialog .notification-group-heading {',
    '.notifications-dialog .notification-row {',
    '.notifications-dialog .notification-row:hover:not(:disabled) {',
    '.notifications-dialog .notification-row:disabled {',
    '.notifications-dialog .notification-remaining {',
    '@media (max-width: 699px) {',
    '@media (prefers-reduced-motion: reduce) {',
    'transition: none;',
)

REPLICA_FRAGMENTS = (
    '.notification-empty, .file-reference-detail {',
    '.notification-toolbar { display: flex;',
    '.notification-refresh-stale { display: flex;',
    '.notification-list { list-style: none;',
    '.notification-row { display: flex;',
)

ALLOWED_SCOPE_PREFIXES = (
    '.surface-dialog.notifications-dialog',
    '.notifications-dialog',
)

FORBIDDEN_STYLE_PATTERNS = (
    (re.compile(r'@import\b'), '@import'),
    (re.compile(r'!important\b'), '!important'),
    (re.compile(r'url\s*\('), '外部资源'),
    (re.compile(r'#[0-9a-fA-F]{3,8}\b'), '硬编码颜色'),
    (re.compile(r'(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\('), 'rgb/hsl 字面量'),
    (re.compile(r'content\s*:\s*(?!["\']{2})'), '伪元素文案'),
    (re.compile(r'\bdisplay\s*:\s*none\b'), '隐藏通知状态'),
    (re.compile(r'\bvisibility\s*:\s*hidden\b'), '隐藏通知状态'),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragments(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label} 缺少：{fragment}" for fragment in fragments if fragment not in text]


def _rules(styles: str) -> list[str]:
    text = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    return [" ".join(m.group(1).split()) for m in re.finditer(r"([^{}]+)\{[^{}]*\}", text)]


def _style_problems(styles: str, replica: str) -> list[str]:
    found = _fragments(styles, CSS_FRAGMENTS, STYLES)
    for pattern, label in FORBIDDEN_STYLE_PATTERNS:
        if pattern.search(styles):
            found.append(f"{STYLES} 不得包含 {label}")
    for selector in _rules(styles):
        if selector.startswith("@"):
            continue
        for item in selector.split(","):
            candidate = " ".join(item.split())
            if candidate and not any(candidate == prefix or candidate.startswith(prefix + " " ) or candidate.startswith(prefix + ":") for prefix in ALLOWED_SCOPE_PREFIXES):
                found.append(f"选择器未限定在通知弹窗作用域：{candidate}")
    if "notifications-dialog.css" in replica:
        found.append(f"{REPLICA} 不得导入 notifications-dialog.css")
    found.extend(_fragments(replica, REPLICA_FRAGMENTS, REPLICA))
    return found


def _component_problems(component: str) -> list[str]:
    found = _fragments(component, COMPONENT_FRAGMENTS + HOOK_FRAGMENTS, COMPONENT)
    if component.count('import "../styles/notifications-dialog.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次 notifications-dialog.css")
    if component.count('className="notifications-dialog"') != 1:
        found.append(f"{COMPONENT} 必须恰好挂载一次 notifications-dialog className")
    return found


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"通知弹窗视觉守卫变化 {label} 未检出")
    return 1


def _expect_clean(problems: list[str], label: str) -> int:
    if problems:
        details = "；".join(problems)
        raise ValueError(f"通知弹窗视觉守卫变化 {label}：{details}")
    return 1


def _structure() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    problems = _component_problems(component) + _style_problems(styles, replica)
    if problems:
        raise ValueError("通知弹窗纯视觉边界不一致：" + "；".join(problems))
    return len(COMPONENT_FRAGMENTS) + len(HOOK_FRAGMENTS) + len(CSS_FRAGMENTS) + len(REPLICA_FRAGMENTS) + 2


def _behaviors() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    checked = 0
    checked += _expect_clean(_component_problems(component), "干净组件")
    checked += _expect_clean(_style_problems(styles, replica), "干净样式")
    checked += _expect_detected(_component_problems(component.replace('import "../styles/notifications-dialog.css";\n', "")), "缺少样式导入")
    checked += _expect_detected(_component_problems(component.replace('className="notifications-dialog"', 'className=""')), "缺少通知弹窗作用域 className")
    checked += _expect_detected(_component_problems(component.replace('key !== "ArrowDown"', 'key !== "Down"')), "改动方向键行为")
    checked += _expect_detected(_component_problems(component.replace('const timer = window.setInterval(refreshIfVisible, 15_000);', 'const timer = window.setInterval(refreshIfVisible, 10_000);')), "改动轮询节奏")
    checked += _expect_detected(_component_problems(component.replace('onOpenMessage(session, approval.itemId);', 'onOpenMessage(session, "changed");')), "改动审批定位回调")
    checked += _expect_detected(_style_problems(styles + "\n.notification-row { color: red; }\n", replica), "新增未限定选择器")
    checked += _expect_detected(_style_problems(styles.replace('background: var(--btn-ghost-hover);', 'background: #ffff00;'), replica), "硬编码通知颜色")
    checked += _expect_detected(_style_problems(styles + "\n.notifications-dialog .notification-row { content: 'x'; }\n", replica), "伪元素文案")
    checked += _expect_detected(_style_problems(styles + "\n.notifications-dialog .notification-row { transition: all 1s !important; }\n", replica), "important 或硬编码过渡")
    checked += _expect_detected(_style_problems(styles, replica + "\n.notifications-dialog.css\n"), "修改旧样式表边界")
    return checked


def _documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    require_documented_counts(docs, DOCS, "check_notifications_dialog_visual.py", structure, behavior)
    if "check_notifications_dialog_visual.py" not in docs or "#check_notifications_dialog_visualpy" not in docs:
        raise ValueError(f"{DOCS} 缺少通知弹窗视觉守卫说明或索引")
    if "通知弹窗" not in _read(GUIDE) or "CPUI 0.4.3" not in _read(GUIDE):
        raise ValueError(f"{GUIDE} 缺少通知弹窗 CPUI 视觉说明")
    if "Verify notification dialog visual  scripts/check_notifications_dialog_visual.py" not in _read(MANIFEST):
        raise ValueError(f"{MANIFEST} 缺少通知弹窗视觉守卫")


def main() -> int:
    try:
        structure = _structure()
        behavior = _behaviors()
        _documentation(structure, behavior)
    except (OSError, ValueError) as error:
        print(f"通知弹窗视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"通知弹窗视觉边界一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
