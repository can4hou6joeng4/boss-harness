/**
 * 「停止任务」结束后的键盘焦点。
 *
 * 停止按钮在请求在途时禁用，焦点从按钮退回页面；停止失败时按钮恢复，
 * 焦点交回「停止任务」；停止成功后回合结束、按钮消失，焦点交回输入框
 * 便于继续输入。用户已移动到别处时不抢占。
 */
export function shouldFocusStopTaskTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
