import { UI_STORAGE_PREFIX } from "./uiStorage";

/**
 * 导出对话框上次使用的视图与格式。
 *
 * 只保存两个枚举值：不保存会话、标题、保存路径或导出正文。读取时未知键忽略，
 * 任一值非法则整体回退默认，避免把半份偏好静默带入下一次导出。
 */
export interface ExportDefaults {
  view: "branch" | "log";
  format: "markdown" | "json" | "html";
}

export const EXPORT_DEFAULTS_KEY = `${UI_STORAGE_PREFIX}exportDefaults`;
export const DEFAULT_EXPORT_DEFAULTS: ExportDefaults = { view: "branch", format: "markdown" };

/** 解析存储值；非字符串、非对象、JSON 损坏或值超出枚举都整体回退默认。 */
export function parseExportDefaults(raw: string | null | undefined): ExportDefaults {
  if (typeof raw !== "string") return DEFAULT_EXPORT_DEFAULTS;
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return DEFAULT_EXPORT_DEFAULTS;
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return DEFAULT_EXPORT_DEFAULTS;
  const record = value as Record<string, unknown>;
  const valid = record.view === "branch" || record.view === "log";
  const formatValid = record.format === "markdown" || record.format === "json" || record.format === "html";
  if (!valid || !formatValid) return DEFAULT_EXPORT_DEFAULTS;
  return { view: record.view as ExportDefaults["view"], format: record.format as ExportDefaults["format"] };
}

/** 写回存储的规范 JSON；只有两个已知枚举值。 */
export function serializeExportDefaults(view: ExportDefaults["view"], format: ExportDefaults["format"]): string {
  return JSON.stringify({ view, format });
}

/** 读取偏好；隐私模式或存储被禁用时按默认值运行，不影响对话框打开。 */
export function readExportDefaults(): ExportDefaults {
  try {
    return parseExportDefaults(localStorage.getItem(EXPORT_DEFAULTS_KEY));
  } catch {
    return DEFAULT_EXPORT_DEFAULTS;
  }
}

/** 记住本次实际使用的选择；写入失败不提示、不阻断保存结果。 */
export function rememberExportDefaults(view: ExportDefaults["view"], format: ExportDefaults["format"]): void {
  try {
    localStorage.setItem(EXPORT_DEFAULTS_KEY, serializeExportDefaults(view, format));
  } catch {
    // 本机存储不可用：下次仍按默认值或旧值打开。
  }
}
