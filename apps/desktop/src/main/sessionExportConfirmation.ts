import type { MessageBoxOptions } from "electron";

export type SessionExportConfirmationOptions = Pick<MessageBoxOptions,
  "type" | "title" | "message" | "detail" | "buttons" | "defaultId" | "cancelId" | "noLink">;

/**
 * 包含工具结果明文时的原生风险确认内容。
 *
 * 默认按钮与取消按钮都落在「取消」侧，避免回车或 Esc 在没有明确确认时写出明文；
 * 文案只说明风险与仍会脱敏的类别，不包含会话内容、标题或任何本机路径。
 */
export function sessionExportPlaintextConfirmationContent(): SessionExportConfirmationOptions {
  return {
    type: "warning",
    title: "导出会话",
    message: "确认导出包含工具结果明文？",
    detail: "工具参数与结果明文可能包含候选人姓名、联系方式、简历正文与平台标识等个人信息。"
      + "导出文件请仅用于本人复盘，不要上传到公开问题报告或发给无关人员；凭据与本机路径仍会脱敏。",
    buttons: ["取消", "仍要包含明文"],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
}
