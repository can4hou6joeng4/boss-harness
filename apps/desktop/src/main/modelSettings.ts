/**
 * 应用内模型配置的校验、映射与脱敏。
 *
 * 配置保存在桌面主进程：凭据经 Electron safeStorage 加密后写盘，渲染层只看到
 * 是否已设置。这里保持纯函数，不访问 Electron 与文件系统，便于在 Node 里直接
 * 加载核对；加解密与原子写盘由主进程接线完成。
 *
 * 注入规则：应用内保存的字段覆盖启动环境中的同名变量，未保存或已清除的字段
 * 继续继承 `process.env`。线路选择为 inherit 时注入桌面默认线路（openai），
 * 与既有的 `chooseProviderOverride` 行为一致。
 */

import type {
  ModelEffortChoice,
  ModelProviderChoice,
  ModelSettingsInput,
  ModelSettingsView,
} from "@boss-harness/protocol";
import { codePointLength } from "@boss-harness/shared";

/** 内核读取的模型环境变量；重连时逐项从当前配置读取，未设置的键继承启动环境。 */
export const MODEL_ENV_KEYS = [
  "BOSS_HARNESS_PROVIDER",
  "BOSS_HARNESS_OPENAI_BASE_URL",
  "BOSS_HARNESS_OPENAI_MODEL",
  "BOSS_HARNESS_OPENAI_API_KEY",
  "ANTHROPIC_BASE_URL",
  "BOSS_HARNESS_ANTHROPIC_MODEL",
  "ANTHROPIC_API_KEY",
  "BOSS_HARNESS_EFFORT",
] as const;

export const MODEL_PROVIDERS: readonly ModelProviderChoice[] = ["inherit", "openai", "anthropic", "none"];
export const MODEL_EFFORTS: readonly ModelEffortChoice[] = ["", "minimal", "low", "medium", "high", "xhigh", "max"];

