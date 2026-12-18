import type { SkillDescriptor, SkillReadResponse, SkillSource } from "@boss-harness/protocol";
import { codePointLength } from "@boss-harness/shared";

const ID_LIMIT = 200;
const NAME_LIMIT = 200;
const DESCRIPTION_LIMIT = 2000;
const DIGEST_LIMIT = 128;
type SkillOverrideSource = "user" | "builtin";
type SkillSourceLike = Pick<SkillDescriptor, "source" | "user" | "builtin">;

function skillSourceValue(value: unknown): SkillSource | null {
  return value === "workspace" || value === "user" || value === "builtin" ? value : null;
}

function skillOverridesValue(value: unknown): SkillOverrideSource[] | null {
  if (value === undefined) return [];
  if (!Array.isArray(value) || value.length > 2) return null;
  const seen = new Set<SkillOverrideSource>();
  for (const item of value) {
    if (item !== "user" && item !== "builtin") return null;
    if (seen.has(item)) return null;
    seen.add(item);
  }
  if (value.length === 2 && value[0] !== "user") return null;
  return [...value as SkillOverrideSource[]];
}

function validSkillOverrides(source: SkillSource, overrides: SkillOverrideSource[]): boolean {
  if (source === "builtin") return overrides.length === 0;
  if (source === "user") return overrides.every(item => item === "builtin");
  return true;
}

function legacySkillSource(raw: Record<string, unknown>): SkillSource | null {
  if (raw.user === true && raw.builtin === true) return null;
  if (raw.user === true) return "user";
  if (raw.builtin === true) return "builtin";
  return "workspace";
}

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
  const explicitSource = raw.source === undefined ? null : skillSourceValue(raw.source);
  if (raw.source !== undefined && explicitSource === null) return null;
  const source = explicitSource ?? legacySkillSource(raw);
  if (source === null) return null;
  if ((raw.user === true && source !== "user") || (raw.builtin === true && source !== "builtin")) return null;
  if ((raw.user === false && source === "user") || (raw.builtin === false && source === "builtin")) return null;
  const overrides = skillOverridesValue(raw.overrides);
  if (overrides === null || !validSkillOverrides(source, overrides)) return null;
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description,
    digest: raw.digest,
    bytes: raw.bytes as number,
    ...(raw.nameTruncated === true ? { nameTruncated: true } : {}),
    ...(raw.descriptionTruncated === true ? { descriptionTruncated: true } : {}),
    source,
    ...(overrides.length > 0 ? { overrides } : {}),
    ...(source === "user" ? { user: true } : {}),
    ...(source === "builtin" ? { builtin: true } : {}),
  };
}

/** 兼容旧内核：缺少 `source` 时按 `user` / `builtin` 布尔标记推断当前来源。 */
export function skillSourceOf(skill?: SkillSourceLike | null): SkillSource {
  if (skill) {
    const source = skillSourceValue(skill.source);
    if (source !== null) return source;
    if (skill.user === true && skill.builtin !== true) return "user";
    if (skill.builtin === true && skill.user !== true) return "builtin";
  }
  return "workspace";
}

export function skillSourceLabel(source: SkillSource): string {
  if (source === "user") return "用户";
  if (source === "builtin") return "内置";
  return "工作区";
}

export function skillOverridesLabel(overrides?: readonly ("user" | "builtin")[]): string {
  const labels: string[] = [];
  if (overrides?.includes("user")) labels.push("用户级");
  if (overrides?.includes("builtin")) labels.push("内置");
  return labels.length > 0 ? `覆盖${labels.join("、")}` : "";
}

/** 技能列表与菜单共用的来源摘要，例如「工作区 · 覆盖用户级、内置」。 */
export function skillSourceSummary(skill: SkillSourceLike & Pick<SkillDescriptor, "overrides">): string {
  const source = skillSourceOf(skill);
  const overrides = skillOverridesLabel(skill.overrides);
  return overrides ? `${skillSourceLabel(source)} · ${overrides}` : skillSourceLabel(source);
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
