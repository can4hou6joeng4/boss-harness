#!/usr/bin/env python3
"""核对窄窗侧栏抽屉的断点、遮罩、inert 与焦点交接。

窄窗下侧栏覆盖正文：进入窄窗必须自动收起，抽屉打开时必须显示遮罩并让主区
inert、把焦点移入抽屉，关闭后按来源交回主区输入区或切换按钮；锚定在侧栏的
浮层随抽屉关闭一并收起，弹窗仍打开时等它关闭后再补回焦点。这里固定
`sidebarDrawer.ts` 的纯函数契约、`App.tsx` 的媒体查询与 Esc 顺序、
`AppShell.tsx` 的焦点与遮罩接线、`TitleBar.tsx` / `ProjectSidebar.tsx` 的可访问性
边界以及 `project-sidebar.css` 的 CPUI scoped 699px 布局约束，并用 Node 直接加载
真实模块核对 39 个行为用例，同时对越界变异做反向核对。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
MANIFEST = "scripts/check_manifest.txt"
HELPER = "apps/desktop/src/renderer/src/data/sidebarDrawer.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
TITLEBAR = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/project-sidebar.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"

EXPECTED = 39

NODE_SCRIPT = r"""
import {
  NARROW_SIDEBAR_QUERY,
  NARROW_SIDEBAR_MAX_WIDTH,
  isNarrowSidebarViewport,
  sidebarOpenAfterViewportChange,
  sidebarDrawerFocusTarget,
  isSidebarAnchoredOverlay,
  shouldRestoreSidebarDrawerFocus,
  shouldRestorePendingSidebarFocus,
} from "./sidebarDrawer.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

expect("断点查询与 CSS 一致", NARROW_SIDEBAR_QUERY === "(max-width: 699px)");
expect("断点上限与查询一致", NARROW_SIDEBAR_MAX_WIDTH === 699);

expect("240px 为窄窗", isNarrowSidebarViewport(240));
expect("320px 为窄窗", isNarrowSidebarViewport(320));
expect("699px 为窄窗边界", isNarrowSidebarViewport(699));
expect("700px 不是窄窗", !isNarrowSidebarViewport(700));
expect("900px 不是窄窗", !isNarrowSidebarViewport(900));
expect("NaN 不误判为窄窗", !isNarrowSidebarViewport(Number.NaN));
expect("Infinity 不误判为窄窗", !isNarrowSidebarViewport(Number.POSITIVE_INFINITY));

expect("宽窗已打开进入窄窗收起", !sidebarOpenAfterViewportChange(true, false, true));
expect("宽窗已关闭进入窄窗保持关闭", !sidebarOpenAfterViewportChange(false, false, true));
expect("宽窗保持打开", sidebarOpenAfterViewportChange(true, false, false));
expect("宽窗保持关闭", !sidebarOpenAfterViewportChange(false, false, false));
expect("窄窗内打开抽屉后继续窄窗保持打开", sidebarOpenAfterViewportChange(true, true, true));
expect("窄窗内保持关闭", !sidebarOpenAfterViewportChange(false, true, true));
expect("窄窗打开抽屉后扩宽保持打开", sidebarOpenAfterViewportChange(true, true, false));
expect("窄窗关闭后扩宽保持关闭", !sidebarOpenAfterViewportChange(false, true, false));

expect("导航关闭交给主区", sidebarDrawerFocusTarget("navigation") === "main");
expect("其余关闭交给切换按钮", sidebarDrawerFocusTarget("dismiss") === "toggle");

