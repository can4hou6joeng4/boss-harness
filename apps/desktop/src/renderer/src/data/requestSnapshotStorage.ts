import { formatCount } from "@boss-harness/shared";
import type { RequestSnapshotDeleteParams, RequestSnapshotSkipReason, RequestSnapshotUsage } from "@boss-harness/protocol";

/**
 * 请求快照目录的容量读数、扫描候选与清理回执。
 *
 * 内核只返回宿主扫描到的 id、字节数、时间与引用计数，不返回路径；这里同样只接受
 * 自洽的有界形状，任何字段异常都返回 null，让界面按「读取失败」处理而不是展示
 * 不可信容量或可清理候选。清理参数只由扫描结果里的候选生成，受保护项必须逐项确认。
 */
export const MAX_REQUEST_SNAPSHOT_CANDIDATES = 100;
export const MAX_REQUEST_SNAPSHOT_DELETE_IDS = 100;
const MAX_AGE_SECONDS = 10 * 365 * 24 * 3600;
const SNAPSHOT_ID_PATTERN = /^[0-9a-f]{64}$/;
const SKIP_REASONS: readonly RequestSnapshotSkipReason[] = [
  "not_in_scan", "missing", "unreadable", "not_regular_file",
  "changed", "reference_changed", "referenced_unconfirmed", "unlink_failed",
];

export interface RequestSnapshotUsageView {
  bytes: number;
  objects: number;
  maxBytes: number;
  maxObjects: number;
  maxObjectBytes: number;
  remainingBytes: number;
  remainingObjects: number;
  full: boolean;
}

export interface RequestSnapshotCandidateView {
  id: string;
  bytes: number;
  ageSeconds: number;
  referencedThreadCount: number;
  referencedTurnCount: number;
  protected: boolean;
}

export interface RequestSnapshotScanView {
  scanToken: string;
  expiresInSeconds: number;
  usage: RequestSnapshotUsageView;
  candidateCount: number;
  candidates: RequestSnapshotCandidateView[];
  candidatesTruncated: boolean;
  referenceScanIncomplete: boolean;
}

export interface RequestSnapshotSkippedView {
  id: string;
  reason: RequestSnapshotSkipReason;
}

export interface RequestSnapshotDeleteView {
  deletedIds: string[];
  freedBytes: number;
  skipped: RequestSnapshotSkippedView[];
  usage: RequestSnapshotUsageView;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isCount(value: unknown, maximum = Number.MAX_SAFE_INTEGER): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value <= maximum;
}

export function isRequestSnapshotId(value: unknown): value is string {
  return typeof value === "string" && SNAPSHOT_ID_PATTERN.test(value);
}

function readUsage(value: unknown): RequestSnapshotUsageView | null {
  if (!isRecord(value)) return null;
  const fields = ["bytes", "objects", "maxBytes", "maxObjects", "maxObjectBytes",
    "remainingBytes", "remainingObjects"] as const;
  if (!fields.every(field => isCount(value[field]))) return null;
  const usage = value as unknown as RequestSnapshotUsage & { full: unknown };
  if (usage.maxBytes < 1 || usage.maxObjects < 1 || usage.maxObjectBytes < 1) return null;
  if (usage.bytes > usage.maxBytes || usage.objects > usage.maxObjects) return null;
  if (usage.remainingBytes !== usage.maxBytes - usage.bytes ||
    usage.remainingObjects !== usage.maxObjects - usage.objects) return null;
  if (typeof usage.full !== "boolean") return null;
  if (usage.full !== (usage.bytes >= usage.maxBytes || usage.objects >= usage.maxObjects)) return null;
  return { ...usage };
}

function readCandidate(value: unknown): RequestSnapshotCandidateView | null {
  if (!isRecord(value) || !isRequestSnapshotId(value.id)) return null;
  if (!isCount(value.bytes) || !isCount(value.ageSeconds, MAX_AGE_SECONDS)) return null;
  if (!isCount(value.referencedThreadCount) || !isCount(value.referencedTurnCount)) return null;
  if (typeof value.protected !== "boolean") return null;
  return {
    id: value.id, bytes: value.bytes, ageSeconds: value.ageSeconds,
    referencedThreadCount: value.referencedThreadCount,
    referencedTurnCount: value.referencedTurnCount, protected: value.protected,
  };
}

export function readRequestSnapshotScan(value: unknown): RequestSnapshotScanView | null {
  if (!isRecord(value)) return null;
  if (!isRequestSnapshotId(value.scanToken)) return null;
  if (!isCount(value.scannedAt) || !isCount(value.expiresInSeconds) || value.expiresInSeconds < 1) return null;
  const usage = readUsage(value.usage);
  if (!usage) return null;
  if (!isCount(value.candidateCount) || typeof value.candidatesTruncated !== "boolean" ||
    typeof value.referenceScanIncomplete !== "boolean") return null;
  if (!Array.isArray(value.candidates) || value.candidates.length > MAX_REQUEST_SNAPSHOT_CANDIDATES) return null;
  const expectedListed = Math.min(value.candidateCount, MAX_REQUEST_SNAPSHOT_CANDIDATES);
  if (value.candidates.length !== expectedListed) return null;
  if (value.candidatesTruncated !== value.candidateCount > MAX_REQUEST_SNAPSHOT_CANDIDATES) return null;
  const candidates: RequestSnapshotCandidateView[] = [];
  const seen = new Set<string>();
  for (const raw of value.candidates) {
    const candidate = readCandidate(raw);
    if (!candidate || seen.has(candidate.id)) return null;
    if (value.referenceScanIncomplete && !candidate.protected) return null;
    seen.add(candidate.id);
    candidates.push(candidate);
  }
  return {
    scanToken: value.scanToken, expiresInSeconds: value.expiresInSeconds, usage, candidateCount: value.candidateCount,
    candidates, candidatesTruncated: value.candidatesTruncated,
    referenceScanIncomplete: value.referenceScanIncomplete,
  };
}

