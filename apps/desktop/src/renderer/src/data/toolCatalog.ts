export interface ToolSummary {
  name: string;
  description: string;
  readOnly: boolean;
  requiresApproval: boolean;
  executionMode?: "sequential" | "parallel";
}

const MAX_TOOL_COUNT = 256;
const DESCRIPTION_LIMIT = 600;
const UNSAFE_DESCRIPTION = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u061C\u200E\u200F\u202A-\u202E\u2066-\u2069]/g;

function safeDescription(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const cleaned = value.replace(UNSAFE_DESCRIPTION, " ").replace(/\s+/g, " ").trim();
  const points = Array.from(cleaned);
  return points.length > DESCRIPTION_LIMIT ? `${points.slice(0, DESCRIPTION_LIMIT).join("")}…` : cleaned;
}

/** Validate protocol records and remove schema/internal fields before UI rendering. */
export function toolSummaryOf(value: unknown, requireInputSchema = false): ToolSummary | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.name !== "string" || raw.name.length === 0 || Array.from(raw.name).length > 200) return null;
  const description = safeDescription(raw.description);
  if (description === null) return null;
  if (typeof raw.readOnly !== "boolean" || typeof raw.requiresApproval !== "boolean") return null;
  const hasInputSchema = Object.prototype.hasOwnProperty.call(raw, "inputSchema");
  if (requireInputSchema && !hasInputSchema) return null;
  if (hasInputSchema && (!raw.inputSchema || typeof raw.inputSchema !== "object" || Array.isArray(raw.inputSchema))) return null;
  if (raw.maxModelResultBytes !== undefined && (!Number.isSafeInteger(raw.maxModelResultBytes) || (raw.maxModelResultBytes as number) < 0)) return null;
  const executionMode = raw.executionMode === "sequential" || raw.executionMode === "parallel" ? raw.executionMode : undefined;
  if (raw.executionMode !== undefined && executionMode === undefined) return null;
  return {
    name: raw.name,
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
