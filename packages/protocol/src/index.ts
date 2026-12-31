/**
 * BOSS Harness 桌面端与 Harness 内核之间的协议定义。
 *
 * 形状参照 Codex 的 app-server 协议：JSON-RPC 2.0 帧 + 方法名用斜杠分层
 * （thread/start、turn/start、item/started 等），请求/响应按 id 关联，
 * 通知与客户端/服务端请求分开关联。此协议独立实现，不宣称兼容 Codex 私有字段。
 */

export const PROTOCOL_VERSION = "0.2.0";

/** 客户端接受的握手协议版本集合；与内核 `on_initialize` 的接受集合逐项一致。 */
export const SUPPORTED_PROTOCOL_VERSIONS: readonly string[] = ["0.1.0", PROTOCOL_VERSION];

/** 握手协议版本不兼容的结构化错误码，与内核的 `-32000` 同义。 */
export const PROTOCOL_VERSION_MISMATCH_CODE = -32020;

/* ---------- JSON-RPC 2.0 帧 ---------- */

export type JsonRpcId = string | number;

export interface JsonRpcRequest {
  jsonrpc: "2.0";
  id: JsonRpcId;
  method: string;
  params?: unknown;
}

export interface JsonRpcNotification {
  jsonrpc: "2.0";
  method: string;
  params?: unknown;
}

export interface JsonRpcError {
  code: number;
  message: string;
  data?: unknown;
}

export interface JsonRpcResponse {
  jsonrpc: "2.0";
  id: JsonRpcId;
  result?: unknown;
  error?: JsonRpcError;
}

export type JsonRpcMessage = JsonRpcRequest | JsonRpcNotification | JsonRpcResponse;

/* ---------- 握手 ---------- */

export interface ClientInfo {
  name: string;
  version: string;
}

export interface InitializeCapabilities {
  bidirectionalRequests?: boolean;
  /** 声明接收实验性 API 与字段。 */
  experimentalApi?: boolean;
  /** 按名屏蔽的通知方法，例如 "turn/completed"。 */
  optOutNotificationMethods?: string[];
  /** 客户端声明的扩展。 */
  extensions?: Record<string, unknown>;
}

export interface InitializeParams {
  protocolVersion?: string;
  clientInfo: ClientInfo;
  capabilities: InitializeCapabilities | null;
}

export interface InitializeResponse {
  serverName: string;
  serverVersion: string;
  protocolVersion: string;
  toolBridge: ToolBridgeStatus;
  modelBridge: {
    provider: string;
    model: string;
    driven: boolean;
    /** 与 `config/read` 的同名字段一致。显式 none 启动为 true，旧内核可以省略。 */
    modelCallsDisabled?: boolean;
    /** Anthropic 默认线路的思考选项，其余线路为 null。 */
    thinking?: Record<string, unknown> | null;
    /** Anthropic 默认线路的服务端回退配置，其余线路为 false。 */
    serverSideFallback?: boolean;
  };
  approval: { requiredTools: string[]; timeoutSeconds: number };
  capabilities?: { bidirectionalRequests: boolean; eventReplay: boolean; pagination: boolean;
    parallelThreads: boolean; durableApprovals?: boolean; explicitTurnContinuation?: boolean;
    sessionLeaf?: boolean; sessionBranchViews?: boolean; sessionBranchTree?: boolean;
    sessionBranchSummary?: boolean; threadUsage?: boolean; sessionModelSelection?: boolean;
    /** `view: "branch"` 可与 `snapshot: true` / `snapshotId` 同用（冻结分支快照）。 */
    sessionBranchSnapshots?: boolean;
    /** 可用 `thread/branchSummary/read` 读取被放弃分支摘要正文。 */
    sessionBranchSummaryRead?: boolean;
    /** 可用只读 `thread/export` 导出脱敏后的会话文本（Markdown / JSON / 自包含 HTML）。 */
    threadExport?: boolean;
    /** 可用只读 `thread/search` 在会话的消息正文中做有界搜索。 */
    threadSearch?: boolean;
    /** `thread/search` 接受 `includeArchived`，可把已归档会话纳入搜索。 */
    threadSearchArchived?: boolean;
    /** 可用 `context/instructions/read` / `context/instructions/write` 查看并保存工作区常驻说明。 */
    workspaceInstructionsEdit?: boolean;
    /** 可用只读 `skills/read` 查看单个工作区技能的 SKILL.md 正文（有界，不写入会话）。 */
    skillsRead?: boolean;
    /** 可用 `skills/create` 在当前生效技能目录新建 SKILL.md；只创建不覆盖。 */
    skillsCreate?: boolean;
    /** 可用 `skills/write` 按读取摘要修改已有技能；摘要变化时拒绝写入。 */
    skillsWrite?: boolean;
    /** 可用 `skills/delete` 按读取摘要删除技能；目录含其他文件时拒绝。 */
    skillsDelete?: boolean;
    /** 可用 `queue/update` 在投递前改写仍在排队的队列项正文。 */
    queueUpdate?: boolean;
    /** 可用 `queue/steer` 把排队中的后续消息原子转为当前回合的 steering。 */
    queueSteer?: boolean;
    /** `attachment/read` 接受 `cursor` / `limit` / `sha256`，按有界分段读取附件正文。 */
    attachmentReadPaging?: boolean;
    /** 可用 `config/autoCompaction/set` 持久化自动压缩默认策略。 */
    autoCompactionConfig?: boolean };
  eventCursor?: string;
}

/* ---------- 客户端请求方法 ---------- */

export const ClientMethods = {
  initialize: "initialize",
  initialized: "initialized",
  /** 不要求完成握手；调用后停止内核服务并返回 `{ "stopped": true }`，进程在 stdin 关闭后退出。 */
  shutdown: "shutdown",
  threadStart: "thread/start",
  threadList: "thread/list",
  threadRead: "thread/read",
  threadResume: "thread/resume",
  threadFork: "thread/fork",
  threadLeafRead: "thread/leaf/read",
  threadLeafSet: "thread/leaf/set",
  threadBranchesList: "thread/branches/list",
  threadBranchSummaryRead: "thread/branchSummary/read",
  threadUsageRead: "thread/usage/read",
  threadSearch: "thread/search",
  threadExport: "thread/export",
  threadArchive: "thread/archive",
  threadDelete: "thread/delete",
  threadUnarchive: "thread/unarchive",
  threadNameSet: "thread/name/set",
  threadModelSet: "thread/model/set",
  threadReasoningRead: "thread/reasoning/read",
  threadReasoningSet: "thread/reasoning/set",
  threadTurnsList: "thread/turns/list",
  threadItemsList: "thread/items/list",
  threadItemResultRead: "thread/item/result/read",
  threadItemContentRead: "thread/item/content/read",
  toolList: "tool/list",
  turnStart: "turn/start",
  turnInterrupt: "turn/interrupt",
  turnSteer: "turn/steer",
  turnRead: "turn/read",
  turnContinuationRead: "turn/continuation/read",
  turnContinue: "turn/continue",
  /** 只读列出因上次进程退出中断、待用户显式确认的会话；不自动续跑。 */
  recoveryList: "recovery/list",
  taskRead: "task/read",
  approvalList: "approval/list",
  approvalRespond: "approval/respond",
  eventList: "event/list",
  queueAdd: "queue/add",
  queueList: "queue/list",
  queueGet: "queue/get",
  queueUpdate: "queue/update",
  queueSteer: "queue/steer",
  queueRemove: "queue/remove",
  modelList: "model/list",
  configRead: "config/read",
  configAutoCompactionSet: "config/autoCompaction/set",
  runtimeResourcesRead: "runtime/resources/read",
  /** 只读扫描请求快照目录：有界候选 + 容量 + 一次性清理凭据；不暴露路径。 */
  requestSnapshotsRead: "storage/requestSnapshots/read",
  /** 按扫描凭据与宿主重新核对结果显式清理指定快照；只接受扫描返回的 id。 */
  requestSnapshotsDelete: "storage/requestSnapshots/delete",
  connectionRead: "connection/read",
  connectionCheck: "connection/check",
  /**
   * 平台扫码登录只允许宿主主进程调用：`complete` 携带官方登录态，
   * 不进入渲染层请求白名单，也不写会话或事件日志。
   */
  platformLoginStart: "platform/login/start",
  platformLoginRead: "platform/login/read",
  platformLoginComplete: "platform/login/complete",
  platformLoginCancel: "platform/login/cancel",
  skillsList: "skills/list",
  skillsRead: "skills/read",
  skillsCreate: "skills/create",
  skillsWrite: "skills/write",
  skillsDelete: "skills/delete",
  attachmentAdd: "attachment/add",
  attachmentRead: "attachment/read",
  contextRead: "context/read",
  contextCompactPlan: "context/compact/plan",
  contextCompactStart: "context/compact/start",
  contextCompactAbort: "context/compact/abort",
  contextCompactRead: "context/compact/read",
  contextCompact: "context/compact",
  contextEditRead: "context/edit/read",
  contextEdit: "context/edit",
  contextInstructionsRead: "context/instructions/read",
  contextInstructionsWrite: "context/instructions/write",
} as const;

