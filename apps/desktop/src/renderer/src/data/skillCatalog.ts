import type { SkillDescriptor, SkillReadResponse } from "@boss-harness/protocol";
import { codePointLength } from "@boss-harness/shared";

const ID_LIMIT = 200;
const NAME_LIMIT = 200;
const DESCRIPTION_LIMIT = 2000;
const DIGEST_LIMIT = 128;

/**
 * `skills/list` 的技能条目校验。
 *
 * 技能页直接读取 `id`、`name`、`description` 做筛选与渲染，用 `id` 记录选中项、
 * 用 `digest` 作为读取、写入与删除的并发校验。`null` 条目会让筛选在读取属性时抛错；
 * 缺 `id` 或重复 `id` 会让选中与摘要指向错误条目。同一响应里的 `problems` 已经
 * 逐项校验，技能条目也必须同等对待。
 */
export function skillDescriptorOf(value: unknown): SkillDescriptor | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.id !== "string" || raw.id.length === 0 || codePointLength(raw.id) > ID_LIMIT) return null;
  if (typeof raw.name !== "string" || codePointLength(raw.name) > NAME_LIMIT) return null;
  if (typeof raw.description !== "string" || codePointLength(raw.description) > DESCRIPTION_LIMIT) return null;
  if (typeof raw.digest !== "string" || raw.digest.length === 0 || raw.digest.length > DIGEST_LIMIT) return null;
  if (!Number.isSafeInteger(raw.bytes) || (raw.bytes as number) < 0) return null;
  if (raw.nameTruncated !== undefined && typeof raw.nameTruncated !== "boolean") return null;
  if (raw.descriptionTruncated !== undefined && typeof raw.descriptionTruncated !== "boolean") return null;
  if (raw.user !== undefined && typeof raw.user !== "boolean") return null;
  if (raw.builtin !== undefined && typeof raw.builtin !== "boolean") return null;
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description,
    digest: raw.digest,
    bytes: raw.bytes as number,
    ...(raw.nameTruncated === true ? { nameTruncated: true } : {}),
    ...(raw.descriptionTruncated === true ? { descriptionTruncated: true } : {}),
    ...(raw.user === true ? { user: true } : {}),
    ...(raw.builtin === true ? { builtin: true } : {}),
  };
}

/** 同一目录内的重复 id 会让选中项与摘要校验指向第一个条目。 */
export function uniqueSkillIds(items: { id: string }[]): boolean {
  return new Set(items.map(item => item.id)).size === items.length;
}

/**
 * `skills/read` 回执：基础字段与目录条目同一口径，正文、上限与归属也必须成立。
 *
 * `NaN` 字节数会被 `toLocaleString` 显示成「NaN」；非法 `limitBytes` 显示成
 * `[object Object]`；错配 `id` 的快照只能靠展示层按 id 隐藏，用户看不到读取失败。
 */
export function skillReadOf(value: unknown, expectedId: string): SkillReadResponse | null {
  const descriptor = skillDescriptorOf(value);
  if (!descriptor || descriptor.id !== expectedId) return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.content !== "string") return null;
  if (!Number.isSafeInteger(raw.limitBytes) || (raw.limitBytes as number) <= 0) return null;
  const root = typeof raw.root === "string" ? raw.root : undefined;
  return { ...descriptor, content: raw.content, limitBytes: raw.limitBytes as number,
    ...(root !== undefined ? { root } : {}) };
}
