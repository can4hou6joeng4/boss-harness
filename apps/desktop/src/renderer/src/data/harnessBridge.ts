/**
 * 内核桥接：映射真实协议数据；示例模式由 App 显式选择。
 *
 * 这里只做「协议 → 界面数据模型」的映射，不放任何业务规则；
 * 组件仍然只依赖 mockData 里的类型，因此离线开发体验不受影响。
 */
import {
  ClientMethods,
  type InitializeResponse,
  type ApprovalState,
  type ThreadItem,
  type ThreadListResponse,
  type ThreadReadResponse,
  type ThreadDeleteResponse,
  type ThreadSummary,
  type ThreadStartResponse,
  type ThreadModelSetResponse,
  type ThreadNameSetResponse,
  type ThreadArchiveResponse,
  type ThreadReasoningReadResponse,
  type ThreadReasoningSetResponse,
  type TurnInterruptResponse,
  type TurnContinuationReadParams,
  type TurnContinuationReadResponse,
  type TurnContinueParams,
  type TurnContinueResponse,
  type RecoveryListResponse,
  type TurnStartResponse,
  type TurnAutoCompactionOverride,
  type AutoCompactionSetParams,
  type AutoCompactionSetResponse,
  type TurnSteerParams,
  type QueueAddParams,
  type QueueSteerParams,
  type QueueItem,
  type QueueItemResponse,
  type QueueListResponse,
  type ModelListResponse,
  type SkillDescriptor,
  type SkillListResponse,
  type SkillProblem,
  type SkillCreateResponse,
  type SkillDeleteResponse,
  type SkillWriteResponse,
  type SkillReadResponse,
  type ToolListResponse,
  type ConnectionReport,
  type ConnectionTarget,
  type ConfigReadResponse,
  type RuntimeResourcesReadResponse,
  type RequestSnapshotDeleteParams,
  type RequestSnapshotDeleteResponse,
  type RequestSnapshotScanResponse,
  type ContextReadResponse,
  type ContextCompactPlan,
  type ContextCompactPlanParams,
  type ContextCompactStartParams,
  type ContextCompactJob,
  type ContextCompactAbortResponse,
  type ContextEditReadResponse,
  type ApprovalRespondResponse,
  type ApprovalListResponse,
  type ThreadBranchesListResponse,
  type ThreadBranchSummaryReadResponse,
  type ThreadLeafState,
  type ThreadLeafSetParams,
  type TurnListResponse,
  type ThreadUsageReadResponse,
  type ThreadSearchResponse,
  type TaskReadParams,
  type TaskReadResponse,
  type WorkspaceInstructionsText,
  type WorkspaceInstructionsWriteResponse,
  type StartupDiagnosis,
} from "@boss-harness/protocol";
import { codePointLength, formatRelativeTime, stripIpcErrorWrapper } from "@boss-harness/shared";
import { toolListWithinLimit, toolSummaryOf, uniqueToolNames, type ToolSummary } from "./toolCatalog";
import { throwIfHarnessRpcError } from "./harnessRpcErrors";
import { isQueueItem, queuePageOf, threadQueueCountsOf, type QueuePage } from "./queueMapping";
import { TURN_SKILL_PAGE_LIMIT, turnSkillPageOf } from "./turnSkills";
import { approvalDeadlineMs, mapPendingApprovals, type PendingApprovalList } from "./pendingApprovals";
import { readPagedItems } from "./pagedRead";
import { trackCursor } from "./cursorChain";
import { summaryTurnOf, threadSummaryOf, uniqueThreadIds } from "./threadList";
import { skillDescriptorOf, uniqueSkillIds } from "./skillCatalog";
import { modelDescriptorOf, uniqueModelKeys } from "./modelCatalog";
import { connectionReportOf } from "./connectionReport";
import { toolDurationMs } from "./toolTiming";
import { toolOutcomeBadge } from "./toolOutcome";
import {
  approvalConsequential, approvalDecision, itemContextEdit, itemResultRef, itemSource, itemText, itemToolName,
  isHarnessNotice, messageStatus, plainRecord, toolDisposition, toolExecutionState, toolStatus,
} from "./itemFields";
import type { MessageItem, SessionItem } from "./mockData";

export const HARNESS_PROJECT_ID = "proj-harness";
export const HARNESS_PROJECT_NAME = "本机会话（内核）";

interface HarnessBridge {
  request<T>(method: string, params?: unknown): Promise<T>;
  status(): Promise<HarnessStatus>;
  reconnect(): Promise<HarnessStatus>;
  onNotification(listener: (notification: unknown) => void): () => void;
}

