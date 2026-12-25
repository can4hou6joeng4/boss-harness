import { useState, useEffect, useRef, useCallback, useLayoutEffect } from "react";
import { TitleBar } from "./TitleBar";
import { NavigationRail, type WorkspacePage } from "./NavigationRail";
import { ProjectSidebar, type SidebarPreferences } from "./ProjectSidebar";
import { HomeView } from "./HomeView";
import { ConversationArea } from "./ConversationArea";
import { ErrorBoundary } from "../components/ErrorBoundary";
import type { ContextEditReadResponse, TurnContinuationReadResponse } from "@boss-harness/protocol";
import { ContextEditDialog } from "../components/ContextEditDialog";
import { UI_STORAGE_PREFIX } from "../data/uiStorage";
import { shouldFocusRenameTarget } from "../data/renameSessionFocus";
import { shouldFocusDeleteChatTarget } from "../data/deleteChatFocus";
import { RightPanel } from "./RightPanel";
import { LoginBrowserPanel } from "./LoginBrowserPanel";
import { LoginChoice } from "../components/LoginChoice";
import { usePlatformLogin } from "../data/usePlatformLogin";
import { WorkspacePages } from "./WorkspacePages";
import { WorkspaceSkillDialogs, type WorkspaceSkillDialog } from "../components/WorkspaceSkillDialogs";
import { SettingsDialog, type SettingsSection } from "../components/SettingsDialog";
import { harnessStatus } from "../data/harnessBridge";
import { modelPendingStillApplies } from "../data/modelPendingLifecycle";
import { SearchDialog } from "../components/SearchDialog";
import { NotificationsDialog } from "../components/NotificationsDialog";
import { ModalSurface } from "../components/ModalSurface";
import { type ProjectFolder, type SessionItem, type MessageItem, type ConversationMode } from "../data/mockData";
import { approvalBadgeState, isApprovalCountEvent, readApprovalFocus } from "../data/pendingApprovals";
import { createSingleFlightReload } from "../data/singleFlightReload";
import { shouldRefreshOnVisibility } from "../data/visibilityRefresh";
import { readThreadFocus } from "../data/threadFocus";
import { focusResolution } from "../data/focusIntent";
import { useInlineConfirmFocus } from "../data/useInlineConfirmFocus";
import { approvalSoundEnabled, playApprovalChime } from "../data/approvalChime";
import { archivedSessions } from "../data/sidebarVisibility";
import { isSidebarAnchoredOverlay, shouldRestorePendingSidebarFocus, shouldRestoreSidebarDrawerFocus, sidebarDrawerFocusTarget, type SidebarDrawerCloseIntent, type SidebarDrawerFocusTarget } from "../data/sidebarDrawer";
import { isCommandChord, isNotificationsShortcut } from "../data/shortcuts";
import { booleanPreference, projectFolders, stringList, stringRecord } from "../data/preferenceShapes";
import { codePointLength } from "@boss-harness/shared";
import { MAX_ALIAS_LENGTH, planAliasMigrations } from "../data/aliasMigration";
import { PROJECT_NAME_MAX_LENGTH, projectNameTooLong } from "../data/projectName";
import { type ModelDescriptor, type SkillDescriptor } from "@boss-harness/protocol";
import { createComposerDraft, withDraftText, type ComposerDraft, type UpdateComposerDraft, type ComposerSend } from "../data/composerDraft";
import { homeDraftHasContent, templateFillIntent, withHomeDraftSkill } from "../data/homeDraftFill";
import { createdSession, sessionStartSendOutcome, type SessionStartOutcome } from "../data/sessionStart";
import { loadComposerDraftStore, restoreComposerDraft, restoreSessionDrafts, saveComposerDrafts } from "../data/composerDraftStorage";
import { clearThreadFeedback, readStoredMessageFeedback, saveStoredMessageFeedback } from "../data/messageFeedback";
import { deleteCleanupSummary } from "../data/deleteCleanup";
import type { CheckQueueSubmission, ComposerQueue } from "../data/composerDraft";
import { exportMarkdown } from "../data/exportMarkdown";
import type { QueueItem } from "@boss-harness/protocol";
import type { QueueRefreshResult } from "../data/queueRefresh";
import { harnessErrorText, listPendingApprovals, listSkills, listTools, type SkillCatalogState, type ToolCatalogState, type ApprovalDelivery, type ApprovalOutcome } from "../data/harnessBridge";
import type { ToolSummary } from "../data/toolCatalog";
import type { SkillProblem } from "@boss-harness/protocol";
import type { SessionReasoningControl } from "../data/useSessionReasoning";
import type { ModelRetryStatus } from "../data/modelRetry";
import type { FindMemoryState, SessionBranchesView } from "./ConversationArea";
import type { ThemePreference } from "../data/themePreference";
import { dropSessionHistory, nextReachableIndex } from "../data/routeHistory";
import type { QueueActionOutcome, QueueRetryOutcome } from "../data/queueAction";
import "../styles/login-sidebar.css";
import "../styles/shell-chrome.css";

export interface AppShellProps {
  isDark: boolean; theme: ThemePreference; /** 主题偏好写入本机存储失败；设置页据此不再宣称已保存。 */ themeSaveFailed?: boolean; onToggleTheme: () => void; onThemeChange: (next: ThemePreference) => void; isSidebarOpen: boolean; isNarrowViewport: boolean; onToggleSidebar: () => void;
  folders: ProjectFolder[]; activeSession: SessionItem | null; isHomeView: boolean; messages: MessageItem[];
  /** turnId → 该回合实际注入的技能 id；旧内核不返回时为空。 */
  turnSkillIds?: Record<string, string[]>;
  currentMode: ConversationMode; onModeChange: (mode: ConversationMode) => void;
  onSelectSession: (session: SessionItem) => void; onNewTask: () => void;
  /** 删除会话；返回 false 表示会话仍保留（失败原因由外层提示）。 */
  onDeleteSession?: (session: SessionItem) => Promise<boolean>; onSendMessage: ComposerSend;
  /** 归档或恢复会话；失败原因由外层提示，界面以内核事件刷新为准。 */
  onArchiveSession?: (session: SessionItem, archived: boolean) => Promise<boolean>;
  /** 重命名会话；成功写入内核标题并持久化，返回 false 表示名称未保存（失败原因由外层提示）。 */
  onRenameSession?: (session: SessionItem, name: string, options?: { silent?: boolean }) => Promise<boolean>;
  onQueueMessage?: ComposerQueue; onCheckQueueSubmission?: CheckQueueSubmission; queueItems?: QueueItem[]; queueTotalItems?: number; queueActiveItems?: number; queueTruncated?: boolean; onRemoveQueueItem?: (id: string) => Promise<QueueActionOutcome>; onRetryQueueItem?: (item: QueueItem) => Promise<QueueRetryOutcome>; onReadQueueItem?: (item: QueueItem) => Promise<QueueItem>; onUpdateQueueItem?: (item: QueueItem, input: string) => Promise<QueueItem>; onSteerQueueItem?: (item: QueueItem) => Promise<QueueActionOutcome>; steerAvailable?: boolean; onRefreshQueue?: () => Promise<QueueRefreshResult>;
  /** 任意会话中正在运行的回合数；设置页重启内核前据此要求确认。 */
  runningThreadCount?: number;
  simulateLocal?: boolean; harnessUp?: boolean; running?: boolean; stopping?: boolean; taskBlocked?: boolean;
  /** 会话列表是否至少成功加载过一次；通知定位在列表加载完成前需要保留意图。 */
  sessionsLoaded?: boolean;
  /** 内核声明 skills/read 后，「技能与工具」页才能展示技能正文。 */
  skillsReadable?: boolean;
  /** 内核声明 threadSearch 后，⌘K 弹窗才会按消息正文搜索。 */
  threadSearchable?: boolean;
  /** 内核声明 threadSearchArchived 后，搜索弹窗才提供「含已归档」开关。 */
  threadSearchArchived?: boolean;
  skillsCreatable?: boolean;
  skillsWritable?: boolean;
  skillsDeletable?: boolean;
  /** 内核声明 workspaceInstructionsEdit 后，「技能与工具」页才提供说明编辑。 */
  workspaceInstructionsEditable?: boolean;
  /** 内核声明 autoCompactionConfig 后，设置页才能保存自动压缩默认策略。 */
  autoCompactionConfig?: boolean;
  continuationCheck?: { threadId: string; sourceTurnId: string; loading: boolean; submitting?: boolean;
    uncertain?: boolean; response?: TurnContinuationReadResponse; error?: string } | null;
  onContinueInterruptedTurn?: () => void;
  modelRetry?: ModelRetryStatus; onDismissModelRetry?: () => void;
  sessionBranches?: SessionBranchesView;
  onInterrupt?: () => void;
  onApprovalDecision?: (approvalId: string, approved: boolean, toolName: string, remember: boolean, messageId?: string, threadId?: string) => void | ApprovalDelivery | ApprovalOutcome | Promise<void | ApprovalDelivery | ApprovalOutcome>;
  onStartSessionWithPrompt: (prompt: string, domainId: string, provider: string, modelId: string, skillIds?: string[]) => Promise<SessionStartOutcome>;
  models?: ModelDescriptor[]; activeModelProvider?: string; activeModelId?: string;
  onSelectModel?: (provider: string, modelId: string) => void | boolean | string | Promise<void | boolean | string>;
  configuredModelLabel?: string;
  /** 进程以显式 none 启动：菜单为空时据此区分禁用与缺配置。 */
  modelCallsDisabled?: boolean;
  sessionReasoning?: SessionReasoningControl;
  onOpenCockpit: () => void; onOpenSideChat: () => void; onOpenRewind: () => void; onOpenShortcuts: () => void;
  onOpenContext?: () => void;
  /** 消息上下文编辑的权威回读；按响应会话更新消息，不能套用当前背景会话。 */
  onContextEditChanged: (state: ContextEditReadResponse) => void;
  onOpenUsage?: () => void;
  onOpenExport?: () => void;
  onReviewDiff: () => void; onRevertDiff: () => void;
  onCreateConnectionSession: () => Promise<SessionItem | null>;
  /** 后台会话完成回合后尚未查看的会话 id；切到该会话后清除。 */
  completedUnread?: ReadonlySet<string>;
  /** 当前会话的历史仍在读取：对话区显示加载提示，不展示成空会话。 */
  loadingHistory?: boolean;
}
function preference(key: string, initial: unknown): unknown {
  try { return JSON.parse(localStorage.getItem(UI_STORAGE_PREFIX + key) ?? "null") ?? initial; } catch { return initial; }
}
interface Route { page: WorkspacePage; sessionId?: string; }
/**
 * 离开「技能与工具」页前的待确认意图。确认后按原入口重放，
 * 这样依赖导航完成的副作用（重置草稿、写入模板、并入技能、创建登录会话）不会提前执行。
 */
