#!/usr/bin/env python3
"""核对工作区空状态、筛选清除焦点、工具目录播报与任务模式选中语义。

「最近聊天」无会话、筛选无匹配、「资料库」筛选无匹配与工具清单读取失败
或为空都属于没有内容可展示的状态。只有一行文字时用户得自己回头找入口、
手动清空搜索框或重启应用；这里固定每处状态的数据标记、文案与按钮语义，
并要求最近聊天与资料库所有清除入口都把焦点交回搜索框；工具目录以常驻的
polite 状态区与 error alert 互斥播报加载、空态与错误，重试按钮留在播报
范围之外，避免重复播报。
实际可操作的输入区任务模式菜单必须用包含当前模式的动态名称、
`menuitemradio` / `aria-checked` 与既有方向键菜单语义同步状态，选择后归还
输入焦点；在有图形会话与本地 Electron 时还会渲染真实 `Composer`，经 Chromium
可访问性树核对名称、菜单、选中与禁用状态及 Esc 焦点归还。样式保留紧凑布局、
操作列与按钮间距。会话全部归档时，侧栏「已归档」分组可能被本地偏好关闭：
空态必须说明这一点并提供开启入口，点击后焦点交回仍存在的空态标题。桌面指南
同样要写清分组默认关闭与空态入口。
"""

from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
PRIMITIVES = "apps/desktop/src/renderer/src/components/WorkspacePrimitives.tsx"
TOOLS = "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
PRIMITIVE_STYLES = "apps/desktop/src/renderer/src/styles/workspace-primitives.css"
CONNECTED_STYLES = "apps/desktop/src/renderer/src/styles/connected-tools.css"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"
RECENTS_NOTICE = "apps/desktop/src/renderer/src/data/recentsArchivedNotice.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"

MARKER = re.compile(r'data-(recents|library)-empty="([a-z-]+)"')
EMPTY_STATES = (
    ("recents-none", "最近聊天无会话", ("还没有聊天", "开始一个任务", "onClick={onNewTask}")),
    ("recents-archived", "最近聊天全部归档", ("所有聊天都已归档", "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })", "开始一个任务", "onClick={onNewTask}")),
    ("recents-no-match", "最近聊天无匹配", ("没有找到匹配的聊天", "清空筛选", "onClick={clearRecentsFilter}")),
    ("library-no-match", "资料库无匹配", ("没有匹配的文件或来源", "清空筛选", "onClick={clearLibraryFilter}")),
    ("library-no-file-match", "资料库文件无匹配", ("没有匹配的文件", "清空筛选", "onClick={clearLibraryFilter}")),
    ("library-no-source-match", "资料库来源无匹配", ("没有匹配的来源", "清空筛选", "onClick={clearLibraryFilter}")),
)
TOOL_COMPONENT_FRAGMENTS = (
    'import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";',
    'import "../styles/connected-tools.css";',
    'export function ConnectedToolsSection({ tools, state, error = "", preview = false, onRefresh, headingRef }: ConnectedToolsSectionProps) {',
    'const loading = state === "loading";',
    'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));',
    "{refreshAvailable && <button",
    'aria-label="重新读取工具清单"',
    "aria-busy={loading || undefined}",
    "data-tool-catalog-refresh",
    "ref={refresh}",
    "disabled={loading}",
    "onClick={triggerRefresh}",
    "const triggerRefresh = () => {",
    "if (loading || restoreFocus.current !== null) return;",
    'restoreFocus.current = "wait";',
    "onRefresh?.();",
    '{loading ? "正在读取…" : "重新读取"}',
    'return <section aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section>',
    'id="connected-tools-heading"',
    "ref={setHeading}",
    "tabIndex={-1}",
    '已连接工具 <span>{state === "ready" || state === "empty" ? tools.length : "—"}</span>',
)
TOOL_LIVE_FRAGMENTS = (
    'const politeStatus = state === "error" ? "" : status;',
    'const assertiveStatus = state === "error" ? status : "";',
    'role="status"',
    'aria-live="polite"',
    'role="alert"',
    'aria-live="assertive"',
    'aria-atomic="true"',
    "data-tool-catalog-state={state}",
    "data-tool-catalog-alert",
    ">{politeStatus}</p>",
    ">{assertiveStatus}</p>",
    '? "正在读取工具清单…"',
    '? `工具清单读取失败${error ? `：${error}` : ""}。读取没有完成，不代表内核没有可用工具。`',
    '? "内核当前没有声明可用工具。"',
    '? preview ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。" : "连接尚未就绪，暂时无法读取工具清单。"',
    ': hasTools ? "" : "工具清单为空。";',
)
TOOL_WIRING_FRAGMENTS = (
    'import { ConnectedToolsSection } from "../components/ConnectedToolsSection";',
    "<ConnectedToolsSection tools={tools} state={toolCatalogState} error={toolCatalogError} preview={preview} onRefresh={onRefreshTools} />",
)
PRIMITIVE_COMPONENT_FRAGMENTS = (
    'import type { ReactNode, Ref } from "react";',
    'import { formatRelativeTime } from "@boss-harness/shared";',
    'import "../styles/workspace-primitives.css";',
    "export function PageHeader({ title, description, action }: PageHeaderProps) {",
    '<div className="page-heading">',
    "<div><h1>{title}</h1><p>{description}</p></div>",
    "{action}",
    "export function EmptyState({",
    "data-recents-empty={recentsEmpty}",
    "data-library-empty={libraryEmpty}",
    "{title !== undefined && <h2 ref={headingRef} tabIndex={headingTabIndex}>{title}</h2>}",
    "<p>{description}</p>",
    "{children}",
    "export function RecentSessionRow({ session, project, now, onSelect }: RecentSessionRowProps) {",
    '<button className="recent-row" onClick={() => onSelect(session)}>',
    '<span className="recent-row-icon"><IconHistory size={18} /></span>',
    "<span><strong>{session.title}</strong><small>{project}</small></span>",
    "<time dateTime={session.updatedAt}>{session.updatedAt ? formatRelativeTime(session.updatedAt, now) : session.timeAgo}</time>",
    "<IconChevronRight size={14} />",
)
PAGES_PRIMITIVE_WIRING_FRAGMENTS = (
    'import { EmptyState, PageHeader, RecentSessionRow } from "../components/WorkspacePrimitives";',
    '<PageHeader title="最近聊天" description="从上次停下的地方继续。"',
    '<PageHeader title="资料库"',
    '<PageHeader title="技能与工具" description="组合基础能力，推进你的招聘任务。" />',
    '<RecentSessionRow key={session.id} session={session} project={project} now={now} onSelect={onSelect} />',
    "headingRef={archivedHeading} headingTabIndex={-1}",
)
TOOL_STYLE_FRAGMENTS = (
    ".page-section-title.connected-tools-heading {",
    ".connected-tools-heading:focus-visible {",
    "outline: 2px solid var(--accent-cyan);",
    ".connected-tools-status--empty {",
    ".connected-tools-head .subtle-button:disabled {",
    '.connected-tools-status[data-tool-catalog-state="error"],',
    "color: var(--accent-error);",
    ".connected-tools-card {",
    "min-width: 0;",
)
PRIMITIVE_STYLE_FRAGMENTS = (
    ".page-heading {",
    "justify-content: space-between;",
    ".page-heading h1 {",
    "font-family: var(--font-display);",
    ".page-heading p {",
    ".recent-row {",
    "border-bottom: 1px solid var(--border-color);",
    ".recent-row:hover {",
    "background: var(--btn-ghost-hover);",
    ".recent-row-icon {",
    ".recent-row>span:nth-child(2) {",
    ".recent-row strong {",
    ".recent-row small {",
    ".recent-row time {",
    ".recent-row>svg {",
    ".page-empty {",
    "min-height: 380px;",
    ".page-empty h2 {",
    ".page-empty h2:focus-visible {",
    "outline: 2px solid var(--accent-cyan);",
    ".page-empty p {",
    ".page-empty.recent-empty {",
    "min-height: 280px;",
    ".page-empty-action {",
    "flex-direction: column;",
    "align-items: flex-start;",
    ".page-empty-action p {",
    "@media (max-width: 899px) {",
    "@media (max-width: 899px) {\n  .page-heading {\n    align-items: flex-start;\n  }\n}",
)
SHELL_FRAGMENTS = (
    "const [toolRefresh, setToolRefresh] = useState(0);",
    "[props.harnessUp, toolRefresh]",
    "onRefreshTools={() => setToolRefresh(previous => previous + 1)}",
    'import { archivedSessions } from "../data/sidebarVisibility";',
    "const archivedVisibleCount = archivedSessions(sessions, new Set(hidden), sidebarPreferences.showHidden).length;",
    "archivedVisibleCount={archivedVisibleCount}",
    "archivedSidebarVisible={sidebarPreferences.showArchived}",
    "const showArchivedSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showArchived: true }));",
    "if (!props.isSidebarOpen) props.onToggleSidebar();",
    "onShowArchived={showArchivedSidebar}",
    "const showHiddenSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showHidden: true }));",
    "onShowHidden={showHiddenSidebar}",
)
RECENTS_ARCHIVE_FRAGMENTS = (
    'import { archivedRecentsNotice } from "../data/recentsArchivedNotice";',
    "const archivedCount = folders",
    ".filter(session => session.archived === true).length",
    "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: true })",
    "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })",
)
RECENTS_NOTICE_FRAGMENTS = (
    "export interface RecentsArchivedNoticeOptions {",
    "visible: number;",
    "sidebarVisible: boolean;",
    "filtered: boolean;",
    'import { formatCount } from "@boss-harness/shared";',
    "export function archivedRecentsNotice(options: RecentsArchivedNoticeOptions): string {",
    'if (options.total <= 0) return "";',
    'const count = `${formatCount(options.total)} 个已归档聊天不在最近聊天中显示`;',
    "且都在侧栏「已归档」中被隐藏；可在侧栏显示选项中开启「显示已隐藏的聊天」。",
)
ARCHIVED_REVEAL_FRAGMENTS = (
    "const archivedReveal = useRef(false);",
    "const hiddenReveal = useRef(false);",
    "{archivedSidebarVisible ? null : <button",
    'className="subtle-button" onClick={() => { archivedReveal.current = true; onShowArchived(); }}',
    "{archivedSidebarVisible && archivedVisibleCount === 0 ? <button",
    "hiddenReveal.current = true; onShowHidden();",
    ">显示已隐藏的聊天</button>",
    "headingRef={archivedHeading} headingTabIndex={-1}",
    "archivedHeading.current?.focus();",
    "}, [archivedVisibleCount]);",
)
DESKTOP_GUIDE_FRAGMENTS = (
    "「已归档」分组默认关闭",
    "最近聊天页的空态提供「在侧栏显示已归档」入口",
    "归档聊天全部被隐藏时，最近聊天空态会说明已隐藏并提供「显示已隐藏的聊天」入口",
)
SEARCH_CLEAR_FRAGMENTS = (
    '{query && <button type="button" className="search-clear" data-recents-search-clear aria-label="清除最近聊天筛选" onClick={clearRecentsFilter}',
    '{libraryQuery && <button type="button" className="search-clear" data-library-search-clear aria-label="清除资料筛选" onClick={clearLibraryFilter}',
)
RECENTS_CLEAR_FOCUS_FRAGMENTS = (
    "const recentsSearch = useRef<HTMLInputElement>(null);",
    'const clearRecentsFilter = () => { setQuery(""); recentsSearch.current?.focus(); };',
    "ref={recentsSearch}",
)
LIBRARY_CLEAR_FOCUS_FRAGMENTS = (
    "const librarySearch = useRef<HTMLInputElement>(null);",
    'const clearLibraryFilter = () => { setLibraryQuery(""); librarySearch.current?.focus(); };',
    "ref={librarySearch}",
)
MODE_MENU_FRAGMENTS = (
    'aria-label={`任务模式：${preview ? mode.name : "Agent"}`}',
    'aria-haspopup="menu" aria-expanded={menu === "mode"}',
    '<Popover open={menu === "mode"} onClose={() => setMenu(null)} above label="任务模式" className="composer-action-menu composer-mode-menu">',
    'role="menuitemradio" aria-checked={(preview ? currentMode : "agent") === item.id}',
    'disabled={(!preview && item.id !== "agent") || !onModeChange}',
    'onClick={() => { onModeChange?.(item.id); setMenu(null); focusInput(); }}',
)
STYLE_FRAGMENTS = (
    ".page-tool-empty .subtle-button { margin-top: 10px; display: flex; width: fit-content; }",
    ".page-tool-empty, .page-empty-note { color: var(--text-faint); font-size: 12px; padding: 24px 0; line-height: 1.8; }",
)
SEGMENT_LIMIT = 900
EXPECTED_RECENTS_NOTICE = 10