export interface HarnessStatus {
  running: boolean;
  repoRoot: string;
  modelBridge?: { provider: string; model: string; driven: boolean; modelCallsDisabled?: boolean };
  /** 最近一次握手回执的内核版本；缺失或畸形时按未知处理。 */
  serverVersion?: string;
  /** 最近一次握手回执的协议版本；与桌面协议常量分开展示。 */
  protocolVersion?: string;
  capabilities?: InitializeResponse["capabilities"];
  error?: string;
  state?: string;
  generation?: number;
  /** 最近一次连接在握手完成前结束；状态读取失败时缺省。 */
  startupFailed?: boolean;
  /** 本次运行中内核曾经就绪。 */
  wasReady?: boolean;
  /** 已断开且自动恢复尚未用尽。 */
  willRetry?: boolean;
  /** 握手前失败后的本地自检结论；展示前经 `data/connectionNotice.ts` 校验。 */
  startupDiagnosis?: StartupDiagnosis;
}

export type SkillCatalogState = "unavailable" | "loading" | "ready" | "empty" | "error";

/** 工具目录状态：把「还没读到」「读取失败」和「确实没有工具」分开，界面不能把它们混为一谈。 */
export type ToolCatalogState = "unavailable" | "loading" | "ready" | "empty" | "error";

/** 线路字段会写入默认线路并在渲染期 `toLowerCase()`；与 `thread/list` 的线路契约同一上限。 */
const MODEL_BRIDGE_TEXT_LIMIT = 200;

/** 内核 initialize 回执的线路字段属于进程边界数据：畸形时按缺失处理，连接与其余状态保留。 */
function modelBridgeOf(value: unknown): HarnessStatus["modelBridge"] | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const record = value as Record<string, unknown>;
  const provider = record.provider;
  const model = record.model;
  if (typeof provider !== "string" || codePointLength(provider) > MODEL_BRIDGE_TEXT_LIMIT) return undefined;
  if (typeof model !== "string" || codePointLength(model) > MODEL_BRIDGE_TEXT_LIMIT) return undefined;
  if (typeof record.driven !== "boolean") return undefined;
  const modelCallsDisabled = record.modelCallsDisabled;
  return { provider, model, driven: record.driven,
    ...(typeof modelCallsDisabled === "boolean" ? { modelCallsDisabled } : {}) };
}

/** 握手回执的版本字段会进入关于页与诊断文本：只接受有限长度的非空字符串，畸形值按缺失处理。 */
function versionTextOf(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  return trimmed && codePointLength(trimmed) <= MODEL_BRIDGE_TEXT_LIMIT ? trimmed : undefined;
}

/** 校验状态回执的基本形状；`running` 是判断连接状态的唯一依据，不能是字符串或数字。 */
function statusOf(value: unknown): HarnessStatus | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  if (typeof record.running !== "boolean") return null;
  const serverVersion = versionTextOf(record.serverVersion);
  const protocolVersion = versionTextOf(record.protocolVersion);
  return { ...(value as HarnessStatus), modelBridge: modelBridgeOf(record.modelBridge), serverVersion, protocolVersion };
}

/** 内核状态。读取失败保留真实原因，调用方要据此提示，而不是把查询失败静默当成「未运行」。 */
export async function harnessStatus(): Promise<HarnessStatus | null> {
  const api = bridge();
  if (!api) return null;
  try {
    const status = statusOf(await api.status());
    return status ?? { running: false, repoRoot: "", error: "内核状态回执无法识别。请稍后重试或重新连接。" };
  }
  catch (cause) { return { running: false, repoRoot: "", error: `内核状态读取失败：${harnessErrorText(cause)}。请稍后重试或重新连接。` }; }
}

function bridge(): HarnessBridge | null {
  if (typeof window === "undefined") return null;
  return window.boss ?? null;
}

/** 内核明确拒绝（已解析为 RPC 错误）；断连、IPC 或回执不可读不带该标记。 */
export function isHarnessRpcRejection(error: unknown): boolean {
  return Boolean(error && typeof error === "object" && (error as { rpcError?: unknown }).rpcError === true);
}

/** 渲染层展示用的内核错误文案上限（Unicode 码点）。 */
const HARNESS_ERROR_TEXT_LIMIT = 300;
const UNSAFE_ERROR_TEXT = /[\p{Cc}\p{Cf}]/gu;

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

/** 渲染层展示用的内核错误文案：保留 RPC 错误码与可选原因码，其余回退为通用描述。 */
export function harnessErrorText(error: unknown): string {
  const value = error && typeof error === "object"
    ? error as { rpcError?: unknown; code?: unknown; message?: unknown; data?: unknown } : null;
  const data = value?.data && typeof value.data === "object" ? value.data as Record<string, unknown> : null;
  const raw = typeof value?.message === "string" && value.message.trim() ? value.message : "";
  // 未被主进程保留为 RPC 错误的方法只留下 Electron 拼接后的消息；去掉包装前缀再展示。
  const stripped = raw ? stripIpcErrorWrapper(raw) : "";
  const message = raw
    ? (codePointLength(stripped) > HARNESS_ERROR_TEXT_LIMIT ? sliceCodePoints(stripped, HARNESS_ERROR_TEXT_LIMIT) : stripped)
    : "无法读取本地内核响应";
  if (value?.rpcError === true && typeof value.code === "number") {
    return `${message}（内核 ${value.code}${typeof data?.code === "string" ? ` / ${data.code}` : ""}）`.replace(UNSAFE_ERROR_TEXT, " ");
  }
  return message.replace(UNSAFE_ERROR_TEXT, " ");
}