type WorkspaceLeaveIntent =
  | { kind: "route"; route: Route; record: boolean; keepFocus: boolean }
  | { kind: "history"; delta: number }
  | { kind: "new-task"; projectId: string }
  | { kind: "template"; template: string }
  | { kind: "skill"; skillId: string }
  | { kind: "login"; direct: boolean };
export function AppShell(props: AppShellProps) {
  const login = usePlatformLogin();
  const loginEntryFlight = useRef(false);
  const [page, setPage] = useState<WorkspacePage>("home");
  // 切换会话会重建对话区；滚动位置按会话保留在应用生命周期内。
  const sessionScrollPositions = useRef(new Map<string, number>());
  // 工具块与思考块的展开状态同样按会话保留，切回时恢复。
  const sessionExpandedBlocks = useRef(new Map<string, Set<string>>());
  // 阅读期间新到达的消息数也按会话保留，切回时回到底部按钮继续提示。
  const sessionUnseenBelow = useRef(new Map<string, number>());
  // 移除本地分组会卸载项目菜单触发按钮；确认弹窗关闭后把焦点交给侧栏主分组标题。
  const sidebarMainHeadingRef = useRef<HTMLHeadingElement>(null);
  const sidebarToggleRef = useRef<HTMLButtonElement>(null);
  const mainCanvasRef = useRef<HTMLElement>(null);
  const drawerCloseIntent = useRef<SidebarDrawerCloseIntent>("dismiss");
  const drawerWasOpen = useRef(false);
  const wasNarrowViewport = useRef(props.isNarrowViewport);
  const wasSidebarOpen = useRef(props.isSidebarOpen);
  const pendingDrawerFocus = useRef<SidebarDrawerFocusTarget | null>(null);
  const pendingDrawerObserver = useRef<MutationObserver | null>(null);
  const deferredDrawerFocus = useRef<SidebarDrawerFocusTarget | null>(null);
  const approvalFocusPendingRef = useRef(false);
  const drawerNavigationPending = useRef(false);
  const isSidebarDrawer = props.isSidebarOpen && props.isNarrowViewport;
  const focusMainCanvas = (): void => {
    const main = mainCanvasRef.current;
    if (!main) return;
    const input = approvalFocusPendingRef.current ? null : main.querySelector<HTMLElement>(".composer-surface > textarea");
    if (input !== null && input.getClientRects().length > 0 && !input.matches(":disabled, [aria-disabled='true']")) {
      input.focus({ preventScroll: true });
      return;
    }
    main.focus({ preventScroll: true });
  };
  const focusSidebarDrawerTarget = (target: SidebarDrawerFocusTarget): void => {
    if (target === "main") focusMainCanvas();
    else sidebarToggleRef.current?.focus({ preventScroll: true });
  };
  const stopDrawerFocusRepair = (): void => {
    pendingDrawerObserver.current?.disconnect();
    pendingDrawerObserver.current = null;
    pendingDrawerFocus.current = null;
  };
  const scheduleDrawerFocusRepair = (target: SidebarDrawerFocusTarget): void => {
    pendingDrawerFocus.current = target;
    if (pendingDrawerObserver.current !== null) return;
    const observer = new MutationObserver(() => {
      requestAnimationFrame(() => {
        const pending = pendingDrawerFocus.current;
        if (pending === null) return;
        const modalOpen = document.querySelector('[aria-modal="true"]') !== null;
        const active = document.activeElement;
        const activeConnected = active !== null && active.isConnected;
        const activeIsBody = active === null || active === document.body;
        const activeVisible = active instanceof HTMLElement && active.getClientRects().length > 0;
        if (shouldRestorePendingSidebarFocus(activeConnected, activeIsBody, activeVisible, modalOpen)) {
          stopDrawerFocusRepair();
          focusSidebarDrawerTarget(pending);
        } else if (!modalOpen) {
          stopDrawerFocusRepair();
        }
      });
    });
    pendingDrawerObserver.current = observer;
    observer.observe(document.body, { childList: true });
  };
  useEffect(() => () => { pendingDrawerObserver.current?.disconnect(); }, []);
  useLayoutEffect(() => {
    const isDrawerOpen = props.isNarrowViewport && props.isSidebarOpen;
    const wasDrawerOpen = drawerWasOpen.current;
    const becameNarrow = props.isNarrowViewport && !wasNarrowViewport.current;
    drawerWasOpen.current = isDrawerOpen;
    wasNarrowViewport.current = props.isNarrowViewport;
    const sidebar = document.querySelector<HTMLElement>(".project-sidebar");
    const active = document.activeElement;
    const activeIsBody = active === null || active === document.body;
    const activeInSidebar = active instanceof HTMLElement && sidebar?.contains(active) === true;
    const activeIsToggle = active === sidebarToggleRef.current;
    const activePopover = active instanceof HTMLElement ? active.closest<HTMLElement>("[data-popover]") : null;
    const popoverTrigger = activePopover?.id ? document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(activePopover.id)}"]`) : null;
    const activeInSidebarOverlay = isSidebarAnchoredOverlay(activePopover !== null, popoverTrigger !== null && sidebar?.contains(popoverTrigger) === true);
    const modalOpen = document.querySelector('[aria-modal="true"]') !== null;
    if (isDrawerOpen && !wasDrawerOpen) {
      stopDrawerFocusRepair();
      deferredDrawerFocus.current = null;
      drawerCloseIntent.current = "dismiss";
      const firstFocusable = [...(sidebar?.querySelectorAll<HTMLElement>("button, a[href], input, textarea, select, [tabindex]") ?? [])]
        .find(element => element.tabIndex >= 0
          && !element.matches(":disabled, [aria-disabled='true']")
          && !element.closest("[inert]")
          && element.getClientRects().length > 0);
      firstFocusable?.focus({ preventScroll: true });
      wasSidebarOpen.current = props.isSidebarOpen;
      return;
    }
    if (!isDrawerOpen && wasDrawerOpen && props.isNarrowViewport) {
      const intent = drawerCloseIntent.current;
      drawerCloseIntent.current = "dismiss";
      if (modalOpen) {
        scheduleDrawerFocusRepair(sidebarDrawerFocusTarget(intent));
      } else if (shouldRestoreSidebarDrawerFocus(activeIsBody, activeInSidebar, activeIsToggle, activeInSidebarOverlay)) {
        const target = sidebarDrawerFocusTarget(intent);
        if (target === "toggle") focusSidebarDrawerTarget(target);
        else deferredDrawerFocus.current = target;
      }
      wasSidebarOpen.current = props.isSidebarOpen;
      return;
    }
    // 从宽窗进入窄窗时侧栏由 App 自动收起；只有焦点原本在侧栏或已丢失时才交给切换按钮。
    if (becameNarrow && wasSidebarOpen.current && !props.isSidebarOpen) {
      if (modalOpen) scheduleDrawerFocusRepair("toggle");
      else if (activeInSidebar || activeIsBody || activeInSidebarOverlay) sidebarToggleRef.current?.focus({ preventScroll: true });
    }
    wasSidebarOpen.current = props.isSidebarOpen;
  }, [props.isNarrowViewport, props.isSidebarOpen]);
  // 导航关闭的焦点补位放在 passive effect：子组件的 passive effect 先运行，
  // 待审批卡或消息定位已经拿到焦点时不抢占。
  useEffect(() => {
    const target = deferredDrawerFocus.current;
    if (target === null) return;
    deferredDrawerFocus.current = null;
    const modalOpen = document.querySelector('[aria-modal="true"]') !== null;
    const active = document.activeElement;
    const activeConnected = active !== null && active.isConnected;
    const activeIsBody = active === null || active === document.body;
    const activeVisible = active instanceof HTMLElement && active.getClientRects().length > 0;
    if (shouldRestorePendingSidebarFocus(activeConnected, activeIsBody, activeVisible, modalOpen)) {
      focusSidebarDrawerTarget(target);
    }
  }, [page, props.isNarrowViewport, props.isSidebarOpen]);
  // 聊天内查找的关键词、命中位置与详情开关同样按会话保留，切回后 ⌘F 继续上次查找。
  const sessionFindStates = useRef(new Map<string, FindMemoryState>());
  // 消息上下文编辑跨背景会话保持挂载，保留写入、权威回读与失败核对状态。
  const [contextEditTarget, setContextEditTarget] = useState<{ threadId: string; itemId: string; title: string } | null>(null);
  const openContextEdit = (itemId: string) => {
    const session = props.activeSession;
    if (session && !contextEditTarget) setContextEditTarget({ threadId: session.id, itemId, title: session.title });
  };
  /** 从对话里的回合技能标签跳到「技能与工具」时的一次性聚焦意图。 */
  const [skillFocus, setSkillFocus] = useState<string | null>(null);
  /** 技能页内联编辑器是否有未保存的工作区说明；导航前据此要求确认。 */
  const workspaceInstructionsDirty = useRef(false);
  /** 工作区说明是否正在保存；写入在途时不能离开页面，否则「丢弃」与落盘互相矛盾。 */
  const workspaceInstructionsSaving = useRef(false);
  const [workspaceInstructionsSavingState, setWorkspaceInstructionsSavingState] = useState(false);
  /** 用户确认丢弃后重放原导航意图时临时放行，重放结束立即恢复保护。 */
  const workspaceLeaveBypass = useRef(false);
  const [pendingWorkspaceLeave, setPendingWorkspaceLeave] = useState<WorkspaceLeaveIntent | null>(null);
  useInlineConfirmFocus(pendingWorkspaceLeave !== null && page === "skills" ? pendingWorkspaceLeave.kind : null, () =>
    document.querySelector<HTMLElement>("#workspace-instructions-text:not(:disabled)")
    ?? document.querySelector<HTMLElement>(".context-panel-instructions-editor")
    ?? sidebarMainHeadingRef.current);
  const reportWorkspaceInstructionsDirty = useCallback((dirty: boolean) => {
    workspaceInstructionsDirty.current = dirty;
    // 保存或确认丢弃后旧意图失效；编辑器随导航卸载时也会走到这里。
    if (!dirty) { drawerNavigationPending.current = false; setPendingWorkspaceLeave(null); }
  }, []);
  const reportWorkspaceInstructionsSaving = useCallback((saving: boolean) => {
    workspaceInstructionsSaving.current = saving;
    setWorkspaceInstructionsSavingState(saving);
    if (!saving) { drawerNavigationPending.current = false; setPendingWorkspaceLeave(null); }
  }, []);
  const [messageFocus, setMessageFocus] = useState<{ threadId: string; itemId: string; revealToolBlock?: boolean; offBranch?: boolean; focusApproval?: boolean } | null>(null);
  approvalFocusPendingRef.current = messageFocus?.focusApproval === true;
  /** 跨会话搜索落地后留在目标消息里的关键词；离开会话、再次搜索或点击后清除。 */
  const [searchHighlight, setSearchHighlight] = useState<{ threadId: string; itemId: string; query: string } | null>(null);
  const [settings, setSettings] = useState(false), [search, setSearch] = useState(false), [notifications, setNotifications] = useState(false);
  // 保存应用内模型配置后内核尚未重启：设置页关闭再打开也要说明测试结果来自旧配置。
  const [modelPendingRestart, setModelPendingRestart] = useState(false);
  // 设置页有未保存修改：上报主进程，关窗与应用退出前据此确认，避免凭据随窗口关闭丢失。
  const [settingsDirty, setSettingsDirty] = useState(false);
  useEffect(() => {
    void window.boss?.reportUnsavedDraft?.(settingsDirty);
  }, [settingsDirty]);
  /** 保存回执中内核连接的 generation；内核重建（含崩溃后的自动恢复）后提示随之清除。 */
  const modelPendingGeneration = useRef<number | null>(null);
  const handleModelPendingRestartChange = (pending: boolean, generation?: number): void => {
    if (!pending) {
      modelPendingGeneration.current = null;
      setModelPendingRestart(false);
      return;
    }
    modelPendingGeneration.current = typeof generation === "number" ? generation : null;
    setModelPendingRestart(true);
  };
  // 内核被重建（手动重启、重新连接或崩溃后的自动恢复）会用应用内保存的配置启动；
  // 打开设置时、以及设置打开期间内核恢复就绪时对比连接 generation，待重启提示
  // 随之清除。断开、重连中与读取失败保持现状。
  useEffect(() => {
    if (!settings || !modelPendingRestart) return;
    let cancelled = false;
    void harnessStatus().then(status => {
      if (cancelled || status === null) return;
      if (modelPendingStillApplies(modelPendingGeneration.current, status)) return;
      modelPendingGeneration.current = null;
      setModelPendingRestart(false);
    });
    return () => { cancelled = true; };
  }, [settings, modelPendingRestart, props.harnessUp]);
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [pendingApprovalsTruncated, setPendingApprovalsTruncated] = useState(false);
  /** 每个会话的待审批数量；读取失败时保留上一次结果，不把失败显示成 0。 */
  const [approvalCounts, setApprovalCounts] = useState<Record<string, number>>({});
  /** 最近一次待审批读取失败；铃铛标题据此说明数量可能过期，成功读取后清除。 */
  const [approvalReadFailed, setApprovalReadFailed] = useState(false);
  const [approvalPulse, setApprovalPulse] = useState(0);
  const pendingReload = useRef<() => void>(() => {});
  useEffect(() => {
    // 示例模式与断开的内核不读取审批；读取失败保留上一次数量，不把失败显示成 0。
    if (props.simulateLocal || props.harnessUp === false) { setPendingApprovals(0); setPendingApprovalsTruncated(false); setApprovalCounts({}); setApprovalReadFailed(false); return; }
    let disposed = false;
    // 轮询、聚焦、重新可见与通知防抖共用一次读取；在途期间的刷新合并为一次尾随读取，
    // 否则审批通知恰好撞上慢轮询时，徽标要等到下一次轮询才会更新。
    const reload = createSingleFlightReload(async () => {
      try {
        const result = await listPendingApprovals(100);
        if (disposed) return;
        // 后台轮询与通知面板共用同一口径：持久计数可用时不受列表上限影响。
        const badge = approvalBadgeState(result);
        setPendingApprovals(badge.count);
        setPendingApprovalsTruncated(badge.truncated);
        setApprovalCounts(badge.counts);
        setApprovalReadFailed(false);
      } catch (error) {
        // 保留上一次数量，但让铃铛标题说明数字可能过期；单飞读取统一吞掉失败。
        if (!disposed) setApprovalReadFailed(true);
        throw error;
      }
    // 后台轮询与可见性补跑共用同一判定：只有页面可见时才执行单飞读取。
    }, () => shouldRefreshOnVisibility(document.visibilityState));
    pendingReload.current = reload.run;
    reload.run();
    const timer = window.setInterval(reload.run, 30_000);
    window.addEventListener("focus", reload.run);
    const onVisibility = () => { if (shouldRefreshOnVisibility(document.visibilityState)) reload.run(); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      reload.cancel();
      pendingReload.current = () => {};
      window.clearInterval(timer); window.removeEventListener("focus", reload.run); document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [props.simulateLocal, props.harnessUp]);
  useEffect(() => {
    // 待审批数量同步到应用图标徽标；平台不支持时主进程返回 applied=false，不影响侧栏徽标。
    if (props.simulateLocal) return;
    const api = window.boss;
    if (!api?.setBadgeCount) return;
    void api.setBadgeCount(pendingApprovals).catch(() => {});
  }, [pendingApprovals, props.simulateLocal]);
  useEffect(() => {
    // 内核主动推送审批变化时尽快刷新徽标；连续事件防抖合并为一次读取。
    if (props.simulateLocal || props.harnessUp === false) return;
    const api = window.boss;
    if (!api?.onNotification) return;
    let timer: number | undefined;
    const unsubscribe = api.onNotification(raw => {
      const method = (raw as { method?: unknown }).method;
      // 提示音是可选的本机反馈：只在新审批请求到达且用户开启时播放，失败不影响刷新。
      if (method === "approval/requested" && approvalSoundEnabled()) playApprovalChime();
      if (!isApprovalCountEvent(method)) return;
      if (timer !== undefined) window.clearTimeout(timer);
      timer = window.setTimeout(() => { timer = undefined; setApprovalPulse(previous => previous + 1); pendingReload.current(); }, 250);
    });
    return () => { unsubscribe(); if (timer !== undefined) window.clearTimeout(timer); };
  }, [props.simulateLocal, props.harnessUp]);
  const [settingsSection, setSettingsSection] = useState<SettingsSection>("general");
  const [summaryAvailable, setSummaryAvailable] = useState(() => window.matchMedia("(min-width: 1200px)").matches);
  const [summaryOpen, setSummaryOpen] = useState(() => booleanPreference(preference("summaryOpen", true), true));
  const [pinned, setPinned] = useState<string[]>(() => stringList(preference("pinned", [])));
  const [hidden, setHidden] = useState<string[]>(() => stringList(preference("hidden", [])));
  const [aliases, setAliases] = useState<Record<string, string>>(() => stringRecord(preference("aliases", {})));
  const [groups, setGroups] = useState<ProjectFolder[]>(() => projectFolders(preference("groups", [])));
  const [projectAliases, setProjectAliases] = useState<Record<string, string>>(() => stringRecord(preference("projectAliases", {})));
  const [threadGroups, setThreadGroups] = useState<Record<string, string>>(() => stringRecord(preference("threadGroups", {})));
  const [preferencesSaveFailed, setPreferencesSaveFailed] = useState(false);
  const [sidebarPreferences, setSidebarPreferences] = useState<SidebarPreferences>(() => {
    const saved = preference("sidebar", {});
    const value = saved && typeof saved === "object" && !Array.isArray(saved) ? saved as Partial<SidebarPreferences> : {};
    return { grouping: value.grouping === "list" ? "list" : "project", sort: value.sort === "name" ? "name" : "updated", showRecent: value.showRecent === true, showHidden: value.showHidden === true, showArchived: value.showArchived === true };
  });
  // 归档入口要同时打开分组并展开侧栏；只改偏好时，侧栏收起会让点击看起来没有反应。
  const showArchivedSidebar = () => {
    setSidebarPreferences(previous => ({ ...previous, showArchived: true }));
    if (!props.isSidebarOpen) props.onToggleSidebar();
  };
  // 隐藏入口同样要展开侧栏；归档分组已显示、只是条目被隐藏时，用户应在原地看到结果。
  const showHiddenSidebar = () => {
    setSidebarPreferences(previous => ({ ...previous, showHidden: true }));
    if (!props.isSidebarOpen) props.onToggleSidebar();
  };
  // 归档会话可就地恢复：复用会话列表的恢复处理，成功后由内核事件刷新，输入区提示随归档状态消失。
  const restoreArchivedSession = (() => {
    const session = props.activeSession;
    const archive = props.onArchiveSession;
    return session != null && archive !== undefined ? () => archive(session, false) : undefined;
  })();
  const [newProject, setNewProject] = useState(false), [projectName, setProjectName] = useState("");
  const [rename, setRename] = useState<SessionItem | null>(null), [name, setName] = useState(""), [renameBusy, setRenameBusy] = useState(false);
  const [deleteSession, setDeleteSession] = useState<SessionItem | null>(null), [deleteBusy, setDeleteBusy] = useState(false);
  /** 重命名回执：保存期间控件禁用，失败后把焦点交回触发控件。 */
  const renameFocus = useRef<{ trigger: "input" | "save"; phase: "wait" | "loading" } | null>(null);
  const renameInput = useRef<HTMLInputElement>(null);
  const renameSave = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const pending = renameFocus.current;
    if (!pending) return;
    if (!rename) { renameFocus.current = null; return; }
    if (renameBusy) { renameFocus.current = { ...pending, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    renameFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body;
    const onTrigger = active instanceof HTMLElement && active.dataset.renameAction !== undefined;
    const preferred = pending.trigger === "input" ? renameInput.current : renameSave.current;
    const fallback = pending.trigger === "input" ? renameSave.current : renameInput.current;
    // 触发控件恢复可用时交回它；否则回退到另一个仍可用的控件。
    const target = preferred !== null && !preferred.disabled ? preferred : fallback !== null && !fallback.disabled ? fallback : null;
    if (!shouldFocusRenameTarget(target !== null, idle, onTrigger)) return;
    target?.focus();
  }, [renameBusy, rename]);
  /** 删除回执：删除期间按钮禁用，失败后把焦点交回「删除聊天」。 */
  const deleteFocus = useRef<"wait" | "loading" | null>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const pending = deleteFocus.current;
    if (!pending) return;
    if (!deleteSession) { deleteFocus.current = null; return; }
    if (deleteBusy) { deleteFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    deleteFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body;
    const onTrigger = active === deleteButton.current || (active instanceof HTMLElement && active.dataset.deleteChatAction !== undefined);
    if (!shouldFocusDeleteChatTarget(deleteButton.current !== null, idle, onTrigger)) return;
    deleteButton.current?.focus();
  }, [deleteBusy, deleteSession]);
  const [renameProject, setRenameProject] = useState<ProjectFolder | null>(null), [folderName, setFolderName] = useState("");
  const [removeProject, setRemoveProject] = useState<ProjectFolder | null>(null);
  /** 分别在启动时恢复，不长期保留可能含已删除内容的原始存储快照。 */
  const [draft, updateHomeDraft] = useState(() => restoreComposerDraft(loadComposerDraftStore().home));
  const [sessionDrafts, setSessionDrafts] = useState<Record<string, ComposerDraft>>(() => restoreSessionDrafts(loadComposerDraftStore()));
  // 首页项目选择随草稿恢复；项目是否仍存在由下方 effect 在会话列表就绪后核对。
  const [draftProjectId, setDraftProjectId] = useState(() => loadComposerDraftStore().home?.projectId ?? "");
  const deletedSessionDraftIds = useRef(new Set<string>());
  const draftRef = useRef(draft); draftRef.current = draft;
  const sessionDraftsRef = useRef(sessionDrafts); sessionDraftsRef.current = sessionDrafts;
  const draftProjectIdRef = useRef(draftProjectId); draftProjectIdRef.current = draftProjectId;
  /** 防抖保存、关闭补写与删除后的即时保存共用同一快照入口，避免遗漏首页项目字段。 */
  const persistDrafts = () => saveComposerDrafts(draftRef.current, sessionDraftsRef.current, undefined, Date.now(), draftProjectIdRef.current);
  useEffect(() => {
    const timer = window.setTimeout(persistDrafts, 300);
    return () => window.clearTimeout(timer);
  }, [draft, sessionDrafts, draftProjectId]);
  useEffect(() => {
    // 防抖窗口内关闭窗口或重载时补写一次，避免最后 300ms 的输入丢失。
    const flush = () => persistDrafts();
    window.addEventListener("pagehide", flush);
    window.addEventListener("beforeunload", flush);
    return () => { window.removeEventListener("pagehide", flush); window.removeEventListener("beforeunload", flush); };
  }, []);
  const setDraft = (text: string) => updateHomeDraft(previous => withDraftText(previous, text));
  const resetDraft = () => updateHomeDraft(createComposerDraft());
  const sessionDraftId = props.activeSession?.id ?? "conversation";
  const sessionDraft = sessionDrafts[sessionDraftId] ?? createComposerDraft("session:" + sessionDraftId);
  const updateSessionDraft: UpdateComposerDraft = change => setSessionDrafts(previous => {
    // 删除成功后，旧组件的附件读取等迟到回调不能为同一会话重新创建草稿。
    if (deletedSessionDraftIds.current.has(sessionDraftId)) return previous;
    const current = previous[sessionDraftId] ?? createComposerDraft("session:" + sessionDraftId);
    const next = change(current);
    return next === current ? previous : { ...previous, [sessionDraftId]: next };
  });
  // 工作区模板等待用户确认替换的首页草稿；首页渲染确认条，写入或取消后清空。
  const [pendingTemplate, setPendingTemplate] = useState<string | null>(null);
  const [pendingNewTask, setPendingNewTask] = useState<{ projectId: string; draft: ComposerDraft } | null>(null);
  const [tools, setTools] = useState<ToolSummary[]>([]);
  const [toolCatalogState, setToolCatalogState] = useState<ToolCatalogState>("unavailable");
  const [toolCatalogError, setToolCatalogError] = useState("");
  const [skills, setSkills] = useState<SkillDescriptor[]>([]);
  const [skillCatalogState, setSkillCatalogState] = useState<SkillCatalogState>("unavailable");
  const [skillCatalogError, setSkillCatalogError] = useState("");
  const [skillRoot, setSkillRoot] = useState<string | null>(null);
  const [skillUserRoot, setSkillUserRoot] = useState<string | null>(null);
  const [skillProblems, setSkillProblems] = useState<SkillProblem[]>([]);
  // 内核如实报告清单是否被截断：界面不能用不完整清单断言总数。
  const [skillSkillsTruncated, setSkillSkillsTruncated] = useState(false);
  const [skillProblemsTruncated, setSkillProblemsTruncated] = useState(false);
  const [skillCandidatesTruncated, setSkillCandidatesTruncated] = useState(false);
  const [skillRefresh, setSkillRefresh] = useState(0);
  // 工具清单读取失败或为空时允许手动重读，不要求用户重启应用或切换页面。
  const [toolRefresh, setToolRefresh] = useState(0);
  // 技能管理是工作区操作，弹窗生命周期独立于背景页面与活动会话。
  const [skillDialog, setSkillDialog] = useState<WorkspaceSkillDialog | null>(null);
  const [skillMutationNotice, setSkillMutationNotice] = useState("");
  const [skillMutationRevision, setSkillMutationRevision] = useState(0);
  // 删除回执带单调 token：目录刷新移除技能后，技能页据此把焦点移到相邻条目。
  const [skillDeleted, setSkillDeleted] = useState<{ id: string; token: number } | null>(null);
  // 新建回执带单调 token：目录刷新出现技能后，技能页据此选中并聚焦新条目。
  const [skillCreated, setSkillCreated] = useState<{ id: string; token: number } | null>(null);
  // 保存回执带单调 token：正文重读完成、编辑入口重新出现后，技能页据此把焦点交回该入口。
  const [skillSaved, setSkillSaved] = useState<{ id: string; token: number } | null>(null);
  const openSkillDialog = (dialog: WorkspaceSkillDialog) => { setSkillMutationNotice(""); setSkillDialog(dialog); };
  const skillChanged = (notice: string) => {
    setSkillDialog(null);
    setSkillMutationNotice(notice);
    setSkillMutationRevision(previous => previous + 1);
    setSkillRefresh(previous => previous + 1);
  };
  // 技能操作确认只描述本次停留；离开技能页后不再作为刚发生的回执展示。
  useEffect(() => { if (page !== "skills") setSkillMutationNotice(""); }, [page]);
  const [history, setHistory] = useState<Route[]>([{ page: "home" }]), [cursor, setCursor] = useState(0);
  const cursorRef = useRef(cursor); cursorRef.current = cursor;
  const historyRef = useRef(history); historyRef.current = history;
  const hasConversation = page === "home" && !props.isHomeView && Boolean(props.activeSession);
  const loginThreadId = props.activeSession?.id ?? "";
  const browserOpen = hasConversation && login.panelThreadId === loginThreadId;
  const loginStatus = login.status.threadId === loginThreadId ? login.status : undefined;
  const baseFolders = [...props.folders, ...groups.filter(group => !props.folders.some(folder => folder.id === group.id))];
  const sessions = [...new Map(baseFolders.flatMap(folder => folder.sessions).map(session => [session.id, session])).values()];
  // 最近聊天空态要区分归档分组是否存在可查看的会话；被本地隐藏的归档聊天不能算作可查看。
  const archivedVisibleCount = archivedSessions(sessions, new Set(hidden), sidebarPreferences.showHidden).length;
  const allFolders = baseFolders.map(folder => ({ ...folder, name: projectAliases[folder.id] || folder.name,
    sessions: sessions.filter(session => (baseFolders.some(item => item.id === threadGroups[session.id]) ? threadGroups[session.id] : session.projectId) === folder.id)
      .map(session => ({ ...session, title: aliases[session.id] || session.title })),
  }));
  const currentProject = allFolders.find(folder => folder.sessions.some(session => session.id === props.activeSession?.id));
  // 恢复的首页项目只在项目仍存在时生效：本地分组会随偏好同步加载，内核项目列表到达后同样核对；
  // 项目已移除或 id 无效时回到「不指定项目」，不阻断正文与技能的恢复。
  useEffect(() => {
    if (!draftProjectId) return;
    if (allFolders.some(folder => folder.id === draftProjectId)) return;
    // 内核列表尚未加载时保留，避免把「还没读到」误判成「项目不存在」。
    if (window.boss && props.sessionsLoaded !== true) return;
    setDraftProjectId("");
  }, [allFolders, draftProjectId, props.sessionsLoaded]);
  const title = page === "home" ? props.isHomeView ? "BOSS Harness" : aliases[props.activeSession?.id ?? ""] || props.activeSession?.title || "新聊天" : { recents: "最近聊天", library: "资料库", skills: "技能与工具" }[page];
  // 旧版本只写本机别名：连接内核后把遗留名称一次性写回内核，并删除本机别名。
  // 失败保留别名、不提示，下次启动再试；卸载后不再发起后续写入。
  const aliasMigrationStarted = useRef(false);
  const aliasMigrationAlive = useRef(true);
  const sessionsRef = useRef(sessions); sessionsRef.current = sessions;
  useEffect(() => {
    // StrictMode 会在开发环境重跑副作用：重新挂载时恢复存活标记，避免迁移循环被上一次清理中止。
    aliasMigrationAlive.current = true;
    return () => { aliasMigrationAlive.current = false; };
  }, []);
  useEffect(() => {
    if (aliasMigrationStarted.current || props.simulateLocal || props.harnessUp !== true || !props.onRenameSession) return;
    if (!sessions.length) return;
    aliasMigrationStarted.current = true;
    const plan = planAliasMigrations(aliases, sessions);
    if (plan.drop.length > 0) {
      setAliases(previous => {
        const next = { ...previous };
        for (const id of plan.drop) delete next[id];
        return next;
      });
    }
    if (!plan.rename.length) return;
    const rename = props.onRenameSession;
    void (async () => {
      for (const { session, name } of plan.rename) {
        if (!aliasMigrationAlive.current) return;
        // 会话已被其他入口更新（例如手动重命名）时放弃旧别名，避免覆盖较新的标题。
        const current = sessionsRef.current.find(item => item.id === session.id);
        if (!current || current.title !== session.title) continue;
        let renamed = false;
        try { renamed = await rename(session, name, { silent: true }); }
        catch { renamed = false; }
        if (!renamed || !aliasMigrationAlive.current) continue;
        setAliases(previous => {
          const stored = previous[session.id];
          if (typeof stored !== "string" || stored.trim() !== name) return previous;
          const next = { ...previous };
          delete next[session.id];
          return next;
        });
      }
    })();
  }, [sessions, aliases, props.simulateLocal, props.harnessUp, props.onRenameSession]);
  const pushRoute = (route: Route) => {
    const previous = historyRef.current, current = previous[cursorRef.current];
    if (current?.page === route.page && current.sessionId === route.sessionId) return;
    const next = [...previous.slice(0, cursorRef.current + 1), route];
    historyRef.current = next; cursorRef.current = next.length - 1; setHistory(next); setCursor(next.length - 1);
  };
  const routeReachable = (route: Route): boolean =>
    route.page !== "home" || !route.sessionId || sessions.some(session => session.id === route.sessionId);
  /** 技能页的工作区说明草稿只存在于编辑器内；离开页面前必须先由用户确认。 */
  const workspaceLeaveBlocked = (): boolean =>
    page === "skills" && (workspaceInstructionsDirty.current || workspaceInstructionsSaving.current) && !workspaceLeaveBypass.current;
  const closeSidebarDrawer = (intent: SidebarDrawerCloseIntent): void => {
    if (pendingDrawerFocus.current !== null) pendingDrawerFocus.current = sidebarDrawerFocusTarget(intent);
    if (!props.isNarrowViewport || !props.isSidebarOpen) return;
    if (intent === "navigation") drawerNavigationPending.current = true;
    drawerCloseIntent.current = intent;
    props.onToggleSidebar();
  };
  const toggleSidebar = (): void => {
    if (props.isNarrowViewport && props.isSidebarOpen) drawerCloseIntent.current = "dismiss";
    props.onToggleSidebar();
  };
  const openRoute = (route: Route, record = true, keepFocus = false): boolean => {
    // 历史栈里可能残留已删除会话的路由：保持当前视图，不记录、也不拿它去开新任务。
    if (!routeReachable(route)) { drawerNavigationPending.current = false; return false; }
    // 技能页整块内容会随页面卸载；先保留导航意图，等用户确认后再离开。
    if (route.page !== "skills" && workspaceLeaveBlocked()) {
      closeSidebarDrawer("navigation");
      setPendingWorkspaceLeave({ kind: "route", route, record, keepFocus });
      return false;
    }
    closeSidebarDrawer("navigation");
    if (drawerNavigationPending.current) {
      drawerNavigationPending.current = false;
      deferredDrawerFocus.current = "main";
    }
    // 离开首页草稿或进入会话时作废待确认操作，避免返回后继续执行旧的替换或丢弃。
    if (route.page !== "home" || route.sessionId) { setPendingTemplate(null); setPendingNewTask(null); }
    if (record) pushRoute(route);
    // 一次定位意图只服务创建它的那次跳转；普通导航先作废，否则切回同一会话时
    // 会补做一次用户并未请求的滚动与高亮。显式定位的跳转通过 keepFocus 保留。
    if (!keepFocus) setMessageFocus(null);
    setSkillFocus(null);
    setPage(route.page);
    if (route.page === "home") {
      const session = allFolders.flatMap(folder => folder.sessions).find(item => item.id === route.sessionId);
      if (session) { setHidden(prev => prev.filter(id => id !== session.id)); props.onSelectSession(session); }
      else props.onNewTask();
    }
    return true;
  };
  const startEmptyTask = (projectId = "") => {
    setPendingTemplate(null); setPendingNewTask(null);
    resetDraft(); setDraftProjectId(projectId); openRoute({ page: "home" });
  };
  const requestNewTask = (projectId = "") => {
    if (workspaceLeaveBlocked()) {
      closeSidebarDrawer("navigation");
      setPendingWorkspaceLeave({ kind: "new-task", projectId });
      return;
    }
    setPendingTemplate(null);
    if (homeDraftHasContent(draftRef.current)) {
      setPendingNewTask({ projectId, draft: draftRef.current });
      openRoute({ page: "home" });
      return;
    }
    startEmptyTask(projectId);
  };
  const newTask = () => requestNewTask();
  // 工作区模板入口：草稿非空时不能直接 reset，否则正文、附件与技能会被静默清空。
  // 回到首页交给首页确认条处理，确认后才替换；取消则原样保留。
  const useTemplate = (template: string) => {
    if (workspaceLeaveBlocked()) {
      closeSidebarDrawer("navigation");
      setPendingWorkspaceLeave({ kind: "template", template });
      return;
    }
    setPendingNewTask(null);
    if (templateFillIntent(draftRef.current, template) === "confirm") {
      setPendingTemplate(template);
      openRoute({ page: "home" });
      return;
    }
    // 模板只替换正文；首页已选招聘项目是独立的任务上下文，确认替换与建议卡都保留它，
    // 快速路径也不能借新建空任务把项目静默清掉。
    startEmptyTask(draftProjectIdRef.current);
    setDraft(template);
  };
  // 技能入口只并入技能，保留首页正文与附件；不能走 newTask()。
  // 从工作区页进入时切回首页；已在首页时原地并入，不再重置草稿。
  const useSkillInNewChat = (skillId: string) => {
    // 确认前不能把技能并入首页草稿：取消离开时首页应保持原样。
    if (page !== "home" && workspaceLeaveBlocked()) {
      closeSidebarDrawer("navigation");
      setPendingWorkspaceLeave({ kind: "skill", skillId });
      return;
    }
    if (page !== "home") openRoute({ page: "home" });
    updateHomeDraft(previous => withHomeDraftSkill(previous, skillId));
  };
  // 确认条结论：应用模板时清空旧草稿后再写入，取消只丢弃待定模板。
  const resolveTemplate = (apply: boolean) => {
    // 读取或转交中的草稿仍需处理迟到结果，不能由模板重置身份；取消始终可用。
    if (apply && (draftRef.current.pendingReads > 0 || draftRef.current.submitting)) return;
    const template = pendingTemplate;
    setPendingTemplate(null);
    if (apply && template !== null) { resetDraft(); setDraft(template); }
  };
  const resolveNewTask = (discard: boolean) => {
    if (discard && (draftRef.current.pendingReads > 0 || draftRef.current.submitting)) return;
    const pending = pendingNewTask;
    setPendingNewTask(null);
    // 确认只适用于展示时的草稿，期间发生编辑或异步读取完成都不能沿用旧确认。
    if (discard && pending?.draft === draftRef.current) startEmptyTask(pending.projectId);
  };
  useEffect(() => {
    // 继续编辑或更改项目说明用户已接手，收起旧的替换和丢弃意图。
    setPendingTemplate(null); setPendingNewTask(null);
  }, [draft, draftProjectId]);
  const newTaskInProject = (folder: ProjectFolder) => requestNewTask(folder.id);
  const openSettings = (section: SettingsSection = "general") => { setSettingsSection(section); setSettings(true); };
  const startInProject = async (prompt: string, domainId: string, provider: string, modelId: string, skillIds: string[] = []) => {
    const projectId = draftProjectId;
    const outcome = await props.onStartSessionWithPrompt(prompt, domainId, provider, modelId, skillIds);
    // 会话可能已经建立而首条消息没送达：分组仍要记在真实会话上，结果按状态归一给输入区。
    const session = createdSession(outcome);
    if (session && projectId) setThreadGroups(prev => ({ ...prev, [session.id]: projectId }));
    return sessionStartSendOutcome(outcome);
  };
  const select = (session: SessionItem, keepFocus = false) => { setSearchHighlight(null); openRoute({ page: "home", sessionId: session.id }, true, keepFocus); };
  const openMessage = (session: SessionItem, itemId: string, revealToolBlock = false, query = "", offBranch = false, focusApproval = false) => {
    setMessageFocus({ threadId: session.id, itemId, revealToolBlock, offBranch, focusApproval });
    select(session, true);
    // 搜索命中才保留关键词；审批通知等没有查询词的定位不产生高亮。
    setSearchHighlight(query.trim() ? { threadId: session.id, itemId, query: query.trim() } : null);
  };
  /**
   * 通知定位意图：会话列表尚未加载时先保留，列表就绪后再应用或放弃。
   * 系统通知的主场景是窗口被关闭后重建，此时 `thread/list` 必然晚于定位载荷。
   */
  const [approvalFocus, setApprovalFocus] = useState<{ threadId: string; itemId: string } | null>(null);
  const [threadFocus, setThreadFocus] = useState<{ threadId: string } | null>(null);
  useEffect(() => {
    if (props.simulateLocal) return;
    const api = window.boss;
    if (!api?.onApprovalFocus) return;
    return api.onApprovalFocus(value => {
      const target = readApprovalFocus(value);
      if (target) setApprovalFocus(target);
    });
  }, [props.simulateLocal]);
  useEffect(() => {
    if (props.simulateLocal) return;
    const api = window.boss;
    if (!api?.onThreadFocus) return;
    return api.onThreadFocus(value => {
      const target = readThreadFocus(value);
      if (target) setThreadFocus(target);
    });
  }, [props.simulateLocal]);
  useEffect(() => {
    if (!approvalFocus) return;
    const session = allFolders.flatMap(folder => folder.sessions).find(item => item.id === approvalFocus.threadId);
    const resolution = focusResolution(props.sessionsLoaded === true, Boolean(session));
    if (resolution === "drop") { setApprovalFocus(null); return; }
    // 等待列表时保持当前视图；只有真正找到会话才应用，绝不新建任务。
    if (!session) return;
    setApprovalFocus(null);
    setMessageFocus({ threadId: approvalFocus.threadId, itemId: approvalFocus.itemId, focusApproval: true });
    openRoute({ page: "home", sessionId: session.id }, true, true);
  }, [approvalFocus, allFolders, props.sessionsLoaded]);
  useEffect(() => {
    if (!threadFocus) return;
    const session = allFolders.flatMap(folder => folder.sessions).find(item => item.id === threadFocus.threadId);
    const resolution = focusResolution(props.sessionsLoaded === true, Boolean(session));
    if (resolution === "drop") { setThreadFocus(null); return; }
    if (!session) return;
    setThreadFocus(null);
    setMessageFocus(null);
    select(session);
  }, [threadFocus, allFolders, props.sessionsLoaded]);
  const confirmRenameSession = async () => {
    const target = rename;
    const nextName = name.trim();
    if (!target || renameBusy || !nextName) return;
    if (codePointLength(nextName) > MAX_ALIAS_LENGTH) return;
    // 无内核桥接（浏览器预览）时保留原本地别名行为；有桥接则必须写入内核，失败不静默回退。
    if (!props.onRenameSession) {
      setAliases(previous => ({ ...previous, [target.id]: nextName }));
      setRename(null);
      return;
    }
    // 提交来源：回车停留在输入框，点击时焦点在「保存」按钮。
    const active = document.activeElement;
    renameFocus.current = { trigger: active === renameSave.current ? "save" : "input", phase: "wait" };
    setRenameBusy(true);
    let renamed = false;
    try { renamed = await props.onRenameSession(target, nextName); }
    catch { renamed = false; }
    finally { setRenameBusy(false); }
    if (!renamed) return;
    // 内核已成为标题的唯一真值来源：清掉旧别名，避免本机显示名与持久化标题分叉。
    const id = target.id;
    setAliases(previous => { if (!(id in previous)) return previous; const next = { ...previous }; delete next[id]; return next; });
    // 成功会关闭弹窗，不结算焦点回执。
    renameFocus.current = null;
    setRename(null);
  };
  // 删除会话时按 id 幂等清理本机状态：删除回执与内核通知（回执丢失时仍会触发）共用。
  const forgetSessionLocalState = (id: string): void => {
    deletedSessionDraftIds.current.add(id);
    const removeDraft = (previous: Record<string, ComposerDraft>) => {
      if (!(id in previous)) return previous;
      const next = { ...previous }; delete next[id]; return next;
    };
    // 立即同步关闭补写的快照与本地存储，不等待渲染提交或 300ms 防抖。
    sessionDraftsRef.current = removeDraft(sessionDraftsRef.current);
    setSessionDrafts(removeDraft);
    persistDrafts();
    // 消息反馈按会话 id 分条保存：随权威删除一并移除，其他会话原样保留。
    const feedback = readStoredMessageFeedback();
    const remainingFeedback = clearThreadFeedback(feedback, id);
    if (remainingFeedback !== feedback) saveStoredMessageFeedback(remainingFeedback);
    // 会话已不存在：同时清掉只存在于本设备的隐藏、置顶、别名与分组记录。
    setPinned(previous => previous.filter(item => item !== id));
    setHidden(previous => previous.filter(item => item !== id));
    setAliases(previous => { if (!(id in previous)) return previous; const next = { ...previous }; delete next[id]; return next; });
    setThreadGroups(previous => { if (!(id in previous)) return previous; const next = { ...previous }; delete next[id]; return next; });
  };
  useEffect(() => {
    // 删除通知可能与回执先后到达；回执丢失时通知已到，草稿、反馈与本地偏好
    // 不能留在本机。清理幂等，重复通知与回执双触发安全。
    const unsubscribe = window.boss?.onNotification(notification => {
      if (notification.method !== "thread/deleted") return;
      const params = notification.params && typeof notification.params === "object"
        ? notification.params as Record<string, unknown> : {};
      if (typeof params.deletedThreadId !== "string") return;
      forgetSessionLocalState(params.deletedThreadId);
      // 删除回执丢失（超时等）时确认框会残留：通知命中同一会话时一并收起。
      setDeleteSession(previous => (previous?.id === params.deletedThreadId ? null : previous));
    });
    return () => unsubscribe?.();
  }, []);
  const confirmDeleteSession = async () => {
    const target = deleteSession;
    if (!target || deleteBusy || !props.onDeleteSession) return;
    deleteFocus.current = "wait";
    setDeleteBusy(true);
    let removed = false;
    try { removed = await props.onDeleteSession(target); }
    catch { removed = false; }
    finally { setDeleteBusy(false); }
    if (!removed) return;
    const id = target.id;
    forgetSessionLocalState(id);
    // 历史栈里的旧路由同样失效：移除并修正光标，前进/后退按钮状态随之更新。
    const pruned = dropSessionHistory(historyRef.current, cursorRef.current, id);
    if (pruned) { historyRef.current = pruned.routes; cursorRef.current = pruned.cursor; setHistory(pruned.routes); setCursor(pruned.cursor); }
    // 成功会关闭弹窗，不结算焦点回执。
    deleteFocus.current = null;
    setDeleteSession(null);
  };
  const loginEntry = async (direct = false, confirmedLeave = false) => {
    if (!window.boss || loginEntryFlight.current) return;
    loginEntryFlight.current = true;
    try {
      // 确认前不创建登录会话、不打开扫码面板；设置弹窗会遮住页内确认条，先收起设置。
      if (!confirmedLeave && workspaceLeaveBlocked()) {
        setSettings(false);
        closeSidebarDrawer("navigation");
        setPendingWorkspaceLeave({ kind: "login", direct });
        return;
      }
      const activeLogin = ["opening", "waiting", "saving"].includes(login.status.state);
      const owner = activeLogin
        ? sessions.find(session => session.id === login.status.threadId) : undefined;
      // 归属会话已删除时，主进程仍托管该登录并拒绝其他会话打开；列表已完整加载后先取消旧
      // attempt，让本次入口继续，而不是把一个已不存在的会话说成本机连接故障。
      if (activeLogin && !owner && props.sessionsLoaded === true && login.status.threadId) {
        await login.cancel(login.status.threadId);
      }
      const target = owner ?? (!props.isHomeView ? props.activeSession : null) ?? await props.onCreateConnectionSession();
      if (!target) { drawerNavigationPending.current = false; return; }
      setSettings(false); setPage("home");
      pushRoute({ page: "home", sessionId: target.id });
      // 直接切换会话同样作废待处理的定位意图。
      setMessageFocus(null);
      props.onSelectSession(target);
      if (drawerNavigationPending.current) {
        drawerNavigationPending.current = false;
        deferredDrawerFocus.current = "main";
      }
      if (direct) void login.open(target.id); else login.show(target.id);
    } finally { loginEntryFlight.current = false; }
  };
  const go = (delta: number) => {
    // 跳过已删除会话留下的失效路由，落到最近一个仍可打开的位置。
    const next = nextReachableIndex(historyRef.current, cursorRef.current, delta, routeReachable);
    if (next < 0) { drawerNavigationPending.current = false; return false; }
    const route = historyRef.current[next]!;
    if (route.page !== "skills" && workspaceLeaveBlocked()) { closeSidebarDrawer("navigation"); setPendingWorkspaceLeave({ kind: "history", delta }); return false; }
    const applied = openRoute(route, false);
    // 未实际导航时不移动历史光标，避免返回 / 前进按钮与当前视图错位。
    if (applied) { cursorRef.current = next; setCursor(next); }
    return applied;
  };
  const resolveWorkspaceLeave = (discard: boolean) => {
    // 保存在途时写入已经发出，不能借「丢弃」绕过保护离开页面。
    if (workspaceInstructionsSaving.current) return;
    const pending = pendingWorkspaceLeave;
    setPendingWorkspaceLeave(null);
    if (!discard || !pending) { drawerNavigationPending.current = false; return; }
    // 登录入口可能等待创建会话，不能沿用同步放行；由登录流程自己带确认标记。
    if (pending.kind === "login") { void loginEntry(pending.direct, true); return; }
    // 其余意图都在同一次事件里同步完成导航；只在重放期间放行，失败时保留草稿保护。
    workspaceLeaveBypass.current = true;
    try {
      if (pending.kind === "route") openRoute(pending.route, pending.record, pending.keepFocus);
      else if (pending.kind === "history") go(pending.delta);
      else if (pending.kind === "new-task") requestNewTask(pending.projectId);
      else if (pending.kind === "template") useTemplate(pending.template);
      else useSkillInNewChat(pending.skillId);
    } finally {
      workspaceLeaveBypass.current = false;
    }
  };
  useEffect(() => {
    const media = window.matchMedia("(min-width: 1200px)");
    const update = () => setSummaryAvailable(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    if (!props.isHomeView && props.activeSession && page === "home") pushRoute({ page: "home", sessionId: props.activeSession.id });
  }, [props.activeSession?.id, props.isHomeView]);
  useEffect(() => {
    const entries: Record<string, unknown> = { summaryOpen, pinned, hidden, aliases, groups, projectAliases, threadGroups, sidebar: sidebarPreferences };
    let failed = false;
    for (const [key, value] of Object.entries(entries)) { try { localStorage.setItem(UI_STORAGE_PREFIX + key, JSON.stringify(value)); } catch { failed = true; } }
    // 写入失败时界面不能再承诺「保存在此设备上」：分组与别名只在本次运行有效。
    setPreferencesSaveFailed(failed);
  }, [summaryOpen, pinned, hidden, aliases, groups, projectAliases, threadGroups, sidebarPreferences]);
  useEffect(() => {
    let current = true;
    setTools([]);
    setToolCatalogError("");
    if (!props.harnessUp || !window.boss) { setToolCatalogState("unavailable"); return () => { current = false; }; }
    setToolCatalogState("loading");
    void listTools().then(result => {
      if (!current) return;
      setTools(result);
      setToolCatalogState(result.length ? "ready" : "empty");
    }).catch(cause => {
      // 读取失败不能显示成「没有工具」：旧清单作废，但状态要如实标为失败。
      if (!current) return;
      setTools([]);
      setToolCatalogError(harnessErrorText(cause));
      setToolCatalogState("error");
    });
    return () => { current = false; };
  }, [props.harnessUp, toolRefresh]);
  useEffect(() => {
    let current = true;
    setSkillCatalogError("");
    if (!props.harnessUp || !window.boss) {
      // 断开或预览时旧目录已不可用，立即清空，避免继续展示可能过期的技能。
      setSkills([]);
      setSkillRoot(null);
      setSkillUserRoot(null);
      setSkillProblems([]);
      setSkillSkillsTruncated(false);
      setSkillProblemsTruncated(false);
      setSkillCandidatesTruncated(false);
      setSkillCatalogState("unavailable");
      return () => { current = false; };
    }
    // 刷新期间保留上一次成功读取的目录与选中项；读取失败的分支仍会清空。
    setSkillCatalogState("loading");
    void listSkills().then(result => {
      if (!current) return;
      setSkills(result.skills);
      setSkillRoot(result.root);
      setSkillUserRoot(result.userRoot);
      setSkillProblems(result.problems);
      setSkillSkillsTruncated(result.skillsTruncated);
      setSkillProblemsTruncated(result.problemsTruncated);
      setSkillCandidatesTruncated(result.candidatesTruncated);
      // 全部文件都未能加载时仍按 empty 处理，但问题清单会说明原因。
      setSkillCatalogState(result.skills.length ? "ready" : "empty");
    }).catch(cause => {
      // 读取失败不能显示成「没有技能」：旧清单作废，但状态要如实标为失败并保留原因。
      if (!current) return;
      setSkills([]);
      setSkillRoot(null);
      setSkillUserRoot(null);
      setSkillProblems([]);
      setSkillSkillsTruncated(false);
      setSkillProblemsTruncated(false);
      setSkillCandidatesTruncated(false);
      setSkillCatalogError(harnessErrorText(cause));
      setSkillCatalogState("error");
    });
    return () => { current = false; };
  }, [props.harnessUp, skillRefresh]);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      if (!event.metaKey && !event.ctrlKey) return;
      if (isCommandChord(event, "k")) { event.preventDefault(); setSearch(true); }
      if (isNotificationsShortcut(event)) { event.preventDefault(); setNotifications(true); }
      if (isCommandChord(event, "n")) { event.preventDefault(); newTask(); }
      if (isCommandChord(event, ",")) { event.preventDefault(); openSettings(); }
      if (isCommandChord(event, "b", { alt: true }) && summaryAvailable) { event.preventDefault(); setSummaryOpen(prev => !prev); }
      if (isCommandChord(event, "[")) { event.preventDefault(); go(-1); }
      if (isCommandChord(event, "]")) { event.preventDefault(); go(1); }
    };
    window.addEventListener("keydown", handle); return () => window.removeEventListener("keydown", handle);
  });
  const exportChat = () => {
    if (!hasConversation) return;
    const markdown = exportMarkdown(title, props.messages);
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a"); link.href = url; link.download = title.replace(/[\\/:*?"<>|]/g, "_") + ".md"; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  // 与内核 `thread/name/set` 的 500 字符上限一致；HTML `maxLength` 按 UTF-16 码元，
  // 500 个码点最多占 1000 个码元，用 2× 作输入安全网不会拦住合法名称。
  const renameNameLength = codePointLength(name.trim());
  const renameNameTooLong = rename !== null && renameNameLength > MAX_ALIAS_LENGTH;
  // 项目显示名称保存在本机，上限同样按码点计数；HTML `maxLength` 按 UTF-16 码元，
  // 用 2× 作输入安全网，超限时提示并禁用提交。
  const projectNameTooLongInput = projectNameTooLong(projectName.trim());
  const folderNameTooLongInput = projectNameTooLong(folderName.trim());
  return <>
    <div className={`app-container ${window.boss ? "native-window" : "browser-window"} ${browserOpen ? `with-browser${login.expanded ? " browser-expanded" : ""}` : summaryOpen && hasConversation ? "with-summary" : ""}`}>
      <TitleBar summaryAvailable={summaryAvailable && !browserOpen} hasConversation={hasConversation} title={title} isSidebarOpen={props.isSidebarOpen} isSummaryOpen={summaryOpen && !browserOpen} canGoBack={nextReachableIndex(history, cursor, -1, routeReachable) >= 0} canGoForward={nextReachableIndex(history, cursor, 1, routeReachable) >= 0} onBack={() => go(-1)} onForward={() => go(1)} onToggleSidebar={toggleSidebar} sidebarToggleRef={sidebarToggleRef} onToggleSummary={() => setSummaryOpen(!summaryOpen)} onNewTask={newTask} onOpenSettings={() => openSettings()} onOpenRewind={props.onOpenRewind} onOpenContext={props.onOpenContext} onOpenUsage={props.onOpenUsage} onOpenExport={props.onOpenExport} onOpenBranches={props.sessionBranches ? () => props.sessionBranches?.onOpen() : undefined} onRename={() => { if (props.activeSession) { setRename(props.activeSession); setName(title); } }} onPin={() => { const id = props.activeSession?.id; if (id) setPinned(prev => prev.includes(id) ? prev.filter(item => item !== id) : [...prev, id]); }} isPinned={pinned.includes(props.activeSession?.id ?? "")} onDelete={() => { if (props.activeSession) setDeleteSession(props.activeSession); }} onExport={exportChat} browserOpen={browserOpen} onOpenBrowser={window.boss ? () => { if (browserOpen) login.closePanel(); else void loginEntry(); } : undefined} />
      <div className="workspace-layout">
        <NavigationRail page={page} isDark={props.isDark} harnessUp={props.harnessUp ?? false} onToggleTheme={props.onToggleTheme} onOpenShortcuts={props.onOpenShortcuts} onNavigate={next => openRoute({ page: next })} onOpenSettings={openSettings} onOpenCockpit={props.onOpenCockpit} onOpenSideChat={props.onOpenSideChat} />
        <div className="workspace-surface">
          <ProjectSidebar isOpen={props.isSidebarOpen} folders={allFolders} activeSessionId={props.activeSession?.id ?? null} isHomeView={props.isHomeView || page !== "home"} pinned={pinned} preferencesSaveFailed={preferencesSaveFailed}
            hiddenSessionIds={hidden} onUnhideSession={id => setHidden(prev => prev.filter(item => item !== id))}
            preferences={sidebarPreferences} onPreferencesChange={setSidebarPreferences} localGroupIds={groups.map(group => group.id)} onSelectSession={select} onNewTask={newTask} onNewTaskInProject={newTaskInProject} onSearch={() => setSearch(true)} onOpenSettings={() => openSettings()} onRecents={() => openRoute({ page: "recents" })} onNewProject={() => setNewProject(true)} pendingApprovals={pendingApprovals} pendingApprovalsTruncated={pendingApprovalsTruncated} approvalReadFailed={approvalReadFailed} approvalCounts={approvalCounts} completedUnread={props.completedUnread} onNotifications={() => setNotifications(true)}
            onRename={session => { setRename(session); setName(session.title); }} onPin={id => setPinned(prev => prev.includes(id) ? prev.filter(item => item !== id) : [...prev, id])} onHide={id => setHidden(prev => [...prev.filter(item => item !== id), id])} onDelete={setDeleteSession}
            onArchive={session => { void props.onArchiveSession?.(session, true); }} onUnarchive={session => { void props.onArchiveSession?.(session, false); }}
            onMoveSession={(id, folderId) => setThreadGroups(prev => ({ ...prev, [id]: folderId }))} onRenameProject={folder => { setRenameProject(folder); setFolderName(folder.name); }} onRemoveProject={setRemoveProject} mainHeadingRef={sidebarMainHeadingRef} />
          <main ref={mainCanvasRef} className="main-canvas" tabIndex={-1} inert={isSidebarDrawer}>
            {pendingWorkspaceLeave && page === "skills" && <div className="home-suggestion-confirm workspace-leave-confirm" role="alert" data-workspace-leave-confirm>
              {workspaceInstructionsSavingState ? <>
                <span>工作区常驻说明正在保存；完成前不能离开「技能与工具」页。</span>
                <button type="button" onClick={() => setPendingWorkspaceLeave(null)}>知道了</button>
              </> : <>
                <span>工作区常驻说明还有未保存的修改；离开「技能与工具」页会丢弃它们。</span>
                <button type="button" onClick={() => resolveWorkspaceLeave(true)}>丢弃并离开</button>
                <button type="button" onClick={() => resolveWorkspaceLeave(false)}>继续编辑</button>
              </>}
            </div>}
            {page !== "home" ? <WorkspacePages page={page} folders={allFolders} messages={props.messages} onSelect={select} onNewTask={newTask} onDraft={useTemplate} tools={tools} toolCatalogState={toolCatalogState} toolCatalogError={toolCatalogError} onRefreshTools={() => setToolRefresh(previous => previous + 1)} skills={skills} skillCatalogState={skillCatalogState} skillCatalogError={skillCatalogError} onRefreshSkills={() => setSkillRefresh(previous => previous + 1)} onOpenSkillDialog={openSkillDialog} skillMutationNotice={skillMutationNotice} skillMutationRevision={skillMutationRevision} skillsReadable={props.skillsReadable === true} skillsCreatable={props.skillsCreatable === true} skillsWritable={props.skillsWritable === true} skillsDeletable={props.skillsDeletable === true} skillRoot={skillRoot} skillUserRoot={skillUserRoot} skillProblems={skillProblems} skillSkillsTruncated={skillSkillsTruncated} skillProblemsTruncated={skillProblemsTruncated} skillCandidatesTruncated={skillCandidatesTruncated} onUseSkill={useSkillInNewChat} workspaceInstructionsEditable={props.workspaceInstructionsEditable === true} harnessUp={props.harnessUp === true} preview={props.simulateLocal ?? true} focusSkillId={skillFocus} onFocusSkill={() => setSkillFocus(null)} deletedSkill={skillDeleted} createdSkill={skillCreated} savedSkill={skillSaved} onInstructionsDirty={reportWorkspaceInstructionsDirty} onInstructionsSaving={reportWorkspaceInstructionsSaving} archivedVisibleCount={archivedVisibleCount} archivedSidebarVisible={sidebarPreferences.showArchived} onShowArchived={showArchivedSidebar} onShowHidden={showHiddenSidebar} /> : props.isHomeView ? <HomeView key={draft.id} folders={allFolders} draft={draft} onDraftChange={updateHomeDraft} pendingTemplate={pendingTemplate} onResolveTemplate={resolveTemplate} pendingNewTaskProject={pendingNewTask?.projectId ?? null} onResolveNewTask={resolveNewTask} selectedProjectId={draftProjectId} onSelectProject={setDraftProjectId} onNewProject={() => setNewProject(true)} preview={!window.boss} harnessUp={props.harnessUp ?? false} blocked={props.taskBlocked} models={props.models} activeModelProvider={props.activeModelProvider} activeModelId={props.activeModelId ?? "deepseek-v4"} configuredModelLabel={props.configuredModelLabel} modelCallsDisabled={props.modelCallsDisabled} onSelectModel={props.onSelectModel} currentMode={props.currentMode} onModeChange={props.onModeChange} skills={skills} skillCatalogState={skillCatalogState} skillCatalogError={skillCatalogError} onRefreshSkills={() => setSkillRefresh(previous => previous + 1)} skillProblems={skillProblems} skillSkillsTruncated={skillSkillsTruncated} skillProblemsTruncated={skillProblemsTruncated} skillCandidatesTruncated={skillCandidatesTruncated} onStartSessionWithPrompt={startInProject} onOpenSettings={() => openSettings("connections")} /> : <>
              <div className="conversation-pane">
                {props.simulateLocal && <div className="conversation-preview-badge">示例会话 · 交互预览</div>}
                <ErrorBoundary key={props.activeSession?.id ?? "conversation"} scope="会话区" compact hint="侧边栏、导航和其他会话仍可使用；切换会话或重试即可恢复。">
                  <ConversationArea readOnly={props.activeSession?.toolPolicy === "readOnly"} archived={props.activeSession?.archived === true} archivedSidebarVisible={sidebarPreferences.showArchived} archivedSessionHidden={hidden.includes(props.activeSession?.id ?? "")} onShowArchived={showArchivedSidebar} onShowHidden={showHiddenSidebar} onRestoreArchived={restoreArchivedSession} threadId={props.activeSession?.id} key={props.activeSession?.id ?? "conversation"} draft={sessionDraft} onDraftChange={updateSessionDraft} messages={props.messages} turnSkillIds={props.turnSkillIds ?? {}} onInspectSkill={skillId => { openRoute({ page: "skills" }); setSkillFocus(skillId); }} focusMessageId={messageFocus && messageFocus.threadId === props.activeSession?.id ? messageFocus.itemId : null} focusRevealTool={messageFocus !== null && messageFocus.threadId === props.activeSession?.id && messageFocus.revealToolBlock === true} focusOffBranch={messageFocus !== null && messageFocus.threadId === props.activeSession?.id && messageFocus.offBranch === true} focusApproval={messageFocus !== null && messageFocus.threadId === props.activeSession?.id && messageFocus.focusApproval === true} onFocusMessage={() => setMessageFocus(null)} searchHighlight={searchHighlight && searchHighlight.threadId === props.activeSession?.id ? searchHighlight : null} onDismissSearchHighlight={() => setSearchHighlight(null)} currentMode={props.currentMode} onModeChange={props.onModeChange} onSendMessage={props.onSendMessage} onQueueMessage={props.onQueueMessage} onCheckQueueSubmission={props.onCheckQueueSubmission} queueItems={props.queueItems} queueTotalItems={props.queueTotalItems} queueActiveItems={props.queueActiveItems} queueTruncated={props.queueTruncated} onRemoveQueueItem={props.onRemoveQueueItem} onRetryQueueItem={props.onRetryQueueItem} onReadQueueItem={props.onReadQueueItem} onUpdateQueueItem={props.onUpdateQueueItem} onSteerQueueItem={props.onSteerQueueItem} steerAvailable={props.steerAvailable} onRefreshQueue={props.onRefreshQueue} simulateLocal={props.simulateLocal} harnessUp={props.harnessUp} running={props.running} stopping={props.stopping} taskBlocked={props.taskBlocked} models={props.models} activeModelProvider={props.activeModelProvider} activeModelId={props.activeModelId} configuredModelLabel={props.configuredModelLabel} modelCallsDisabled={props.modelCallsDisabled} onSelectModel={props.onSelectModel} sessionReasoning={props.sessionReasoning} skills={skills} skillCatalogState={skillCatalogState} skillCatalogError={skillCatalogError} onRefreshSkills={() => setSkillRefresh(previous => previous + 1)} skillProblems={skillProblems} skillSkillsTruncated={skillSkillsTruncated} skillProblemsTruncated={skillProblemsTruncated} skillCandidatesTruncated={skillCandidatesTruncated} onOpenSettings={() => openSettings("connections")} onInterrupt={props.onInterrupt} onApprovalDecision={props.onApprovalDecision} onReviewDiff={props.onReviewDiff} onRevertDiff={props.onRevertDiff} onOpenRewind={props.onOpenRewind} onOpenCockpit={props.onOpenCockpit} onOpenContextEdit={openContextEdit} continuationCheck={props.continuationCheck} onContinueInterruptedTurn={props.onContinueInterruptedTurn} modelRetry={props.modelRetry} onDismissModelRetry={props.onDismissModelRetry} sessionBranches={props.sessionBranches} scrollMemory={sessionScrollPositions} loadingHistory={props.loadingHistory} expansionMemory={sessionExpandedBlocks} unseenMemory={sessionUnseenBelow} findMemory={sessionFindStates}
                    onLogin={window.boss ? () => { void loginEntry(); } : undefined}
                    loginGuide={login.visibleIn(loginThreadId) ? <LoginChoice status={loginStatus} pending={login.choiceThreadId === loginThreadId} busy={login.busy} panelOpen={browserOpen} error={login.error?.threadId === loginThreadId ? login.error.message : undefined} onOpen={() => { void login.open(loginThreadId); }} onHide={login.hideForLater} onCancel={() => { void login.cancel(loginThreadId); }} onDismiss={() => login.dismiss(loginThreadId)} onSettings={() => openSettings("connections")} /> : undefined} />
                </ErrorBoundary>
                <RightPanel isOpen={summaryOpen && !browserOpen} projectName={currentProject?.name ?? "本地招聘项目"} messages={props.messages} preview={props.simulateLocal ?? true} onReviewChanges={props.onReviewDiff} onOpenSettings={() => openSettings("connections")} />
              </div>
              {browserOpen && <LoginBrowserPanel key={loginThreadId} threadId={loginThreadId} status={loginStatus} expanded={login.expanded} onToggleExpanded={login.toggleExpanded} onClose={login.closePanel} onRetry={() => { void login.open(loginThreadId); }} />}
            </>}
          </main>
        </div>
        {isSidebarDrawer && <div className="sidebar-drawer-backdrop" aria-hidden="true" data-sidebar-backdrop onMouseDown={event => { event.preventDefault(); closeSidebarDrawer("dismiss"); }} />}
      </div>
    </div>
    {contextEditTarget && <ContextEditDialog key={`${contextEditTarget.threadId}:${contextEditTarget.itemId}`}
      threadId={contextEditTarget.threadId} itemId={contextEditTarget.itemId} threadTitle={contextEditTarget.title}
      title="后续模型上下文" onClose={() => setContextEditTarget(null)} onChanged={props.onContextEditChanged} />}
    <WorkspaceSkillDialogs dialog={skillDialog} onClose={() => setSkillDialog(null)} onChanged={skillChanged} onRefresh={() => setSkillRefresh(previous => previous + 1)} onSkillDeleted={id => setSkillDeleted(previous => ({ id, token: (previous?.token ?? 0) + 1 }))} onSkillCreated={id => setSkillCreated(previous => ({ id, token: (previous?.token ?? 0) + 1 }))} onSkillSaved={id => setSkillSaved(previous => ({ id, token: (previous?.token ?? 0) + 1 }))} />
    <SettingsDialog isOpen={settings} initialSection={settingsSection} onClose={() => setSettings(false)} theme={props.theme} themeSaveFailed={props.themeSaveFailed ?? false} onThemeChange={props.onThemeChange} onOpenShortcuts={() => { setSettings(false); props.onOpenShortcuts(); }} harnessUp={props.harnessUp ?? false} runningThreadCount={props.runningThreadCount ?? 0} modelPendingRestart={modelPendingRestart} onModelPendingRestartChange={handleModelPendingRestartChange} onUnsavedDraftChange={setSettingsDirty} autoCompactionConfig={props.autoCompactionConfig === true} onLogin={() => { void loginEntry(true); }} />
    {search && <SearchDialog folders={allFolders} onSelect={select} onOpenMessage={openMessage} onClose={() => setSearch(false)} searchMessages={props.threadSearchable === true} searchArchived={props.threadSearchArchived === true} />}
    {notifications && <NotificationsDialog folders={allFolders} preview={props.simulateLocal === true} refreshToken={approvalPulse} onSelect={select} onOpenMessage={(session, itemId) => openMessage(session, itemId, false, "", false, true)} onLoaded={list => {
              const badge = approvalBadgeState(list);
              setPendingApprovals(badge.count);
              setPendingApprovalsTruncated(badge.truncated);
              setApprovalCounts(badge.counts);
              setApprovalReadFailed(false);
            }} onClose={() => setNotifications(false)} />}
    {newProject && <ModalSurface title="新建项目" onClose={() => setNewProject(false)} className="compact-dialog"><form className="dialog-form" onSubmit={event => { event.preventDefault(); if (!projectName.trim() || projectNameTooLongInput) return; const id = "group-" + crypto.randomUUID(); setGroups(prev => [...prev, { id, name: projectName.trim(), sessions: [] }]); setDraftProjectId(id); openRoute({ page: "home" }); setProjectName(""); setNewProject(false); }}><label>项目名称<input autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2} value={projectName} onChange={event => setProjectName(event.target.value)} placeholder="例如：核心产研团队招聘" /></label><p>{preferencesSaveFailed ? "创建一个项目分组；本机存储不可用，重启后不会保留。" : "创建一个保存在此设备上的项目分组。"}</p>{projectNameTooLongInput && <p className="context-panel-warning" role="alert">项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符</p>}<button className="solid-button" disabled={!projectName.trim() || projectNameTooLongInput}>创建项目</button></form></ModalSurface>}
    {rename && <ModalSurface title="更改显示名称" onClose={() => { if (!renameBusy) setRename(null); }} closeDisabled={renameBusy} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}><form className="dialog-form" onSubmit={event => { event.preventDefault(); void confirmRenameSession(); }}><label>聊天名称<input ref={renameInput} data-rename-action="input" autoFocus value={name} maxLength={MAX_ALIAS_LENGTH * 2} disabled={renameBusy} onChange={event => setName(event.target.value)} /></label><p>{props.onRenameSession ? "名称会写入本地内核并随会话保存。" : "只更新此工作区的显示名称。"}</p>{renameNameTooLong && <p className="context-panel-warning" role="alert">名称最多 {MAX_ALIAS_LENGTH} 字符</p>}<button ref={renameSave} data-rename-action="save" className="solid-button" disabled={!name.trim() || renameBusy || renameNameTooLong}>{renameBusy ? "正在保存…" : "保存"}</button></form></ModalSurface>}
    {renameProject && <ModalSurface title="更改项目显示名称" onClose={() => setRenameProject(null)} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}><form className="dialog-form" onSubmit={event => { event.preventDefault(); if (!folderName.trim() || folderNameTooLongInput) return; setProjectAliases(prev => ({ ...prev, [renameProject.id]: folderName.trim() })); setRenameProject(null); }}><label>项目名称<input autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2} value={folderName} onChange={event => setFolderName(event.target.value)} /></label><p>{preferencesSaveFailed ? "显示名称只在本次运行有效；本机存储不可用。" : "显示名称保存在此设备上。"}</p>{folderNameTooLongInput && <p className="context-panel-warning" role="alert">项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符</p>}<button className="solid-button" disabled={!folderName.trim() || folderNameTooLongInput}>保存</button></form></ModalSurface>}
    {removeProject && <ModalSurface title="移除本地分组" onClose={() => setRemoveProject(null)} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}><div className="dialog-form"><p>移除“{removeProject.name}”后，其中的聊天会回到原项目。</p><div className="dialog-actions"><button className="secondary-button" onClick={() => setRemoveProject(null)}>取消</button><button className="solid-button" onClick={() => { const id = removeProject.id; setGroups(prev => prev.filter(folder => folder.id !== id)); setThreadGroups(prev => Object.fromEntries(Object.entries(prev).filter(([, folderId]) => folderId !== id))); if (draftProjectId === id) setDraftProjectId(""); setRemoveProject(null); }}>移除分组</button></div></div></ModalSurface>}
    {deleteSession && (() => {
      // 说明行按确认框打开期间的实时草稿与反馈计算：附件读取完成等变化都能如实反映。
      const cleanup = deleteCleanupSummary(sessionDrafts[deleteSession.id], readStoredMessageFeedback(), deleteSession.id);
      return <ModalSurface title="删除聊天" onClose={() => { if (!deleteBusy) setDeleteSession(null); }} closeDisabled={deleteBusy} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}><div className="dialog-form">
      <p>“{aliases[deleteSession.id] || deleteSession.title}”及其全部消息会从本机移除，无法恢复。</p>
      {cleanup.length > 0 && <p data-delete-cleanup>{`删除时还会一并清除该聊天在本机保留的${cleanup.join("、")}。`}</p>}
      <p>仍有运行中的回合或排队消息时，内核会拒绝删除；请先停止当前回合。</p>
      <div className="dialog-actions">
        <button className="secondary-button" disabled={deleteBusy} onClick={() => setDeleteSession(null)}>取消</button>
        <button ref={deleteButton} data-delete-chat-action="delete" className="solid-button danger-button" disabled={deleteBusy} onClick={() => { void confirmDeleteSession(); }}>{deleteBusy ? "正在删除…" : "删除聊天"}</button>
      </div>
    </div></ModalSurface>;
    })()}
  </>;
}