const MAX_BASE_URL = 2048;
const MAX_MODEL = 200;
const MAX_KEY = 8192;
const BASE_URL = /^https?:\/\/\S+$/i;
const CONTROL = /[\u0000-\u001f\u007f]/;
const MODEL_WHITESPACE = /[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;

/** 解密后的内存形状；明文凭据只存在主进程内存与子进程环境。 */
export interface ModelRoutePlain { baseUrl: string; model: string; apiKey: string }
export interface ModelSettingsPlain {
  provider: ModelProviderChoice;
  openai: ModelRoutePlain;
  anthropic: ModelRoutePlain;
  effort: ModelEffortChoice;
}

/** 持久化形状：凭据为 safeStorage 加密后的 base64，空串表示未保存。 */
export interface ModelRouteStored { baseUrl: string; model: string; apiKeyEncrypted: string }
export interface ModelSettingsStored {
  version: 1;
  provider: ModelProviderChoice;
  openai: ModelRouteStored;
  anthropic: ModelRouteStored;
  effort: ModelEffortChoice;
}

export type SettingsValidation =
  | { ok: true; value: ModelSettingsInput }
  | { ok: false; message: string };

function routeInput(value: unknown, label: string): { ok: true; value: { baseUrl: string; model: string; apiKey?: string } } | { ok: false; message: string } {
  if (value === undefined || value === null) return { ok: true, value: { baseUrl: "", model: "" } };
  if (typeof value !== "object" || Array.isArray(value)) return { ok: false, message: `${label}必须是对象` };
  const route = value as Record<string, unknown>;
  const text = (
    field: unknown,
    name: string,
    limit: number,
    pattern?: RegExp,
    count: (value: string) => number = value => value.length,
  ): { ok: true; value: string } | { ok: false; message: string } => {
    if (field === undefined || field === null) return { ok: true, value: "" };
    if (typeof field !== "string") return { ok: false, message: `${label}的${name}必须是字符串` };
    const trimmed = field.trim();
    if (count(trimmed) > limit) return { ok: false, message: `${label}的${name}超过 ${limit} 个字符` };
    if (CONTROL.test(trimmed)) return { ok: false, message: `${label}的${name}包含控制字符` };
    if (pattern && trimmed !== "" && !pattern.test(trimmed)) return { ok: false, message: `${label}的${name}必须以 http:// 或 https:// 开头` };
    return { ok: true, value: trimmed };
  };
  const baseUrl = text(route.baseUrl, "端点", MAX_BASE_URL, BASE_URL);
  if (!baseUrl.ok) return baseUrl;
  const model = text(route.model, "模型", MAX_MODEL, undefined, codePointLength);
  if (!model.ok) return model;
  if (MODEL_WHITESPACE.test(model.value)) return { ok: false, message: `${label}的模型不能包含空白字符` };
  if (route.apiKey === undefined) return { ok: true, value: { baseUrl: baseUrl.value, model: model.value } };
  if (typeof route.apiKey !== "string") return { ok: false, message: `${label}的凭据必须是字符串` };
  const apiKey = route.apiKey.trim();
  if (apiKey.length > MAX_KEY) return { ok: false, message: `${label}的凭据超过 ${MAX_KEY} 个字符` };
  if (/\s/.test(apiKey)) return { ok: false, message: `${label}的凭据不能包含空白字符` };
  return { ok: true, value: { baseUrl: baseUrl.value, model: model.value, apiKey } };
}

/** 规范化并校验渲染层提交的完整配置；未知线路、非法端点或超长输入整体拒绝。 */
export function validateSettingsInput(input: unknown): SettingsValidation {
  if (typeof input !== "object" || input === null || Array.isArray(input)) return { ok: false, message: "模型配置必须是对象" };
  const value = input as Record<string, unknown>;
  if (typeof value.provider !== "string" || !(MODEL_PROVIDERS as readonly string[]).includes(value.provider)) {
    return { ok: false, message: "线路必须是 inherit、openai、anthropic 或 none" };
  }
  if (value.effort !== undefined && value.effort !== null &&
      (typeof value.effort !== "string" || !(MODEL_EFFORTS as readonly string[]).includes(value.effort))) {
    return { ok: false, message: "推理强度不在可选档位内" };
  }
  const openai = routeInput(value.openai, "OpenAI 线路");
  if (!openai.ok) return openai;
  const anthropic = routeInput(value.anthropic, "Anthropic 线路");
  if (!anthropic.ok) return anthropic;
  return {
    ok: true,
    value: {
      provider: value.provider as ModelProviderChoice,
      openai: openai.value,
      anthropic: anthropic.value,
      effort: (value.effort ?? "") as ModelEffortChoice,
    },
  };
}

/** 每条线路的凭据动作：undefined 保留已存，空串清除，其余写入新值。 */
export type KeyAction =
  | { route: "openai" | "anthropic"; action: "keep" }
  | { route: "openai" | "anthropic"; action: "clear" }
  | { route: "openai" | "anthropic"; action: "set"; value: string };

export function keyPlan(input: ModelSettingsInput): KeyAction[] {
  const plan: KeyAction[] = [];
  for (const route of ["openai", "anthropic"] as const) {
    const apiKey = input[route].apiKey;
    if (apiKey === undefined) plan.push({ route, action: "keep" });
    else if (apiKey === "") plan.push({ route, action: "clear" });
    else plan.push({ route, action: "set", value: apiKey });
  }
  return plan;
}

/** 把解密后的内存配置映射为内核环境变量；inherit 使用桌面默认线路。 */
export function modelEnv(settings: ModelSettingsPlain | null, fallbackProvider: string): Record<string, string> {
  const requested = (settings === null || settings.provider === "inherit" ? fallbackProvider : settings.provider)
    .trim().toLowerCase();
  // 与内核 resolve_config 同一规则：`codex` 是 openai 的别名，大小写与空白不改变线路。
  const provider = requested === "codex" ? "openai" : requested;
  const env: Record<string, string> = { BOSS_HARNESS_PROVIDER: provider };
  if (settings !== null && provider === "openai") {
    if (settings.openai.baseUrl) env.BOSS_HARNESS_OPENAI_BASE_URL = settings.openai.baseUrl;
    if (settings.openai.model) env.BOSS_HARNESS_OPENAI_MODEL = settings.openai.model;
    if (settings.openai.apiKey) env.BOSS_HARNESS_OPENAI_API_KEY = settings.openai.apiKey;
  }
  if (settings !== null && provider === "anthropic") {
    if (settings.anthropic.baseUrl) env.ANTHROPIC_BASE_URL = settings.anthropic.baseUrl;
    if (settings.anthropic.model) env.BOSS_HARNESS_ANTHROPIC_MODEL = settings.anthropic.model;
    if (settings.anthropic.apiKey) env.ANTHROPIC_API_KEY = settings.anthropic.apiKey;
  }
  if (settings !== null && settings.effort) env.BOSS_HARNESS_EFFORT = settings.effort;
  return env;
}

const emptyRoute = (): ModelRoutePlain => ({ baseUrl: "", model: "", apiKey: "" });

/** 脱敏视图：只输出端点、模型名与是否已设置凭据，绝不携带明文。 */
export function settingsView(
  settings: ModelSettingsPlain | null,
  stored: boolean,
  encryptionAvailable: boolean,
  keyState: "none" | "stored" | "unreadable",
): ModelSettingsView {
  const route = (value: ModelRoutePlain): ModelSettingsView["openai"] => ({
    baseUrl: value.baseUrl, model: value.model,
    apiKeySet: keyState !== "unreadable" && value.apiKey !== "",
  });
  return {
    provider: settings?.provider ?? "inherit",
    openai: route(settings?.openai ?? emptyRoute()),
    anthropic: route(settings?.anthropic ?? emptyRoute()),
    effort: settings?.effort ?? "",
    stored,
    encryptionAvailable,
    keyState,
  };
}

function isRouteStored(value: unknown): value is ModelRouteStored {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const route = value as Record<string, unknown>;
  return typeof route.baseUrl === "string" && typeof route.model === "string" && typeof route.apiKeyEncrypted === "string";
}

/** 解析持久化文件；版本、形状或枚举不符时整体视为无效，不猜测字段。 */
export function parseStoredSettings(text: string): ModelSettingsStored | null {
  let value: unknown;
  try { value = JSON.parse(text); } catch { return null; }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const settings = value as Record<string, unknown>;
  if (settings.version !== 1) return null;
  if (typeof settings.provider !== "string" || !(MODEL_PROVIDERS as readonly string[]).includes(settings.provider)) return null;
  if (typeof settings.effort !== "string" || !(MODEL_EFFORTS as readonly string[]).includes(settings.effort)) return null;
  if (!isRouteStored(settings.openai) || !isRouteStored(settings.anthropic)) return null;
  return {
    version: 1,
    provider: settings.provider as ModelProviderChoice,
    openai: settings.openai,
    anthropic: settings.anthropic,
    effort: settings.effort as ModelEffortChoice,
  };
}

export function serializeStoredSettings(settings: ModelSettingsStored): string {
  return `${JSON.stringify(settings, null, 2)}\n`;
}

/** 合并持久化配置与当前解密结果；解密失败（null）的凭据按未设置处理。 */
export function plainFromStored(
  stored: ModelSettingsStored,
  keys: { openai: string | null; anthropic: string | null },
): ModelSettingsPlain {
  return {
    provider: stored.provider,
    openai: { baseUrl: stored.openai.baseUrl, model: stored.openai.model, apiKey: keys.openai ?? "" },
    anthropic: { baseUrl: stored.anthropic.baseUrl, model: stored.anthropic.model, apiKey: keys.anthropic ?? "" },
    effort: stored.effort,
  };
}
