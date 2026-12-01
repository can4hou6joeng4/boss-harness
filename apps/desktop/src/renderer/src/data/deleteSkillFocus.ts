/**
 * 删除技能失败后的键盘焦点。
 *
 * 「删除技能」在删除期间禁用，焦点从按钮退回页面根部；删除成功会关闭
 * 弹窗并沿用既有的列表焦点。删除失败（目录含其它文件、摘要已变化或
 * 内核报错）时弹窗保留、按钮恢复，焦点交回「删除技能」。
 * 用户已移动到别处时不抢占。
 */
export function shouldFocusDeleteSkillAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