RECENTS_NOTICE_SCRIPT = """\
import { archivedRecentsNotice } from "./recentsArchivedNotice.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const base = { total: 3, visible: 3, sidebarVisible: true, filtered: false };
expect("显示分组且可见时指向分组", archivedRecentsNotice(base).includes("可在侧栏「已归档」查看。"));
expect("分组关闭时说明未显示", archivedRecentsNotice({ ...base, sidebarVisible: false }).includes("当前侧栏未显示「已归档」分组。"));
const allHidden = archivedRecentsNotice({ ...base, visible: 0 });
expect("归档全隐藏时说明隐藏", allHidden.includes("且都在侧栏「已归档」中被隐藏"));
expect("全隐藏时指向显示选项", allHidden.includes("开启「显示已隐藏的聊天」"));
expect("全隐藏时不指向空分组", !allHidden.includes("查看。"));
expect("筛选无匹配保留前缀", archivedRecentsNotice({ ...base, visible: 0, filtered: true }).startsWith("没有找到匹配的聊天。"));
expect("分组关闭且筛选时说明清空筛选", archivedRecentsNotice({ ...base, visible: 0, sidebarVisible: false, filtered: true }).includes("清空筛选后可选择在侧栏显示「已归档」。"));
expect("没有归档时不出文案", archivedRecentsNotice({ total: 0, visible: 0, sidebarVisible: true, filtered: false }) === "");
expect("一千以上使用千分位", archivedRecentsNotice({ ...base, total: 1234 }).includes("1,234 个已归档聊天"));
expect("九百九十九不加分隔符", archivedRecentsNotice({ ...base, total: 999 }).includes("999 个已归档聊天") && !archivedRecentsNotice({ ...base, total: 999 }).includes("9,99"));

console.log(`PASS ${passed}`);
"""

COMPOSER_AX_INDEX = """\
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Composer accessibility probe</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""

COMPOSER_AX_PROBE_SCRIPT = r"""
const path = require("node:path");
const { app, BrowserWindow } = require("electron");

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function waitFor(window, expression, timeout = 5000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (await window.webContents.executeJavaScript(expression, true)) return;
    await sleep(50);
  }
  throw new Error(`等待条件超时：${expression}`);
}

function axProperty(node, name) {
  return node.properties?.find(item => item.name === name)?.value?.value;
}

async function fullAx(window) {
  const { nodes } = await window.webContents.debugger.sendCommand("Accessibility.getFullAXTree");
  return nodes;
}

