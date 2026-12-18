import type { ThreadBranchEndpoint, TurnStatus, TurnSummary } from "@boss-harness/protocol";
import { codePointLength } from "@boss-harness/shared";

const TURN_STATUSES: ReadonlySet<string> = new Set<TurnStatus>(["running", "completed", "interrupted", "blocked", "error"]);
const TURN_ID_LIMIT = 200;
const TEXT_LIMIT = 4096;
const MAX_DEPTH = 1_000_000;

function text(value: unknown, limit: number): value is string {
  if (typeof value !== "string") return false;
  const length = codePointLength(value);
  return length > 0 && length <= limit;
}

/** 可选文本字段：缺省按 `null` 兼容旧内核；非法值返回 `undefined`。 */
function optionalText(value: unknown, limit: number): string | null | undefined {
  if (value === undefined || value === null) return null;
  return typeof value === "string" && codePointLength(value) <= limit ? value : undefined;
}

/**
 * `thread/branches/list` 的端点条目校验。
 *
 * 分支弹窗直接渲染 `turnId`、`depth`、`isLeaf` 等字段并把 `turnId` 当作切换目标；
 * `null`、缺字段或类型不符的条目会让渲染期抛错，而弹窗位于应用级错误边界内，整个
 * 界面会被替换。锚定字段、布尔标记与深度必须合法，时间与预览字段须为码点有界的
 * 字符串；所有长度上限均按 Unicode 码点计数，与内核 Python `len()` 一致。
 */
export function branchEndpointOf(value: unknown): ThreadBranchEndpoint | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  if (!text(raw.turnId, TURN_ID_LIMIT) || !text(raw.branchTurnId, TURN_ID_LIMIT)) return null;
  if (raw.status !== null && (typeof raw.status !== "string" || !TURN_STATUSES.has(raw.status))) return null;
  const startedAt = optionalText(raw.startedAt, TEXT_LIMIT);
  const updatedAt = optionalText(raw.updatedAt, TEXT_LIMIT);
  const completedAt = optionalText(raw.completedAt, TEXT_LIMIT);
  const forkTurnId = optionalText(raw.forkTurnId, TURN_ID_LIMIT);
  const branchInputPreview = optionalText(raw.branchInputPreview, TEXT_LIMIT);
  const inputPreview = optionalText(raw.inputPreview, TEXT_LIMIT);
  if ([startedAt, updatedAt, completedAt, forkTurnId, branchInputPreview, inputPreview].some(item => item === undefined)) return null;
  if (!Number.isSafeInteger(raw.depth) || (raw.depth as number) < 0 || (raw.depth as number) > MAX_DEPTH) return null;
  if (typeof raw.containsLeaf !== "boolean" || typeof raw.isLeaf !== "boolean" || typeof raw.selectable !== "boolean") return null;
  return {
    turnId: raw.turnId,
    status: raw.status as TurnStatus | null,
    startedAt: startedAt!,
    updatedAt: updatedAt!,
    completedAt: completedAt!,
    depth: raw.depth as number,
    forkTurnId: forkTurnId!,
    branchTurnId: raw.branchTurnId,
    branchInputPreview: branchInputPreview!,
    inputPreview: inputPreview!,
    containsLeaf: raw.containsLeaf,
    isLeaf: raw.isLeaf,
    selectable: raw.selectable,
  };
}

/**
 * 分支视图 `thread/turns/list` 的回合条目校验。
 *
 * 其他会话的回合属于响应归属错误：此前被静默过滤，列表会少于内核声明且没有截断提示；
 * 现在整体拒绝。`updatedAt` 只用于展示，缺省兼容旧内核，出现时必须是 4096 个 Unicode
 * 码点以内的字符串。
 */
export function branchTurnOf(value: unknown, threadId: string): TurnSummary | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  if (!text(raw.turnId, TURN_ID_LIMIT) || raw.threadId !== threadId) return null;
  if (typeof raw.status !== "string" || !TURN_STATUSES.has(raw.status)) return null;
  if (raw.updatedAt !== undefined
    && (typeof raw.updatedAt !== "string" || codePointLength(raw.updatedAt) > TEXT_LIMIT)) return null;
  return raw as unknown as TurnSummary;
}

/** 分页合并后的重复检查；重复 `turnId` 会让两行共用 key 与切换目标。 */
export function uniqueTurnIds(items: { turnId: string }[]): boolean {
  return new Set(items.map(item => item.turnId)).size === items.length;
}

/**
 * 分支视图回合页携带的当前位置（`thread/turns/list` 的 `branch`）。
 *
 * 内核每次请求都按当下的位置计算回合集合，并在同一响应里报告该位置；逐页比较才能
 * 发现两次请求之间的位置变化。缺失按旧内核处理（`"missing"`，由调用方回退到复核），
 * 存在但归属其他会话或形状不符返回 `"invalid"`，不能当作「位置为空」。
 */
export function branchPageLeafOf(branch: unknown, threadId: string): { leafTurnId: string | null } | "missing" | "invalid" {
  if (branch === undefined) return "missing";
  if (!branch || typeof branch !== "object" || Array.isArray(branch)) return "invalid";
  const raw = branch as Record<string, unknown>;
  if (raw.threadId !== threadId) return "invalid";
  const leaf = raw.leafTurnId;
  if (leaf === null) return { leafTurnId: null };
  return text(leaf, TURN_ID_LIMIT) ? { leafTurnId: leaf } : "invalid";
}

/**
 * 一次分支读取中各页报告的位置是否一致。
 *
 * `leaves` 按请求顺序排列（端点各页在前，回合各页在后）。全部相同才说明每一页都按同一
 * 位置计算；只比较首尾会漏掉切走又切回的情况。空列表视为一致。
 */
export function sameLeafAcrossPages(leaves: readonly (string | null)[]): boolean {
  return leaves.every(leaf => leaf === leaves[0]);
}
