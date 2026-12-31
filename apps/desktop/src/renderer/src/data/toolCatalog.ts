export interface ToolAnnotations {
  readOnlyHint: boolean;
  destructiveHint: boolean;
  idempotentHint: boolean;
  openWorldHint: boolean;
}

export interface ToolSummary {
  name: string;
  description: string;
  readOnly: boolean;
  requiresApproval: boolean;
  executionMode?: "sequential" | "parallel";
  title?: string;
  annotations?: ToolAnnotations;
}

export type ToolCatalogSummary = ToolSummary;

const MAX_TOOL_COUNT = 256;
const ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;
const UNSAFE_TOOL_TEXT = /[\p{Cc}\p{Cf}]/gu;
const ANNOTATION_KEYS = ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"] as const;

function safeToolText(value: unknown): string | null {
  if (typeof value !== "string") return null;
  return value.replace(UNSAFE_TOOL_TEXT, " ").replace(/\s+/g, " ").trim();
}

function safeDescription(value: unknown): string | null {
  const cleaned = safeToolText(value);
  if (cleaned === null) return null;
  const points = Array.from(cleaned);
  // 超长描述标记省略，避免把半句话当成完整规则；按 Unicode 码点截断，不切开代理对。
  return points.length > 600 ? `${points.slice(0, 600).join("")}…` : cleaned;
}

function safeTitle(value: unknown): string | undefined {
  const cleaned = safeToolText(value);
  if (cleaned === null || !cleaned) return undefined;
  const points = Array.from(cleaned);
  return points.length > 128 ? `${points.slice(0, 128).join("")}…` : cleaned;
}

function safeAnnotations(value: unknown): ToolAnnotations | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const raw = value as Record<string, unknown>;
  const keys = Object.keys(raw);
  if (keys.length !== ANNOTATION_KEYS.length || keys.some(key => !ANNOTATION_KEYS.includes(key as typeof ANNOTATION_KEYS[number]))) return undefined;
  if (ANNOTATION_KEYS.some(key => typeof raw[key] !== "boolean")) return undefined;
  return {
    readOnlyHint: raw.readOnlyHint as boolean,
    destructiveHint: raw.destructiveHint as boolean,
    idempotentHint: raw.idempotentHint as boolean,
    openWorldHint: raw.openWorldHint as boolean,
  };
}

/** 仅根据注解生成展示提示；不参与权限或审批判定。 */
export function toolAnnotationHints(annotations?: ToolAnnotations): string[] {
  if (!annotations) return [];
  const hints: string[] = [];
  if (!annotations.readOnlyHint) hints.push("写操作");
  if (!annotations.readOnlyHint && annotations.destructiveHint) hints.push("破坏性");
  if (!annotations.idempotentHint) hints.push("非幂等");
  if (annotations.openWorldHint) hints.push("外部");
  return hints;
}

/** Validate protocol records and remove schema/internal fields before UI rendering. */
export function toolSummaryOf(value: unknown, requireInputSchema = false): ToolSummary | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.name !== "string" || !ID_PATTERN.test(raw.name)) return null;
  const description = safeDescription(raw.description);
  if (description === null) return null;
  if (typeof raw.readOnly !== "boolean" || typeof raw.requiresApproval !== "boolean") return null;
  if (raw.readOnly && raw.requiresApproval) return null;
  const hasInputSchema = Object.prototype.hasOwnProperty.call(raw, "inputSchema");
  if (requireInputSchema && !hasInputSchema) return null;
  if (hasInputSchema && (!raw.inputSchema || typeof raw.inputSchema !== "object" || Array.isArray(raw.inputSchema))) return null;
  if (raw.maxModelResultBytes !== undefined && (!Number.isSafeInteger(raw.maxModelResultBytes) || (raw.maxModelResultBytes as number) < 0)) return null;
  const executionMode = raw.executionMode === "sequential" || raw.executionMode === "parallel" ? raw.executionMode : undefined;
  if (raw.executionMode !== undefined && executionMode === undefined) return null;
  const title = safeTitle(raw.title);
  const annotations = safeAnnotations(raw.annotations);
  return {
    name: raw.name, description, readOnly: raw.readOnly, requiresApproval: raw.requiresApproval,
    ...(executionMode ? { executionMode } : {}),
    ...(title ? { title } : {}),
    ...(annotations ? { annotations } : {}),
  };
}

export function toolListWithinLimit(value: unknown): value is unknown[] {
  return Array.isArray(value) && value.length <= MAX_TOOL_COUNT;
}

export function uniqueToolNames(items: { name: string }[]): boolean {
  return new Set(items.map(item => item.name)).size === items.length;
}
