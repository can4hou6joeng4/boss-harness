/**
 * 会话上下文面板动作结束后的键盘焦点。
 *
 * 刷新预算、核对摘要状态、生成整理计划、开始压缩与取消压缩在动作期间禁用或
 * 被任务区替换，焦点从按钮退回页面；进入终态后按钮恢复可用时交回原按钮，
 * 按钮已不存在（如计划区被替换）时回退到仍可用的读取动作；用户已移动到其它
 * 控件时不抢占。
 */
export type ContextPanelAction = "refresh" | "recheck" | "plan" | "start" | "cancel";

export function shouldFocusContextPanelAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
