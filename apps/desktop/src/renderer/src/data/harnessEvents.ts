import type { ApprovalState, ProviderFailureInfo, QueueItem, ThreadItem } from "@boss-harness/protocol";
import type { MessageItem } from "./mockData";
import { toApproval, toMessage, type ApprovalDelivery } from "./harnessBridge";
import { approvalDeadlineMs } from "./pendingApprovals";
import { toolDurationMs } from "./toolTiming";
import {
  approvalConsequential, itemResultRef, itemSource, itemText, itemToolName, messageStatus, plainRecord,
  toolExecutionState, toolStatus, turnIdOf,
} from "./itemFields";

export interface HarnessEvent {
  method: string;
  params?: {
    threadId?: string; turnId?: string; itemId?: string; kind?: ThreadItem["kind"];
    text?: string; delta?: string; message?: string; thinking?: string;
    revises?: string; toolBatchId?: string;
    status?: string; toolName?: string; arguments?: Record<string, unknown>;
    /** 工具事件的执行状态；内核旧版本缺省，渲染层按未知处理。 */
    executionState?: string;
    resultSummary?: string; error?: { code?: string; message?: string; recovery_action?: string };
    code?: string; recoveryAttempted?: boolean; outputObserved?: boolean;
    errorInfo?: ProviderFailureInfo;
    result?: ThreadItem["result"];
    resultOmitted?: boolean;
    resultRef?: ThreadItem["resultRef"];
    textOmitted?: boolean; textRef?: ThreadItem["textRef"];
    thinkingOmitted?: boolean; thinkingRef?: ThreadItem["thinkingRef"];
    source?: ThreadItem["source"];
    approvalId?: string; summary?: string; params?: Record<string, unknown>;
    consequential?: boolean; approval?: ApprovalState;
    /** approval/requested 的等待截止时间；缺失或非法时审批卡不显示倒计时。 */
    deadline?: number;
    /** false 表示当前通道不支持在线裁决；缺省或 true 表示可在线裁决。 */
    onlineDecision?: boolean;
    /** toolCall/completed 的内核测量耗时（毫秒）；旧内核不返回。 */
    durationMs?: number;
    eventCursor?: string; eventId?: string; clientUserMessageId?: string;
    state?: string; generation?: number; running?: boolean;
    queueId?: string; queue?: QueueItem[];
    /** model/retryStarted / model/retryEnded（仅观测，见 data/modelRetry.ts）。 */
    attempt?: number; maxAttempts?: number; delayMs?: number; errorMessage?: string;
    success?: boolean; reason?: string; finalError?: string;
  };
}

/** 启动卡正文与徽标保持一致：等待审批的工具不能显示成执行中。 */
function runningToolText(state: ThreadItem["executionState"]): string {
  switch (state) {
    case "pending_approval": return "等待审批";
    case "queued": return "排队中";
    case "not_approved": return "未获批准";
    default: return "执行中";
  }
}