export function readRequestSnapshotDelete(value: unknown): RequestSnapshotDeleteView | null {
  if (!isRecord(value)) return null;
  if (!Array.isArray(value.deletedIds) || value.deletedIds.length > MAX_REQUEST_SNAPSHOT_DELETE_IDS ||
    !value.deletedIds.every(isRequestSnapshotId) || new Set(value.deletedIds).size !== value.deletedIds.length ||
    !isCount(value.freedBytes)) return null;
  const usage = readUsage(value.usage);
  if (!usage) return null;
  if (!Array.isArray(value.skipped) || value.skipped.length > MAX_REQUEST_SNAPSHOT_CANDIDATES) return null;
  const skipped: RequestSnapshotSkippedView[] = [];
  const deleted = new Set(value.deletedIds);
  for (const raw of value.skipped) {
    if (!isRecord(raw) || !isRequestSnapshotId(raw.id) || deleted.has(raw.id) ||
      typeof raw.reason !== "string" || !SKIP_REASONS.includes(raw.reason as RequestSnapshotSkipReason)) return null;
    skipped.push({ id: raw.id, reason: raw.reason as RequestSnapshotSkipReason });
  }
  return { deletedIds: [...value.deletedIds], freedBytes: value.freedBytes, skipped, usage };
}

/** 由勾选结果构造清理参数；只接受扫描里出现过的候选，受保护项未逐项确认时返回 null。 */
export function requestSnapshotDeleteParams(
  scan: RequestSnapshotScanView,
  selectedIds: readonly string[],
  confirmedProtectedIds: readonly string[],
): RequestSnapshotDeleteParams | null {
  const candidates = new Map(scan.candidates.map(candidate => [candidate.id, candidate]));
  const confirmed = new Set(confirmedProtectedIds);
  const ids: string[] = [];
  const confirmedReferencedIds: string[] = [];
  for (const id of selectedIds) {
    const candidate = candidates.get(id);
    if (!candidate || ids.includes(id)) return null;
    if (candidate.protected) {
      if (!confirmed.has(id)) return null;
      confirmedReferencedIds.push(id);
    }
    ids.push(id);
  }
  if (ids.length === 0 || ids.length > MAX_REQUEST_SNAPSHOT_DELETE_IDS) return null;
  return confirmedReferencedIds.length > 0
    ? { scanToken: scan.scanToken, ids, confirmedReferencedIds }
    : { scanToken: scan.scanToken, ids };
}

export function formatStorageBytes(bytes: number): string {
  if (!isCount(bytes)) return "未知";
  if (bytes < 1024) return `${formatCount(bytes)} B`;
  const units = ["KiB", "MiB", "GiB", "TiB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return value >= 10 ? `${formatCount(Math.round(value))} ${units[unit]}` : `${value.toFixed(1)} ${units[unit]}`;
}

export function formatSnapshotAge(ageSeconds: number): string {
  if (!isCount(ageSeconds, MAX_AGE_SECONDS)) return "未知时间";
  if (ageSeconds < 60) return `${formatCount(ageSeconds)} 秒前`;
  if (ageSeconds < 3600) return `${formatCount(Math.floor(ageSeconds / 60))} 分钟前`;
  if (ageSeconds < 86400) return `${formatCount(Math.floor(ageSeconds / 3600))} 小时前`;
  return `${formatCount(Math.floor(ageSeconds / 86400))} 天前`;
}

export function snapshotUsageLabel(usage: RequestSnapshotUsageView): string {
  return `${formatStorageBytes(usage.bytes)} / ${formatStorageBytes(usage.maxBytes)} · ${formatCount(usage.objects)} / ${formatCount(usage.maxObjects)} 个`;
}

export function snapshotUsageStateLabel(usage: RequestSnapshotUsageView): string {
  return usage.full ? "已满" : "可用";
}

export function snapshotCandidateLabel(candidate: RequestSnapshotCandidateView): string {
  const references = `引用 ${formatCount(candidate.referencedThreadCount)} 个会话 / ${formatCount(candidate.referencedTurnCount)} 个回合`;
  return `${formatStorageBytes(candidate.bytes)} · ${formatSnapshotAge(candidate.ageSeconds)}${candidate.protected ? ` · ${references}` : ""}`;
}

export function snapshotSkipReasonLabel(reason: string): string {
  switch (reason) {
    case "not_in_scan": return "不在扫描结果中";
    case "missing": return "文件已不存在";
    case "unreadable": return "无法读取";
    case "not_regular_file": return "不是常规文件";
    case "changed": return "扫描后已变化";
    case "reference_changed": return "引用状态已变化";
    case "referenced_unconfirmed": return "受引用保护，未逐项确认";
    case "unlink_failed": return "删除失败";
    default: return "已跳过";
  }
}
