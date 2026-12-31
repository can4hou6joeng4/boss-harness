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
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/workspace-pages.css"
PRIMITIVE_STYLES = "apps/desktop/src/renderer/src/styles/workspace-primitives.css"
LEGACY_STYLES = REPLICA
RECENTS_NOTICE = "apps/desktop/src/renderer/src/data/recentsArchivedNotice.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
CONNECTED_TOOLS = "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"

MARKER = re.compile(r'data-(recents|library)-empty="([a-z-]+)"')
EMPTY_STATES = (
    ("recents-none", "最近聊天无会话", ("还没有聊天", "开始一个任务", "onClick={onNewTask}")),
    ("recents-archived", "最近聊天全部归档", ("所有聊天都已归档", "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })", "开始一个任务", "onClick={onNewTask}")),
    ("recents-no-match", "最近聊天无匹配", ("没有找到匹配的聊天", "清空筛选", "onClick={clearRecentsFilter}")),
    ("library-no-match", "资料库无匹配", ("没有匹配的文件或来源", "清空筛选", "onClick={clearLibraryFilter}")),
    ("library-no-file-match", "资料库文件无匹配", ("没有匹配的文件", "清空筛选", "onClick={clearLibraryFilter}")),
    ("library-no-source-match", "资料库来源无匹配", ("没有匹配的来源", "清空筛选", "onClick={clearLibraryFilter}")),
)
TOOL_HEADING = '<h2 className="page-section-title" ref={toolHeading} tabIndex={-1}>已连接工具 '
TOOL_BUTTON = (
    '<button type="button" className="subtle-button" ref={toolRefresh} data-tool-catalog-refresh '
    'onClick={() => { toolFocus.current = "wait"; onRefreshTools?.(); }}>重新读取</button>'
)
TOOL_ERROR_BUTTON = '{toolCatalogState === "error" && onRefreshTools && !preview && ' + TOOL_BUTTON + '}'
TOOL_EMPTY_BUTTON = '{toolCatalogState === "empty" && onRefreshTools && !preview && ' + TOOL_BUTTON + '}'
TOOL_STATUS = (
    '<span aria-live="polite" aria-atomic="true">'
    '{toolCatalogState === "loading" ? "正在读取工具清单…" : toolCatalogState === "empty" ? "内核当前没有声明可用工具。" : null}'
    '</span>'
)
TOOL_ALERT = (
    '<span role="alert">'
    '{toolCatalogState === "error" ? <>工具清单读取失败{toolCatalogError ? `：${toolCatalogError}` : ""}。'
    '这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。</> : null}'
    '</span>'
)
TOOL_FALLBACK = (
    '{toolCatalogState !== "loading" && toolCatalogState !== "error" && toolCatalogState !== "empty" && '
    '<span>{preview ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。" : "连接尚未就绪，暂时无法读取工具清单。"}</span>}'
)
TOOL_LIVE_FRAGMENTS = (
    TOOL_STATUS,
    TOOL_ALERT,
    TOOL_FALLBACK,
    TOOL_ERROR_BUTTON,
    TOOL_EMPTY_BUTTON,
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
    '<Popover open={menu === "mode"} onClose={() => setMenu(null)} above label="任务模式" className="composer-action-menu composer-mode-menu composer-cpui-menu">',
    'role="menuitemradio" aria-checked={(preview ? currentMode : "agent") === item.id}',
    'disabled={(!preview && item.id !== "agent") || !onModeChange}',
    'onClick={() => { onModeChange?.(item.id); setMenu(null); focusInput(); }}',
)
STYLE_FRAGMENTS = (
    ".workspace-empty-state-surface.page-empty-action {",
    ".workspace-empty-state-surface.page-empty h2:focus-visible {",
)
PRIMITIVE_COMPONENT_FRAGMENTS = (
    'import "../styles/workspace-primitives.css";',
    "export interface PageHeaderProps {",
    "export function PageHeader(",
    'className="page-heading workspace-page-header-surface"',
    "export interface EmptyStateProps {",
    "export function EmptyState(",
    "workspace-empty-state-surface",
    "data-recents-empty={recentsEmpty}",
    "data-library-empty={libraryEmpty}",
    "<h2 ref={headingRef} tabIndex={headingTabIndex}>{title}</h2>",
    "<p>{description}</p>",
    "{children}",
)
PAGES_PRIMITIVE_WIRING_FRAGMENTS = (
    'import { EmptyState, PageHeader } from "../components/WorkspacePrimitives";',
    '<PageHeader title="最近聊天"',
    '<PageHeader title="资料库"',
    '<PageHeader title="技能与工具"',
    "headingRef={archivedHeading} headingTabIndex={-1}",
)
PRIMITIVE_STYLE_FRAGMENTS = (
    ".workspace-page-header-surface.page-heading {",
    ".workspace-empty-state-surface.page-empty {",
    ".workspace-empty-state-surface.page-empty h2:focus-visible {",
    ".workspace-empty-state-surface.page-empty-action {",
    ".recent-session-row-surface {",
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
    "transition-duration: 0.01ms",
)
LEGACY_STYLE_FRAGMENTS = (
    ".page-empty.recent-empty { min-height: 280px; }",
    ".page-tool-empty .subtle-button { margin-top: 10px; display: flex; width: fit-content; }",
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


def _tool_section(text: str) -> str:
    start = text.find(TOOL_HEADING)
    return text[start:] if start >= 0 else ""


def _tool_problems(text: str) -> list[str]:
    found: list[str] = []
    section = _tool_section(text)
    if TOOL_ERROR_BUTTON not in section:
        found.append("工具清单读取失败态缺少重新读取按钮或状态条件")
    if TOOL_EMPTY_BUTTON not in section:
        found.append("工具清单空态缺少重新读取按钮或状态条件")
    if not found and section.count("data-tool-catalog-refresh") != 2:
        found.append("工具清单错误态与空态必须各提供一个重新读取入口")
    return found


def _opening_tag_bounds(text: str, attribute_position: int) -> tuple[int, int] | None:
    start = text.rfind("<", 0, attribute_position)
    end = text.find(">", attribute_position)
    if start < 0 or end < 0:
        return None
    return start, end + 1


def _tool_live_problems(text: str) -> list[str]:
    found: list[str] = []
    section = _tool_section(text)
    wrapper = '<div className="page-tool-empty"'
    if section.count(wrapper) != 1:
        return ["工具清单必须使用唯一常驻空态容器"]
    wrapper_pos = section.find(wrapper)
    opening = _opening_tag_bounds(section, wrapper_pos + 1)
    if opening is None:
        return ["工具清单空态容器缺少开始标签"]
    body_start = opening[1]
    body_end = section.find("</div>", body_start)
    if body_end < 0:
        return ["工具清单空态容器缺少结束标签"]
    body = section[body_start:body_end]

    live = re.findall(r'aria-live="[^"]*"', section)
    roles = re.findall(r'role="(?:alert|status)"', section)
    if live != ['aria-live="polite"']:
        found.append("工具清单只能声明一次常驻 polite aria-live，错误态不得叠加 aria-live")
    if roles != ['role="alert"']:
        found.append("工具清单错误必须且只能使用一个 role=alert，加载与空态不得叠加 role")

    status_pos = body.find("<span")
    after_status = body
    if status_pos < 0 or body[:status_pos].strip():
        found.append("工具清单常驻 polite live region 必须无条件位于空态区首部")
    else:
        status_end = body.find(">", status_pos)
        status_close = body.find("</span>", status_end + 1) if status_end >= 0 else -1
        if status_end < 0 or status_close < 0:
            found.append("工具清单常驻 polite live region 缺少完整标签")
        else:
            status_open = body[status_pos:status_end + 1]
            if live == ['aria-live="polite"'] and 'aria-live="polite"' not in status_open:
                found.append('工具清单常驻状态区自身必须声明 aria-live="polite"')
            if 'aria-atomic="true"' not in status_open:
                found.append('工具清单常驻状态区必须声明 aria-atomic="true"')
            content = re.sub(r"\s+", " ", body[status_end + 1:status_close]).strip()
            expected = (
                r'^\{toolCatalogState === "loading" \? "正在读取工具清单…" : '
                r'toolCatalogState === "empty" \? "内核当前没有声明可用工具。" : (?:null|"")\}$'
            )
            if re.fullmatch(expected, content) is None:
                found.append("工具清单常驻状态区必须互斥播报加载与空态文案，其他状态保持为空")
            after_status = body[status_close + len("</span>"):]

    alert_pos = after_status.find("<span")
    rest = after_status
    if alert_pos < 0 or after_status[:alert_pos].strip():
        found.append("工具清单错误必须使用无条件常驻的 role=alert 文案节点")
    else:
        alert_end = after_status.find(">", alert_pos)
        alert_close = after_status.find("</span>", alert_end + 1) if alert_end >= 0 else -1
        if alert_end < 0 or alert_close < 0:
            found.append("工具清单错误文案节点缺少完整标签")
        else:
            alert_open = after_status[alert_pos:alert_end + 1]
            if roles == ['role="alert"'] and 'role="alert"' not in alert_open:
                found.append('工具清单错误文案自身必须声明 role="alert"')
            content = re.sub(r"\s+", " ", after_status[alert_end + 1:alert_close]).strip()
            if (
                'toolCatalogState === "error" ?' not in content
                or "工具清单读取失败" not in content
                or "toolCatalogError" not in content
                or "不代表内核没有可用工具" not in content
                or re.search(r': (?:null|"")\}$', content) is None
            ):
                found.append("工具清单错误文案节点必须仅在错误态填入可读错误说明")
            if 'toolCatalogState === "loading"' in content or 'toolCatalogState === "empty"' in content:
                found.append("工具清单错误文案节点不得混合加载或空态文案")
            rest = after_status[alert_close + len("</span>"):]

    if TOOL_FALLBACK not in rest:
        found.append("工具清单未连接提示必须位于常驻播报区之外")
    if TOOL_ERROR_BUTTON not in rest or TOOL_EMPTY_BUTTON not in rest:
        found.append("工具清单重新读取按钮必须位于播报区外，且只在错误态与空态显示")
    if rest.count("<button") != 2:
        found.append("工具清单播报区外只能保留错误态与空态两个重新读取按钮")
    for phrase in ("正在读取工具清单", "内核当前没有声明可用工具", "工具清单读取失败"):
        if section.count(phrase) > 1:
            found.append("工具清单的加载、空态或错误文案不得在播报区外重复出现")
            break
    wrapper_open = section[opening[0]:opening[1]]
    if (
        "key=" in wrapper_open
        or "key=" in body
        or re.search(r'\bkey="tool-', section) is not None
        or re.search(r"\bkey=\{[^}]*toolCatalogState", section) is not None
    ):
        found.append("工具清单播报区必须常驻，不得按状态重建 live region")
    return found


def _strip_ts_comments(text: str) -> str:
    """Remove TS/JS comments while preserving string and template literals."""
    result: list[str] = []
    index = 0
    quote = ""
    while index < len(text):
        char = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if quote:
            result.append(char)
            if char == "\\" and index + 1 < len(text):
                result.append(following)
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            result.append(char)
            index += 1
            continue
        if char == "/" and following == "/":
            index += 2
            while index < len(text) and text[index] != "\n":
                index += 1
            continue
        if char == "/" and following == "*":
            index += 2
            while index + 1 < len(text) and text[index:index + 2] != "*/":
                index += 1
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _connected_tools_component_problems(text: str) -> list[str]:
    """Validate the extracted connected-tools component contract."""
    text = _strip_ts_comments(text)
    fragments = (
        'import "../styles/connected-tools.css";',
        'className="connected-tools-surface" aria-labelledby="connected-tools-heading" aria-busy={loading || undefined} data-connected-tools-section',
        'id="connected-tools-heading"',
        'data-connected-tools-section',
        'data-tool-catalog-refresh',
        'data-tool-catalog-state={state}',
        'role="status" aria-live="polite" aria-atomic="true"',
        'role="alert" aria-live="assertive" aria-atomic="true"',
        'state === "loading"',
        'state === "error"',
        'state === "empty"',
        'state === "unavailable"',
        'const loading = state === "loading";',
        'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));',
        'const triggerRefresh = () => {',
        'if (loading || toolFocus.current !== null) return;',
        'disabled={loading}',
        'aria-busy={loading || undefined}',
        '{loading ? "正在读取…" : "重新读取"}',
        'const politeText = loading',
        '? unavailableText',
        'toolFocus.current = "wait";',
        'onRefresh?.()',
        'shouldFocusToolCatalogTarget',
        'const button = refresh.current;',
        'if (button !== null && !button.disabled)',
        'if (tools.length === 0) return;',
        'if (!shouldFocusToolCatalogTarget(heading.current !== null, idle, onTrigger)) return;',
        'heading.current?.focus();',
        'toolFocus.current = null;',
        '}, [state, tools.length]);',
        'tabIndex={-1}',
        'role="list" aria-label="已连接工具"',
        'role="listitem"',
    )
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        return [CONNECTED_TOOLS + " 缺少：" + "、".join(missing)]
    if text.count('className="connected-tools-surface"') != 1:
        return [CONNECTED_TOOLS + " 区域根标记必须唯一"]
    if text.count("data-tool-catalog-refresh") != 1:
        return [CONNECTED_TOOLS + " 刷新标记必须唯一"]
    if text.count('role="status" aria-live="polite" aria-atomic="true"') != 1 or text.count('aria-live="polite"') != 1:
        return [CONNECTED_TOOLS + " 工具清单必须保留一个常驻 polite 状态区"]
    if text.count('role="alert" aria-live="assertive" aria-atomic="true"') != 1 or text.count('aria-live="assertive"') != 1:
        return [CONNECTED_TOOLS + " 工具清单必须保留一个常驻 assertive 错误区"]
    if text.count('aria-atomic="true"') != 2:
        return [CONNECTED_TOOLS + " 状态区与错误区必须各自原子播报"]
    if any(text.count(fragment) != 1 for fragment in (
        'className="connected-tools-state connected-tools-state-polite"',
        'className="connected-tools-state connected-tools-state-error"',
    )) or "connected-tools-state-unavailable" in text:
        return [CONNECTED_TOOLS + " 状态区必须只保留常驻 polite 与常驻 alert 两个节点"]
    if text.count("aria-busy={loading || undefined}") != 2:
        return [CONNECTED_TOOLS + " 区域与刷新按钮必须同时标注 aria-busy"]
    if text.count("disabled={loading}") != 1:
        return [CONNECTED_TOOLS + " 读取期间刷新按钮必须保持挂载并禁用"]
    if text.count("if (loading || toolFocus.current !== null) return;") != 1:
        return [CONNECTED_TOOLS + " 刷新按钮必须防止同一周期重复触发"]
    if text.count(
        'tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"'
    ) != 1 or text.count(
        'tool.requiresApproval ? "逐次授权" : tool.readOnly ? "只读" : "可写"'
    ) != 1:
        return [CONNECTED_TOOLS + " 权限徽标必须先展示审批再展示只读"]
    for message in (
        "正在读取工具清单…",
        "内核当前没有声明可用工具。",
        "浏览器预览未连接工具。启动桌面端后显示实际工具清单。",
        "连接尚未就绪，暂时无法读取工具清单。",
        "这只表示读取没有完成，不代表内核没有可用工具",
    ):
        if text.count(message) != 1:
            return [CONNECTED_TOOLS + " 状态文案必须恰好出现一次：" + message]
    if "dangerouslySetInnerHTML" in text or "innerHTML" in text or "outerHTML" in text or "insertAdjacentHTML" in text:
        return [CONNECTED_TOOLS + " 不得引入危险 HTML"]
    if "window.boss" in text or "window.require" in text or "ipcRenderer" in text or "fetch(" in text:
        return [CONNECTED_TOOLS + " 不得引入危险 HTML 或额外运行时能力"]
    return []


def _connected_tools_contract_behaviors(component: str) -> int:
    if _connected_tools_component_problems(component):
        raise ValueError(CONNECTED_TOOLS + " 干净样本未通过组件契约")
    mutations = (
        (component.replace(" || loading)", ")"), "loading 期间卸载刷新按钮"),
        (component.replace("disabled={loading}", ""), "移除 loading 禁用"),
        (component.replace('aria-live="assertive"', 'aria-live="polite"'), "错误区退回 polite"),
        (component.replace('role="status" ', ""), "移除常驻 status 角色"),
        (component.replace("if (loading || toolFocus.current !== null) return;", ""), "移除防重入守卫"),
        (component.replace(
            'tool.requiresApproval ? "requires-approval" : tool.readOnly ? "is-read-only" : "is-writable"',
            'tool.readOnly ? "is-read-only" : tool.requiresApproval ? "requires-approval" : "is-writable"',
        ), "权限徽标退回只读优先"),
        (component.replace("</section>", '<span className="connected-tools-state connected-tools-state-unavailable">x</span></section>'),
         "unavailable 文案留在常驻区之外"),
    )
    for mutated, label in mutations:
        if mutated == component:
            raise ValueError(f"工具区变异未生效：{label}")
        if not _connected_tools_component_problems(mutated):
            raise ValueError(f"工具区变异未被拒绝：{label}")
    return len(mutations)


def _connected_tools_wiring_problems(pages: str) -> list[str]:
    """Validate the extracted component is wired to real catalog state and callbacks."""
    pages = _strip_ts_comments(pages)
    if re.search(r"\{\s*false\s*&&\s*<ConnectedToolsSection\b", pages):
        return [PAGES + " 已连接工具组件不得位于恒假分支"]
    if re.search(r"\btrue\s*\?\s*<ConnectedToolsSection\b", pages):
        return [PAGES + " 已连接工具组件不得位于恒真条件表达式"]
    required = (
        'import { ConnectedToolsSection } from "../components/ConnectedToolsSection";',
        "<ConnectedToolsSection tools={tools} state={toolCatalogState} error={toolCatalogError} preview={preview} onRefresh={onRefreshTools} />",
    )
    missing = [fragment for fragment in required if fragment not in pages]
    if missing:
        return [PAGES + " 缺少已连接工具组件接线：" + "、".join(missing)]
    if "page-tool-empty" in pages:
        return [PAGES + " 不得保留旧的内联工具空态"]
    return []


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
        ("useClipboardCopy", "不得直接接入剪贴板 hook"),
        ("harnessBridge", "不得接入内核桥"),
        ("api.request", "不得发起 RPC 请求"),
        ("dangerouslySetInnerHTML", "不得写入原始 HTML"),
    ):
        if token in text:
            found.append("工作区基础组件" + message)
    return found