export type ClientMethod = (typeof ClientMethods)[keyof typeof ClientMethods];

/* ---------- 服务端通知 ---------- */

export const ServerNotifications = {
  turnStarted: "turn/started",
  turnCompleted: "turn/completed",
  agentMessageDelta: "agentMessage/delta",
  agentThinkingDelta: "agentThinking/delta",
  itemStarted: "item/started",
  itemCompleted: "item/completed",
  toolCallStarted: "toolCall/started",
  toolCallExecuting: "toolCall/executing",
  toolCallCompleted: "toolCall/completed",
  approvalRequested: "approval/requested",
  approvalDecided: "approval/decided",
  threadUpdated: "thread/updated",
  sessionError: "session/error",
  harnessDisconnected: "harness/disconnected",
  connectionStatus: "harness/connectionStatus",
  threadCreated: "thread/created",
  threadLeafChanged: "thread/leafChanged",
  threadArchived: "thread/archived",
  threadDeleted: "thread/deleted",
  threadUnarchived: "thread/unarchived",
  threadRenamed: "thread/renamed",
  threadReasoningUpdated: "thread/reasoning/updated",
  threadModelUpdated: "thread/model/updated",
  queueUpdated: "queue/updated",
  turnSteeringApplied: "turn/steeringApplied",
  contextCompacted: "context/compacted",
  contextCompactionStarted: "context/compactionStarted",
  contextCompactionProgress: "context/compactionProgress",
  contextCompactionCompleted: "context/compactionCompleted",
  contextCompactionFailed: "context/compactionFailed",
  contextEdited: "context/edited",
  kernelHookError: "kernel/hookError",
  /** 仅在宿主注入事件观察 hook、且关闭期限仍有余量时发送；客户端不得依赖它判断进程已退出。 */
  kernelShutdown: "kernel/shutdown",
  modelRetryStarted: "model/retryStarted",
  modelRetryEnded: "model/retryEnded",
} as const;

export type ServerNotification =
  (typeof ServerNotifications)[keyof typeof ServerNotifications];

/** Sanitized provider facts attached to terminal model failures. */
export interface ProviderFailureInfo {
  provider: "openai" | "anthropic";
  source: "http_error" | "stream_error" | "transport_error";
  /** Harness classification; only CONTEXT_OVERFLOW permits context recovery. */
  code?: "CONTEXT_OVERFLOW";
  providerCode?: string;
  statusCode?: number;
  /** Adapter transient-failure classification, not permission to replay a turn. */
  retryable?: boolean;
  /** Sanitized cause category; raw exception details are never included. */
  transportCause?: "connect_timeout" | "read_timeout" | "write_timeout" | "pool_timeout"
    | "timeout" | "dns_error" | "tls_error" | "connect_error" | "read_error"
    | "write_error" | "protocol_error" | "connection_error" | "os_error" | "unknown";
  /** Portable allowlisted errno label, when available. */
  transportCode?: "ECONNABORTED" | "ECONNREFUSED" | "ECONNRESET" | "EHOSTUNREACH"
    | "ENETUNREACH" | "ETIMEDOUT" | "EPIPE" | "EAI_AGAIN" | "EAI_NONAME";
}

/**
 * 模型请求在首个输出前遇到瞬时失败、即将退避重试（仅观测；不代表授权重放回合）。
 * 可选通知：旧客户端忽略即可，也可经 optOutNotificationMethods 屏蔽。
 */
export interface ModelRetryStartedNotification {
  threadId: string;
  turnId?: string | null;
  /** 即将发起的第几次尝试（从 2 起）。 */
  attempt: number;
  /** 本次请求的总尝试上限。 */
  maxAttempts: number;
  delayMs: number;
  /** 已脱敏的上一次失败说明。 */
  errorMessage: string;
}

/** 一段自动重试结束：成功产出首个事件，或最终失败 / 被取消。 */
export interface ModelRetryEndedNotification {
  threadId: string;
  turnId?: string | null;
  /** 最后一次发起的尝试序号。 */
  attempt: number;
  success: boolean;
  reason?: "error" | "aborted";
  finalError?: string;
}

export interface SessionErrorNotification {
  threadId?: string;
  turnId?: string;
  message: string;
  code?: string;
  recoveryAttempted?: boolean;
  outputObserved?: boolean;
  /** The host refused this request before provider dispatch. */
  requestRejected?: boolean;
  purpose?: "turn" | "compaction" | "connection_check";
  provider?: string;
  model?: string;
  requestIndex?: number;
  jobId?: string;
  /** Business request cap and exhausted count for TURN_ROUND_LIMIT. */
  maxModelRequests?: number;
  modelRequestCount?: number;
  errorInfo?: ProviderFailureInfo;
}

/* ---------- 领域模型：thread / turn / item ---------- */

export type ItemKind = "userMessage" | "agentMessage" | "toolCall" | "system";

/** 尚未形成回合的队列项分类计数；与 `queueActiveItems` 来自同一次状态归并。 */
export interface QueueStatusCounts {
  queued: number;
  delivering: number;
  paused: number;
}

export interface ThreadSummary {
  toolPolicy?: "readOnly" | "approval";
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  lastTurn?: Pick<TurnSummary, "turnId" | "status" | "taskPhase" | "taskPhaseStatus" | "taskAttempt" | "taskRestartLimit" | "taskRecoveryReason" | "taskResumePolicy" | "failureCode"> | null;
  /**
   * 仅切换过分支位置的会话携带：当前分支末回合，位于会话开头时为 null。
   * `lastTurn` 仍是日志中最后写入的回合；状态展示与继续入口应优先使用本字段。
   * 字段可能缺省：未切换过位置的会话没有它；由不带该字段的旧内核写入过的已分支会话，
   * 也要到下一次写入后才重新带上。缺省时按 `lastTurn` 处理。
   */
  branchLastTurn?: ThreadSummary["lastTurn"];
  sessionId?: string;
  projectId?: string | null;
  /** 历史会话写入超长 projectId 时，投影只保留前 200 字符并置为 true；原始会话头未改写。 */
  projectIdTruncated?: boolean;
  /** 历史会话写入超长标题时，投影只保留前 500 字符并置为 true；原始会话头未改写。 */
  titleTruncated?: boolean;
  provider?: string;
  model?: string;
  reasoningEffort?: string | null;
  cwd?: string;
  archived?: boolean;
  /** 尚未形成回合的队列项数量（排队、投递中、暂停）；旧内核不返回。 */
  queueActiveItems?: number;
  /** 同一批待处理项的分类数量；没有待处理项或旧内核不返回时缺省。 */
  queueCounts?: QueueStatusCounts;
  forkedFromId?: string;
  forkedFromTurnId?: string;
}

export interface ToolDisposition {
  delivery: "not_delivered" | "delivery_uncertain" | "unknown";
  retry: "safe" | "unsafe" | "unknown";
}

export interface ThreadItem {
  id: string;
  threadId: string;
  turnId?: string;
  clientUserMessageId?: string;
  queueId?: string;
  kind: ItemKind;
  text?: string;
  toolName?: string;
  toolCallId?: string;
  toolBatchId?: string;
  /** 流式模型输出修订的原条目 id；Harness 失败或阻断提示没有该字段。 */
  revises?: string;
  toolArguments?: Record<string, unknown>;
  cliArgv?: string[];
  cliSchemaVersion?: string;
  status?: "running" | "completed" | "failed";
  thinking?: string;
  resultSummary?: string;
  source?: { ref: string; tool: string; queriedAt: string };
  errorCode?: string;
  recoveryAction?: string;
  /** 内核测量的工具执行耗时（毫秒）；只统计获准后实际派发到返回的时间，未执行或旧条目没有该字段。 */
  durationMs?: number;
  executionState?: "queued" | "pending_approval" | "approved" | "not_approved" | "executing" | "completed" | "failed" | "not_executed" | "outcome_unknown";
  /** 工具错误的投递与重试安全性；只由内核根据执行状态派生，旧条目可能没有。 */
  disposition?: ToolDisposition;
  result?: { ok: boolean; command: string; data: unknown; pagination?: Record<string, unknown> | null; error: unknown; hints: unknown };
  resultOmitted?: boolean;
  resultRef?: ToolResultReference;
  textOmitted?: boolean;
  textRef?: ItemContentReference;
  thinkingOmitted?: boolean;
  thinkingRef?: ItemContentReference;
  /** 需要用户批准的工具调用会带这个字段；界面据此渲染审批卡。 */
  approval?: ApprovalState;
  contextEdit?: { entryId: string; excluded: boolean };
}

export interface ContextEditReadResponse {
  threadId: string;
  itemId: string;
  sourceDigest: string;
  originalText: string;
  currentText: string | null;
  excluded: boolean;
  canEdit: boolean;
  reason?: string | null;
}

