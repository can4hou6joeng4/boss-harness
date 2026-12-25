#!/usr/bin/env python3
"""核对标题栏、导航栏与侧栏壳层 CPUI 纯视觉重构的边界。

本次只新增独立覆盖样式 `styles/shell-chrome.css` 并在 `AppShell.tsx` 导入一次；
标题栏、导航栏与项目侧栏的 DOM、ARIA、事件、焦点恢复与窄窗抽屉逻辑保持不变，
会话行仍由 `recent-sessions.css` 独占。这里固定组件关键结构、hook / ARIA 计数、
`replica.css` / `main.tsx` / `recent-sessions.css` 的基线边界，并核对覆盖样式只
限定在壳层作用域、只引用语义令牌、不覆盖会话行与抽屉几何，也不引入持续动画。
行为侧用合成源码确认缺导入、误改 DOM / ARIA / 事件 / 焦点、越界选择器、硬编码
颜色、`!important`、`outline: none`、`opacity`、布局覆盖或缺少关键视觉规则都会
被检出。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
TITLE_BAR = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
NAVIGATION_RAIL = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
PROJECT_SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/shell-chrome.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
RECENT = "apps/desktop/src/renderer/src/styles/recent-sessions.css"
MAIN = "apps/desktop/src/renderer/src/main.tsx"
MANIFEST = "scripts/check_manifest.txt"
GUIDE = "docs/DESKTOP_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"

APP_SHELL_FRAGMENTS = (
    'import "../styles/login-sidebar.css";\nimport "../styles/shell-chrome.css";',
    'const sidebarMainHeadingRef = useRef<HTMLHeadingElement>(null);',
    'const sidebarToggleRef = useRef<HTMLButtonElement>(null);',
    'const mainCanvasRef = useRef<HTMLElement>(null);',
    'const isSidebarDrawer = props.isSidebarOpen && props.isNarrowViewport;',
    'const focusMainCanvas = (): void => {',
    "else sidebarToggleRef.current?.focus({ preventScroll: true });",
    'const sidebar = document.querySelector<HTMLElement>(".project-sidebar");',
    "const activeInSidebarOverlay = isSidebarAnchoredOverlay(",
    '<div className="workspace-layout">',
    '<NavigationRail page={page} isDark={props.isDark} harnessUp={props.harnessUp ?? false}',
    '<div className="workspace-surface">',
    '<ProjectSidebar isOpen={props.isSidebarOpen}',
    'sidebarToggleRef={sidebarToggleRef}',
    '<main ref={mainCanvasRef} className="main-canvas" tabIndex={-1} inert={isSidebarDrawer}>',
    '{isSidebarDrawer && <div className="sidebar-drawer-backdrop" aria-hidden="true" data-sidebar-backdrop onMouseDown={event => { event.preventDefault(); closeSidebarDrawer("dismiss"); }} />}',
)

TITLE_BAR_FRAGMENTS = (
    '<header className="titlebar">',
    'showsTrafficLightDots(currentCommandPlatform()) && <div className="titlebar-window-controls" aria-hidden="true"><i /><i /><i /></div>',
    '<div className="titlebar-navigation">',
    'ref={props.sidebarToggleRef} className="titlebar-btn" title={`切换侧边栏 · ${currentShortcutLabel("⌘B")}`} aria-label="切换侧边栏" aria-pressed={props.isSidebarOpen} onClick={props.onToggleSidebar}',
    '<div className="titlebar-thread"><IconFolder size={15} /><span>{props.title}</span></div>',
    '<div className="titlebar-right">',
    'aria-label="会话分支"',
    'aria-label="打开会话浏览器"',
    'aria-label="聊天选项" aria-haspopup="menu" aria-expanded={menu}',
    'data-title-copy',
    'aria-label="切换摘要面板"',
    '<span className="titlebar-separator" />',
    'aria-label="新聊天" onClick={props.onNewTask}',
    'onClick={props.onBack}',
    'onClick={props.onForward}',
    'props.onDelete(); setMenu(false);',
    'props.onOpenSettings(); setMenu(false);',
    'shouldFocusTitleCopyTarget(',
    'copyButton.current?.focus();',
)

NAVIGATION_RAIL_FRAGMENTS = (
    '<nav className="navigation-rail popover-anchor" aria-label="快捷导航" onContextMenu={event => {',
    'className={`rail-button ${item.page === props.page ? "selected" : ""}`} onClick={() => act(item.id)} aria-label={item.title} aria-current={item.page === props.page ? "page" : undefined}',
    'className={`rail-button ${props.page === "home" ? "selected" : ""}`} onClick={() => { setMenu(null); props.onNavigate("home"); }} aria-label="主页" aria-current={props.page === "home" ? "page" : undefined}',
    'aria-label="更多导航" aria-haspopup="menu" aria-expanded={menu === "explore"}',
    'className="rail-divider"',
    'className="rail-storage-status" role="status"',
    'className="rail-avatar"',
    'aria-label="打开个人菜单" aria-haspopup="menu" aria-expanded={menu === "profile"}',
    'reorderHandles.current.get(target)?.focus({ preventScroll: true });',
    'window.addEventListener("keydown", keyboard, true);',
)

PROJECT_SIDEBAR_FRAGMENTS = (
    '<aside ref={sidebarRef} className={"project-sidebar" + (props.isOpen ? "" : " is-collapsed")} aria-label="项目与聊天" aria-hidden={!props.isOpen} onContextMenu={event => rightClick("preferences", event)}>',
    '<div className="project-sidebar-header">',
    '<button className="workspace-brand" onClick={() => toggle("brand")} aria-haspopup="menu" aria-expanded={context?.key === "brand"}>',
    '<div className="sidebar-header-actions">',
    'onClick={props.onNotifications}',
    'onClick={props.onSearch}',
    '<button className="sidebar-new-chat" onClick={props.onNewTask}>',
    '<div className="sidebar-scroll">',
    '<div className="sidebar-section-heading"><h2 ref={mainHeading} tabIndex={-1}>',
    'aria-label="侧栏显示选项"',
    'onClick={props.onNewProject}',
    '<div className="sidebar-project-row popover-anchor" onContextMenu={event => rightClick(key, event)}>',
    'className="sidebar-folder"',
    'className="project-overflow titlebar-btn"',
    'const sessionRow = (session: SessionItem, scope: string) => {',
    'className={"sidebar-session popover-anchor" + (selected ? " selected" : "") + (isHidden ? " is-hidden" : "")}',
    'onClick={() => props.onSelectSession(session)}',
    'aria-current={selected ? "page" : undefined}',
    'className="sidebar-recents"',
    'className="sidebar-footer-link"',
    'className="sidebar-feedback" role="status"',
    'archiveFocus.current = { id, archived };',
    'row?.querySelector<HTMLElement>(".session-select")?.focus();',
    'mainHeading.current?.focus();',
    'archivedHeading.current?.focus();',
    'onContextMenu={event => rightClick("preferences", event)}',
)

HOOK_COUNTS = (
    (TITLE_BAR, "useState", 3),
    (TITLE_BAR, "useRef", 4),
    (TITLE_BAR, "useEffect", 2),
    (TITLE_BAR, "useLayoutEffect", 2),
    (NAVIGATION_RAIL, "useState", 12),
    (NAVIGATION_RAIL, "useRef", 13),
    (NAVIGATION_RAIL, "useEffect", 4),
    (NAVIGATION_RAIL, "useLayoutEffect", 2),
    (NAVIGATION_RAIL, "useCallback", 6),
    (PROJECT_SIDEBAR, "useState", 5),
    (PROJECT_SIDEBAR, "useRef", 10),
    (PROJECT_SIDEBAR, "useEffect", 6),
    (PROJECT_SIDEBAR, "useLayoutEffect", 4),
)

SEMANTIC_COUNTS = (
    (TITLE_BAR, "aria-pressed", 3),
    (TITLE_BAR, "aria-expanded", 1),
    (TITLE_BAR, 'className="titlebar"', 1),
    (NAVIGATION_RAIL, 'className="navigation-rail popover-anchor"', 1),
    (NAVIGATION_RAIL, "aria-current", 3),
    (NAVIGATION_RAIL, "onKeyDown", 2),
    (PROJECT_SIDEBAR, "sidebar-session popover-anchor", 1),
    (PROJECT_SIDEBAR, 'className="session-select"', 1),
    (PROJECT_SIDEBAR, "aria-hidden={!props.isOpen}", 1),
    (PROJECT_SIDEBAR, 'aria-current={selected ? "page" : undefined}', 1),
)

REPLICA_BASELINE = (
    '.titlebar { flex: 0 0 var(--height-titlebar); min-height: var(--height-titlebar); padding: 0 10px 0 14px; background: var(--bg-app); border: 0; gap: 12px; justify-content: flex-start; }',
    '.navigation-rail { flex: 0 0 var(--rail-width); width: var(--rail-width); display: flex; flex-direction: column; justify-content: space-between; align-items: center; padding: 8px 4px 7px; }',
    '.project-sidebar { width: var(--sidebar-width); flex: 0 0 var(--sidebar-width); min-height: 0; background: var(--bg-sidebar); border-right: 1px solid var(--border-color); display: flex; flex-direction: column; padding: 0 8px; overflow: visible; transition: width var(--transition-normal); }',
    '@media (max-width:699px) { .project-sidebar { position: absolute; left: var(--rail-width); top: 0; bottom: 4px; z-index: 50;',
    '.sidebar-drawer-backdrop { position: absolute; left: var(--rail-width); top: 0; right: 4px; bottom: 4px; z-index: 49;',
)

RECENT_BASELINE = (
    '.sidebar-session {',
    '.sidebar-session.selected {',
    '.sidebar-session.selected::before {',
    '.sidebar-session :is(.session-hidden-badge, .session-archived-badge, .session-failure-badge, .session-queue-badge, .session-approval-badge, .session-completed-badge) {',
)

MAIN_BASELINE = (
    'import "./styles/app.css";',
    'import "./styles/replica.css";',
    'import "./styles/recent-sessions.css";',
)

CSS_FRAGMENTS = (
    ".app-container .workspace-surface {",
    "box-shadow: inset 0 1px 0 color-mix(in srgb, var(--text-main) 5%, transparent);",
    ".app-container .titlebar {",
    "background: color-mix(in srgb, var(--bg-app) 86%, var(--bg-sidebar));",
    "box-shadow: inset 0 -1px 0 var(--border-color);",
    ".app-container .titlebar .titlebar-btn {",
    ".app-container .titlebar .titlebar-btn:hover:not(:disabled) {",
    ".app-container .titlebar .titlebar-btn:active:not(:disabled) {",
    '.app-container .titlebar .titlebar-btn[aria-pressed="true"]:not(:disabled),',
    ".app-container .titlebar .titlebar-btn.active:not(:disabled) {",
    ".app-container .titlebar .titlebar-btn:focus-visible {",
    ".app-container .titlebar-thread span {",
    ".app-container .titlebar-thread svg {",
    ".app-container .navigation-rail .rail-button {",
    ".app-container .navigation-rail .rail-button:hover {",
    ".app-container .navigation-rail .rail-button.selected,",
    '.app-container .navigation-rail .rail-button[aria-current="page"] {',
    ".app-container .navigation-rail .rail-button.selected::before,",
    "left: 3px;",
    ".app-container .navigation-rail .rail-button:focus-visible {",
    ".app-container .navigation-rail .rail-divider {",
    ".app-container .navigation-rail .rail-avatar {",
    ".app-container .navigation-rail .rail-avatar:hover,",
    '.app-container .navigation-rail .rail-avatar[aria-expanded="true"] {',
    ".app-container .navigation-rail .rail-storage-status {",
    ".app-container .navigation-rail .rail-storage-status:empty {",
    ".app-container .project-sidebar .workspace-brand {",
    ".app-container .project-sidebar .workspace-brand:hover,",
    '.app-container .project-sidebar .workspace-brand[aria-expanded="true"] {',
    ".app-container .project-sidebar .sidebar-header-actions .titlebar-btn {",
    ".app-container .project-sidebar .sidebar-header-actions .titlebar-btn:hover:not(:disabled) {",
    ".app-container .project-sidebar .sidebar-header-actions .titlebar-btn:focus-visible {",
    ".app-container .project-sidebar .notification-badge {",
    ".app-container .project-sidebar .sidebar-new-chat {",
    ".app-container .project-sidebar .sidebar-new-chat:hover {",
    ".app-container .project-sidebar .sidebar-new-chat:focus-visible {",
    ".app-container .project-sidebar .sidebar-new-chat svg {",
    ".app-container .project-sidebar .sidebar-new-chat kbd {",
    ".app-container .project-sidebar .sidebar-section {",
    ".app-container .project-sidebar .sidebar-section h2 {",
    "font-size: calc(var(--ui-font-size, 13px) - 1px);",
    ".app-container .project-sidebar .sidebar-attention-section h2 {",
    ".app-container .project-sidebar .sidebar-section-heading {",
    ".app-container .project-sidebar .sidebar-section-heading .titlebar-btn,",
    ".app-container .project-sidebar .project-overflow.titlebar-btn {",
    ".app-container .project-sidebar .sidebar-section-heading .titlebar-btn:hover:not(:disabled),",
    '.app-container .project-sidebar .sidebar-section-heading .titlebar-btn[aria-expanded="true"],',
    ".app-container .project-sidebar .sidebar-project-row {",
    ".app-container .project-sidebar .sidebar-project-row:hover,",
    ".app-container .project-sidebar .sidebar-project-row:focus-within {",
    ".app-container .project-sidebar .sidebar-folder {",
    ".app-container .project-sidebar .sidebar-folder:hover {",
    ".app-container .project-sidebar .folder-count {",
    ".app-container .project-sidebar .folder-count:empty {",
    ".app-container .project-sidebar .sidebar-recents {",
    ".app-container .project-sidebar .sidebar-recents:hover,",
    ".app-container .project-sidebar .sidebar-recents:focus-visible {",
    ".app-container .project-sidebar .empty-folder-note {",
    ".app-container .project-sidebar .empty-folder-action {",
    ".app-container .project-sidebar .sidebar-footer-link {",
    ".app-container .project-sidebar .sidebar-footer-link:hover {",
    ".app-container .project-sidebar .sidebar-feedback {",
    "border-color: color-mix(in srgb, var(--accent-cyan) 30%, var(--border-color));",
    "background: color-mix(in srgb, var(--accent-cyan) 12%, transparent);",
    ".app-container .project-sidebar .sidebar-attention-section h2 {\n  color: color-mix(in srgb, var(--accent-warning) 85%, var(--text-main));\n}",
    "font-variant-numeric: tabular-nums;",
    "font-family: var(--font-mono);",
    "box-shadow: var(--shadow-popup);",
)

ALLOWED_ROOTS = (
    ".app-container .titlebar",
    ".app-container .titlebar-thread",
    ".app-container .navigation-rail",
    ".app-container .project-sidebar",
    ".app-container .workspace-surface",
)

FORBIDDEN_SELECTOR_TOKENS = (
    ".sidebar-session",
    ".session-select",
    ".session-title",
    ".session-state",
    ".session-overflow",
    ".session-hidden-badge",
    ".session-archived-badge",
    ".session-failure-badge",
    ".session-queue-badge",
    ".session-approval-badge",
    ".session-completed-badge",
    ".sidebar-session-list",
    ".sidebar-drawer-backdrop",
    ".main-canvas",
    ".ui-popover",
)

FORBIDDEN_DECLARATIONS = (
    "outline",
    "outline-color",
    "outline-offset",
    "outline-style",
    "outline-width",
    "opacity",
    "display",
    "visibility",
)

CRITICAL_CONTAINER_PROPERTIES = {
    ".app-container .titlebar": {
        "padding", "padding-top", "padding-right", "padding-bottom", "padding-left",
        "gap", "row-gap", "column-gap", "width", "min-width", "height", "min-height",
        "display", "position", "inset", "top", "right", "bottom", "left", "z-index",
        "flex", "flex-basis", "flex-direction", "align-items", "justify-content",
    },
    ".app-container .titlebar-thread": {
        "margin", "margin-left", "margin-right", "padding", "padding-left", "padding-right",
        "gap", "font-size", "width", "height", "min-width", "flex",
    },
    ".app-container .navigation-rail": {
        "padding", "gap", "width", "min-width", "height", "min-height", "display",
        "flex", "flex-direction", "align-items", "justify-content", "position",
    },
    ".app-container .project-sidebar": {
        "padding", "gap", "width", "min-width", "max-width", "height", "min-height",
        "max-height", "display", "position", "inset", "top", "right", "bottom", "left",
        "z-index", "box-shadow", "border-radius", "overflow", "overflow-x", "overflow-y",
    },
    ".app-container .workspace-surface": {
        "border-radius", "overflow", "overflow-x", "overflow-y", "position", "inset",
        "width", "height", "display", "flex",
    },
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _app_shell_problems(app_shell: str) -> list[str]:
    found = _fragment_problems(app_shell, APP_SHELL_FRAGMENTS, APP_SHELL)
    if app_shell.count('import "../styles/shell-chrome.css";') != 1:
        found.append(f"{APP_SHELL} 必须恰好导入一次 shell-chrome.css")
    return found


def _component_problems(
    title_bar: str,
    rail: str,
    sidebar: str,
    app_shell: str,
) -> list[str]:
    found = _app_shell_problems(app_shell)
    found.extend(_fragment_problems(title_bar, TITLE_BAR_FRAGMENTS, TITLE_BAR))
    found.extend(_fragment_problems(rail, NAVIGATION_RAIL_FRAGMENTS, NAVIGATION_RAIL))
    found.extend(_fragment_problems(sidebar, PROJECT_SIDEBAR_FRAGMENTS, PROJECT_SIDEBAR))
    files = {
        TITLE_BAR: title_bar,
        NAVIGATION_RAIL: rail,
        PROJECT_SIDEBAR: sidebar,
    }
    for path, token, expected in HOOK_COUNTS:
        actual = files[path].count(token)
        if actual != expected:
            found.append(f"{path} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    for path, token, expected in SEMANTIC_COUNTS:
        actual = files[path].count(token)
        if actual != expected:
            found.append(f"{path} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    return found


def _rules(styles: str) -> list[tuple[str, str]]:
    text = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    return [
        (" ".join(match.group(1).split()), match.group(2))
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text)
    ]


def _selector_allowed(selector: str) -> bool:
    return any(
        selector == root or selector.startswith(root + separator)
        for root in ALLOWED_ROOTS
        for separator in (" ", ":", "[", ".", ">")
    )


def _declarations(body: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for statement in body.split(";"):
        if ":" not in statement:
            continue
        name, value = statement.split(":", 1)
        found.append((name.strip().lower(), " ".join(value.split())))
    return found


def _style_problems(styles: str, replica: str, recent: str, main: str) -> list[str]:
    found = _fragment_problems(styles, CSS_FRAGMENTS, STYLES)
    if "@import" in styles:
        found.append("独立壳层样式不得使用 @import")
    if "@keyframes" in styles or "animation:" in styles:
        found.append("独立壳层样式不得引入持续动画或 keyframes")
    if re.search(r"@(?:media|supports|container)\b", styles):
        found.append("独立壳层样式不得改写响应式布局断点")
    if "!important" in styles:
        found.append("独立壳层样式不得使用 !important")
    colors = sorted(set(re.findall(r"#[0-9a-fA-F]{3,8}\b", styles)))
    if colors:
        found.append("独立壳层样式不得写死主题颜色：" + "、".join(colors))
    if re.search(r"(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\(", styles):
        found.append("独立壳层样式不得写死 rgb / hsl 颜色")

    rules = _rules(styles)
    if not rules:
        found.append("独立壳层样式缺少有效规则")
    for header, body in rules:
        for selector in header.split(","):
            candidate = " ".join(selector.split())
            if not candidate:
                continue
            if not _selector_allowed(candidate):
                found.append(f"选择器未限定在壳层作用域：{candidate}")
            for forbidden in FORBIDDEN_SELECTOR_TOKENS:
                if forbidden in candidate:
                    found.append(f"壳层样式不得覆盖会话行或抽屉边界：{candidate}")
                    break
        declarations = _declarations(body)
        for name, value in declarations:
            if name in FORBIDDEN_DECLARATIONS or name.startswith("outline-"):
                found.append(f"壳层样式不得声明 {name}，以免覆盖焦点环或显隐状态")
            if name == "transition":
                if "var(--transition-fast)" not in value or re.search(r"\b\d+(?:\.\d+)?m?s\b", value):
                    found.append(f"壳层过渡必须复用 --transition-fast 且不写死时长：{value}")
        cleaned_header = " ".join(header.split())
        for container, forbidden in CRITICAL_CONTAINER_PROPERTIES.items():
            if cleaned_header == container:
                declared = {name for name, _ in declarations}
                hits = sorted(declared & forbidden)
                if hits:
                    found.append(f"{container} 不得覆盖布局或抽屉几何：{'、'.join(hits)}")

    if "shell-chrome" in replica or ".app-container .titlebar" in replica:
        found.append("replica.css 不得写入壳层覆盖样式")
    found.extend(_fragment_problems(replica, REPLICA_BASELINE, REPLICA))
    if "shell-chrome" in main:
        found.append("main.tsx 不得导入 shell-chrome.css")
    found.extend(_fragment_problems(main, MAIN_BASELINE, MAIN))
    if "shell-chrome" in recent or ".app-container" in recent:
        found.append("recent-sessions.css 不得承载壳层覆盖样式")
    found.extend(_fragment_problems(recent, RECENT_BASELINE, RECENT))
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"壳层视觉守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"壳层视觉守卫变化 {label}：未检出")
    return 1


def _check_behaviors() -> int:
    app_shell = _read(APP_SHELL)
    title_bar = _read(TITLE_BAR)
    rail = _read(NAVIGATION_RAIL)
    sidebar = _read(PROJECT_SIDEBAR)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    recent = _read(RECENT)
    main = _read(MAIN)

    def component_problems(a=app_shell, t=title_bar, n=rail, s=sidebar) -> list[str]:
        return _component_problems(t, n, s, a)

    def style_problems(css=styles, base=replica, rows=recent, entry=main) -> list[str]:
        return _style_problems(css, base, rows, entry)

    checked = 0
    checked += _expect_value(len(component_problems()), 0, "干净壳层组件")
    checked += _expect_detected(
        component_problems(a=app_shell.replace('import "../styles/shell-chrome.css";\n', "")),
        "缺少壳层样式导入",
    )
    checked += _expect_detected(
        component_problems(a=app_shell.replace(
            'import "../styles/login-sidebar.css";\nimport "../styles/shell-chrome.css";',
            'import "../styles/shell-chrome.css";\nimport "../styles/login-sidebar.css";',
        )),
        "壳层样式导入位置早于登录侧栏基线",
    )
    checked += _expect_detected(
        component_problems(t=title_bar + "\nconst [extra, setExtra] = useState(0);"),
        "标题栏新增状态",
    )
    checked += _expect_detected(
        component_problems(t=title_bar.replace('aria-label="切换侧边栏"', 'aria-label="侧栏"')),
        "标题栏改动 ARIA 标签",
    )
    checked += _expect_detected(
        component_problems(t=title_bar.replace("onClick={props.onToggleSidebar}", "onClick={undefined}")),
        "标题栏丢失切换事件",
    )
    checked += _expect_detected(
        component_problems(t=title_bar.replace("copyButton.current?.focus();", "")),
        "标题栏丢失复制焦点回执",
    )
    checked += _expect_detected(
        component_problems(n=rail.replace('aria-label="快捷导航"', 'aria-label="导航"')),
        "导航栏改动 ARIA 标签",
    )
    checked += _expect_detected(
        component_problems(n=rail.replace('onClick={() => act(item.id)}', 'onClick={() => undefined}')),
        "导航栏丢失导航事件",
    )
    checked += _expect_detected(
        component_problems(n=rail.replace("window.addEventListener(\"keydown\", keyboard, true);", "")),
        "导航栏丢失键盘排序监听",
    )
    checked += _expect_detected(
        component_problems(s=sidebar.replace('aria-hidden={!props.isOpen}', "")),
        "侧栏丢失 aria-hidden",
    )
    checked += _expect_detected(
        component_problems(s=sidebar.replace("onClick={() => props.onSelectSession(session)}", "")),
        "侧栏丢失会话选择事件",
    )
    checked += _expect_detected(
        component_problems(s=sidebar.replace('mainHeading.current?.focus();', "")),
        "侧栏丢失主分组标题焦点回退",
    )
    checked += _expect_detected(
        component_problems(a=app_shell.replace('inert={isSidebarDrawer}', "")),
        "AppShell 丢失窄窗主区 inert",
    )
    checked += _expect_detected(
        component_problems(a=app_shell.replace('data-sidebar-backdrop', "")),
        "AppShell 丢失窄窗遮罩标记",
    )
    checked += _expect_value(len(style_problems()), 0, "干净壳层样式")
    checked += _expect_detected(
        style_problems(css=styles + "\n.titlebar .titlebar-btn { color: var(--text-main); }\n"),
        "新增未限定作用域的选择器",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .project-sidebar .sidebar-session { border: 0; }\n"),
        "覆盖会话行边界",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .project-sidebar .sidebar-drawer-backdrop { display: none; }\n"),
        "覆盖窄窗抽屉遮罩",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .titlebar { color: #ff0000; }\n"),
        "写死主题颜色",
    )
    checked += _expect_detected(
        style_problems(css=styles.replace("border-radius: 10px;", "border-radius: 10px !important;", 1)),
        "使用 !important",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .titlebar .titlebar-btn:focus-visible { outline: none; }\n"),
        "移除焦点环",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .project-sidebar .folder-count { opacity: 1; }\n"),
        "覆盖隐藏 / 禁用透明度",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .titlebar { padding: 0; }\n"),
        "覆盖标题栏布局几何",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .project-sidebar { box-shadow: none; border-radius: 0; }\n"),
        "覆盖窄窗侧栏几何",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .workspace-surface { border-radius: 0; }\n"),
        "覆盖工作区与遮罩圆角基线",
    )
    checked += _expect_detected(
        style_problems(css=styles + "\n.app-container .titlebar .titlebar-btn { transition: background .3s ease; }\n"),
        "写死过渡时长",
    )
    checked += _expect_detected(
        style_problems(css=styles.replace(
            ".app-container .project-sidebar .sidebar-attention-section h2 {\n  color: color-mix(in srgb, var(--accent-warning) 85%, var(--text-main));\n}",
            "",
            1,
        )),
        "丢失待处理分组警示色",
    )
    checked += _expect_detected(
        style_problems(base=replica + "\n.app-container .titlebar { color: var(--text-main); }\n"),
        "replica.css 写入壳层覆盖",
    )
    checked += _expect_detected(
        style_problems(entry=main + '\nimport "./styles/shell-chrome.css";\n'),
        "main.tsx 导入壳层样式",
    )
    checked += _expect_detected(
        style_problems(rows=recent + "\n.app-container .project-sidebar { padding: 0; }\n"),
        "recent-sessions.css 写入壳层覆盖",
    )
    return checked


def _structure() -> int:
    app_shell = _read(APP_SHELL)
    title_bar = _read(TITLE_BAR)
    rail = _read(NAVIGATION_RAIL)
    sidebar = _read(PROJECT_SIDEBAR)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    recent = _read(RECENT)
    main = _read(MAIN)
    problems = (
        _component_problems(title_bar, rail, sidebar, app_shell)
        + _style_problems(styles, replica, recent, main)
    )
    if problems:
        raise ValueError("壳层纯视觉边界不一致：" + "；".join(problems))
    return (
        len(APP_SHELL_FRAGMENTS)
        + len(TITLE_BAR_FRAGMENTS)
        + len(NAVIGATION_RAIL_FRAGMENTS)
        + len(PROJECT_SIDEBAR_FRAGMENTS)
        + len(HOOK_COUNTS)
        + len(SEMANTIC_COUNTS)
        + len(REPLICA_BASELINE)
        + len(RECENT_BASELINE)
        + len(MAIN_BASELINE)
        + len(CSS_FRAGMENTS)
        + 1
    )


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_shell_chrome_visual.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_shell_chrome_visual.py")
    if "(#check_shell_chrome_visualpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_shell_chrome_visual.py 链接")
    require_documented_counts(docs, DOCS, "check_shell_chrome_visual.py", structure, behavior)
    manifest = _read(MANIFEST)
    if "scripts/check_shell_chrome_visual.py" not in manifest:
        raise ValueError(f"{MANIFEST} 缺少 check_shell_chrome_visual.py")
    guide = _read(GUIDE)
    if "标题栏、导航栏与侧栏壳层" not in guide or "CPUI 0.4.3" not in guide:
        raise ValueError(f"{GUIDE} 的视觉语言需说明标题栏、导航栏与侧栏壳层的 CPUI 样式边界")


def check_shell_chrome_visual() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_shell_chrome_visual()
    except (OSError, ValueError) as error:
        print(f"壳层视觉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"壳层视觉边界一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
