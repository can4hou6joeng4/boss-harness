import React, { useState, useRef, useEffect, useLayoutEffect, useCallback, useMemo } from "react";
import { formatCount } from "@boss-harness/shared";
import { IconCopy, IconThumbsUp, IconThumbsDown, IconRewind, IconSparkles, IconCheck, IconQuote, IconEdit, IconChevronDown, IconTerminal, IconHelp, IconClose, IconPanel, IconShield, IconBranch, IconSearch } from "../components/Icons";
import { DiffCard } from "./DiffCard";
import { Composer } from "./Composer";
import { RichMarkdown } from "../components/RichMarkdown";
import { ToolResultDetails } from "../components/ToolResultDetails";
import { ToolTiming } from "../components/ToolTiming";
import { QueuePanel } from "./QueuePanel";
import { ApprovalDeadline } from "../components/ApprovalDeadline";
import { ModelRetryNotice } from "../components/ModelRetryNotice";
import { BranchSummaryJobNotice, BranchSummaryMarker } from "../components/BranchSummaryNotice";
import type { ModelRetryStatus } from "../data/modelRetry";
import type { ModelDescriptor, QueueItem, TurnContinuationReadResponse } from "@boss-harness/protocol";
import type { ContextBranchSummary, ContextCompactJob, SkillDescriptor, SkillProblem } from "@boss-harness/protocol";
import { type MessageItem, type ConversationMode } from "../data/mockData";
import type { SkillCatalogState, ApprovalDelivery, ApprovalOutcome } from "../data/harnessBridge";
import { archivedNoticeCopy, archivedRestoreAnnouncement } from "../data/archivedNotice";
import { approvalBlockReason } from "../data/approvalFailure";
import { useApprovalSubmission } from "../data/approvalSubmission";
import { approvalDecisionText } from "../data/approvalCopy";
import { approvalFocusTarget } from "../data/approvalFocusTarget";
import { shouldFocusApprovalCard } from "../data/approvalNotificationFocus";
import { shouldFocusContinuationTarget } from "../data/continuationFocus";
import { shouldFocusRetryDismissTarget } from "../data/retryDismissFocus";
import { shouldFocusBranchSummaryTarget } from "../data/branchSummaryFocus";
import { shouldFocusFocusMissDismissTarget } from "../data/focusMissDismissFocus";
import { recallablePrompts } from "../data/composerHistory";
import type { SessionReasoningControl } from "../data/useSessionReasoning";
import type { QueueRefreshResult } from "../data/queueRefresh";
import type { QueueActionOutcome, QueueRetryOutcome } from "../data/queueAction";
import { appendQuote, createComposerDraft, withDraftText, type ComposerDraft, type UpdateComposerDraft, type ComposerSend, type ComposerQueue, type CheckQueueSubmission } from "../data/composerDraft";
import { isCommandChord } from "../data/shortcuts";
import { currentScrollBehavior } from "../data/scrollMotion";
import { useClipboardCopy } from "../data/clipboardCopy";
import { toolOutcomeBadge } from "../data/toolOutcome";
import { toolQueriedAtLabel } from "../data/toolSource";
import { findFoldedMatches, findMessageMatches } from "../data/messageSearch";
import { findStatusText } from "../data/findStatus";
import { clampFindCursor, findCursorPosition, findStepTotal, stepFindCursor, type FindCursor } from "../data/findStep";
import { findSeedFromSelection, isEditableTarget } from "../data/findSeed";
import { findCloseFocusPlan } from "../data/findCloseFocus";
import { mergeLocalMessageState } from "../data/messageMerge";
import { retryBlockReason, retryRequestForMessage } from "../data/messageRetry";
import { turnSkillIdsFor } from "../data/turnSkills";
import { messageCopyText } from "../data/messageCopy";
import { FIND_HIGHLIGHT_LIMIT, collectKernelTextRanges, collectTextRanges } from "../data/findHighlight";
import { compactTitle, stripProjectPrefix } from "../data/sessionTitle";
import { feedbackEntryKey, feedbackForThread, readStoredMessageFeedback, saveStoredMessageFeedback, withMessageFeedback, type MessageFeedbackChoice, type MessageFeedbackStore } from "../data/messageFeedback";

