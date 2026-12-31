import type { JSX } from "react";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { AppShell } from "./shell/AppShell";
import { CockpitModal } from "./components/CockpitModal";
import { ContextPanel } from "./components/ContextPanel";
import { useContextPanel } from "./data/useContextPanel";
import { useAutoCompaction } from "./data/useAutoCompaction";
import { useSessionReasoning } from "./data/useSessionReasoning";
import { SideChatModal } from "./components/SideChatModal";
import { RewindOverlay, type RewindTarget } from "./components/RewindOverlay";
import { UnifiedDiffModal } from "./components/UnifiedDiffModal";
import { RevertConfirmModal } from "./components/RevertConfirmModal";
import { KeyboardShortcutsModal } from "./components/KeyboardShortcutsModal";
import { BranchDialog, type BranchTarget } from "./components/BranchDialog";
import { UsageDialog, type UsageTarget } from "./components/UsageDialog";
import { ExportDialog, type ExportTarget } from "./components/ExportDialog";
import { useThreadUsage } from "./data/useThreadUsage";
import { UI_STORAGE_PREFIX } from "./data/uiStorage";
import { readLastSessionId, rememberLastSessionId } from "./data/lastSession";
import { parseThemePreference, resolveDarkTheme, serializeThemePreference, type ThemePreference } from "./data/themePreference";
import { branchSupport, branchSwitchBlock, useSessionBranches } from "./data/useSessionBranches";
import { IconClose } from "./components/Icons";
import { MOCK_PROJECT_FOLDERS, MOCK_CONVERSATION_THREAD, type ProjectFolder, type SessionItem, type MessageItem, type ConversationMode } from "./data/mockData";
import { HARNESS_PROJECT_ID, HARNESS_PROJECT_NAME, archiveThread, configuredModels, deleteThread, harnessErrorText, harnessStatus, isHarnessRpcRejection, forkThread, interruptTurn, listThreads, listQueue, readTurnSkillIds, queueFollowUp, readQueueItem, reconnectHarness, removeQueuedItem, renameThread, respondApproval, sendTurn, setThreadModel, startThread, steerTurn, steerQueuedItem, readTurnContinuation, continueTurn, recoveryList, unarchiveThread, updateQueuedItem } from "./data/harnessBridge";
import { approvalRejectionNotice, approvalRejectionRefreshes, approvalUnconfirmedNotice, autoApprovalRejectionNotice } from "./data/approvalFailure";
import { approvalSubmissionFor, approvalSubmissionIsCurrent, forgetApprovalSubmission } from "./data/approvalSubmission";
import { forgetDeletedThread } from "./data/deletedThreadState";
import { detachedTarget } from "./data/deletedDialogTarget";
import { diffReviewVisible } from "./data/diffReviewVisit";
import { deleteThreadFailure } from "./data/deleteThreadError";
import { archiveFailureNotice, forkFailureNotice, renameFailureNotice } from "./data/commitFailure";
import { resolveQuickAskRoute } from "./data/quickAsk";
import { sessionTitleFromPrompt } from "./data/sessionTitle";
import { matchesContinuation, resumedSession } from "./data/sessionState";
import { continuationReadOf } from "./data/continuation";
import { recoveryListOf, type RecoveryCandidateView, type RecoveryView } from "./data/recovery";
import { isCommandChord } from "./data/shortcuts";
import { isNarrowSidebarViewport, NARROW_SIDEBAR_QUERY, sidebarOpenAfterViewportChange } from "./data/sidebarDrawer";
import { reduceHarnessEvent, autoApprovalFallback, autoApprovalTarget, hasApprovalDecision, type HarnessEvent } from "./data/harnessEvents";
import { approvalConsequential, turnIdOf } from "./data/itemFields";
import { unconfirmedFailure } from "./data/confirmationFailure";
import { sendFailureNotice, sendFailureRecheckNotice } from "./data/sendFailure";
import { stopFailureNotice, stopFailureRecheckNotice, stopMissingNotice, stopMissingRecheckNotice } from "./data/stopFailure";
import { providerFailureSummary, sessionErrorNoticeOf } from "./data/sessionErrorNotice";
import { isLoginPauseCode } from "./data/loginPause";
import { sessionStartNotice, type SessionStartOutcome } from "./data/sessionStart";
import { connectionNotice, connectionViewOf, mergeConnectionView, type ConnectionView } from "./data/connectionNotice";
import "./styles/app-toast.css";
import { HarnessReplica } from "./data/harnessReplica";
import { patchQueuePage, queuePageOfSnapshot, queueSubmissionLookup, type QueuePage } from "./data/queueMapping";
import { patchQueueBadge, queueBadgeOf } from "./data/queueBadge";
import { queueItemRetryable } from "./data/queueRetry";
import { createQueueReadGuard } from "./data/queueReadGuard";
import { queueRetryPage, queueRetryRejection, type QueueActionOutcome, type QueueRetryOutcome } from "./data/queueAction";
import type { QueueRefreshResult } from "./data/queueRefresh";
import { reduceModelRetry, settleModelRetryOnTurnEnd, type ModelRetryStatus } from "./data/modelRetry";
import { toMessage } from "./data/harnessBridge";
import { deliveredTurnSkills } from "./data/turnSkills";
import type { ContextEditReadResponse, InitializeResponse, ModelDescriptor, QueueItem, TurnContinuationReadResponse } from "@boss-harness/protocol";
import { codePointLength, formatCount } from "@boss-harness/shared";
import { MAX_MESSAGE_TEXT_LENGTH, type QueueIntent, type QueueSubmissionCheck } from "./data/composerDraft";

const LEGACY_ROUTE_HINT = "该旧会话记录的模型不属于默认线路，请先在模型菜单中选择线路后再发送。";
function legacyRouteMismatch(session: { provider?: string; model?: string }, defaultModel: { provider: string; model: string } | null): boolean {
  return !session.provider && !!session.model && !!defaultModel && session.model !== defaultModel.model;
}
/**
 * 用一份连接状态快照更新最近的连接视图并返回提示文案。
 * 快照不含连接状态（如状态读取失败）时返回空串，由调用方展示读取错误。
 */
function noticeFromStatus(latest: { current: ConnectionView | null }, status: unknown): string {
  const view = connectionViewOf(status);
  if (!view) return "";
  latest.current = mergeConnectionView(latest.current, view);
  return connectionNotice(latest.current);
}
/** 打开分支弹窗时固定的目标会话；通知切换背景会话不能改换分支来源。 */
interface BranchSessionTarget {
  threadId: string; title: string; provider?: string; archived: boolean;
}
/** 打开上下文面板时固定目标会话；通知切换背景会话不能改换预算与压缩对象。 */
interface ContextSessionTarget {
  threadId: string; title: string;
}

