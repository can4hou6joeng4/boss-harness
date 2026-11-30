/**
 * 工具结果整体复制结束后是否把键盘焦点交回「复制完整结果」。
 *
 * 复制期间按钮被禁用并显示「正在读取…」，结束时焦点退回页面根部；按钮恢复
 * 可用后，只有焦点仍在页面根部或该按钮时才接管；用户已移动到其它控件时不
 * 抢占，点击「取消」视为明确改变意图，结束后不拉回复制按钮。
 */
export function shouldFocusToolCopy(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
