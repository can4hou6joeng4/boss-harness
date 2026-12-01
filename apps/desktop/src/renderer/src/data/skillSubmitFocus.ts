/**
 * 技能创建或保存失败后是否把键盘焦点交回提交按钮。
 *
 * 提交期间按钮被禁用并显示「正在创建… / 正在保存…」，失败后按钮恢复可用、
 * 错误提示出现在动作区上方，焦点却退回弹窗根部；按钮恢复后只有焦点仍在
 * 弹窗根部或该按钮时才接管；用户已移动到其它控件时不抢占。
 */
export function shouldFocusSkillSubmit(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
