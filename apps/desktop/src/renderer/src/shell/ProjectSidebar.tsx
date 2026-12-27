import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent, type RefObject } from "react";
import { formatCount } from "@boss-harness/shared";
import { approvalBadgeLabel, approvalBadgeText, approvalBellLabel } from "../data/pendingApprovals";
import { IconNewChat, IconSearch, IconFolder, IconChevronDown, IconChevronRight, IconMore, IconNotification, IconPlus, IconSettings, IconHistory, IconCopy, IconEdit, IconPin, IconCheck, IconSliders, IconClose, IconLock, IconTrash, IconArchive } from "../components/Icons";
import { Popover } from "../components/Popover";
import type { ProjectFolder, SessionItem } from "../data/mockData";
import { UI_STORAGE_PREFIX } from "../data/uiStorage";
import { archivedEmptyNote, archivedSessions, attentionSessions, hideActionLabel, hiddenSessionCount, nonArchivedSessions, sessionFailed } from "../data/sidebarVisibility";
import { sidebarArchiveFocusTarget } from "../data/sidebarArchiveFocus";
import { sidebarSessionFocusSettled, sidebarSessionFocusTarget, type SidebarSessionFocusReceipt } from "../data/sidebarSessionFocus";
import { sessionUpdatedAt } from "../data/sessionOrder";
import { booleanRecord } from "../data/preferenceShapes";
import { currentShortcutLabel } from "../data/shortcutLabels";
import { clearSidebarNotice, EMPTY_SIDEBAR_NOTICE, nextSidebarNotice, SIDEBAR_NOTICE_TIMEOUT_MS, type SidebarNotice } from "../data/sidebarNotice";
import "../styles/sidebar-menu-cpui.css";
import "../styles/session-overflow-cpui.css";

