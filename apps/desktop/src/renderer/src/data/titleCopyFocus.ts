/**
 * 复制聊天标题结束后的键盘焦点。
 *
 * 菜单项在写入剪贴板期间禁用并显示「正在复制…」，焦点从菜单项退回页面；
 * 复制成功或失败后菜单项恢复，焦点交回「复制聊天标题」。菜单关闭时清除
 * 回执；用户已移动到别处时不抢占。
 */
export function shouldFocusTitleCopyTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
