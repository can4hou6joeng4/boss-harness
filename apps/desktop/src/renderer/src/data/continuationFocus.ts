/**
 * 继续中断回合结束后的键盘焦点。
 *
 * 「继续中断回合」在提交期间禁用，焦点从按钮退回页面根部；续接成功会
 * 关闭面板并开始新的回合，内核拒绝会重新核对检查点后恢复按钮，检查点
 * 不可续接或结果不确定时按钮消失或保持禁用。结算时按钮可用就交回按钮，
 * 否则交回消息输入框。用户已移动到别处时不抢占。
 */
export function shouldFocusContinuationTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
