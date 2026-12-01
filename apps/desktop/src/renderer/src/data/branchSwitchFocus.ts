/**
 * 会话分支的「确认切换」在切换结束后是否把键盘焦点交回动作区。
 *
 * 切换期间「取消」与「确认切换」禁用并显示「正在切换…」，焦点从按钮退回弹窗
 * 根部；切换失败、弹窗保留时，本次触发的按钮恢复可用则交回该按钮，不可用时
 * 交给可用的「取消」；用户已移动到其它控件时不抢占。切换成功会关闭弹窗，由
 * 弹窗自身把焦点交还打开它的控件。
 */
export function shouldFocusBranchSwitch(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