/** 同一 itemId 的增量、工具状态与审批更新合并到同一条卡片。 */
export function reduceHarnessEvent(previous: MessageItem[], event: HarnessEvent, receivedAt = Date.now()): MessageItem[] {
  const params = event.params ?? {};
  const at = Number.isFinite(receivedAt) ? receivedAt : undefined;
  // 通知与事件重放载荷不是持久投影：标识必须是非空字符串。对象 itemId 用引用比较
  // 永远匹配不到已有卡片，每条通知都会追加新条目，列表 key 还会退化成
  // "[object Object]"；对象 approvalId 会让不同审批共用同一张卡。
  const itemId = typeof params.itemId === "string" && params.itemId ? params.itemId : undefined;
  const approvalId = typeof params.approvalId === "string" && params.approvalId ? params.approvalId : undefined;
  // 回合标识同样只接受非空字符串：对象 turnId 写进卡片后，分支入口会渲染成
  // "[object Object]" 并把对象当作目标回合发给内核，用量弹窗也会把它当成回合键。
  const turnId = turnIdOf(params.turnId);
  const id = itemId ?? (approvalId ? `approval-${approvalId}` : undefined);
  if (!id) return previous;
  const index = previous.findIndex(item => item.id === id || item.id === params.clientUserMessageId || (approvalId && item.approval?.approvalId === approvalId));
  const before = index >= 0 ? previous[index] : undefined;
  let item: MessageItem = before ?? { id, ...(turnId !== undefined ? { turnId } : {}), role: "agent", paragraphs: [] };
  switch (event.method) {
    case "agentMessage/delta":
      item = { ...item, paragraphs: [(item.paragraphs?.join("") ?? "") + (itemText(params.delta) ?? "")] };
      break;
    case "agentThinking/delta":
      item = { ...item, thinkingTime: "思考过程", thinkingContent: (item.thinkingContent ?? "") + (itemText(params.delta) ?? "") };
      break;
    case "item/completed": {
      if (params.kind !== "agentMessage" && params.kind !== "userMessage") return previous;
      const status = messageStatus(params.status);
      const message = toMessage({ id, threadId: params.threadId ?? "", turnId,
        kind: params.kind, text: itemText(params.text) ?? before?.paragraphs?.join(""),
        thinking: itemText(params.thinking) ?? before?.thinkingContent, status,
        revises: itemText(params.revises), toolBatchId: itemText(params.toolBatchId) });
      item = { ...item, ...message };
      if (status) item.status = status; else delete item.status;
      if (message?.harnessNotice) item.harnessNotice = true; else delete item.harnessNotice;
      break;
    }
    case "approval/decided": {
      if (!params.approval) return previous;
      const executionState = toolExecutionState(params.executionState);
      item = { ...item, approval: toApproval(params.approval),
        ...(item.toolUse && executionState ? { toolUse: { ...item.toolUse, executionState,
          // 审批通过后重新开始执行计时；等待审批的时长不计入工具耗时。
          ...(executionState === "approved" && at !== undefined ? { startedAt: at, waitingSince: undefined } : {}) } } : {}) };
      break;
    }
    case "toolCall/started": {
      const executionState = toolExecutionState(params.executionState);
      // 只有等待审批才是真正的等待；queued 表示即将派发，按开始执行计时。
      const waiting = executionState === "pending_approval";
      item = { ...item, toolUse: { name: itemToolName(params.toolName), input: JSON.stringify(plainRecord(params.arguments) ?? {}, null, 2),
        result: runningToolText(executionState), ...(executionState ? { executionState } : {}),
        // 等待审批只记录等待起点；真正开始执行的时间由审批裁决补充。
        ...(at === undefined ? {} : waiting ? { waitingSince: at } : { startedAt: at }) } };
      break;
    }
    case "toolCall/executing": {
      if (!item.toolUse) return previous;
      item = { ...item, toolUse: { ...item.toolUse, executionState: "executing", result: runningToolText("executing"),
        // 保留启动事件记录的最早开始时间；审批通过事件可能已先行记录。
        ...(at !== undefined && item.toolUse.startedAt === undefined ? { startedAt: at } : {}),
        waitingSince: undefined } };
      break;
    }
    case "toolCall/completed": {
      const status = toolStatus(params.status);
      const executionState = toolExecutionState(params.executionState);
      const errorCode = itemText(params.error?.code);
      // 完成通知里的错误已由内核有界投影；与历史条目一样保留恢复建议。
      const recoveryAction = itemText(params.error?.recovery_action);
      const durationMs = toolDurationMs(params.durationMs);
      const resultRef = itemResultRef(params.resultRef);
      const toolUse: NonNullable<MessageItem["toolUse"]> = { ...item.toolUse,
        source: itemSource(params.source) ?? item.toolUse?.source,
        name: itemToolName(params.toolName ?? item.toolUse?.name),
        input: item.toolUse?.input ?? "{}",
        result: itemText(params.resultSummary) ?? itemText(params.error?.message) ?? status ?? "已结束" };
      // 完成事件是终态：内核没带的状态必须清掉，否则新内核的启动态（如等待审批）会残留到结束。
      if (status) toolUse.status = status; else delete toolUse.status;
      if (executionState) toolUse.executionState = executionState; else delete toolUse.executionState;
      if (errorCode) toolUse.errorCode = errorCode; else delete toolUse.errorCode;
      if (recoveryAction !== undefined) toolUse.recoveryAction = recoveryAction; else delete toolUse.recoveryAction;
      if (durationMs !== undefined) toolUse.durationMs = durationMs; else delete toolUse.durationMs;
      // 内核耗时缺失时用本机时钟回退；没有开始记录（如刷新后接入在途调用）则不显示耗时。
      if (at !== undefined && item.toolUse?.startedAt !== undefined) toolUse.endedAt = at; else delete toolUse.endedAt;
      item = { ...item, toolUse, ...(params.approval ? { approval: toApproval(params.approval) } : {}) };
      if (params.result) item = { ...item, toolUse: { ...item.toolUse!, resultRef: undefined, output: JSON.stringify(params.result, null, 2) } };
      else if (resultRef) item = { ...item, toolUse: { ...item.toolUse!, resultRef, output: undefined } };
      else if (params.resultOmitted) item = { ...item, toolUse: { ...item.toolUse!, resultRef: undefined, output: "结果较大，实时详情已省略；完整结果已保存到会话历史。" } };
      break;
    }
    case "approval/requested": {
      if (!approvalId) return previous;
      const deadline = approvalDeadlineMs(params.deadline);
      item = { ...item, approval: { approvalId, toolName: itemToolName(params.toolName),
        description: itemText(params.summary) ?? "该操作需要你的批准", params: plainRecord(params.params) ?? {},
        consequential: approvalConsequential(params.consequential),
        ...(params.onlineDecision === false ? { onlineDecision: false } : {}),
        ...(deadline !== undefined ? { deadline } : {}) } };
      break;
    }
    default: return previous;
  }
  return index >= 0 ? previous.map((message, slot) => slot === index ? item : message) : [...previous, item];
}

