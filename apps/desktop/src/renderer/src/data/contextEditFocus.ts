/**
 * 上下文编辑提交或重新读取结束后是否把键盘焦点交回动作区。
 *
 * 提交「恢复原文 / 排除消息 / 使用替换文本」或「重新读取状态」时按钮被禁用，
 * 焦点退回页面根部；写入 / 读取进入终态、按钮恢复可用后，只有焦点仍在页面
 * 根部或动作区按钮时才接管；用户已移动到其它控件时不抢占。触发按钮因状态
 * 变化不可用时交给动作区第一个可用按钮。
 */
export function shouldFocusContextEditAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
