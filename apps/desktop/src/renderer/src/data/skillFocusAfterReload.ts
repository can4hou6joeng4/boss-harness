/**
 * 技能正文重新读取完成、按钮恢复后是否把键盘焦点交回「重新读取」。
 *
 * 读取期间按钮被禁用并显示「正在读取…」，焦点退回页面根部；读取完成（含失败）
 * 按钮恢复后，只有焦点仍在页面根部或该按钮时才接管。用户已移动到其它控件或
 * 切换选中项时不抢占。
 */
export function shouldFocusReloadedSkill(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