/** Reference to canonical JSON in a durable tool item, independent of model text. */
export interface ToolResultReference {
  threadId: string;
  itemId: string;
  encoding: "json";
  sha256: string;
  byteLength: number;
  /** Unicode code points, not UTF-16 code units. */
  characterLength: number;
}

export interface ToolResultReadParams {
  threadId: string;
  itemId: string;
  sha256: string;
  cursor?: string;
  /** Default 16384, maximum 32768 Unicode code points. */
  limit?: number;
}

export interface ToolResultReadResponse {
  text: string;
  offset: number;
  nextCursor: string | null;
  resultRef: ToolResultReference;
}

export interface ItemContentReference {
  threadId: string;
  itemId: string;
  part: "text" | "thinking";
  encoding: "text";
  sha256: string;
  byteLength: number;
  /** Unicode code points, not UTF-16 code units. */
  characterLength: number;
  /** Reads must use the same frozen snapshot as this reference. */
  snapshotId?: string;
}

export interface ItemContentReadParams {
  threadId: string;
  itemId: string;
  part: ItemContentReference["part"];
  sha256: string;
  cursor?: string;
  /** Default 16384, maximum 32768 Unicode code points. */
  limit?: number;
  snapshotId?: string;
}

export interface ItemContentReadResponse {
  text: string;
  offset: number;
  nextCursor: string | null;
  contentRef: ItemContentReference;
}

/** 一次工具审批的状态。`decision` 缺席表示还在等用户决定。 */
export interface ApprovalState {
  approvalId: string;
  toolName: string;
  /** 给用户看的一句话说明。 */
  description: string;
  params: Record<string, unknown>;
  /** 工具调用参数的稳定摘要；用于限定「本次会话记住选择」只覆盖完全相同的调用。 */
  paramsDigest?: string;
  /** 出站操作必须显式批准；只读操作可为 false。 */
  consequential: boolean;
  decision?: "approve" | "deny" | "expired" | "cancelled" | "unavailable";
  /** 等待截止时间，Unix epoch 秒；桌面渲染时换算为毫秒。 */
  deadline?: number;
  /** false 表示当前通道不支持在线裁决；缺省或 true 表示可通过审批回路在线裁决。 */
  onlineDecision?: boolean;
}

export interface ThreadStartParams {
  toolPolicy?: "readOnly" | "approval";
  title?: string;
  projectId?: string;
  provider?: string;
  /** Persisted session selection; must match a model/list entry for this provider. */
  model?: string;
}

export interface ThreadStartResponse {
  thread: ThreadSummary;
}

export interface ThreadReasoningSetParams {
  threadId: string;
  /** Null restores the configured provider default. */
  effort: string | null;
}
export interface ThreadReasoningSetResponse { thread: ThreadSummary }
export interface ThreadModelSetParams {
  threadId: string;
  provider: string;
  model: string;
}
export interface ThreadModelSetResponse { thread: ThreadSummary }
export interface ThreadNameSetParams {
  threadId: string;
  name: string;
}
/** 重命名返回内核持久化后的线程摘要；`thread.title` 为规范化后的标题。 */
export interface ThreadNameSetResponse { thread: ThreadSummary }
/** 归档/恢复都返回内核当前线程摘要，`thread.archived` 即操作后的状态。 */
export interface ThreadArchiveResponse { thread: ThreadSummary }
export interface ThreadReasoningReadResponse {
  threadId: string;
  model: string;
  effort: string | null;
  configuredEffort: string | null;
  supported: boolean;
  /** Retained summary ownership may temporarily restrict the available levels. */
  summaryActive: boolean;
  availableEfforts: string[];
  capabilitySource: string;
  capabilityIsEstimate: boolean;
}

export interface ThreadListResponse {
  threads: ThreadSummary[];
  nextCursor?: string | null;
}

export interface ThreadReadParams {
  threadId: string;
  excludeTurns?: boolean;
  snapshot?: boolean;
  /**
   * 仅在 `capabilities.sessionBranchViews` 为真时可用。`branch` 与 `snapshot` 同用需
   * `capabilities.sessionBranchSnapshots`：快照绑定视图与当时的 leaf 记录，分页须带同一 `view`；
   * leaf 移动后旧分支快照的分页与内容读取返回 -32011 `SNAPSHOT_LEAF_CHANGED`，需重新 resume。
   */
  view?: ThreadReadView;
}

/** `log`（默认）展示完整日志；`branch` 按当前 leaf 分支投影。 */
export type ThreadReadView = "log" | "branch";

export interface ThreadReadResponse {
  thread: ThreadSummary;
  items: ThreadItem[];
  turns?: TurnSummary[] | null;
  activeTurnId?: string | null;
  eventCursor?: string;
  queue?: QueueItem[];
  /** Durable queue count; `queue` is a bounded projection when it is smaller. */
  queueTotalItems?: number;
  /** Durable count of queued / delivering / paused items; independent of the bounded projection. */
  queueActiveItems?: number;
  /** Durable queued / delivering / paused breakdown; independent of the bounded projection. */
  queueCounts?: QueueStatusCounts;
  queueTruncated?: boolean;
  /** Count of unreadable durable queue rows excluded from `queue`; their contents are never returned. */
  queueSkippedItems?: number;
  snapshotId?: string;
  itemCount?: number;
  view?: "branch";
  branch?: ThreadLeafState;
}

export interface ThreadDeleteParams {
  threadId: string;
}

export interface ThreadDeleteResponse {
  threadId: string;
  deleted: true;
}

export interface ThreadDeletedNotification {
  deletedThreadId: string;
  eventId: string;
  eventCursor: string;
}

/** 内核允许清单中的工具；写操作需要逐次批准。 */
export interface ToolAnnotations {
  readOnlyHint: boolean;
  destructiveHint: boolean;
  idempotentHint: boolean;
  openWorldHint: boolean;
}

export interface ToolDescriptor {
  name: string;
  description: string;
  readOnly: boolean;
  requiresApproval: boolean;
  inputSchema: Record<string, unknown>;
  maxModelResultBytes?: number;
  /** 批次调度模式；任一 sequential 则整批串行。 */
  executionMode?: "sequential" | "parallel";
  /** MCP Tool 兼容标题；仅展示，旧内核可缺失。 */
  title?: string;
  /** MCP Tool 行为提示；仅展示，不参与权限或审批判定。 */
  annotations?: ToolAnnotations;
}

export interface ToolListResponse {
  tools: ToolDescriptor[];
}

/** 初始化时内核回报的工具桥状态。 */
export interface ToolBridgeStatus {
  available: boolean;
  binary: string;
  /** 二进制来源：explicit | env | sibling | path */
  binarySource: string;
  tools: string[];
}

export interface AutoCompactionPolicy {
  enabled: boolean;
  triggerPercent: number;
  keepRecentTokens: number;
  provider: string | null;
  model: string | null;
  effort: string | null;
}

export interface TurnAutoCompactionOverride {
  enabled: boolean;
  triggerPercent: number;
  keepRecentTokens: number;
}

export interface TurnStartParams {
  threadId: string;
  input: string;
  /** Per-thread identity shared by direct and follow-up submissions; retries retain the first input. */
  clientUserMessageId?: string;
  /** Per-turn model override on the session's persisted provider; does not change session metadata. */
  model?: string;
  /** 可选线路核对：显式值须与会话已选 provider 一致；缺省不核对，null 不是合法缺省。 */
  provider?: string;
  attachmentIds?: string[];
  skillIds?: string[];
  autoCompaction?: Partial<TurnAutoCompactionOverride>;
  /** Tightens the host cap for this turn only; integer from 1 to the configured maximum. */
  maxModelRequests?: number;
}

export interface TurnStartResponse {
  turnId: string;
  clientUserMessageId?: string;
  deduplicated?: boolean;
}

export type TurnContinuationBoundary = "user_input" | "completed_tool_batch";
export interface TurnContinuationReadParams {
  threadId: string;
  sourceTurnId: string;
}
export interface TurnContinuationReadResponse {
  threadId: string;
  sourceTurnId: string;
  eligible: boolean;
  boundary?: TurnContinuationBoundary;
  completedToolCalls?: number;
  reasonCode?: string;
  reason?: string;
  warning: string;
}
export interface TurnContinueParams extends TurnContinuationReadParams {
  continuationId: string;
}
export interface TurnContinueResponse {
  turnId: string;
  continuedFromTurnId: string;
  continuationId: string;
  deduplicated?: boolean;
}

