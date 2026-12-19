/** 附件原文与提交流程状态只保存在当前应用内存；正文与技能选择由界面层持久化到本地。 */
import { codePointLength } from "@boss-harness/shared";
import type { QueueSubmissionLookup } from "./queueMapping";

export interface DraftAttachment { id: string; name: string; text: string; size: number; }
/** 内核 `_text` 对单条 input 的字符上限；`turn/start` 与 `queue/add` 共用。 */
export const MAX_MESSAGE_TEXT_LENGTH = 100_000;
/** 输入区粘贴文本达到多少 Unicode 码点时转为附件；与内核 `_text` 的 `len()` 同口径。 */
export const PASTE_ATTACHMENT_MIN_CHARS = 5000;

/** 按 Unicode 码点判断粘贴文本是否达到转附件阈值，不按 UTF-16 码元提前触发。 */
export function shouldPasteAsAttachment(text: string): boolean {
  return codePointLength(text) >= PASTE_ATTACHMENT_MIN_CHARS;
}

/**
 * 内核 `skillIds` 对单次请求的数量上限；`turn/start` 与 `queue/add` 共用，超出时整条请求被拒绝。
 * 技能菜单、首页技能并入与本地草稿的保存 / 恢复都引用这一个值，避免各处各写一个数。
 */
export const MAX_TURN_SKILLS = 10;
/**
 * 输入区最终发出的完整消息：正文在上、附件逐个附在下面。
 * 提交、排队与核对队列共用，避免两处拼接分叉。
 * 调用方按 Unicode 码点计数并与 `MAX_MESSAGE_TEXT_LENGTH` 比较，与内核 `_text`
 * 的 `len()` 口径一致；UTF-16 码元会把 emoji 等补充平面字符算成两个字符。
 */
export function composedMessageText(text: string, attachments: readonly DraftAttachment[]): string {
  return [text.trim(), ...attachments.map(file => `附件：${file.name}\n\n${file.text}`)].filter(Boolean).join("\n\n");
}
export interface QueueSubmission { text: string; intent: QueueIntent; id: string; skillIds: string[]; uncertain: boolean; }
export type QueueSubmissionCheck =
  | QueueSubmissionLookup
  /** reason 说明读取失败的原因；缺省表示本地内核未连接。 */
  | { status: "unavailable"; reason?: string };
export interface ComposerDraft {
  id: string;
  text: string;
  textVersion: number;
  attachments: DraftAttachment[];
  skillIds: string[];
  pendingReads: number;
  submitting: boolean;
  queueSubmission?: QueueSubmission;
  /**
   * 运行中消息的处理方式：随会话草稿保存在应用内存，切换会话后仍生效。
   * 缺省（没有该字段）表示「转向当前回合」；不写入本地草稿存储，重启后回到默认。
   */
  queueIntent?: QueueIntent;
  /**
   * 历史调取期间进入调取前的正文：只随本地草稿保存，重启恢复时优先于 `text`。
   * 调取结束、显式编辑、外部改写或发送成功后清空。
   */
  recallDraft?: string;
}
export type UpdateComposerDraft = (change: (previous: ComposerDraft) => ComposerDraft) => void;
/**
 * false 表示内核明确拒绝；"uncertain" 表示结果无法确认，输入可能没有进入会话；
 * 其它返回值表示输入已交给会话，不代表执行完成。
 */
export type ComposerSendOutcome = void | boolean | "uncertain";
export type ComposerSend = (text: string, skillIds?: string[]) => ComposerSendOutcome | Promise<ComposerSendOutcome>;
export type ComposerSendResult = "sent" | "rejected" | "uncertain";
/**
 * 把发送回调的返回值归一成三种结果。
 * 只有成功与明确拒绝可以清空草稿：结果不确定时服务端可能没收到，清空会让输入无处可寻。
 */
export function composerSendResult(transferred: ComposerSendOutcome): ComposerSendResult {
  if (transferred === false) return "rejected";
  if (transferred === "uncertain") return "uncertain";
  return "sent";
}
/**
 * 发送回调抛出异常时无法确认消息是否转交：普通发送解除提交锁并保留草稿；
 * 队列发送保留原请求编号并标记待核对。两种情况都不清空正文、附件与技能。
 */