function contextRequest<T>(method: string, params: unknown): Promise<T> {
  const api = bridge();
  if (!api) return Promise.reject(new Error("本地 Harness 未连接"));
  return api.request<unknown>(method, params).then(response => throwIfHarnessRpcError(response) as T);
}

export const readContext = (threadId: string): Promise<ContextReadResponse> => contextRequest(ClientMethods.contextRead, { threadId });
export const planContextCompaction = (params: ContextCompactPlanParams): Promise<ContextCompactPlan> => contextRequest(ClientMethods.contextCompactPlan, params);
export const startContextCompaction = (params: ContextCompactStartParams): Promise<ContextCompactJob> => contextRequest(ClientMethods.contextCompactStart, params);
export const readContextCompaction = (jobId: string): Promise<ContextCompactJob> => contextRequest(ClientMethods.contextCompactRead, { jobId });
export const abortContextCompaction = (jobId: string): Promise<ContextCompactAbortResponse> => contextRequest(ClientMethods.contextCompactAbort, { jobId });
export const readContextEdit = (threadId: string, itemId: string): Promise<ContextEditReadResponse> =>
  contextRequest(ClientMethods.contextEditRead, { threadId, itemId });
export const writeContextEdit = (params: { threadId: string; itemId: string; sourceDigest: string; replacementText: string | null }): Promise<ContextEditReadResponse> =>
  contextRequest(ClientMethods.contextEdit, params);

/** 工作区常驻说明：仅在内核声明 workspaceInstructionsEdit 后调用；保存固定写入首选路径。 */
export const readWorkspaceInstructions = (): Promise<WorkspaceInstructionsText> =>
  contextRequest(ClientMethods.contextInstructionsRead, {});
export const writeWorkspaceInstructions = (content: string, expectedDigest: string | null): Promise<WorkspaceInstructionsWriteResponse> =>
  contextRequest(ClientMethods.contextInstructionsWrite, { content, expectedDigest });

/** 会话内分支：仅在内核声明 sessionLeaf / sessionBranchTree / sessionBranchViews 后调用；错误保留内核错误码。 */
export const listThreadBranches = (threadId: string, cursor?: string | null): Promise<ThreadBranchesListResponse> =>
  contextRequest(ClientMethods.threadBranchesList, cursor ? { threadId, cursor, limit: 200 } : { threadId, limit: 200 });
export const setThreadLeaf = (params: ThreadLeafSetParams): Promise<ThreadLeafState> => contextRequest(ClientMethods.threadLeafSet, params);
/** 被放弃分支摘要正文；仅在内核声明 sessionBranchSummaryRead 后调用。 */
export const readBranchSummary = (threadId: string, entryId: string): Promise<ThreadBranchSummaryReadResponse> =>
  contextRequest(ClientMethods.threadBranchSummaryRead, { threadId, entryId });
/** 会话用量：仅在内核声明 threadUsage 后调用；只读，错误保留内核错误码。 */
export const readThreadUsage = (threadId: string, view: "log" | "branch", cursor?: string | null): Promise<ThreadUsageReadResponse> =>
  contextRequest(ClientMethods.threadUsageRead, cursor ? { threadId, view, cursor, limit: 200 } : { threadId, view, limit: 200 });
/** 跨会话消息搜索：仅在内核声明 threadSearch 后调用；只读、有界。 */
export const searchThreadMessages = (query: string, limit = 20, includeArchived = false): Promise<ThreadSearchResponse> =>
  contextRequest(ClientMethods.threadSearch, includeArchived ? { query, limit, includeArchived } : { query, limit });
/** 持久任务只读核对：仅使用既有 task/read；不会恢复、重放或取消任务。 */
export async function readTaskStatus(params: TaskReadParams): Promise<TaskReadResponse> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  return contextRequest<TaskReadResponse>(ClientMethods.taskRead, params);
}
/** 当前会话的回合列表；内核声明 sessionBranchViews 时传 view=branch，与消息视图保持一致。 */
export const listBranchTurns = (threadId: string, cursor?: string | null, view: "branch" | "log" = "branch"): Promise<TurnListResponse> =>
  contextRequest(ClientMethods.threadTurnsList, cursor ? { threadId, view, cursor, limit: 200 } : { threadId, view, limit: 200 });

/**
 * 读取当前会话全部回合的技能映射。
 * `thread/resume` 固定 excludeTurns，快照里没有 turns；历史用户消息的技能标签只能从回合列表补齐。
 * 分页与游标都校验，页数有上限；失败由调用方按「标签不可用」处理，不影响会话内容。
 */