export interface RecoveryCandidate {
  threadId: string;
  sourceTurnId: string;
  eligible: boolean;
  /** 恒为 false：清单永不自动续跑，续接只能由用户经 turn/continue 显式发起。 */
  autoResumeAllowed: boolean;
  title?: string;
  interruptedAt?: string;
  boundary?: TurnContinuationBoundary;
  completedToolCalls?: number;
  reasonCode?: string;
  reason?: string;
}
export interface RecoveryListResponse {
  bootId?: string;
  unstable: boolean;
  autoResumeAllowed: false;
  warning: string;
  candidates: RecoveryCandidate[];
  truncated: boolean;
  truncatedCount: number;
  decisions: Array<{ bootId: string; threadId: string; sourceTurnId: string;
    decision: "continued" | "rejected"; decidedAt: number; reasonCode?: string }>;
}

export type TurnStatus = "running" | "completed" | "interrupted" | "blocked" | "error";
export type TurnTaskPhase = "admission" | "prepare" | "model_request" | "tool_execution" | "finish";
export type TurnTaskResumePolicy = "manual" | "closed";

export interface ThreadUpdatedParams {
  threadId: string;
  turnId: string;
  status: Exclude<TurnStatus, "running">;
}

export interface TurnInterruptParams {
  threadId: string;
  /**
   * 发起停止时界面正在展示的回合；内核仅在它仍是活动回合时取消。
   * 缺省时取消该会话当前的活动回合（旧客户端行为）。
   */
  turnId?: string;
}

/** 中断请求的应答：`interrupted` 为 false 表示那一轮已经收尾，没有可中断的回合。 */
export interface TurnInterruptResponse {
  interrupted: boolean;
}

/** 服务端向客户端发起的审批请求。 */
export interface ApprovalRequestedParams {
  approvalId: string;
  threadId: string;
  turnId?: string;
  itemId: string;
  toolName: string;
  summary: string;
  /** 待执行的操作参数；用户得先看到自己在批准什么。 */
  params?: Record<string, unknown>;
  /** 出站操作必须显式批准；只读操作可为 false。 */
  consequential: boolean;
  /** 参数摘要；客户端记住选择后只对同工具同摘要的调用自动批准。 */
  paramsDigest?: string;
  deadline?: number;
  /** false 表示该事件只能由 `approval/respond` RPC 或其他路径裁决；缺省/true 可在线裁决。 */
  onlineDecision?: boolean;
}

export interface ApprovalRespondParams {
  approvalId: string;
  approved: boolean;
}

export interface ApprovalListParams { threadId?: string; limit?: number }
export interface PendingApproval {
  approvalId: string;
  threadId: string;
  turnId?: string;
  itemId: string;
  toolName: string;
  summary: string;
  /** 等待截止时间，Unix epoch 秒；桌面渲染时换算为毫秒。 */
  deadline: number;
  paramsDigest: string;
}
/** `truncated` 为真表示内核还有更早的待审批没有放入本次响应；旧内核不返回。 */
export interface ApprovalListResponse {
  approvals: PendingApproval[];
  truncated?: boolean;
  /** 按会话统计的全部待审批数量，不受 `approvals` 列表上限影响；旧内核缺省。 */
  threadCounts?: Record<string, number>;
}
/** 桌面进程内 IPC：点击审批系统通知后要定位的会话与条目；不经内核。 */
export interface ApprovalFocusTarget { threadId: string; itemId: string }
/** 桌面进程内 IPC：点击回合结束系统通知后要打开的会话；不经内核。 */
export interface ThreadFocusTarget { threadId: string }
/** 桌面进程内 IPC：测试系统通知的结果；`sent` 表示已请求系统展示。 */
export interface NotificationTestResult { sent: boolean; supported: boolean }
/** 桌面进程内 IPC：应用图标徽标是否被当前平台接受。 */
export interface BadgeCountResult { applied: boolean }
/** 桌面进程内 IPC：内核启动失败后本地自检的一项结论，字段取自 `boss-harness --check` 的固定输出。 */
export interface StartupCheckEntry {
  name: string;
  status: "ok" | "warning" | "error";
  code: string;
  message: string;
  hint: string;
}
/**
 * 桌面进程内 IPC：内核启动失败后的本地自检结论；不经内核 RPC。
 * `unavailable` 表示自检本身没有给出合规报告：解释器无法启动（spawn）、进程异常退出（exit）、
 * 超时（timeout）或输出不合规（invalid）。
 */
export type StartupDiagnosis =
  | { kind: "report"; ok: boolean; checks: StartupCheckEntry[]; version?: string; protocolVersion?: string; pythonVersion?: string; unicodeVersion?: string }
  | { kind: "unavailable"; reason: "spawn" | "exit" | "timeout" | "invalid" };
export type ApprovalRespondResponse =
  | { accepted: true }
  | {
      approvalId: string;
      approved: boolean;
      accepted: true;
      durable: true;
      executionPending: true;
    }
  | {
      approvalId: string;
      approved: boolean;
      accepted: true;
      executed: boolean;
      recovered: true;
      executionState: string;
      status: string;
    }
  | {
      approvalId: string;
      approved: false;
      accepted: false;
      expired: true;
      executed: false;
      executionState: "not_executed";
    };

export const ServerRequests = { toolRequestApproval: "item/tool/requestApproval" } as const;

export interface ToolApprovalResponse { approved: boolean }

export interface PageParams { cursor?: string | null; limit?: number }
export interface ThreadListParams extends PageParams { archived?: boolean; projectId?: string }
export interface TurnSummary {
  turnId: string;
  threadId: string;
  status: TurnStatus;
  model?: string;
  startedAt?: string;
  updatedAt?: string;
  maxModelRequests?: number;
  taskPhase?: TurnTaskPhase;
  taskPhaseStatus?: TurnStatus;
  taskAttempt?: number;
  taskRestartLimit?: number;
  taskRecoveryReason?: "processExit" | "terminalStateRecovered";
  taskResumePolicy?: TurnTaskResumePolicy;
  /** 该回合实际使用的自动压缩策略；旧记录可能没有此字段。 */
  compactionPolicy?: AutoCompactionPolicy;
  /** 该回合实际注入的技能 id（最多 10 项）；旧记录或旧内核可能没有此字段。 */
  skillIds?: string[];
  /** 回合以 error / blocked 结束时记录的原因码；旧记录或中断回合可能没有。 */
  failureCode?: string;
}
export interface TurnListResponse { turns: TurnSummary[]; nextCursor: string | null;
  view?: "branch"; branch?: ThreadLeafState }
export interface ItemListResponse { items: ThreadItem[]; nextCursor: string | null }

export interface DurableEvent {
  method: string;
  params: Record<string, unknown> & { eventCursor: string; eventId: string; threadId?: string; turnId?: string };
}
export interface EventListResponse { events: DurableEvent[]; nextCursor: string; hasMore: boolean }

export interface ThreadSearchMatch {
  threadId: string;
  threadTitle: string;
  itemId: string;
  role: "user" | "agent" | "tool";
  /** 命中位置前后约 40 字符的片段，已折叠空白并截断。 */
  snippet: string;
  /**
   * 仅切换过分支位置的会话携带：命中是否位于当前分支。会话区按当前分支视图展示，
   * 为 false 时打开会话无法定位到该消息。缺省表示会话未切换过位置或分支无法投影。
   */
  onBranch?: boolean;
}
export interface ThreadSearchParams {
  query: string;
  limit?: number;
  /** 为真时同时搜索已归档会话；旧内核不声明 `threadSearchArchived` 时应省略。 */
  includeArchived?: boolean;
}
export interface ThreadSearchResponse {
  query: string;
  matches: ThreadSearchMatch[];
  /** 会话数或文本预算耗尽、会话无法读取或超大会话被跳过、单条文本被截断，或确有未返回的命中时为真；恰好等于展示上限且所有会话可读的完整结果为假。 */
  truncated: boolean;
}

export interface QueueItem {
  id: string;
  kind: "steering" | "followUp";
  input: string;
  status: "queued" | "delivering" | "delivered" | "paused" | "cancelled";
  expectedTurnId?: string | null;
  clientUserMessageId?: string | null;
  /** Skills loaded for this queued follow-up; applied when it becomes a turn. */
  skillIds?: string[];
  /**
   * Per-turn auto-compaction override applied when this follow-up becomes a turn.
   * Omitted fields inherit the kernel defaults in effect at delivery.
   */
  autoCompaction?: Partial<TurnAutoCompactionOverride>;
  failureCode?: "TURN_START_FAILED";
  /** 内核记录的可识别暂停来源；缺少时按未知原因展示，不推测。 */
  pausedReason?: "COMPACTION_FAILED" | "THREAD_ARCHIVED" | "TURN_NOT_COMPLETED";
  executionStarted?: false;
  turnId?: string;
  inputPersisted?: boolean;
  /** Receipt linked to an existing request; delivery does not imply turn success. */
  deduplicated?: boolean;
  /** List/session reads clip long inputs; read the full item with queue/get before acting on it. */
  inputTruncated?: boolean;
}
export interface TurnSteerParams {
  threadId: string;
  expectedTurnId: string;
  input: string;
  clientUserMessageId?: string;
}
export interface QueueAddParams {
  threadId: string;
  input: string;
  clientUserMessageId?: string;
  skillIds?: string[];
  /** Optional per-turn auto-compaction override for the delivered follow-up; omitted fields inherit the kernel defaults at delivery. */
  autoCompaction?: Partial<TurnAutoCompactionOverride>;
}
export interface QueueListResponse {
  items: QueueItem[];
  /** Durable item count; `items` is a bounded projection when it is smaller. */
  totalItems?: number;
  /** Durable count of queued / delivering / paused items; independent of `items`. */
  activeItems?: number;
  /** Durable queued / delivering / paused breakdown; independent of the bounded `items`. */
  counts?: QueueStatusCounts;
  truncated?: boolean;
  /** Count of unreadable durable queue rows excluded from `items`; their contents are never returned. */
  skippedItems?: number;
}
export interface QueueGetParams { threadId: string; queueId: string }
/** `queue/update`：仅改写仍在排队（`queued`）的正文；能力为 `queueUpdate`。 */
export interface QueueUpdateParams { threadId: string; queueId: string; input: string }
/** `queue/steer`：把排队中的 follow-up 原子转为当前回合的 steering；能力为 `queueSteer`。 */
export interface QueueSteerParams { threadId: string; queueId: string; expectedTurnId: string }
export interface QueueItemResponse { queueItem: QueueItem }