def _primitive_wiring_problems(pages: str) -> list[str]:
    found: list[str] = []
    if pages.count("<EmptyState ") != 7:
        found.append("WorkspacePages 必须以 EmptyState 承接七处空态")
    if pages.count("<PageHeader ") != 3:
        found.append("WorkspacePages 必须以 PageHeader 承接三页标题")
    if '<div className="page-heading"' in pages or '<div className="page-empty' in pages:
        found.append("WorkspacePages 不得保留内联标题区或通用空态 DOM")
    return found


def _primitive_style_problems(styles: str, primitive_styles: str) -> list[str]:
    found: list[str] = []
    if re.search(r"(?m)^\s*\.workspace-pages-surface\s+\.page-heading\b", styles):
        found.append("workspace-pages.css 不得保留已迁出的标题区规则")
    if re.search(r"(?m)^\s*\.workspace-pages-surface\s+\.page-empty(?=$|[\s{,:])", styles):
        found.append("workspace-pages.css 不得保留已迁出的通用空态规则")
    found.extend(_fragment_problems(primitive_styles, PRIMITIVE_STYLE_FRAGMENTS, PRIMITIVE_STYLES))
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"工作区空状态变化 {label}：期望 {expected!r}，实际 {actual!r}")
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
        TOOL_HEADING
        + '<span>{toolCatalogState === "ready" ? tools.length : "—"}</span></h2>'
        + '<div className="page-tool-empty">'
        + TOOL_STATUS
        + TOOL_ALERT
        + TOOL_FALLBACK
        + TOOL_ERROR_BUTTON
        + TOOL_EMPTY_BUTTON
        + "</div>"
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
    checked += _expect_value(len(_tool_problems(tool_sample)), 0, "干净工具样本")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(TOOL_ERROR_BUTTON, ""))),
        1, "工具清单读取失败缺少重新读取")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(TOOL_EMPTY_BUTTON, ""))),
        1, "工具清单空态缺少重新读取")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(TOOL_ERROR_BUTTON, TOOL_ERROR_BUTTON + TOOL_ERROR_BUTTON))),
        1, "工具清单错误态重复重新读取")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(
            TOOL_ERROR_BUTTON, TOOL_ERROR_BUTTON.replace("!preview && ", "")))),
        1, "工具清单错误态重试绕过预览判断")
    checked += _expect_value(len(_tool_live_problems(tool_sample)), 0, "干净工具 live region")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace('aria-live="polite" ', ""))),
        1, "工具清单缺少常驻 polite 播报")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace('aria-live="polite"', 'aria-live="assertive"'))),
        1, "工具清单状态区使用错误播报级别")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<span role="alert">', '<span role="alert" aria-live="polite">'))),
        1, "工具清单错误态叠加 aria-live 重复播报")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<div className="page-tool-empty">', '<div className="page-tool-empty" aria-live="polite">'))),
        1, "工具清单常驻容器重复声明 aria-live")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(' aria-atomic="true"', ""))),
        1, "工具清单状态区缺少原子播报")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<div className="page-tool-empty">', '<div className="page-tool-empty" aria-live="polite">')
            .replace('aria-live="polite" aria-atomic="true"', 'aria-atomic="true"'))),
        1, "工具清单 aria-live 未挂在常驻状态区上")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace('<span role="alert">', '<span>'))),
        1, "工具清单错误态缺少 alert")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace('<span role="alert">', '<span role="status">'))),
        1, "工具清单错误态误用 status")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<span aria-live="polite"', '<span role="status" aria-live="polite"'))),
        1, "工具清单加载与空态叠加 status 角色")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<div className="page-tool-empty">', '<div className="page-tool-empty" role="alert">')
            .replace('<span role="alert">', '<span>'))),
        1, "工具清单 role=alert 未挂在错误文案上")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '{toolCatalogState === "loading" ? "正在读取工具清单…" : toolCatalogState === "empty" ? "内核当前没有声明可用工具。" : null}',
            '{toolCatalogState === "loading" ? "正在读取工具清单…" : null}'))),
        1, "工具清单状态区缺少空态播报")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            TOOL_ALERT + TOOL_FALLBACK + TOOL_ERROR_BUTTON,
            TOOL_ALERT.replace("</span>", TOOL_ERROR_BUTTON + "</span>") + TOOL_FALLBACK))),
        3, "工具清单把按钮包进 alert")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            TOOL_STATUS + TOOL_ALERT + TOOL_FALLBACK + TOOL_ERROR_BUTTON,
            TOOL_STATUS.replace("</span>", TOOL_ERROR_BUTTON + "</span>") + TOOL_ALERT + TOOL_FALLBACK))),
        3, "工具清单把按钮包进 live region")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '{toolCatalogState === "error" ? <>工具清单读取失败{toolCatalogError ? `：${toolCatalogError}` : ""}。这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。</> : null}',
            '<>工具清单读取失败{toolCatalogError ? `：${toolCatalogError}` : ""}。这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。</>'))),
        1, "工具清单错误文案无条件渲染")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            "工具清单读取失败{toolCatalogError",
            '工具清单读取失败{toolCatalogState === "loading" ? "" : toolCatalogError'))),
        1, "工具清单错误文案混入加载分支")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            TOOL_FALLBACK, TOOL_FALLBACK + "<span>工具清单读取失败</span>"))),
        1, "工具清单错误文案在播报区外重复")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(TOOL_FALLBACK, ""))),
        1, "工具清单缺少未连接提示")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<span aria-live="polite"', '<span key="tool-loading" aria-live="polite"'))),
        1, "工具清单按状态重建 live region")
    checked += _expect_value(
        len(_tool_live_problems(tool_sample.replace(
            '<div className="page-tool-empty">', '<div className="page-tool-empty" key={toolCatalogState}>'))),
        1, "工具清单按状态重建常驻容器")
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
    reveal_sample = (
        "const archivedReveal = useRef(false);\n"
        "const hiddenReveal = useRef(false);\n"
        '<EmptyState className="page-empty recent-empty" data-recents-empty="archived" headingRef={archivedHeading} headingTabIndex={-1} title="所有聊天都已归档">'
        '<p>{archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}</p>'
        '{archivedSidebarVisible ? null : <button type="button" className="subtle-button" '
        'onClick={() => { archivedReveal.current = true; onShowArchived(); }}>在侧栏显示已归档</button>}'
        '{archivedSidebarVisible && archivedVisibleCount === 0 ? <button type="button" className="subtle-button" '
        'onClick={() => { hiddenReveal.current = true; onShowHidden(); }}>显示已隐藏的聊天</button> : null}\n'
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
        '<Popover open={menu === "mode"} onClose={() => setMenu(null)} above label="任务模式" className="composer-action-menu composer-mode-menu composer-cpui-menu">'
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
    primitive_sample = (
        'import type { ReactNode, Ref } from "react";\n'
        'import "../styles/workspace-primitives.css";\n'
        "export function PageHeader({ title }: { title: string }) { return <div className=\"page-heading workspace-page-header-surface\"><h1>{title}</h1></div>; }\n"
        "export function EmptyState({ className, icon, title, headingRef, children }: { className: string; icon: ReactNode; title?: ReactNode; headingRef?: Ref<HTMLHeadingElement>; children?: ReactNode }) { return <div className={`${className} workspace-empty-state-surface`}>{icon}{title !== undefined && <h2 ref={headingRef}>{title}</h2>}{children}</div>; }"
    )
    checked += _expect_value(len(_primitive_problems(primitive_sample)), 0, "干净工作区基础组件")
    for token, label in (("useState(0)", "状态 hook"), ("setTimeout(() => {}, 1)", "定时器"), ("fetch(\"x\")", "网络"), ("localStorage.setItem(\"x\", \"y\")", "存储"), ("document.querySelector(\"x\")", "DOM"), ("dangerouslySetInnerHTML", "原始 HTML")):
        checked += _expect_value(len(_primitive_problems(primitive_sample + "\n" + token)), 1, f"工作区基础组件拒绝{label}")
    wiring_sample = "<PageHeader title=\"最近聊天\" />\n<PageHeader title=\"资料库\" />\n<PageHeader title=\"技能与工具\" />\n" + "<EmptyState className=\"page-empty\" />\n" * 7
    checked += _expect_value(len(_primitive_wiring_problems(wiring_sample)), 0, "干净工作区基础组件接线")
    checked += _expect_value(len(_primitive_wiring_problems(wiring_sample.replace("<EmptyState className=\"page-empty\" />\n", "", 1))), 1, "工作区空态未全部抽取")
    checked += _expect_value(len(_primitive_wiring_problems(wiring_sample + "\n<div className=\"page-heading\"></div>")), 1, "WorkspacePages 残留内联标题区")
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
    shell = _read(SHELL)
    composer = _read(COMPOSER)
    styles = _read(STYLES)
    primitive = _read(PRIMITIVES)
    primitive_styles = _read(PRIMITIVE_STYLES)
    legacy_styles = _read(LEGACY_STYLES)
    connected_tools = _read(CONNECTED_TOOLS)
    extracted_tools = 'className="connected-tools-surface"' in _strip_ts_comments(connected_tools)
    problems = _problems(pages)
    if extracted_tools:
        problems += _connected_tools_component_problems(connected_tools)
        problems += _connected_tools_wiring_problems(pages)
    else:
        problems += _tool_problems(pages) + _tool_live_problems(pages)
    problems += _task_mode_menu_problems(composer)
    problems += _fragment_problems(pages, RECENTS_ARCHIVE_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, ARCHIVED_REVEAL_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, PAGES_PRIMITIVE_WIRING_FRAGMENTS, PAGES)
    problems += _fragment_problems(primitive, PRIMITIVE_COMPONENT_FRAGMENTS, PRIMITIVES)
    problems += _primitive_problems(primitive)
    problems += _primitive_wiring_problems(pages)
    problems += _primitive_style_problems(styles, primitive_styles)
    problems += _fragment_problems(pages, SEARCH_CLEAR_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, RECENTS_CLEAR_FOCUS_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, LIBRARY_CLEAR_FOCUS_FRAGMENTS, PAGES)
    if not extracted_tools:
        problems += _fragment_problems(pages, TOOL_LIVE_FRAGMENTS, PAGES)
    problems += _fragment_problems(composer, MODE_MENU_FRAGMENTS, COMPOSER)
    problems += _fragment_problems(shell, SHELL_FRAGMENTS, SHELL)
    problems += _fragment_problems(primitive_styles, STYLE_FRAGMENTS, PRIMITIVE_STYLES)
    problems += _fragment_problems(legacy_styles, LEGACY_STYLE_FRAGMENTS, LEGACY_STYLES)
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
    if problems:
        raise ValueError("工作区无障碍状态不一致：" + "；".join(problems))
    structure = len(EMPTY_STATES) * 4 + len(STYLE_FRAGMENTS) + len(LEGACY_STYLE_FRAGMENTS) + len(TOOL_LIVE_FRAGMENTS) + len(SHELL_FRAGMENTS)
    structure += len(PRIMITIVE_COMPONENT_FRAGMENTS) + len(PAGES_PRIMITIVE_WIRING_FRAGMENTS) + len(PRIMITIVE_STYLE_FRAGMENTS)
    structure += len(RECENTS_ARCHIVE_FRAGMENTS) + len(ARCHIVED_REVEAL_FRAGMENTS) + len(DESKTOP_GUIDE_FRAGMENTS) + len(SEARCH_CLEAR_FRAGMENTS)
    structure += len(RECENTS_CLEAR_FOCUS_FRAGMENTS) + len(LIBRARY_CLEAR_FOCUS_FRAGMENTS) + len(MODE_MENU_FRAGMENTS) + len(RECENTS_NOTICE_FRAGMENTS) + 4
    behavior = _check_behaviors() + _check_recents_notice_behaviors()
    if extracted_tools:
        behavior += _connected_tools_contract_behaviors(connected_tools)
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