export async function readTurnSkillIds(threadId: string, view: "branch" | "log"): Promise<Record<string, string[]>> {
  const skills: Record<string, string[]> = {};
  let cursor: string | null = null;
  const seen = new Set<string>();
  for (let pages = 0; pages < TURN_SKILL_PAGE_LIMIT; pages += 1) {
    const page = turnSkillPageOf(await listBranchTurns(threadId, cursor, view));
    if (!page) throw new Error("回合列表响应无法识别");
    for (const [turnId, ids] of Object.entries(page.skills)) skills[turnId] = ids;
    if (page.nextCursor === null) return skills;
    trackCursor(seen, page.nextCursor, "回合列表");
    cursor = page.nextCursor;
  }
  throw new Error("回合列表分页过多");
}

/** 内核里的会话列表，映射成侧栏用的条目。读取失败时抛出，避免把空列表误当成「没有会话」。 */
export async function listThreads(archived = false): Promise<SessionItem[]> {
  if (!bridge()) return [];
  // 每页 200 条；上限 100 页（2 万条会话）。超过时明确失败，不返回可能缺项的侧栏列表。
  const { items: threads, truncated } = await readPagedItems<ThreadSummary>(
    "会话列表",
    async (cursor) => {
      const response = await contextRequest<ThreadListResponse>(
        ClientMethods.threadList,
        { archived, cursor, limit: 200 },
      );
      if (!response || !Array.isArray(response.threads)) throw new Error("会话列表响应格式无法识别");
      // 侧栏直接使用 id / title / updatedAt 与末回合字段；损坏条目会让去重、key 与操作目标失真。
      const threads = response.threads.map(threadSummaryOf);
      if (threads.some(thread => thread === null)) throw new Error("会话列表包含无法识别的条目");
      return { items: threads as ThreadSummary[], nextCursor: response.nextCursor ?? null };
    },
    100,
  );
  if (truncated) throw new Error("会话列表分页过多，未能完整读取");
  if (!uniqueThreadIds(threads)) throw new Error("会话列表包含重复会话");
  return threads.map((thread) => {
    const queue = threadQueueCountsOf(thread.queueActiveItems, thread.queueCounts);
    const turn = summaryTurnOf(thread);
    return {
      id: thread.id,
      title: thread.title,
      timeAgo: formatRelativeTime(thread.updatedAt),
      updatedAt: thread.updatedAt,
      status: turn?.status === "running" ? "running" as const
        : turn?.status === "interrupted" ? "interrupted" as const : "idle" as const,
      turnId: turn?.turnId,
      lastTurnStatus: turn?.status,
      lastTurnErrorCode: turn?.failureCode,
      taskResumePolicy: turn?.taskResumePolicy,
      queueActiveItems: queue.activeItems,
      queueCounts: queue.counts,
      toolPolicy: thread.toolPolicy ?? "approval",
      provider: thread.provider,
      model: thread.model,
      reasoningEffort: thread.reasoningEffort,
      projectId: HARNESS_PROJECT_ID,
      archived: thread.archived === true,
    };
  });
}

/** 归档会话：内核会同时暂停队列并让待审批项失效。回执不可读时保留内核错误码。 */
export async function archiveThread(threadId: string): Promise<void> {
  await setThreadArchived(threadId, true);
}

/** 恢复已归档会话；恢复后仍需重新发起回合，旧审批不会复活。 */
export async function unarchiveThread(threadId: string): Promise<void> {
  await setThreadArchived(threadId, false);
}

async function setThreadArchived(threadId: string, archived: boolean): Promise<void> {
  const method = archived ? ClientMethods.threadArchive : ClientMethods.threadUnarchive;
  // 归档 / 恢复在主进程保留结构化错误；必须解包后再校验回执，不能把错误封装当成畸形成功响应。
  const response = await contextRequest<ThreadArchiveResponse>(method, { threadId });
  if (!response?.thread || response.thread.id !== threadId || response.thread.archived !== archived) {
    throw new Error(archived ? "归档会话响应无法识别" : "恢复会话响应无法识别");
  }
}

/** 创建会话。失败不吞掉：调用方要用内核的真实原因提示，而不是把失败显示成无事发生。 */
export async function startThread(title: string, model?: string, provider?: string): Promise<SessionItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<ThreadStartResponse>(
    ClientMethods.threadStart,
    { title, provider, model, toolPolicy: "readOnly" },
  );
  const thread = threadSummaryOf(response?.thread);
  if (!thread) throw new Error("会话创建响应无法识别");
  return {
    id: thread.id,
    title: thread.title,
    timeAgo: formatRelativeTime(thread.updatedAt),
    updatedAt: thread.updatedAt,
    toolPolicy: thread.toolPolicy,
    provider: thread.provider,
    model: thread.model,
    reasoningEffort: thread.reasoningEffort,
    status: "idle",
    projectId: HARNESS_PROJECT_ID,
  };
}

/** 单条队列项响应：字段类型不符时给出可读原因，而不是让调用方渲染畸形条目。 */
function requireQueueItem(response: QueueItemResponse | null | undefined): QueueItem {
  if (!response || !isQueueItem(response.queueItem)) throw new Error("队列项响应无法识别");
  return response.queueItem;
}

