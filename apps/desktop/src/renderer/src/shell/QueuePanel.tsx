import type { JSX } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { codePointLength, formatCount } from "@boss-harness/shared";
import type { QueueItem, SkillDescriptor } from "@boss-harness/protocol";
import { IconClose } from "../components/Icons";
import { ModalSurface } from "../components/ModalSurface";
import { useClipboardCopy } from "../data/clipboardCopy";
import { harnessErrorText } from "../data/harnessBridge";
import { MAX_MESSAGE_TEXT_LENGTH } from "../data/composerDraft";
import { queueRefreshErrorText, type QueueRefreshResult } from "../data/queueRefresh";
import { queueActionNotice, type QueueActionOutcome, type QueueRetryOutcome } from "../data/queueAction";
import { useQueueActions } from "../data/queueActionState";
import { queueItemRetryable } from "../data/queueRetry";
import { queueSkillLabels } from "../data/queueSkillLabels";
import { queuePauseDetail, queueStatusLabel } from "../data/queueStatus";
import { queueFocusAfterRemoval } from "../data/queueFocusAfterRemoval";
import { queueFocusAfterRetry } from "../data/queueFocusAfterRetry";
import { queueFocusAfterSteer } from "../data/queueFocusAfterSteer";
import { queueFocusAfterEdit } from "../data/queueFocusAfterEdit";
import { queueViewFocusTarget } from "../data/queueViewFocus";
import { queueReadFailureFocusTarget } from "../data/queueReadFocus";
import { queueBatchFocusTarget } from "../data/queueBatchFocus";
import { queueLiveStatus } from "../data/queueLiveStatus";
import { selectVisibleQueueItems } from "../data/queueSelection";
import { syncQueueDialogItem, syncQueueEditDialog } from "../data/queueDialogs";
import { useQueueEditor } from "../data/queueEditDrafts";
import { QueueInputDialog } from "./QueueInputDialog";
import { compactionLabel, compactionTitle } from "./queueCompaction";
import "../styles/queue-panel.css";
import "../styles/queue-dialogs.css";

const REMOVE_ARIA_INPUT_LIMIT = 80;
const REMOVE_PREVIEW_INPUT_LIMIT = 120;

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