expect("焦点在外部时不接管", !shouldRestoreSidebarDrawerFocus(false, false, false));
expect("焦点在页面根部时接管", shouldRestoreSidebarDrawerFocus(true, false, false));
expect("焦点在抽屉内时接管", shouldRestoreSidebarDrawerFocus(false, true, false));
expect("焦点在切换按钮时接管", shouldRestoreSidebarDrawerFocus(false, false, true));
expect("根部与抽屉同时命中仍接管", shouldRestoreSidebarDrawerFocus(true, true, false));
expect("根部与切换按钮同时命中仍接管", shouldRestoreSidebarDrawerFocus(true, false, true));
expect("抽屉与切换按钮同时命中仍接管", shouldRestoreSidebarDrawerFocus(false, true, true));
expect("三者同时命中仍接管", shouldRestoreSidebarDrawerFocus(true, true, true));
expect("默认不接管外部浮层焦点", !shouldRestoreSidebarDrawerFocus(false, false, false));
expect("锚定于侧栏的浮层内焦点仍接管", shouldRestoreSidebarDrawerFocus(false, false, false, true));

expect("浮层与锚点都在侧栏内才算侧栏浮层", isSidebarAnchoredOverlay(true, true));
expect("活动节点不在浮层内不算侧栏浮层", !isSidebarAnchoredOverlay(false, true));
expect("锚点不在侧栏内不算侧栏浮层", !isSidebarAnchoredOverlay(true, false));
expect("两者都不在不算侧栏浮层", !isSidebarAnchoredOverlay(false, false));

expect("弹窗仍打开且焦点在页面根部时不补焦点", !shouldRestorePendingSidebarFocus(true, true, false, true));
expect("弹窗仍打开且焦点在模态内时不补焦点", !shouldRestorePendingSidebarFocus(false, false, true, true));
expect("弹窗关闭且焦点在页面根部时补焦点", shouldRestorePendingSidebarFocus(true, true, false, false));
expect("弹窗关闭且焦点节点断开时补焦点", shouldRestorePendingSidebarFocus(false, false, false, false));
expect("弹窗关闭且焦点不可见时补焦点", shouldRestorePendingSidebarFocus(true, false, false, false));
expect("弹窗关闭且焦点已落在可见节点时不补焦点", !shouldRestorePendingSidebarFocus(true, false, true, false));