export type TaskKind = "turn" | "queue" | "compaction";
export type TaskOwnership = "root" | "resolved" | "unassigned" | "unresolved" | "conflict" | "independent";
export type TaskRecoveryPolicy = "process_owned" | "manual_review" | "queue_pending" | "closed";
export interface TaskLocator { kind: TaskKind; id: string }
export interface TaskRelation {
  relation: "input_queue" | "steering_input" | "queue_candidate" | "delivered_as" | "targets"
    | "turn_candidate" | "summary_child" | "summary_candidate" | "owner_turn";
  ownership: Extract<TaskOwnership, "resolved" | "unresolved" | "conflict">;
  task?: TaskLocator;
}
export interface TaskReadParams { threadId: string; kind: TaskKind; id: string }
export interface TaskReadTask {
  locator: TaskLocator;
  threadId: string;
  status: string;
  ownership: TaskOwnership;
  runtimeOwned: boolean;
  recoveryPolicy: TaskRecoveryPolicy;
  phase?: { name: TurnTaskPhase; status: TurnStatus; attempt: number; restartLimit: number; recoveryReason?: string };
  relations: TaskRelation[];
  relationsTruncated?: boolean;
  historyWindow?: { terminalCompactions: number; checkpointRelations: "durable" };
}
export interface TaskReadResponse { task: TaskReadTask }
export interface RuntimeResourceOwner {
  kind: "turn" | "manualCompaction" | "automaticCompaction";
  id: string;
  threadId: string;
  state: "active" | "cleanup";
  ageSeconds: number;
  cancelRequested: boolean;
  abortPending: boolean;
  phase: string | null;
  phaseStatus: string | null;
}

export interface RuntimeResourceWaiter {
  threadId: string;
  position: number;
  waitingSeconds: number;
}

export interface RuntimeResourcesReadResponse {
  turnCapacity: number;
  activeTurnCount: number;
  maxRetainedTurns: number;
  retainedTurnCount: number;
  ownerCount: number;
  owners: RuntimeResourceOwner[];
  ownersTruncated: boolean;
  waiterCount: number;
  waiters: RuntimeResourceWaiter[];
  waitersTruncated: boolean;
}

/** 请求快照目录容量读数；只含字节与对象计数，不暴露磁盘路径。 */
export interface RequestSnapshotUsage {
  bytes: number;
  objects: number;
  maxBytes: number;
  maxObjects: number;
  maxObjectBytes: number;
  remainingBytes: number;
  remainingObjects: number;
  full: boolean;
}

/** 宿主扫描到的一条请求快照候选；`protected` 为真时默认不勾选。 */
export interface RequestSnapshotCandidate {
  id: string;
  bytes: number;
  ageSeconds: number;
  referencedThreadCount: number;
  referencedTurnCount: number;
  /** 被任一（含归档）会话条目引用，或会话引用扫描不完整；清理须逐项确认。 */
  protected: boolean;
}

/** `storage/requestSnapshots/read` 结果；扫描凭据有效期有限，过期须重新扫描。 */
export interface RequestSnapshotScanResponse {
  scanToken: string;
  scannedAt: number;
  expiresInSeconds: number;
  usage: RequestSnapshotUsage;
  candidateCount: number;
  candidates: RequestSnapshotCandidate[];
  candidatesTruncated: boolean;
  /** 存在无法读取的会话日志；此时全部候选按受保护处理。 */
  referenceScanIncomplete: boolean;
}

/** `storage/requestSnapshots/delete`：仅接受宿主扫描返回的 id。 */
export interface RequestSnapshotDeleteParams {
  scanToken: string;
  ids: string[];
  /** 用户逐项显式确认清理的受保护候选；省略时受保护项一律跳过。 */
  confirmedReferencedIds?: string[];
}

export type RequestSnapshotSkipReason =
  | "not_in_scan"
  | "missing"
  | "unreadable"
  | "not_regular_file"
  | "changed"
  | "reference_changed"
  | "referenced_unconfirmed"
  | "unlink_failed";

export interface RequestSnapshotSkipped {
  id: string;
  reason: RequestSnapshotSkipReason;
}

export interface RequestSnapshotDeleteResponse {
  deletedIds: string[];
  freedBytes: number;
  skipped: RequestSnapshotSkipped[];
  usage: RequestSnapshotUsage;
}

export type SteeringMode = "all" | "one-at-a-time";

/** `config/read` result; fields are optional so older kernels remain readable. */
export interface ConfigReadResponse {
  protocolVersion?: string;
  workspace?: string;
  provider?: string;
  model?: string;
  maxOutputTokens?: number;
  parallelThreads?: number;
  maxRetainedTurns?: number;
  maxModelRequests?: number;
  /** Steering delivery per injection point; absent on kernels before 0.2.0 steering modes. */
  steeringMode?: SteeringMode;
  /** 进程以显式 none 启动、不构造任何模型传输时为 true；自动回退与真实默认线路为 false；旧内核不返回该字段。 */
  modelCallsDisabled?: boolean;
  maxAttachmentStorageBytes?: number;
  maxAttachmentStorageObjects?: number;
  modelCapabilities?: ModelCapabilities;
  toolBundleId?: string;
  /** 内核启动时解析的自动压缩策略；旧内核可能不返回。 */
  autoCompaction?: AutoCompactionPolicy;
  /** 自动压缩策略来源；旧内核可能不返回。 */
  autoCompactionSource?: AutoCompactionSource;
  approvalPolicy?: string;
  approvalTimeoutSeconds?: number;
  /** 无法建立索引的会话文件数量，没有时为 0；较早的内核只在存在时返回，缺失表示未报告。 */
  unreadableThreadCount?: number;
  /** 无法建立索引的会话 id，最多 20 个，没有时为空列表；较早的内核只在存在时返回。 */
  unreadableThreadIds?: string[];
}

/** `environment` 表示由 BOSS_HARNESS_COMPACTION 管理；`stored` 为状态目录配置；`default` 为内置默认；`explicit` 为调用方显式传入。 */
export type AutoCompactionSource = "environment" | "stored" | "default" | "explicit";
/** `config/autoCompaction/set`：只接受可持久化的三个字段，摘要线路仍由环境配置决定。 */
export interface AutoCompactionSetParams {
  enabled: boolean;
  triggerPercent: number;
  keepRecentTokens: number;
}
export interface AutoCompactionSetResponse {
  autoCompaction: AutoCompactionPolicy;
  autoCompactionSource: AutoCompactionSource;
}