export async function setThreadModel(threadId: string, provider: string, model: string): Promise<ThreadSummary> {
  const response = await contextRequest<ThreadModelSetResponse>(ClientMethods.threadModelSet, { threadId, provider, model });
  if (!response?.thread || typeof response.thread.id !== "string" || !response.thread.id) {
    throw new Error("模型设置响应无法识别");
  }
  return response.thread;
}

/** 重命名会话：写入内核标题并持久化，内核同时发出 `thread/renamed`。失败不吞掉：调用方提示真实原因。 */
export async function renameThread(threadId: string, name: string): Promise<ThreadSummary> {
  const response = await contextRequest<ThreadNameSetResponse>(ClientMethods.threadNameSet, { threadId, name });
  if (!response?.thread || response.thread.id !== threadId || typeof response.thread.title !== "string") {
    throw new Error("重命名响应无法识别");
  }
  return response.thread;
}

/** 删除会话。失败不吞掉：调用方按内核错误码区分「运行中被拒绝」「删除未完成」「已不存在」。 */
export async function deleteThread(threadId: string): Promise<void> {
  const response = await contextRequest<ThreadDeleteResponse>(ClientMethods.threadDelete, { threadId });
  if (!response || response.deleted !== true || response.threadId !== threadId) throw new Error("删除会话响应无法识别");
}

/** 发起回合。失败不吞掉：调用方要用真实原因提示，同时保留「回执未知」的谨慎处理。 */
export async function sendTurn(threadId: string, input: string, clientUserMessageId: string, model?: string, skillIds: string[] = [], autoCompaction?: TurnAutoCompactionOverride): Promise<TurnStartResponse> {
  // 不发送空对象：省略字段时内核沿用启动时的压缩策略。
  const response = await contextRequest<TurnStartResponse>(ClientMethods.turnStart, {
    threadId, input, clientUserMessageId, model, skillIds,
    ...(autoCompaction ? { autoCompaction } : {}),
  });
  if (!response || typeof response.turnId !== "string" || !response.turnId) throw new Error("回合响应无法识别");
  return response;
}

export function readConfig(): Promise<ConfigReadResponse> {
  return contextRequest(ClientMethods.configRead, {});
}

/** 运行中与收尾中的回合、摘要 owner 及容量等待者；只读快照。 */
export function readRuntimeResources(): Promise<RuntimeResourcesReadResponse> {
  return contextRequest(ClientMethods.runtimeResourcesRead, {});
}

/** 只读扫描请求快照目录并读取容量；不清理任何文件。 */
export function readRequestSnapshots(): Promise<RequestSnapshotScanResponse> {
  return contextRequest(ClientMethods.requestSnapshotsRead, {});
}

/** 仅在用户显式勾选后调用；只接受扫描返回的 id 与扫描凭据。 */
export function deleteRequestSnapshots(params: RequestSnapshotDeleteParams): Promise<RequestSnapshotDeleteResponse> {
  return contextRequest(ClientMethods.requestSnapshotsDelete, params);
}

/** 仅内核声明 `autoCompactionConfig` 后调用；保存默认策略并立即在当前进程生效。 */
export function setAutoCompactionSettings(params: AutoCompactionSetParams): Promise<AutoCompactionSetResponse> {
  return contextRequest(ClientMethods.configAutoCompactionSet, params);
}

export function readTurnContinuation(params: TurnContinuationReadParams): Promise<TurnContinuationReadResponse> {
  return contextRequest(ClientMethods.turnContinuationRead, params);
}

export function continueTurn(params: TurnContinueParams): Promise<TurnContinueResponse> {
  return contextRequest(ClientMethods.turnContinue, params);
}

/** 只读待确认恢复清单；不接受参数，不会触发续接或模型请求。 */
export function recoveryList(): Promise<RecoveryListResponse> {
  return contextRequest(ClientMethods.recoveryList, undefined);
}

export async function readThreadReasoning(threadId: string): Promise<ThreadReasoningReadResponse> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  return api.request(ClientMethods.threadReasoningRead, { threadId });
}

export async function setThreadReasoning(threadId: string, effort: string | null): Promise<SessionItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<ThreadReasoningSetResponse>(ClientMethods.threadReasoningSet, { threadId, effort });
  const thread = threadSummaryOf(response?.thread);
  if (!thread) throw new Error("推理设置响应无法识别");
  const queue = threadQueueCountsOf(thread.queueActiveItems, thread.queueCounts);
  const turn = summaryTurnOf(thread);
  return { id: thread.id, title: thread.title, timeAgo: formatRelativeTime(thread.updatedAt),
    updatedAt: thread.updatedAt, status: turn?.status === "running" ? "running"
      : turn?.status === "interrupted" ? "interrupted" : "idle",
    turnId: turn?.turnId, lastTurnStatus: turn?.status,
    lastTurnErrorCode: turn?.failureCode,
    taskResumePolicy: turn?.taskResumePolicy,
    queueActiveItems: queue.activeItems, queueCounts: queue.counts,
    toolPolicy: thread.toolPolicy ?? "approval", model: thread.model,
    reasoningEffort: thread.reasoningEffort, projectId: HARNESS_PROJECT_ID };
}