export function QueuePanel({ items, threadId, totalItems, activeItems, truncated, skippedItems, onRemove, onRetry, onReadFull, onUpdateInput, onSteer, steerAvailable = false, skills = [], connected = true, onRefresh }: {
  items: QueueItem[];
  /** 所属会话；未保存的编辑草稿按会话保留，对话区随切换卸载后仍能恢复。 */
  threadId?: string;
  /** 技能目录；用于把队列项里的技能 id 显示为名称，缺失时回退 id。 */
  skills?: SkillDescriptor[];
  /** 内核侧总数；旧内核不返回时为 undefined。 */
  totalItems?: number;
  /** 内核按全部持久项统计的待处理数；旧内核缺省时按已载入项计算。 */
  activeItems?: number;
  /** 内核只返回有界投影，仍有未载入的队列记录。 */
  truncated?: boolean;
  /** 内核跳过无法识别的持久队列行数；仅计数，不含正文。 */
  skippedItems?: number;
  /** 内核连接状态；断开时队列内容可能已过期，刷新按钮禁用。 */
  connected?: boolean;
  /** 手动重读当前会话队列；成功返回 `{ ok: true }`，失败带回原因。 */
  onRefresh?: () => Promise<QueueRefreshResult>;
  /** 读取队列项在持久化记录中的完整输入，仅供核对，不会重新提交。 */
  onReadFull?: (item: QueueItem) => Promise<QueueItem>;
  /** 改写仍在排队（queued）的队列项正文；正文被截断时必须先经 onReadFull 读取全文。 */
  onUpdateInput?: (item: QueueItem, input: string) => Promise<QueueItem>;
  /** 把排队中的 follow-up 转为当前回合 steering；没有运行回合或带覆盖选项时由调用方拒绝。 */
  onSteer?: (item: QueueItem) => Promise<QueueActionOutcome>;
  /** 当前会话是否有可接收 steering 的运行中回合。 */
  steerAvailable?: boolean;
  /** 撤回队列项；`skipped` 表示请求没有发出，`uncertain` 表示结果无法确认。 */
  onRemove: (id: string) => Promise<QueueActionOutcome>;
  /** 重新排队暂停项；`partial` 表示新项已受理，但旧项撤回尚未确认。 */
  onRetry?: (item: QueueItem) => Promise<QueueRetryOutcome>;
}): JSX.Element | null {
  // 重新排队与撤回的在途锁、失败原因按会话保留；通知切换导致面板卸载也不能遗忘在途写入。
  const actions = useQueueActions(threadId);
  const { pendingRetryId, pendingRemoveId, pendingSteerId, error, removeMessage } = actions;
  const queueBusy = pendingRetryId !== null || pendingRemoveId !== null || pendingSteerId !== null;
  const removeBusy = pendingRemoveId !== null;
  const [refreshing, setRefreshing] = useState(false);
  const [reading, setReading] = useState<string | null>(null);
  /** 读取完整输入失败回执：读取期间触发按钮被禁用，失败后把焦点交回它或队列刷新按钮。 */
  const readFailureFocus = useRef<{ id: string; kind: "view" | "edit" } | null>(null);
  const [viewing, setViewing] = useState<{ item: QueueItem; input: string } | null>(null);
  // 正文、完整基线、提交锁与回执按会话保留；通知切换导致卸载也不能遗忘在途保存。
  const { editing, setEditing, saving, editError, setEditError, saveEditing } = useQueueEditor(threadId);
  const [confirmEditClose, setConfirmEditClose] = useState(false);
  // 撤回会永久移除排队消息，必须显式确认；对话框保留打开时的条目快照，
  // 列表刷新后仍能核对正文，并由实时状态决定是否还允许提交。
  const [removeTarget, setRemoveTarget] = useState<QueueItem | null>(null);
  // 折叠状态优先显示暂停项；展开后渲染内核已载入的全部条目。
  const [showAll, setShowAll] = useState(false);
  // 批量重新排队 / 批量撤回：串行处理暂停项，展示进度；面板卸载时停止处理剩余项。
  const [batch, setBatch] = useState<{ mode: "retry" | "remove"; total: number; done: number } | null>(null);
  const [batchNotice, setBatchNotice] = useState("");
  // 批量撤回的确认快照；批量进行中禁用关闭，避免重复确认。
  const [removeTargets, setRemoveTargets] = useState<QueueItem[] | null>(null);
  // 单项撤回成功后的焦点落点：记录撤回前顺序，并在确认框卸载后交给相邻条目。
  const removeListRef = useRef<HTMLUListElement>(null);
  const removeOrder = useRef<string[]>([]);
  const focusAfterRemove = useRef<string | null>(null);
  // 单项重新排队成功后接管新条目：旧项的「重新排队」按钮随条目移除，需等列表更新后定位新项。
  const retryOrder = useRef<string[]>([]);
  const [focusAfterRetry, setFocusAfterRetry] = useState<string | null>(null);
  // 单项转为 steering 成功后接管原位：条目通常保留但按钮消失，需等列表更新后落到撤回按钮。
  const steerOrder = useRef<string[]>([]);
  const [focusAfterSteer, setFocusAfterSteer] = useState<string | null>(null);
  // 编辑框由 ModalSurface 负责还焦点；截断正文、保存锁与条目离开都会让触发按钮不可聚焦，需自行结算。
  const editOrder = useRef<string[]>([]);
  const lastEditingId = useRef<string | null>(null);
  const [focusAfterEdit, setFocusAfterEdit] = useState<string | null>(null);
  const batchCancel = useRef(false);
  // 批量操作结束后批量区可能卸载；记录操作类型，由 effect 在下一帧寻找可用落点。
  const batchFocusPending = useRef<"retry" | "remove" | null>(null);
  // 用户请求在当前条目完成后停止批量；与切换会话导致的停止区分，按普通提示结算。
  const batchHalt = useRef(false);
  const [batchStopping, setBatchStopping] = useState(false);
  const alive = useRef(true);
  // StrictMode 会在开发环境重跑副作用：重新挂载时恢复存活标记，卸载时才置为 false。
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; batchCancel.current = true; };
  }, []);
  const clipboard = useClipboardCopy();
  // 目标消失时关闭只读与无修改窗口；有修改的编辑器继续显示，供复制或明确丢弃。
  // 条目仍在时同步最新快照，保存权限始终以当前列表为准。
  useEffect(() => {
    setViewing(current => syncQueueDialogItem(current, items));
    setEditing(current => syncQueueEditDialog(current, items));
  }, [items, setEditing]);
  useLayoutEffect(() => {
    const removed = focusAfterRemove.current;
    if (!removed || removeTarget) return;
    const active = document.activeElement;
    // 关闭确认框后焦点应停在页面根部或原触发按钮；用户已移动到别处时不抢占。
    const onTrigger = active instanceof HTMLElement && active.dataset.queueRemove === removed;
    if (active !== null && active !== document.body && !onTrigger) { focusAfterRemove.current = null; return; }
    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
    const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
    const target = queueFocusAfterRemoval(removeOrder.current, ids, removed);
    if (target) {
      focusAfterRemove.current = null;
      buttons.find(button => button.dataset.queueRemove === target)?.focus();
      return;
    }
    // 原条目的撤回按钮仍在 DOM 时等待下一次列表更新再结算；不能看 items 是否仍含该 id：
    // 撤回成功后记录以 cancelled 状态留在列表里，那个条件会恒真，焦点永远停在页面根部。
    if (ids.includes(removed)) return;
    focusAfterRemove.current = null;
    (removeListRef.current?.querySelector<HTMLButtonElement>("li button:not(:disabled)")
      ?? removeListRef.current?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh"))
      ?.focus();
  }, [items, removeTarget]);
  useLayoutEffect(() => {
    const retired = focusAfterRetry;
    if (!retired) return;
    const active = document.activeElement;
    // 重新排队没有确认框：焦点应停在页面根部或原「重新排队」按钮；用户已移动到别处时不抢占。
    const onTrigger = active instanceof HTMLElement && active.dataset.queueRetry === retired;
    if (active !== null && active !== document.body && !onTrigger) { setFocusAfterRetry(null); return; }
    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
    const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
    const target = queueFocusAfterRetry(retryOrder.current, ids, retired);
    if (target) {
      setFocusAfterRetry(null);
      buttons.find(button => button.dataset.queueRemove === target)?.focus();
      return;
    }
    // 列表还没刷新：旧项仍在且没有新项，继续等待下一次 items 更新。不能看 items
    // 是否仍含该 id：重新排队成功后旧项以 cancelled 状态留在有界投影里，那个条件
    // 会恒真，相邻条目回退永远不执行。
    if (ids.includes(retired)) return;
    setFocusAfterRetry(null);
    // 新项已不可撤回或无法识别：焦点交给原位置的相邻条目，不强行设置。
    const fallback = queueFocusAfterRemoval(retryOrder.current, ids, retired);
    if (fallback) buttons.find(button => button.dataset.queueRemove === fallback)?.focus();
  }, [items, focusAfterRetry]);
  useLayoutEffect(() => {
    const steered = focusAfterSteer;
    if (!steered) return;
    const active = document.activeElement;
    // 转换没有确认框：焦点应停在页面根部或原「转为当前回合」按钮；用户已移动到别处时不抢占。
    const onTrigger = active instanceof HTMLElement && active.dataset.queueSteer === steered;
    if (active !== null && active !== document.body && !onTrigger) { setFocusAfterSteer(null); return; }
    // 列表尚未刷新时原按钮仍在；等它消失后再结算，避免把焦点交给即将变化的行。
    if (removeListRef.current?.querySelector(`[data-queue-steer="${steered}"]`)) return;
    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
    const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
    setFocusAfterSteer(null);
    const own = queueFocusAfterSteer(ids, steered);
    if (own) {
      buttons.find(button => button.dataset.queueRemove === own)?.focus();
      return;
    }
    // 条目已离开或不再可撤回：交给转换前顺序中的相邻条目，列表清空时不强行设置。
    const fallback = queueFocusAfterRemoval(steerOrder.current, ids, steered);
    if (fallback) buttons.find(button => button.dataset.queueRemove === fallback)?.focus();
  }, [items, focusAfterSteer]);
  useLayoutEffect(() => {
    const mode = batchFocusPending.current;
    if (!mode || batch) return;
    batchFocusPending.current = null;
    const active = document.activeElement;
    const inBatch = active instanceof HTMLElement && active.closest(".turn-queue-batch") !== null;
    // 批量进行期间用户已把焦点移到仍连接的批量区之外时不抢占；焦点随确认框或入口移除时继续结算。
    if (active !== null && active !== document.body && active.isConnected && !inBatch) return;
    const panel = removeListRef.current?.closest<HTMLElement>(".turn-queue") ?? null;
    const batchPrefix = mode === "retry" ? "重新排队全部暂停项" : "撤回全部暂停项";
    const batchButton = [...(panel?.querySelectorAll<HTMLButtonElement>(".turn-queue-batch button") ?? [])]
      .find(button => button.textContent?.trim().startsWith(batchPrefix)) ?? null;
    const refreshButton = panel?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;
    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
    const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
    const target = queueBatchFocusTarget(batchButton !== null, ids, refreshButton !== null);
    if (!target) return;
    if (target.kind === "batch") batchButton?.focus();
    else if (target.kind === "item") buttons.find(button => button.dataset.queueRemove === target.id)?.focus();
    else refreshButton?.focus();
  }, [batch, items]);
  // 编辑框关闭路径不止一条：取消、保存与条目离开后的自动关闭都会把 editing 置空。
  // 在过渡时记录条目 id，交给下面的 effect 在列表更新后结算焦点。
  useLayoutEffect(() => {
    if (editing !== null) { lastEditingId.current = editing.item.id; return; }
    const edited = lastEditingId.current;
    if (!edited) return;
    lastEditingId.current = null;
    setFocusAfterEdit(edited);
  }, [editing]);
  useLayoutEffect(() => {
    const edited = focusAfterEdit;
    if (!edited || editing !== null) return;
    setFocusAfterEdit(null);
    const active = document.activeElement;
    // ModalSurface 已把焦点还给仍连接的编辑入口时保持原位；用户焦点已在别处时不抢占。
    if (active instanceof HTMLElement && active !== document.body && active.isConnected) return;
    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-edit]") ?? [])];
    const ids = buttons.map(button => button.dataset.queueEdit ?? "").filter(Boolean);
    const target = queueFocusAfterEdit(editOrder.current, ids, edited);
    if (target) {
      buttons.find(button => button.dataset.queueEdit === target)?.focus();
      return;
    }
    // 没有可编辑条目：交给列表内仍可用的按钮，列表已空并卸载时不强行设置。
    removeListRef.current?.querySelector<HTMLButtonElement>("li button:not(:disabled)")?.focus();
  }, [editing, items, focusAfterEdit]);
  useLayoutEffect(() => {
    const pending = readFailureFocus.current;
    if (!pending || reading !== null) return;
    readFailureFocus.current = null;
    // 成功读取会打开查看或编辑对话框，焦点由 ModalSurface 接管。
    if (viewing !== null || editing !== null) return;
    const active = document.activeElement;
    // 只有焦点随按钮禁用退回页面根部时才接管；读取期间用户已移到别处时不抢占。
    if (active !== null && active !== document.body) return;
    const selector = pending.kind === "view" ? `[data-queue-view="${pending.id}"]` : `[data-queue-edit="${pending.id}"]`;
    const trigger = removeListRef.current?.querySelector<HTMLButtonElement>(selector) ?? null;
    const refresh = removeListRef.current?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;
    const target = queueReadFailureFocusTarget(trigger !== null && !trigger.disabled, refresh !== null && !refresh.disabled);
    if (target === "trigger") trigger?.focus();
    else if (target === "refresh") refresh?.focus();
  }, [reading, viewing, editing, items]);
  const skipped = skippedItems ?? 0;
  if (!items.length && skipped <= 0 && !editing && !removeTarget && !removeTargets) return null;
  const editChanged = editing !== null && editing.draft !== editing.originalInput;
  // 撤回确认框绑定实时条目：条目被投递或撤回后禁止继续提交，但保留正文供核对。
  const removeLive = removeTarget ? items.find(item => item.id === removeTarget.id) : undefined;
  const removeItem = removeLive ?? removeTarget;
  const removeAvailable = Boolean(removeLive && (removeLive.status === "queued" || removeLive.status === "paused"));
  const removeSkillLabels = removeItem ? queueSkillLabels(removeItem.skillIds, skills) : [];
  const refresh = async () => {
    if (!onRefresh || refreshing || batch) return;
    setRefreshing(true); actions.setError("");
    try {
      const reason = queueRefreshErrorText(await onRefresh());
      if (reason) actions.setError(`刷新队列失败：${reason}。队列面板保留上一次内容。`);
    } catch (cause) {
      actions.setError(`刷新队列失败：${harnessErrorText(cause)}。队列面板保留上一次内容。`);
    } finally {
      setRefreshing(false);
    }
  };
  const canRetry = (item: QueueItem) => Boolean(onRetry) && queueItemRetryable(item);
  const canSteer = (item: QueueItem) => Boolean(onSteer) && item.kind === "followUp" && item.status === "queued";
  const steerBlockedReason = (item: QueueItem): string | null => {
    if (!connected) return "本机内核未连接，恢复连接后再转为当前回合";
    if (!steerAvailable) return "当前没有运行中的回合，无法注入 steering";
    if (queueBusy || batch !== null) return "另一条队列操作仍在进行，本次没有发出";
    if ((item.skillIds?.length ?? 0) > 0) return "带技能的消息不能转为当前回合";
    if (item.autoCompaction) return "带自动压缩覆盖的消息不能转为当前回合";
    return null;
  };
  const steer = async (item: QueueItem) => {
    const current = actions.getState();
    if (!onSteer || current.pendingRetryId !== null || current.pendingRemoveId !== null
      || current.pendingSteerId !== null || batch !== null) {
      actions.setError("另一条队列操作仍在进行，本次没有发出。");
      return;
    }
    steerOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])]
      .map(element => element.dataset.queueItemId ?? "")
      .filter(Boolean);
    actions.beginSteer(item.id);
    setBatchNotice("");
    let notice: string | null = null;
    try {
      const outcome = await onSteer(item);
      notice = queueActionNotice("转为当前回合", outcome);
      // 只有内核确认转换后才接管焦点；拒绝与未确认保留原按钮供用户核对。
      if (outcome.status === "done") setFocusAfterSteer(item.id);
    } catch (cause) {
      notice = `转为当前回合结果尚未确认：${harnessErrorText(cause)}。请先核对队列状态。`;
    }
    actions.settleSteer(item.id, notice ?? "");
    if (alive.current && !notice) setBatchNotice("已转为当前回合；将在下一次模型请求前注入。");
  };
  // 批量入口只处理可重试的暂停项；不可重试的暂停项仍需用户核对后撤回。
  const retryablePaused = items.filter(canRetry);
  // 批量撤回只覆盖暂停项：排队与投递中的消息仍按单条确认撤回。
  const removablePaused = items.filter(item => item.status === "paused");
  const showFullInput = async (item: QueueItem) => {
    if (!onReadFull || reading) return;
    clipboard.reset();
    readFailureFocus.current = { id: item.id, kind: "view" };
    setReading(item.id); actions.setError("");
    try {
      const full = await onReadFull(item);
      setViewing({ item: full, input: full.input });
    } catch (cause) {
      actions.setError(`读取完整输入失败：${harnessErrorText(cause)}。队列面板仍显示预览。`);
    } finally {
      setReading(null);
    }
  };
  const startEditing = async (item: QueueItem) => {
    if (!onUpdateInput || reading || saving || queueBusy || batch || item.status !== "queued") return;
    actions.setError(""); setEditError(""); setConfirmEditClose(false);
    editOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-edit]") ?? [])]
      .map(element => element.dataset.queueEdit ?? "").filter(Boolean);
    if (!item.inputTruncated) { setEditing({ item, draft: item.input, originalInput: item.input }); return; }
    if (!onReadFull) { actions.setError("列表只显示截断预览，当前无法读取完整正文进行编辑。"); return; }
    // 截断项必须先用 queue/get 取回全文，绝不能把 600 字符预览当成正文保存。
    readFailureFocus.current = { id: item.id, kind: "edit" };
    setReading(item.id);
    try {
      const full = await onReadFull(item);
      // 读取期间条目可能已被投递或撤回：此时打开编辑框只会得到一次必然失败的保存。
      if (full.status !== "queued") { actions.setError(`这条消息${queueStatusLabel(full)}，已无法编辑。`); return; }
      setEditing({ item: full, draft: full.input, originalInput: full.input });
    } catch (cause) {
      actions.setError(`读取完整输入失败：${harnessErrorText(cause)}。未进入编辑，预览保持不变。`);
    } finally {
      setReading(null);
    }
  };
  // 取消、关闭按钮、Esc 与遮罩共享同一入口；继续编辑后旧的丢弃确认失效。
  const closeEdit = () => {
    if (saving) return;
    if (editChanged && !confirmEditClose) {
      setConfirmEditClose(true);
      return;
    }
    setEditing(null); setEditError(""); setConfirmEditClose(false);
  };
  const saveEdit = async () => {
    const updateInput = onUpdateInput;
    if (!editing || !updateInput || saving) return;
    const live = items.find(item => item.id === editing.item.id);
    if (!live || live.status !== "queued") {
      setEditError("这条消息已不在排队中，修改未保存。草稿仍保留在编辑框中。");
      return;
    }
    if (!editing.draft.trim()) { setEditError("正文不能为空。"); return; }
    if (codePointLength(editing.draft) > MAX_MESSAGE_TEXT_LENGTH) {
      setEditError(`正文超过 ${formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限，修改未保存。`);
      return;
    }
    if (!editChanged) { setEditing(null); setEditError(""); return; }
    setConfirmEditClose(false);
    // 回执丢失时正文可能已经改写：保存失败文案由编辑器区分拒绝 / 未确认，未确认时重读队列。
    await saveEditing(
      submitted => updateInput(submitted.item, submitted.draft),
      { onUnconfirmed: () => { void refresh(); } },
    );
  };
  /** 分开返回新项受理事实与停止原因：旧项撤回未确认时仍须计入已受理数量。 */
  const retry = async (item: QueueItem, handoff = false): Promise<{ accepted: boolean; notice: string | null }> => {
    // 读取会话级最新状态：切回后的新组件不能沿用渲染时的旧锁。
    const current = actions.getState();
    if (current.pendingRetryId !== null || current.pendingRemoveId !== null || current.pendingSteerId !== null) return { accepted: false, notice: "另一条队列操作仍在进行，本次没有发出。" };
    // 单项重新排队在发出前记录列表顺序，供成功后定位新条目；批量处理不逐条抢占焦点。
    if (handoff) {
      retryOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])]
        .map(element => element.dataset.queueItemId ?? "")
        .filter(Boolean);
    }
    actions.beginRetry(item.id);
    let accepted = false;
    let notice: string | null = null;
    try {
      const outcome = await onRetry!(item);
      accepted = outcome.status === "done" || outcome.status === "partial";
      notice = queueActionNotice("重新排队", outcome);
      // 只有新项受理与旧项撤回都确认后才接管焦点；部分完成需先由用户核对旧项。
      if (handoff && outcome.status === "done") setFocusAfterRetry(item.id);
    } catch (cause) {
      // 入队或回执异常：请求可能已经发出，无法证明没有生效，按未确认处理。
      notice = `重新排队结果尚未确认：${harnessErrorText(cause)}。请核对队列状态。`;
    }
    // 迟到结果按发起时的队列项结算；部分完成的提示也保留在发起会话中。
    actions.settleRetry(item.id, notice ?? "");
    return { accepted, notice };
  };
  /**
   * 批量重新排队：按列表顺序逐条串行处理暂停项，创建与撤回均确认后再开始下一条。
   * 遇到拒绝或结果未确认立即停止，剩余项保持暂停；面板卸载时不再发出新的请求。
   */
  const retryAll = async () => {
    if (batch || queueBusy || !onRetry || retryablePaused.length < 2) return;
    const targets = retryablePaused;
    batchCancel.current = false;
    batchHalt.current = false;
    setBatchStopping(false);
    actions.setError(""); setBatchNotice("");
    setBatch({ mode: "retry", total: targets.length, done: 0 });
    let done = 0;
    let halted = false;
    let stopped: string | null = null;
    for (const item of targets) {
      if (batchCancel.current) { stopped = "已切换会话，剩余暂停消息未重新排队。"; break; }
      if (batchHalt.current) { halted = true; break; }
      const result = await retry(item);
      if (result.accepted) {
        done += 1;
        if (alive.current) setBatch(current => current ? { ...current, done } : current);
      }
      if (result.notice) { stopped = result.notice; break; }
    }
    const summary = halted
      ? `已重新排队 ${done} 条；已停止，其余暂停消息保持原样。`
      : stopped
        ? `已重新排队 ${done} 条；${stopped}其余暂停消息保持原样。`
        : `已重新排队 ${done} 条暂停消息。`;
    if (!alive.current) { actions.setError(summary); return; }
    batchFocusPending.current = "retry";
    setBatch(null);
    setBatchStopping(false);
    if (stopped) actions.setError(summary); else setBatchNotice(summary);
  };
  /** 撤回一条并返回停止原因；null 表示本条已确认撤回。`certain` 为 false 表示结果未确认。 */
  const removeOne = async (item: QueueItem): Promise<{ stop: string; certain: boolean } | null> => {
    const current = actions.getState();
    if (current.pendingRetryId !== null || current.pendingRemoveId !== null || current.pendingSteerId !== null) {
      return { stop: "另一条队列操作仍在进行，本次没有发出。", certain: true };
    }
    actions.beginRemove(item.id);
    let outcome: QueueActionOutcome;
    try {
      outcome = await onRemove(item.id);
    } catch (cause) {
      const stop = `撤回结果尚未确认：${harnessErrorText(cause)}。请核对队列状态。`;
      actions.settleRemove(item.id, stop);
      return { stop, certain: false };
    }
    const notice = queueActionNotice("撤回", outcome);
    actions.settleRemove(item.id, notice ?? "");
    return notice ? { stop: notice, certain: outcome.status === "skipped" } : null;
  };
  // 首次点击只打开确认框，不发出任何队列写请求；取消或关闭保持条目原样。
  const startRemove = (item: QueueItem) => {
    const current = actions.getState();
    if (batch || current.pendingRetryId !== null || current.pendingRemoveId !== null || current.pendingSteerId !== null) return;
    actions.setError(""); actions.setRemoveMessage("");
    removeOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])]
      .map(button => button.dataset.queueRemove ?? "")
      .filter(Boolean);
    setRemoveTarget(item);
  };
  /** 打开批量撤回确认框；只持有暂停项快照，不发出任何队列写请求。 */
  const startRemoveAll = () => {
    const current = actions.getState();
    if (batch || current.pendingRetryId !== null || current.pendingRemoveId !== null || current.pendingSteerId !== null || !connected || removablePaused.length < 2) return;
    actions.setError(""); actions.setRemoveMessage(""); setBatchNotice("");
    setRemoveTargets(removablePaused);
  };
  const closeRemove = () => {
    if (removeBusy) return;
    setRemoveTarget(null); actions.setRemoveMessage("");
  };
  const closeRemoveAll = () => {
    if (removeBusy || batch?.mode === "remove") return;
    setRemoveTargets(null);
  };
  const confirmRemove = async () => {
    // 同步读取最新锁：两次快速确认不能都穿过渲染快照，向同一队列项重复撤回。
    const current = actions.getState();
    if (!removeTarget || current.pendingRetryId !== null || current.pendingRemoveId !== null || current.pendingSteerId !== null || !removeAvailable) return;
    const failure = await removeOne(removeTarget);
    if (!failure) {
      focusAfterRemove.current = removeTarget.id;
      setRemoveTarget(null);
    }
  };
  /**
   * 批量撤回：按列表顺序逐条串行撤回暂停项，每条确认后再开始下一条。
   * 遇到拒绝或结果未确认立即停止；面板卸载时不再发出新的请求，已完成结果仍写回原会话。
   */
  const removeAll = async () => {
    if (batch || queueBusy || !removeTargets || removeTargets.length < 2) return;
    const targets = removeTargets;
    batchCancel.current = false;
    batchHalt.current = false;
    setBatchStopping(false);
    actions.setError(""); setBatchNotice("");
    setBatch({ mode: "remove", total: targets.length, done: 0 });
    let done = 0;
    let halted = false;
    let stopped: string | null = null;
    let certain = true;
    for (const item of targets) {
      if (batchCancel.current) { stopped = "已切换会话，剩余暂停消息未撤回。"; break; }
      if (batchHalt.current) { halted = true; break; }
      const failure = await removeOne(item);
      if (failure) { stopped = failure.stop; certain = failure.certain; break; }
      done += 1;
      if (alive.current) setBatch(current => current ? { ...current, done } : current);
    }
    const summary = halted
      ? `已撤回 ${done} 条；已停止，其余暂停消息保持原样。`
      : stopped
        ? certain
          ? `已撤回 ${done} 条；${stopped}其余暂停消息保持原样。`
          : `已撤回 ${done} 条；${stopped}其余暂停消息未撤回。`
        : `已撤回 ${done} 条暂停消息。`;
    if (alive.current) setRemoveTargets(null);
    if (!alive.current) { actions.setError(summary); return; }
    batchFocusPending.current = "remove";
    setBatch(null);
    setBatchStopping(false);
    if (stopped) actions.setError(summary); else setBatchNotice(summary);
  };
  /** 请求停止批量：当前在途条目完成后不再开始下一条，已成功的条目不回滚。 */
  const stopBatch = () => {
    if (!batch || batchHalt.current) return;
    batchHalt.current = true;
    setBatchStopping(true);
  };
  const collapsedItems = selectVisibleQueueItems(items, false);
  const visibleItems = showAll ? selectVisibleQueueItems(items, true) : collapsedItems;
  // 折叠状态下仍有未显示项时提供展开入口；展开后显示全部已载入项。
  const collapsedHidden = collapsedItems.length < items.length;
  const pendingCount = activeItems ?? items.filter(item => item.status === "queued" || item.status === "delivering" || item.status === "paused").length;
  // 内核投影与界面自身的 20 条上限都可能隐藏记录；总数只用于说明，不参与任何业务判断。
  const total = Math.max(totalItems ?? items.length, items.length);
  const kernelHidden = truncated === true;
  const skippedNote = skipped > 0 ? `另有 ${formatCount(skipped)} 条记录无法识别，已跳过` : "";
  const hiddenNote = [
    kernelHidden
      ? total > items.length ? `共 ${formatCount(total)} 项，已载入 ${formatCount(items.length)} 项` : `列表已截断，已载入 ${formatCount(items.length)} 项`
      : "",
    visibleItems.length < items.length ? `仅显示 ${formatCount(visibleItems.length)} 项` : "",
  ].filter(Boolean).join("，");
  // 整段队列包含大量操作按钮，不能作为 live region；只播报计数与可见数量的简短摘要。
  const liveStatus = queueLiveStatus({ pending: pendingCount, visible: visibleItems.length, truncated: hiddenNote !== "" || skipped > 0 });
  // 完整输入视图与列表使用同一套技能映射，避免同一个队列项在两处显示不一致。
  // 编辑只对当前列表中仍在排队的条目开放；保留草稿的旧快照不能授予保存权限。
  const editingLiveItem = editing ? items.find(item => item.id === editing.item.id) : undefined;
  const editingQueued = editingLiveItem?.status === "queued";
  // 与内核 `queue/update` 的 `len()` 一致按码点计数；HTML `maxLength` 按 UTF-16 码元，
  // 100000 个码点最多占 200000 个码元，用它作输入安全网不会拦住合法正文。
  const editingDraftLength = editing ? codePointLength(editing.draft) : 0;
  const editingDraftTooLong = editingDraftLength > MAX_MESSAGE_TEXT_LENGTH;
  const viewingSkillIds = viewing?.item.skillIds ?? [];
  const viewingSkillLabels = queueSkillLabels(viewingSkillIds, skills);
  const copyFeedback = viewing && clipboard.feedback?.key === viewing.item.id ? clipboard.feedback : null;
  // 读取期间触发按钮禁用，弹窗捕获 body；关闭时优先回条目按钮，条目已离开则交给刷新。
  const viewReturnFocus = () => {
    const list = removeListRef.current;
    const viewButton = list?.querySelector<HTMLElement>(`[data-queue-view="${CSS.escape(viewing?.item.id ?? "")}"]`) ?? null;
    const refreshButton = list?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;
    const target = queueViewFocusTarget(viewButton !== null, refreshButton !== null);
    return target === "view" ? viewButton : target === "refresh" ? refreshButton : null;
  };
  return <>
    {(items.length > 0 || skipped > 0) && <div data-queue-panel-surface="queue">
    <section className="turn-queue" aria-label="任务队列">
    <span className="visually-hidden" role="status">{liveStatus}</span>
    <div className="turn-queue-heading"><strong>任务队列</strong><span data-queue-pending={pendingCount} title={activeItems !== undefined ? "待处理数量由内核按全部持久队列项统计。"
      : kernelHidden ? "待处理数量按内核已载入的队列项统计。" : undefined}>{formatCount(pendingCount)} 项待处理</span>
      {hiddenNote && <span className="turn-queue-more" data-queue-total={total} data-queue-truncated={kernelHidden ? "true" : "false"} data-queue-visible={visibleItems.length}
        title={kernelHidden ? `内核只返回有界投影（暂停项优先，待处理合计最多 200 项，已结束项另受 50 项上限），未载入的项目可能包括排队项、暂停项或已结束项。${activeItems !== undefined
          ? "待处理数量仍按全部持久项统计。" : "待处理数量按已载入项统计。"}` : "任务队列较长，界面只显示最近的项目。"}>{hiddenNote}</span>}
      {skipped > 0 && <span className="turn-queue-more" data-queue-skipped={skipped}
        title="持久队列中存在无法识别的记录；内容未返回，也不会被重放。">{skippedNote}</span>}
      {collapsedHidden && <button type="button" className="turn-queue-show-all" aria-expanded={showAll}
        data-queue-expanded={showAll ? "true" : "false"}
        title={showAll ? "收起队列，优先显示暂停项与最近的待投递项" : "显示内核已载入的全部队列项"}
        onClick={() => setShowAll(current => !current)}>{showAll ? "收起" : "展开全部"}</button>}
      {onRefresh && <button type="button" className="turn-queue-refresh" disabled={refreshing || !connected || batch !== null}
        title={connected ? "重新读取当前会话的队列状态" : "本机内核未连接，恢复连接后再刷新"}
        onClick={() => { void refresh(); }}>{refreshing ? "刷新中…" : "刷新"}</button>}
    </div>
    {!connected && <p className="turn-queue-stale" role="status">本机内核已断开，队列状态可能已过期；恢复连接后会重新读取。</p>}
    {batchNotice && !error && <p className="turn-queue-note" role="status">{batchNotice}</p>}
    {(error || (removeTarget ? "" : removeMessage)) && <p className="turn-queue-error" role="status">{error || removeMessage}</p>}
    <ul ref={removeListRef}>
      {visibleItems.map(item => <li key={item.id} data-queue-item-id={item.id}>
        <div className="turn-queue-item-copy">
          <span className={`turn-queue-kind is-${item.kind}`}>{item.kind === "steering" ? "当前回合" : "后续回合"}</span>
          <span className="turn-queue-status">{queueStatusLabel(item)}</span>
          {(() => {
            const labels = queueSkillLabels(item.skillIds, skills);
            return labels.length
              ? <span className="turn-queue-skills" title={labels.join("、")}>技能：{labels.join("、")}</span>
              : null;
          })()}
          {item.autoCompaction && <span className="turn-queue-skills" title={compactionTitle(item.autoCompaction)}>{compactionLabel(item.autoCompaction)}</span>}
          {item.inputTruncated && <span className="turn-queue-skills" title="列表只显示前 600 字符；可点击「查看完整输入」核对全文，重新排队会读取并复用完整输入">正文已截断</span>}
          <p title={item.input}>{item.input}</p>
          {item.inputTruncated && onReadFull && <button type="button" className="turn-queue-expand" data-queue-view={item.id} disabled={reading !== null}
            title="读取内核持久化的完整输入，仅供核对，不会重新提交"
            onClick={() => { void showFullInput(item); }}>{reading === item.id ? "读取中…" : "查看完整输入"}</button>}
          {(() => {
            const detail = queuePauseDetail(item, canRetry(item));
            return detail ? <p className="turn-queue-error">{detail}</p> : null;
          })()}
        </div>
        {onUpdateInput && item.status === "queued" && <button type="button" className="turn-queue-edit" data-queue-edit={item.id} title="编辑排队中的正文；不会提前投递" disabled={reading !== null || saving || queueBusy || batch !== null} onClick={() => { void startEditing(item); }}>编辑</button>}
        {canSteer(item) && <button type="button" className="turn-queue-steer" data-queue-steer={item.id} disabled={steerBlockedReason(item) !== null}
          title={steerBlockedReason(item) ?? "把这条排队消息转为当前回合的 steering；会在下一次模型请求前注入"}
          onClick={() => { void steer(item); }}>{pendingSteerId === item.id ? "转换中…" : "转为当前回合"}</button>}
        {canRetry(item) && <button type="button" className="turn-queue-retry" data-queue-retry={item.id} disabled={queueBusy || batch !== null || !connected}
          title={connected ? "用同一输入与技能重新创建队列消息，并撤回旧项" : "本机内核未连接，恢复连接后再重新排队"}
          onClick={() => { setBatchNotice(""); void retry(item, true); }}>重新排队</button>}
        {(item.status === "queued" || item.status === "paused") && <button type="button" data-queue-remove={item.id} aria-label={`撤回排队消息：${sliceCodePoints(item.input, REMOVE_ARIA_INPUT_LIMIT)}`}
          aria-haspopup="dialog"
          title={!connected ? "本机内核未连接，恢复连接后再撤回" : item.status === "paused" ? "撤回暂停的队列消息（需要确认）" : "撤回排队消息（需要确认）"}
          disabled={queueBusy || batch !== null || !connected} onClick={() => startRemove(item)}
        ><IconClose size={14} /></button>}
      </li>)}
    </ul>
    {(batch !== null || (onRetry && retryablePaused.length >= 2) || removablePaused.length >= 2) && <div className="turn-queue-batch">
      {onRetry && (batch?.mode === "retry" || retryablePaused.length >= 2) && <button type="button" disabled={batch !== null || queueBusy || !connected}
        title={connected ? "按列表顺序逐条用完整正文与技能重新创建排队消息并撤回旧项；遇到拒绝或结果未确认时停止，不自动重试" : "本机内核未连接，恢复连接后再重新排队"}
        onClick={() => { void retryAll(); }}>{batch?.mode === "retry" ? `正在重新排队…（${formatCount(batch.done)}/${formatCount(batch.total)}）` : `重新排队全部暂停项（${formatCount(retryablePaused.length)}）`}</button>}
      {batch?.mode === "retry" && <button type="button" className="turn-queue-batch-stop" disabled={batchStopping}
        title="完成当前这一条后不再开始下一条；已重新排队的项保持原样"
        onClick={stopBatch}>{batchStopping ? "正在停止…" : "停止剩余"}</button>}
      {(batch?.mode === "remove" || removablePaused.length >= 2) && <button type="button" className="turn-queue-batch-remove" disabled={batch !== null || queueBusy || !connected}
        title={connected ? "按列表顺序逐条撤回暂停消息；撤回后正文不会自动恢复，遇到拒绝或结果未确认时停止" : "本机内核未连接，恢复连接后再撤回"}
        onClick={startRemoveAll}>{batch?.mode === "remove" ? `正在撤回…（${formatCount(batch.done)}/${formatCount(batch.total)}）` : `撤回全部暂停项（${formatCount(removablePaused.length)}）`}</button>}
    </div>}
    </section></div>}
    {viewing && <QueueInputDialog item={viewing.item} input={viewing.input} skillLabels={viewingSkillLabels}
      retryAvailable={canRetry(viewing.item)} copyFeedback={copyFeedback} returnFocus={viewReturnFocus}
      onCopy={() => { void clipboard.copy(viewing.input, viewing.item.id); }} onClose={() => setViewing(null)} />}
    {editing && <ModalSurface title="编辑排队消息" onClose={closeEdit} closeDisabled={saving} className="queue-dialogs-surface queue-edit-dialog">
      <div className="dialog-form queue-input-dialog">
        <p className="dialog-note">{editing.item.kind === "steering" ? "当前回合" : "后续回合"} · {editingQueued
          ? "只修改正文；技能与自动压缩覆盖保持不变，保存后仍需等待投递。"
          : editingLiveItem ? `这条消息${queueStatusLabel(editingLiveItem)}，修改无法保存；可复制正文后关闭。`
            : "当前列表已不包含这条消息，修改无法保存；草稿仍保留，可选中并复制正文后关闭。"}</p>
        <textarea className="queue-input-editor" aria-label="排队消息正文" rows={10} maxLength={MAX_MESSAGE_TEXT_LENGTH * 2} disabled={saving}
          value={editing.draft} onChange={event => { setEditing(current => current ? { ...current, draft: event.target.value } : current); setConfirmEditClose(false); }} />
        <div className="queue-input-editor-meta"><span>{formatCount(editingDraftLength)} / {formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符</span>
          <span className={!editingQueued || !editing.draft.trim() || editingDraftTooLong ? "is-warning" : ""}>{!editingQueued ? "修改无法保存"
            : editingDraftTooLong ? <>正文超过 {formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限</>
            : editing.draft.trim() ? "保存后投递的是这段正文" : "正文不能为空"}</span></div>
        {confirmEditClose && editChanged && <p className="queue-input-edit-error" role="alert">有未保存的修改；再次关闭将丢弃。</p>}
        {editError && <p className="queue-input-edit-error" role="alert">{editError}</p>}
        <div className="dialog-actions">
          <button className="secondary-button" disabled={saving} onClick={closeEdit}>取消</button>
          <button className="solid-button" disabled={saving || !editingQueued || !editing.draft.trim() || !editChanged || editingDraftTooLong}
            onClick={() => { void saveEdit(); }}>{saving ? "保存中…" : "保存"}</button>
        </div>
      </div>
    </ModalSurface>}
    {removeItem && <ModalSurface title="撤回排队消息" onClose={closeRemove} closeDisabled={removeBusy} className="queue-dialogs-surface queue-remove-dialog">
      <div className="dialog-form queue-input-dialog">
        <p className="dialog-note">{removeItem.kind === "steering" ? "当前回合" : "后续回合"} · {removeLive
          ? queueStatusLabel(removeLive) : "已不在当前列表"}。撤回后这条消息不会再投递，正文也不会自动恢复。</p>
        <p className="turn-queue-full-input" data-queue-remove-input>{removeItem.input}</p>
        {removeItem.inputTruncated && <p className="dialog-note">列表只显示前 600 字符；撤回的是内核保存的完整消息。</p>}
        {removeSkillLabels.length > 0 && <p className="queue-input-facts"><span>技能：{removeSkillLabels.join("、")}</span></p>}
        {removeItem.autoCompaction && <p className="queue-input-facts"><span>{compactionLabel(removeItem.autoCompaction)}</span></p>}
        {!removeLive && !removeMessage && <p className="queue-input-edit-error" role="alert">这条消息已不在队列中；可能已被投递或撤回。</p>}
        {removeLive && !removeAvailable && !removeMessage && <p className="queue-input-edit-error" role="alert">这条消息{queueStatusLabel(removeLive)}，已无法撤回。</p>}
        {!connected && !removeMessage && <p className="queue-input-edit-error" role="alert">本机内核未连接，恢复连接后才能撤回。</p>}
        {removeMessage && <p className="queue-input-edit-error" role="alert">{removeMessage}</p>}
        <div className="dialog-actions">
          <button type="button" className="secondary-button" disabled={removeBusy} onClick={closeRemove}>取消</button>
          <button type="button" className="solid-button danger-button" disabled={removeBusy || !removeAvailable || !connected}
            onClick={() => { void confirmRemove(); }}>{removeBusy ? "正在撤回…" : "确认撤回"}</button>
        </div>
      </div>
    </ModalSurface>}
    {removeTargets && <ModalSurface title="撤回暂停消息" onClose={closeRemoveAll} closeDisabled={removeBusy || batch?.mode === "remove"} className="queue-dialogs-surface queue-remove-dialog queue-batch-remove-dialog">
      <div className="dialog-form queue-input-dialog">
        <p className="dialog-note">将撤回 {formatCount(removeTargets.length)} 条暂停消息；撤回后这些消息不会再投递，正文也不会自动恢复。排队中、投递中与已结束项不在本次范围内。</p>
        <ul className="queue-batch-remove-list">
          {removeTargets.slice(0, 3).map(item => <li key={item.id}>
            <span>{item.kind === "steering" ? "当前回合" : "后续回合"}</span>
            <p>{sliceCodePoints(item.input, REMOVE_PREVIEW_INPUT_LIMIT)}</p>
          </li>)}
        </ul>
        {removeTargets.length > 3 && <p className="dialog-note">另有 {formatCount(removeTargets.length - 3)} 条未展开；撤回范围以打开确认框时的暂停列表为准。</p>}
        {!connected && <p className="queue-input-edit-error" role="alert">本机内核未连接，恢复连接后才能撤回。</p>}
        <div className="dialog-actions">
          {batch?.mode === "remove"
            ? <button type="button" className="secondary-button" disabled={batchStopping} onClick={stopBatch}>{batchStopping ? "正在停止…" : "停止剩余"}</button>
            : <button type="button" className="secondary-button" disabled={removeBusy} onClick={closeRemoveAll}>取消</button>}
          <button type="button" className="solid-button danger-button" disabled={removeBusy || batch !== null || !connected}
            onClick={() => { void removeAll(); }}>{batch?.mode === "remove" ? `正在撤回…（${formatCount(batch.done)}/${formatCount(batch.total)}）` : `确认撤回 ${formatCount(removeTargets.length)} 条`}</button>
        </div>
      </div>
    </ModalSurface>}
  </>;
}
