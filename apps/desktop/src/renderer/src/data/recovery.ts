import { codePointLength } from "@boss-harness/shared";

/**
 * `recovery/list` 回执的形状校验与字段收敛。
 *
 * 恢复清单跨进程边界进入渲染层，界面只允许展示会话标题（或标识）与固定原因码；
 * 这里仅保留白名单字段，丢弃回执中可能夹带的消息正文、工具参数或本机路径。
 * `autoResumeAllowed` 必须严格为 `false`：清单只提示待确认会话，永不自动续跑。
 */
const ID_LIMIT = 200;
const TITLE_LIMIT = 500;
const WARNING_LIMIT = 2048;
const CANDIDATE_LIMIT = 200;
const REASON_CODE_PATTERN = /^[A-Z][A-Z0-9_]{0,119}$/;

export interface RecoveryCandidateView {
  threadId: string;
  sourceTurnId: string;
  eligible: boolean;
  autoResumeAllowed: false;
  title?: string;
  reasonCode?: string;
}

export interface RecoveryView {
  unstable: boolean;
  autoResumeAllowed: false;
  warning: string;
  candidates: RecoveryCandidateView[];
  truncated: boolean;
  truncatedCount: number;
}

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

function isId(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const length = codePointLength(value);
  return length > 0 && length <= ID_LIMIT;
}

const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
const plainRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;

function invalid(): never {
  throw new Error("恢复清单回执无法识别，已停止操作。");
}

function invalidAutoResume(): never {
  throw new Error("恢复清单声明允许自动续跑，已停止操作。");
}

function candidateOf(value: unknown): RecoveryCandidateView {
  const raw = plainRecord(value);
  if (!raw) invalid();
  if (raw.autoResumeAllowed === true) invalidAutoResume();
  if (raw.autoResumeAllowed !== false) invalid();
  if (!isId(raw.threadId) || !isId(raw.sourceTurnId)) invalid();
  if (typeof raw.eligible !== "boolean") invalid();
  const candidate: RecoveryCandidateView = {
    threadId: raw.threadId,
    sourceTurnId: raw.sourceTurnId,
    eligible: raw.eligible,
    autoResumeAllowed: false,
  };
  if (raw.title !== undefined && raw.title !== null) {
    if (typeof raw.title !== "string") invalid();
    const title = raw.title.trim();
    if (title) candidate.title = sliceCodePoints(title, TITLE_LIMIT);
  }
  if (raw.reasonCode !== undefined && raw.reasonCode !== null) {
    if (typeof raw.reasonCode !== "string") invalid();
    const reasonCode = raw.reasonCode.trim();
    if (reasonCode) {
      if (!REASON_CODE_PATTERN.test(reasonCode)) invalid();
      candidate.reasonCode = reasonCode;
    }
  }
  return candidate;
}

/** 校验并收敛恢复清单；只返回界面允许展示的字段。 */
export function recoveryListOf(value: unknown): RecoveryView {
  const raw = plainRecord(value);
  if (!raw) invalid();
  if (raw.autoResumeAllowed === true) invalidAutoResume();
  if (raw.autoResumeAllowed !== false) invalid();
  if (typeof raw.unstable !== "boolean" || typeof raw.truncated !== "boolean") invalid();
  if (typeof raw.warning !== "string" || !isCount(raw.truncatedCount)) invalid();
  if (!Array.isArray(raw.candidates) || raw.candidates.length > CANDIDATE_LIMIT) invalid();
  return {
    unstable: raw.unstable,
    autoResumeAllowed: false,
    warning: sliceCodePoints(raw.warning, WARNING_LIMIT),
    candidates: raw.candidates.map(candidateOf),
    truncated: raw.truncated,
    truncatedCount: raw.truncatedCount,
  };
}
