import type { MessageBoxOptions } from "electron";

export type QuitConfirmationOptions = Pick<MessageBoxOptions,
  "type" | "title" | "message" | "detail" | "buttons" | "defaultId" | "cancelId" | "noLink">;

/**
 * 退出 / 关窗确认内容：存在运行中回合或未保存的设置修改时返回。
 * 默认按钮与取消按钮都落在「继续」侧，避免回车或 Esc 误中断招聘任务或丢弃修改。
 */
export function quitConfirmationContent(runningTurns: number, unsavedDrafts = 0): QuitConfirmationOptions | null {
  const count = Number.isFinite(runningTurns) ? Math.floor(runningTurns) : 0;
  const drafts = Number.isFinite(unsavedDrafts) ? Math.floor(unsavedDrafts) : 0;
  if (count < 1 && drafts < 1) return null;
  if (count < 1) {
    return {
      type: "warning",
      title: "退出 BOSS Harness",
      message: "有未保存的设置修改",
      detail: "现在退出会丢弃模型配置或自动压缩默认值，包括刚输入的凭据；输入区草稿已保存到本机，不受影响。",
      buttons: ["继续编辑", "放弃并退出"],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
    };
  }
  return {
    type: "warning",
    title: "退出 BOSS Harness",
    message: count === 1 ? "有 1 个招聘任务正在运行" : `有 ${count} 个招聘任务正在运行`,
    detail: "现在退出会中断正在运行的回合；已排队但尚未开始的后续消息会保留，已执行的招聘操作不会撤回。"
      + (drafts > 0 ? "此外，未保存的设置修改（含刚输入的凭据）会丢弃；输入区草稿已保存到本机，不受影响。" : ""),
    buttons: ["继续运行", "停止并退出"],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
}
