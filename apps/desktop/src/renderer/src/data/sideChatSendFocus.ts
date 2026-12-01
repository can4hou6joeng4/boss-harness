/**
 * 「快速提问」提交结束后的键盘焦点。
 *
 * 发送按钮在提交期间禁用，焦点从按钮退回页面；提问失败或等待期间继续编辑
 * 导致结果改为保留输入时，浮窗保留并展示提示，焦点交回输入框。
 * 用户已移动到浮窗其它控件时不抢占；成功且输入未改时浮窗关闭，由既有
 * 关闭流程交还原处。
 */
export function shouldFocusSideChatComposer(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