export interface ModelCapabilities {
  contextWindow: number;
  maxOutputTokens: number;
  capabilitySource: string;
  capacityIsEstimate: boolean;
  reasoningEfforts?: string[];
}
export interface ModelDescriptor {
  id: string;
  provider: string;
  configured: boolean;
  available: boolean;
  capabilities?: ModelCapabilities;
}
export interface ModelListResponse { models: ModelDescriptor[]; source: "local-config" }
/** Read the active prepared request, or preview the next turn while idle. */
export interface ContextReadParams {
  threadId: string;
  model?: string;
  input?: string;
  skillIds?: string[];
  attachmentIds?: string[];
}
export interface ContextCompactPlanParams {
  threadId: string;
  /** Explicit boundary; mutually exclusive with keepRecentTokens. */
  throughTurnId?: string;
  /** Positive estimate target; defaults to 20000 when no boundary is supplied. */
  keepRecentTokens?: number;
}
export interface ContextCompactPlan {
  threadId: string;
  throughTurnId: string;
  sourceItemIds: string[];
  sourceDigest: string;
  sourceItemCount: number;
  firstItemId: string;
  lastItemId: string;
  digestVersion: 2;
  checkpointDigest: string | null;
  selection: "explicit" | "keepRecentTokens";
  keepRecentTokens: number | null;
  retainedItemCount: number;
  retainedTurnIds: string[];
  firstKeptItemId: string | null;
  estimatedRetainedTokens: number;
  retentionEstimateMethod?: string;
  retentionUsageApplied?: boolean;
  retentionUsageAnchorCount?: number;
}
export type ContextCompactionJobStatus = "running" | "completed" | "failed" | "cancelled";
export interface ContextCompactStartParams {
  threadId: string;
  throughTurnId?: string;
  keepRecentTokens?: number;
  sourceDigest?: string;
  /** 显式值须为最多 200 字符的非空模型 ID，不含空白；缺省继承启动时的摘要模型。 */
  model?: string;
}
export interface ContextCompactJob {
  jobId: string;
  threadId: string;
  throughTurnId: string;
  sourceDigest: string;
  status: ContextCompactionJobStatus;
  reason?: "threshold" | "budget" | "overflow";
  turnId?: string;
  code?: string;
  message?: string;
  result?: ContextReadResponse;
  modelRequestCount?: number;
  /** Unicode code points in the complete serialized summary source. */
  processedCharacters?: number;
  totalCharacters?: number;
  retainedItemCount?: number;
  firstKeptItemId?: string | null;
  estimatedRetainedTokens?: number;
  summaryProvider?: string;
  summaryModel?: string;
  summaryEffort?: string | null;
  requestRejected?: boolean;
  /** `branchSummary`：`thread/leaf/set` 的被放弃分支摘要任务；缺省为上下文压缩。 */
  kind?: "branchSummary";
  targetTurnId?: string | null;
  fromTurnId?: string;
  abandonedTurnIds?: string[];
}
export interface ContextCompactAbortResponse extends ContextCompactJob { aborted: boolean }
export interface ContextBudget {
  estimatedInputTokens: number;
  estimateMethod: string;
  contextWindow: number;
  outputReserve: number;
  inputBudget: number;
  messageCount: number;
  /** 输入构成估算；没有请求时的历史投影不返回该字段，应用用量校准时附 `usageBaseline`。 */
  breakdown?: { system: number; messages: number; tools: number; options: number; usageBaseline?: number };
  requestedOutputTokens: number;
  modelMaxOutputTokens: number;
  /** Effective provider effort at this request's preparation boundary. */
  reasoningEffort?: string | null;
  capabilitySource: string;
  capacityIsEstimate: boolean;
  withinBudget: boolean;
  model: string;
  provider: string;
  usageApplied: boolean;
  requestFingerprint?: string | null;
  usageAnchorTurnId?: string | null;
}
export interface ContextReadResponse extends ContextBudget {
  threadId: string;
  turnId?: string;
  requestSource: "active" | "preview" | "default";
  summaryAvailable?: boolean;
  checkpoint: (Record<string, unknown> & {
    summaryProvider?: string;
    summaryModel?: string;
    summaryEffort?: string | null;
    /** 摘要材料触发确定性投影时的投影规则版本；普通规模材料不返回。 */
    summaryProjectionVersion?: number;
    /** 摘要专用投影改写的条目数；仅实际裁剪时返回。 */
    summaryProjectionItemCount?: number;
    /** 投影前摘要材料字符数；仅实际裁剪时返回。 */
    summaryProjectionCharactersBefore?: number;
    /** 投影后摘要材料字符数；仅实际裁剪时返回。 */
    summaryProjectionCharactersAfter?: number;
  }) | null;
  /** 最近一条摘要检查点未生效的原因；此时完整原文已重新进入模型上下文。旧内核不返回。 */
  checkpointIssue?: string;
  usage: Record<string, unknown> | null;
  summaryUsage?: Record<string, unknown> | null;
  lastBudget?: ContextBudget & { turnId: string } | null;
  /** Active ownership is process-local; retained terminal jobs are reconstructed from durable events. Missing means an older service; null means no retained job. */
  compactionJob?: { jobId: string; status: ContextCompactionJobStatus; active: boolean } | null;
  /** 当前分支上已注入模型上下文的被放弃分支摘要；无则缺省。 */
  branchSummaries?: ContextBranchSummary[];
  /** 未通过校验、未注入模型上下文的被放弃分支摘要条目；损坏条目不会隐藏原始记录。旧内核不返回。 */
  branchSummaryIssues?: ContextBranchSummaryIssue[];
  /** 损坏条目总数；`branchSummaryIssues` 最多列出前 20 条。与 `branchSummaryIssues` 同时返回。 */
  branchSummaryIssueCount?: number;
  /** 工作区常驻说明的加载状态；旧内核不返回，文件不存在时为 null。 */
  workspaceInstructions?: WorkspaceInstructionsState | null;
  /** 系统提示规模与分段构成；只返回字节数，不返回正文。旧内核不返回。 */
  systemPromptInfo?: SystemPromptInfo;
}
/** `context/read.systemPromptInfo`：分段与实际的系统提示同源。 */
export interface SystemPromptInfo {
  bytes: number;
  /** 运行中的请求可能只有总数，不返回分段。 */
  sections?: SystemPromptSectionInfo[];
}
export interface SystemPromptSectionInfo {
  id: string;
  title: string;
  bytes: number;
}
/** `context/read.workspaceInstructions`：只描述读取结果，不返回文件正文。 */
export interface WorkspaceInstructionsState {
  path: string;
  status: "loaded" | "empty" | "too_large" | "unreadable";
  /** 实际字节数；超限或不可读时未知为 null。 */
  bytes: number | null;
  limitBytes: number;
}
/**
 * `context/instructions/read`：当前生效候选的有界正文。
 * 超限或无法解码时正文为空，状态与路径仍返回，便于就地覆盖修复。
 */
export interface WorkspaceInstructionsText {
  path: string;
  /** 保存时固定写入的首选路径；与 `path` 不同说明当前读取的是旧位置。 */
  pathPreferred: string;
  content: string;
  status: WorkspaceInstructionsState["status"];
  limitBytes: number;
  /** 文件实际字节数；空文件、超限或不可读时为 `null`。 */
  bytes: number | null;
  /** 原始文件字节的 SHA-256（64 位小写十六进制）；无文件、无法读取原始字节或超过摘要核对上限时为 `null`。 */
  digest: string | null;
}
/**
 * `context/instructions/write`：内容不超过 8 KiB。
 * `expectedDigest` 必须与当前原始文件摘要（64 位小写十六进制）一致；仅无候选文件时允许传 `null` 创建。
 * 摘要不一致时内核以 -32004 / `WORKSPACE_INSTRUCTIONS_CONFLICT` 拒绝，不覆盖文件。
 */
export interface WorkspaceInstructionsWriteParams {
  content: string;
  expectedDigest: string | null;
}
/** `context/instructions/write` 的结果：只描述保存后的文件，不返回正文。 */
export interface WorkspaceInstructionsWriteResponse {
  path: string;
  bytes: number;
  status: "loaded" | "empty";
  limitBytes: number;
  /** 写入后原始文件字节的 SHA-256（64 位小写十六进制）。 */
  digest: string;
}
export interface ContextBranchSummary {
  entryId: string;
  targetTurnId: string | null;
  fromTurnId: string | null;
  abandonedTurnIds: string[];
  summaryJobId: string | null;
  characters: number;
}
/** `context/read.branchSummaryIssues`：未生效的分支摘要条目与固定原因；旧内核不返回。 */
export interface ContextBranchSummaryIssue {
  /** 损坏条目的记录 id；记录本身缺少 id 时为空字符串。 */
  entryId: string;
  /** 固定中文原因。 */
  reason: string;
}
/** `thread/branchSummary/read`；仅在 `capabilities.sessionBranchSummaryRead` 为真时可用，只读当前分支上的摘要。 */
export interface ThreadBranchSummaryReadParams { threadId: string; entryId: string }
export interface ThreadBranchSummaryReadResponse extends ContextBranchSummary {
  threadId: string;
  /** 模型生成的摘要正文（最多 32000 字符）；不扩大操作授权。 */
  summary: string;
  origin: "model";
  label: string;
  commonTurnId: string | null;
  summaryProvider: string | null;
  summaryModel: string | null;
  sourceTextDigest: string | null;
  createdAt: string | null;
}
/** 分支快照失效 / 视图不符 / 摘要不存在时的 `error.data.code`（JSON-RPC code -32011）。 */
export type BranchReadErrorCode = "SNAPSHOT_LEAF_CHANGED" | "SNAPSHOT_VIEW_MISMATCH" | "BRANCH_SUMMARY_NOT_FOUND";
export type ConnectionTarget = "local" | "model" | "platform";
export interface ConnectionCheck {
  state: "unchecked" | "checking" | "ready" | "failed" | "blocked" | "disabled";
  summary: string;
  checkedAt?: string | null;
  code?: string | null;
  provider?: string;
  model?: string;
  authState?: string;
  binarySource?: string;
  browserSourcePolicy?: "inherit" | "auto" | "existing-browser" | "stored-cookie" | "httpx-only";
  requestRejected?: boolean;
}
export interface ConnectionReport { cli: ConnectionCheck; model: ConnectionCheck; platform: ConnectionCheck }
/** 桌面应用内模型配置的线路选择；inherit 表示沿用启动环境里的配置。 */
export type ModelProviderChoice = "inherit" | "openai" | "anthropic" | "none";
/**
 * 推理强度档位；空串表示由模型服务决定，`none` 表示模型不支持推理，二者语义不同。
 * 与内核 `capabilities.py` 的 `REASONING_EFFORTS` 同源，`check_protocol.py` 对照防漂移。
 */
