/**
 * 重命名会话失败后的键盘焦点。
 *
 * 保存期间输入框与「保存」按钮禁用，焦点从控件退回页面根部；失败时弹窗
 * 保留、控件恢复，焦点交回触发控件（输入框回车或「保存」按钮），触发
 * 控件不可用时回退到另一个可用控件。重命名成功会关闭弹窗，不在这里结算；
 * 用户已移动到别处时不抢占。
 */
export function shouldFocusRenameTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