/** 会话内分支入口与摘要标注；内核未声明分支能力时不传，界面完全不显示。 */
export interface SessionBranchesView {
  summaries: ContextBranchSummary[]; job?: ContextCompactJob; cancelInFlight: boolean;
  /** 内核声明 sessionBranchSummaryRead 时为真：摘要标注可展开读取正文。 */
  summaryRead?: boolean;
  /** 不带参数打开分支列表；带 turnId 时预选“回到这条输入之前重新开始”。 */
  onOpen: (restartTurnId?: string) => void; onCancelSummary: () => void; onDismissSummary: () => void;
}
export interface ConversationAreaProps {
  messages: MessageItem[]; currentMode: ConversationMode; onModeChange: (mode: ConversationMode) => void;
  onSendMessage: ComposerSend;
  onQueueMessage?: ComposerQueue; onCheckQueueSubmission?: CheckQueueSubmission; queueItems?: QueueItem[]; queueTotalItems?: number; queueActiveItems?: number; queueTruncated?: boolean; onRemoveQueueItem?: (id: string) => Promise<QueueActionOutcome>; onRetryQueueItem?: (item: QueueItem) => Promise<QueueRetryOutcome>; onReadQueueItem?: (item: QueueItem) => Promise<QueueItem>; onUpdateQueueItem?: (item: QueueItem, input: string) => Promise<QueueItem>; onSteerQueueItem?: (item: QueueItem) => Promise<QueueActionOutcome>; steerAvailable?: boolean; onRefreshQueue?: () => Promise<QueueRefreshResult>;
  draft?: ComposerDraft; onDraftChange?: UpdateComposerDraft; simulateLocal?: boolean; harnessUp?: boolean; running?: boolean; taskBlocked?: boolean;
  models?: ModelDescriptor[]; activeModelProvider?: string; activeModelId?: string;
  onSelectModel?: (provider: string, id: string) => void | boolean | string | Promise<void | boolean | string>; onOpenSettings?: () => void; onInterrupt?: () => void; stopping?: boolean;
  skills?: SkillDescriptor[]; skillCatalogState?: SkillCatalogState; skillCatalogError?: string; onRefreshSkills?: () => void; skillProblems?: SkillProblem[];
  /** 可加载技能超过展示上限；旧内核视为完整。 */
  skillSkillsTruncated?: boolean;
  /** turnId → 该回合实际注入的技能 id；用于在用户消息下方回显本回合用到的技能。 */
  turnSkillIds?: Record<string, string[]>;
  /** 点击回合技能标签时打开「技能与工具」并选中该技能；缺省时标签只读。 */
  onInspectSkill?: (skillId: string) => void;
  /** 从跨会话搜索打开时定位的消息 id；滚动后由 onFocusMessage 清除。 */
  focusMessageId?: string | null;
  /** 工具命中：定位后展开目标消息的工具块，让参数、来源编号与结果摘要直接可见。 */
  focusRevealTool?: boolean;
  /** 目标消息已确认在被放弃的分支上（搜索命中带 onBranch: false）：定位失败时据此说明原因。 */
  focusOffBranch?: boolean;
  /** 审批通知定位：滚动到目标消息后把键盘焦点放到其中的审批卡，便于直接继续处理。 */
  focusApproval?: boolean;
  onFocusMessage?: () => void;
  /** 跨会话搜索落地时目标消息内的关键词高亮；查询为空或缺失时不显示。 */
  searchHighlight?: { itemId: string; query: string } | null;
  /** 离开会话、再次搜索或用户点击后清除搜索高亮。 */
  onDismissSearchHighlight?: () => void;
  threadId?: string;
  configuredModelLabel?: string; modelCallsDisabled?: boolean; readOnly?: boolean; /** 内核已归档：只读查看历史，恢复后才能继续对话。 */ archived?: boolean;
  /** 侧栏当前是否显示「已归档」分组；关闭时输入区提示不能把用户指向不存在的分组。 */
  archivedSidebarVisible: boolean;
  /** 当前归档会话是否在侧栏被隐藏；隐藏时提示不能只指向分组里的条目。 */
  archivedSessionHidden: boolean;
  /** 从归档会话输入区打开侧栏「已归档」分组；只改本地偏好，不执行恢复操作。 */
  onShowArchived: () => void;
  /** 从归档会话输入区开启侧栏隐藏条目显示；只改本地偏好，不执行恢复操作。 */
  onShowHidden: () => void;
  /** 就地恢复当前归档会话；成功后会话退出归档，提示随状态消失。 */
  onRestoreArchived?: () => Promise<boolean>;
  continuationCheck?: { threadId: string; sourceTurnId: string; loading: boolean; submitting?: boolean;
    uncertain?: boolean; response?: TurnContinuationReadResponse; error?: string } | null;
  onContinueInterruptedTurn?: () => void;
  modelRetry?: ModelRetryStatus; onDismissModelRetry?: () => void;
  sessionBranches?: SessionBranchesView;
  sessionReasoning?: SessionReasoningControl;
  loginGuide?: React.ReactNode; onLogin?: () => void;
  onApprovalDecision?: (approvalId: string, approved: boolean, toolName: string, remember: boolean, messageId?: string, threadId?: string) => void | ApprovalDelivery | ApprovalOutcome | Promise<void | ApprovalDelivery | ApprovalOutcome>;
  onReviewDiff?: () => void; onRevertDiff?: () => void; onOpenRewind?: () => void; onOpenCockpit?: () => void;
  /** 编辑弹窗由工作台外层持有，不随背景会话切换卸载。 */
  onOpenContextEdit?: (itemId: string) => void;
  /** 应用生命周期内按会话保留对话区滚动位置；切换会话重建后只恢复一次。 */
  scrollMemory?: { current: Map<string, number> };
  /** 当前会话历史仍在读取：显示加载提示，不展示成空会话。 */
  loadingHistory?: boolean;
  /** 工具块与思考块的展开状态按会话保留在应用生命周期内；切换会话重建后恢复。 */
  expansionMemory?: { current: Map<string, Set<string>> };
  /** 用户阅读期间新到达的消息数按会话保留在应用生命周期内；切回恢复，回到底部清除。 */
  unseenMemory?: { current: Map<string, number> };
  /** 聊天内查找的关键词、命中位置与详情开关按会话保留；切回后再次按 ⌘F 继续上次查找。 */
  findMemory?: { current: Map<string, FindMemoryState> };
}
export interface FindMemoryState { query: string; cursor: FindCursor; details: boolean }
/** 把命中区间滚到消息区中间；区间不可见（折叠块尚未展开等）时返回 false，由调用方退回消息级定位。 */
function scrollRangeIntoCenter(range: Range): boolean {
  const rect = range.getBoundingClientRect();
  const container = range.startContainer.parentElement?.closest<HTMLElement>(".messages-container");
  if (!container || (!rect.width && !rect.height)) return false;
  const box = container.getBoundingClientRect();
  container.scrollTo({ top: container.scrollTop + (rect.top - box.top) - box.height / 2, behavior: currentScrollBehavior() });
  return true;
}
export const ConversationArea: React.FC<ConversationAreaProps> = ({
  messages: initialMessages, readOnly = false, archived = false, currentMode, onModeChange, onSendMessage, onQueueMessage, onCheckQueueSubmission, queueItems = [], queueTotalItems, queueActiveItems, queueTruncated, onRemoveQueueItem, onRetryQueueItem, onReadQueueItem, onUpdateQueueItem, onSteerQueueItem, steerAvailable = false, onRefreshQueue, simulateLocal = true, harnessUp = false,
  running = false, taskBlocked = false, draft, onDraftChange, models, activeModelProvider, activeModelId, configuredModelLabel, modelCallsDisabled, onSelectModel, onOpenSettings, sessionReasoning,
  onInterrupt, stopping, onApprovalDecision, onReviewDiff, onRevertDiff, onOpenRewind, onOpenContextEdit, loginGuide, onLogin,
  skills = [], skillCatalogState = "unavailable", skillCatalogError, onRefreshSkills, skillProblems = [],
  skillSkillsTruncated = false,
  turnSkillIds = {}, onInspectSkill,
  focusMessageId, focusRevealTool = false, focusOffBranch = false, focusApproval = false, onFocusMessage,
  searchHighlight, onDismissSearchHighlight,
  threadId, archivedSidebarVisible, archivedSessionHidden, onShowArchived, onShowHidden, onRestoreArchived, continuationCheck, onContinueInterruptedTurn, modelRetry, onDismissModelRetry, sessionBranches,
  scrollMemory, loadingHistory = false, expansionMemory, unseenMemory, findMemory,
}) => {
  const [messages, setMessages] = useState<MessageItem[]>(initialMessages);
  // 工具块与思考块的展开状态跨会话重建保留；key 由消息与块类型组成。
  const rememberBlock = (itemId: string, kind: string, open: boolean) => {
    if (!threadId || !expansionMemory) return;
    const key = `${itemId}:${kind}`;
    const next = new Set(expansionMemory.current.get(threadId) ?? []);
    if (open) next.add(key); else next.delete(key);
    if (next.size) expansionMemory.current.set(threadId, next);
    else expansionMemory.current.delete(threadId);
  };
  const clipboard = useClipboardCopy();
  const [localDraft, setLocalDraft] = useState(createComposerDraft);
  const [restoreBusy, setRestoreBusy] = useState(false);
  /** 恢复成功的读屏播报；空串表示当前无播报。 */
  const [restoreAnnouncement, setRestoreAnnouncement] = useState("");
  const composerDraft = draft ?? localDraft;
  const updateDraft = onDraftChange ?? setLocalDraft;
  const inputText = composerDraft.text;
  const [pendingMessageEdit, setPendingMessageEdit] = useState<{
    content: string; draftId: string; textVersion: number; threadId: string | undefined;
  } | null>(null);
  const currentMessageEdit = pendingMessageEdit?.draftId === composerDraft.id
    && pendingMessageEdit.textVersion === composerDraft.textVersion && pendingMessageEdit.threadId === threadId
    ? pendingMessageEdit : null;
  const setInputText = (text: string) => {
    setPendingMessageEdit(null);
    updateDraft(previous => withDraftText(previous, text));
  };
  // 正文被键入、历史调取或引用等入口改动后，旧的替换确认不能继续生效。
  useEffect(() => { setPendingMessageEdit(null); }, [threadId, composerDraft.id, composerDraft.textVersion]);
  // 上下键调取的用户输入；会话切换时组件重新挂载，历史随当前会话重置。
  const recallHistory = useMemo(() => recallablePrompts(messages), [messages]);
  const currentContinuationCheck = continuationCheck?.threadId === threadId ? continuationCheck : null;
  const currentModelRetry = !simulateLocal && modelRetry?.threadId === threadId ? modelRetry : undefined;
  const [approvalDrafts, setApprovalDrafts] = useState<Record<string, string>>({});
  const [approvalEditing, setApprovalEditing] = useState<Record<string, boolean>>({});
  const [questionPicks, setQuestionPicks] = useState<Record<string, string[]>>({});
  const [planEditing, setPlanEditing] = useState<Record<string, boolean>>({});
  const [planDrafts, setPlanDrafts] = useState<Record<string, string>>({});
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  // 用户不在底部时新到达的消息：回到底部按钮据此提示下方还有未查看的内容。
  // 数量按会话保留，切到别的会话再切回时与滚动位置、展开状态一样恢复。
  const [unseenBelow, setUnseenBelow] = useState(() => (threadId && unseenMemory ? unseenMemory.current.get(threadId) ?? 0 : 0));
  const unseenBelowRef = useRef(unseenBelow);
  const unseenBelowLabel = unseenBelow > 99 ? "99+" : String(unseenBelow);
  const recordUnseenBelow = (next: number) => {
    unseenBelowRef.current = next;
    setUnseenBelow(next);
    if (!threadId || !unseenMemory) return;
    if (next > 0) unseenMemory.current.set(threadId, next);
    else unseenMemory.current.delete(threadId);
  };
  // 反馈按会话保存在本机偏好：切换会话或重启后仍能区分标记过的回复。
  const feedbackThreadId = threadId ?? "preview";
  const [feedback, setFeedback] = useState<MessageFeedbackStore>(() => feedbackForThread(readStoredMessageFeedback(), feedbackThreadId));
  // 快速连点时下一次点击可能早于重新渲染，用 ref 读取最新标记，避免把「取消」算成「再次标记」。
  const feedbackRef = useRef(feedback);
  const [feedbackNote, setFeedbackNote] = useState<{ messageId: string; text: string } | null>(null);
  const feedbackNoteTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // 审批提交锁、失败原因与「记住选择」由会话级缓存持有，通知切换不会随对话区卸载。
  const approvalSubmission = useApprovalSubmission(threadId);
  // 审批提交结束后点击过的按钮会被禁用或移除；记录消息 id 与是否已批准，由 effect 结算。
  // 已批准时本卡按钮会进入「已提交」并等待结论移除，必须先排除，避免随后失效又把焦点丢回根部。
  const [focusAfterApproval, setFocusAfterApproval] = useState<{ id: string; keepSelf: boolean } | null>(null);
  const [findOpen, setFindOpen] = useState(false);
  // 查找栏关闭后关键词与位置按会话保留：切回后再次按 ⌘F 能接着上次的结果，不用重输。
  const rememberedFind = threadId && findMemory ? findMemory.current.get(threadId) : undefined;
  const [findQuery, setFindQuery] = useState(rememberedFind?.query ?? "");
  const [findCursor, setFindCursor] = useState<FindCursor>(rememberedFind?.cursor ?? { message: 0, offset: 0 });
  const [findCounts, setFindCounts] = useState<number[]>([]);
  const [findCapped, setFindCapped] = useState(false);
  const [findDetails, setFindDetails] = useState(rememberedFind?.details ?? false);
  // 查找栏打开期间持续记录关键词、命中位置与详情开关；清空关键词或显式关闭即结束本次查找。
  useEffect(() => {
    if (!threadId || !findMemory || !findOpen) return;
    if (findQuery.trim()) findMemory.current.set(threadId, { query: findQuery, cursor: findCursor, details: findDetails });
    else findMemory.current.delete(threadId);
  }, [findOpen, findQuery, findCursor, findDetails, threadId, findMemory]);
  // 每按一次 ⌘F 递增：查找栏已经打开时 setFindOpen(true) 不产生新渲染，靠这个计数重新触发聚焦。
  const [findFocusRequest, setFindFocusRequest] = useState(0);
  const [focusFlash, setFocusFlash] = useState<string | null>(null);
  // 定位目标不在当前载入的消息里：说明原因，而不是静默放弃。
  const [focusMiss, setFocusMiss] = useState(false);
  const findMatches = useMemo(
    () => findMessageMatches(messages, findQuery, { includeDetails: findDetails }),
    [messages, findQuery, findDetails],
  );
  // 命中处数来自高亮区间统计；还没算出来或长度对不上时按每条消息一处兜底，位置显示不会跳。
  const findSteps = findCounts.length === findMatches.length ? findCounts : findMatches.map(() => 1);
  const cursor = clampFindCursor(findCursor, findSteps);
  const findPosition = findCursorPosition(cursor, findSteps);
  const findStepCount = findStepTotal(findSteps);
  const currentFindId = findOpen && findMatches.length ? findMatches[cursor.message] : null;
  const findMatchSet = new Set(findMatches);
  // 正文一无所获时才复算「含详情」的命中数，用来说明下一步该勾哪个开关；正文有命中就不跑第二遍。
  const findDetailHits = useMemo(
    () => (!findOpen || findDetails || !findQuery.trim() || findMatches.length)
      ? undefined
      : findMessageMatches(messages, findQuery, { includeDetails: true }).length,
    [findOpen, findDetails, findQuery, findMatches.length, messages],
  );
  const foldedFindMap = useMemo(() => new Map(
    (findOpen && findDetails ? findFoldedMatches(messages, findQuery) : []).map(match => [match.id, match] as const),
  ), [findOpen, findDetails, messages, findQuery]);
  const resetFindCursor = () => setFindCursor({ message: 0, offset: 0 });
  const stepFind = (delta: 1 | -1) => {
    if (!findMatches.length) return;
    setFindCursor(stepFindCursor(cursor, findSteps, delta));
  };
  const closeFind = () => {
    setFindOpen(false); setFindQuery(""); resetFindCursor();
    if (threadId && findMemory) findMemory.current.delete(threadId);
  };
  // 当前命中位于折叠块时展开它，否则隐藏文本的命中高亮不可见；只收起本次自动展开的块，不动用户手动展开的块。
  useEffect(() => {
    if (!findOpen || !findDetails || !currentFindId) return;
    const root = document.getElementById("message-" + currentFindId);
    const folded = foldedFindMap.get(currentFindId);
    if (!root || !folded) return;
    const opened: HTMLDetailsElement[] = [];
    const reveal = (selector: string, needed: boolean) => {
      if (!needed) return;
      const element = root.querySelector<HTMLDetailsElement>(selector);
      if (element && !element.open) { element.open = true; opened.push(element); }
    };
    reveal("details.thinking-block", folded.thinking);
    reveal("details.tool-block", folded.tool);
    reveal("details.tool-source-output", folded.output);
    return () => {
      for (const element of opened) if (element.isConnected) element.open = false;
    };
  }, [findOpen, findDetails, currentFindId, foldedFindMap]);
  // 高亮与跳转共用同一批区间：逐处跳转要知道当前消息内第几处，不能只按消息分组。
  // 只在关键词、目标消息或处位置真正变化时滚动；流式追加消息不会把视图拽走。
  const findScrollKey = useRef("");
  useEffect(() => {
    type HighlightRegistry = { set(name: string, highlight: unknown): void; delete(name: string): boolean };
    const registry = typeof CSS !== "undefined"
      ? (CSS as unknown as { highlights?: HighlightRegistry }).highlights : undefined;
    const HighlightCtor = (globalThis as unknown as { Highlight?: new (...ranges: Range[]) => unknown }).Highlight;
    registry?.delete("find-match");
    registry?.delete("find-current");
    if (!findOpen || !findQuery.trim()) {
      findScrollKey.current = "";
      setFindCounts(previous => previous.length ? [] : previous);
      setFindCapped(previous => previous ? false : previous);
      return;
    }
    const all: Range[] = [];
    const counts: number[] = [];
    let currentRange: Range | null = null;
    // 多取一处判断「后面还有没有」：恰好用满上限且没有更多命中时不能误报截断。
    let capped = false;
    for (const id of findMatches) {
      const root = document.getElementById("message-" + id);
      const room = FIND_HIGHLIGHT_LIMIT - all.length;
      // 超出高亮上限或界面没有渲染出对应文本时，这条消息仍算一处，退化为消息级定位。
      if (!root || room <= 0) {
        capped ||= Boolean(root);
        counts.push(0);
        if (id === currentFindId) currentRange = null;
        continue;
      }
      // 未勾选详情时折叠块内的文字不参与匹配，计数与高亮也必须一致，否则当前命中会落在看不见的文字上。
      const ranges = collectTextRanges(root, findQuery, room + 1, findDetails);
      if (ranges.length > room) { capped = true; ranges.length = room; }
      all.push(...ranges);
      counts.push(ranges.length);
      if (id === currentFindId) currentRange = ranges[cursor.offset] ?? null;
    }
    setFindCapped(previous => previous === capped ? previous : capped);
    setFindCounts(previous => previous.length === counts.length && previous.every((count, index) => count === counts[index]) ? previous : counts);
    if (registry && HighlightCtor) {
      if (all.length) registry.set("find-match", new HighlightCtor(...all));
      if (currentRange) registry.set("find-current", new HighlightCtor(currentRange));
    }
    const key = `${findQuery}\u0000${currentFindId ?? ""}\u0000${cursor.offset}`;
    if (currentFindId && key !== findScrollKey.current) {
      findScrollKey.current = key;
      if (!currentRange || !scrollRangeIntoCenter(currentRange)) {
        document.getElementById("message-" + currentFindId)?.scrollIntoView({ block: "center", behavior: currentScrollBehavior() });
      }
    }
    return () => {
      registry?.delete("find-match");
      registry?.delete("find-current");
    };
  }, [findOpen, findQuery, findMatches, currentFindId, cursor.offset]);
  useEffect(() => {
    if (!focusMessageId) return;
    const target = document.getElementById("message-" + focusMessageId);
    if (!target) {
      // 消息可能还在载入：历史未读尽时继续等待（依赖里的 loadingHistory 会在读完后重试）；
      // 列表已就绪仍找不到则说明原因，不静默放弃，也不清除定位意图（后续载入仍可能命中）。
      if (messages.length && !loadingHistory) setFocusMiss(true);
      return;
    }
    setFocusMiss(false);
    // 工具命中的文字位于默认收起的工具块内；先展开再滚动，避免展开后位置偏移。
    // 只改本次目标块，已展开的块与用户手动展开的块保持原状。
    if (focusRevealTool) {
      const toolBlock = target.querySelector<HTMLDetailsElement>("details.tool-block");
      if (toolBlock) toolBlock.open = true;
    }
    target.scrollIntoView({ block: "center", behavior: currentScrollBehavior() });
    setFocusFlash(focusMessageId);
    // 通知面板与系统通知打开的是待审批；把焦点放到审批卡，键盘用户不必重新穿过侧栏与消息区。
    // 已经进入输入框说明用户在定位完成前开始处理别处，不抢占。
    if (focusApproval) {
      const card = target.querySelector<HTMLElement>(".approval-card");
      const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      if (shouldFocusApprovalCard(card !== null, active) && card) card.focus({ preventScroll: true });
    }
    onFocusMessage?.();
  }, [focusMessageId, focusRevealTool, focusOffBranch, focusApproval, messages, loadingHistory, onFocusMessage]);
  useEffect(() => {
    if (!focusFlash) return;
    const timer = window.setTimeout(() => setFocusFlash(null), 1800);
    return () => window.clearTimeout(timer);
  }, [focusFlash]);
  const dismissSearchHighlight = useRef(onDismissSearchHighlight);
  dismissSearchHighlight.current = onDismissSearchHighlight;
  // 跨会话搜索落地后，在目标消息内标出关键词；归一化与内核搜索一致，工具块展开后同样生效。
  useEffect(() => {
    type HighlightRegistry = { set(name: string, highlight: unknown): void; delete(name: string): boolean };
    const registry = typeof CSS !== "undefined"
      ? (CSS as unknown as { highlights?: HighlightRegistry }).highlights : undefined;
    const HighlightCtor = (globalThis as unknown as { Highlight?: new (...ranges: Range[]) => unknown }).Highlight;
    registry?.delete("search-hit");
    if (!searchHighlight || !registry || !HighlightCtor) return;
    const root = document.getElementById("message-" + searchHighlight.itemId);
    if (!root) return;
    const ranges = collectKernelTextRanges(root, searchHighlight.query);
    if (ranges.length) registry.set("search-hit", new HighlightCtor(...ranges));
    return () => {
      registry.delete("search-hit");
    };
  }, [searchHighlight, messages]);
  // 高亮只用于落地提示：用户点击或打开查找栏后清除，不长期驻留。
  useEffect(() => {
    if (!searchHighlight) return;
    const dismiss = () => dismissSearchHighlight.current?.();
    window.addEventListener("pointerdown", dismiss, { once: true });
    return () => window.removeEventListener("pointerdown", dismiss);
  }, [searchHighlight]);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      // 查找栏打开时在任何位置按 Esc 都关闭它，与关闭按钮的提示一致；这次 Esc 被消费，
      // 由于 preventDefault 让 App 的双击 Esc 分支回退不再计数。
      if (event.key === "Escape" && findOpen) { event.preventDefault(); closeFind(); return; }
      if (!isCommandChord(event, "f")) return;
      event.preventDefault();
      // 记录打开前的焦点元素：关闭时查找输入框随查找栏卸载，据此把键盘焦点交还。
      if (!findOpen) {
        const active = document.activeElement;
        findReturnFocus.current = active instanceof HTMLElement && active !== document.body ? active : null;
      }
      // 和浏览器一致：有可用的选中文本就把它当关键词，省去重敲一遍；不适合沿用时保留原关键词。
      const seed = findSeedFromSelection(window.getSelection()?.toString(), { editable: isEditableTarget(document.activeElement) });
      if (seed !== null) { setFindQuery(seed); resetFindCursor(); }
      setFindOpen(true);
      // 已经打开时 setFindOpen 不变化，单独触发一次聚焦，让重复按下的 ⌘F 也能落回查找框。
      setFindFocusRequest(value => value + 1);
      dismissSearchHighlight.current?.();
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  });
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  /** 续接回执：提交期间按钮禁用，结束后把焦点交回按钮或输入框。 */
  const continuationFocus = useRef<"wait" | "loading" | null>(null);
  const continuationButton = useRef<HTMLButtonElement>(null);
  /** 重试提示关闭回执：提示移除后把焦点交回输入框；按会话记录，切换会话不误接管。 */
  const retryDismissFocus = useRef<string | null>(null);
  /** 分支摘要提示取消 / 关闭回执：提示变化后把焦点交给下一个可用控件；按会话记录。 */
  const branchSummaryFocus = useRef<{ threadId: string; phase: "cancel" | "cancel-loading" | "dismiss" } | null>(null);
  const branchSummaryCancelButton = useRef<HTMLButtonElement>(null);
  const branchSummaryDismissButton = useRef<HTMLButtonElement>(null);
  /** 定位失败提示关闭回执：提示移除后把焦点交回输入框；按会话记录，切换会话不误接管。 */
  const focusMissDismissFocus = useRef<string | null>(null);
  /** 归档分组入口回执：按钮随分组开启消失后，把焦点交给仍然存在的归档提示。 */
  const archivedReveal = useRef(false);
  /** 隐藏条目入口回执：按钮随隐藏开关开启消失后，把焦点交回归档提示。 */
  const archivedHiddenReveal = useRef(false);
  /** 恢复回执：恢复成功后归档提示与按钮消失，把焦点交给重新可用的输入框。 */
  const restoreReveal = useRef(false);
  /** 失败回执：提交期间按钮禁用会让焦点落回页面根部，重新可用后交还按钮。 */
  const restoreReturnFocus = useRef(false);
  /** 成功后保持忙碌的兜底计时：归档状态迟到时不永久锁死按钮。 */
  const restoreSettleTimer = useRef<number | undefined>(undefined);
  const restoreButton = useRef<HTMLButtonElement>(null);
  const archivedNoticeRef = useRef<HTMLDivElement>(null);
  /** 事件处理器读取最新草稿：提交或附件读取可能在上一次渲染后才完成，不能依赖闭包里的旧快照。 */
  const draftRef = useRef(composerDraft); draftRef.current = composerDraft;
  const messageEditBusyNow = () => draftRef.current.pendingReads > 0 || draftRef.current.submitting;
  const messageEditBusy = composerDraft.pendingReads > 0 || composerDraft.submitting;
  const requestMessageEdit = (content: string) => {
    const latest = draftRef.current;
    const existing = latest.text.trim();
    // 忙碌时任何替换都先停下：提交结果未知时草稿是唯一还能重发的副本，附件读取也应按原草稿完成。
    if ((existing && existing !== content.trim()) || latest.pendingReads > 0 || latest.submitting) {
      setPendingMessageEdit({ content, draftId: latest.id, textVersion: latest.textVersion, threadId });
      return;
    }
    setInputText(content);
    textareaRef.current?.focus();
  };
  const resolveMessageEdit = (replace: boolean) => {
    const pending = currentMessageEdit;
    // 忙碌期间保留确认条与原稿；按钮虽已禁用，直接调用处理器也不能绕过。
    if (replace && messageEditBusyNow()) return;
    setPendingMessageEdit(null);
    if (replace && pending) {
      // 更新时再次核对版本与忙碌状态，防止两次渲染之间的新输入或转交中的草稿被旧确认覆盖。
      updateDraft(previous => previous.id === pending.draftId && previous.textVersion === pending.textVersion
        && previous.pendingReads === 0 && !previous.submitting
        ? withDraftText(previous, pending.content) : previous);
    }
    textareaRef.current?.focus();
  };
  const findInputRef = useRef<HTMLInputElement>(null);
  /** 关闭查找栏后的焦点回执：查找输入框随查找栏卸载，据此把焦点交还打开前的元素。 */
  const findReturnFocus = useRef<HTMLElement | null>(null);
  const findWasOpen = useRef(false);
  // 查找栏打开或再次按 ⌘F 时聚焦输入框并全选关键词：焦点被点到别处后也能直接继续查找。
  // 只跟随打开状态与请求计数，输入过程中的每次按键不会重新全选、打断打字。
  useEffect(() => {
    if (!findOpen) return;
    const input = findInputRef.current;
    if (!input) return;
    input.focus();
    input.select();
  }, [findOpen, findFocusRequest]);
  // 关闭查找栏时持有焦点的输入框被卸载，浏览器把焦点移交给页面根部；交还打开前的元素，
  // 元素已不存在时回退到会话输入框。只在焦点确实丢失时接管，用户已经点到别处时保持不动。
  useLayoutEffect(() => {
    if (findOpen) { findWasOpen.current = true; return; }
    if (!findWasOpen.current) return;
    findWasOpen.current = false;
    const captured = findReturnFocus.current;
    findReturnFocus.current = null;
    const active = document.activeElement;
    const plan = findCloseFocusPlan({
      returnTargetReady: captured !== null && captured.isConnected,
      activeLost: active === null || active === document.body || !active.isConnected,
    });
    if (plan === "keep") return;
    if (plan === "return" && captured) {
      captured.focus();
      if (document.activeElement === captured) return;
    }
    textareaRef.current?.focus();
  }, [findOpen]);
  const scrollerRef = useRef<HTMLDivElement>(null);
  // 会话切换会重建对话区：切回时恢复离开前的阅读位置，只恢复一次。
  const restoreTarget = useRef<number | null>(threadId && scrollMemory ? scrollMemory.current.get(threadId) ?? null : null);
  const wasAtBottom = useRef(restoreTarget.current === null);
  const scrollToBottom = () => messagesEndRef.current?.scrollIntoView({ behavior: currentScrollBehavior() });
  // 父级重发消息时合并本地操作标记，不能整体替换：审批提交、问题回答与计划编辑只在本地副本里。
  useEffect(() => { setMessages(previous => mergeLocalMessageState(initialMessages, previous)); }, [initialMessages]);
  useEffect(() => { if (wasAtBottom.current) messagesEndRef.current?.scrollIntoView({ behavior: "auto" }); }, [messages, running, modelRetry?.phase]);
  // 记录用户阅读期间新到达的行数：在底部时上面的跟随逻辑会直接带到最新内容，
  // 只有不在底部时才把新增行算作未查看，回到按钮上提示。
  const lastMessageCount = useRef(messages.length);
  useEffect(() => {
    const added = messages.length - lastMessageCount.current;
    lastMessageCount.current = messages.length;
    if (added > 0 && !wasAtBottom.current) recordUnseenBelow(unseenBelowRef.current + added);
  }, [messages]);
  // 内容铺开后再恢复位置；布局或异步消息尚未就绪时短暂重试，用户先滚动则放弃，不抢回控制权。
  useEffect(() => {
    if (restoreTarget.current === null) return;
    let frame = 0, attempts = 0;
    const attempt = () => {
      const target = restoreTarget.current;
      const scroller = scrollerRef.current;
      if (target === null || !scroller) return;
      if (scroller.scrollHeight - scroller.clientHeight < target - 1) {
        if (attempts++ < 60) frame = requestAnimationFrame(attempt);
        return;
      }
      restoreTarget.current = null;
      scroller.style.scrollBehavior = "auto";
      scroller.scrollTop = target;
      scroller.style.scrollBehavior = "";
    };
    attempt();
    return () => cancelAnimationFrame(frame);
  }, [messages, running]);
  // 按会话恢复工具块与思考块的展开状态；不控制 open 属性，避免覆盖搜索定位等程序化展开。
  useEffect(() => {
    const scroller = scrollerRef.current;
    const keys = threadId ? expansionMemory?.current.get(threadId) : undefined;
    if (!scroller || !keys?.size) return;
    for (const block of scroller.querySelectorAll<HTMLDetailsElement>("details.tool-block, details.thinking-block")) {
      const itemId = block.closest("[id^='message-']")?.id.slice("message-".length);
      if (!itemId) continue;
      const kind = block.classList.contains("tool-block") ? "tool" : "thinking";
      if (keys.has(`${itemId}:${kind}`) && !block.open) block.open = true;
    }
  }, [messages, threadId, expansionMemory]);
  const handleScroll = (event: React.UIEvent<HTMLDivElement>) => {
    const target = event.currentTarget;
    const atBottom = target.scrollHeight - target.scrollTop - target.clientHeight < 120;
    wasAtBottom.current = atBottom;
    setShowScrollBottom(!atBottom);
    // 回到底部即视为已查看，清除按钮上的新消息提示。
    if (atBottom) recordUnseenBelow(0);
    // 用户自己滚动后，迟到的一次恢复不再生效。
    restoreTarget.current = null;
    // 滚动事件持续记录阅读位置：切走时无需依赖卸载时机读取 DOM，底部或不足一屏不保留。
    if (threadId && scrollMemory) {
      if (atBottom || target.scrollHeight <= target.clientHeight + 120) scrollMemory.current.delete(threadId);
      else scrollMemory.current.set(threadId, target.scrollTop);
    }
  };
  // 运行中或另一个任务在跑时重试会被内核直接拒绝；按钮据此禁用并说明原因，
  // 而不是可点击后静默返回。
  const retryBlocked = retryBlockReason(running, taskBlocked);
  const retryTitle = retryBlocked === "running"
    ? "回合进行中，无法重试；请等待完成或先停止"
    : retryBlocked === "taskBlocked" ? "另一个任务正在运行，请等待完成" : "重试此轮对话";
  const handleRetry = (message: MessageItem) => {
    // 归档会话只能查看历史；内核 turn/start 会直接拒绝，界面先行阻断。
    if (archived || retryBlocked !== null) return;
    // 目录未就绪时无法确认技能仍可用，退回仅文本重试；过滤规则见 retryRequestForMessage。
    const request = retryRequestForMessage(messages, message.id, turnSkillIds,
      skillCatalogState === "ready" ? skills.map(skill => skill.id) : []);
    if (request) onSendMessage(request.text, request.skillIds.length ? request.skillIds : undefined);
  };
  useEffect(() => () => {
    if (feedbackNoteTimer.current !== undefined) clearTimeout(feedbackNoteTimer.current);
  }, []);
  /**
   * 切换消息反馈：再点同一按钮取消。先读最新存储再写，避免覆盖同一页面里的其他点击；
   * 写入失败（隐私模式、配额用尽）如实提示仅本次有效，不假装已保存。
   */
  const toggleFeedback = (messageId: string, choice: MessageFeedbackChoice) => {
    const nextChoice = feedbackRef.current[messageId] === choice ? undefined : choice;
    const next = { ...feedbackRef.current };
    if (nextChoice === undefined) delete next[messageId]; else next[messageId] = nextChoice;
    feedbackRef.current = next;
    setFeedback(next);
    const key = feedbackEntryKey(feedbackThreadId, messageId);
    const saved = key !== null && saveStoredMessageFeedback(withMessageFeedback(readStoredMessageFeedback(), key, nextChoice));
    if (feedbackNoteTimer.current !== undefined) clearTimeout(feedbackNoteTimer.current);
    setFeedbackNote({ messageId, text: nextChoice === undefined
      ? "已取消该反馈标记。"
      : saved ? "已记录反馈，仅保存在本机。" : "已标记本次反馈，但本机存储不可用，重启后会丢失。" });
    feedbackNoteTimer.current = setTimeout(() => { feedbackNoteTimer.current = undefined; setFeedbackNote(null); }, 2600);
  };
  const canEditContext = (item: MessageItem) => !simulateLocal && !running && Boolean(onOpenContextEdit && threadId && item.turnId)
    && (item.role === "user" ? typeof item.content === "string" : Boolean(item.paragraphs?.length));
  const handleApproval = async (msgId: string, decision: "approve" | "deny") => {
    const target = messages.find(message => message.id === msgId);
    const approval = target?.approval;
    // 以缓存里的最新锁判定，避免连续点击早于重新渲染时重复提交。
    const pending = approvalSubmission.getState().pendingMessageId;
    // 归档会话中的审批已被内核关闭（APPROVAL_CLOSED）；其余不可提交状态与按钮的
    // disabled 共用同一判定，避免按钮可点却在这里静默返回。
    if (!approval || approvalBlockReason(msgId, Boolean(approval.submitted), pending, archived,
      { approvalId: approval.approvalId, simulateLocal }) !== null) return;
    const remember = !approval.consequential && (approvalSubmission.remember[msgId] || false);
    if (approval.approvalId) {
      // 发起后由会话级缓存持有在途锁并结算迟到回执；通知切走也不影响结果归属。
      if (!onApprovalDecision || !threadId) return;
      const outcome = await onApprovalDecision(approval.approvalId, decision === "approve", approval.toolName, remember, msgId, threadId);
      const accepted = outcome === "accepted"
        || (typeof outcome === "object" && outcome !== null && outcome.delivery === "accepted");
      // 受理后本卡进入「已提交」、拒绝后按钮重新启用；两种结果都要把焦点从页面根部接回来。
      setFocusAfterApproval({ id: msgId, keepSelf: !accepted });
      return;
    }
    setMessages(previous => previous.map(message => message.id === msgId && message.approval
      ? { ...message, approval: { ...message.approval, decision, remember } } : message));
    setFocusAfterApproval({ id: msgId, keepSelf: false });
  };
  useLayoutEffect(() => {
    const decided = focusAfterApproval;
    if (!decided) return;
    setFocusAfterApproval(null);
    const active = document.activeElement;
    const inCard = active instanceof HTMLElement && active.closest(".approval-card") !== null;
    // 提交按钮被禁用、结论移除按钮或焦点已在页面根部时继续结算；用户已移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected && !inCard) return;
    const buttons = [...(scrollerRef.current?.querySelectorAll<HTMLButtonElement>("[data-approval-approve]") ?? [])]
      .filter(button => !button.disabled && button.getClientRects().length > 0)
      .filter(button => decided.keepSelf || button.dataset.approvalApprove !== decided.id);
    const available = [...new Set(buttons.map(button => button.dataset.approvalApprove ?? "").filter(Boolean))];
    const target = approvalFocusTarget(messages.map(message => message.id), decided.id, available);
    if (target) {
      buttons.find(button => button.dataset.approvalApprove === target)?.focus();
      return;
    }
    // 没有其它可处理审批：回到输入框，继续当前会话。
    textareaRef.current?.focus();
  }, [messages, focusAfterApproval]);
  useLayoutEffect(() => {
    const pending = continuationFocus.current;
    if (!pending) return;
    if (currentContinuationCheck?.submitting || currentContinuationCheck?.loading) { continuationFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    continuationFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body;
    const onTrigger = active === continuationButton.current || (active instanceof HTMLElement && active.dataset.continuationAction !== undefined);
    const button = continuationButton.current;
    if (button !== null && !button.disabled) {
      if (!shouldFocusContinuationTarget(true, idle, onTrigger)) return;
      button.focus();
      return;
    }
    // 面板消失、按钮不可用或检查点不可续接：回到输入框继续当前会话。
    const input = textareaRef.current;
    if (!shouldFocusContinuationTarget(input !== null, idle, onTrigger)) return;
    input?.focus();
  }, [currentContinuationCheck, running, taskBlocked]);
  useLayoutEffect(() => {
    const pending = retryDismissFocus.current;
    if (!pending) return;
    if (pending !== (threadId ?? "")) { retryDismissFocus.current = null; return; }
    if (currentModelRetry) return;
    retryDismissFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body || (active instanceof HTMLElement && !active.isConnected);
    const input = textareaRef.current;
    if (!shouldFocusRetryDismissTarget(input !== null, idle)) return;
    input?.focus();
  }, [currentModelRetry, threadId]);
  useLayoutEffect(() => {
    const pending = branchSummaryFocus.current;
    if (!pending) return;
    if (pending.threadId !== (threadId ?? "")) { branchSummaryFocus.current = null; return; }
    const job = sessionBranches?.job;
    const cancelInFlight = sessionBranches?.cancelInFlight === true;
    const active = document.activeElement;
    const idle = active === null || active === document.body || (active instanceof HTMLElement && !active.isConnected);
    const focusIdle = (target: HTMLElement | null) => {
      if (target === null) return;
      if (shouldFocusBranchSummaryTarget(true, idle)) target.focus();
    };
    if (pending.phase === "dismiss") {
      if (job) return;
      branchSummaryFocus.current = null;
      focusIdle(textareaRef.current);
      return;
    }
    if (job && job.status === "running" && cancelInFlight) {
      // 取消请求在途：先见忙碌态，等回执结算。
      branchSummaryFocus.current = { threadId: pending.threadId, phase: "cancel-loading" };
      return;
    }
    if (job && job.status === "running") {
      // 取消没有开始或回执失败：按钮恢复可用时交回；仍不可用或焦点已移到别处时不抢占。
      branchSummaryFocus.current = null;
      const button = branchSummaryCancelButton.current;
      if (button === null || button.disabled) return;
      focusIdle(button);
      return;
    }
    // 任务进入终态或随回执消失：关闭提示仍在时交给它，否则回到输入框。
    branchSummaryFocus.current = null;
    if (job) { focusIdle(branchSummaryDismissButton.current); return; }
    focusIdle(textareaRef.current);
  }, [sessionBranches?.job, sessionBranches?.cancelInFlight, threadId]);
  useLayoutEffect(() => {
    const pending = focusMissDismissFocus.current;
    if (!pending) return;
    if (pending !== (threadId ?? "")) { focusMissDismissFocus.current = null; return; }
    if (focusMiss) return;
    focusMissDismissFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body || (active instanceof HTMLElement && !active.isConnected);
    const input = textareaRef.current;
    if (!shouldFocusFocusMissDismissTarget(input !== null, idle)) return;
    input?.focus();
  }, [focusMiss, threadId]);
  useLayoutEffect(() => {
    if (!archivedReveal.current || !archivedSidebarVisible) return;
    archivedReveal.current = false;
    const active = document.activeElement;
    // 只接回失去落点的焦点：入口按钮随分组开启消失，用户已移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected) return;
    archivedNoticeRef.current?.focus();
  }, [archivedSidebarVisible]);
  useLayoutEffect(() => {
    if (!archivedHiddenReveal.current || archivedSessionHidden) return;
    archivedHiddenReveal.current = false;
    const active = document.activeElement;
    // 只接回失去落点的焦点：入口按钮随隐藏开关开启消失，用户已移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected) return;
    archivedNoticeRef.current?.focus();
  }, [archivedSessionHidden]);
  useLayoutEffect(() => {
    if (!restoreReveal.current || archived) return;
    restoreReveal.current = false;
    window.clearTimeout(restoreSettleTimer.current);
    // 兜底计时已被清除，忙碌态必须在这里解除；否则同会话再次归档时按钮永久停在「正在恢复…」。
    setRestoreBusy(false);
    const active = document.activeElement;
    // 只接回失去落点的焦点：恢复按钮随会话退出归档消失，用户已移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected) return;
    textareaRef.current?.focus();
  }, [archived]);
  useLayoutEffect(() => {
    if (restoreBusy || !restoreReturnFocus.current) return;
    restoreReturnFocus.current = false;
    const active = document.activeElement;
    // 提交期间按钮禁用会让焦点落回页面根部；失败后只接回失去落点的焦点。
    if (active !== null && active !== document.body && active.isConnected) return;
    restoreButton.current?.focus();
  }, [restoreBusy]);
  useEffect(() => () => window.clearTimeout(restoreSettleTimer.current), []);

  // 处理提问卡选项点击
  const handleQuestionToggle = (msgId: string, option: string, allowMultiple = false) => {
    setQuestionPicks((prev) => {
      const current = prev[msgId] || [];
      if (!allowMultiple) {
        return { ...prev, [msgId]: [option] };
      }
      return {
        ...prev,
        [msgId]: current.includes(option)
          ? current.filter((o) => o !== option)
          : [...current, option],
      };
    });
  };

  const handleQuestionSubmit = (msgId: string) => {
    const picked = questionPicks[msgId] || [];
    if (picked.length === 0) return;
    setMessages((prev) =>
      prev.map((m) => {
        if (m.id === msgId && m.question) {
          return {
            ...m,
            question: {
              ...m.question,
              selected: picked,
              answered: true,
            },
          };
        }
        return m;
      })
    );
    // 模拟回传给 Agent
    onSendMessage(`回答：${picked.join("、")}`);
  };

  // 被放弃分支摘要锚定在目标回合之后；目标为会话开头或不在当前列表时显示在最前。
  const lastIndexOfTurn = new Map<string, number>();
  messages.forEach((message, index) => { if (message.turnId) lastIndexOfTurn.set(message.turnId, index); });
  const summariesAfter = new Map<number, ContextBranchSummary[]>();
  const leadingSummaries: ContextBranchSummary[] = [];
  for (const summary of simulateLocal ? [] : sessionBranches?.summaries ?? []) {
    const index = summary.targetTurnId ? lastIndexOfTurn.get(summary.targetTurnId) : undefined;
    if (index === undefined) leadingSummaries.push(summary);
    else summariesAfter.set(index, [...(summariesAfter.get(index) ?? []), summary]);
  }
  const firstUserMsg = messages.find((m) => m.role === "user")?.content;
  const threadTitle = compactTitle(stripProjectPrefix(firstUserMsg ?? ""), 28, "招聘任务会话");
  const archivedCopy = archived ? archivedNoticeCopy(archivedSidebarVisible, archivedSessionHidden, onRestoreArchived !== undefined) : null;
  const restoreArchived = async () => {
    if (onRestoreArchived === undefined || restoreBusy) return;
    setRestoreAnnouncement(archivedRestoreAnnouncement(false));
    // 清掉上一次成功遗留的兜底计时，避免它在新的提交中途解除忙碌。
    window.clearTimeout(restoreSettleTimer.current);
    setRestoreBusy(true);
    restoreReveal.current = true;
    try {
      const restored = await onRestoreArchived();
      if (restored) {
        // 成功后保持忙碌直到归档状态回落，避免刷新前重复提交；状态迟到时 5 秒兜底解除。
        setRestoreAnnouncement(archivedRestoreAnnouncement(true));
        restoreSettleTimer.current = window.setTimeout(() => setRestoreBusy(false), 5000);
        return;
      }
      restoreReveal.current = false;
      restoreReturnFocus.current = true;
      setRestoreBusy(false);
    } catch {
      restoreReveal.current = false;
      restoreReturnFocus.current = true;
      setRestoreBusy(false);
    }
  };

  return (
    <div className="thread-workspace">
      {/* 极简顶栏（ThreadHeaderBar） */}
      <div className="thread-header-bar">
        <div className="thread-header-title" title={firstUserMsg || "会话详情"}>
          <span>{threadTitle}</span>
        </div>

        <div className="mode-segmented-control">
          <button
            className={`mode-segment-btn ${currentMode === "plan" ? "active" : ""}`}
            onClick={() => onModeChange("plan")}
            disabled={!simulateLocal}
            title={simulateLocal ? "Plan 模式：只读调研并生成计划" : "当前连接暂不支持 Plan 模式"}
          >
            Plan
          </button>
          <button
            className={`mode-segment-btn ${currentMode === "ask" ? "active" : ""}`}
            onClick={() => onModeChange("ask")}
            disabled={!simulateLocal}
            title={simulateLocal ? "Ask 模式：纯问答，不执行工具" : "当前连接暂不支持 Ask 模式"}
          >
            Ask
          </button>
          <button
            className={`mode-segment-btn ${currentMode === "agent" ? "active" : ""}`}
            onClick={() => onModeChange("agent")}
            title="Agent 模式：自主调用工具与执行"
          >
            Agent
          </button>
        </div>
      </div>

      {currentContinuationCheck && <section className="turn-continuation-notice" aria-label="中断回合续接状态">
        <div className="turn-continuation-heading"><strong>此回合已中断</strong><span>来源回合 {currentContinuationCheck.sourceTurnId}</span></div>
        <p className="turn-continuation-warning">续接会再次发起模型请求；若上次请求结果未能确认，可能重复调用并产生额外费用。</p>
        {currentContinuationCheck.response?.warning && <p>{currentContinuationCheck.response.warning}</p>}
        {currentContinuationCheck.response?.boundary && <p className="turn-continuation-boundary">
          检查点：{currentContinuationCheck.response.boundary === "user_input" ? "用户输入" : "已完成的工具批次"}
          {currentContinuationCheck.response.completedToolCalls !== undefined ? ` · 已完成 ${formatCount(currentContinuationCheck.response.completedToolCalls)} 次工具调用` : ""}
        </p>}
        {currentContinuationCheck.loading && <p role="status">正在核对持久检查点…</p>}
        {currentContinuationCheck.error && <p className="turn-continuation-error" role="alert">{currentContinuationCheck.error}</p>}
        {!currentContinuationCheck.loading && currentContinuationCheck.response && !currentContinuationCheck.response.eligible && <p className="turn-continuation-error" role="status">
          {currentContinuationCheck.response.reason ?? "当前检查点不满足续接条件。"}
          {currentContinuationCheck.response.reasonCode ? `（${currentContinuationCheck.response.reasonCode}）` : ""}
        </p>}
        {currentContinuationCheck.response?.eligible && <button type="button" className="secondary-button turn-continuation-action"
          ref={continuationButton} data-continuation-action="continue"
          disabled={Boolean(!harnessUp || currentContinuationCheck.submitting || currentContinuationCheck.uncertain || running || taskBlocked)}
          onClick={() => { continuationFocus.current = "wait"; void onContinueInterruptedTurn?.(); }}>
          {currentContinuationCheck.submitting ? "正在提交续接…" : currentContinuationCheck.uncertain ? "等待核对续接结果" : "继续中断回合"}
        </button>}
      </section>}

      {findOpen && <div className="thread-find-bar" role="search" aria-label="在当前聊天中查找">
        <IconSearch size={15} />
        <input ref={findInputRef} aria-label="在当前聊天中查找" placeholder="在当前聊天中查找…" value={findQuery}
          onChange={event => { setFindQuery(event.target.value); resetFindCursor(); }}
          onKeyDown={event => {
            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
            if (event.key === "Escape") { event.preventDefault(); closeFind(); }
            if (event.key === "Enter") { event.preventDefault(); stepFind(event.shiftKey ? -1 : 1); }
          }} />
        <label className="thread-find-details" title="同时匹配思考内容与工具调用的名称、状态、耗时、输入、来源编号、错误码、恢复建议与结果，以及审批卡的说明、结论与期限">
          <input type="checkbox" checked={findDetails} onChange={event => { setFindDetails(event.target.checked); resetFindCursor(); }} />
          含工具、审批与思考
        </label>
        <span className="thread-find-count" role="status" title={findCapped
          ? `计数按可停靠的位置统计；高亮上限为 ${FIND_HIGHLIGHT_LIMIT} 处，超出后不再逐处高亮，其后的匹配消息按消息定位`
          : "计数按命中处统计；同一消息内的多处命中可逐个跳转"}>{findStatusText({ query: findQuery, total: findStepCount, position: findPosition, detailHits: findDetailHits, capped: findCapped, highlightLimit: FIND_HIGHLIGHT_LIMIT })}</span>
        <button type="button" disabled={!findMatches.length} onClick={() => stepFind(-1)}>上一个</button>
        <button type="button" disabled={!findMatches.length} onClick={() => stepFind(1)}>下一个</button>
        <button type="button" className="thread-find-close" aria-label="关闭查找" title="关闭查找（Esc）" onClick={closeFind}><IconClose size={14} /></button>
      </div>}

      {/* 消息滚动流 */}
      <div className="messages-container" ref={scrollerRef} onScroll={handleScroll}>
        <div className="messages-inner">
          {leadingSummaries.map(summary => <BranchSummaryMarker key={summary.entryId} summary={summary} threadId={threadId} canRead={sessionBranches?.summaryRead === true} />)}
          {messages.map((item, messageIndex) => <React.Fragment key={item.id}>{(() => {
            const toolBadge = item.toolUse ? toolOutcomeBadge(item.toolUse.executionState, item.toolUse.status, item.toolUse.errorCode) : null;
            const sourceQueriedAt = item.toolUse?.source ? toolQueriedAtLabel(item.toolUse.source.queriedAt) : null;
            const findMatch = findOpen && findMatchSet.has(item.id);
            const copyText = messageCopyText(item);
            // 并发审批时只有一张能提交；其余卡片禁用并说明原因，而不是可点后静默失效。
            const approvalReason = item.approval
              ? approvalBlockReason(item.id, Boolean(item.approval.submitted), approvalSubmission.pendingMessageId, archived,
                { approvalId: item.approval.approvalId, simulateLocal })
              : null;
            const approvalTitle = approvalReason === "archived"
              ? "此聊天已归档，审批已关闭"
              : approvalReason === "missingId" ? "审批缺少标识，无法提交；请刷新会话核对记录"
              : approvalReason === "otherPending" ? "另一张审批正在提交，请等待完成" : undefined;
            if (item.role === "user") {
              return (
                <div className={"msg-row-user" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")} id={"message-" + item.id}>
                  <div className="user-bubble">{item.content}</div>
                  {(() => {
                    const ids = turnSkillIdsFor(turnSkillIds, item.turnId);
                    if (!ids.length) return null;
                    const names = ids.map(id => skills.find(skill => skill.id === id)?.name ?? id);
                    return (
                      <div className="user-skill-chips" aria-label={`本回合技能：${names.join("、")}`}>
                        <span className="user-skill-chips-label">本回合技能</span>
                        {ids.map((id, index) => onInspectSkill
                          ? <button type="button" className="user-skill-chip" key={id} title={`查看技能：${id}`} onClick={() => onInspectSkill(id)}>{names[index]}</button>
                          : <span className="user-skill-chip" key={id} title={id}>{names[index]}</span>)}
                      </div>
                    );
                  })()}
                  {item.contextEdit && <span className={`context-edit-badge ${item.contextEdit?.excluded ? "excluded" : "replaced"}`}>{item.contextEdit?.excluded ? "后续模型上下文已排除；原始记录保留" : "后续模型上下文已替换；原始记录保留"}</span>}
                  <div className="user-msg-footer">
                    <button
                      className="user-msg-action-btn"
                      type="button"
                      title="编辑消息"
                      onClick={() => requestMessageEdit(item.content || "")}
                    >
                      <IconEdit size={12} />
                    </button>
                    {canEditContext(item) && <button
                      className="user-msg-action-btn"
                      type="button"
                      title="编辑后续模型上下文"
                      aria-label="编辑后续模型上下文"
                      onClick={() => onOpenContextEdit?.(item.id)}
                    ><IconEdit size={12} /></button>}
                    {!archived && sessionBranches && item.turnId && <button
                      className="user-msg-action-btn"
                      type="button"
                      title="从这里重新开始（会话内分支，原回合保留）"
                      aria-label="从这里重新开始"
                      data-restart-turn={item.turnId}
                      onClick={() => sessionBranches.onOpen(item.turnId)}
                    ><IconBranch size={12} /></button>}
                    <button
                      className="user-msg-action-btn"
                      type="button"
                      title="从此节点回溯 (Rewind)"
                      onClick={onOpenRewind}
                    >
                      <IconRewind size={12} />
                    </button>
                  </div>
                </div>
              );
            }

            return (
              <div className={"msg-row-agent" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")} id={"message-" + item.id}>
                {/* 思考过程计时器 */}
                {item.thinkingTime && (
                  <details className="thinking-block" onToggle={event => rememberBlock(item.id, "thinking", event.currentTarget.open)}>
                    <summary className="thinking-summary">
                      <IconSparkles size={12} style={{ color: "var(--accent-color)" }} />
                      <span>{item.thinkingTime}</span>
                    </summary>
                    {item.thinkingContent && (
                      <div className="thinking-content">{item.thinkingContent}</div>
                    )}
                  </details>
                )}

                {item.plan && (
                  <div className="plan-card">
                    <div className="plan-head"><div className="plan-title"><IconPanel size={14} /><span>{item.plan.title}</span></div><span className="plan-status-badge">{item.plan.status === "approved" ? "已批准" : item.plan.status === "rejected" ? "已驳回" : "待确认"}{simulateLocal ? " · 示例" : ""}</span></div>
                    <details open={planEditing[item.id] || undefined}>
                      <summary className="plan-disclosure">查看执行计划</summary>
                      {planEditing[item.id] ? <textarea className="approval-edit-textarea" aria-label="编辑示例计划" rows={8} value={planDrafts[item.id] ?? item.plan.content} onChange={event => setPlanDrafts(previous => ({ ...previous, [item.id]: event.target.value }))} /> : <div className="agent-markdown"><RichMarkdown content={item.plan.content} /></div>}
                      <div className="plan-options-grid">{item.plan.options.map(option => <label className={`plan-option-label ${item.plan?.selectedOption === option.id ? "active" : ""}`} key={option.id}>
                        <input type="radio" name={`plan-${item.plan?.slug}`} checked={item.plan?.selectedOption === option.id} disabled={!simulateLocal} onChange={() => setMessages(previous => previous.map(message => message.id === item.id && message.plan ? { ...message, plan: { ...message.plan, selectedOption: option.id, status: "submitted" } } : message))} />
                        <div><strong>{option.label}</strong><p>{option.desc}</p></div>
                      </label>)}</div>
                      {simulateLocal && <div className="approval-actions">
                        <button className="approval-btn approve" onClick={() => { setMessages(previous => previous.map(message => message.id === item.id && message.plan ? { ...message, plan: { ...message.plan, content: planDrafts[item.id] ?? message.plan.content, status: "approved" } } : message)); setPlanEditing(previous => ({ ...previous, [item.id]: false })); }}>保存示例计划</button>
                        <button className="approval-btn secondary" onClick={() => setPlanEditing(previous => ({ ...previous, [item.id]: !previous[item.id] }))}>{planEditing[item.id] ? "取消编辑" : "编辑"}</button>
                        <button className="approval-btn deny" onClick={() => setMessages(previous => previous.map(message => message.id === item.id && message.plan ? { ...message, plan: { ...message.plan, status: "rejected" } } : message))}>驳回</button>
                      </div>}
                      {simulateLocal && <p className="plan-preview-note">仅修改示例计划，不执行招聘操作。</p>}
                    </details>
                  </div>
                )}

                {/* 工具调用块 */}
                {item.toolUse && (
                  <details className="tool-block" onToggle={event => rememberBlock(item.id, "tool", event.currentTarget.open)}>
                    <summary className="tool-summary">
                      <IconTerminal size={12} />
                      <span>调用工具: <strong>{item.toolUse.name}</strong></span>
                      <ToolTiming toolUse={item.toolUse} />
                      {toolBadge && <span className={`tool-outcome-badge ${toolBadge.tone}`}>{toolBadge.label}</span>}
                    </summary>
                    <div className="tool-code-preview">{item.toolUse.input}</div>
                    {item.toolUse.source && <div className="tool-source-reference"><span>来源编号</span><code>{item.toolUse.source.ref}</code>{sourceQueriedAt && <span>查询于 {sourceQueriedAt}</span>}</div>}
                    {item.toolUse.errorCode && <div className="tool-outcome-meta"><span>错误码</span><code>{item.toolUse.errorCode}</code></div>}
                    {item.toolUse.recoveryAction && <div className="tool-outcome-meta"><span>恢复建议</span><span>{item.toolUse.recoveryAction}</span></div>}
                    {item.toolUse.result && (
                      <div
                        style={{
                          marginTop: 6,
                          fontSize: 12,
                          color: "var(--text-muted)",
                          padding: "4px 8px",
                          background: "rgba(255, 255, 255, 0.02)",
                          borderRadius: 4,
                        }}
                      >
                        {item.toolUse.result}
                      </div>
                    )}
                    <ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />
                  </details>
                )}

                {/* 结构化提问卡 QuestionCard */}
                {item.question && (
                  <div className="question-card">
                    <div className="question-prompt">
                      <IconHelp size={14} />
                      <span>{item.question.prompt}</span>
                    </div>

                    <div className="question-options-row">
                      {item.question.options.map((opt) => {
                        const isPicked =
                          (questionPicks[item.id] || item.question?.selected || []).includes(
                            opt
                          );
                        return (
                          <button
                            key={opt}
                            className={`question-opt-btn ${isPicked ? "picked" : ""}`}
                            disabled={item.question?.answered}
                            onClick={() =>
                              handleQuestionToggle(
                                item.id,
                                opt,
                                item.question?.allowMultiple
                              )
                            }
                          >
                            {opt}
                          </button>
                        );
                      })}
                    </div>

                    {!item.question.answered ? (
                      <div className="approval-actions">
                        <button
                          className="approval-btn approve"
                          onClick={() => handleQuestionSubmit(item.id)}
                          disabled={(questionPicks[item.id]?.length ?? 0) === 0}
                        >
                          提交
                        </button>
                      </div>
                    ) : (
                      <div style={{ fontSize: 11, color: "var(--accent-green)", display: "flex", alignItems: "center", gap: 4 }}>
                        <IconCheck size={12} />
                        <span>已提交</span>
                      </div>
                    )}
                  </div>
                )}

                {/* 智能体文本段落（富文本与代码高亮排版） */}
                {item.paragraphs && item.paragraphs.length > 0 && (
                  <RichMarkdown content={item.paragraphs.join("\n\n")} />
                )}
                {item.contextEdit && <span className={`context-edit-badge ${item.contextEdit?.excluded ? "excluded" : "replaced"}`}>{item.contextEdit?.excluded ? "后续模型上下文已排除；原始记录保留" : "后续模型上下文已替换；原始记录保留"}</span>}

                {/* 工具审批卡 ApprovalCard */}
                {item.approval && (
                  <div className="approval-card" tabIndex={-1}>
                    <div className="approval-head">
                      <IconShield size={14} />
                      <span>
                        敏感操作审批：<b>{item.approval.toolName}</b>
                      </span>
                      {!item.approval.decision && item.approval.deadline !== undefined && <ApprovalDeadline deadline={item.approval.deadline} />}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {item.approval.description}
                    </div>

                    {approvalEditing[item.id] ? (
                      <textarea
                        className="approval-edit-textarea"
                        rows={5}
                        value={
                          approvalDrafts[item.id] ??
                          JSON.stringify(item.approval.params, null, 2)
                        }
                        onChange={(e) =>
                          setApprovalDrafts({
                            ...approvalDrafts,
                            [item.id]: e.target.value,
                          })
                        }
                      />
                    ) : (
                      <pre className="approval-payload">
                        {JSON.stringify(item.approval.params, null, 2)}
                      </pre>
                    )}

                    {item.approval.decision ? (
                      <div
                        style={{
                          fontSize: 12,
                          color:
                            item.approval.decision === "approve"
                              ? "var(--accent-green)"
                              : "var(--accent-error)",
                          fontWeight: 600,
                          display: "flex",
                          alignItems: "center",
                          gap: 4,
                        }}
                      >
                        {item.approval.decision === "approve" ? (
                          <>
                            <IconCheck size={12} />
                            <span>{approvalDecisionText("approve") ?? ""}</span>
                          </>
                        ) : item.approval.decision === "expired" ? (
                          <span>{approvalDecisionText("expired") ?? ""}</span>
                        ) : (
                          <>
                            <IconClose size={12} />
                            <span>{approvalDecisionText("deny") ?? ""}</span>
                          </>
                        )}
                      </div>
                    ) : archived ? (
                      <p className="approval-archived-note" role="status">此聊天已归档，恢复后才能处理这条审批。</p>
                    ) : (
                      <>
                        <label className="approval-remember-label">
                          <input
                            type="checkbox"
                            disabled={Boolean(item.approval.consequential)}
                            checked={approvalSubmission.remember[item.id] || false}
                            onChange={e => approvalSubmission.setRemember(item.id, e.target.checked)}
                          />
                          <span>{item.approval.consequential ? "对外操作需要逐次确认" : "本次会话记住选择"}</span>
                        </label>

                        <div className="approval-actions">
                          {approvalEditing[item.id] ? (
                            <>
                              <button
                                className="approval-btn approve"
                                data-approval-approve={item.id}
                                onClick={() => {
                                  setApprovalEditing({
                                    ...approvalEditing,
                                    [item.id]: false,
                                  });
                                  handleApproval(item.id, "approve");
                                }}
                              >
                                修改并批准
                              </button>
                              <button
                                className="approval-btn secondary"
                                disabled={Boolean(item.approval.approvalId)}
                                title={item.approval.approvalId ? "当前请求参数只读；请拒绝后重新发起" : "编辑示例参数"}
                                onClick={() =>
                                  setApprovalEditing({
                                    ...approvalEditing,
                                    [item.id]: false,
                                  })
                                }
                              >
                                取消
                              </button>
                            </>
                          ) : (
                            <>
                              <button
                                className="approval-btn approve"
                                data-approval-approve={item.id}
                                disabled={approvalReason !== null}
                                title={approvalTitle}
                                onClick={() => void handleApproval(item.id, "approve")}
                              >
                                {item.approval.submitted ? "已提交，等待确认" : approvalReason === "selfPending" ? "正在提交…" : "批准"}
                              </button>
                              <button
                                className="approval-btn secondary"
                                disabled={Boolean(item.approval.approvalId)}
                                title={item.approval.approvalId ? "当前请求参数只读；请拒绝后重新发起" : "编辑示例参数"}
                                onClick={() =>
                                  setApprovalEditing({
                                    ...approvalEditing,
                                    [item.id]: true,
                                  })
                                }
                              >
                                改参数
                              </button>
                              <button
                                className="approval-btn deny"
                                disabled={approvalReason !== null}
                                title={approvalTitle}
                                onClick={() => handleApproval(item.id, "deny")}
                              >
                                {approvalReason === "selfPending" ? "正在提交…" : "拒绝"}
                              </button>
                            </>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                )}

                {/* 变更卡片 DiffCard */}
                {item.showDiffCard && item.diffSummary && (
                  <DiffCard
                    fileCount={item.diffSummary.fileCount}
                    additions={item.diffSummary.additions}
                    deletions={item.diffSummary.deletions}
                    initialFiles={item.diffSummary.initialFiles}
                    extraFiles={item.diffSummary.extraFiles}
                    onReviewChanges={onReviewDiff}
                    onRevertChanges={onRevertDiff}
                  />
                )}

                {/* 消息底部快捷工具栏（纯图标紧凑交互） */}
                <div className="msg-action-toolbar">
                  {copyText && <>
                    <button
                      className="msg-action-btn"
                      title={clipboard.feedback?.key === item.id && !clipboard.feedback.ok ? `复制失败：${clipboard.feedback.reason}` : "复制"}
                      type="button"
                      onClick={() => {
                        void clipboard.copy(copyText, item.id);
                      }}
                    >
                      <IconCopy size={13} />
                    </button>
                    {clipboard.feedback?.key === item.id && <span
                      role="status"
                      style={{ alignSelf: "center", fontSize: 11, color: clipboard.feedback.ok ? "var(--accent-green)" : "var(--text-muted)" }}
                    >{clipboard.feedback.ok ? "已复制" : "复制失败"}</span>}
                  </>}
                  {canEditContext(item) && <button
                    className="msg-action-btn"
                    title="编辑后续模型上下文"
                    aria-label="编辑后续模型上下文"
                    type="button"
                    onClick={() => onOpenContextEdit?.(item.id)}
                  ><IconEdit size={13} /></button>}
                  {copyText && <button
                    className="msg-action-btn"
                    title="引用"
                    type="button"
                    onClick={() => {
                      updateDraft(previous => appendQuote(previous, copyText));
                      textareaRef.current?.focus();
                    }}
                  >
                    <IconQuote size={13} />
                  </button>}
                  {!archived && <button
                    className="msg-action-btn"
                    title={retryTitle}
                    type="button"
                    disabled={retryBlocked !== null}
                    onClick={() => handleRetry(item)}
                  >
                    <IconRewind size={13} />
                  </button>}
                  <button
                    className={`msg-action-btn ${feedback[item.id] === "up" ? "active" : ""}`}
                    title={feedback[item.id] === "up" ? "取消「有帮助」标记（仅保存在本机）" : "有帮助（仅保存在本机）"}
                    aria-label={feedback[item.id] === "up" ? "取消「有帮助」标记" : "有帮助"}
                    aria-pressed={feedback[item.id] === "up"}
                    type="button"
                    style={feedback[item.id] === "up" ? { color: "var(--accent-green)" } : undefined}
                    onClick={() => toggleFeedback(item.id, "up")}
                  >
                    <IconThumbsUp size={13} />
                  </button>
                  <button
                    className={`msg-action-btn ${feedback[item.id] === "down" ? "active" : ""}`}
                    title={feedback[item.id] === "down" ? "取消「需要改进」标记（仅保存在本机）" : "需要改进（仅保存在本机）"}
                    aria-label={feedback[item.id] === "down" ? "取消「需要改进」标记" : "需要改进"}
                    aria-pressed={feedback[item.id] === "down"}
                    type="button"
                    style={feedback[item.id] === "down" ? { color: "var(--accent-error)" } : undefined}
                    onClick={() => toggleFeedback(item.id, "down")}
                  >
                    <IconThumbsDown size={13} />
                  </button>
                  {feedbackNote?.messageId === item.id && <span
                    role="status"
                    style={{ alignSelf: "center", fontSize: 11, color: "var(--text-muted)" }}
                  >{feedbackNote.text}</span>}
                </div>
              </div>
            );
          })()}{summariesAfter.get(messageIndex)?.map(summary => <BranchSummaryMarker key={summary.entryId} summary={summary} threadId={threadId} canRead={sessionBranches?.summaryRead === true} />)}</React.Fragment>)}
          {!simulateLocal && sessionBranches?.job && <BranchSummaryJobNotice job={sessionBranches.job} cancelInFlight={sessionBranches.cancelInFlight}
            cancelButtonRef={branchSummaryCancelButton} dismissButtonRef={branchSummaryDismissButton}
            onCancel={() => {
              branchSummaryFocus.current = { threadId: threadId ?? "", phase: "cancel" };
              sessionBranches.onCancelSummary();
            }}
            onDismiss={() => {
              branchSummaryFocus.current = { threadId: threadId ?? "", phase: "dismiss" };
              sessionBranches.onDismissSummary();
            }} />}
          {currentModelRetry && <ModelRetryNotice status={currentModelRetry} onDismiss={onDismissModelRetry && (() => {
            retryDismissFocus.current = threadId ?? "";
            onDismissModelRetry();
          })} />}
          {running && <div className="agent-running-indicator" role="status"><span /><span /><span /><p>{currentModelRetry?.phase === "waiting" ? "等待模型重试…" : "正在处理任务…"}</p></div>}
          {focusMiss && <div className="focus-miss-notice" data-focus-miss>
            {focusOffBranch
              ? <p role="status">要定位的消息位于被放弃的分支上：跨会话搜索覆盖完整日志，当前分支的会话视图不显示它。可在「会话分支」切回该分支后再定位。</p>
              : <p role="status">没有找到要定位的消息：它可能位于被放弃的分支上，或历史尚未载入。</p>}
            <button type="button" data-focus-miss-dismiss onClick={() => {
              focusMissDismissFocus.current = threadId ?? "";
              setFocusMiss(false);
              onFocusMessage?.();
            }}>知道了</button>
          </div>}
          {!messages.length && !running && (loadingHistory
            ? <div className="conversation-empty conversation-loading"><IconSparkles size={25} /><p>正在加载会话历史</p><span>读取完成前不会把会话显示为空。</span></div>
            : <div className="conversation-empty"><IconSparkles size={25} /><p>开始这个聊天</p><span>在下方输入你的招聘任务。</span></div>)}
          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* 悬浮回到底部按钮（交互规范） */}
      {showScrollBottom && (
        <button
          className={unseenBelow > 0 ? "scroll-to-bottom-btn has-unseen" : "scroll-to-bottom-btn"}
          type="button"
          title={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : "回到底部"}
          onClick={scrollToBottom}
        >
          <IconChevronDown size={14} />
          {unseenBelow > 0 && (
            <span className="scroll-to-bottom-count">{unseenBelowLabel}</span>
          )}
        </button>
      )}

      <div className="thread-composer-wrapper">
        <div className="thread-composer-inner">
          {!simulateLocal && !archived && <QueuePanel items={queueItems} threadId={threadId} totalItems={queueTotalItems} activeItems={queueActiveItems} truncated={queueTruncated} skills={skills} connected={harnessUp} onRefresh={onRefreshQueue} onReadFull={onReadQueueItem} onUpdateInput={onUpdateQueueItem} onSteer={onSteerQueueItem} steerAvailable={steerAvailable} onRemove={onRemoveQueueItem ?? (async (): Promise<QueueActionOutcome> => ({ status: "skipped", reason: "当前界面未接入队列操作" }))} onRetry={onRetryQueueItem} />}
          {archivedCopy && <div ref={archivedNoticeRef} tabIndex={-1} className="composer-notice archived-notice">
            <span role="status">{archivedCopy.text}</span>
            {onRestoreArchived !== undefined && <button ref={restoreButton} type="button" className="archived-notice-action" disabled={restoreBusy} onClick={() => { void restoreArchived(); }}>{restoreBusy ? "正在恢复…" : "恢复聊天"}</button>}
            {archivedCopy.action !== null && <button type="button" className="archived-notice-action" onClick={() => {
              if (archivedCopy.action?.reveal === "hidden") { archivedHiddenReveal.current = true; onShowHidden(); }
              else { archivedReveal.current = true; onShowArchived(); }
            }}>{archivedCopy.action.label}</button>}
          </div>}
          <span className="visually-hidden" role="status">{restoreAnnouncement}</span>
          {loginGuide}
          {approvalSubmission.error && <div className="composer-notice" role="alert">{approvalSubmission.error}</div>}
          {currentMessageEdit && <div className="message-edit-confirm" role="alert" data-message-edit-confirm>
            <span>编辑此消息将替换当前未发送的正文；附件与已选技能保留。</span>
            <button type="button" disabled={messageEditBusy} onClick={() => resolveMessageEdit(true)}>替换</button>
            <button type="button" onClick={() => resolveMessageEdit(false)}>取消</button>
            {messageEditBusy && <span>正在读取附件或转交消息，请稍候。</span>}
          </div>}
          <div className="thread-composer-input"><Composer ref={textareaRef} threadId={threadId} value={inputText} onChange={setInputText} onSend={onSendMessage} onQueue={simulateLocal ? undefined : onQueueMessage} onCheckQueueSubmission={simulateLocal ? undefined : onCheckQueueSubmission} draft={composerDraft} onDraftChange={updateDraft} skills={skills} skillCatalogState={skillCatalogState} skillCatalogError={skillCatalogError} onRefreshSkills={onRefreshSkills} skillProblems={skillProblems} skillsTruncated={skillSkillsTruncated} history={recallHistory}
            readOnly={readOnly} archived={archived} isRunning={running} blocked={taskBlocked} onInterrupt={onInterrupt} stopping={stopping} preview={simulateLocal}
            currentMode={currentMode} onModeChange={onModeChange} models={models} activeModelProvider={activeModelProvider} activeModelId={activeModelId} configuredModelLabel={configuredModelLabel} modelCallsDisabled={modelCallsDisabled}
            onSelectModel={onSelectModel} sessionReasoning={sessionReasoning} onOpenSettings={onOpenSettings} onLogin={onLogin} /></div>
        </div>
      </div>
    </div>
  );
};
