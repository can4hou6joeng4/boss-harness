import { codePointLength, stripIpcErrorWrapper } from "@boss-harness/shared";
import { rendererGoneSummary, type RendererGoneDetails } from "./rendererRecovery";

const FAILURE_MESSAGE_LIMIT = 200;

function sliceCodePoints(text: string, limit: number): string {
  return Array.from(text).slice(0, limit).join("");
}

/**
 * 平台登录流程失败时的诊断信息。
 *
 * 主进程此前把打开、保存失败都写成同一条固定摘要；保留内核原因码与可读消息，
 * 才能区分「内核拒绝/忙」与「本机断连」。消息去掉 Electron 的 IPC 包装前缀后
 * 按 Unicode 码点限制长度，避免 emoji 等补充平面字符被提前截短。
 */
export function loginFailureDetail(error: unknown): { code?: string; message?: string } {
  const value = error && typeof error === "object"
    ? error as { data?: unknown; message?: unknown } : null;
  const data = value?.data && typeof value.data === "object" ? value.data as { code?: unknown } : null;
  const code = typeof data?.code === "string" && data.code ? data.code : undefined;
  const raw = typeof value?.message === "string" ? stripIpcErrorWrapper(value.message).trim() : "";
  const message = raw && codePointLength(raw) > FAILURE_MESSAGE_LIMIT
    ? sliceCodePoints(raw, FAILURE_MESSAGE_LIMIT)
    : raw;
  return { ...(code ? { code } : {}), ...(message ? { message } : {}) };
}

/** 登录页渲染进程退出时给用户的说明；正常关闭与意外退出发出不同提示。 */
export function loginViewGoneSummary(details: RendererGoneDetails | null | undefined): string {
  if (details?.reason === "clean-exit") return "官方登录页已关闭，请重新打开官方页面";
  return `官方登录页界面进程已退出：${rendererGoneSummary(details)}，请重新打开官方页面`;
}

/** 内核拒绝/忙与凭据读取失败的结构化原因；只按 code 输出固定中文，不回显原始消息。 */
const LOGIN_FAILURE_REASONS: Record<string, string> = {
  CHECK_BUSY: "内核正在执行平台检查，请稍后重试",
  CLI_UNAVAILABLE: "上游 CLI 不可用，请检查本机环境后重试",
  LOGIN_CREDENTIAL_EXTRACTION_FAILED: "未能从官方页面读取登录凭据，请重新打开官方页面",
  CONNECTION_FAILED: "内核连接失败，请确认本机连接后重试",
  INVALID_PARAM: "登录请求参数无效，请更新内核后重试",
  NOT_SUPPORTED: "当前内核不支持该登录操作，请更新内核后重试",
  LOGIN_SAVE_START_FAILED: "登录保存未能开始，请稍后重试",
  LOGIN_INCOMPLETE: "登录流程未完成，请重新打开官方页面",
  LOGIN_READBACK_FAILED: "读取登录状态失败，请检查本机连接后重试",
  LOGIN_SAVE_FAILED: "保存登录态失败，请检查本机连接与内核状态后重试",
};

const LOGIN_FAILURE_UNKNOWN = "登录失败，请检查本机连接与内核状态后重试";
const LOGIN_FAILURE_DISCONNECTED = "未能连接本机内核或请求超时，请确认本机连接后重试";

/**
 * 平台登录失败摘要的固定原因文案。
 *
 * 有结构化 code 时按 code 映射，区分内核拒绝/忙与登录业务失败；没有 code 的
 * 请求错误（连接未就绪、断连、超时）归为本机连接问题；未识别 code 用通用文案。
 * 原始异常消息只进本地日志，不进入界面摘要。
 */
export function loginFailureReason(error: unknown): string {
  const { code } = loginFailureDetail(error);
  if (!code) return LOGIN_FAILURE_DISCONNECTED;
  return LOGIN_FAILURE_REASONS[code] ?? LOGIN_FAILURE_UNKNOWN;
}
