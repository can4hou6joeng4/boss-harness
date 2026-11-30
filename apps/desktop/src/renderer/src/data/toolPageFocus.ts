/**
 * 工具结果分段读取结束后是否把键盘焦点交回触发它的按钮。
 *
 * 读取期间「读取第一段 / 上一段 / 下一段」都被禁用，结束时焦点退回页面根部；
 * 按钮恢复可用后，只有焦点仍在页面根部或该按钮时才接管；用户已移动到其它
 * 控件时不抢占。翻到末尾时按钮随状态禁用，此时不把焦点交给不可用按钮。
 */
export function shouldFocusToolPage(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
