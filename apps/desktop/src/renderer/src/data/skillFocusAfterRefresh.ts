/**
 * 技能目录刷新完成、按钮恢复后是否把键盘焦点交回「刷新技能目录」。
 *
 * 刷新期间按钮被禁用并显示「正在读取…」，焦点退回页面根部；目录读取进入终态
 * （成功、空或失败）按钮恢复后，只有焦点仍在页面根部或该按钮时才接管。用户已
 * 移动到其它控件时不抢占。
 */
export function shouldFocusRefreshedSkill(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