/**
 * 中断界面正在展示的回合。返回内核的如实回报：没有在跑的回合时为 false。
 *
 * 携带 `turnId` 时内核只在它仍是活动回合时取消；该回合已被后续回合替代会以
 * `-32004` 明确拒绝，调用方据此区分「没有中断任何回合」与「回执未确认」。
 * 不知道回合 id 时退回只带线程，保持旧行为。
 */
export async function interruptTurn(threadId: string, turnId?: string): Promise<boolean> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await contextRequest<TurnInterruptResponse>(ClientMethods.turnInterrupt,
    turnId ? { threadId, turnId } : { threadId });
  if (!response || typeof response.interrupted !== "boolean") throw new Error("中断响应无法识别");
  return response.interrupted;
}

export async function steerTurn(params: TurnSteerParams): Promise<QueueItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await contextRequest<QueueItemResponse>(ClientMethods.turnSteer, params);
  return requireQueueItem(response);
}

export async function queueFollowUp(params: QueueAddParams): Promise<QueueItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await contextRequest<QueueItemResponse>(ClientMethods.queueAdd, params);
  return requireQueueItem(response);
}

/** 会话队列的当前投影。失败不吞掉：调用方要保留面板旧内容并明确提示，而不是当成「队列为空」。 */
export async function listQueue(threadId: string): Promise<QueuePage> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const page = queuePageOf(await api.request<QueueListResponse>(ClientMethods.queueList, { threadId }));
  if (!page) throw new Error("队列列表响应无法识别");
  return page;
}

/** 仅内核声明 `queueUpdate` 后调用；只改写仍在排队（queued）的正文。 */
export async function updateQueuedItem(threadId: string, queueId: string, input: string): Promise<QueueItem> {
  // 内核可能已持久化新正文；结构化拒绝与回执未知要由调用方分开处理。
  const response = await contextRequest<QueueItemResponse>(ClientMethods.queueUpdate, { threadId, queueId, input });
  return requireQueueItem(response);
}

/** 仅内核声明 `queueSteer` 后调用；把排队 follow-up 原子转为当前回合 steering。 */
export async function steerQueuedItem(params: QueueSteerParams): Promise<QueueItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await contextRequest<QueueItemResponse>(ClientMethods.queueSteer, params);
  return requireQueueItem(response);
}

export async function readQueueItem(threadId: string, queueId: string): Promise<QueueItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<QueueItemResponse>(ClientMethods.queueGet, { threadId, queueId });
  return requireQueueItem(response);
}

export async function removeQueuedItem(threadId: string, queueId: string): Promise<QueueItem> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await contextRequest<QueueItemResponse>(ClientMethods.queueRemove, { threadId, queueId });
  return requireQueueItem(response);
}

/** 审批应答的受理结果：accepted 表示内核已受理；rejected 表示内核明确不受理；unconfirmed 表示无法确认受理结果，不能据此断定没有送达。 */
export type ApprovalDelivery = "accepted" | "rejected" | "unconfirmed";
/** 送达结果与未确认时可展示的原因（已剥掉 IPC 前缀、附内核错误码）；code 为内核拒绝的原因码。 */
export interface ApprovalOutcome { delivery: ApprovalDelivery; reason?: string; code?: string }

/** 读取跨会话待审批项（不传 threadId，取内核顺序前 limit 条）及是否还有未返回的项。 */
export async function listPendingApprovals(limit = 100): Promise<PendingApprovalList> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<ApprovalListResponse>(ClientMethods.approvalList, { limit });
  return mapPendingApprovals(response, limit);
}

/** 回答一次工具审批。区分「内核明确不受理」与「结果尚未确认」，调用方据此显示核对提示。 */
export async function respondApproval(approvalId: string, approved: boolean): Promise<ApprovalOutcome> {
  const api = bridge();
  if (!api) return { delivery: "unconfirmed", reason: "本地 Harness 未连接" };
  try {
    const response = await contextRequest<ApprovalRespondResponse>(ClientMethods.approvalRespond, { approvalId, approved });
    // 回报不可读不等于内核拒绝：只有布尔值才代表明确受理或不受理。
    if (!response || typeof response.accepted !== "boolean") return { delivery: "unconfirmed", reason: "内核审批回执无法识别" };
    if (response.accepted) return { delivery: "accepted" };
    // 失效回执已经伴随持久化的 expired 决策：带上错误码，让调用方刷新会话。
    if (response.expired === true) return { delivery: "rejected", reason: "审批已失效，工具未执行", code: "APPROVAL_EXPIRED" };
    return { delivery: "rejected", reason: undefined };
  } catch (cause) {
    // contextRequest 解出的内核拒绝是明确不受理；其余断连、IPC 或解析失败只能说明结果未知。
    if (isHarnessRpcRejection(cause)) {
      const data = (cause as { data?: unknown }).data;
      const code = data && typeof data === "object" && typeof (data as { code?: unknown }).code === "string"
        ? (data as { code: string }).code : undefined;
      return { delivery: "rejected", reason: harnessErrorText(cause), ...(code ? { code } : {}) };
    }
    return { delivery: "unconfirmed", reason: harnessErrorText(cause) };
  }
}

