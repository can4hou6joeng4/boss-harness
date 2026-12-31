/**
 * `session/error` 通知的形状校验。
 *
 * 提示条把正文直接渲染为 React 子节点：对象或数组会抛
 * `Objects are not valid as a React child`，让整屏落入应用级错误边界；
 * 非字符串的会话标识会污染错误缓存与提示归属。无法识别的通知整条丢弃，
 * 保留上一次有效提示。结构化错误分类只接受协议字段白名单，任何字段不合法
 * 都整块丢弃并回退到原有正文。
 */
import { codePointLength } from "@boss-harness/shared";

const ID_LIMIT = 200;
/** 提示条是单行摘要：折叠空白并按字符上限截断，避免损坏正文撑破布局。 */
const MESSAGE_LIMIT = 600;

/** 内核通知缺少正文时的通用说明；正文为空白字符串时同样使用。 */
export const SESSION_ERROR_FALLBACK = "任务遇到错误，请检查后重试。";

export interface SessionProviderFailure {
  provider: "openai" | "anthropic";
  source: "http_error" | "stream_error" | "transport_error";
  code?: "CONTEXT_OVERFLOW";
  providerCode?: string;
  statusCode?: number;
  retryable?: boolean;
  transportCause?: string;
  transportCode?: string;
}

export interface SessionErrorNotice {
  threadId: string;
  message: string;
  errorInfo?: SessionProviderFailure;
}

const PROVIDERS: ReadonlySet<string> = new Set(["openai", "anthropic"]);
const SOURCES: ReadonlySet<string> = new Set(["http_error", "stream_error", "transport_error"]);
const PROVIDER_CODE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const TRANSPORT_CODES: ReadonlySet<string> = new Set([
  "ECONNABORTED", "ECONNREFUSED", "ECONNRESET", "EHOSTUNREACH", "ENETUNREACH",
  "ETIMEDOUT", "EPIPE", "EAI_AGAIN", "EAI_NONAME",
]);
const TRANSPORT_LABELS: Record<string, string> = {
  connect_timeout: "连接建立超时",
  read_timeout: "读取响应超时",
  write_timeout: "发送请求超时",
  pool_timeout: "等待连接资源超时",
  timeout: "传输超时",
  dns_error: "域名解析失败",
  tls_error: "TLS 连接失败",
  connect_error: "连接建立失败",
  read_error: "读取响应失败",
  write_error: "发送请求失败",
  protocol_error: "传输协议错误",
  connection_error: "连接中断",
  os_error: "底层网络错误",
  unknown: "传输原因未识别",
};
const QUOTA_CODES: ReadonlySet<string> = new Set([
  "insufficient_quota", "billing_hard_limit_reached", "billing_error", "usage_limit_error", "credits_exhausted",
]);
const RATE_LIMIT_CODES: ReadonlySet<string> = new Set(["rate_limit_exceeded", "rate_limit_error"]);
const SERVER_CODES: ReadonlySet<string> = new Set(["server_error", "service_unavailable_error", "overloaded_error"]);

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

function compact(value: string): string {
  const collapsed = value.replace(/\s+/g, " ").trim();
  if (codePointLength(collapsed) <= MESSAGE_LIMIT) return collapsed;
  return `${sliceCodePoints(collapsed, MESSAGE_LIMIT - 1).trimEnd()}…`;
}