export function settleRejectedComposerSubmit(
  current: ComposerDraft,
  submittedId: string,
  queueing: boolean,
  queueRequest?: QueueSubmission,
): ComposerDraft {
  if (current.id !== submittedId) return current;
  if (!queueing || !queueRequest) return { ...current, submitting: false };
  return { ...current, submitting: false, queueSubmission: { ...queueRequest, uncertain: true } };
}
export type QueueIntent = "steering" | "followUp";
export type ComposerQueue = (text: string, intent: QueueIntent, clientUserMessageId: string, skillIds?: string[]) => void | boolean | Promise<void | boolean>;
export type CheckQueueSubmission = (clientUserMessageId: string) => Promise<QueueSubmissionCheck>;
export function createComposerDraft(id: string = crypto.randomUUID()): ComposerDraft {
  return { id, text: "", textVersion: 0, attachments: [], skillIds: [], pendingReads: 0, submitting: false };
}
/** 处理方式缺省为「转向当前回合」；它只保存在应用内存，不随本地草稿持久化。 */
export function draftQueueIntent(draft: ComposerDraft): QueueIntent {
  return draft.queueIntent ?? "steering";
}
/** 切换处理方式时保持草稿正文、附件、技能与待核对请求不变；默认值不写入字段。 */
export function withQueueIntent(draft: ComposerDraft, intent: QueueIntent): ComposerDraft {
  if (draftQueueIntent(draft) === intent) return draft;
  return { ...draft, queueIntent: intent === "steering" ? undefined : intent };
}
export function withDraftText(draft: ComposerDraft, text: string): ComposerDraft {
  return draft.text === text ? draft : { ...draft, text, textVersion: draft.textVersion + 1 };
}

/** 引用片段上限：按 Unicode 码点只取消息开头一段，避免把整段长回复塞进输入框。 */
export const QUOTE_LIMIT = 100;

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

/**
 * 把一条消息的引用追加到当前草稿，保留尚未发送的正文、附件与技能选择。
 * 空引用不改变草稿；超长片段按 Unicode 码点截断并标注省略号。
 */
export function appendQuote(draft: ComposerDraft, source: string, limit = QUOTE_LIMIT): ComposerDraft {
  const text = source.trim();
  if (!text || limit <= 0) return draft;
  const body = sliceCodePoints(text, limit);
  const quoted = `> ${body}${codePointLength(text) > limit ? "…" : ""}`;
  if (!draft.text) return withDraftText(draft, `${quoted}\n\n`);
  const separator = draft.text.endsWith("\n\n") ? "" : draft.text.endsWith("\n") ? "\n" : "\n\n";
  return withDraftText(draft, `${draft.text}${separator}${quoted}\n\n`);
}
export function clearTransferredDraft(current: ComposerDraft, submitted: ComposerDraft): ComposerDraft {
  if (current.id !== submitted.id) return current;
  const sent = new Set(submitted.attachments.map(file => file.id));
  const sentSkills = new Set(submitted.skillIds ?? []);
  const clearText = current.textVersion === submitted.textVersion;
  return { ...current, text: clearText ? "" : current.text,
    textVersion: current.textVersion + (clearText ? 1 : 0),
    attachments: current.attachments.filter(file => !sent.has(file.id)),
    // 工作区入口可在回执期间追加技能：只移除本次已提交的 id，与附件的清理边界一致。
    skillIds: (current.skillIds ?? []).filter(id => !sentSkills.has(id)), submitting: false, queueSubmission: undefined, recallDraft: undefined };
}
/**
 * 核对确认原消息已在队列中：按「发送成功」的同一边界清理草稿。
 * 正文与附件仍逐字代表原请求时清空；技能只移除待核对请求携带的 id，
 * 核对期间追加的技能保留，避免已提交的技能粘到之后的新消息上。
 */
export function clearFoundQueueDraft(current: ComposerDraft, pending: QueueSubmission): ComposerDraft {
  const sentSkills = new Set(pending.skillIds ?? []);
  const matchesPending = composedMessageText(current.text, current.attachments) === pending.text;
  return { ...current,
    text: matchesPending ? "" : current.text,
    textVersion: current.textVersion + (matchesPending && current.text ? 1 : 0),
    attachments: matchesPending ? [] : current.attachments,
    skillIds: (current.skillIds ?? []).filter(id => !sentSkills.has(id)),
    submitting: false, queueSubmission: undefined };
}
