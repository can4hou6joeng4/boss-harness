/**
 * 应用内模型配置的校验、映射与脱敏。
 *
 * 配置保存在桌面主进程：凭据经 Electron safeStorage 加密后写盘，渲染层只看到
 * 是否已设置。这里保持纯函数，不访问 Electron 与文件系统，便于在 Node 里直接
 * 加载核对；加解密与原子写盘由主进程接线完成。
 *
 * 端点只允许 `http:` / `https:`，不允许 userinfo、query 或 fragment；原始端点只能
 * 包含 ASCII，主机只接受 ASCII/Punycode，路径只接受 ASCII 安全字符或 `%HH`。
 * 规范化后只持久化 origin 与 pathname。凭据只能保存在加密的 `apiKey` 字段，旧配置
 * 若带有端点内凭据，整体拒绝加载并要求重新输入，不回显原值。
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
export const MODEL_EFFORTS: readonly ModelEffortChoice[] = ["", "none", "minimal", "low", "medium", "high", "xhigh", "max"];

const MAX_BASE_URL = 2048;
const MAX_MODEL = 200;
const MAX_KEY = 8192;
const CONTROL = /[\u0000-\u001f\u007f]/;
const MODEL_WHITESPACE = /[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;
const NON_ASCII = /[^\x00-\x7f]/;
const SAFE_PATH = /^(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*$/;
const HOST_NAME = /^[a-z0-9._-]+$/;

function hasDotSegment(path: string): boolean {
  return path.split("/").some(segment => {
    const decoded = segment.replace(/%2e/gi, ".");
    return decoded === "." || decoded === "..";
  });
}

function ambiguousIpv4Host(host: string): boolean {
  const withoutTrailingDot = host.endsWith(".") ? host.slice(0, -1) : host;
  const last = withoutTrailingDot.split(".").at(-1) ?? "";
  if (!/^(?:[0-9]+|0x[0-9a-f]+)$/i.test(last)) return false;
  if (host.endsWith(".")) return true;
  const parts = host.split(".");
  if (parts.length !== 4) return true;
  return parts.some(part => !/^(?:0|[1-9][0-9]{0,2})$/.test(part) || Number(part) > 255);
}

function validHostLabels(host: string): boolean {
  const labels = host.split(".");
  if (labels.length > 1 && labels.at(-1) === "") labels.pop();
  return labels.length > 0 && labels.every(label => label.length >= 1 && label.length <= 63);
}

function normalizedHostname(host: string): string | null {
  if (NON_ASCII.test(host)) return null;
  const normalized = host.toLowerCase();
  if (!validHostLabels(normalized)) return null;
  if (!HOST_NAME.test(normalized) || ambiguousIpv4Host(normalized)) return null;
  return normalized;
}

/** 仅允许 http(s)、不含 userinfo / query / fragment 的端点；返回规范化结果或固定原因。 */
export function normalizeBaseUrl(raw: string): { ok: true; value: string } | { ok: false; message: string } {
  if (NON_ASCII.test(raw)) {
    return {
      ok: false,
      message: "端点只能包含 ASCII 字符；Unicode 主机请改用 punycode，路径请改用 UTF-8 百分号编码",
    };
  }
  const trimmed = raw.trim();
  if (trimmed === "") return { ok: true, value: "" };
  if (codePointLength(trimmed) > MAX_BASE_URL) {
    return { ok: false, message: `端点超过 ${MAX_BASE_URL} 个字符` };
  }
  if (!/^https?:\/\//i.test(trimmed)) {
    return { ok: false, message: "端点必须以 http:// 或 https:// 开头" };
  }
  if (/\s/.test(trimmed) || CONTROL.test(trimmed)) return { ok: false, message: "端点不能包含空白或控制字符" };
  if (trimmed.includes("\\")) return { ok: false, message: "端点不能包含反斜杠" };
  const afterScheme = trimmed.slice(trimmed.indexOf("://") + 3);
  const authorityEnd = afterScheme.search(/[\/?#]/);
  const authority = authorityEnd === -1 ? afterScheme : afterScheme.slice(0, authorityEnd);
  const rawPath = authorityEnd === -1 ? "" : afterScheme.slice(authorityEnd).split(/[?#]/, 1)[0] ?? "";
  if (authority === "") {
    return { ok: false, message: "端点必须包含主机名" };
  }
  if (authority.includes("@")) {
    return { ok: false, message: "端点不能包含用户名或密码；请把凭据填入凭据字段" };
  }
  if (rawPath.includes(";") || /%3b/i.test(rawPath)) {
    return { ok: false, message: "端点路径不能包含分号参数；凭据请填入凭据字段" };
  }
  if (!SAFE_PATH.test(rawPath)) {
    return { ok: false, message: "端点路径只能包含 ASCII 字符与合法的百分号编码" };
  }
  if (hasDotSegment(rawPath)) {
    return { ok: false, message: "端点路径不能包含点段（. 或 ..）" };
  }
  let expectedHost: string | null = null;
  if (!authority.startsWith("[")) {
    const host = authority.includes(":") ? authority.slice(0, authority.lastIndexOf(":")) : authority;
    if (/%/.test(host)) return { ok: false, message: "端点主机不能包含百分号编码" };
    expectedHost = normalizedHostname(host);
    if (expectedHost === null) {
      return { ok: false, message: "端点主机名不符合安全要求" };
    }
    if (ambiguousIpv4Host(expectedHost)) {
      return { ok: false, message: "端点不能使用缩写、前导零或超范围的 IPv4 地址" };
    }
  }
  let parsed: URL;
  try { parsed = new URL(trimmed); }
  catch { return { ok: false, message: "端点必须是合法的 http:// 或 https:// URL" }; }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, message: "端点必须以 http:// 或 https:// 开头" };
  }
  if (parsed.username !== "" || parsed.password !== "") {
    return { ok: false, message: "端点不能包含用户名或密码；请把凭据填入凭据字段" };
  }
  // 空 `?` / `#` 在 WHATWG URL 的 search / hash 中为空串，但仍残留在原始输入中，
  // 直接拒绝以免把无意义分隔符写入持久化或转发给 SDK。
  if (parsed.search !== "" || parsed.hash !== "" || /[?#]/.test(trimmed)) {
    return { ok: false, message: "端点不能包含查询参数或片段；业务参数请由网关或模型配置处理" };
  }
  if (expectedHost !== null && parsed.hostname !== expectedHost) {
    return { ok: false, message: "端点主机名不符合安全要求" };
  }
  // 路径先经过 ASCII / 百分号编码白名单；再核对 WHATWG 没有改写转义或标点。
  if (parsed.pathname !== (rawPath || "/")) {
    return { ok: false, message: "端点路径无法安全规范化" };
  }
  const value = `${parsed.origin}${parsed.pathname}`;
  if (codePointLength(value) > MAX_BASE_URL) return { ok: false, message: `端点超过 ${MAX_BASE_URL} 个字符` };
  return { ok: true, value };
}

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
    count: (value: string) => number = value => value.length,
  ): { ok: true; value: string } | { ok: false; message: string } => {
    if (field === undefined || field === null) return { ok: true, value: "" };
    if (typeof field !== "string") return { ok: false, message: `${label}的${name}必须是字符串` };
    const trimmed = field.trim();
    if (count(trimmed) > limit) return { ok: false, message: `${label}的${name}超过 ${limit} 个字符` };
    if (CONTROL.test(trimmed)) return { ok: false, message: `${label}的${name}包含控制字符` };
    return { ok: true, value: trimmed };
  };
  if (route.baseUrl !== undefined && route.baseUrl !== null && typeof route.baseUrl !== "string") {
    return { ok: false, message: `${label}的端点必须是字符串` };
  }
  const rawBaseUrl = typeof route.baseUrl === "string" ? route.baseUrl : "";
  const baseUrl = normalizeBaseUrl(rawBaseUrl);
  if (!baseUrl.ok) return { ok: false, message: `${label}的${baseUrl.message}` };
  const model = text(route.model, "模型", MAX_MODEL, codePointLength);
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
    const baseUrl = normalizeBaseUrl(settings.openai.baseUrl);
    if (baseUrl.ok && baseUrl.value) env.BOSS_HARNESS_OPENAI_BASE_URL = baseUrl.value;
    if (settings.openai.model) env.BOSS_HARNESS_OPENAI_MODEL = settings.openai.model;
    if (settings.openai.apiKey) env.BOSS_HARNESS_OPENAI_API_KEY = settings.openai.apiKey;
  }
  if (settings !== null && provider === "anthropic") {
    const baseUrl = normalizeBaseUrl(settings.anthropic.baseUrl);
    if (baseUrl.ok && baseUrl.value) env.ANTHROPIC_BASE_URL = baseUrl.value;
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
  loadState: ModelSettingsLoadState,
): ModelSettingsView {
  const route = (value: ModelRoutePlain): ModelSettingsView["openai"] => {
    const safeBaseUrl = normalizeBaseUrl(value.baseUrl);
    return {
      baseUrl: safeBaseUrl.ok ? safeBaseUrl.value : "",
      model: value.model,
      apiKeySet: keyState !== "unreadable" && value.apiKey !== "",
    };
  };
  return {
    provider: settings?.provider ?? "inherit",
    openai: route(settings?.openai ?? emptyRoute()),
    anthropic: route(settings?.anthropic ?? emptyRoute()),
    effort: settings?.effort ?? "",
    stored,
    encryptionAvailable,
    keyState,
    loadState,
  };
}

/** 应用内配置的读取状态：确认缺失 / 已加载 / 读不到 / 畸形 / 未来版本。 */
export type ModelSettingsLoadState = "missing" | "valid" | "unreadable" | "malformed" | "future-version";

function isRouteStored(value: unknown): value is ModelRouteStored {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const route = value as Record<string, unknown>;
  return typeof route.baseUrl === "string" && typeof route.model === "string" && typeof route.apiKeyEncrypted === "string";
}

export function parseStoredSettings(text: string): ModelSettingsStored | null {
  const result = parseStoredSettingsDetailed(text);
  return result.kind === "ok" ? result.settings : null;
}

/** 持久化文件版本；只有严格更大的合法整数版本才归类为未来版本。 */
export const MODEL_SETTINGS_VERSION = 1;
const FUTURE_VERSION = /^(?:0|[1-9][0-9]*)$/;

export type StoredSettingsParse =
  | { kind: "ok"; settings: ModelSettingsStored }
  | { kind: "invalid" }
  /** 版本字段是严格合法（无符号整数字面量、无溢出）但大于当前版本的未来版本。 */
  | { kind: "future-version"; version: number };

/** 解析持久化文件；版本、形状或枚举不符时整体视为无效，不猜测字段。 */
export function parseStoredSettingsDetailed(text: string): StoredSettingsParse {
  let value: unknown;
  try { value = JSON.parse(text); } catch { return { kind: "invalid" }; }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return { kind: "invalid" };
  const settings = value as Record<string, unknown>;
  if (settings.version !== MODEL_SETTINGS_VERSION) {
    // 只有无符号整数字面量写法、无溢出的未来版本才归类为 future-version；
    // 浮点、指数、负数、布尔等畸形版本一律按 invalid 失败关闭，不猜测语义。
    if (typeof settings.version === "number" && Number.isSafeInteger(settings.version)
        && settings.version > MODEL_SETTINGS_VERSION
        && FUTURE_VERSION.test(String(settings.version))) {
      return { kind: "future-version", version: settings.version };
    }
    return { kind: "invalid" };
  }
  if (typeof settings.provider !== "string" || !(MODEL_PROVIDERS as readonly string[]).includes(settings.provider)) return { kind: "invalid" };
  if (typeof settings.effort !== "string" || !(MODEL_EFFORTS as readonly string[]).includes(settings.effort)) return { kind: "invalid" };
  if (!isRouteStored(settings.openai) || !isRouteStored(settings.anthropic)) return { kind: "invalid" };
  const openai = normalizeBaseUrl(settings.openai.baseUrl);
  const anthropic = normalizeBaseUrl(settings.anthropic.baseUrl);
  // 历史文件中的 userinfo / query / fragment 端点不得进入内存、环境变量或视图；
  // 归一后写回，避免旧值继续以原样落盘或回显。
  if (!openai.ok || !anthropic.ok) return { kind: "invalid" };
  return {
    kind: "ok",
    settings: {
      version: 1,
      provider: settings.provider as ModelProviderChoice,
      openai: { ...settings.openai, baseUrl: openai.value },
      anthropic: { ...settings.anthropic, baseUrl: anthropic.value },
      effort: settings.effort as ModelEffortChoice,
    },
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
