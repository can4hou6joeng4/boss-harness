/**
 * 新建技能成功后是否把键盘焦点交给新条目。
 *
 * 目录刷新可能晚于弹窗关闭：技能尚未出现时先等待；出现后只有焦点仍在「新建技能…」
 * 触发按钮或页面根部时才接管。用户已移动到筛选框、其它条目或导航时不抢占。
 */
export function shouldFocusCreatedSkill(
  present: boolean,
  onCreateTrigger: boolean,
  idle: boolean,
): boolean {
  return present && (onCreateTrigger || idle);
}