export type ModelEffortChoice = "" | "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";
/** 内核 `REASONING_EFFORTS` 的协议侧运行时对照，不含「由服务决定」的空串。 */
export const MODEL_EFFORT_LEVELS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"] as const;
/** 单条线路的明文输入；apiKey 省略表示保留已存凭据，空串表示清除。 */
export interface ModelRouteInput { baseUrl: string; model: string; apiKey?: string }
export interface ModelSettingsInput {
  provider: ModelProviderChoice;
  openai: ModelRouteInput;
  anthropic: ModelRouteInput;
  effort: ModelEffortChoice;
}
/** 脱敏视图：只报告是否已设置凭据，绝不回传明文。 */
export interface ModelRouteView { baseUrl: string; model: string; apiKeySet: boolean }
export interface ModelSettingsView {
  provider: ModelProviderChoice;
  openai: ModelRouteView;
  anthropic: ModelRouteView;
  effort: ModelEffortChoice;
  /** 是否存在持久化的应用内配置。 */
  stored: boolean;
  /** Electron safeStorage 是否可用；不可用时拒绝保存凭据。 */
  encryptionAvailable: boolean;
  /** 持久化凭据状态：unreadable 表示存在但当前无法解密（如钥匙串重置）。 */
  keyState: "none" | "stored" | "unreadable";
  /**
   * 应用内配置的读取状态（五态）：
   * missing 确认文件不存在；valid 已按当前策略加载；unreadable 文件存在但这次读不到，
   * 下次访问重试；malformed 内容或版本字段畸形（含浮点、溢出等非法版本），失败关闭；
   * future-version 严格合法的未来整数版本，不迁移、不覆盖，只提示升级或显式重置。
   */
  loadState: "missing" | "valid" | "unreadable" | "malformed" | "future-version";
}
export type ModelSettingsErrorCode = "invalid-input" | "read-failed" | "encryption-unavailable" | "write-failed";
export type ModelSettingsSaveResult =
  | {
      ok: true;
      view: ModelSettingsView;
      /** 保存时内核连接的 generation：此后内核重建（手动重启、重新连接或自动恢复）即用保存的配置启动。 */
      generation?: number;
    }
  | { ok: false; code: ModelSettingsErrorCode; message: string }
/** Login control contains no credentials; cookie transport is private to the host. */
export interface PlatformLoginStatus {
  state: "idle" | "opening" | "waiting" | "saving" | "succeeded" | "failed" | "blocked" | "cancelled" | "disabled";
  summary: string;
  code?: string | null;
  phase?: "scan" | "confirm" | "credentials" | "verify";
  identity?: "jobSeeker" | "recruiter" | "unknown";
  /** Desktop-only context; never contains platform credentials or page text. */
  threadId?: string;
  browserId?: string;
  browser?: { available: boolean; loading: boolean; canGoBack: boolean; canGoForward: boolean };
}
export type PlatformLoginAction = "open" | "status" | "cancel" | "layout" | "back" | "forward" | "reload";
export interface PlatformLoginContext {
  threadId: string;
  browserId?: string;
  visible?: boolean;
  bounds?: { x: number; y: number; width: number; height: number };
}
export type SkillSource = "workspace" | "user" | "builtin";
/**
 * 技能列表与写入结果共用的投影。名称最多 200 字符、描述最多 500 字符：超长部分
 * 截断并分别置 `nameTruncated` / `descriptionTruncated`，正文仍由 `skills/read` 完整返回。
 */
export interface SkillDescriptor {
  id: string;
  name: string;
  description: string;
  digest: string;
  bytes: number;
  nameTruncated?: boolean;
  descriptionTruncated?: boolean;
  /** 当前生效来源；旧内核不返回时桌面端按兼容标记推断，当前内核始终返回。 */
  source?: SkillSource;
  /** 被当前同名技能实际覆盖的低层只读来源，按用户级、内置顺序；无覆盖时省略。 */
  overrides?: ("user" | "builtin")[];
  /** 用户级只读技能；工作区同名技能覆盖它，写入与删除只落工作区。 */
  user?: boolean;
  /** 随内核分发的只读内置技能；工作区与用户级同名技能覆盖它，写入与删除只落工作区。 */
  builtin?: boolean;
}
/** 未能加载的技能目录：只给 id 与可展示原因，不包含文件内容。 */
export interface SkillProblem { id: string; reason: string }
/**
 * 当前生效的技能目录相对工作区路径，如 `.boss-harness/skills`；旧内核不返回。
 * `userRoot` 是用户级只读技能目录的绝对路径，仅在内核确实读取该目录时返回；旧内核不返回。
 * `problems` 列出目录里无法安全读取的 SKILL.md；旧内核不返回时不显示警示。
 * `skillsTruncated` 表示可加载技能超过展示上限、清单只含字典序前若干项；
 * `problemsTruncated` 表示未加载项超过展示上限、清单只含前若干条；
 * `candidatesTruncated` 表示目录本身超过有界枚举上限、确有目录未被检查；目录数恰好等于窗口不算截断。
 * 三个标记都缺省即表示对应清单完整。
 */
export interface SkillListResponse {
  skills: SkillDescriptor[]; root?: string; userRoot?: string; problems?: SkillProblem[];
  skillsTruncated?: boolean; problemsTruncated?: boolean; candidatesTruncated?: boolean;
}
/** `skills/read` 参数；仅在 `capabilities.skillsRead` 为真时可用，只读且不写入会话。 */
export interface SkillReadParams { id: string }
/** `skills/read` 结果：正文来自普通 UTF-8 文件，最多 `limitBytes` 字节。 */
export interface SkillReadResponse extends SkillDescriptor { content: string; limitBytes: number; root?: string }
/**
 * `skills/create` 参数；仅在 `capabilities.skillsCreate` 为真时可用。
 * id 限定小写字母、数字、下划线与连字符，正文最多 64 KiB，且不会覆盖已有技能。
 */
export interface SkillCreateParams { id: string; content: string }
/** `skills/create` 结果：新建成功的技能描述与写入的生效目录。 */
export interface SkillCreateResponse { skill: SkillDescriptor; root?: string }
/**
 * `skills/write` 参数；仅在 `capabilities.skillsWrite` 为真时可用。
 * `id` 是已存在的技能目录名（1–200 字符，允许旧名称，不含路径分隔符或控制字符）；
 * `expectedDigest` 必须来自最近一次读取，技能被外部修改后内核拒绝写入。
 */
export interface SkillWriteParams { id: string; content: string; expectedDigest: string }
/** `skills/write` 结果：写入后的技能描述与生效目录。 */
export interface SkillWriteResponse { skill: SkillDescriptor; root?: string }
/**
 * `skills/delete` 参数；仅在 `capabilities.skillsDelete` 为真时可用。
 * `id` 是已存在的技能目录名（1–200 字符，允许旧名称，不含路径分隔符或控制字符）；
 * `expectedDigest` 必须来自最近一次读取；目录还包含其他文件时内核拒绝删除。
 */
export interface SkillDeleteParams { id: string; expectedDigest: string }
/** `skills/delete` 结果：被删除的技能 id 与生效目录。 */
export interface SkillDeleteResponse { id: string; root?: string }
/** 附件描述；`name` 保留工作区原始文件名（孤立代理项降级为 U+FFFD），提示词里另行转义。 */
export interface AttachmentDescriptor { id: string; name: string; digest: string; bytes: number; mediaType: string }

/** 附件正文引用：绑定会话、附件 id 与内容摘要，分段读取不回退到其他版本。 */
export interface AttachmentContentReference {
  threadId: string;
  attachmentId: string;
  name: string;
  sha256: string;
  byteLength: number;
  /** Unicode code points, not UTF-16 code units. */
  characterLength: number;
}

/**
 * `attachment/read` 参数。省略 `cursor`、`limit` 与 `sha256` 时整份返回附件正文，
 * 超过约 1 MiB 单页预算则返回 `RESPONSE_TOO_LARGE`（`recoveryMethod=attachment/read`）；
 * 显式给出三者任一即按 `limit`（默认 16384、最多 32768 个 Unicode 码点）分段读取。
 */
