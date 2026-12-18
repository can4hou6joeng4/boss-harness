/**
 * 结构化提问卡的本地选择、键盘导航与提交状态。
 *
 * `onSendMessage` 与 Composer 共用发送回执语义：`false` 是明确拒绝，
 * `"uncertain"` 表示结果无法确认，其余返回值才表示已转交。回调抛错或
 * Promise 拒绝不能证明消息未送达，因此统一归为待核对，绝不自动重试。
 */
import { composerSendResult, type ComposerSendOutcome } from "./composerDraft";

export type QuestionSubmissionStatus = "idle" | "submitting" | "sent" | "rejected" | "uncertain";

export interface QuestionSubmissionState {
  status: QuestionSubmissionStatus;
  /** 失败或待核对时展示的原因；成功与空闲时为空。 */
  notice: string;
}

export const IDLE_QUESTION_SUBMISSION: QuestionSubmissionState = { status: "idle", notice: "" };

/** 按单选 / 多选规则切换选项，不修改传入数组；多选保持点击顺序。 */
export function toggleQuestionPick(
  picked: readonly string[],
  option: string,
  allowMultiple: boolean,
): string[] {
  if (!allowMultiple) return [option];
  const unique = [...new Set(picked)];
  return unique.includes(option)
    ? unique.filter(item => item !== option)
    : [...unique, option];
}

/**
 * 单选组的方向键目标：左右 / 上下循环，Home / End 到首末。
 * 其他按键、非整数或越界索引返回 null，调用方保留默认行为。
 */
export function questionOptionStep(index: number, count: number, key: string): number | null {
  if (!Number.isInteger(index) || !Number.isInteger(count) || count <= 0 || index < 0 || index >= count) {
    return null;
  }
  if (key === "ArrowRight" || key === "ArrowDown") return (index + 1) % count;
  if (key === "ArrowLeft" || key === "ArrowUp") return (index - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

/** 复用 Composer 的三态回执：只有 true / undefined 表示已转交。 */
export function questionSubmissionStatus(transferred: ComposerSendOutcome): "sent" | "rejected" | "uncertain" {
  return composerSendResult(transferred);
}

/**
 * 等待一次提交回执并归一结果。回调抛同步异常或 Promise 拒绝时记为待核对，
 * 不再次调用回调，也不把异常伪装成发送成功。
 */
export async function runQuestionSubmission(
  send: () => ComposerSendOutcome | Promise<ComposerSendOutcome>,
): Promise<{ status: "sent" | "rejected" | "uncertain"; error?: unknown }> {
  try {
    return { status: questionSubmissionStatus(await send()) };
  } catch (error) {
    return { status: "uncertain", error };
  }
}

/** 用户操作过的选择优先（包括有意清空后的空数组），未操作时回落到消息已有选择。 */
export function questionSelectionFor(
  picks: readonly string[] | undefined,
  selected: readonly string[] | undefined,
): string[] {
  return [...(picks ?? selected ?? [])];
}

/** 单选组的 roving tabindex：有选项时已选项为 0，否则仅首项为 0。 */
export function questionRadioTabIndex(index: number, selectedIndex: number, count: number): number {
  if (count <= 0 || index < 0 || index >= count) return -1;
  if (selectedIndex >= 0) return index === selectedIndex ? 0 : -1;
  return index === 0 ? 0 : -1;
}

/** 提交按钮统一禁用判定：已有回答或提交中禁用；失败与待核对允许手动重试。 */
export function questionCanSubmit(
  answered: boolean,
  picked: readonly string[],
  status: QuestionSubmissionStatus,
): boolean {
  return !answered && picked.length > 0 && status !== "submitting" && status !== "sent";
}

/** 状态节点文案；失败与待核对路径绝不包含“已提交”。 */
export function questionStatusLabel(
  status: QuestionSubmissionStatus,
  detail?: string,
): string {
  if (status === "sent") return "已提交";
  if (status === "submitting") return "正在提交，请稍候…";
  if (status === "rejected") {
    return `提交失败：${detail?.trim() || "本地内核未受理本次回答"}。选择和卡片已保留，请调整后重试。`;
  }
  if (status === "uncertain") {
    return `提交结果尚未确认：${detail?.trim() || "无法确认回答是否已送达"}。选择和卡片已保留，请核对聊天记录后再重试；不会自动重试。`;
  }
  return "待回答";
}

/**
 * 提交结果落下时是否接管焦点以及落点。用户已移出卡片时不抢占；状态迁移到
 * 成功即接手朗读状态，明确失败或待核对后回到重新可用的提交按钮。按状态值
 * 比较而不是依赖中间的 submitting 渲染，避免回执与提交渲染被合并时丢失焦点。
 */
export function questionFocusTarget(
  status: QuestionSubmissionStatus,
  previous: QuestionSubmissionStatus,
  activeState: "outside" | "card" | "lost",
): "status" | "submit" | null {
  if (previous === status || activeState === "outside") return null;
  if (status === "sent") return "status";
  if (status === "rejected" || status === "uncertain") return "submit";
  return null;
}