function named(nodes, role, prefix) {
  return nodes.find(node => !node.ignored && node.role?.value === role
    && (node.name?.value ?? "").startsWith(prefix));
}

let passed = 0;
function check(label, condition) {
  if (!condition) throw new Error(label);
  passed += 1;
}

app.whenReady().then(async () => {
  const window = new BrowserWindow({
    show: false,
    width: 900,
    height: 720,
    webPreferences: { contextIsolation: true, sandbox: true },
  });
  await window.loadFile(path.join(__dirname, "dist/index.html"));
  await waitFor(window, `Boolean(document.querySelector('button[aria-label^="任务模式："]'))`);

  const trigger = await window.webContents.executeJavaScript(`(() => {
    const element = [...document.querySelectorAll("button")]
      .find(button => button.getAttribute("aria-label")?.startsWith("任务模式："));
    if (!element) return null;
    element.focus();
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return {
      label: element.getAttribute("aria-label"),
      expanded: element.getAttribute("aria-expanded"),
      display: style.display,
      visibility: style.visibility,
      opacity: Number.parseFloat(style.opacity),
      rectCount: element.getClientRects().length,
      width: rect.width,
      height: rect.height,
      focused: document.activeElement === element,
    };
  })()`, true);
  check("输入区任务模式触发器不存在", trigger !== null);
  check("可访问名称未包含当前模式", trigger.label === "任务模式：Agent");
  check("触发器未参与布局", trigger.rectCount > 0 && trigger.width > 0 && trigger.height > 0);
  check("触发器不可见", trigger.display === "flex" && trigger.visibility === "visible" && trigger.opacity > 0);
  check("触发器无法获得焦点", trigger.focused === true);
  check("菜单初始展开状态错误", trigger.expanded === "false");

  window.webContents.debugger.attach("1.3");
  await window.webContents.debugger.sendCommand("Accessibility.enable");
  const initialAx = await fullAx(window);
  const triggerAx = initialAx.find(node => node.name?.value === "任务模式：Agent");
  check("可访问性树没有任务模式触发器", Boolean(triggerAx));
  check("触发器在可访问性树中角色错误", triggerAx.role?.value === "button" && !triggerAx.ignored);
  check("触发器在可访问性树中未获得焦点", axProperty(triggerAx, "focused") === true);

  await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", {
    type: "keyDown", key: "Enter", code: "Enter", keyIdentifier: "Enter",
    windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r",
  });
  await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", {
    type: "keyUp", key: "Enter", code: "Enter", keyIdentifier: "Enter",
    windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13,
  });
  await waitFor(window, `Boolean(document.querySelector('.composer-mode-menu'))`);
  await sleep(150);

  const menuDom = await window.webContents.executeJavaScript(`(() => {
    const trigger = document.querySelector('button[aria-label="任务模式：Agent"]');
    const menu = document.querySelector(".composer-mode-menu");
    const items = [...(menu?.querySelectorAll('[role="menuitemradio"]') ?? [])];
    return {
      triggerExpanded: trigger?.getAttribute("aria-expanded"),
      role: menu?.getAttribute("role"),
      label: menu?.getAttribute("aria-label"),
      items: items.map(item => ({
        text: item.textContent?.trim(),
        checked: item.getAttribute("aria-checked"),
        disabled: item.disabled,
      })),
      focusedText: document.activeElement?.textContent?.trim(),
    };
  })()`, true);
  check("Enter 没有打开任务模式菜单", Boolean(menuDom));
  check("触发器未暴露展开状态", menuDom.triggerExpanded === "true");
  check("菜单 DOM 语义错误", menuDom.role === "menu" && menuDom.label === "任务模式");
  check("菜单项数量错误", menuDom.items.length === 3);
  check("Agent 未暴露选中状态", menuDom.items[0]?.checked === "true");
  check("未支持模式未暴露未选中状态", menuDom.items[1]?.checked === "false" && menuDom.items[2]?.checked === "false");
  check("未支持模式仍可操作", menuDom.items[1]?.disabled === true && menuDom.items[2]?.disabled === true && menuDom.items[0]?.disabled === false);
  check("键盘焦点没有进入首个可用菜单项", menuDom.focusedText?.startsWith("Agent") === true);

  const menuAx = await fullAx(window);
  const menuNode = named(menuAx, "menu", "任务模式");
  const agentAx = named(menuAx, "menuitemradio", "Agent");
  const planAx = named(menuAx, "menuitemradio", "Plan");
  const askAx = named(menuAx, "menuitemradio", "Ask");
  check("可访问性树没有任务模式菜单", Boolean(menuNode));
  check("任务模式选项缺少 menuitemradio 语义", Boolean(agentAx && planAx && askAx));
  check("可访问性树未暴露 Agent 选中状态", axProperty(agentAx, "checked") === "true");
  check("可访问性树未暴露未支持模式禁用状态", axProperty(planAx, "disabled") === true && axProperty(askAx, "disabled") === true);

  await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", {
    type: "keyDown", key: "Escape", code: "Escape", keyIdentifier: "Escape",
    windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27,
  });
  await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", {
    type: "keyUp", key: "Escape", code: "Escape", keyIdentifier: "Escape",
    windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27,
  });
  await waitFor(window, `!document.querySelector('.composer-mode-menu')`);
  await waitFor(window, `document.activeElement?.getAttribute('aria-label') === "任务模式：Agent"`);
  const escapeDom = await window.webContents.executeJavaScript(`({
    menuOpen: Boolean(document.querySelector(".composer-mode-menu")),
    expanded: document.activeElement?.getAttribute("aria-expanded"),
    triggerFocused: document.activeElement?.getAttribute("aria-label") === "任务模式：Agent",
  })`, true);
  check("Esc 未关闭任务模式菜单", escapeDom.menuOpen === false);
  check("Esc 后触发器仍显示展开", escapeDom.expanded === "false");
  check("Esc 后焦点未归还任务模式触发器", escapeDom.triggerFocused === true);

  console.log(`PASS ${passed}`);
  window.destroy();
  app.quit();
}).catch(error => {
  console.error(error);
  app.exit(1);
});
"""

EXPECTED_COMPOSER_AX = 24


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _segments(text: str) -> dict[str, str]:
    matches = list(MARKER.finditer(text))
    found: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        found[f"{match.group(1)}-{match.group(2)}"] = text[match.start():min(end, match.start() + SEGMENT_LIMIT)]
    return found


def _problems(text: str) -> list[str]:
    found: list[str] = []
    segments = _segments(text)
    for marker, label, fragments in EMPTY_STATES:
        segment = segments.get(marker)
        if segment is None:
            found.append(f"{label}缺少数据标记 {marker}")
            continue
        missing = [fragment for fragment in fragments if fragment not in segment]
        if missing:
            found.append(f"{label}缺少：" + "、".join(missing))
    return found


def _primitive_problems(text: str) -> list[str]:
    found: list[str] = []
    if re.search(r"\buse[A-Z][A-Za-z0-9_]*\(", text):
        found.append("工作区基础组件不得调用 React hook")
    for token, message in (
        ("setInterval", "不得创建定时器"),
        ("setTimeout", "不得创建延时任务"),
        ("requestAnimationFrame", "不得创建动画帧任务"),
        ("fetch(", "不得发起网络请求"),
        ("localStorage", "不得读写本地存储"),
        ("sessionStorage", "不得读写会话存储"),
        ("indexedDB", "不得读写 IndexedDB"),
        ("document.", "不得直接操作 DOM"),
        ("window.", "不得直接访问 window"),
        ("Date.now", "不得自行读取当前时间"),
    ):
        if token in text:
            found.append(f"工作区基础组件{message}")
    return found


def _tool_problems(text: str) -> list[str]:
    found: list[str] = []
    condition = 'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));'
    if condition not in text:
        found.append("工具清单重新读取必须在错误态、空态或读取中且非预览时提供")
    if 'const loading = state === "loading";' not in text:
        found.append("工具清单必须集中计算读取中状态")
    if "{refreshAvailable && <button" not in text:
        found.append("工具清单重新读取按钮必须受 refreshAvailable 控制")
    if text.count("data-tool-catalog-refresh") != 1:
        found.append("工具清单只能提供一个带读取标记的重新读取按钮")
    if 'aria-label="重新读取工具清单"' not in text:
        found.append("工具清单重新读取按钮缺少明确可访问名称")
    if "disabled={loading}" not in text:
        found.append("工具清单读取期间必须禁用重新读取按钮")
    if text.count("aria-busy={loading || undefined}") != 2:
        found.append("工具清单区域与重新读取按钮都必须标记 aria-busy")
    if "const triggerRefresh = () => {" not in text:
        found.append("工具清单重新读取必须经统一触发入口")
    if "if (loading || restoreFocus.current !== null) return;" not in text:
        found.append("工具清单读取期间与回执未结算前不得重复触发")
    if 'restoreFocus.current = "wait";' not in text:
        found.append("工具清单重新读取必须先记录焦点回执")
    if "onRefresh?.();" not in text or text.count("onRefresh?.();") != 1:
        found.append("工具清单重新读取回调只能调用一次")
    if '{loading ? "正在读取…" : "重新读取"}' not in text:
        found.append("工具清单读取期间按钮必须显示读取中文案")
    return found


def _opening_tag_bounds(text: str, attribute_position: int) -> tuple[int, int] | None:
    start = text.rfind("<", 0, attribute_position)
    end = text.find(">", attribute_position)
    if start < 0 or end < 0:
        return None
    return start, end + 1


def _tool_live_problems(text: str) -> list[str]:
    found: list[str] = []
    if re.search(r"\{\w*[Ss]tatus\s*&&\s*<p", text):
        found.append("工具清单状态区必须常驻，不得按状态条件挂载")
    if text.count("aria-live=") != 2:
        found.append("工具清单必须常驻 polite 与 assertive 两个 aria-live 状态区")
    if text.count('aria-atomic="true"') != 2:
        found.append("工具清单两个状态区都必须声明原子播报")
    if 'aria-live="polite"' not in text or 'aria-live="assertive"' not in text:
        found.append("工具清单必须固定声明 polite 与 assertive 播报级别")
    if "aria-live={" in text or "role={" in text:
        found.append("工具清单状态区不得按状态动态切换 role 或 aria-live")
    if 'role="status"' not in text or 'role="alert"' not in text:
        found.append("工具清单必须固定声明 status 与 alert 角色")
    if text.count("data-tool-catalog-state={state}") != 1:
        found.append("工具清单状态区必须且只能挂一个 data-tool-catalog-state")
    if text.count("data-tool-catalog-alert") != 1:
        found.append("工具清单必须保留常驻错误播报区标记")
    if text.count('const politeStatus = state === "error" ? "" : status;') != 1:
        found.append("工具清单普通状态必须只进入 polite 区")
    if text.count('const assertiveStatus = state === "error" ? status : "";') != 1:
        found.append("工具清单错误状态必须只进入 assertive 区")
    if text.count("const status = state === \"loading\"") != 1:
        found.append("工具清单状态文案必须集中计算一次")
    for attribute, variable, label, role in (
        ('aria-live="polite"', "politeStatus", "polite", 'role="status"'),
        ('aria-live="assertive"', "assertiveStatus", "assertive", 'role="alert"'),
    ):
        position = text.find(attribute)
        if position < 0:
            continue
        opening = _opening_tag_bounds(text, position)
        if opening is None:
            found.append(f"工具清单 {label} 状态区缺少开始标签")
            continue
        tag = text[opening[0]:opening[1]]
        if "key=" in tag:
            found.append(f"工具清单 {label} 状态区不得按状态重建")
        if 'aria-atomic="true"' not in tag:
            found.append(f"工具清单 {label} 状态区缺少原子播报")
        if role not in tag:
            found.append(f"工具清单 {label} 状态区缺少固定角色")
        closing = text.find("</p>", opening[1])
        if closing < 0:
            found.append(f"工具清单 {label} 状态区缺少结束标签")
            continue
        expected = "{" + variable + "}</p>"
        if text[opening[1]:opening[1] + len(expected)] != expected:
            found.append(f"工具清单 {label} 状态区必须直接渲染 {variable} 文案")
        status_block = text[opening[0]:closing + len("</p>")]
        if any(token in status_block for token in ("data-tool-catalog-refresh", "onRefresh", "triggerRefresh")):
            found.append("工具清单重新读取按钮必须留在状态播报区之外")
    for phrase in (
        "正在读取工具清单",
        "工具清单读取失败",
        "内核当前没有声明可用工具",
        "浏览器预览未连接工具",
        "连接尚未就绪，暂时无法读取工具清单",
        "工具清单为空。",
    ):
        if text.count(phrase) != 1:
            found.append(f"工具清单文案必须且只能出现一次：{phrase}")
    if "读取没有完成，不代表内核没有可用工具。" not in text:
        found.append("工具清单错误文案必须说明读取失败不代表内核没有可用工具")
    return found


def _tool_list_problems(text: str) -> list[str]:
    found: list[str] = []
    if "dangerouslySetInnerHTML" in text:
        found.append("工具清单不得使用原始 HTML 注入")
    for fragment, message in (
        ('{hasTools && <div role="list" aria-label="已连接工具"', "工具清单列表缺少列表语义或可访问名称"),
        ('role="listitem"', "工具条目必须声明 listitem"),
        ("key={tool.name}", "工具条目必须以名称为稳定 key"),
        ("data-tool-name={tool.name}", "工具条目缺少名称标记"),
        ('{tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"}', "工具权限徽标必须区分只读、逐次授权与可写"),
        ('{tool.executionMode === "sequential" ? "串行" : "并行"}', "工具执行模式必须区分串行与并行"),
        ("{tool.description}", "工具描述必须以文本渲染"),
    ):
        if fragment not in text:
            found.append(message)
    if text.count('role="listitem"') != 1:
        found.append("工具条目模板必须且只能声明一次 listitem")
    return found


def _task_mode_menu_problems(text: str) -> list[str]:
    found: list[str] = []
    label = 'aria-label={`任务模式：${preview ? mode.name : "Agent"}`}'
    if text.count(label) != 1:
        found.append("输入区任务模式触发按钮必须且只能以动态可访问名称暴露当前模式")
    elif 'aria-label="任务模式"' in text:
        found.append("输入区任务模式触发按钮不得使用不含当前模式的固定可访问名称")

    trigger_start = text.rfind("<button", 0, text.find(label))
    trigger_end = text.find("</button>", text.find(label))
    if trigger_start < 0 or trigger_end < 0:
        found.append("输入区任务模式触发按钮缺少开始标签")
    else:
        opening = text[trigger_start:trigger_end]
        for attribute, message in (
            ('type="button"', "输入区任务模式触发按钮缺少 type=button"),
            ('aria-haspopup="menu"', "输入区任务模式触发按钮缺少 menu 弹层语义"),
            ('aria-expanded={menu === "mode"}', "输入区任务模式展开状态未绑定当前菜单"),
            ('onClick={() => toggleMenu("mode")}', "输入区任务模式触发按钮未打开任务模式菜单"),
        ):
            if attribute not in opening:
                found.append(message)

    menu_marker = '<Popover open={menu === "mode"}'
    if text.count(menu_marker) != 1:
        found.append("输入区任务模式菜单必须且只能出现一次")
        return found
    menu_start = text.find(menu_marker)
    menu_end = text.find("</Popover>", menu_start)
    if menu_end < 0:
        found.append("输入区任务模式菜单缺少结束标签")
        return found
    menu = text[menu_start:menu_end]
    for fragment, message in (
        ('label="任务模式"', "输入区任务模式菜单缺少可访问名称"),
        ('role="menuitemradio"', "输入区任务模式选项必须使用 menuitemradio"),
        ('aria-checked={(preview ? currentMode : "agent") === item.id}', "输入区任务模式选项必须同步当前选中态"),
        ('disabled={(!preview && item.id !== "agent") || !onModeChange}', "输入区任务模式必须保留已支持模式的键盘可操作条件"),
        ('onClick={() => { onModeChange?.(item.id); setMenu(null); focusInput(); }}', "输入区任务模式选择后必须切换模式、关闭菜单并归还输入焦点"),
    ):
        if fragment not in menu:
            found.append(message)
    return found


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：" + fragment for fragment in fragments if fragment not in text]


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"工作区空状态变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"工作区空状态变化 {label}：未检出")
    return 1


def _check_behaviors() -> int:
    sample = (
        '<div className="page-empty-note page-empty-action" data-recents-empty="no-match">'
        '<p>没有找到匹配的聊天。</p>'
        '<button type="button" onClick={clearRecentsFilter}>清空筛选</button></div>\n'
        '<div className="page-empty recent-empty" data-recents-empty="none"><h2>还没有聊天</h2>'
        '<button className="subtle-button" onClick={onNewTask}>开始一个任务</button></div>\n'
        '<div className="page-empty recent-empty" data-recents-empty="archived"><h2>所有聊天都已归档</h2>'
        '<p>{archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}</p>'
        '<button className="subtle-button" onClick={onNewTask}>开始一个任务</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-match">'
        '<p>没有匹配的文件或来源。</p>'
        '<button type="button" onClick={clearLibraryFilter}>清空筛选</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-file-match">'
        '<p>没有匹配的文件。</p>'
        '<button type="button" onClick={clearLibraryFilter}>清空筛选</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-source-match">'
        '<p>没有匹配的来源。</p>'
        '<button type="button" onClick={clearLibraryFilter}>清空筛选</button></div>\n'
    )
    tool_sample = (
        'import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";\n'
        'import "../styles/connected-tools.css";\n'
        'export function ConnectedToolsSection({ tools, state, error = "", preview = false, onRefresh, headingRef }: ConnectedToolsSectionProps) {\n'
        'const loading = state === "loading";\n'
        'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));\n'
        "const hasTools = tools.length > 0;\n"
        'const status = state === "loading"\n'
        '  ? "正在读取工具清单…"\n'
        '  : state === "error"\n'
        '    ? `工具清单读取失败${error ? `：${error}` : ""}。读取没有完成，不代表内核没有可用工具。`\n'
        '    : state === "empty"\n'
        '      ? "内核当前没有声明可用工具。"\n'
        '      : state === "unavailable"\n'
        '        ? preview ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。" : "连接尚未就绪，暂时无法读取工具清单。"\n'
        '        : hasTools ? "" : "工具清单为空。";\n'
        'const politeStatus = state === "error" ? "" : status;\n'
        'const assertiveStatus = state === "error" ? status : "";\n'
        'const statusClass = `connected-tools-status${hasTools ? " connected-tools-status--with-tools" : ""}`;\n'
        'const triggerRefresh = () => {\n'
        '  if (loading || restoreFocus.current !== null) return;\n'
        '  restoreFocus.current = "wait";\n'
        '  onRefresh?.();\n'
        '};\n'
        'return <section aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section>\n'
        '<div className="connected-tools-head">\n'
        '<h2 id="connected-tools-heading" className="page-section-title connected-tools-heading" ref={setHeading} tabIndex={-1}>已连接工具 <span>{state === "ready" || state === "empty" ? tools.length : "—"}</span></h2>\n'
        '{refreshAvailable && <button type="button" className="subtle-button" aria-label="重新读取工具清单" aria-busy={loading || undefined} data-tool-catalog-refresh ref={refresh} disabled={loading} onClick={triggerRefresh}>{loading ? "正在读取…" : "重新读取"}</button>}\n'
        '</div>\n'
        '<p role="status" aria-live="polite" aria-atomic="true" data-tool-catalog-state={state} className={`${statusClass}${politeStatus ? "" : " connected-tools-status--empty"}`}>{politeStatus}</p>\n'
        '<p role="alert" aria-live="assertive" aria-atomic="true" data-tool-catalog-alert className={`${statusClass} connected-tools-status--error${assertiveStatus ? "" : " connected-tools-status--empty"}`}>{assertiveStatus}</p>\n'
        '{hasTools && <div role="list" aria-label="已连接工具" className="connected-tools-list">\n'
        '{tools.map(tool => <article role="listitem" key={tool.name} data-tool-name={tool.name} className="connected-tools-card">\n'
        '<div className="connected-tools-card-head"><strong className="connected-tools-name">{tool.name}</strong>'
        '<span className={`connected-tools-badge ${tool.requiresApproval || !tool.readOnly ? "connected-tools-badge--guarded" : "connected-tools-badge--readonly"}`}>{tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"}</span></div>\n'
        '{tool.description && <p className="connected-tools-description">{tool.description}</p>}\n'
        '{tool.executionMode && <div className="connected-tools-mode"><span className="connected-tools-badge">{tool.executionMode === "sequential" ? "串行" : "并行"}</span></div>}\n'
        '</article>)}\n'
        '</div>}\n'
        '</section>;\n'
        '}\n'
    )
    checked = 0
    checked += _expect_value(len(_problems(sample)), 0, "干净样本")
    checked += _expect_value(
        len(_problems(sample.replace('>清空筛选</button></div>\n<div className="page-empty recent-empty"',
                                      '></button></div>\n<div className="page-empty recent-empty"'))),
        1, "缺少最近聊天清空按钮")
    checked += _expect_value(
        len(_problems(sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setFile(null)}'))),
        1, "最近聊天清空按钮用错设置函数")
    checked += _expect_value(
        len(_problems(sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setQuery("")}'))),
        1, "最近聊天清空按钮绕过焦点恢复处理器")
    checked += _expect_value(
        len(_problems(sample.replace(' onClick={onNewTask}', ''))), 2, "最近聊天空态缺少开始入口")
    checked += _expect_value(
        len(_problems(sample.replace('data-library-empty="no-match"', 'data-library-empty="none"'))),
        1, "缺少资料库空状态标记")
    checked += _expect_value(
        len(_problems(sample.replace(' data-library-empty="no-match"', ''))), 1, "资料库标记被删除")
    checked += _expect_value(
        len(_problems(sample.replace(
            '<p>没有匹配的文件。</p><button type="button" onClick={clearLibraryFilter}>清空筛选</button>',
            '<p>没有匹配的文件。</p>'))),
        1, "资料库文件无匹配缺少清空筛选")
    checked += _expect_value(
        len(_problems(sample.replace(
            '<p>没有匹配的来源。</p><button type="button" onClick={clearLibraryFilter}>清空筛选</button>',
            '<p>没有匹配的来源。</p><button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button>'))),
        1, "资料库来源无匹配绕过焦点恢复处理器")
    checked += _expect_value(
        len(_problems(sample.replace('onClick={clearLibraryFilter}', 'onClick={() => setLibraryQuery("")}'))),
        3, "资料库空态清空入口绕过焦点恢复处理器")
    checked += _expect_value(len(_tool_problems(tool_sample)), 0, "干净工具重试")
    checked += _expect_value(len(_tool_live_problems(tool_sample)), 0, "干净工具状态播报")
    checked += _expect_value(len(_tool_list_problems(tool_sample)), 0, "干净工具列表")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace("{refreshAvailable && <button", "{false && <button")),
        "工具重试按钮消失")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace("onRefresh && !preview && ", "onRefresh && ")),
        "工具重试绕过预览判断")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace(' || state === "empty"', "")),
        "工具重试缺少空态入口")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace(' || loading', "")),
        "工具重试缺少读取中状态")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace("data-tool-catalog-refresh ", "")),
        "工具重试缺少读取标记")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace(" disabled={loading}", "")),
        "工具重试读取期间未禁用")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace(" aria-busy={loading || undefined} data-tool-catalog-refresh", " data-tool-catalog-refresh")),
        "工具重试按钮缺少 aria-busy")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace("if (loading || restoreFocus.current !== null) return;\n", "")),
        "工具重试缺少防重入")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace(
            'restoreFocus.current = "wait";\n  onRefresh?.();',
            "onRefresh?.();")),
        "工具重试未记录焦点回执")
    checked += _expect_detected(
        _tool_problems(tool_sample.replace('{loading ? "正在读取…" : "重新读取"}', "重新读取")),
        "工具重试读取期间缺少读取中文案")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            '<p role="status" aria-live="polite" aria-atomic="true" data-tool-catalog-state={state} className={`${statusClass}${politeStatus ? "" : " connected-tools-status--empty"}`}>{politeStatus}</p>',
            '{politeStatus && <p role="status" aria-live="polite" aria-atomic="true" data-tool-catalog-state={state} className={`${statusClass}${politeStatus ? "" : " connected-tools-status--empty"}`}>{politeStatus}</p>}')),
        "工具状态区条件挂载")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace('role="alert"', 'role={state === "error" ? "alert" : "status"}')),
        "工具错误态丢失 alert")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            'aria-live="assertive"', 'aria-live={state === "error" ? "assertive" : "polite"}')),
        "工具错误态播报级别不随状态变化")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(' aria-atomic="true"', "", 1)),
        "工具状态区缺少原子播报")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(" data-tool-catalog-state={state}", "")),
        "工具状态区缺少状态标记")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(" data-tool-catalog-alert", "")),
        "工具状态区缺少错误区标记")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            'const politeStatus = state === "error" ? "" : status;', "const politeStatus = status;")),
        "工具错误文案进入 polite 区")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            'const assertiveStatus = state === "error" ? status : "";', "const assertiveStatus = status;")),
        "工具错误态未清空 assertive 区")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            "读取没有完成，不代表内核没有可用工具。", "内核没有可用工具。")),
        "工具错误文案误称没有工具")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace('? "正在读取工具清单…"', '? ""')),
        "工具状态区缺少加载播报")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace('? "内核当前没有声明可用工具。"', '? ""')),
        "工具状态区缺少空态播报")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            ">{politeStatus}</p>", ">{politeStatus}<span>工具清单读取失败</span></p>")),
        "工具错误文案在状态区外重复")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            'data-tool-catalog-state={state}', 'data-tool-catalog-state={state} key="tool-status"')),
        "工具状态区按状态重建")
    checked += _expect_detected(
        _tool_live_problems(tool_sample.replace(
            ">{politeStatus}</p>", ">{politeStatus}<button data-tool-catalog-refresh>重新读取</button></p>")),
        "工具重试按钮进入播报区")
    checked += _expect_detected(
        _tool_list_problems(tool_sample.replace(
            '{tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"}',
            '{tool.requiresApproval ? "需要授权" : tool.readOnly ? "只读" : "可写"}')),
        "工具权限徽标未区分逐次授权")
    checked += _expect_detected(
        _tool_list_problems(tool_sample.replace(' role="list" aria-label="已连接工具"', ' role="list"')),
        "工具列表缺少可访问名称")
    checked += _expect_detected(
        _tool_list_problems(tool_sample.replace(" data-tool-name={tool.name}", "")),
        "工具条目缺少名称标记")
    checked += _expect_detected(
        _tool_list_problems(tool_sample.replace(
            "{tool.description}", "<span dangerouslySetInnerHTML={{ __html: tool.description }} />")),
        "工具描述使用原始 HTML")
    checked += _expect_detected(
        _tool_list_problems(tool_sample.replace(' role="listitem"', "")),
        "工具条目缺少 listitem 语义")
    archive_sample = (
        'import { archivedRecentsNotice } from "../data/recentsArchivedNotice";\n'
        "const archivedCount = folders.flatMap(folder => folder.sessions)"
        ".filter(session => session.archived === true).length;\n"
        "const notice = archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: true });\n"
        "const emptyNotice = archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false });"
    )
    checked += _expect_value(
        len(_fragment_problems(archive_sample, RECENTS_ARCHIVE_FRAGMENTS, "归档提示")), 0, "干净归档提示")
    checked += _expect_value(
        len(_fragment_problems(archive_sample.replace("sidebarVisible: archivedSidebarVisible, filtered: false", "sidebarVisible: true, filtered: false"),
                              RECENTS_ARCHIVE_FRAGMENTS, "归档提示")),
        1, "归档提示绕开显示状态")
    primitive_sample = 'import type { ReactNode, Ref } from "react";\nexport function Sample() { return <div />; }'
    checked += _expect_value(len(_primitive_problems(primitive_sample)), 0, "干净工作区基础组件")
    checked += _expect_detected(
        _primitive_problems(primitive_sample + "\nconst [value] = useState(0);"),
        "工作区基础组件引入状态 hook")
    checked += _expect_detected(
        _primitive_problems(primitive_sample + "\nsetInterval(() => {}, 1_000);"),
        "工作区基础组件创建定时器")
    checked += _expect_detected(
        _primitive_problems(primitive_sample + '\nfetch("/api");'),
        "工作区基础组件发起网络请求")
    checked += _expect_detected(
        _primitive_problems(primitive_sample + '\nlocalStorage.getItem("key");'),
        "工作区基础组件读写存储")
    reveal_sample = (
        "const archivedReveal = useRef(false);\n"
        "const hiddenReveal = useRef(false);\n"
        '<EmptyState className="page-empty recent-empty" data-recents-empty="archived" title="所有聊天都已归档" '
        'headingRef={archivedHeading} headingTabIndex={-1} '
        'description={archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}>'
        '{archivedSidebarVisible ? null : <button type="button" className="subtle-button" '
        'onClick={() => { archivedReveal.current = true; onShowArchived(); }}>在侧栏显示已归档</button>}'
        '{archivedSidebarVisible && archivedVisibleCount === 0 ? <button type="button" className="subtle-button" '
        'onClick={() => { hiddenReveal.current = true; onShowHidden(); }}>显示已隐藏的聊天</button> : null}\n'
        '</EmptyState>\n'
        "archivedHeading.current?.focus();\n"
        "}, [archivedVisibleCount]);"
    )
    checked += _expect_value(
        len(_fragment_problems(reveal_sample, ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")), 0, "干净归档分组入口")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("{archivedSidebarVisible ? null : <button", "<button"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少显示条件")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("{archivedSidebarVisible && archivedVisibleCount === 0 ? <button", "<button"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "隐藏入口缺少显示条件")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("}, [archivedVisibleCount]);", ""),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "隐藏入口缺少焦点恢复")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("headingRef={archivedHeading} headingTabIndex={-1}", "headingTabIndex={-1}"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少焦点落点")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("archivedReveal.current = true; onShowArchived();", "onShowArchived();"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口未记录点击来源")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("archivedHeading.current?.focus();", ""),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少焦点恢复")
    search_sample = (
        '<div className="page-search">{query && <button type="button" className="search-clear" '
        'data-recents-search-clear aria-label="清除最近聊天筛选" onClick={clearRecentsFilter}>'
        '<IconClose size={14} /></button>}</div>\n'
        '<div className="page-search">{libraryQuery && <button type="button" className="search-clear" '
        'data-library-search-clear aria-label="清除资料筛选" onClick={clearLibraryFilter}>'
        '<IconClose size={14} /></button>}</div>'
    )
    checked += _expect_value(
        len(_fragment_problems(search_sample, SEARCH_CLEAR_FRAGMENTS, "搜索清除")), 0, "干净搜索清除")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace("data-recents-search-clear ", ""),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "最近聊天搜索缺少清除按钮")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace('aria-label="清除资料筛选"', 'aria-label="清除筛选"'),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "资料搜索清除按钮文案不清")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setQuery("")}'),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "最近聊天搜索清除绕过焦点恢复处理器")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace('onClick={clearLibraryFilter}', 'onClick={() => setLibraryQuery("")}'),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "资料搜索清除绕过焦点恢复处理器")
    library_focus_sample = (
        "const librarySearch = useRef<HTMLInputElement>(null);\n"
        'const clearLibraryFilter = () => { setLibraryQuery(""); librarySearch.current?.focus(); };\n'
        '<input ref={librarySearch} aria-label="筛选资料" />'
    )
    checked += _expect_value(
        len(_fragment_problems(library_focus_sample, LIBRARY_CLEAR_FOCUS_FRAGMENTS, "资料库清除焦点")),
        0, "干净资料库清除焦点")
    checked += _expect_value(
        len(_fragment_problems(library_focus_sample.replace("ref={librarySearch} ", ""),
                              LIBRARY_CLEAR_FOCUS_FRAGMENTS, "资料库清除焦点")),
        1, "资料库搜索框缺少焦点引用")
    checked += _expect_value(
        len(_fragment_problems(library_focus_sample.replace("librarySearch.current?.focus(); ", ""),
                              LIBRARY_CLEAR_FOCUS_FRAGMENTS, "资料库清除焦点")),
        1, "资料库清除处理器缺少焦点恢复")
    checked += _expect_value(
        len(_fragment_problems(library_focus_sample.replace("librarySearch.current?.focus();", "recentsSearch.current?.focus();"),
                              LIBRARY_CLEAR_FOCUS_FRAGMENTS, "资料库清除焦点")),
        1, "资料库清除处理器聚焦错误搜索框")
    mode_menu_sample = (
        '<button type="button" aria-label={`任务模式：${preview ? mode.name : "Agent"}`} title="选择任务模式" '
        'aria-haspopup="menu" aria-expanded={menu === "mode"} onClick={() => toggleMenu("mode")}>Agent</button>'
        '<Popover open={menu === "mode"} onClose={() => setMenu(null)} above label="任务模式" className="composer-action-menu composer-mode-menu">'
        '{MODES.map(item => <button type="button" role="menuitemradio" '
        'aria-checked={(preview ? currentMode : "agent") === item.id} key={item.id} '
        'disabled={(!preview && item.id !== "agent") || !onModeChange} '
        'onClick={() => { onModeChange?.(item.id); setMenu(null); focusInput(); }}>{item.name}</button>)}'
        '</Popover>'
    )
    checked += _expect_value(len(_task_mode_menu_problems(mode_menu_sample)), 0, "干净输入区任务模式")
    checked += _expect_value(
        len(_task_mode_menu_problems(mode_menu_sample.replace(
            'aria-label={`任务模式：${preview ? mode.name : "Agent"}`}', 'aria-label="任务模式"'))),
        2, "输入区任务模式可访问名称不含当前状态")
    checked += _expect_value(
        len(_task_mode_menu_problems(mode_menu_sample.replace('aria-haspopup="menu" ', ''))),
        1, "输入区任务模式缺少 menu 弹层语义")
    checked += _expect_value(
        len(_task_mode_menu_problems(mode_menu_sample.replace(
            'aria-checked={(preview ? currentMode : "agent") === item.id}', 'aria-checked={item.id === "plan"}'))),
        1, "输入区任务模式选中态绑定错误")
    checked += _expect_value(
        len(_task_mode_menu_problems(mode_menu_sample.replace(
            'onClick={() => { onModeChange?.(item.id); setMenu(null); focusInput(); }}',
            'onClick={() => { onModeChange?.(item.id); }}'))),
        1, "输入区任务模式选择后未关闭菜单或归还输入焦点")
    checked += _expect_value(
        len(_task_mode_menu_problems(mode_menu_sample.replace(
            'disabled={(!preview && item.id !== "agent") || !onModeChange}',
            'disabled={!onModeChange}'))),
        1, "输入区任务模式未保留不支持模式的禁用条件")
    return checked


def _check_recents_notice_behaviors() -> int:
    source = _read(RECENTS_NOTICE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        rewritten = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        if 'from "./shared.ts"' not in rewritten:
            raise ValueError(f"{RECENTS_NOTICE} 的共享导入已变化，需要更新改写")
        (folder / "recentsArchivedNotice.ts").write_text(rewritten, encoding="utf-8")
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(RECENTS_NOTICE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("最近聊天归档提示行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_RECENTS_NOTICE}" not in result.stdout:
        raise ValueError(f"最近聊天归档提示行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_RECENTS_NOTICE


def _check_composer_ax() -> int:
    node = shutil.which("node")
    vite = ROOT / "node_modules/vite/bin/vite.js"
    electron = ROOT / "node_modules/electron/cli.js"
    if node is None or not vite.is_file() or not electron.is_file():
        print("任务模式真实 DOM/AX 探针跳过：未安装 Node、Vite 或 Electron 运行时")
        return 0
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print("任务模式真实 DOM/AX 探针跳过：Linux 无图形显示")
        return 0

    probe_parent = ROOT / ".local-tests"
    probe_parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="composer-ax-", dir=probe_parent) as directory:
        folder = Path(directory)
        source = folder / "src"
        source.mkdir()
        composer_import = os.path.relpath(ROOT / COMPOSER, source).replace(os.sep, "/")
        replica_import = os.path.relpath(ROOT / REPLICA, source).replace(os.sep, "/")
        (folder / "index.html").write_text(COMPOSER_AX_INDEX, encoding="utf-8")
        (source / "main.tsx").write_text(
            'import { createRoot } from "react-dom/client";\n'
            f'import {{ Composer }} from "{composer_import}";\n'
            f'import "{replica_import}";\n\n'
            'const root = document.getElementById("root");\n'
            'if (!root) throw new Error("missing root");\n'
            "createRoot(root).render(\n"
            '  <main style={{ width: 760, padding: 32 }}>\n'
            "    <Composer\n"
            '      value=""\n'
            "      onChange={() => {}}\n"
            "      onSend={async () => true}\n"
            "      preview={false}\n"
            '      currentMode="agent"\n'
            "      onModeChange={() => {}}\n"
            "    />\n"
            "  </main>,\n"
            ");\n",
            encoding="utf-8",
        )
        (folder / "electron-probe.cjs").write_text(COMPOSER_AX_PROBE_SCRIPT, encoding="utf-8")

        build = subprocess.run(
            [node, str(vite), "build", str(folder), "--base", "./", "--emptyOutDir", "--logLevel", "error"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if build.returncode != 0:
            detail = (build.stderr or build.stdout).strip()
            raise ValueError("真实 Composer DOM/AX 探针构建失败：" + detail[-1000:])

        environment = os.environ.copy()
        environment.pop("ELECTRON_RUN_AS_NODE", None)
        environment["ELECTRON_DISABLE_SECURITY_WARNINGS"] = "true"
        stdout_path = folder / "electron.stdout"
        stderr_path = folder / "electron.stderr"
        with stdout_path.open("w+", encoding="utf-8") as stdout, stderr_path.open("w+", encoding="utf-8") as stderr:
            result = subprocess.run(
                [node, str(electron), str(folder / "electron-probe.cjs")],
                cwd=ROOT,
                env=environment,
                stdout=stdout,
                stderr=stderr,
                text=True,
                timeout=120,
            )
            stdout.seek(0)
            stderr.seek(0)
            result_stdout = stdout.read()
            result_stderr = stderr.read()
    if result.returncode != 0:
        detail = (result_stderr or result_stdout).strip()
        raise ValueError("真实 Composer DOM/AX 探针失败：" + detail[-1000:])
    match = re.search(r"PASS (\d+)", result_stdout)
    if match is None or int(match.group(1)) != EXPECTED_COMPOSER_AX:
        raise ValueError(f"真实 Composer DOM/AX 探针数量不符：{result_stdout.strip()}")
    print(f"任务模式真实 DOM/AX：{EXPECTED_COMPOSER_AX} 项通过")
    return EXPECTED_COMPOSER_AX


def _check_documentation(structure: int, behavior: int) -> int:
    docs = _read(DOCS)
    heading = "### `check_workspace_empty_states.py`"
    if heading not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_empty_states.py")
    section = docs[docs.index(heading) + len(heading):]
    following = section.find("\n### ")
    if following >= 0:
        section = section[:following]
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in section:
        raise ValueError(f"{DOCS} 需在 check_workspace_empty_states.py 小节说明检查 {structure} 项结构、{behavior} 项行为")
    return 2


def check_workspace_empty_states() -> tuple[int, int]:
    pages = _read(PAGES)
    primitives = _read(PRIMITIVES)
    tools = _read(TOOLS)
    shell = _read(SHELL)
    composer = _read(COMPOSER)
    styles = _read(STYLES)
    primitive_styles = _read(PRIMITIVE_STYLES)
    connected_styles = _read(CONNECTED_STYLES)
    problems = _problems(pages) + _tool_problems(tools) + _tool_live_problems(tools) + _tool_list_problems(tools)
    problems += _primitive_problems(primitives)
    problems += _fragment_problems(primitives, PRIMITIVE_COMPONENT_FRAGMENTS, PRIMITIVES)
    problems += _fragment_problems(pages, PAGES_PRIMITIVE_WIRING_FRAGMENTS, PAGES)
    problems += _fragment_problems(primitive_styles, PRIMITIVE_STYLE_FRAGMENTS, PRIMITIVE_STYLES)
    problems += _task_mode_menu_problems(composer)
    problems += _fragment_problems(pages, RECENTS_ARCHIVE_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, ARCHIVED_REVEAL_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, SEARCH_CLEAR_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, RECENTS_CLEAR_FOCUS_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, LIBRARY_CLEAR_FOCUS_FRAGMENTS, PAGES)
    problems += _fragment_problems(tools, TOOL_COMPONENT_FRAGMENTS, TOOLS)
    problems += _fragment_problems(tools, TOOL_LIVE_FRAGMENTS, TOOLS)
    problems += _fragment_problems(pages, TOOL_WIRING_FRAGMENTS, PAGES)
    problems += _fragment_problems(connected_styles, TOOL_STYLE_FRAGMENTS, CONNECTED_STYLES)
    problems += _fragment_problems(composer, MODE_MENU_FRAGMENTS, COMPOSER)
    problems += _fragment_problems(shell, SHELL_FRAGMENTS, SHELL)
    problems += _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    problems += _fragment_problems(_read(RECENTS_NOTICE), RECENTS_NOTICE_FRAGMENTS, RECENTS_NOTICE)
    problems += _fragment_problems(_read(DESKTOP_GUIDE), DESKTOP_GUIDE_FRAGMENTS, DESKTOP_GUIDE)
    # 反向断言：两处归档说明都必须经文案模块选择，不能退回页面内联旁路。
    if pages.count("archivedRecentsNotice({") != 2:
        raise ValueError(f"{PAGES} 的归档说明必须同时覆盖筛选与空态两条分支")
    if "个已归档聊天不在最近聊天中显示，可在侧栏「已归档」查看。" in pages:
        raise ValueError(f"{PAGES} 的固定文案必须经 archivedRecentsNotice 选择，不能绕过分组状态")
    if "onShowHidden={() => setSidebarPreferences" in shell:
        raise ValueError(f"{SHELL} 的隐藏入口不得各写内联偏好回调")
    if pages.count("hiddenReveal.current = true") != 1:
        raise ValueError(f"{PAGES} 的隐藏入口必须记录点击来源并交回焦点")
    if pages.count("onClick={clearRecentsFilter}") != 2:
        raise ValueError(f"{PAGES} 最近聊天筛选的两个清除入口必须共用焦点恢复处理器")
    if pages.count("ref={recentsSearch}") != 1:
        raise ValueError(f"{PAGES} 最近聊天搜索框只能挂一个焦点恢复引用")
    if pages.count("onClick={clearLibraryFilter}") != 4:
        raise ValueError(f"{PAGES} 资料库搜索与三个空态的清除入口必须共用焦点恢复处理器")
    if pages.count("ref={librarySearch}") != 1:
        raise ValueError(f"{PAGES} 资料库搜索框只能挂一个焦点恢复引用")
    if 'onClick={() => setLibraryQuery("")}' in pages:
        raise ValueError(f"{PAGES} 资料库清除入口不得绕过焦点恢复处理器")
    if "data-tool-catalog-refresh" in pages or "toolCatalogState === \"error\"" in pages or "toolHeading" in pages:
        raise ValueError(f"{PAGES} 不得保留已抽出的工具清单渲染逻辑")
    if pages.count("<EmptyState") != 7:
        raise ValueError(f"{PAGES} 的七处空态必须统一经 EmptyState 渲染")
    if '<div className="page-heading"' in pages or '<button className="recent-row"' in pages or '<div className="page-empty' in pages:
        raise ValueError(f"{PAGES} 不得保留已抽出的页头、空态或最近聊天行标记")
    for selector in (".page-heading {", ".recent-row {", ".page-empty {", ".page-empty.recent-empty {", ".page-empty-action {"):
        if selector in styles:
            raise ValueError(f"{STYLES} 不得保留已迁出的样式：{selector}")
    if problems:
        raise ValueError("工作区无障碍状态不一致：" + "；".join(problems))
    structure = len(EMPTY_STATES) * 4 + len(STYLE_FRAGMENTS) + len(TOOL_COMPONENT_FRAGMENTS) + len(TOOL_LIVE_FRAGMENTS) + len(TOOL_WIRING_FRAGMENTS) + len(TOOL_STYLE_FRAGMENTS) + len(SHELL_FRAGMENTS)
    structure += len(PRIMITIVE_COMPONENT_FRAGMENTS) + len(PAGES_PRIMITIVE_WIRING_FRAGMENTS) + len(PRIMITIVE_STYLE_FRAGMENTS)
    structure += len(RECENTS_ARCHIVE_FRAGMENTS) + len(ARCHIVED_REVEAL_FRAGMENTS) + len(DESKTOP_GUIDE_FRAGMENTS) + len(SEARCH_CLEAR_FRAGMENTS)
    structure += len(RECENTS_CLEAR_FOCUS_FRAGMENTS) + len(LIBRARY_CLEAR_FOCUS_FRAGMENTS) + len(MODE_MENU_FRAGMENTS) + len(RECENTS_NOTICE_FRAGMENTS) + 4
    behavior = _check_behaviors() + _check_recents_notice_behaviors()
    _check_composer_ax()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_empty_states()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"工作区空状态核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工作区空态一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
