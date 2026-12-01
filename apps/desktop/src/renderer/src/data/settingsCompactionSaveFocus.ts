/**
 * 自动压缩默认策略保存或重新读取结束后是否把键盘焦点交回策略动作区。
 *
 * 保存期间「保存默认策略」禁用并显示「保存中…」，重新读取期间两个按钮禁用，
 * 焦点从按钮退回弹窗根部；进入终态后，本次触发的按钮恢复可用时交回该按钮，
 * 因状态变化不可用（如内核返回结果无法识别）时交给另一个可用按钮；用户已
 * 移动到其它控件时不抢占。
 */
export function shouldFocusCompactionSave(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
