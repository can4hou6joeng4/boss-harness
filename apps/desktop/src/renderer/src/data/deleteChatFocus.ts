/**
 * 删除聊天失败后的键盘焦点。
 *
 * 「删除聊天」在删除期间禁用，焦点从按钮退回页面根部；删除成功会关闭
 * 弹窗并沿用既有的会话列表行为。删除失败（仍有运行中的回合、排队消息
 * 或内核报错）时弹窗保留、按钮恢复，焦点交回「删除聊天」。
 * 用户已移动到别处时不抢占。
 */
export function shouldFocusDeleteChatTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
