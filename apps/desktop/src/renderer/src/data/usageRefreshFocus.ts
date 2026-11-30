/**
 * 会话用量的「刷新」按钮在读取结束后是否把键盘焦点交回。
 *
 * 读取期间按钮被禁用并显示「正在读取…」，结束时焦点退回页面根部；按钮恢复
 * 可用后，只有焦点仍在页面根部或该按钮时才接管；用户已移动到其它控件时不抢占。
 */
export function shouldFocusUsageRefresh(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