export function App(): JSX.Element {
  const [theme, setTheme] = useState<ThemePreference>(() => {
    try { return parseThemePreference(localStorage.getItem(UI_STORAGE_PREFIX + "theme")); } catch { return "system"; }
  });
  // 写入失败时设置页要如实说明主题只在本次运行生效，不能继续宣称已保存在当前设备。
  const [themeSaveFailed, setThemeSaveFailed] = useState(false);
  const [systemPrefersDark, setSystemPrefersDark] = useState(() =>
    window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true);
  const isDark = resolveDarkTheme(theme, systemPrefersDark);
  const [harnessUp, setHarnessUp] = useState(false);
  // 最近一次连接状态：断开通知本身不带来源与重试信息，提示文案从这里取。
  const connectionRef = useRef<ConnectionView | null>(null);
  // 重新排队结果未确认时同一队列项要复用请求编号，否则再次重试会重复入队。
  const retryRequestIds = useRef(new Map<string, string>());
  const [continuationSupported, setContinuationSupported] = useState(false);
  const [recovery, setRecovery] = useState<RecoveryView | null>(null);
  const [capabilities, setCapabilities] = useState<InitializeResponse["capabilities"]>();
  const branchViewsRef = useRef(false);
  const branchSnapshotsRef = useRef(false);
  const [isBranchesOpen, setIsBranchesOpen] = useState(false);
  const [branchTarget, setBranchTarget] = useState<BranchSessionTarget | null>(null);
  const branchTargetId = branchTarget?.threadId ?? null;
  const [branchInitialTarget, setBranchInitialTarget] = useState<BranchTarget | null>(null);
  const [isHomeView, setIsHomeView] = useState(true);
  const [isNarrowViewport, setIsNarrowViewport] = useState(() =>
    window.matchMedia?.(NARROW_SIDEBAR_QUERY)?.matches ?? isNarrowSidebarViewport(window.innerWidth));
  const [isSidebarOpen, setIsSidebarOpen] = useState(() => !isNarrowViewport);
  const narrowViewportRef = useRef(isNarrowViewport);
  const [folders, setFolders] = useState<ProjectFolder[]>(() => window.boss ? [] : MOCK_PROJECT_FOLDERS.map(folder => ({ ...folder, sessions: folder.sessions.map(session => ({ ...session, status: "completed" })) })));
  // 通知处理是长生命周期闭包：会话标题经 ref 读取最新列表，后台失败提示才能指向正确的会话。
  const foldersRef = useRef<ProjectFolder[]>(folders);
  foldersRef.current = folders;
  /** 会话列表是否至少成功加载过一次；通知定位在加载完成前保留意图，不把空列表当成会话已删除。 */
  const [sessionsLoaded, setSessionsLoaded] = useState(!window.boss);
  const [activeSession, setActiveSession] = useState<SessionItem | null>(null);
  // 后台会话完成回合后，在用户切回该会话前保留一个「新完成」标记。
  const [completedUnread, setCompletedUnread] = useState<ReadonlySet<string>>(() => new Set());
  const completedUnreadRef = useRef<ReadonlySet<string>>(completedUnread);
  completedUnreadRef.current = completedUnread;
  const markCompletedUnread = useCallback((id: string) => {
    if (completedUnreadRef.current.has(id)) return;
    const next = new Set(completedUnreadRef.current).add(id);
    completedUnreadRef.current = next;
    setCompletedUnread(next);
  }, []);
  const clearCompletedUnread = useCallback((id: string) => {
    if (!completedUnreadRef.current.has(id)) return;
    const next = new Set(completedUnreadRef.current);
    next.delete(id);
    completedUnreadRef.current = next;
    setCompletedUnread(next);
  }, []);
  const [currentMode, setCurrentMode] = useState<ConversationMode>("agent");
  const [activeModelId, setActiveModelId] = useState("deepseek-v4");
  const [activeModelProvider, setActiveModelProvider] = useState("DeepSeek");
  const [modelOptions, setModelOptions] = useState<ModelDescriptor[]>([]);
  const [defaultModel, setDefaultModel] = useState<{ provider: string; model: string } | null>(null);
  const [configuredModelLabel, setConfiguredModelLabel] = useState<string>();
  // 握手回执的进程级禁用标志：显式 none 启动时模型菜单与连接设置据此说明原因。
  const [modelCallsDisabled, setModelCallsDisabled] = useState(false);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  // 正在读取历史的会话：本地无缓存时先显示加载提示，避免把未加载的会话展示成空会话。
  const [loadingHistory, setLoadingHistory] = useState<string | null>(null);
  // 回合实际注入的技能；旧内核不返回 turns[].skillIds 时为空，界面不显示。
  const [turnSkillIds, setTurnSkillIds] = useState<Record<string, string[]>>({});
  const [runningThreadIds, setRunningThreadIds] = useState(new Set<string>());
  // 停止在途的会话：按钮显示正在停止并禁用，避免静默忽略重复点击。多个会话可同时在途，各自保持状态。
  const [stoppingThreadIds, setStoppingThreadIds] = useState<ReadonlySet<string>>(() => new Set());
  const [continuationCheck, setContinuationCheck] = useState<{
    threadId: string; sourceTurnId: string; loading: boolean; submitting?: boolean;
    uncertain?: boolean; response?: TurnContinuationReadResponse; error?: string;
  } | null>(null);
  const [queueItems, setQueueItems] = useState<QueueItem[]>([]);
  // 内核只返回有界投影；保留总数 / 截断标记，避免界面上无痕丢掉未载入的队列记录。
  const [queueMeta, setQueueMeta] = useState<Pick<QueuePage, "totalItems" | "activeItems" | "truncated" | "skippedItems">>({});
  // 侧栏徽标来自会话列表投影，不会随 queue/updated 自动更新：用同一次队列投影同步该会话。
  // 与面板分开，事件来自非当前会话时也能更新对应行的徽标。
  const applyQueueBadge = useCallback((page: QueuePage, threadId: string) => {
    const badge = queueBadgeOf(page);
    setFolders(previous => {
      let changed = false;
      const next = previous.map(folder => {
        const sessions = patchQueueBadge(folder.sessions, threadId, badge);
        if (!sessions) return folder;
        changed = true;
        return { ...folder, sessions };
      });
      return changed ? next : previous;
    });
  }, []);
  // 按会话记录队列投影缓存；当前会话同时更新渲染状态，后台会话预热缓存供切入时立即呈现。
  const applyQueuePage = useCallback((page: QueuePage, threadId?: string) => {
    if (threadId) {
      queueCache.current.set(threadId, page);
      applyQueueBadge(page, threadId);
    }
    if (!threadId || activeRef.current?.id === threadId) {
      setQueueItems(page.items);
      setQueueMeta({ totalItems: page.totalItems, activeItems: page.activeItems, truncated: page.truncated, skippedItems: page.skippedItems });
      // 已投递且非去重回执的后续回合带 turnId 与实际技能；运行中的用户消息据此立即显示标签，
      // 不必等到回合结束后的恢复。去重关联的是已有请求，本次参数未必等于该回合实际注入的技能。
      const delivered = deliveredTurnSkills(page.items);
      if (Object.keys(delivered).length) setTurnSkillIds(previous => ({ ...previous, ...delivered }));
    }
  }, [applyQueueBadge]);
  const [modelRetries, setModelRetries] = useState<Record<string, ModelRetryStatus>>({});
  const retryTimers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const [error, setError] = useState("");
  const activeRef = useRef<SessionItem | null>(null);
  /** 首页手动选择的模型线路：后台刷新只在它已不可用时回退默认线路。 */
  const homeModelChoiceRef = useRef<{ provider: string; model: string } | null>(null);
  const runningRef = useRef(new Set<string>());
  // 停止请求在途的会话：重复点击通常会在第一个请求受理后拿到「没有可停止的回合」，不能报成失败。
  const interruptInFlight = useRef(new Set<string>());
  // 受理停止后等待回合结束通知；超时兜底允许重试，避免通知丢失时按钮永久禁用。
  const interruptReleaseTimers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const replicaRef = useRef<HarnessReplica | null>(null);
  /** 提交型操作回执未知时重读会话列表；单飞与连接状态仍由主刷新流程统一处理。 */
  const refreshRef = useRef<(() => Promise<void>) | null>(null);
  const turnIds = useRef(new Map<string, string>());
  // 队列读取只允许最新一次写入面板；本地已提交的变更会让此前发出的读取失效。
  const queueReads = useRef(createQueueReadGuard());
  const lifecycleVersion = useRef(0);
  // 会话元数据变更使在途列表失效；回合运行标记仍由 lifecycleVersion 单独保护。
  const threadListVersion = useRef(0);
  const startingRef = useRef(false);
  const [startingSession, setStartingSession] = useState(false);
  const cache = useRef(new Map<string, MessageItem[]>());
  // 队列投影按会话保留：切换会话时立即呈现，避免清空闪烁；resume 失败时不丢失已排队任务。
  const queueCache = useRef(new Map<string, QueuePage>());
  const versions = useRef(new Map<string, number>());
  const rememberedApprovals = useRef(new Map<string, Map<string, Set<string>>>());
  // 流式增量先在事件分发处按 (threadId, itemId, method) 合并，下一帧再写入一次缓存。
  const pendingDelta = useRef<{ threadId: string; itemId: string; method: "agentMessage/delta" | "agentThinking/delta"; text: string; receivedAt: number } | null>(null);
  const pendingDeltaFrame = useRef<number | null>(null);
  /** 删除通知可能先于本机删除回执到达：当前会话被删除时立即退出视图。回调在声明后写入，供通知处理调用。 */
  const clearDeletedConversationRef = useRef<((id: string) => void) | null>(null);
  /** 固定在被删除会话上的弹窗同样随删除通知收起；回调在弹窗状态声明之后写入。 */
  const dismissDeletedTargetsRef = useRef<((id: string) => void) | null>(null);
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const selectionVersion = useRef(0);
  // 启动恢复上次会话：会话列表完成首次加载后才判断，记录指向已删除会话时留在首页。
  const lastSessionRestore = useRef<"pending" | "done">(window.boss ? "pending" : "done");
  const firstSessionRecord = useRef(true);
  // 失败原因按会话保存：切到失败的会话时恢复提示；重新发起回合或用户关闭提示后清除。
  const sessionErrors = useRef(new Map<string, { message: string; loginRequired: boolean }>());
  const [errorLoginRequired, setErrorLoginRequired] = useState(false);
  /** 工作台登录入口：由 AppShell 在每次渲染后写入，供全局错误条的重新登录按钮复用。 */
  const loginEntryRef = useRef<(() => void) | null>(null);
  // 提示条可能显示后台会话的失败：记住当前提示属于哪个会话，关闭或来源变化时才能清理对应记录。
  const errorOwner = useRef<string | null>(null);
  const showError = useCallback((message: string, ownerId?: string | null) => {
    errorOwner.current = message ? (ownerId ?? activeRef.current?.id ?? null) : null;
    setError(message);
    setErrorLoginRequired(false);
  }, []);
  // 异步失败归属发起时的会话；后台提示标明来源，切回时恢复原文。
  const reportSessionError = useCallback((threadId: string, message: string, loginRequired = false) => {
    sessionErrors.current.set(threadId, { message, loginRequired });
    const title = activeRef.current?.id !== threadId
      ? foldersRef.current.flatMap(folder => folder.sessions).find(session => session.id === threadId)?.title
      : undefined;
    showError(title ? `会话「${title}」：${message}` : message, threadId);
    if (loginRequired) setErrorLoginRequired(true);
  }, [showError]);
  const continuationReadGeneration = useRef(0);
  const recoveryReadVersion = useRef(0);
  const continuationSubmitting = useRef<string | null>(null);
  const continuationSubmitTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const continuationSubmitToken = useRef<object | null>(null);
  const lastEsc = useRef(0);
  const [isCockpitOpen, setIsCockpitOpen] = useState(false), [isSideChatOpen, setIsSideChatOpen] = useState(false);
  const [rewindTarget, setRewindTarget] = useState<RewindTarget | null>(null), [isDiffModalOpen, setIsDiffModalOpen] = useState(false);
  const [diffThreadId, setDiffThreadId] = useState<string | null>(null);
  // 审阅目标在打开时固定；背景会话切换后立即关闭，避免弹窗内容静默换成另一会话。
  const diffVisible = diffReviewVisible(isDiffModalOpen, diffThreadId, activeSession?.id ?? null);
  // 背景会话切换后收起并释放固定目标；与分支弹窗一致由 effect 驱动，不在渲染期 setState。
  useEffect(() => {
    if (isDiffModalOpen && !diffVisible) { setIsDiffModalOpen(false); setDiffThreadId(null); }
  }, [isDiffModalOpen, diffVisible]);
  const [isRevertModalOpen, setIsRevertModalOpen] = useState(false), [isShortcutsOpen, setIsShortcutsOpen] = useState(false);
  const contextThreadId = activeSession?.projectId === HARNESS_PROJECT_ID && !isHomeView ? activeSession.id : null;
  // 打开上下文面板时固定目标会话；通知切换背景会话不改变预算、计划与压缩对象。
  const [contextTarget, setContextTarget] = useState<ContextSessionTarget | null>(null);
  const contextPanelThreadId = contextTarget?.threadId ?? contextThreadId;
  const contextPanel = useContextPanel(contextPanelThreadId, harnessUp, runningThreadIds);
  const autoCompaction = useAutoCompaction(contextPanelThreadId, contextPanel.isOpen, harnessUp);
  const sessionReasoning = useSessionReasoning(contextThreadId, harnessUp);
  const branchCapability = useMemo(() => branchSupport(capabilities), [capabilities?.sessionLeaf, capabilities?.sessionBranchTree, capabilities?.sessionBranchViews, capabilities?.sessionBranchSummary, capabilities?.sessionBranchSummaryRead]);
  const usageSupported = capabilities?.threadUsage === true;
  const exportSupported = capabilities?.threadExport === true && typeof window !== "undefined" && typeof window.boss?.exportSession === "function";
  // 打开时固定目标：系统通知切换活动会话时，弹窗与请求不能悄悄改导出另一条会话。
  const [exportTarget, setExportTarget] = useState<ExportTarget | null>(null);
  // 导出能力消失时收起弹窗；目标会话由打开动作固定，通知切换背景会话不改变它。
  useEffect(() => { if (!exportSupported) setExportTarget(null); }, [exportSupported]);
  const usageBranchViews = usageSupported && capabilities?.sessionBranchViews === true;
  // 用量弹窗同样固定打开时的目标；通知切换背景会话不改变统计对象。
  const [usageTarget, setUsageTarget] = useState<UsageTarget | null>(null);
  useEffect(() => { if (!usageSupported) setUsageTarget(null); }, [usageSupported]);
  const threadUsage = useThreadUsage(contextThreadId, harnessUp, usageSupported, usageBranchViews, runningThreadIds);
  // 打开时快照目标会话；通知切换背景会话不改变用量统计对象。
  const openUsage = useCallback(() => {
    const session = activeRef.current;
    if (!session) return;
    setUsageTarget({ threadId: session.id, title: session.title });
    threadUsage.open(session.id);
  }, [threadUsage.open]);
  // 上下文面板同样在打开时固定目标；之后的读取、计划、压缩与自动压缩覆盖都使用该会话。
  const openContext = useCallback(() => {
    const session = activeRef.current;
    if (!session) return;
    setContextTarget({ threadId: session.id, title: session.title });
    contextPanel.open();
  }, [contextPanel.open]);
  // 分支弹窗打开后固定目标会话；通知切换背景会话不改变分支来源。
  useEffect(() => { if (!branchCapability) { setBranchTarget(null); setIsBranchesOpen(false); } }, [branchCapability]);
  const branchThreadId = branchTarget?.threadId ?? contextThreadId;
  const sessionBranches = useSessionBranches(branchThreadId, harnessUp, branchCapability,
    id => replicaRef.current?.reload(id));
  // 弹窗目标变化时同步分支钩子：打开时固定并刷新该会话，关闭时解除固定。
  useEffect(() => {
    if (branchTargetId) sessionBranches.openFor(branchTargetId);
    else sessionBranches.closeTarget();
  }, [branchTargetId, sessionBranches.openFor, sessionBranches.closeTarget]);
  const updateThread = useCallback((id: string, change: (previous: MessageItem[]) => MessageItem[]) => {
    const next = change(cache.current.get(id) ?? []);
    cache.current.set(id, next); versions.current.set(id, (versions.current.get(id) ?? 0) + 1);
    if (activeRef.current?.id === id) setMessages(next);
  }, []);
  // 编辑弹窗独立于背景会话；权威回读只更新响应所属会话的消息投影。
  const recordContextEdit = useCallback((state: ContextEditReadResponse) => {
    const edited = state.excluded || (state.currentText !== null && state.currentText !== state.originalText);
    updateThread(state.threadId, previous => previous.map(message => message.id === state.itemId
      ? { ...message, contextEdit: edited ? { excluded: state.excluded } : undefined } : message));
  }, [updateThread]);
  const releaseInterrupt = useCallback((id: string) => {
    const timer = interruptReleaseTimers.current.get(id);
    if (timer) { clearTimeout(timer); interruptReleaseTimers.current.delete(id); }
    interruptInFlight.current.delete(id);
    // 只释放该会话：其他会话的停止仍在途时保持各自的忙碌状态。
    setStoppingThreadIds(current => {
      if (!current.has(id)) return current;
      const next = new Set(current); next.delete(id); return next;
    });
  }, []);
  const markRunning = useCallback((id: string, running: boolean) => {
    const next = new Set(runningRef.current);
    if (running) next.add(id); else next.delete(id);
    runningRef.current = next; setRunningThreadIds(next);
    setFolders(previous => previous.map(folder => ({ ...folder, sessions: folder.sessions.map(session => session.id === id ? { ...session, status: running ? "running" : "completed" } : session) })));
    // 回合结束即停止受理已经落地：恢复停止按钮并清除在途标记（含等待中的兜底计时器）。
    if (!running) releaseInterrupt(id);
  }, [releaseInterrupt]);
  // 切到会话即视为已查看，清除后台完成标记；标记只在本次运行内保留。
  useEffect(() => {
    const id = activeSession?.id;
    if (id) clearCompletedUnread(id);
  }, [activeSession?.id, clearCompletedUnread]);
  /** 重试状态只用于观测：按会话保存，回合开始、断连或会话收尾时清理；已恢复的提示短暂停留后自动消失。 */
  const updateModelRetry = useCallback((id: string, change: (previous: ModelRetryStatus | undefined) => ModelRetryStatus | undefined) => {
    setModelRetries(previous => {
      const next = change(previous[id]);
      if (next === previous[id]) return previous;
      const copy = { ...previous };
      if (next) copy[id] = next; else delete copy[id];
      return copy;
    });
  }, []);
  const clearModelRetry = useCallback((id: string, keep?: (status: ModelRetryStatus) => boolean) => {
    const timer = retryTimers.current.get(id);
    if (timer && !keep) { clearTimeout(timer); retryTimers.current.delete(id); }
    updateModelRetry(id, previous => previous && keep?.(previous) ? previous : undefined);
  }, [updateModelRetry]);
  const insertSession = useCallback((session: SessionItem) => {
    threadListVersion.current += 1;
    setFolders(previous => {
      const exists = previous.some(folder => folder.id === session.projectId);
      if (!exists) return [{ id: session.projectId, name: session.projectId === HARNESS_PROJECT_ID ? HARNESS_PROJECT_NAME : "招聘项目", sessions: [session] }, ...previous];
      return previous.map(folder => folder.id === session.projectId ? { ...folder, sessions: [session, ...folder.sessions.filter(item => item.id !== session.id)] } : folder);
    });
  }, []);
  const readContinuationCheck = useCallback(async (session: SessionItem, explicitRejection?: string, uncertain = false) => {
    const sourceTurnId = session.lastTurnStatus === "interrupted" ? session.turnId : undefined;
    const generation = ++continuationReadGeneration.current;
    if (!window.boss || !continuationSupported || !sourceTurnId || session.projectId !== HARNESS_PROJECT_ID || session.archived === true) {
      setContinuationCheck(null);
      return;
    }
    setContinuationCheck({ threadId: session.id, sourceTurnId, loading: true, ...(uncertain ? { uncertain: true } : {}) });
    try {
      const raw = await readTurnContinuation({ threadId: session.id, sourceTurnId });
      if (generation !== continuationReadGeneration.current || activeRef.current?.id !== session.id) return;
      // 回执字段直接进入会话区渲染：身份与展示字段在写入状态前整体校验。
      const response = continuationReadOf(raw, { threadId: session.id, sourceTurnId });
      setContinuationCheck({ threadId: session.id, sourceTurnId, loading: false, response,
        error: response.eligible ? explicitRejection : undefined, ...(uncertain ? { uncertain: true } : {}) });
    } catch (error) {
      if (generation !== continuationReadGeneration.current || activeRef.current?.id !== session.id) return;
      const rpc = error && typeof error === "object" ? error as { rpcError?: unknown; message?: unknown; data?: unknown } : null;
      const rpcData = rpc?.data && typeof rpc.data === "object" ? rpc.data as Record<string, unknown> : null;
      if (rpc?.rpcError === true && typeof rpc.message === "string") {
        const reasonCode = typeof rpcData?.code === "string" ? rpcData.code : undefined;
        setContinuationCheck({ threadId: session.id, sourceTurnId, loading: false,
          error: `预检被内核拒绝：${rpc.message}${reasonCode ? `（${reasonCode}）` : ""}` });
        return;
      }
      // 预检失败也要让用户看到真正的失败原因，否则「不可续接」和「读不到」会被混为一谈。
      setContinuationCheck({ threadId: session.id, sourceTurnId, loading: false,
        error: `无法确认该中断回合是否可续接：${harnessErrorText(error)}。刷新状态前不会发送续接请求。` });
    }
  }, [continuationSupported]);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", isDark);
    try { localStorage.setItem(UI_STORAGE_PREFIX + "theme", serializeThemePreference(theme)); setThemeSaveFailed(false); }
    catch { setThemeSaveFailed(true); }
  }, [isDark, theme]);
  // 跟随系统时监听外观变化；固定浅色 / 深色时只记录系统值，不改变当前外观。
  useEffect(() => {
    const query = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!query) return;
    const onChange = (event: MediaQueryListEvent): void => setSystemPrefersDark(event.matches);
    if (typeof query.addEventListener === "function") {
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    }
    query.addListener(onChange);
    return () => query.removeListener(onChange);
  }, []);
  // 与 CSS 的 699px 断点一致：进入窄窗自动收起侧栏，扩宽不覆盖用户已经关闭的状态。
  useEffect(() => {
    const update = (narrow: boolean): void => {
      const wasNarrow = narrowViewportRef.current;
      setIsSidebarOpen(open => sidebarOpenAfterViewportChange(open, wasNarrow, narrow));
      narrowViewportRef.current = narrow;
      setIsNarrowViewport(narrow);
    };
    const query = window.matchMedia?.(NARROW_SIDEBAR_QUERY);
    if (!query) {
      update(isNarrowSidebarViewport(window.innerWidth));
      const onResize = (): void => update(isNarrowSidebarViewport(window.innerWidth));
      window.addEventListener("resize", onResize);
      return () => window.removeEventListener("resize", onResize);
    }
    update(query.matches);
    const onChange = (event: MediaQueryListEvent): void => update(event.matches);
    if (typeof query.addEventListener === "function") {
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    }
    query.addListener(onChange);
    return () => query.removeListener(onChange);
  }, []);
  useEffect(() => {
    if (!window.boss) return;
    let cancelled = false;
    let refreshing: Promise<void> | null = null;
    let refreshAgain = false;
    // 连续流式增量先在事件分发处合并：同一 itemId 的连续分片只在下一帧 flush 一次，
    // 避免每个分片都写入缓存并触发整组消息更新。
    const flushPendingDelta = () => {
      if (pendingDeltaFrame.current !== null) { cancelAnimationFrame(pendingDeltaFrame.current); pendingDeltaFrame.current = null; }
      const pending = pendingDelta.current;
      pendingDelta.current = null;
      if (!pending) return;
      const deltaEvent: HarnessEvent = { method: pending.method, params: {
        threadId: pending.threadId, itemId: pending.itemId, delta: pending.text } };
      updateThread(pending.threadId, previous => reduceHarnessEvent(previous, deltaEvent, pending.receivedAt));
    };
    const discardPendingDelta = (threadId: string) => {
      if (pendingDelta.current?.threadId !== threadId) return;
      pendingDelta.current = null;
      if (pendingDeltaFrame.current !== null) { cancelAnimationFrame(pendingDeltaFrame.current); pendingDeltaFrame.current = null; }
    };
    const queueDelta = (method: "agentMessage/delta" | "agentThinking/delta", id: string, itemId: string, text: string) => {
      if (pendingDelta.current && (pendingDelta.current.threadId !== id || pendingDelta.current.itemId !== itemId || pendingDelta.current.method !== method)) flushPendingDelta();
      if (!pendingDelta.current) {
        pendingDelta.current = { threadId: id, itemId, method, text, receivedAt: Date.now() };
        pendingDeltaFrame.current = requestAnimationFrame(() => { pendingDeltaFrame.current = null; flushPendingDelta(); });
      } else {
        pendingDelta.current.text += text;
      }
    };
    const replica = new HarnessReplica(window.boss, event => {
      const params = event.params ?? {}, id = params.threadId;
      const deltaMethod = event.method === "agentMessage/delta" || event.method === "agentThinking/delta" ? event.method as "agentMessage/delta" | "agentThinking/delta" : null;
      if (!deltaMethod) flushPendingDelta();
      // 删除通知带 deletedThreadId 而不是 threadId：先按会话 ID 移除，避免残留到下次刷新。
      if (event.method === "thread/deleted") {
        const deleted = (params as { deletedThreadId?: unknown }).deletedThreadId;
        if (typeof deleted === "string") {
          threadListVersion.current += 1;
          // 通知先于本机删除回执到达：一并遗忘该会话的连接内状态，不能只清列表与缓存。
          // 先让在途队列读取失效，晚到的结果才不会重新写回刚清掉的队列投影。
          queueReads.current.invalidate(deleted);
          forgetDeletedThread([cache.current, queueCache.current, sessionErrors.current, versions.current, turnIds.current, rememberedApprovals.current], deleted);
          forgetApprovalSubmission(deleted);
          clearCompletedUnread(deleted);
          releaseInterrupt(deleted);
          // 回执未确认时列表按约定保留过，但内核已经提交删除：当前会话被删就立即退出，不能再往里发送。
          clearDeletedConversationRef.current?.(deleted);
          // 固定在该会话的弹窗一并收起，不能继续对已删除会话读取或提交操作。
          dismissDeletedTargetsRef.current?.(deleted);
          if (errorOwner.current === deleted) showError("");
          setFolders(previous => previous.map(folder => ({ ...folder, sessions: folder.sessions.filter(item => item.id !== deleted) })));
          void refresh();
        }
        return;
      }
      if (!id) return;
      if (["queue/updated", "turn/steeringApplied", "turn/started", "turn/completed"].includes(event.method)) {
        const read = queueReads.current.issue(id);
        void listQueue(id).then(page => {
          // 徽标与缓存对任何会话都更新；队列面板只属于当前会话。并发通知只允许最新一次读取写入：
          // 较早发出的读取若后到，会回退刚撤回 / 刚编辑的条目。
          read.commit(() => {
            applyQueuePage(page, id);
          });
        }).catch(cause => {
          // 内核报告队列变化但读取失败：保留面板旧内容，明确提示可能已过期；不自动重试。
          if (read.isCurrent() && activeRef.current?.id === id) showError(`队列更新读取失败：${harnessErrorText(cause)}。队列面板保留上一次内容，可能已过期。`);
        });
      }
      if (["thread/created", "thread/archived", "thread/unarchived", "thread/renamed", "thread/model/updated"].includes(event.method)) {
        threadListVersion.current += 1;
        void refresh(); return;
      }
      if (event.method === "turn/started") {
        lifecycleVersion.current += 1;
        clearModelRetry(id);
        // 回合标识参与后续事件归属过滤：只接受非空字符串。对象等畸形值写入后，
        // 每个正常字符串 turnId 都会被判定成其它回合并被静默丢弃。
        const startedTurnId = turnIdOf(params.turnId);
        if (startedTurnId) turnIds.current.set(id, startedTurnId);
        if (activeRef.current?.id === id) setContinuationCheck(null);
        if (continuationSubmitTimer.current) { clearTimeout(continuationSubmitTimer.current); continuationSubmitTimer.current = null; }
        // 新回合开始说明旧失败不再适用：删除该会话的记录；提示条正显示它时一并清除，其他会话的提示不受影响。
        if (sessionErrors.current.delete(id) && errorOwner.current === id) showError("");
        markRunning(id, true); return;
      }
      // 正常完成的回合若发生在其他会话，先在侧栏留一个未读标记；中断 / 异常已有各自的状态提示。
      if (event.method === "turn/completed" && params.status === "completed" && activeRef.current?.id !== id) markCompletedUnread(id);
      if (params.kind !== "userMessage" && params.turnId && turnIds.current.has(id) && turnIds.current.get(id) !== params.turnId) return;
      if (deltaMethod && typeof params.itemId === "string" && params.itemId && typeof params.delta === "string") {
        queueDelta(deltaMethod, id, params.itemId, params.delta);
        return;
      }
      // 自动批准与审批卡共用同一个高风险判定：标记缺省或畸形时不替用户确认。
      const autoApproval = autoApprovalTarget(event, rememberedApprovals.current.get(id));
      if (autoApproval) {
        const submission = approvalSubmissionFor(id);
        void respondApproval(autoApproval.approvalId, true).then(outcome => {
          // 删除后不恢复审批卡或重建提示状态；切换会话不影响原实例的结算。
          if (!approvalSubmissionIsCurrent(id, submission)) return;
          if (outcome.delivery === "accepted") return;
          // 自动批准没有确认受理：把审批卡放回界面供核对，不能把未知结果说成确定未送达。
          // 回退与提示都以回执到达时的缓存为准：结论可能先于回执写入。
          const decided = hasApprovalDecision(cache.current.get(id) ?? [], autoApproval.approvalId);
          updateThread(id, previous => autoApprovalFallback(previous, event, outcome.delivery));
          // 明确拒绝时按拒绝码收敛，与手动路径一致：不再接受裁决的审批重读一次会话；
          // APPROVAL_BUSY 表示回合仍在运行，全量快照会覆盖正在流式输出的增量，只提示等待。
          if (outcome.delivery === "rejected" && !decided && outcome.code && approvalRejectionRefreshes(outcome.code)) {
            void replicaRef.current?.resume(id);
          }
          // 自动回执也归来源会话：切走不串到当前聊天，切回后仍能核对。
          submission.reportError(outcome.delivery === "unconfirmed"
            ? `${approvalUnconfirmedNotice(outcome.reason, "自动批准")}已显示本次审批供核对。`
            : autoApprovalRejectionNotice(outcome.code, outcome.reason ?? "", decided));
        });
        return;
      }
      if (event.method === "model/retryStarted" || event.method === "model/retryEnded") {
        const receivedAt = Date.now();
        updateModelRetry(id, previous => reduceModelRetry(previous, event.method, event.params, receivedAt));
        const timer = retryTimers.current.get(id);
        if (timer) { clearTimeout(timer); retryTimers.current.delete(id); }
        if (event.method === "model/retryEnded" && event.params?.success === true) {
          retryTimers.current.set(id, setTimeout(() => {
            retryTimers.current.delete(id);
            updateModelRetry(id, previous => previous?.phase === "recovered" && previous.receivedAt === receivedAt ? undefined : previous);
          }, 5000));
        }
        return;
      }
      // 位置变化后当前分支末回合随之改变：会话摘要（侧栏状态、失败标记）与继续检查都要重算。
      if (event.method === "thread/leafChanged") { void replica.reload(id); void refresh(); return; }
      if (event.method === "session/error") {
        // 正文直接进入提示条：非字符串会被 React 当成非法子节点，让整屏落入错误边界。
        const notice = sessionErrorNoticeOf(params);
        if (notice) {
          const message = notice.errorInfo ? `${notice.message}；${providerFailureSummary(notice.errorInfo)}` : notice.message;
          reportSessionError(notice.threadId, message, isLoginPauseCode(params.code));
        }
        return;
      }
      if (event.method === "thread/updated") {
        lifecycleVersion.current += 1; markRunning(id, false);
        // 回合已收尾：等待中的重试不再成立（中断转为“已停止”）；终态说明保留到下一回合、自动消失或手动关闭。
        updateModelRetry(id, previous => settleModelRetryOnTurnEnd(previous, params.status, Date.now()));
        void replica.resume(id); void refresh(); return;
      }
      const receivedAt = Date.now();
      updateThread(id, previous => reduceHarnessEvent(previous, event, receivedAt));
    }, snapshot => {
      if (cancelled) return;
      const id = snapshot.thread.id;
      // 快照是权威投影：同会话尚未 flush 的增量已包含在快照里，丢弃以免重复追加。
      discardPendingDelta(id);
      const page = queuePageOfSnapshot(snapshot);
      if (page) {
        queueCache.current.set(id, page);
        if (activeRef.current?.id === id) {
          queueReads.current.invalidate(id);
          setQueueItems(page.items);
          setQueueMeta({
            totalItems: page.totalItems,
            activeItems: page.activeItems,
            truncated: page.truncated,
            skippedItems: page.skippedItems,
          });
        }
      }
      const real = snapshot.items.map(toMessage).filter((item): item is MessageItem => item !== null);
      // resume 固定 excludeTurns，快照里没有回合摘要；历史技能标签从回合列表补。
      // 合并而不是整体替换：读取发起后，发送或队列投递可能已写入更新的回合标签。
      // 标签只是辅助信息：读取失败保持现有映射，不打断会话恢复；旧会话的结果不得覆盖新会话。
      void readTurnSkillIds(id, branchViewsRef.current ? "branch" : "log").then(mapping => {
        if (activeRef.current?.id === id) setTurnSkillIds(previous => ({ ...previous, ...mapping }));
      }).catch(() => { /* 技能标签不可用不影响会话内容。 */ });
      updateThread(id, () => real);
      // 快照的活动回合决定「运行中」状态与事件归属：同样只接受非空字符串，
      // 畸形值按缺失处理，不能让它写进过滤表或把会话误标成运行中。
      const activeTurnId = turnIdOf(snapshot.activeTurnId);
      if (activeTurnId) turnIds.current.set(id, activeTurnId);
      else clearModelRetry(id, status => status.phase !== "waiting");
      markRunning(id, Boolean(activeTurnId));
    }, () => branchViewsRef.current, () => branchSnapshotsRef.current);
    replicaRef.current = replica;
    function refresh(): Promise<void> {
      if (refreshing) { refreshAgain = true; return refreshing; }
      refreshing = (async () => {
        const status = await harnessStatus(); if (cancelled) return;
        setHarnessUp(status?.running ?? false);
        setContinuationSupported(status?.capabilities?.explicitTurnContinuation === true);
        branchViewsRef.current = branchSupport(status?.capabilities) !== null;
        branchSnapshotsRef.current = branchViewsRef.current && status?.capabilities?.sessionBranchSnapshots === true;
        setCapabilities(status?.running ? status.capabilities : undefined);
        if (!status?.running) {
          ++recoveryReadVersion.current; setRecovery(null);
          // 状态查询失败（没有 state，error 带原因）与内核明确断开都要提示，不能静默停在未连接状态。
          // 断开的提示按连接状态生成：区分启动失败与就绪后断开，不直接展示内部错误文本。
          const notice = noticeFromStatus(connectionRef, status);
          if (notice) showError(notice);
          else if (status?.state === undefined && status?.error) showError(status.error);
          return;
        }
        const recoveryVersion = ++recoveryReadVersion.current;
        void recoveryList().then(raw => {
          const view = recoveryListOf(raw);
          if (cancelled || recoveryVersion !== recoveryReadVersion.current) return;
          setRecovery(view.candidates.length > 0 || view.unstable ? view : null);
        }).catch(cause => {
          if (cancelled || recoveryVersion !== recoveryReadVersion.current) return;
          setRecovery(null);
          const reason = harnessErrorText(cause).replace(/。+$/u, "");
          showError(`恢复清单读取失败：${reason}。待确认会话未显示，请稍后重试或重新连接。`);
        });
        const processDefault = status.modelBridge
          ? { provider: status.modelBridge.provider, model: status.modelBridge.model }
          : null;
        // 握手缺该字段（旧内核）时保持上一次取值，不把缺失当成「未禁用」的新事实。
        if (status.modelBridge?.modelCallsDisabled !== undefined) setModelCallsDisabled(status.modelBridge.modelCallsDisabled === true);
        if (processDefault) {
          setDefaultModel(processDefault);
          // 首页没有会话承载模型线路：用户手动选择过就保留，只有显式新建会话或线路失效才回退默认。
          const homeChoice = !activeRef.current ? homeModelChoiceRef.current : null;
          const homeRoute = homeChoice ?? processDefault;
          if (!activeRef.current || activeRef.current.projectId !== HARNESS_PROJECT_ID) {
            setActiveModelProvider(homeRoute.provider); setActiveModelId(homeRoute.model);
            setConfiguredModelLabel(`${homeRoute.provider} · ${homeRoute.model}`);
          } else {
            setConfiguredModelLabel(`${processDefault.provider} · ${processDefault.model}`);
          }
        }
        let modelCatalog: ModelDescriptor[] | null = null;
        try {
          modelCatalog = await configuredModels();
        } catch (cause) {
          if (!cancelled) showError(`模型列表读取失败：${harnessErrorText(cause)}。模型选项未更新，请稍后重试或重新连接。`);
        }
        if (cancelled) return;
        // 读取失败时保留现有选项，避免把一次 RPC 失败显示成「没有可切换的模型」。
        const availableModels = modelCatalog
          ? modelCatalog.filter(model => model?.configured === true && model?.available === true)
          : null;
        if (availableModels) setModelOptions(availableModels);
        const homeChoice = !activeRef.current ? homeModelChoiceRef.current : null;
        if (availableModels && homeChoice && !availableModels.some(model => model.provider === homeChoice.provider && model.id === homeChoice.model)) {
          // 用户选择的线路在刷新后已不可用：清掉手动选择并回到默认线路，避免继续展示或使用失效线路。
          homeModelChoiceRef.current = null;
          if (!activeRef.current && processDefault) {
            setActiveModelProvider(processDefault.provider); setActiveModelId(processDefault.model);
            setConfiguredModelLabel(`${processDefault.provider} · ${processDefault.model}`);
          }
        }
        const version = lifecycleVersion.current;
        const listVersion = threadListVersion.current;
        let sessions: Awaited<ReturnType<typeof listThreads>>;
        let archived: Awaited<ReturnType<typeof listThreads>>;
        try {
          // 已归档会话单独取回；侧栏按 archived 标记分区，未开启「显示已归档」时不会混入常规列表。
          [sessions, archived] = await Promise.all([listThreads(), listThreads(true)]);
        } catch (cause) {
          if (cancelled) return;
          if (listVersion !== threadListVersion.current) { refreshAgain = true; return; }
          // 读取失败时保留当前列表，避免把一次 RPC 失败显示成「没有会话」。
          showError(`会话列表读取失败：${harnessErrorText(cause)}。会话列表未更新，请稍后重试或重新连接。`);
          return;
        }
        if (cancelled) return;
        // 较早的完整快照也可能包含已删除会话或旧名称，不能回写；沿用单飞的尾随刷新补读。
        if (listVersion !== threadListVersion.current) { refreshAgain = true; return; }
        const allSessions = [...sessions, ...archived];
        if (version === lifecycleVersion.current) {
          const next = new Set(allSessions.filter(session => session.status === "running").map(session => session.id));
          runningRef.current = next; setRunningThreadIds(next);
          for (const session of allSessions) if (session.turnId) turnIds.current.set(session.id, session.turnId);
        }
        for (const session of allSessions) session.status = runningRef.current.has(session.id) ? "running"
          : session.lastTurnStatus === "interrupted" ? "interrupted" : "idle";
        setFolders([{ id: HARNESS_PROJECT_ID, name: HARNESS_PROJECT_NAME, sessions: allSessions }]);
        setSessionsLoaded(true);
        const active = activeRef.current;
        if (active?.projectId === HARNESS_PROJECT_ID) {
          const summary = allSessions.find(session => session.id === active.id);
          if (summary) {
            activeRef.current = summary; setActiveSession(summary);
            void readContinuationCheck(summary);
            const provider = summary.provider ?? processDefault?.provider ?? active.provider;
            const model = summary.model ?? modelCatalog?.find(candidate => candidate.provider === provider)?.id ?? processDefault?.model ?? active.model;
            if (provider && model) {
              setActiveModelProvider(provider); setActiveModelId(model); setConfiguredModelLabel(`${provider} · ${model}`);
            }
          }
          await replica.resume(active.id);
        }
      })().finally(() => { refreshing = null; if (refreshAgain && !cancelled) { refreshAgain = false; void refresh(); } });
      return refreshing;
    }
    refreshRef.current = refresh;
    const unsubscribe = window.boss.onNotification(raw => {
      const event = raw as HarnessEvent;
      if (event.method === "harness/connectionStatus" || event.method === "harness/disconnected") flushPendingDelta();
      if (event.method === "harness/connectionStatus") {
        const previous = connectionRef.current;
        const view = mergeConnectionView(previous, connectionViewOf(event.params));
        connectionRef.current = view;
        if (event.params?.state === "ready") {
          // 重连成功也保留上一次断开/启动失败的原因，直到用户关闭或下一次错误替换；
          // 之前已就绪或本来无连接状态时不额外弹提示。
          const leftover = previous && !previous.running ? connectionNotice(previous) : "";
          showError(leftover);
          void refresh();
        }
        else {
          ++recoveryReadVersion.current; setRecovery(null);
          setHarnessUp(false); setContinuationSupported(false); setCapabilities(undefined);
          // 提示跟随连接状态更新：重试是否用尽、自检结论到达都要反映；
          // 自动重试的过渡状态没有新信息，不重新弹出已关闭的提示。
          const notice = view !== previous ? connectionNotice(view) : "";
          if (notice) showError(notice);
        }
        return;
      }
      if (event.method === "harness/disconnected") {
        replica.invalidate(); ++recoveryReadVersion.current; setRecovery(null); setHarnessUp(false); setContinuationSupported(false); setCapabilities(undefined); setConfiguredModelLabel(undefined); setModelOptions([]);
        for (const timer of retryTimers.current.values()) clearTimeout(timer);
        retryTimers.current.clear(); setModelRetries({});
        // 连接状态先于断开通知到达；缺少状态时退回通用提示，仍提醒核对结果未确认的操作。
        showError(connectionNotice(connectionRef.current) || "本地内核已断开，正在恢复连接；结果未确认的对外操作请先核对平台状态。");
        for (const id of runningRef.current) markRunning(id, false);
        return;
      }
      replica.ingest(event);
    });
    void refresh();
    return () => {
      cancelled = true;
      if (pendingDeltaFrame.current !== null) cancelAnimationFrame(pendingDeltaFrame.current);
      pendingDeltaFrame.current = null; pendingDelta.current = null;
      replica.invalidate(); unsubscribe(); if (replicaRef.current === replica) replicaRef.current = null;
    };
  }, [applyQueueBadge, applyQueuePage, clearCompletedUnread, clearModelRetry, markCompletedUnread, markRunning, readContinuationCheck, releaseInterrupt, reportSessionError, updateModelRetry, updateThread]);
  useEffect(() => () => {
    for (const timer of timers.current.values()) clearTimeout(timer);
    for (const timer of retryTimers.current.values()) clearTimeout(timer);
    for (const timer of interruptReleaseTimers.current.values()) clearTimeout(timer);
    if (continuationSubmitTimer.current) clearTimeout(continuationSubmitTimer.current);
  }, []);
  const handleSelectSession = useCallback((session: SessionItem) => {
    const requestVersion = ++selectionVersion.current;
    activeRef.current = session; setActiveSession(session); setIsHomeView(false); showError("");
    // 失败原因属于会话：切到真正失败的会话时恢复提示，用户点进来就是为了看原因。
    const previousFailure = sessionErrors.current.get(session.id);
    if (previousFailure) {
      showError(previousFailure.message);
      if (previousFailure.loginRequired) setErrorLoginRequired(true);
    }
    if (legacyRouteMismatch(session, defaultModel)) showError(LEGACY_ROUTE_HINT);
    const provider = session.provider ?? defaultModel?.provider ?? activeModelProvider;
    const model = session.model ?? (provider === defaultModel?.provider ? defaultModel.model : undefined)
      ?? modelOptions.find(candidate => candidate.provider === provider)?.id ?? activeModelId;
    setActiveModelProvider(provider); setActiveModelId(model);
    setConfiguredModelLabel(legacyRouteMismatch(session, defaultModel) ? `需选择线路 · ${model}` : `${provider} · ${model}`);
    // 队列投影与消息一样按会话保留：切到已有缓存的会话时立刻呈现，不闪烁清空；resume 失败时也不会丢失已排队任务。
    const cachedQueue = queueCache.current.get(session.id);
    setQueueItems(cachedQueue?.items ?? []);
    setQueueMeta(cachedQueue ? { totalItems: cachedQueue.totalItems, activeItems: cachedQueue.activeItems, truncated: cachedQueue.truncated, skippedItems: cachedQueue.skippedItems } : {});
    // 技能映射属于当前会话：回合 id 不保证跨会话唯一，旧映射不能留给新会话命中。
    setTurnSkillIds({});
    void readContinuationCheck(session);
    if (isNarrowViewport) setIsSidebarOpen(false);
    if (session.projectId !== HARNESS_PROJECT_ID) {
      const sample = cache.current.get(session.id) ?? (session.id === "s-algo" ? MOCK_CONVERSATION_THREAD : [
        { id: "sample-user-" + session.id, role: "user" as const, content: session.title },
        { id: "sample-agent-" + session.id, role: "agent" as const, paragraphs: ["这是一段招聘任务示例。你可以在这里预览消息、输入与菜单交互，所有对外操作均未执行。"] },
      ]);
      cache.current.set(session.id, sample); setMessages(sample); setLoadingHistory(null); return;
    }
    const cached = cache.current.get(session.id);
    setMessages(cached ?? []);
    // 未缓存的会话仍在读取历史：显示加载提示，不能先展示成空会话。
    setLoadingHistory(cached ? null : session.id);
    void replicaRef.current?.resume(session.id).then(snapshot => {
      if (selectionVersion.current !== requestVersion || activeRef.current?.id !== session.id) return;
      setLoadingHistory(null);
      // 具体原因已随 session/error 送到界面；这里沿用它，只有取不到时才回退到通用文案。
      if (!snapshot) {
        showError(replicaRef.current?.lastFailure(session.id) ?? "读取会话失败，已保留当前内容。请检查本地内核连接。");
        return;
      }
      // resume 在途期间列表刷新（改名 / 归档 / 切换线路都会触发 refresh）可能已写入更新的元数据：
      // 此时 activeRef 不再是发起选中时的对象，旧快照不得覆盖它。
      const base = resumedSession(activeRef.current, session);
      if (!base) return;
      const provider = snapshot.thread.provider ?? defaultModel?.provider ?? activeModelProvider;
      const model = snapshot.thread.model ?? (provider === defaultModel?.provider ? defaultModel.model : undefined)
        ?? modelOptions.find(candidate => candidate.provider === provider)?.id ?? activeModelId;
      const updated = { ...base, provider: snapshot.thread.provider, model: snapshot.thread.model };
      activeRef.current = updated; setActiveSession(updated);
      const needsRoute = legacyRouteMismatch(updated, defaultModel);
      if (needsRoute) showError(LEGACY_ROUTE_HINT);
      setActiveModelProvider(provider); setActiveModelId(model); setConfiguredModelLabel(needsRoute ? `需选择线路 · ${model}` : `${provider} · ${model}`);
    });
  }, [activeModelId, activeModelProvider, defaultModel, isNarrowViewport, modelOptions, readContinuationCheck]);
  const handleRecoveryView = useCallback((candidate: RecoveryCandidateView) => {
    const session = foldersRef.current.flatMap(folder => folder.sessions).find(item => item.id === candidate.threadId);
    if (!session) { showError("该会话不在当前列表中，请刷新会话列表或重新连接后再试。"); return; }
    handleSelectSession(session);
  }, [handleSelectSession, showError]);
  const handleRecoveryContinue = useCallback((candidate: RecoveryCandidateView) => {
    // 清单只负责定位到会话并展示续接确认区；真正的 turn/continue 必须由用户在那里二次确认。
    if (!candidate.eligible) return;
    const session = foldersRef.current.flatMap(folder => folder.sessions).find(item => item.id === candidate.threadId);
    if (!session) { showError("该会话不在当前列表中，请刷新会话列表或重新连接后再试。"); return; }
    handleSelectSession(session);
  }, [handleSelectSession, showError]);
  useEffect(() => {
    // 启动后恢复上次会话：等会话列表成功加载，记录里的会话已删除或不再列出时清除记录、留在首页。
    if (lastSessionRestore.current !== "pending" || !sessionsLoaded) return;
    lastSessionRestore.current = "done";
    const id = readLastSessionId();
    if (!id) return;
    const session = folders.flatMap(folder => folder.sessions).find(item => item.id === id);
    if (!session) { rememberLastSessionId(null); return; }
    handleSelectSession(session);
  }, [sessionsLoaded, folders, handleSelectSession]);
  useEffect(() => {
    // 首次渲染保留存储里的记录供上面的恢复读取；之后随视图更新，停在首页即清除。
    if (firstSessionRecord.current) { firstSessionRecord.current = false; return; }
    if (!window.boss || lastSessionRestore.current !== "done") return;
    rememberLastSessionId(isHomeView ? null : activeSession?.id ?? null);
  }, [isHomeView, activeSession?.id]);
  /** 清空当前会话视图；不碰错误提示，供「删除后仍需提示」等调用方复用。 */
  const clearActiveConversation = useCallback(() => {
    ++selectionVersion.current; ++continuationReadGeneration.current;
    activeRef.current = null; setActiveSession(null); setMessages([]); setIsHomeView(true); setContinuationCheck(null);
    setLoadingHistory(null);
    setQueueItems([]); setQueueMeta({}); setTurnSkillIds({});
    homeModelChoiceRef.current = null;
    if (defaultModel) { setActiveModelProvider(defaultModel.provider); setActiveModelId(defaultModel.model); setConfiguredModelLabel(`${defaultModel.provider} · ${defaultModel.model}`); }
  }, [defaultModel]);
  // 通知处理在声明前运行不到这里：渲染时写入最新回调，删除回执未确认也能退出已删除的会话。
  const clearDeletedConversation = useCallback((id: string) => {
    if (activeRef.current?.id === id) clearActiveConversation();
  }, [clearActiveConversation]);
  clearDeletedConversationRef.current = clearDeletedConversation;
  // 弹窗在打开时固定目标会话：删除后继续读取或提交只会得到「不存在」，必须随之收起。
  // 其他会话的目标原样保留；`detachedTarget` 返回同一对象时不触发状态更新。
  dismissDeletedTargetsRef.current = (id: string) => {
    const context = detachedTarget(contextTarget, id);
    if (context !== contextTarget) { contextPanel.close(); setContextTarget(context); }
    const usage = detachedTarget(usageTarget, id);
    if (usage !== usageTarget) { threadUsage.close(); setUsageTarget(usage); }
    const exported = detachedTarget(exportTarget, id);
    if (exported !== exportTarget) setExportTarget(exported);
    const branch = detachedTarget(branchTarget, id);
    if (branch !== branchTarget) { setIsBranchesOpen(false); setBranchTarget(branch); }
    const rewind = detachedTarget(rewindTarget, id);
    if (rewind !== rewindTarget) setRewindTarget(rewind);
  };
  const handleNewTask = useCallback(() => {
    clearActiveConversation(); showError("");
  }, [clearActiveConversation]);
  /** 删除会话：失败时保留列表并提示原因；已移除（含内核稍后继续清理）时同步清掉本地状态。 */
  const handleDeleteSession = useCallback(async (session: SessionItem): Promise<boolean> => {
    let warning = "";
    try {
      await deleteThread(session.id);
    } catch (cause) {
      const failure = deleteThreadFailure(cause);
      // 只有内核明确拒绝才能断言聊天仍存在；结果未确认时保留列表并提示核对，不臆断删除结果。
      if (failure.status !== "incomplete") { showError(failure.message); return false; }
      warning = failure.message;
    }
    threadListVersion.current += 1;
    // 与删除通知共用同一组清理：本机回执确认后，连接内不再保留该会话的任何条目。
    queueReads.current.invalidate(session.id);
    forgetDeletedThread([cache.current, queueCache.current, sessionErrors.current, versions.current, turnIds.current, rememberedApprovals.current], session.id);
    forgetApprovalSubmission(session.id);
    clearCompletedUnread(session.id);
    setFolders(previous => previous.map(folder => ({ ...folder, sessions: folder.sessions.filter(item => item.id !== session.id) })));
    // 只清空会话视图，不调用 handleNewTask，避免连删除结果提示一起清掉。
    if (activeRef.current?.id === session.id) clearActiveConversation();
    dismissDeletedTargetsRef.current?.(session.id);
    if (warning) showError(warning);
    return true;
  }, [clearActiveConversation, clearCompletedUnread]);
  /** 归档/恢复会话：成功由内核事件触发列表刷新；失败保留原状态并给出真实原因。 */
  const handleArchiveSession = useCallback(async (session: SessionItem, archived: boolean): Promise<boolean> => {
    try {
      if (archived) await archiveThread(session.id);
      else await unarchiveThread(session.id);
      threadListVersion.current += 1;
      return true;
    } catch (cause) {
      const failure = archiveFailureNotice(archived, cause);
      showError(failure.notice);
      if (!failure.rejected) {
        // 内核可能已经归档 / 恢复；重读列表，不能只凭丢失的回执断言操作未生效。
        threadListVersion.current += 1;
        void refreshRef.current?.();
      }
      return false;
    }
  }, []);
  /**
   * 重命名会话：写入内核标题并持久化；失败保留弹窗与输入，原因由外层提示。
   * 旧别名迁移使用 `silent`：失败时保留本机别名，不打断用户，下次启动再试。
   */
  const handleRenameSession = useCallback(async (
    session: SessionItem,
    name: string,
    options?: { silent?: boolean },
  ): Promise<boolean> => {
    let title: string;
    try {
      title = (await renameThread(session.id, name)).title;
    } catch (cause) {
      const failure = renameFailureNotice(cause);
      if (!options?.silent) {
        showError(failure.notice);
        if (!failure.rejected) {
          // 回执丢失时名称可能已经写入；重读列表让用户以实际标题为准。
          threadListVersion.current += 1;
          void refreshRef.current?.();
        }
      }
      return false;
    }
    threadListVersion.current += 1;
    setFolders(previous => previous.map(folder => ({
      ...folder,
      sessions: folder.sessions.map(item => item.id === session.id ? { ...item, title } : item),
    })));
    if (activeRef.current?.id === session.id) {
      const updated = { ...activeRef.current, title };
      activeRef.current = updated; setActiveSession(updated);
    }
    return true;
  }, []);
  const createConnectionSession = async (): Promise<SessionItem | null> => {
    if (!window.boss || !harnessUp || startingRef.current) return null;
    startingRef.current = true; setStartingSession(true);
    try {
      const session = await startThread("BOSS 直聘账号连接", activeModelId, activeModelProvider);
      insertSession(session); handleSelectSession(session);
      return session;
    } catch (cause) { showError(`连接会话创建失败：${harnessErrorText(cause)}`); return null; }
    finally { startingRef.current = false; setStartingSession(false); }
  };
  const simulate = useCallback((id: string) => {
    markRunning(id, true);
    timers.current.set(id, setTimeout(() => {
      updateThread(id, previous => [...previous, { id: "preview-agent-" + Date.now(), role: "agent", thinkingTime: "界面演示", paragraphs: ["已记录这条示例任务。正式执行时，BOSS Harness 会依据岗位需求、履历事实和你的偏好逐步推进，并在需要对外操作时请你确认。", "当前为界面预览，未调用模型或招聘平台。"] }]);
      markRunning(id, false); timers.current.delete(id);
    }, 1300));
  }, [markRunning, updateThread]);
  const handleSelectModel = useCallback(async (provider: string, model: string): Promise<boolean | string> => {
    const session = activeRef.current;
    if (session?.projectId === HARNESS_PROJECT_ID && !isHomeView) {
      if (!harnessUp || runningRef.current.has(session.id)) return false;
      const selectionVersionAtStart = selectionVersion.current;
      try {
        await setThreadModel(session.id, provider, model);
      } catch (error) {
        const data = (error as { data?: { code?: unknown } } | null)?.data;
        const message = data?.code === "MODEL_SWITCH_QUEUE_PENDING"
          ? "会话仍有排队消息，请先处理或移除队列后再切换模型线路；当前会话选择保持不变。"
          : `模型设置失败：${harnessErrorText(error)}；当前会话选择保持不变。`;
        if (selectionVersion.current === selectionVersionAtStart && activeRef.current?.id === session.id) showError(message);
        // 切走后的失败也要回到发起时的输入区；返回原因而不是只给 false，重新打开菜单时才能核对。
        return message;
      }
      const updated = { ...session, provider, model, reasoningEffort: null };
      threadListVersion.current += 1;
      setFolders(previous => previous.map(folder => ({
        ...folder,
        sessions: folder.sessions.map(item => item.id === updated.id ? { ...item, provider, model, reasoningEffort: null } : item),
      })));
      if (selectionVersion.current !== selectionVersionAtStart || activeRef.current?.id !== session.id) return true;
      activeRef.current = updated; setActiveSession(updated); showError("");
      void sessionReasoning.refresh(); void readContinuationCheck(updated);
    }
    if (isHomeView) homeModelChoiceRef.current = { provider, model };
    setActiveModelProvider(provider); setActiveModelId(model); setConfiguredModelLabel(`${provider} · ${model}`);
    return true;
  }, [harnessUp, isHomeView, readContinuationCheck, sessionReasoning]);
  const send = useCallback(async (id: string, text: string, real: boolean, model: string | undefined, skillIds: string[] = []): Promise<boolean | "uncertain"> => {
    if (real && !harnessUp) { showError("本地内核未连接，请重启应用后再发起任务。"); return false; }
    if (runningRef.current.has(id)) { showError("该会话仍在运行，请等待结束或停止后再发送。"); return false; }
    const clientId = crypto.randomUUID();
    updateThread(id, previous => [...previous, { id: clientId, role: "user", content: text }]);
    if (!real) { simulate(id); return true; }
    markRunning(id, true);
    let rejected = false;
    // 压缩覆盖只作用于本会话下一条直接发送；入队、转向与续接不携带该覆盖。
    // 明确拒绝时写回本次取出的覆盖，回执未知与成功则保持已消耗。
    const override = autoCompaction.take(id);
    try {
      const accepted = await sendTurn(id, text, clientId, model, skillIds, override);
      turnIds.current.set(id, accepted.turnId);
      // 回合列表要等回合持久化后才包含本次技能；先用发送参数补上，运行中的用户消息即可显示。
      // 去重回执复用已有回合，本次参数未必等于该回合实际注入的技能，交给回合列表核对。
      if (!accepted.deduplicated && skillIds.length && activeRef.current?.id === id) {
        setTurnSkillIds(previous => ({ ...previous, [accepted.turnId]: [...skillIds] }));
      }
    } catch (cause) {
      markRunning(id, false);
      rejected = isHarnessRpcRejection(cause);
      reportSessionError(id, sendFailureNotice(cause));
      // 明确拒绝说明回合没有启动：撤回乐观插入的消息并恢复本次消耗的覆盖，调用方据返回的 false 保留草稿。
      if (rejected) {
        autoCompaction.restore(id, override);
        updateThread(id, previous => previous.filter(item => item.id !== clientId));
      }
      // 两种失败都重新读取会话收敛；明确拒绝也可能已经留下失败回合记录。
      const replica = replicaRef.current;
      const snapshot = await replica?.resume(id);
      // resume 以 null 表示读取失败，原始发送原因须与其失败记录一并保留。
      const verificationFailure = replica?.lastFailure(id);
      if (!snapshot && verificationFailure) {
        reportSessionError(id, sendFailureRecheckNotice(cause, verificationFailure));
      }
      // 非明确拒绝无法证明消息没有进入会话：快照可能覆盖乐观消息，交回草稿，不能当作已送达。
      return rejected ? false : "uncertain";
    }
    return true;
  }, [harnessUp, updateThread, markRunning, reportSessionError, simulate, autoCompaction.restore, autoCompaction.take]);
  const handleStartSessionWithPrompt = useCallback((prompt: string, _domain: string, provider: string, modelId: string, skillIds: string[] = []): Promise<SessionStartOutcome> => {
    return (async (): Promise<SessionStartOutcome> => {
      if (window.boss && !harnessUp) { showError("本地内核未连接，请检查启动配置并重启应用。"); return { status: "failed" }; }
      if (startingRef.current) { showError("已有任务正在创建或运行，请等待结束或停止后再创建。"); return { status: "failed" }; }
      // 首页在输入区校验后才追加项目上下文；创建会话前按最终消息再校验，避免留下空聊天。
      const promptLength = codePointLength(prompt);
      if (promptLength > MAX_MESSAGE_TEXT_LENGTH) {
        showError(`首条消息连同项目上下文与附件共 ${formatCount(promptLength)} 字符，超过单条 ${formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限；请减少附件或精简正文后再发送，草稿已保留。`);
        return { status: "failed" };
      }
      const requestVersion = selectionVersion.current;
      startingRef.current = true; setStartingSession(true);
      let started: SessionItem | null = null;
      try {
        setActiveModelId(modelId);
        setActiveModelProvider(provider);
        const title = sessionTitleFromPrompt(prompt);
        started = harnessUp ? await startThread(title, modelId, provider) : { id: "preview-" + Date.now(), title, timeAgo: "刚刚", status: "idle" as const, projectId: MOCK_PROJECT_FOLDERS[0]?.id ?? "preview", provider, model: modelId };
        insertSession(started);
        const transferred = await send(started.id, prompt, started.projectId === HARNESS_PROJECT_ID, started.model ?? modelId, skillIds);
        // 会话已经建立，但首条消息是否送达无法确认：留在首页保留草稿，并指出可核对的位置。
        if (transferred === "uncertain") {
          const outcome: SessionStartOutcome = { status: "unconfirmed", session: started };
          showError(sessionStartNotice(outcome) ?? "");
          return outcome;
        }
        // 明确拒绝说明消息没有进入会话；会话已经存在，不能再让调用方以为创建失败。
        if (!transferred) {
          const outcome: SessionStartOutcome = { status: "unsent", session: started };
          // 与「结果未确认」一致：覆盖发送提示，说明会话已创建与草稿去向，
          // 避免用户在首页重发而多建一个空会话；具体拒绝原因仍保存在该会话的错误记录里。
          showError(sessionStartNotice(outcome) ?? "");
          return outcome;
        }
        if (selectionVersion.current === requestVersion) {
          ++selectionVersion.current; activeRef.current = started; setActiveSession(started); setIsHomeView(false);
          setMessages(cache.current.get(started.id) ?? []);
          // 新会话不得沿用上一会话的队列与续接提示；随后到达的快照会按新会话重新写入。
          setQueueItems([]); setQueueMeta({}); setContinuationCheck(null);
        }
        return { status: "started", session: started };
      } catch (cause) {
        // 只有 startThread 抛错才代表会话不存在；insertSession 之后出错说明会话已经建立，
        // 首条消息的提交结果同样无法确认，不能报告「未能创建会话」。
        if (started) {
          const outcome: SessionStartOutcome = { status: "unconfirmed", session: started };
          showError(`首条消息提交失败：${harnessErrorText(cause)}。${sessionStartNotice(outcome)}`);
          return outcome;
        }
        showError(`创建会话失败：${harnessErrorText(cause)}`); return { status: "failed" };
      } finally { startingRef.current = false; setStartingSession(false); }
    })();
  }, [harnessUp, insertSession, send]);
  const handleSendMessage = useCallback((text: string, skillIds: string[] = []) => {
    const session = activeRef.current; if (!session || !text.trim()) return false;
    if (session.projectId !== HARNESS_PROJECT_ID) return send(session.id, text, false, activeModelId, skillIds);
    if (legacyRouteMismatch(session, defaultModel)) { showError(LEGACY_ROUTE_HINT); return false; }
    // 会话线路由内核持久化的 provider/model 决定；只发送会话自身记录的模型，避免切换后携带旧选择。
    return send(session.id, text, true, session.model, skillIds);
  }, [send, activeModelId, defaultModel]);
  const handleContinueInterruptedTurn = useCallback(async () => {
    const check = continuationCheck;
    if (!harnessUp || !continuationSupported) {
      setContinuationCheck(previous => previous ? { ...previous, error: !harnessUp
        ? "本地内核未连接。重新连接并刷新预检状态后再操作。"
        : "当前本地内核版本不支持显式续接。" } : previous);
      return;
    }
    if (!check?.response?.eligible || check.loading || check.submitting || check.uncertain ||
        activeRef.current?.id !== check.threadId) return;
    const key = `${check.threadId}:${check.sourceTurnId}`;
    if (continuationSubmitting.current === key) return;
    const token = {};
    continuationSubmitting.current = key;
    continuationSubmitToken.current = token;
    setContinuationCheck(previous => previous && previous.threadId === check.threadId && previous.sourceTurnId === check.sourceTurnId
      ? { ...previous, submitting: true, error: undefined } : previous);
    const continuationId = crypto.randomUUID();
    let timedOut = false;
    if (continuationSubmitTimer.current) clearTimeout(continuationSubmitTimer.current);
    const timer = setTimeout(() => {
      if (continuationSubmitTimer.current !== timer) return;
      continuationSubmitTimer.current = null;
      if (continuationSubmitToken.current !== token) return;
      timedOut = true;
      continuationSubmitToken.current = null;
      continuationSubmitting.current = null;
      const notice = "续接请求等待超时，回执尚未确认；已重新读取预检状态，本次不会自动重发。";
      const session = activeRef.current;
      if (session?.id === check.threadId) void readContinuationCheck(session, notice, true);
      else setContinuationCheck(previous => matchesContinuation(previous, check)
        ? { ...previous, submitting: false, uncertain: true, error: notice } : previous);
    }, 10000);
    continuationSubmitTimer.current = timer;
    const clearTimer = () => {
      if (continuationSubmitTimer.current !== timer) return;
      clearTimeout(timer);
      continuationSubmitTimer.current = null;
    };
    try {
      const response = await continueTurn({ threadId: check.threadId, sourceTurnId: check.sourceTurnId, continuationId });
      clearTimer();
      const continuedTurnId = turnIdOf(response.turnId);
      if (response.continuedFromTurnId !== check.sourceTurnId || response.continuationId !== continuationId || !continuedTurnId) {
        throw new Error("续接回执与请求不一致");
      }
      turnIds.current.set(check.threadId, continuedTurnId);
      // 只清理本次续接对应的提示；期间切换到其它会话时，新会话的提示必须保留。
      setContinuationCheck(previous => matchesContinuation(previous, check) ? null : previous);
      // 已续接的会话不再等待处理，从恢复清单移除，避免重复提示同一条中断。
      setRecovery(previous => {
        if (!previous) return previous;
        const candidates = previous.candidates.filter(candidate => candidate.threadId !== check.threadId || candidate.sourceTurnId !== check.sourceTurnId);
        return candidates.length > 0 || previous.unstable ? { ...previous, candidates } : null;
      });
      markRunning(check.threadId, true);
      void replicaRef.current?.resume(check.threadId);
    } catch (error) {
      clearTimer();
      // 超时兜底已复位界面并刷新预检；迟到的失败不覆盖新的预检状态。
      if (timedOut) return;
      const rpc = error && typeof error === "object" ? error as { rpcError?: unknown; message?: unknown; data?: unknown } : null;
      const rpcData = rpc?.data && typeof rpc.data === "object" ? rpc.data as Record<string, unknown> : null;
      if (rpc?.rpcError === true && typeof rpc.message === "string") {
        const reasonCode = typeof rpcData?.code === "string" ? rpcData.code : undefined;
        const rejection = `续接被内核拒绝：${rpc.message}${reasonCode ? `（${reasonCode}）` : ""}`;
        const session = activeRef.current;
        if (session?.id === check.threadId) void readContinuationCheck(session, rejection);
        else setContinuationCheck(previous => previous && previous.threadId === check.threadId
          ? { ...previous, submitting: false, error: rejection } : previous);
        return;
      }
      setContinuationCheck(previous => previous && previous.threadId === check.threadId && previous.sourceTurnId === check.sourceTurnId
        ? { ...previous, submitting: false, uncertain: true,
            error: `续接请求的回执尚未确认：${harnessErrorText(error)}。请先刷新状态；本次不会自动重发。` } : previous);
      void replicaRef.current?.resume(check.threadId);
    } finally {
      if (continuationSubmitToken.current === token) {
        continuationSubmitToken.current = null;
        continuationSubmitting.current = null;
      }
    }
  }, [continuationCheck, continuationSupported, harnessUp, markRunning, readContinuationCheck]);
  const handleQueueMessage = useCallback(async (text: string, intent: QueueIntent, clientUserMessageId: string, skillIds: string[] = []): Promise<boolean> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID || !harnessUp || !text.trim()) return false;
    if (intent === "steering") {
      const expectedTurnId = turnIds.current.get(session.id);
      if (!runningRef.current.has(session.id) || !expectedTurnId) {
        showError("当前回合已结束或状态尚未同步；消息仍保留在输入框，请刷新后再提交。");
        await replicaRef.current?.resume(session.id);
        return false;
      }
      const item = await steerTurn({ threadId: session.id, expectedTurnId, input: text, clientUserMessageId });
      if (activeRef.current?.id === session.id) {
        queueReads.current.invalidate(session.id);
        applyQueuePage(patchQueuePage(queueCache.current.get(session.id), item), session.id);
      }
      return true;
    }
    // 后续回合与直接发送共享同一个待应用覆盖；转向消息不支持该覆盖。
    const policy = autoCompaction.take(session.id);
    const item = await queueFollowUp({ threadId: session.id, input: text, clientUserMessageId, skillIds,
      ...(policy ? { autoCompaction: policy } : {}) }).catch(async cause => {
      // 明确拒绝说明消息没有入队：恢复本次消耗的覆盖后继续抛出，调用方行为不变。
      if (isHarnessRpcRejection(cause)) autoCompaction.restore(session.id, policy);
      else if (activeRef.current?.id === session.id) {
        // 非拒绝异常的回执未确认：按读取守卫重读一次队列收敛面板，再交出原错误；不自动重发。
        const read = queueReads.current.issue(session.id);
        try {
          const page = await listQueue(session.id);
          if (activeRef.current?.id === session.id) read.commit(() => applyQueuePage(page, session.id));
        } catch { /* 重读失败不掩盖原提交错误，面板保留上一次内容 */ }
      }
      throw cause;
    });
    if (activeRef.current?.id === session.id) {
      queueReads.current.invalidate(session.id);
      applyQueuePage(patchQueuePage(queueCache.current.get(session.id), item), session.id);
    }
    return true;
  }, [applyQueuePage, harnessUp, autoCompaction.restore, autoCompaction.take]);
  const handleCheckQueueSubmission = useCallback(async (clientUserMessageId: string): Promise<QueueSubmissionCheck> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID || !harnessUp) return { status: "unavailable" };
    let page: QueuePage;
    const read = queueReads.current.issue(session.id);
    try {
      page = await listQueue(session.id);
    } catch (cause) {
      return { status: "unavailable", reason: harnessErrorText(cause) };
    }
    read.commit(() => {
      if (activeRef.current?.id === session.id) applyQueuePage(page, session.id);
    });
    // 有界投影未命中不能证明消息不在队列；截断时交给界面按「无法确认」处理。
    return queueSubmissionLookup(page, clientUserMessageId);
  }, [applyQueuePage, harnessUp]);
  const handleRetryQueueItem = useCallback(async (item: QueueItem): Promise<QueueRetryOutcome> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) return { status: "skipped", reason: "当前会话不连接本机内核" };
    if (!harnessUp) return { status: "skipped", reason: "本机内核未连接" };
    // 归档会话没有派发路径，入队只会被内核拒绝；在发出前说明恢复步骤。
    if (session.archived === true) return { status: "skipped", reason: "会话已归档，请先在侧栏恢复会话再重新排队" };
    // 列表与会话读取会截断长正文，重新排队必须使用持久化的完整输入。
    let full: QueueItem;
    try {
      full = await readQueueItem(session.id, item.id);
    } catch (cause) {
      // 读取发生在入队之前：重新排队没有发出，不能按「结果未确认」提示。
      return { status: "skipped", reason: `读取完整输入失败（${harnessErrorText(cause)}）` };
    }
    if (!queueItemRetryable(full)) {
      retryRequestIds.current.delete(`${session.id}:${item.id}`);
      if (activeRef.current?.id === session.id) showError("队列项状态已变化或当前不支持重新排队，请刷新队列后再决定。");
      return { status: "skipped", reason: "队列项状态已变化或当前不支持重新排队，请先刷新队列" };
    }
    // 超时或回执丢失时内核可能已经入队：同一队列项的重试必须复用请求编号，
    // 让 queue/add 按编号幂等返回已有项，而不是再入一条同文消息。
    const retryKey = `${session.id}:${item.id}`;
    const retryId = retryRequestIds.current.get(retryKey)
      ?? (typeof full.clientUserMessageId === "string" && full.clientUserMessageId ? full.clientUserMessageId : crypto.randomUUID());
    retryRequestIds.current.set(retryKey, retryId);
    let created: QueueItem;
    try {
      created = await queueFollowUp({ threadId: session.id, input: full.input,
        clientUserMessageId: retryId, skillIds: full.skillIds ?? [],
        ...(full.autoCompaction ? { autoCompaction: full.autoCompaction } : {}) });
    } catch (cause) {
      // 内核明确拒绝时请求没有入队；断连或回执不可读才交给面板按未确认处理。
      const rejection = queueRetryRejection(cause);
      if (rejection) {
        retryRequestIds.current.delete(retryKey);
        return rejection;
      }
      throw cause;
    }
    let removed = true;
    try {
      await removeQueuedItem(session.id, item.id);
    } catch {
      // 新请求已受理；旧项撤回可能被拒绝，也可能已生效但回执丢失，必须交给用户核对。
      removed = false;
    }
    let page: QueuePage | null = null;
    let refreshFailure: unknown = null;
    const read = queueReads.current.issue(session.id);
    try {
      page = await listQueue(session.id);
    } catch (cause) {
      refreshFailure = cause;
    }
    if (activeRef.current?.id === session.id) {
      if (page) {
        read.commit(() => applyQueuePage(page, session.id));
      } else {
        // 刷新失败时按本地结果收敛；若已有更新的读取在途，交给它写入，避免回退。
        read.commit(() => {
          const previousPage = queueCache.current.get(session.id);
          applyQueuePage(queueRetryPage(previousPage, queueItems, item.id, created, removed), session.id);
        });
      }
      if (refreshFailure) {
        // 新请求已受理；刷新失败时按本地结果更新并说明其余条目可能过期，不回滚这次重新排队。
        showError(`重新排队已受理，但队列刷新失败：${harnessErrorText(refreshFailure)}。界面按本地结果更新，其余条目可能已过期。`);
      }
    }
    // 面板按会话保存部分完成回执；批量须停止，但不能漏计已经受理的新项。
    // 旧项已撤回时这次重试已确认完成，释放请求编号；部分完成时保留，供核对后重试复用。
    if (removed) retryRequestIds.current.delete(retryKey);
    return removed ? { status: "done" } : { status: "partial" };
  }, [applyQueuePage, harnessUp, queueItems]);
  const handleRemoveQueueItem = useCallback(async (queueId: string): Promise<QueueActionOutcome> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) return { status: "skipped", reason: "当前会话不连接本机内核" };
    if (!harnessUp) return { status: "skipped", reason: "本机内核未连接" };
    try {
      const item = await removeQueuedItem(session.id, queueId);
      if (activeRef.current?.id === session.id) {
        queueReads.current.invalidate(session.id);
        applyQueuePage(patchQueuePage(queueCache.current.get(session.id), item), session.id);
      }
      return { status: "done" };
    } catch (cause) {
      const rejection = isHarnessRpcRejection(cause)
        ? { status: "skipped" as const, reason: harnessErrorText(cause) } : null;
      if (activeRef.current?.id !== session.id) return rejection ?? { status: "uncertain" };
      // 明确拒绝没有撤回条目，但视图可能已过期；重读队列，断连或回执不可读仍按未确认处理。
      let page: QueuePage | null = null;
      let rereadFailure: unknown = null;
      const read = queueReads.current.issue(session.id);
      try { page = await listQueue(session.id); } catch (verify) { rereadFailure = verify; }
      if (activeRef.current?.id !== session.id) return rejection ?? { status: "uncertain" };
      if (page) read.commit(() => applyQueuePage(page, session.id));
      if (rejection) {
        return rereadFailure
          ? { status: "skipped", reason: `${rejection.reason}；队列刷新失败（${harnessErrorText(rereadFailure)}），面板可能已过期` }
          : rejection;
      }
      showError(page
        ? `撤回结果尚未确认（${harnessErrorText(cause)}），已重新读取队列；不会自动重复撤回。`
        : unconfirmedFailure("撤回结果", cause, rereadFailure, "请稍后核对，不会自动重复撤回。"));
      return { status: "uncertain" };
    }
  }, [applyQueuePage, harnessUp]);
  const handleRefreshQueue = useCallback(async (): Promise<QueueRefreshResult> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) return { ok: false, message: "当前会话不连接本机内核" };
    if (!harnessUp) return { ok: false, message: "本机内核未连接" };
    try {
      const read = queueReads.current.issue(session.id);
      const page = await listQueue(session.id);
      read.commit(() => {
        if (activeRef.current?.id === session.id) applyQueuePage(page, session.id);
      });
      return { ok: true };
    } catch (cause) {
      // 读不到内核状态时保留面板旧内容，由面板显示原因。
      return { ok: false, message: harnessErrorText(cause) };
    }
  }, [applyQueuePage, harnessUp]);
  const handleReadQueueItem = useCallback(async (item: QueueItem): Promise<QueueItem> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) throw new Error("当前会话不连接本机内核");
    if (!harnessUp) throw new Error("本机内核未连接");
    // 队列面板只拿到截断预览；核对全文必须走 queue/get，不能把预览当成完整输入。
    return readQueueItem(session.id, item.id);
  }, [harnessUp]);
  const handleUpdateQueueItem = useCallback(async (item: QueueItem, input: string): Promise<QueueItem> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) throw new Error("当前会话不连接本机内核");
    if (!harnessUp) throw new Error("本机内核未连接");
    const updated = await updateQueuedItem(session.id, item.id, input);
    if (activeRef.current?.id === session.id) {
      queueReads.current.invalidate(session.id);
      applyQueuePage(patchQueuePage(queueCache.current.get(session.id), updated), session.id);
    }
    return updated;
  }, [applyQueuePage, harnessUp]);
  const handleSteerQueueItem = useCallback(async (item: QueueItem): Promise<QueueActionOutcome> => {
    const session = activeRef.current;
    if (!session || session.projectId !== HARNESS_PROJECT_ID) return { status: "skipped", reason: "当前会话不连接本机内核" };
    if (!harnessUp) return { status: "skipped", reason: "本机内核未连接" };
    if (session.archived === true) return { status: "skipped", reason: "会话已归档，请先在侧栏恢复会话" };
    if (!runningRef.current.has(session.id)) return { status: "skipped", reason: "当前没有运行中的回合" };
    if (item.kind !== "followUp" || item.status !== "queued") {
      return { status: "skipped", reason: "只有排队中的后续消息可以转为当前回合" };
    }
    if ((item.skillIds?.length ?? 0) > 0) return { status: "skipped", reason: "带技能的消息不能转为当前回合" };
    if (item.autoCompaction) return { status: "skipped", reason: "带自动压缩覆盖的消息不能转为当前回合" };
    const expectedTurnId = turnIds.current.get(session.id);
    if (!expectedTurnId) return { status: "skipped", reason: "当前回合标识尚未就绪" };
    let updated: QueueItem;
    try {
      updated = await steerQueuedItem({ threadId: session.id, queueId: item.id, expectedTurnId });
    } catch (cause) {
      const rejection = queueRetryRejection(cause);
      if (rejection) return rejection;
      throw cause;
    }
    if (activeRef.current?.id === session.id) {
      queueReads.current.invalidate(session.id);
      applyQueuePage(patchQueuePage(queueCache.current.get(session.id), updated), session.id);
    }
    return { status: "done" };
  }, [applyQueuePage, harnessUp]);
  const handleInterrupt = useCallback(() => {
    const id = activeRef.current?.id; if (!id || !runningRef.current.has(id)) return;
    const timer = timers.current.get(id);
    if (timer) {
      clearTimeout(timer); timers.current.delete(id); markRunning(id, false);
      updateThread(id, previous => [...previous, { id: "stopped-" + Date.now(), role: "agent", paragraphs: ["已停止界面演示。"] }]); return;
    }
    // 停止请求在途时忽略重复点击：点击是用户确认停止的常见动作，第二个请求会在首个受理后
    // 返回「没有可停止的回合」，界面不能把它当成失败。请求结算后允许再次发起停止。
    if (interruptInFlight.current.has(id)) return;
    interruptInFlight.current.add(id);
    // 忙碌状态与在途标记按同一会话集合记录：另一会话发起停止不能覆盖这里的状态。
    setStoppingThreadIds(current => current.has(id) ? current : new Set(current).add(id));
    // 受理成功时回合收尾稍后才结束：保持按钮禁用直到运行状态清除；通知丢失时兜底恢复，允许再次尝试。
    interruptReleaseTimers.current.set(id, setTimeout(() => releaseInterrupt(id), 10000));
    // 停止说明先写入；重新读取若失败，读取记录会覆盖它，必须在同一次读取结算后补回停止主因。
    const recheckAfterStopFailure = (notice: string, combine: (readFailure: string) => string) => {
      reportSessionError(id, notice);
      const replica = replicaRef.current;
      void replica?.resume(id).then(snapshot => {
        // resume 以 null 表示读取失败；读取失败记录已含原因与处理建议。
        const readFailure = replica?.lastFailure(id);
        if (!snapshot && readFailure) reportSessionError(id, combine(readFailure));
      });
    };
    // 携带界面正在展示的回合：该回合已被排队的后续回合替代时，内核拒绝而不是中断新回合。
    const expectedTurnId = turnIds.current.get(id);
    void interruptTurn(id, expectedTurnId).then(interrupted => {
      if (!interrupted) {
        // 内核明确回报没有可停止的回合：无需等待回合结束通知，立即恢复可停止并按既有规则核对。
        releaseInterrupt(id);
        if (runningRef.current.has(id)) recheckAfterStopFailure(stopMissingNotice, stopMissingRecheckNotice);
      }
    }).catch(cause => {
      releaseInterrupt(id);
      if (!runningRef.current.has(id)) return;
      recheckAfterStopFailure(stopFailureNotice(cause), readFailure => stopFailureRecheckNotice(cause, readFailure));
    });
  }, [markRunning, releaseInterrupt, reportSessionError, updateThread]);
  const handleApproval = useCallback(async (approvalId: string, approved: boolean, toolName: string, remember: boolean, messageId?: string, threadId?: string) => {
    const session = activeRef.current;
    const targetThreadId = threadId ?? session?.id;
    if (!targetThreadId) return { delivery: "rejected" as const, reason: "没有当前会话" };
    const submission = approvalSubmissionFor(targetThreadId);
    // 同步持有锁：通知切回后新挂载的卡片也不能在原回执到达前再次提交。
    if (messageId) submission.begin(messageId);
    const outcome = await respondApproval(approvalId, approved);
    // 已删除或被替换的实例不再拥有界面状态；保留真实回执，不恢复消息、记住选择或触发读取。
    if (!approvalSubmissionIsCurrent(targetThreadId, submission)) return outcome;
    if (outcome.delivery !== "accepted") {
      // 只有回合已结束或审批记录已变更时才重读会话：APPROVAL_BUSY 时回合仍在运行，
      // 全量快照会覆盖正在流式输出的增量，只提示用户先停止或等待。
      if (outcome.code && approvalRejectionRefreshes(outcome.code)) void replicaRef.current?.resume(targetThreadId);
      const detail = outcome.reason ?? "";
      if (messageId) submission.settle(messageId, outcome.delivery === "unconfirmed"
        ? approvalUnconfirmedNotice(detail)
        : approvalRejectionNotice(outcome.code, detail));
      return outcome;
    }
    // 已受理的标记写回会话缓存：通知切换后重新挂载仍显示已提交，而不是恢复可点击。
    if (messageId) {
      updateThread(targetThreadId, previous => previous.map(message => message.id === messageId && message.approval
        ? { ...message, approval: { ...message.approval, submitted: true } } : message));
      submission.settle(messageId, "");
    }
    const approval = cache.current.get(targetThreadId)?.find(message => message.approval?.approvalId === approvalId)?.approval;
    // 只有明确标为非高风险且带参数摘要的审批才写入记住记录；按 (toolName, paramsDigest) 绑定作用域。
    if (remember && approved && approval && !approvalConsequential(approval.consequential)) {
      const paramsDigest = approval.paramsDigest;
      if (paramsDigest && approval.toolName) {
        const tools = rememberedApprovals.current.get(targetThreadId) ?? new Map<string, Set<string>>();
        const digests = tools.get(approval.toolName) ?? new Set<string>();
        digests.add(paramsDigest);
        tools.set(approval.toolName, digests);
        rememberedApprovals.current.set(targetThreadId, tools);
      }
    }
    return { delivery: "accepted" as const };
  }, [updateThread]);
  const openRewind = useCallback(() => {
    const session = activeRef.current;
    if (!session) { showError("请先打开一段聊天。"); return; }
    if (runningRef.current.has(session.id)) { showError("请先停止当前回合，再选择分支位置。"); return; }
    // 目标与消息在打开时固定：通知切换活动会话后，确认仍在原会话上执行。
    setRewindTarget({ threadId: session.id, title: session.title, messages: cache.current.get(session.id) ?? [],
      fork: !(!window.boss && session.projectId !== HARNESS_PROJECT_ID) });
  }, []);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      // 窄窗抽屉先消费 Esc，且不进入双击回溯计时；已有菜单或弹窗会在捕获阶段先处理。
      if (event.key === "Escape" && isNarrowViewport && isSidebarOpen) {
        event.preventDefault();
        lastEsc.current = 0;
        setIsSidebarOpen(false);
        return;
      }
      const command = event.metaKey || event.ctrlKey;
      if (event.key === "Escape") { const now = Date.now(); if (now - lastEsc.current < 450) { openRewind(); lastEsc.current = 0; } else lastEsc.current = now; return; }
      if (!command) return;
      if (isCommandChord(event, "k", { shift: true })) { event.preventDefault(); setIsCockpitOpen(true); }
      if (isCommandChord(event, ";")) { event.preventDefault(); setIsSideChatOpen(previous => !previous); }
      if (isCommandChord(event, "b")) { event.preventDefault(); setIsSidebarOpen(previous => !previous); }
      if (isCommandChord(event, "/")) { event.preventDefault(); setIsShortcutsOpen(previous => !previous); }
    };
    window.addEventListener("keydown", handle); return () => window.removeEventListener("keydown", handle);
  }, [isNarrowViewport, isSidebarOpen, openRewind]);
  const preview = !window.boss && activeSession?.projectId !== HARNESS_PROJECT_ID;
  // 目标仍在前台时使用实时消息；通知切走后使用打开时缓存的同会话消息做回合标签。
  const usageMessages = usageTarget && activeSession?.id !== usageTarget.threadId ? cache.current.get(usageTarget.threadId) ?? [] : messages;
  const branchMessages = branchTarget && activeSession?.id !== branchTarget.threadId ? cache.current.get(branchTarget.threadId) ?? [] : messages;
  const activeBranchControl = sessionBranches.threadControl(contextThreadId);
  const activeBranchState = activeBranchControl.state;
  // 弹窗使用固定目标的分支状态；聊天区始终使用活动会话自己的摘要状态与取消入口。
  const branchState = branchTarget ? sessionBranches.threadControl(branchTarget.threadId).state : activeBranchState;
  const branchSummaryRunning = Boolean(contextThreadId && activeBranchState.summaryJob?.status === "running");
  const compacting = branchSummaryRunning || contextPanel.state.lifecycleActive === true
    || (contextPanel.state.job?.status === "running" && contextPanel.state.lifecycleActive !== false
      && !contextPanel.state.lifecycleReleased);
  const branchBlock = contextThreadId ? branchSwitchBlock({ connected: harnessUp, archived: activeSession?.archived === true,
    running: runningThreadIds.has(contextThreadId), queueItems, compacting, switching: activeBranchState.switching }) : null;
  const sessionProvider = activeSession?.provider ?? defaultModel?.provider;
  const branchSummaryUnavailable = !harnessUp ? "本地内核未连接。"
    : typeof sessionProvider === "string" && sessionProvider.toLowerCase() === "none" ? "当前会话的模型线路为 none（未配置模型），无法生成摘要。" : null;
  const branchesVisible = Boolean(branchCapability && contextThreadId && !preview
    && (activeBranchState.turnCount > 0 || messages.some(message => message.turnId)));
  // 目标不在前台时无法旁路读取它的队列与压缩状态：界面只固定归档 / 运行 / 切换中，切换前由 switchTo 重新核对队列。
  const branchDialogBlock = branchTarget ? branchSwitchBlock({ connected: harnessUp, archived: branchTarget.archived,
    running: runningThreadIds.has(branchTarget.threadId),
    queueItems: branchTarget.threadId === contextThreadId ? queueItems : [],
    compacting: branchTarget.threadId === contextThreadId ? compacting : false,
    switching: branchState.switching }) : null;
  const branchDialogSummaryUnavailable = branchTarget
    ? (!harnessUp ? "本地内核未连接。"
      : branchTarget.provider?.toLowerCase() === "none" ? "当前会话的模型线路为 none（未配置模型），无法生成摘要。" : null)
    : branchSummaryUnavailable;
  const branchDialogVisible = Boolean(branchCapability && branchTarget
    && (branchState.turnCount > 0 || branchMessages.some(message => message.turnId)));
  // 目标会话已没有可展示的分支时收起弹窗并解除固定，避免后台继续锁定旧会话。
  useEffect(() => {
    if (isBranchesOpen && branchTarget && !branchDialogVisible) { setIsBranchesOpen(false); setBranchTarget(null); }
  }, [isBranchesOpen, branchTarget, branchDialogVisible]);
  return <>
    <AppShell loginEntryRef={loginEntryRef} isDark={isDark} theme={theme} themeSaveFailed={themeSaveFailed} onToggleTheme={() => setTheme(isDark ? "light" : "dark")} onThemeChange={setTheme} isSidebarOpen={isSidebarOpen} isNarrowViewport={isNarrowViewport} onToggleSidebar={() => setIsSidebarOpen(previous => !previous)}
      folders={folders} activeSession={activeSession} isHomeView={isHomeView} messages={messages} turnSkillIds={turnSkillIds} currentMode={currentMode} onModeChange={setCurrentMode} completedUnread={completedUnread} loadingHistory={activeSession !== null && loadingHistory === activeSession.id}
      onSelectSession={handleSelectSession} onNewTask={handleNewTask} onDeleteSession={handleDeleteSession} onArchiveSession={handleArchiveSession} onRenameSession={window.boss ? handleRenameSession : undefined} onSendMessage={handleSendMessage} onQueueMessage={handleQueueMessage} onCheckQueueSubmission={handleCheckQueueSubmission} queueItems={queueItems} queueTotalItems={queueMeta.totalItems} queueActiveItems={queueMeta.activeItems} queueTruncated={queueMeta.truncated} queueSkippedItems={queueMeta.skippedItems} onRemoveQueueItem={handleRemoveQueueItem} onRetryQueueItem={handleRetryQueueItem} onReadQueueItem={handleReadQueueItem} onUpdateQueueItem={capabilities?.queueUpdate === true ? handleUpdateQueueItem : undefined} onSteerQueueItem={capabilities?.queueSteer === true ? handleSteerQueueItem : undefined} steerAvailable={Boolean(activeSession && runningThreadIds.has(activeSession.id))} onRefreshQueue={handleRefreshQueue} autoCompactionConfig={capabilities?.autoCompactionConfig === true} simulateLocal={preview} harnessUp={harnessUp} sessionsLoaded={sessionsLoaded}
      onCreateConnectionSession={createConnectionSession}
      sessionReasoning={contextThreadId ? sessionReasoning : undefined}
      running={Boolean(activeSession && runningThreadIds.has(activeSession.id))} runningThreadCount={runningThreadIds.size} stopping={Boolean(activeSession && stoppingThreadIds.has(activeSession.id))} taskBlocked={startingSession || branchSummaryRunning}
      continuationCheck={continuationCheck} onContinueInterruptedTurn={handleContinueInterruptedTurn}
      recovery={sessionsLoaded ? recovery : null} continuationSupported={continuationSupported} onRecoveryView={handleRecoveryView} onRecoveryContinue={handleRecoveryContinue}
      modelRetry={activeSession && !isHomeView ? modelRetries[activeSession.id] : undefined}
      onDismissModelRetry={() => { const id = activeRef.current?.id; if (id) clearModelRetry(id); }}
      sessionBranches={branchesVisible ? { summaries: activeBranchState.summaries, job: activeBranchState.summaryJob, cancelInFlight: activeBranchState.cancelInFlight,
        summaryRead: branchCapability?.summaryRead === true,
        onOpen: (restartTurnId?: string) => {
          const session = activeRef.current;
          if (!session) return;
          // “从这里重新开始”：回到这条输入所在回合之前（前一回合之后，首回合则为会话开头）。
          const order = [...new Set(messages.flatMap(message => message.turnId ? [message.turnId] : []))];
          const index = restartTurnId ? order.indexOf(restartTurnId) : -1;
          setBranchInitialTarget(index < 0 ? null : index === 0 ? { turnId: null, label: "会话开头（重新输入第 1 条消息）", abandons: true }
            : { turnId: order[index - 1]!, label: `第 ${formatCount(index)} 回合之后（重新输入第 ${formatCount(index + 1)} 条消息）`, abandons: true });
          // 目标在打开时固定：通知切换背景会话不能把确认落到另一条会话。
          setBranchTarget({ threadId: session.id, title: session.title, provider: session.provider, archived: session.archived === true });
          setIsBranchesOpen(true);
        },
        onCancelSummary: activeBranchControl.cancelSummary, onDismissSummary: activeBranchControl.dismissSummaryJob } : undefined}
      onInterrupt={handleInterrupt} onApprovalDecision={handleApproval} onContextEditChanged={recordContextEdit} onStartSessionWithPrompt={handleStartSessionWithPrompt} models={modelOptions} activeModelProvider={activeModelProvider} activeModelId={activeModelId} configuredModelLabel={configuredModelLabel} modelCallsDisabled={modelCallsDisabled} onSelectModel={handleSelectModel}
      skillsReadable={capabilities?.skillsRead === true} skillsCreatable={capabilities?.skillsCreate === true} skillsWritable={capabilities?.skillsWrite === true} skillsDeletable={capabilities?.skillsDelete === true} threadSearchable={capabilities?.threadSearch === true} threadSearchArchived={capabilities?.threadSearchArchived === true} workspaceInstructionsEditable={capabilities?.workspaceInstructionsEdit === true} onOpenCockpit={() => setIsCockpitOpen(true)} onOpenSideChat={() => setIsSideChatOpen(previous => !previous)} onOpenRewind={openRewind} onOpenContext={contextThreadId ? openContext : undefined}
      onOpenUsage={usageSupported && contextThreadId && !preview ? openUsage : undefined}
      onOpenExport={exportSupported && contextThreadId && !preview ? () => setExportTarget({ threadId: contextThreadId, title: activeSession?.title ?? "" }) : undefined}
      onOpenShortcuts={() => setIsShortcutsOpen(true)} onReviewDiff={() => { setDiffThreadId(activeSession?.id ?? null); setIsDiffModalOpen(true); }} onRevertDiff={() => setIsRevertModalOpen(true)} />
    {error && <div className="app-toast app-toast-surface" role="alert"><span>{error}</span>{errorLoginRequired && loginEntryRef.current && <button onClick={() => { loginEntryRef.current?.(); }}>重新登录</button>}{!harnessUp && window.boss && <button onClick={() => { void reconnectHarness().then(status => {
      // 重连结果以主进程返回的连接状态为准：仍未就绪时给出启动失败原因与本地自检结论，
      // 与连接状态通知使用同一套文案，不会互相覆盖成不同说法。
      showError(status.running ? "" : noticeFromStatus(connectionRef, status)
        || `重新连接失败：${status.error || "本地内核仍未运行"}。请检查启动配置后重启应用。`);
    }); }}>重新连接</button>}<button onClick={() => { const owner = errorOwner.current ?? activeRef.current?.id ?? null; if (owner) sessionErrors.current.delete(owner); showError(""); }} aria-label="关闭提示"><IconClose size={14} /></button></div>}
    <CockpitModal isOpen={isCockpitOpen} onClose={() => setIsCockpitOpen(false)} harnessUp={harnessUp} threadId={contextThreadId} threadTitle={activeSession?.title} />
    <ContextPanel isOpen={contextPanel.isOpen} onClose={() => { contextPanel.close(); setContextTarget(null); }} threadId={contextPanelThreadId} title={contextTarget?.title ?? activeSession?.title ?? ""} connected={harnessUp} busy={contextPanel.busy} state={contextPanel.state} onKeepRecentChange={contextPanel.changeKeepRecent} onRefresh={() => { void contextPanel.refresh(); }} onPlan={() => { void contextPanel.plan(); }} onStart={() => { void contextPanel.start(); }} onCancel={() => { void contextPanel.cancel(); }} autoCompaction={autoCompaction} workspaceEditor={capabilities?.workspaceInstructionsEdit === true} />
    <SideChatModal isOpen={isSideChatOpen} onClose={() => setIsSideChatOpen(false)}
      connected={harnessUp} preview={!window.boss} busy={startingSession}
      onAsk={async question => {
        // 复用既有会话创建与发送链路；不新增 RPC，也不在本地生成任何回复。
        const resolved = resolveQuickAskRoute(activeSession, defaultModel, modelOptions);
        if (!resolved.ok) { showError(resolved.reason); return { status: "failed" as const }; }
        return handleStartSessionWithPrompt(question, "", resolved.route.provider, resolved.route.model);
      }} />
    <RewindOverlay target={rewindTarget} onClose={() => setRewindTarget(null)} onConfirmRewind={messageCount => {
      const target = rewindTarget;
      if (!target) return;
      if (!target.fork) { updateThread(target.threadId, previous => previous.slice(0, messageCount)); return; }
      const turnId = [...target.messages.slice(0, messageCount)].reverse().find(message => message.turnId)?.turnId;
      if (!turnId) { showError("所选消息没有完整回合信息，请刷新原会话后再试。"); return; }
      void forkThread(target.threadId, turnId).then(session => {
        insertSession(session); handleSelectSession(session);
      }).catch(cause => {
        const failure = forkFailureNotice(cause);
        showError(failure.notice);
        if (!failure.rejected) {
          // 分叉可能已经创建；重读列表，避免用户重复创建同一分支。
          threadListVersion.current += 1;
          void refreshRef.current?.();
        }
      });
    }} />
    <UnifiedDiffModal messages={messages} preview={preview} isOpen={diffVisible} onClose={() => { setIsDiffModalOpen(false); setDiffThreadId(null); }} onRevertChanges={() => { setIsDiffModalOpen(false); setDiffThreadId(null); setIsRevertModalOpen(true); }} />
    <RevertConfirmModal isOpen={isRevertModalOpen} onClose={() => setIsRevertModalOpen(false)} fileCount={[...messages].reverse().find(message => message.diffSummary)?.diffSummary?.fileCount ?? 0} onConfirm={() => {
      const id = activeRef.current?.id;
      if (id && preview) updateThread(id, previous => previous.map(message => ({ ...message, showDiffCard: false, diffSummary: undefined })));
      setIsRevertModalOpen(false);
    }} />
    <KeyboardShortcutsModal isOpen={isShortcutsOpen} onClose={() => setIsShortcutsOpen(false)} />
    {exportSupported && <ExportDialog target={exportTarget} onClose={() => setExportTarget(null)}
      branchViews={capabilities?.sessionBranchViews === true} connected={harnessUp} />}
    {usageSupported && usageTarget && <UsageDialog isOpen={threadUsage.isOpen} target={usageTarget}
      onClose={() => { setUsageTarget(null); threadUsage.close(); }} state={threadUsage.state} messages={usageMessages}
      branchViews={usageBranchViews} connected={harnessUp} onRefresh={() => { void threadUsage.refresh(); }} onViewChange={threadUsage.setView} />}
    {branchCapability && branchTarget && <BranchDialog isOpen={isBranchesOpen && branchDialogVisible}
      onClose={() => { setIsBranchesOpen(false); setBranchTarget(null); }} state={branchState} support={branchCapability} owner={branchTarget}
      messages={branchMessages} block={branchDialogBlock} summaryUnavailable={branchDialogSummaryUnavailable} initialTarget={branchInitialTarget}
      onSwitch={sessionBranches.switchTo} onRefresh={() => { if (branchTargetId) void sessionBranches.refreshFor(branchTargetId); }} />}
  </>;
}
