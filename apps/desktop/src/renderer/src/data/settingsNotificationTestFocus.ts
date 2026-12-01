/**
 * 设置页「发送测试通知」结束后的键盘焦点。
 *
 * 发送期间按钮禁用并显示「正在发送…」，焦点从按钮退回设置弹窗根部；进入终态后
 * 按钮恢复可用时交回该按钮，按钮已不存在（如切换到其它分区）时不强行聚焦；用户
 * 已移动到其它控件时不抢占。
 */
export function shouldFocusNotificationTest(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
