#!/usr/bin/env python3
"""核对窄窗侧栏抽屉的断点、遮罩、inert 与焦点交接。

窄窗下侧栏覆盖正文：进入窄窗必须自动收起，抽屉打开时必须让主区 inert 并把焦点
移入抽屉，关闭后按来源交回主区输入区或切换按钮；锚定在侧栏的浮层随抽屉关闭一并
收起，弹窗仍打开时等它关闭后再补回焦点。这里固定 `sidebarDrawer.ts` 的纯函数契约、
`App.tsx` 的媒体查询与 Esc 顺序、`AppShell.tsx` 的焦点与遮罩接线、
`TitleBar.tsx` / `ProjectSidebar.tsx` 的可访问性边界以及 `replica.css` 的 699px
布局约束，并用 Node 直接加载真实模块核对 39 个行为用例。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
HELPER = "apps/desktop/src/renderer/src/data/sidebarDrawer.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
TITLEBAR = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"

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
expect("弹窗仍打开且焦点在模态内时不补焦点", !shouldRestorePendingSidebarFocus(true, false, true, true));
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
    "if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;",
    'if (document.querySelector(\'[aria-modal="true"]\')) return;',
    'if (event.key === "Escape" && isNarrowViewport && isSidebarOpen) {',
    "event.preventDefault();",
    "lastEsc.current = 0;",
    "setIsSidebarOpen(false);",
    "if (event.key === \"Escape\") { const now = Date.now();",
    "}, [handleNewTask, isNarrowViewport, isSidebarOpen, openRewind]);",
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
    "const modalOpen = document.querySelector('[aria-modal=\"true\"]') !== null;",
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
    "else deferredDrawerFocus.current = target;",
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
    '<main ref={mainCanvasRef} className="main-canvas" tabIndex={-1} inert={isSidebarDrawer}>',
    '</main>\n        </div>\n        {isSidebarDrawer && <div className="sidebar-drawer-backdrop" aria-hidden="true" data-sidebar-backdrop onMouseDown={event => { event.preventDefault(); closeSidebarDrawer("dismiss"); }} />}',
)

TITLEBAR_FRAGMENTS = (
    'import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";',
    "sidebarToggleRef?: RefObject<HTMLButtonElement | null>;",
    '<button ref={props.sidebarToggleRef} className="titlebar-btn" title={`切换侧边栏 · ${currentShortcutLabel("⌘B")}`} aria-label="切换侧边栏" aria-pressed={props.isSidebarOpen} onClick={props.onToggleSidebar}>',
)

SIDEBAR_FRAGMENTS = (
    'ref={sidebarRef} className={"project-sidebar" + (props.isOpen ? "" : " is-collapsed")} aria-label="项目与聊天" aria-hidden={!props.isOpen}',
    '<span className="workspace-brand-label">BOSS Harness</span>',
)

STYLE_FRAGMENTS = (
    ".project-sidebar-header > .popover-anchor { min-width: 0; }",
    ".workspace-brand { min-width: 0; }",
    ".workspace-brand-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }",
    ".main-canvas:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: -2px; }",
    ".sidebar-drawer-backdrop { position: absolute; left: var(--rail-width); top: 0; right: 4px; bottom: 4px; z-index: 49; border: 0; border-radius: 16px 12px 12px 16px; background: #0005; }",
    "@media (max-width:699px) { .project-sidebar { position: absolute; left: var(--rail-width); top: 0; bottom: 4px; z-index: 50; width: min(235px, calc(100vw - var(--rail-width) - 4px));",
    ".with-browser .project-sidebar:not(.is-collapsed) { display: flex; }",
)

DESKTOP_GUIDE_FRAGMENTS = (
    "窄窗（宽度不超过 699px）下侧栏作为覆盖正文的抽屉显示",
    "进入窄窗时自动收起",
    "主区 `inert`",
    "Esc、遮罩和标题栏切换按钮都能关闭抽屉",
    "抽屉内选择会话或新建聊天后焦点交给主区输入区，没有输入区时交给主区",
    "已有菜单或弹窗先消费 Esc",
    "锚定在侧栏的菜单随抽屉关闭一并收起",
    "抽屉关闭时若弹窗仍打开，等弹窗关闭后焦点落到切换按钮",
    "会话浏览器打开时窄窗抽屉仍覆盖在浏览器面板上方",
    "240px / 320px 窄窗下抽屉宽度受视口约束，不产生横向溢出",
)

USER_GUIDE_FRAGMENTS = (
    "窗口宽度不超过 699px 时，侧栏改为覆盖正文的抽屉",
    "进入窄窗会自动收起",
    "打开后显示遮罩并暂时禁用主区交互",
    "按 Esc、点击遮罩或标题栏切换按钮都可关闭",
    "选择会话或新建聊天后焦点交给主区输入区",
    "菜单或弹窗打开时先关闭菜单 / 弹窗",
    "锚定在侧栏的菜单随抽屉关闭一并收起",
    "弹窗仍打开时等它关闭后再把焦点交给切换按钮",
    "会话浏览器打开时抽屉仍显示在浏览器面板上方",
    "抽屉打开时的 Esc 不会触发双击回溯",
    "240px / 320px 窄窗下抽屉不产生横向溢出",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure() -> int:
    checked = 0
    checked += _expect(HELPER_FRAGMENTS, _read(HELPER), HELPER)
    checked += _expect(APP_FRAGMENTS, _read(APP), APP)
    checked += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    checked += _expect(TITLEBAR_FRAGMENTS, _read(TITLEBAR), TITLEBAR)
    checked += _expect(SIDEBAR_FRAGMENTS, _read(SIDEBAR), SIDEBAR)
    checked += _expect(STYLE_FRAGMENTS, _read(STYLES), STYLES)
    checked += _expect(DESKTOP_GUIDE_FRAGMENTS, _read(DESKTOP_GUIDE), DESKTOP_GUIDE)
    checked += _expect(USER_GUIDE_FRAGMENTS, _read(USER_GUIDE), USER_GUIDE)

    app = _read(APP)
    drawer_escape = app.index('if (event.key === "Escape" && isNarrowViewport && isSidebarOpen) {')
    double_escape = app.index('if (event.key === "Escape") { const now = Date.now();')
    if drawer_escape > double_escape:
        raise ValueError(f"{APP} 的窄窗抽屉 Esc 分支必须位于双击回溯之前")
    if "window.innerWidth < 700" in app or "window.innerWidth >= 700" in app:
        raise ValueError(f"{APP} 不得继续使用与 CSS 不一致的 700px 内联宽度判断")

    shell = _read(SHELL)
    if shell.count('closeSidebarDrawer("navigation")') < 7:
        raise ValueError(f"{SHELL} 的导航入口必须统一以 navigation 意图关闭抽屉")
    if shell.count("props.onToggleSidebar();") < 2:
        raise ValueError(f"{SHELL} 的关闭封装与切换封装必须共用 onToggleSidebar")
    if "inert={isSidebarDrawer}" not in shell:
        raise ValueError(f"{SHELL} 的 main 必须在抽屉打开时 inert")

    sidebar = _read(SIDEBAR)
    if 'aria-modal="true"' in sidebar:
        raise ValueError(f"{SIDEBAR} 不得把非模态抽屉伪装成 aria-modal")
    if "pushModal" in shell:
        raise ValueError(f"{SHELL} 不得用模态栈把抽屉自身也设为 inert")

    styles = _read(STYLES)
    backdrop = re.search(r"\.sidebar-drawer-backdrop \{[^}]*z-index:\s*(\d+)", styles)
    sidebar_media = re.search(
        r"@media \(max-width:699px\) \{ \.project-sidebar \{[^}]*z-index:\s*(\d+)",
        styles,
    )
    if backdrop is None or sidebar_media is None or int(backdrop.group(1)) >= int(sidebar_media.group(1)):
        raise ValueError(f"{STYLES} 的遮罩层级必须低于窄窗侧栏")
    media_block = styles[styles.index("@media (max-width:699px)"):]
    media_block = media_block[:media_block.index("}") + 1]
    if "top: var(--height-titlebar)" in media_block:
        raise ValueError(f"{STYLES} 的窄窗侧栏必须与工作区顶部对齐")
    return checked + 8


def _check_behaviors() -> int:
    source = _read(HELPER)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "sidebarDrawer.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("窄窗侧栏抽屉行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"窄窗侧栏抽屉行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_narrow_sidebar.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_narrow_sidebar.py")
    if "(#check_narrow_sidebarpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_narrow_sidebar.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_narrow_sidebar.py 检查 {summary}")


def check_narrow_sidebar() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_narrow_sidebar()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"窄窗侧栏抽屉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"窄窗侧栏抽屉一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