export function toMessage(item: ThreadItem): MessageItem | null {
  // 条目 id 不是字符串时无法稳定引用；跳过而不是渲染无法定位的卡片。
  if (typeof item.id !== "string" || !item.id) return null;
  const turnId = itemText(item.turnId);
  const contextEdit = itemContextEdit(item.contextEdit);
  switch (item.kind) {
    case "userMessage":
      return { id: item.id, ...(turnId !== undefined ? { turnId } : {}), ...(contextEdit ? { contextEdit } : {}),
        role: "user", content: itemText(item.text) ?? "" };
    case "agentMessage": {
      const text = itemText(item.text);
      const thinking = itemText(item.thinking);
      const status = messageStatus(item.status);
      const harnessNotice = isHarnessNotice(status, item.revises, item.thinking, item.toolBatchId);
      return { id: item.id, ...(turnId !== undefined ? { turnId } : {}), ...(contextEdit ? { contextEdit } : {}),
        role: "agent", ...(status ? { status } : {}), ...(harnessNotice ? { harnessNotice: true } : {}),
        paragraphs: text ? [text] : [],
        ...(thinking ? { thinkingTime: "思考过程", thinkingContent: thinking } : {}) };
    }
    case "toolCall": {
      const approval = item.approval ? toApproval(item.approval) : undefined;
      const source = itemSource(item.source);
      const resultRef = itemResultRef(item.resultRef);
      const executionState = toolExecutionState(item.executionState);
      const disposition = toolDisposition(item.disposition);
      const status = toolStatus(item.status);
      const errorCode = itemText(item.errorCode);
      const recoveryAction = itemText(item.recoveryAction);
      const resultSummary = itemText(item.resultSummary);
      return {
        id: item.id,
        ...(turnId !== undefined ? { turnId } : {}),
        role: "agent",
        paragraphs: [],
        toolUse: {
          name: itemToolName(item.toolName),
          ...(source ? { source } : {}),
          ...(resultRef ? { resultRef } : {}),
          ...(executionState ? { executionState } : {}),
          ...(disposition ? { disposition } : {}),
          ...(status ? { status } : {}),
          ...(errorCode !== undefined ? { errorCode } : {}),
          ...(recoveryAction !== undefined ? { recoveryAction } : {}),
          durationMs: toolDurationMs(item.durationMs),
          output: item.result ? JSON.stringify(item.result, null, 2) : undefined,
          input: JSON.stringify(plainRecord(item.toolArguments) ?? {}, null, 2),
          result: resultSummary ?? (status === "running" ? toolOutcomeBadge(executionState, status, errorCode, disposition)?.label ?? "执行中" : status ?? ""),
        },
        ...(approval ? { approval } : {}),
      };
    }
    default:
      return null;
  }
}

/** 本机可用模型线路。读取失败不吞掉：调用方要保留旧选项并提示，而不是把失败显示成「没有可选模型」。 */
export async function configuredModels(): Promise<ModelListResponse["models"]> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<ModelListResponse>(ClientMethods.modelList);
  if (!response || !Array.isArray(response.models)) throw new Error("模型列表响应无法识别");
  // 输入区菜单按 provider / id 渲染并提交选择；损坏条目会让过滤与菜单项在渲染期抛错。
  const models = response.models.map(modelDescriptorOf);
  if (models.some(model => model === null)) throw new Error("模型列表包含无法识别的条目");
  const known = models as ModelListResponse["models"];
  if (!uniqueModelKeys(known)) throw new Error("模型列表包含重复线路");
  return known;
}

/** 工作区技能目录与生效来源。读取失败不吞掉：调用方要区分「没有技能」与「读取失败」。 */
export async function listSkills(): Promise<{ skills: SkillDescriptor[]; root: string | null; userRoot: string | null; problems: SkillProblem[]; skillsTruncated: boolean; problemsTruncated: boolean; candidatesTruncated: boolean }> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<SkillListResponse>(ClientMethods.skillsList);
  if (!response || !Array.isArray(response.skills)) throw new Error("技能目录响应无法识别");
  // 技能页按 id 选中并用 digest 校验读取 / 写入；损坏条目不能进入筛选与详情。
  const skills = response.skills.map(skillDescriptorOf);
  if (skills.some(skill => skill === null)) throw new Error("技能目录包含无法识别的条目");
  const known = skills as SkillDescriptor[];
  if (!uniqueSkillIds(known)) throw new Error("技能目录包含重复技能");
  // 旧内核不返回 root / userRoot / problems：按「未知来源、没有已知问题」处理，而不是猜。
  const problems = Array.isArray(response.problems)
    ? response.problems.filter(item => item && typeof item.id === "string" && typeof item.reason === "string"
      && codePointLength(item.id) > 0 && codePointLength(item.id) <= 200
      && codePointLength(item.reason) > 0 && codePointLength(item.reason) <= 300)
    : [];
  // 截断标记只在内核明确返回 true 时生效；旧内核视为清单完整。
  return { skills: known, root: typeof response.root === "string" && response.root ? response.root : null,
    userRoot: typeof response.userRoot === "string" && response.userRoot ? response.userRoot : null, problems,
    skillsTruncated: response.skillsTruncated === true,
    problemsTruncated: response.problemsTruncated === true, candidatesTruncated: response.candidatesTruncated === true };
}