export interface AttachmentReadParams {
  threadId: string;
  attachmentId: string;
  cursor?: string;
  /** Default 16384, maximum 32768 Unicode code points. */
  limit?: number;
  /** 续读时回传 `contentRef.sha256`；附件被替换后内核返回 `STALE_ATTACHMENT`。 */
  sha256?: string;
}

/** 分段读取回执；`nextCursor` 为 null 表示已读到正文末尾。 */
export interface AttachmentReadChunkResponse {
  text: string;
  offset: number;
  nextCursor: string | null;
  contentRef: AttachmentContentReference;
}

/**
 * `thread/export` 参数；仅在 `capabilities.threadExport` 为真时可用。只读，不写会话。
 * `format` 为 `markdown`、`json` 或自包含 HTML（内联样式、禁止脚本与外部资源）。
 * 默认脱敏：凭据、令牌、环境变量、本机绝对路径与附件内容不导出，工具结果只保留结构与执行状态，
 * 个人信息按工具数据中识别到的字段值打码（未出现在工具数据中的姓名可能无法识别）；
 * `includeToolResults: true` 才导出工具参数与结果明文（凭据与路径仍脱敏）。
 * `maxBytes`（65536–786432，默认 524288）按传输转义后的字节计，超限按条目截断并标注。
 */
export interface ThreadExportParams {
  threadId: string;
  view?: "log" | "branch";
  format?: "markdown" | "json" | "html";
  includeToolResults?: boolean;
  maxBytes?: number;
}
export interface ThreadExportResponse {
  threadId: string;
  view: "log" | "branch";
  format: "markdown" | "json" | "html";
  mediaType: "text/markdown" | "application/json" | "text/html";
  /** 不含会话标题，避免文件名携带个人信息。 */
  suggestedFileName: string;
  content: string;
  bytes: number;
  maxBytes: number;
  truncated: boolean;
  turnCount: number;
  exportedTurnCount: number;
  toolResults: "omitted" | "included";
  redactions: { secrets: number; environment: number; paths: number; personalInfo: number };
}
/** 桌面「导出会话」经主进程保存对话框写盘；渲染层只拿到文件名与统计，不接触导出正文。 */
export interface SessionExportSaveRequest {
  threadId: string;
  view: "log" | "branch";
  format: "markdown" | "json" | "html";
  includeToolResults: boolean;
  /** 渲染层风险勾选状态，仅用于界面提示；包含明文时主进程仍会弹出独立的原生确认。 */
  acknowledgePlaintext?: boolean;
}
export type SessionExportSaveResult =
  | { saved: false; canceled: true }
  | { saved: true; fileName: string; bytes: number; truncated: boolean; turnCount: number; exportedTurnCount: number;
      toolResults: "omitted" | "included"; redactions: ThreadExportResponse["redactions"];
      /** 覆盖已有文件时权限收紧失败：内容已写入，但旧权限保持不变。 */
      permissionsUnchanged?: boolean };

/** `thread/usage/read` 参数；仅在 `capabilities.threadUsage` 为真时可用。 */
export interface ThreadUsageReadParams { threadId: string; view?: "log" | "branch"; cursor?: string; limit?: number }
/**
 * 压缩前后对照：每个压缩或分支摘要边界两侧各取首个有效请求的输入与缓存读取 token。
 */
export interface ThreadUsageCacheCompaction {
  count: number;
  beforePromptTokens: number;
  beforeCacheReadTokens: number;
  afterPromptTokens: number;
  afterCacheReadTokens: number;
}
/**
 * 缓存未命中估算：按相邻两次已验证请求比较，取两次输入 token 的较小值减去本次缓存读取；
 * 只累计严格超过 1024 的部分，不估算费用。压缩前后统计仅在出现边界时返回。
 */
export interface ThreadUsageCacheWaste {
  missedTokens: number;
  missCount: number;
  compaction?: ThreadUsageCacheCompaction;
}
/** 仅累计可验证的 provider usage；provider 未上报的字段为 null，费用无价目来源时为 null。 */
export interface ThreadUsageBucket {
  requests: number;
  verifiedRequests: number;
  unverifiedRequests: number;
  /**
   * provider 未上报 usage 的请求数（`unverifiedRequests` 的子集，对应原因 `missing`），
   * 与上报为全零（原因 `zero`）区分；旧内核不返回该字段。
   */
  unreportedRequests?: number;
  /** 原因如 missing / invalidType / negative / outOfRange / inconsistent / zero / unknownProvider。 */
  unverifiedReasons: Record<string, number>;
  promptTokens: number;
  uncachedInputTokens: number;
  outputTokens: number;
  cacheReadTokens: number | null;
  cacheWriteTokens: number | null;
  reasoningTokens: number | null;
  costUsd: number | null;
  costSource: "unavailable";
}
/** 按 `jobId` 汇总的摘要任务用量；关联字段来自对应的 checkpoint 或分支摘要记录。 */
export interface ThreadUsageSummaryJob extends ThreadUsageBucket {
  jobId: string;
  kind: "compaction" | "branchSummary" | null;
  /** 自动/手动压缩关联的回合；分支摘要为切换前的目标回合。 */
  turnId: string | null;
  /** 压缩摘要实际覆盖到的回合；分支摘要或无记录时为 null，旧内核不返回。 */
  throughTurnId?: string | null;
  /** 自动压缩的触发原因；手动压缩与分支摘要为 null。 */
  reason: "threshold" | "budget" | "overflow" | null;
  /** 摘要作者（模型生成或用户提供），不表示手动 / 自动触发；手动压缩同样由模型生成。 */
  origin: "user" | "model" | null;
  /** 当前分支上验证通过并生效的压缩摘要任务；旧内核或非生效任务不返回。 */
  active?: boolean;
  providers: string[];
  models: string[];
}
export interface ThreadUsageTurn extends ThreadUsageBucket {
  turnId: string;
  providers: string[];
  models: string[];
  /** 回合开始与完成时间（ISO 字符串），来自同一快照的回合记录；不可解析或旧内核不返回。 */
  startedAt?: string;
  completedAt?: string;
  /** 回合当前/最终状态；旧内核不返回。 */
  status?: TurnStatus;
  /** 该回合记录的实际自动压缩策略；内核只返回通过校验的字段（历史记录可能只含部分字段），非法或旧内核不返回。 */
  compactionPolicy?: Partial<AutoCompactionPolicy>;
  /** 该回合实际注入的技能 id（最多 10 项）；旧记录或旧内核不返回。 */
  skillIds?: string[];
}
export interface ThreadUsageReadResponse {
  threadId: string;
  view: "log" | "branch";
  source: "provider-usage";
  costAvailable: boolean;
  turnCount: number;
  turns: ThreadUsageTurn[];
  nextCursor: string | null;
  summaryTasks: ThreadUsageBucket;
  /** 最近最多 50 个有 usage 记录的摘要任务；旧内核不返回该字段。 */
  summaryJobs?: ThreadUsageSummaryJob[];
  summaryJobCount?: number;
  summaryJobsTruncated?: boolean;
  /** 缓存未命中估算；仅“全部记录”视图返回，旧内核或“当前分支”视图不返回。 */
  cacheWaste?: ThreadUsageCacheWaste;
  totals: ThreadUsageBucket;
  branch?: ThreadLeafState;
}
/** `thread/branches/list` 参数与结果；仅在 `capabilities.sessionBranchTree` 为真时可用。 */
export interface ThreadBranchesListParams { threadId: string; cursor?: string; limit?: number }
export interface ThreadBranchEndpoint {
  turnId: string;
  status: TurnStatus | null;
  startedAt: string | null;
  updatedAt: string | null;
  completedAt: string | null;
  /** 自根到该端点的回合数。 */
  depth: number;
  /** 最近的分叉回合（有多个子回合）；无则为 null。 */
  forkTurnId: string | null;
  /** 分叉后该分支的第一个回合。 */
  branchTurnId: string;
  branchInputPreview: string | null;
  inputPreview: string | null;
  containsLeaf: boolean;
  isLeaf: boolean;
  selectable: boolean;
}
export interface ThreadBranchesListResponse {
  threadId: string;
  branched: boolean;
  leafTurnId: string | null;
  turnCount: number;
  endpoints: ThreadBranchEndpoint[];
  nextCursor: string | null;
}

/** `thread/leaf/read` / `thread/leaf/set` 结果；仅在 `capabilities.sessionLeaf` 为真时可用。 */
export interface ThreadLeafState {
  threadId: string;
  branched: boolean;
  leafTurnId: string | null;
  activeTurnCount: number;
  activeTurnIds: string[];
  activeTurnIdsTruncated: boolean;
  changed?: boolean;
  /** 仅在请求 `summarize: true` 且指针已移动时返回；任务失败或取消不回滚指针。 */
  summaryJob?: ContextCompactJob;
}
/** `thread/leaf/set` 参数；`summarize` 仅在 `capabilities.sessionBranchSummary` 为真时可用。 */
export interface ThreadLeafSetParams {
  threadId: string;
  turnId: string | null;
  summarize?: boolean;
}
