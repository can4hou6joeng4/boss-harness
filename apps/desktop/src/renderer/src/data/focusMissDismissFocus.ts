/**
 * 关闭消息定位失败提示后的键盘焦点。
 *
 * 跨会话搜索定位到当前分支不可见的消息、或历史尚未载入时，会话区显示
 * 「没有找到要定位的消息」提示；点击「知道了」会关闭提示并清除定位目标，
 * 焦点随按钮退回页面根部。只有焦点空闲时才把焦点交回消息输入框；用户已
 * 移到别处或切换会话时不抢占。
 */
export function shouldFocusFocusMissDismissTarget(
  present: boolean,
  idle: boolean,
): boolean {
  return present && idle;
}