/** 单个技能正文：仅在内核声明 skillsRead 后调用；只读，不写入会话。 */
export const readSkill = (id: string): Promise<SkillReadResponse> =>
  contextRequest(ClientMethods.skillsRead, { id });

/** 新建技能：只创建不覆盖，写入内核当前生效的技能目录。 */
export const createSkill = (id: string, content: string): Promise<SkillCreateResponse> =>
  contextRequest(ClientMethods.skillsCreate, { id, content });

/** 修改已有技能：必须带上读取时的摘要，技能被外部修改时内核会拒绝。 */
export const writeSkill = (id: string, content: string, expectedDigest: string): Promise<SkillWriteResponse> =>
  contextRequest(ClientMethods.skillsWrite, { id, content, expectedDigest });

/** 删除技能：必须带读取摘要；技能目录含其他文件时内核会拒绝。 */
export const deleteSkill = (id: string, expectedDigest: string): Promise<SkillDeleteResponse> =>
  contextRequest(ClientMethods.skillsDelete, { id, expectedDigest });

/** 内核声明的工具清单。读取失败不吞掉：调用方要区分「没有工具」与「读取失败」。 */
export async function listTools(): Promise<ToolSummary[]> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<ToolListResponse>(ClientMethods.toolList);
  if (!response || !toolListWithinLimit(response.tools)) throw new Error("工具清单响应无法识别");
  const tools = response.tools.map(tool => toolSummaryOf(tool, true));
  if (tools.some(tool => tool === null)) throw new Error("工具清单包含无法识别的条目");
  const known = tools as ToolSummary[];
  if (!uniqueToolNames(known)) throw new Error("工具清单包含重复工具");
  return known;
}

export async function connectionReport(target?: ConnectionTarget): Promise<ConnectionReport> {
  const api = bridge();
  if (!api) throw new Error("本地 Harness 未连接");
  const response = await api.request<unknown>(target ? ClientMethods.connectionCheck : ClientMethods.connectionRead, target ? { target } : {});
  const report = connectionReportOf(response);
  if (!report) throw new Error("连接检查回执无法识别");
  return report;
}

/** 重连本地内核。返回真实状态与原因：调用方要据此提示，而不是把失败当作无事发生。 */
export async function reconnectHarness(): Promise<HarnessStatus> {
  const api = bridge();
  if (!api) return { running: false, repoRoot: "", error: "本地 Harness 未连接" };
  try { return await api.reconnect(); }
  catch (cause) { return { running: false, repoRoot: "", error: harnessErrorText(cause) }; }
}

/** 从指定回合分叉新会话。失败不吞掉：调用方要用真实原因提示，而不是猜「回合未结束」。 */
export async function forkThread(threadId: string, turnId: string): Promise<SessionItem> {
  // 分叉可能已提交；先解包 `__harnessRpcError`，再按回执形状判定成功或结果未确认。
  const response = await contextRequest<ThreadReadResponse>(ClientMethods.threadFork, { threadId, turnId });
  const thread = threadSummaryOf(response?.thread);
  if (!thread) throw new Error("分支响应无法识别");
  return { id: thread.id, title: thread.title, timeAgo: "刚刚", status: "idle", projectId: HARNESS_PROJECT_ID,
    toolPolicy: thread.toolPolicy ?? "approval", provider: thread.provider,
    model: thread.model, reasoningEffort: thread.reasoningEffort };
}

/**
 * 把内核的审批状态转成渲染层消息：协议里 `deadline` 是 Unix 秒，这里统一换算为毫秒。
 *
 * 高风险标记与实时审批卡共用同一判定：快照、裁决或完成通知里的标记缺省或畸形时，
 * 恢复出来的卡片仍按必须逐次确认展示，不会变成可记住。
 */
export function toApproval(state: ApprovalState): NonNullable<MessageItem["approval"]> {
  const value = plainRecord(state) ?? {};
  const deadline = approvalDeadlineMs(value.deadline);
  const decision = approvalDecision(value.decision);
  const paramsDigest = itemText(value.paramsDigest);
  return {
    ...(typeof value.approvalId === "string" ? { approvalId: value.approvalId } : {}),
    toolName: itemToolName(value.toolName),
    description: itemText(value.description) ?? "",
    params: plainRecord(value.params) ?? {},
    ...(paramsDigest ? { paramsDigest } : {}),
    consequential: approvalConsequential(value.consequential),
    ...(value.onlineDecision === false ? { onlineDecision: false } : {}),
    ...(decision !== undefined ? { decision } : {}),
    ...(deadline !== undefined ? { deadline } : {}),
  };
}
