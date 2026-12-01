/**
 * 连接动作（重新连接、检查本机 / 模型 / 账号、刷新结果、运行自检）结束后是否把
 * 键盘焦点交回设置页的连接动作区。
 *
 * 请求期间按钮禁用并显示进行中的文案，焦点从按钮退回设置弹窗根部；进入终态后，
 * 本次触发的按钮恢复可用时交回该按钮，因状态变化不再保留（如重连成功后按钮消失）
 * 时优先交给持续可用的自检按钮，否则交给动作区第一个其它可用按钮；用户已移动到
 * 其它控件时不抢占。
 */
export type ConnectionAction = "local" | "model" | "platform" | "reconnect" | "refresh" | "manual";

export function shouldFocusConnectionAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
