/**
 * 关闭模型重试提示后的键盘焦点。
 *
 * 模型自动重试结束（恢复、停止或最终失败）后，提示条提供「关闭重试提示」
 * 按钮；点击后整块移除，焦点随按钮退回页面根部。提示条移除后，只有焦点
 * 仍在页面根部（或已随按钮脱离文档）时才把焦点交回消息输入框；用户已
 * 移动到别处时不抢占。
 */
export function shouldFocusRetryDismissTarget(
  present: boolean,
  idle: boolean,
): boolean {
  return present && idle;
}
