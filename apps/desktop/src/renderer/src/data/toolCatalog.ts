export interface ToolSummary {
  name: string;
  description: string;
  readOnly: boolean;
  requiresApproval: boolean;
  executionMode?: "sequential" | "parallel";
}

const MAX_TOOL_COUNT = 256;
const TOOL_NAME_LIMIT = 200;
const DESCRIPTION_LIMIT = 600;
const UNSAFE_TOOL_TEXT = /[\p{Cc}\p{Cf}]/gu;

function safeToolText(value: unknown): string | null {
  if (typeof value !== "string") return null;
  return value.replace(UNSAFE_TOOL_TEXT, " ").replace(/\s+/g, " ").trim();
}

function safeDescription(value: unknown): string | null {
  const cleaned = safeToolText(value);
  if (cleaned === null) return null;
  const points = Array.from(cleaned);
  return points.length > DESCRIPTION_LIMIT ? `${points.slice(0, DESCRIPTION_LIMIT).join("")}…` : cleaned;
}

/** Validate protocol records and remove schema/internal fields before UI rendering. */
export function toolSummaryOf(value: unknown, requireInputSchema = false): ToolSummary | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  const name = safeToolText(raw.name);
  if (!name || Array.from(name).length > TOOL_NAME_LIMIT) return null;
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
  return {
    name,
    description,
    readOnly: raw.readOnly,
    requiresApproval: raw.requiresApproval,
    ...(executionMode ? { executionMode } : {}),
  };
}

export function toolListWithinLimit(value: unknown): value is unknown[] {
  return Array.isArray(value) && value.length <= MAX_TOOL_COUNT;
}

/** 同一清单内的重复工具名会让 React key 冲突，行与权限标记无法区分。 */
export function uniqueToolNames(items: { name: string }[]): boolean {
  return new Set(items.map(item => item.name)).size === items.length;
}