/**
 * 「本次会话记住选择」能否代替用户批准这次审批请求；不能时返回 null。
 *
 * 与审批卡共用同一个高风险判定：只有内核明确标为非高风险、审批标识与工具名都是
 * 非空字符串、且该工具已在本会话被记住时才自动批准。标记缺省或畸形时审批卡按
 * 「敏感查看与需审批操作逐次确认」展示，自动路径不能反过来替用户确认。
 */
export function autoApprovalTarget(
  event: HarnessEvent, remembered: ReadonlySet<string> | undefined,
): { approvalId: string; toolName: string } | null {
  if (event.method !== "approval/requested" || !remembered) return null;
  const params = event.params ?? {};
  if (params.onlineDecision === false) return null;
  if (approvalConsequential(params.consequential)) return null;
  const approvalId = typeof params.approvalId === "string" && params.approvalId ? params.approvalId : undefined;
  const toolName = typeof params.toolName === "string" && params.toolName ? params.toolName : undefined;
  return approvalId && toolName && remembered.has(toolName) ? { approvalId, toolName } : null;
}

/** 自动批准回执未确认受理时恢复卡片，但不能用旧请求覆盖已收到的同一审批结论。 */
export function autoApprovalFallback(previous: MessageItem[], event: HarnessEvent, delivery: ApprovalDelivery): MessageItem[] {
  if (delivery === "accepted") return previous;
  return hasApprovalDecision(previous, event.params?.approvalId) ? previous : reduceHarnessEvent(previous, event);
}

/**
 * 同一审批是否已有 approve / deny / expired 结论。裁决通知、工具完成通知或恢复快照
 * 都可能先于 RPC 回执到达，回退与提示都要按这个事实区分。
 */
export function hasApprovalDecision(previous: MessageItem[], approvalId?: string): boolean {
  return Boolean(approvalId) && previous.some(message => message.approval &&
    message.approval.approvalId === approvalId && message.approval.decision !== undefined);
}