console.log(`PASS ${passed}`);
"""

HELPER_FRAGMENTS = (
    'export const NARROW_SIDEBAR_QUERY = "(max-width: 699px)";',
    "export const NARROW_SIDEBAR_MAX_WIDTH = 699;",
    "export function isNarrowSidebarViewport(width: number): boolean {",
    "return Number.isFinite(width) && width <= NARROW_SIDEBAR_MAX_WIDTH;",
    "export function sidebarOpenAfterViewportChange(open: boolean, wasNarrow: boolean, narrow: boolean): boolean {",
    "return !wasNarrow && narrow ? false : open;",
    'export type SidebarDrawerCloseIntent = "navigation" | "dismiss";',
    'export type SidebarDrawerFocusTarget = "main" | "toggle";',
    "export function sidebarDrawerFocusTarget(intent: SidebarDrawerCloseIntent): SidebarDrawerFocusTarget {",
    'return intent === "navigation" ? "main" : "toggle";',
    "export function isSidebarAnchoredOverlay(activeInOverlay: boolean, triggerInSidebar: boolean): boolean {",
    "return activeInOverlay && triggerInSidebar;",
    "export function shouldRestoreSidebarDrawerFocus(",
    "activeInSidebarOverlay = false,",
    "return activeIsBody || activeInSidebar || activeIsToggle || activeInSidebarOverlay;",
    "export function shouldRestorePendingSidebarFocus(",
    "if (modalOpen) return false;",
    "return activeIsBody || !activeConnected || !activeVisible;",
)

APP_FRAGMENTS = (
    'import { isNarrowSidebarViewport, NARROW_SIDEBAR_QUERY, sidebarOpenAfterViewportChange } from "./data/sidebarDrawer";',
    "const [isNarrowViewport, setIsNarrowViewport] = useState(() =>",
    "window.matchMedia?.(NARROW_SIDEBAR_QUERY)?.matches ?? isNarrowSidebarViewport(window.innerWidth));",
    "const [isSidebarOpen, setIsSidebarOpen] = useState(() => !isNarrowViewport);",
    "const narrowViewportRef = useRef(isNarrowViewport);",
    "const wasNarrow = narrowViewportRef.current;",
    "setIsSidebarOpen(open => sidebarOpenAfterViewportChange(open, wasNarrow, narrow));",
    "narrowViewportRef.current = narrow;",
    "const query = window.matchMedia?.(NARROW_SIDEBAR_QUERY);",
    "const onResize = (): void => update(isNarrowSidebarViewport(window.innerWidth));",
    'window.addEventListener("resize", onResize);',
    'if (typeof query.addEventListener === "function") {',
    "query.addListener(onChange);",
    "if (isNarrowViewport) setIsSidebarOpen(false);",
    "  // 背景会话切换后收起并释放固定目标；与分支弹窗一致由 effect 驱动，不在渲染期 setState。\n  useEffect(() => {\n    if (isDiffModalOpen && !diffVisible) { setIsDiffModalOpen(false); setDiffThreadId(null); }\n  }, [isDiffModalOpen, diffVisible]);",
    "if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;",
    'if (document.querySelector(\'[aria-modal="true"]\')) return;',
    'if (event.key === "Escape" && isNarrowViewport && isSidebarOpen) {',
    "event.preventDefault();",
    "lastEsc.current = 0;",
    "setIsSidebarOpen(false);",
    'if (event.key === "Escape") { const now = Date.now();',
    "}, [isNarrowViewport, isSidebarOpen, openRewind]);",
    "isNarrowViewport={isNarrowViewport}",
)

SHELL_FRAGMENTS = (
    'import { isSidebarAnchoredOverlay, shouldRestorePendingSidebarFocus, shouldRestoreSidebarDrawerFocus, sidebarDrawerFocusTarget, type SidebarDrawerCloseIntent, type SidebarDrawerFocusTarget } from "../data/sidebarDrawer";',
    "isSidebarOpen: boolean; isNarrowViewport: boolean; onToggleSidebar: () => void;",
    "const sidebarToggleRef = useRef<HTMLButtonElement>(null);",
    "const mainCanvasRef = useRef<HTMLElement>(null);",
    'const drawerCloseIntent = useRef<SidebarDrawerCloseIntent>("dismiss");',
    "const drawerWasOpen = useRef(false);",
    "const wasNarrowViewport = useRef(props.isNarrowViewport);",
    "const wasSidebarOpen = useRef(props.isSidebarOpen);",
    "const pendingDrawerFocus = useRef<SidebarDrawerFocusTarget | null>(null);",
    "const pendingDrawerObserver = useRef<MutationObserver | null>(null);",
    "const deferredDrawerFocus = useRef<SidebarDrawerFocusTarget | null>(null);",
    "const approvalFocusPendingRef = useRef(false);",
    "const drawerNavigationPending = useRef(false);",
    'const [page, setPage] = useState<WorkspacePage>("home");',
    "const isSidebarDrawer = props.isSidebarOpen && props.isNarrowViewport;",
    "const focusMainCanvas = (): void => {",
    'const input = approvalFocusPendingRef.current ? null : main.querySelector<HTMLElement>(".composer-surface > textarea");',
    "input.focus({ preventScroll: true });",
    "main.focus({ preventScroll: true });",
    "approvalFocusPendingRef.current = messageFocus?.focusApproval === true;",
    "const focusSidebarDrawerTarget = (target: SidebarDrawerFocusTarget): void => {",
    'if (target === "main") focusMainCanvas();',
    "const stopDrawerFocusRepair = (): void => {",
    "const scheduleDrawerFocusRepair = (target: SidebarDrawerFocusTarget): void => {",
    "const observer = new MutationObserver(() => {",
    "const activeConnected = active !== null && active.isConnected;",
    "const activeVisible = active instanceof HTMLElement && active.getClientRects().length > 0;",
    "if (shouldRestorePendingSidebarFocus(activeConnected, activeIsBody, activeVisible, modalOpen)) {",
    "observer.observe(document.body, { childList: true });",
    "const isDrawerOpen = props.isNarrowViewport && props.isSidebarOpen;",
    "const becameNarrow = props.isNarrowViewport && !wasNarrowViewport.current;",
    'const activePopover = active instanceof HTMLElement ? active.closest<HTMLElement>("[data-popover]") : null;',
    'const popoverTrigger = activePopover?.id ? document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(activePopover.id)}"]`) : null;',
    "const activeInSidebarOverlay = isSidebarAnchoredOverlay(activePopover !== null, popoverTrigger !== null && sidebar?.contains(popoverTrigger) === true);",
    'const modalOpen = document.querySelector(\'[aria-modal="true"]\') !== null;',
    "if (isDrawerOpen && !wasDrawerOpen) {",
    "stopDrawerFocusRepair();",
    "deferredDrawerFocus.current = null;",
    'drawerCloseIntent.current = "dismiss";',
    'const firstFocusable = [...(sidebar?.querySelectorAll<HTMLElement>("button, a[href], input, textarea, select, [tabindex]") ?? [])]',
    ".find(element => element.tabIndex >= 0",
    '&& !element.matches(":disabled, [aria-disabled=\'true\']")',
    '&& !element.closest("[inert]")',
    "&& element.getClientRects().length > 0);",
    "firstFocusable?.focus({ preventScroll: true });",
    "if (!isDrawerOpen && wasDrawerOpen && props.isNarrowViewport) {",
    "if (modalOpen) {",
    "scheduleDrawerFocusRepair(sidebarDrawerFocusTarget(intent));",
    "} else if (shouldRestoreSidebarDrawerFocus(activeIsBody, activeInSidebar, activeIsToggle, activeInSidebarOverlay)) {",
    "const target = sidebarDrawerFocusTarget(intent);",
    'if (target === "toggle") focusSidebarDrawerTarget(target);',
    'else deferredDrawerFocus.current = target;',
    "if (becameNarrow && wasSidebarOpen.current && !props.isSidebarOpen) {",
    'if (modalOpen) scheduleDrawerFocusRepair("toggle");',
    "else if (activeInSidebar || activeIsBody || activeInSidebarOverlay) sidebarToggleRef.current?.focus({ preventScroll: true });",
    "}, [props.isNarrowViewport, props.isSidebarOpen]);",
    "useEffect(() => {",
    "const target = deferredDrawerFocus.current;",
    "if (target === null) return;",
    "deferredDrawerFocus.current = null;",
    "if (shouldRestorePendingSidebarFocus(activeConnected, activeIsBody, activeVisible, modalOpen)) {",
    "focusSidebarDrawerTarget(target);",
    "}, [page, props.isNarrowViewport, props.isSidebarOpen]);",
    "const closeSidebarDrawer = (intent: SidebarDrawerCloseIntent): void => {",
    "if (pendingDrawerFocus.current !== null) pendingDrawerFocus.current = sidebarDrawerFocusTarget(intent);",
    'if (intent === "navigation") drawerNavigationPending.current = true;',
    "if (!props.isNarrowViewport || !props.isSidebarOpen) return;",
    "if (!routeReachable(route)) { drawerNavigationPending.current = false; return false; }",
    "if (drawerNavigationPending.current) {",
    "drawerNavigationPending.current = false;",
    'deferredDrawerFocus.current = "main";',
    "if (!target) { drawerNavigationPending.current = false; return; }",
    "if (!discard || !pending) { drawerNavigationPending.current = false; return; }",
    "if (!dirty) { drawerNavigationPending.current = false; setPendingWorkspaceLeave(null); }",
    "if (!saving) { drawerNavigationPending.current = false; setPendingWorkspaceLeave(null); }",
    "drawerCloseIntent.current = intent;",
    'if (!confirmedLeave && workspaceLeaveBlocked()) {\n        setSettings(false);\n        closeSidebarDrawer("navigation");\n        setPendingWorkspaceLeave({ kind: "login", direct });\n        return;\n      }',
    'if (route.page !== "skills" && workspaceLeaveBlocked()) { closeSidebarDrawer("navigation"); setPendingWorkspaceLeave({ kind: "history", delta }); return false; }',
    "const toggleSidebar = (): void => {",
    'if (props.isNarrowViewport && props.isSidebarOpen) drawerCloseIntent.current = "dismiss";',
    "onToggleSidebar={toggleSidebar} sidebarToggleRef={sidebarToggleRef}",
    'mainHeadingRef={sidebarMainHeadingRef} />\n          {isSidebarDrawer && <div className="sidebar-drawer-backdrop" aria-hidden="true" onMouseDown={event => { event.preventDefault(); closeSidebarDrawer("dismiss"); }} />}\n          <main ref={mainCanvasRef} className="main-canvas" tabIndex={-1} inert={isSidebarDrawer}>',
)

TITLEBAR_FRAGMENTS = (
    'import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";',
    "sidebarToggleRef?: RefObject<HTMLButtonElement | null>;",
    '<button ref={props.sidebarToggleRef} className="titlebar-btn" title={`切换侧边栏 · ${currentShortcutLabel("⌘B")}`} aria-label="切换侧边栏" aria-pressed={props.isSidebarOpen} onClick={props.onToggleSidebar}>',
)

SIDEBAR_FRAGMENTS = (
    'ref={sidebarRef} className={"project-sidebar project-sidebar-surface" + (props.isOpen ? "" : " is-collapsed")} aria-label="项目与聊天" aria-hidden={!props.isOpen}',
    '<span className="workspace-brand-label">BOSS Harness</span>',
)

STYLE_FRAGMENTS = (
    ".project-sidebar-surface .project-sidebar-header > .popover-anchor {\n  min-width: 0;\n}",
    ".project-sidebar-surface .workspace-brand-label {\n  min-width: 0;\n  overflow: hidden;\n  text-overflow: ellipsis;\n  white-space: nowrap;\n}",
    "width: min(248px, calc(100vw - var(--rail-width) - 4px));",
    "top: 0;",
    ".project-sidebar-surface:not(.is-collapsed) {\n    display: flex;\n  }",
    ".project-sidebar-surface ~ .sidebar-drawer-backdrop {",
    "background: color-mix(in srgb, var(--cpui-scrim) 42%, transparent);",
    "z-index: 49;",
)

REPLICA_FRAGMENTS = (
    ".main-canvas:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: -2px; }",
)

DOC_FRAGMENTS = (
    (DOCS, "### `check_narrow_sidebar.py`"),
    (DOCS, "[`check_narrow_sidebar.py`](#check_narrow_sidebarpy)"),
    (DOCS, "`scripts/check_narrow_sidebar.py` 核对窄窗侧栏抽屉"),
    (DESKTOP_GUIDE, "窄窗（宽度不超过 699px）下侧栏作为覆盖正文的抽屉显示"),
    (DESKTOP_GUIDE, "240px / 320px 窄窗下抽屉宽度受视口约束，不产生横向溢出"),
    (USER_GUIDE, "窗口宽度不超过 699px 时，侧栏改为覆盖正文的抽屉"),
    (MANIFEST, "Verify narrow sidebar drawer  scripts/check_narrow_sidebar.py"),
)

APP_ESCAPE_FRAGMENT = 'if (event.key === "Escape" && isNarrowViewport && isSidebarOpen) {'
APP_DOUBLE_ESCAPE_FRAGMENT = 'if (event.key === "Escape") { const now = Date.now();'
APP_OLT_DEPENDENCY = "}, [handleNewTask, openRewind]);"

def escape_order_mutation(app: str) -> str:
    start = app.index(APP_ESCAPE_FRAGMENT)
    line_start = app.rfind("\n", 0, start) + 1
    end = app.index("\n      }\n", start) + len("\n      }\n")
    block = app[line_start:end]
    return app[:line_start] + app[end:] + "\n" + block


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def app_contract_errors(app: str) -> list[str]:
    errors: list[str] = []
    if APP_ESCAPE_FRAGMENT not in app:
        errors.append("App 缺少窄窗抽屉 Esc 分支")
    if APP_DOUBLE_ESCAPE_FRAGMENT not in app:
        errors.append("App 缺少双击 Esc 回溯分支")
    if APP_ESCAPE_FRAGMENT in app and APP_DOUBLE_ESCAPE_FRAGMENT in app:
        if app.index(APP_ESCAPE_FRAGMENT) > app.index(APP_DOUBLE_ESCAPE_FRAGMENT):
            errors.append("抽屉 Esc 必须位于双击回溯之前")
    if APP_OLT_DEPENDENCY in app:
        errors.append("快捷键 effect 依赖不得保留未使用的 handleNewTask")
    if "window.innerWidth < 700" in app or "window.innerWidth >= 700" in app or "(max-width: 700px)" in app:
        errors.append("App 不得保留与 699 断点不一致的 700px 判断")
    return errors


def shell_contract_errors(shell: str) -> list[str]:
    errors: list[str] = []
    if "inert={isSidebarDrawer}" not in shell:
        errors.append("抽屉打开时主区必须 inert")
    if 'aria-hidden="true" onMouseDown={event => { event.preventDefault(); closeSidebarDrawer("dismiss"); }}' not in shell:
        errors.append("遮罩必须可点击关闭并阻止默认聚焦转移")
    if "props.onToggleSidebar()" in shell and "closeSidebarDrawer" not in shell:
        errors.append("抽屉导航关闭必须统一走 closeSidebarDrawer")
    return errors


def sidebar_contract_errors(sidebar: str) -> list[str]:
    errors: list[str] = []
    if "aria-hidden={!props.isOpen}" not in sidebar:
        errors.append("侧栏必须保留 aria-hidden={!props.isOpen}")
    if 'aria-modal="true"' in sidebar:
        errors.append("侧栏不得伪装 aria-modal")
    return errors


def backdrop_style_errors(css: str) -> list[str]:
    errors: list[str] = []
    match = re.search(
        r"\.project-sidebar-surface\s*~\s*\.sidebar-drawer-backdrop\s*\{([^}]*)\}",
        css,
    )
    if not match:
        return ["缺少 699px 抽屉遮罩 scoped 规则"]
    body = match.group(1)
    declarations = {
        name.strip(): value.strip()
        for declaration in body.split(";")
        if ":" in declaration
        for name, value in [declaration.split(":", 1)]
    }
    if declarations.get("position") != "absolute":
        errors.append("抽屉遮罩必须绝对定位")
    if declarations.get("left") != "var(--rail-width)" or declarations.get("top") != "0":
        errors.append("抽屉遮罩必须贴合主区顶部与导航栏右缘")
    if declarations.get("z-index") != "49":
        errors.append("抽屉遮罩层级必须低于 50 的侧栏")
    background = declarations.get("background", "")
    if "--cpui-scrim" not in background or not background.startswith("color-mix("):
        errors.append("抽屉遮罩必须使用 CPUI scrim 令牌")
    if re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|!important|url\s*\(", body):
        errors.append("抽屉遮罩不得硬编码颜色、使用 !important 或外部资源")
    return errors


def run_node_behaviors(helper: str) -> int:
    with tempfile.TemporaryDirectory() as directory:
        helper_path = Path(directory) / "sidebarDrawer.ts"
        helper_path.write_text(helper, encoding="utf-8")
        runner = Path(directory) / "runner.ts"
        runner.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(runner)],
            cwd=directory,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ValueError(f"窄窗侧栏行为用例失败：{result.stderr.strip() or result.stdout.strip()}")
        if f"PASS {EXPECTED}" not in result.stdout:
            raise ValueError(f"窄窗侧栏行为用例数量变化：期望 {EXPECTED}，实际 {result.stdout.strip()}")
        return EXPECTED


def main() -> int:
    try:
        helper = read(HELPER)
        app = read(APP)
        shell = read(SHELL)
        titlebar = read(TITLEBAR)
        sidebar = read(SIDEBAR)
        style = read(STYLE)
        replica = read(REPLICA)
        structures = 0
        for fragment in HELPER_FRAGMENTS:
            structures += expect(fragment in helper, f"sidebarDrawer.ts 契约缺失：{fragment}")
        for fragment in APP_FRAGMENTS:
            structures += expect(fragment in app, f"App.tsx 契约缺失：{fragment}")
        for fragment in SHELL_FRAGMENTS:
            structures += expect(fragment in shell, f"AppShell.tsx 契约缺失：{fragment}")
        for fragment in TITLEBAR_FRAGMENTS:
            structures += expect(fragment in titlebar, f"TitleBar.tsx 契约缺失：{fragment}")
        for fragment in SIDEBAR_FRAGMENTS:
            structures += expect(fragment in sidebar, f"ProjectSidebar.tsx 契约缺失：{fragment}")
        for fragment in STYLE_FRAGMENTS:
            structures += expect(fragment in style, f"project-sidebar.css 契约缺失：{fragment}")
        for fragment in REPLICA_FRAGMENTS:
            structures += expect(fragment in replica, f"replica.css 契约缺失：{fragment}")
        for relative, fragment in DOC_FRAGMENTS:
            structures += expect(fragment in read(relative), f"{relative} 契约缺失：{fragment}")
        for pattern in ("window.", "document.", "fetch(", "localStorage", "setTimeout", "setInterval", "requestAnimationFrame("):
            structures += expect(pattern not in helper, f"sidebarDrawer.ts 不得包含运行时能力：{pattern}")
        structures += expect(not app_contract_errors(app), "App.tsx 窄窗与快捷键契约失败")
        structures += expect(not shell_contract_errors(shell), "AppShell.tsx 遮罩与 inert 契约失败")
        structures += expect(not sidebar_contract_errors(sidebar), "ProjectSidebar.tsx 可访问性契约失败")
        structures += expect(not backdrop_style_errors(style), "抽屉遮罩样式契约失败")

        behaviors = run_node_behaviors(helper)
        mutations = (
            (app.replace(APP_ESCAPE_FRAGMENT, 'if (event.key === "Escape" && false) {', 1), app_contract_errors, "抽屉 Esc 分支缺失"),
            (app.replace("}, [isNarrowViewport, isSidebarOpen, openRewind]);", "}, [handleNewTask, openRewind]);", 1), app_contract_errors, "快捷键 effect 依赖回流"),
            (app.replace("window.matchMedia?.(NARROW_SIDEBAR_QUERY)", 'window.matchMedia?.("(max-width: 700px)")'), app_contract_errors, "700px 判断回流"),
            (escape_order_mutation(app), app_contract_errors, "Esc 顺序变异"),
            (shell.replace("inert={isSidebarDrawer}", "inert={false}", 1), shell_contract_errors, "主区 inert 缺失"),
            (sidebar.replace("aria-hidden={!props.isOpen}", 'aria-modal="true"', 1), sidebar_contract_errors, "侧栏伪装模态"),
            (style.replace("z-index: 49;", "z-index: 60;", 1), backdrop_style_errors, "遮罩层级越界"),
            (style.replace("background: color-mix(in srgb, var(--cpui-scrim) 42%, transparent);", "background: #000;", 1), backdrop_style_errors, "遮罩硬编码颜色"),
        )
        for mutated, validator, label in mutations:
            behaviors += expect(bool(validator(mutated)), f"{label} 未触发守卫")

        require_documented_counts(read(DOCS), DOCS, "check_narrow_sidebar.py", structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"Narrow sidebar 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Narrow sidebar: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