export interface SidebarPreferences { grouping: "project" | "list"; sort: "updated" | "name"; showRecent: boolean; showHidden: boolean; /** 显示独立「已归档」分组；关闭时归档会话完全不出现在侧栏。 */ showArchived: boolean; }
interface Props {
  isOpen: boolean; folders: ProjectFolder[]; activeSessionId: string | null; isHomeView: boolean; pinned: string[];
  /** 本地隐藏的会话；开启「显示已隐藏」后仍会列出，并可从右键菜单取消隐藏。 */
  hiddenSessionIds?: string[]; onUnhideSession?: (id: string) => void;
  preferences: SidebarPreferences; onPreferencesChange: (value: SidebarPreferences) => void; localGroupIds: string[]; /** 界面偏好写入本机存储失败；分组说明据此不再承诺持久化。 */ preferencesSaveFailed?: boolean;
  onSelectSession: (session: SessionItem) => void; onNewTask: () => void; onSearch: () => void;
  onNewTaskInProject: (folder: ProjectFolder) => void;
  onOpenSettings: () => void; onRecents: () => void; onNewProject: () => void; onNotifications: () => void; /** 跨会话待审批数量，0 或未知时不显示徽标。 */ pendingApprovals?: number; /** 数量只是已返回条数、内核还有未返回项。 */ pendingApprovalsTruncated?: boolean; /** 最近一次待审批读取失败；铃铛标题据此说明数量可能过期。 */ approvalReadFailed?: boolean; /** 每个会话的待审批数量；缺失或 0 时不显示会话行徽标。 */ approvalCounts?: Record<string, number>; /** 后台完成回合后尚未查看的会话；切到该会话后由外层清除。 */ completedUnread?: ReadonlySet<string>;
  onRename: (session: SessionItem) => void; onPin: (id: string) => void; onHide: (id: string) => void;
  /** 打开删除确认；真正的删除与结果提示由外层负责。 */
  onDelete: (session: SessionItem) => void;
  /** 归档/恢复会话；成功由内核事件刷新列表，失败原因由外层提示。 */
  onArchive: (session: SessionItem) => void; onUnarchive: (session: SessionItem) => void;
  onMoveSession: (id: string, projectId: string) => void;
  onRenameProject: (folder: ProjectFolder) => void; onRemoveProject: (folder: ProjectFolder) => void;
  /** 外层持有的主分组标题 ref；移除本地分组后作为弹窗焦点回退目标。 */
  mainHeadingRef?: RefObject<HTMLHeadingElement | null>;
}
export function ProjectSidebar(props: Props) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(() => {
    try { return booleanRecord(JSON.parse(localStorage.getItem(UI_STORAGE_PREFIX + "collapsedProjects") ?? "null")); } catch { return {}; }
  });
  const [context, setContext] = useState<{ key: string; point?: { x: number; y: number } } | null>(null);
  const [view, setView] = useState<"main" | "move" | "copy">("main");
  const [notice, setNotice] = useState<SidebarNotice>(EMPTY_SIDEBAR_NOTICE);
  const { preferences } = props;
  const hidden = new Set(props.hiddenSessionIds ?? []);
  const allSessions = props.folders.flatMap(folder => folder.sessions);
  const dedupe = (sessions: SessionItem[]) => [...new Map(sessions.map(session => [session.id, session])).values()];
  // 关闭「显示已隐藏」时隐藏会话从所有分组消失；开启后原样列出并带标记，便于取消隐藏。
  const included = (sessions: SessionItem[]) => nonArchivedSessions(sessions, hidden, preferences.showHidden);
  const all = dedupe(included(allSessions));
  // 菜单计数与分组使用同一份结果，避免菜单按全部归档、分组却按可见条目计数。
  // 归档会话只在「已归档」分组出现，不混进项目列表与最近聊天。
  const archived = dedupe(archivedSessions(allSessions, hidden, preferences.showHidden));
  // 不受隐藏开关影响的归档总数：用于区分「没有归档」与「归档都已隐藏」。
  const archivedTotal = dedupe(archivedSessions(allSessions, new Set(), true));
  // 菜单计数只统计当前显示选项下会出现的会话：归档分组关闭时，隐藏归档不会因开启隐藏开关而显示。
  const hiddenCount = hiddenSessionCount(allSessions, hidden, preferences.showArchived);
  const pinnedSessions = all.filter(session => props.pinned.includes(session.id));
  // 待处理分组只做聚合，不改变各会话在项目/最近列表中的原有位置；待审批也计入。
  const attention = dedupe(attentionSessions(allSessions, hidden, preferences.showHidden, props.approvalCounts));
  const sort = (sessions: SessionItem[]) => [...sessions].sort((a, b) => preferences.sort === "name"
    ? a.title.localeCompare(b.title, "zh-CN", { numeric: true })
    : sessionUpdatedAt(b) - sessionUpdatedAt(a));
  const toggle = (key: string) => { setView("main"); setContext(previous => previous?.key === key ? null : { key }); };
  const rightClick = (key: string, event: MouseEvent<HTMLElement>) => {
    event.preventDefault(); event.stopPropagation();
    event.currentTarget.querySelector<HTMLButtonElement>("button")?.focus({ preventScroll: true });
    setView("main"); setContext({ key, point: { x: event.clientX, y: event.clientY } });
  };
  const close = () => setContext(null);
  // 只让最近一次点击的回执更新提示；较早请求的迟到结果不覆盖新操作。
  const copyVersion = useRef(0);
  // 隐藏入口消失后把焦点交给仍存在的「已归档」标题，而不是落回页面根部。
  const archivedEmptyAction = useRef(false);
  const archivedHeading = useRef<HTMLHeadingElement>(null);
  // 归档 / 恢复回执：会话行移动后，等列表反映新状态再把焦点交给新落点。
  const archiveFocus = useRef<{ id: string; archived: boolean } | null>(null);
  const archiveFocusTimer = useRef<number | undefined>(undefined);
  const sidebarRef = useRef<HTMLElement>(null);
  const internalMainHeading = useRef<HTMLHeadingElement>(null);
  const mainHeading = props.mainHeadingRef ?? internalMainHeading;
  const markArchiveFocus = (id: string, archived: boolean) => {
    archiveFocus.current = { id, archived };
    window.clearTimeout(archiveFocusTimer.current);
    // 失败或列表迟迟不更新时清除回执，避免之后误抢焦点。
    archiveFocusTimer.current = window.setTimeout(() => { archiveFocus.current = null; }, 5000);
  };
  useEffect(() => () => window.clearTimeout(archiveFocusTimer.current), []);
  useLayoutEffect(() => {
    const pending = archiveFocus.current;
    if (!pending) return;
    const session = allSessions.find(item => item.id === pending.id);
    if (!session || (session.archived === true) !== pending.archived) return;
    archiveFocus.current = null;
    window.clearTimeout(archiveFocusTimer.current);
    const active = document.activeElement;
    // 菜单触发按钮已随会话行卸载；用户已把焦点移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected) return;
    const row = [...(sidebarRef.current?.querySelectorAll<HTMLElement>("[data-session-id]") ?? [])]
      .find(element => element.dataset.sessionId === pending.id);
    const target = sidebarArchiveFocusTarget(pending.archived, row !== undefined, preferences.showArchived);
    if (target === "row") row?.querySelector<HTMLElement>(".session-select")?.focus();
    else if (target === "archived-heading") archivedHeading.current?.focus();
    else mainHeading.current?.focus();
  }, [allSessions, preferences.showArchived]);
  // 隐藏 / 移动回执：行可能消失或换组，等列表反映新状态后再交接焦点。
  const sessionFocus = useRef<SidebarSessionFocusReceipt | null>(null);
  const sessionFocusTimer = useRef<number | undefined>(undefined);
  const markSessionFocus = (receipt: SidebarSessionFocusReceipt) => {
    sessionFocus.current = receipt;
    window.clearTimeout(sessionFocusTimer.current);
    // 失败或列表迟迟不更新时清除回执，避免之后误抢焦点。
    sessionFocusTimer.current = window.setTimeout(() => { sessionFocus.current = null; }, 5000);
  };
  useEffect(() => () => window.clearTimeout(sessionFocusTimer.current), []);
  useLayoutEffect(() => {
    const pending = sessionFocus.current;
    if (!pending) return;
    if (!allSessions.some(item => item.id === pending.id)) return;
    const currentFolderId = props.folders.find(folder => folder.sessions.some(item => item.id === pending.id))?.id;
    if (!sidebarSessionFocusSettled(pending, hidden, currentFolderId)) return;
    sessionFocus.current = null;
    window.clearTimeout(sessionFocusTimer.current);
    const active = document.activeElement;
    // 菜单触发按钮可能随会话行卸载；用户已把焦点移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected) return;
    const row = [...(sidebarRef.current?.querySelectorAll<HTMLElement>("[data-session-id]") ?? [])]
      .find(element => element.dataset.sessionId === pending.id);
    if (sidebarSessionFocusTarget(row !== undefined) === "row") row?.querySelector<HTMLElement>(".session-select")?.focus();
    else mainHeading.current?.focus();
  }, [allSessions, hidden, props.folders]);
  useLayoutEffect(() => {
    if (!archivedEmptyAction.current || !archived.length) return;
    archivedEmptyAction.current = false;
    archivedHeading.current?.focus();
  }, [archived.length]);
  const copy = async (value: string) => {
    const mine = ++copyVersion.current;
    try {
      await navigator.clipboard.writeText(value);
      if (copyVersion.current === mine) setNotice(previous => nextSidebarNotice(previous, "已复制"));
    } catch {
      if (copyVersion.current === mine) setNotice(previous => nextSidebarNotice(previous, "复制失败，请检查系统剪贴板权限"));
    }
    close();
  };
  useEffect(() => { try { localStorage.setItem(UI_STORAGE_PREFIX + "collapsedProjects", JSON.stringify(collapsed)); } catch {} }, [collapsed]);
  useEffect(() => { if (!props.isOpen) close(); }, [props.isOpen]);
  // 依赖整条记录而不是文案：连续复制同一内容也会清掉旧计时器并重新计时。
  useEffect(() => {
    if (!notice.text) return;
    const timer = setTimeout(() => setNotice(clearSidebarNotice), SIDEBAR_NOTICE_TIMEOUT_MS);
    return () => clearTimeout(timer);
  }, [notice]);
  const sessionRow = (session: SessionItem, scope: string) => {
    const key = scope + session.id, selected = session.id === props.activeSessionId && !props.isHomeView;
    const isHidden = hidden.has(session.id);
    const failed = sessionFailed(session);
    const failureTitle = failed ? `上次回合未完成${session.lastTurnErrorCode ? `（${session.lastTurnErrorCode}）` : ""}；打开会话查看记录` : "";
    const queueActive = session.queueActiveItems ?? 0;
    const queuePaused = session.queueCounts?.paused ?? 0;
    const approvalCount = props.approvalCounts?.[session.id] ?? 0;
    const approvalBadge = approvalBadgeText(approvalCount);
    const approvalTitle = approvalBadgeLabel(approvalCount, props.pendingApprovalsTruncated === true);
    const queueTitle = session.queueCounts
      ? `待处理 ${formatCount(queueActive)} 条：排队 ${formatCount(session.queueCounts.queued)} · 投递中 ${formatCount(session.queueCounts.delivering)} · 暂停 ${formatCount(queuePaused)}`
      : `有 ${formatCount(queueActive)} 条尚未形成回合的排队、投递中或暂停消息`;
    const projectId = props.folders.find(folder => folder.sessions.some(item => item.id === session.id))?.id;
    return <div className={"sidebar-session popover-anchor" + (selected ? " selected" : "") + (isHidden ? " is-hidden" : "")} key={session.id} data-session-id={session.id} onContextMenu={event => rightClick(key, event)}>
      <button className="session-select" onClick={() => props.onSelectSession(session)} title={session.status === "interrupted" ? `${session.title} · 上回合中断，等待预检` : failed ? `${session.title} · ${failureTitle}` : session.title} aria-current={selected ? "page" : undefined}><span className={"session-state" + (session.status === "running" ? " running" : session.status === "interrupted" ? " interrupted" : failed ? " failed" : "")} /><span className="session-title">{session.title}</span>{isHidden && <span className="session-hidden-badge" title="已在侧栏隐藏；可在聊天选项中取消隐藏">已隐藏</span>}{session.archived === true && <span className="session-archived-badge" title="已归档；恢复后才能继续对话">已归档</span>}{props.completedUnread?.has(session.id) && <span className="session-completed-badge" title="回合在你查看其他会话时完成；切到该会话后清除">新完成</span>}{approvalBadge && <span className="session-approval-badge" title={approvalTitle ?? undefined}>待审批 {approvalBadge}</span>}{queueActive > 0 && <span className={"session-queue-badge" + (queuePaused > 0 ? " has-paused" : "")} title={queueTitle}>{queuePaused > 0 ? `暂停 ${formatCount(queuePaused)}` : `队列 ${formatCount(queueActive)}`}</span>}{failed && <span className="session-failure-badge" title={failureTitle}>上次异常</span>}</button>
      <button className="session-overflow titlebar-btn" aria-label={"会话选项：" + session.title} aria-haspopup="menu" aria-expanded={context?.key === key} onClick={() => toggle(key)}><IconMore size={15} /></button>
      <Popover open={context?.key === key} onClose={close} align="right" anchorPoint={context?.key === key ? context.point : undefined} label="聊天选项" className="sidebar-context-menu">
        {view === "main" ? <>
          <button onClick={() => { props.onRename(session); close(); }}><IconEdit />重命名</button>
          <button onClick={() => { props.onPin(session.id); close(); }}><IconPin />{props.pinned.includes(session.id) ? "取消置顶" : "置顶聊天"}</button>
          <div className="menu-divider" />
          <button data-menu-keep-open aria-haspopup="menu" onClick={() => setView("move")}><IconFolder />移至项目<IconChevronRight className="menu-check" /></button>
          <button data-menu-keep-open aria-haspopup="menu" onClick={() => setView("copy")}><IconCopy />复制<IconChevronRight className="menu-check" /></button>
          <div className="menu-divider" />
          {isHidden
            ? <button onClick={() => { markSessionFocus({ id: session.id, hidden: false }); props.onUnhideSession?.(session.id); close(); }}><IconCheck />{hideActionLabel(isHidden)}</button>
            : <button onClick={() => { markSessionFocus({ id: session.id, hidden: true }); props.onHide(session.id); close(); }}><IconClose />{hideActionLabel(isHidden)}</button>}
          {session.archived === true
            ? <button onClick={() => { markArchiveFocus(session.id, false); props.onUnarchive(session); close(); }}><IconArchive />恢复聊天</button>
            : <button onClick={() => { markArchiveFocus(session.id, true); props.onArchive(session); close(); }}><IconArchive />归档聊天</button>}
          <div className="menu-divider" />
          <button className="menu-danger" onClick={() => { props.onDelete(session); close(); }}><IconTrash />删除聊天…</button>
        </> : view === "move" ? <>
          <button className="menu-back" data-menu-keep-open onClick={() => setView("main")}><IconChevronRight className="rotate-back" />移至项目</button>
          <div className="menu-divider" />
          {props.folders.map(folder => <button role="menuitemradio" aria-checked={projectId === folder.id} key={folder.id} onClick={() => { markSessionFocus({ id: session.id, folderId: folder.id }); props.onMoveSession(session.id, folder.id); close(); }}><IconFolder /><span>{folder.name}</span>{projectId === folder.id && <IconCheck className="menu-check" />}</button>)}
          <div className="menu-note">{props.preferencesSaveFailed ? "本机存储不可用，分组只在本次运行有效。" : "分组保存在此设备上。"}</div>
        </> : <>
          <button className="menu-back" data-menu-keep-open onClick={() => setView("main")}><IconChevronRight className="rotate-back" />复制</button>
          <div className="menu-divider" />
          <button onClick={() => { void copy(session.title); }}><IconCopy />聊天标题</button>
          <button onClick={() => { void copy(session.id); }}><IconCopy />会话 ID</button>
        </>}
      </Popover>
    </div>;
  };
  const projectRow = (folder: ProjectFolder) => {
    const key = "project-" + folder.id, isCollapsed = collapsed[folder.id] ?? false;
    const sessions = included(folder.sessions);
    return <div className="sidebar-project" key={folder.id}>
      <div className="sidebar-project-row popover-anchor" onContextMenu={event => rightClick(key, event)}>
        <button className="sidebar-folder" onClick={() => setCollapsed(prev => ({ ...prev, [folder.id]: !isCollapsed }))} aria-expanded={!isCollapsed}>
          <span className="folder-chevron">{isCollapsed ? <IconChevronRight size={11} /> : <IconChevronDown size={11} />}</span><IconFolder size={16} /><span>{folder.name}</span><span className="folder-count">{sessions.length ? formatCount(sessions.length) : ""}</span>
        </button>
        <button className="project-overflow titlebar-btn" aria-label={"项目选项：" + folder.name} aria-haspopup="menu" aria-expanded={context?.key === key} onClick={() => toggle(key)}><IconMore size={15} /></button>
        <Popover open={context?.key === key} onClose={close} align="right" anchorPoint={context?.key === key ? context.point : undefined} label="项目选项" className="sidebar-context-menu">
          <div className="menu-label">{folder.name}</div>
          <button onClick={() => { props.onNewTaskInProject(folder); close(); }}><IconNewChat />在项目中新聊天</button>
          <button onClick={() => { props.onRenameProject(folder); close(); }}><IconEdit />更改项目显示名称</button>
          <button onClick={() => { setCollapsed(prev => ({ ...prev, [folder.id]: !isCollapsed })); close(); }}><IconChevronDown />{isCollapsed ? "展开项目" : "折叠项目"}</button>
          <div className="menu-divider" />
          <button onClick={() => { void copy(folder.name); }}><IconCopy />复制项目名称</button>
          {props.localGroupIds.includes(folder.id) && <><div className="menu-divider" /><button onClick={() => { props.onRemoveProject(folder); close(); }}><IconClose />移除本地分组</button></>}
        </Popover>
      </div>
      {!isCollapsed && <div className="sidebar-session-list">{sort(sessions).map(session => sessionRow(session, folder.id + "-"))}{!sessions.length && <span className="empty-folder-note">暂无聊天</span>}</div>}
    </div>;
  };
  const approvalTitle = approvalBellLabel(props.pendingApprovals ?? 0, props.pendingApprovalsTruncated === true, props.approvalReadFailed === true);
  return <aside ref={sidebarRef} className={"project-sidebar project-sidebar-surface" + (props.isOpen ? "" : " is-collapsed")} aria-label="项目与聊天" aria-hidden={!props.isOpen} onContextMenu={event => rightClick("preferences", event)}>
    <div className="project-sidebar-header">
      <div className="popover-anchor">
        <button className="workspace-brand" onClick={() => toggle("brand")} aria-haspopup="menu" aria-expanded={context?.key === "brand"}>BOSS Harness<IconChevronDown size={12} /></button>
        <Popover open={context?.key === "brand"} onClose={close} label="工作区选项">
          <div className="menu-label">招聘工作台</div>
          <button onClick={() => { props.onNewTask(); close(); }}><IconNewChat />新聊天<span className="menu-shortcut">{currentShortcutLabel("⌘N")}</span></button>
          <button onClick={() => { props.onNewProject(); close(); }}><IconFolder />新建项目</button>
          <div className="menu-divider" />
          <button onClick={() => { props.onOpenSettings(); close(); }}><IconSettings />设置<span className="menu-shortcut">{currentShortcutLabel("⌘,")}</span></button>
        </Popover>
      </div>
      <div className="sidebar-header-actions">
        <button className={"titlebar-btn" + (props.pendingApprovals ? " has-badge" : "")} onClick={props.onNotifications} aria-label={approvalTitle} title={approvalTitle}><IconNotification size={16} />{props.pendingApprovals && <span className="notification-badge" aria-hidden="true">{approvalBadgeText(props.pendingApprovals)}</span>}</button>
        <button className="titlebar-btn" onClick={props.onSearch} aria-label="搜索聊天" title={`搜索聊天 · ${currentShortcutLabel("⌘K")}`}><IconSearch size={16} /></button>
      </div>
    </div>
    <button className="sidebar-new-chat" onClick={props.onNewTask}><IconNewChat size={17} /><span>新聊天</span><kbd>{currentShortcutLabel("⌘N")}</kbd></button>
    <div className="sidebar-scroll">
      {attention.length > 0 && <section className="sidebar-section sidebar-attention-section"><h2>待你处理（{formatCount(attention.length)}）</h2>{sort(attention).map(session => sessionRow(session, "attention-"))}</section>}
      {pinnedSessions.length > 0 && <section className="sidebar-section"><h2>已置顶</h2>{sort(pinnedSessions).map(session => sessionRow(session, "pinned-"))}</section>}
      <section className="sidebar-section">
        <div className="sidebar-section-heading"><h2 ref={mainHeading} tabIndex={-1}>{preferences.grouping === "project" ? "项目" : "聊天"}</h2><div className="sidebar-section-actions">
          <div className="popover-anchor">
            <button className="titlebar-btn sidebar-preferences-trigger" aria-label="侧栏显示选项" aria-haspopup="menu" aria-expanded={context?.key === "preferences"} onClick={() => toggle("preferences")}><IconSliders size={14} /></button>
            <Popover open={context?.key === "preferences"} onClose={close} align="right" anchorPoint={context?.key === "preferences" ? context.point : undefined} label="侧栏显示选项">
              <div className="menu-label">分组方式</div>
              {(["project", "list"] as const).map(grouping => <button role="menuitemradio" aria-checked={preferences.grouping === grouping} key={grouping} onClick={() => props.onPreferencesChange({ ...preferences, grouping })}><IconFolder />{grouping === "project" ? "按项目" : "所有聊天"}{preferences.grouping === grouping && <IconCheck className="menu-check" />}</button>)}
              <div className="menu-divider" /><div className="menu-label">排序方式</div>
              {(["updated", "name"] as const).map(sort => <button role="menuitemradio" aria-checked={preferences.sort === sort} key={sort} onClick={() => props.onPreferencesChange({ ...preferences, sort })}>{sort === "updated" ? <IconHistory /> : <IconEdit />}{sort === "updated" ? "最近更新" : "名称"}{preferences.sort === sort && <IconCheck className="menu-check" />}</button>)}
              <div className="menu-divider" />
              <button role="menuitemcheckbox" aria-checked={preferences.showRecent} onClick={() => props.onPreferencesChange({ ...preferences, showRecent: !preferences.showRecent })}><IconHistory />显示最近聊天{preferences.showRecent && <IconCheck className="menu-check" />}</button>
              <button role="menuitemcheckbox" aria-checked={preferences.showHidden} onClick={() => props.onPreferencesChange({ ...preferences, showHidden: !preferences.showHidden })}><IconLock />显示已隐藏的聊天{hiddenCount ? `（${formatCount(hiddenCount)}）` : ""}{preferences.showHidden && <IconCheck className="menu-check" />}</button>
              <button role="menuitemcheckbox" aria-checked={preferences.showArchived} onClick={() => props.onPreferencesChange({ ...preferences, showArchived: !preferences.showArchived })}><IconArchive />显示已归档的聊天{archived.length ? `（${formatCount(archived.length)}）` : ""}{preferences.showArchived && <IconCheck className="menu-check" />}</button>
            </Popover>
          </div>
          <button className="titlebar-btn" onClick={props.onNewProject} aria-label="新建项目" title="新建项目分组"><IconPlus size={14} /></button>
        </div></div>
        {preferences.grouping === "project" ? [...props.folders].sort((a, b) => preferences.sort === "name" ? a.name.localeCompare(b.name, "zh-CN") : 0).map(projectRow) : sort(all).map(session => sessionRow(session, "all-"))}
        {!all.length && !props.folders.length && <span className="empty-folder-note">创建一个项目，开始招聘任务</span>}
      </section>
      {preferences.showArchived && <section className="sidebar-section sidebar-archived-section"><h2 ref={archivedHeading} tabIndex={-1}>已归档{archived.length ? `（${formatCount(archived.length)}）` : ""}</h2>{sort(archived).map(session => sessionRow(session, "archived-"))}{!archived.length && <span className="empty-folder-note">{archivedEmptyNote(archivedTotal.length, archived.length)}{archivedTotal.length > 0 && <button type="button" className="empty-folder-action" onClick={() => { archivedEmptyAction.current = true; props.onPreferencesChange({ ...preferences, showHidden: true }); }}>显示已隐藏的聊天</button>}</span>}</section>}
      {preferences.showRecent && <section className="sidebar-section sidebar-recent-section"><button className="sidebar-recents" onClick={props.onRecents}><span>最近</span><IconChevronRight size={13} /></button>{sort(all.filter(session => !props.pinned.includes(session.id))).slice(0, 6).map(session => sessionRow(session, "recent-"))}</section>}
    </div>
    <button className="sidebar-footer-link" onClick={props.onRecents}><IconHistory size={14} /><span>查看所有聊天</span></button>
    {notice.text && <div key={notice.seq} className="sidebar-feedback" role="status">{notice.text}</div>}
  </aside>;
}