/** 校验协议 `ProviderFailureInfo` 的关键字段白名单；任一字段不合法返回 undefined。 */
function providerFailureOf(value: unknown): SessionProviderFailure | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const raw = value as Record<string, unknown>;
  if (typeof raw.provider !== "string" || !PROVIDERS.has(raw.provider)) return undefined;
  if (typeof raw.source !== "string" || !SOURCES.has(raw.source)) return undefined;
  const failure: SessionProviderFailure = {
    provider: raw.provider as SessionProviderFailure["provider"],
    source: raw.source as SessionProviderFailure["source"],
  };
  if (raw.code !== undefined) {
    if (raw.code !== "CONTEXT_OVERFLOW") return undefined;
    failure.code = raw.code;
  }
  if (raw.providerCode !== undefined) {
    if (typeof raw.providerCode !== "string" || !PROVIDER_CODE_PATTERN.test(raw.providerCode)) return undefined;
    failure.providerCode = raw.providerCode;
  }
  if (raw.statusCode !== undefined) {
    if (typeof raw.statusCode !== "number" || !Number.isInteger(raw.statusCode)
      || raw.statusCode < 100 || raw.statusCode > 599) return undefined;
    failure.statusCode = raw.statusCode;
  }
  if (raw.retryable !== undefined) {
    if (typeof raw.retryable !== "boolean") return undefined;
    failure.retryable = raw.retryable;
  }
  if (raw.transportCause !== undefined) {
    if (typeof raw.transportCause !== "string" || TRANSPORT_LABELS[raw.transportCause] === undefined) return undefined;
    failure.transportCause = raw.transportCause;
  }
  if (raw.transportCode !== undefined) {
    if (typeof raw.transportCode !== "string" || !TRANSPORT_CODES.has(raw.transportCode)) return undefined;
    failure.transportCode = raw.transportCode;
  }
  return failure;
}

/** 把结构化错误分类映射为固定中文说明与行动建议，不读取任何自由文本字段。 */
export function providerFailureSummary(info: SessionProviderFailure): string {
  const parts: string[] = [];
  if (info.code === "CONTEXT_OVERFLOW") {
    parts.push("上下文超出模型限制，请压缩上下文或切换模型");
  } else if (info.statusCode === 401 || info.statusCode === 403) {
    parts.push("模型认证失败，请检查模型配置与凭据");
  } else if (info.statusCode === 402 || (info.providerCode !== undefined && QUOTA_CODES.has(info.providerCode))) {
    parts.push("模型额度不足，请充值或更换模型");
  } else if (info.source === "transport_error") {
    const cause = info.transportCause ?? "unknown";
    parts.push(`模型传输异常：${TRANSPORT_LABELS[cause] ?? TRANSPORT_LABELS.unknown}`);
  } else if (info.statusCode === 429 || (info.providerCode !== undefined && RATE_LIMIT_CODES.has(info.providerCode))) {
    parts.push("模型请求过于频繁");
  } else if ((info.statusCode !== undefined && info.statusCode >= 500)
    || (info.providerCode !== undefined && SERVER_CODES.has(info.providerCode))) {
    parts.push("模型服务暂时不可用");
  } else {
    parts.push("模型请求失败，请检查模型配置后重试");
  }
  if (info.retryable === true) parts.push("可重试");
  else if (info.retryable === false) parts.push("不可自动重试，请检查模型配置");
  else if (info.source === "transport_error") parts.push("请检查网络后重试");
  else if (info.statusCode === 429) parts.push("请稍后重试");
  else if (info.statusCode !== undefined && info.statusCode >= 500) parts.push("请稍后重试");
  return parts.join("；");
}

/**
 * 解析 `session/error` 参数。
 *
 * `threadId` 必须是长度有上限的非空字符串；`message` 缺省或为 `null` 时
 * 回退通用文案，是字符串时折叠空白并按上限截断，其余类型整条通知丢弃。
 * `errorInfo` 仅在字段全部合法时按白名单进入结果，否则丢弃并保留正文。
 */
export function sessionErrorNoticeOf(params: unknown): SessionErrorNotice | null {
  if (!params || typeof params !== "object" || Array.isArray(params)) return null;
  const raw = params as Record<string, unknown>;
  if (typeof raw.threadId !== "string" || raw.threadId.length === 0 || raw.threadId.length > ID_LIMIT) return null;
  if (raw.message !== undefined && raw.message !== null && typeof raw.message !== "string") return null;
  const message = typeof raw.message === "string" ? compact(raw.message) : "";
  const errorInfo = providerFailureOf(raw.errorInfo);
  const notice: SessionErrorNotice = { threadId: raw.threadId, message: message || SESSION_ERROR_FALLBACK };
  if (errorInfo) notice.errorInfo = errorInfo;
  return notice;
}
