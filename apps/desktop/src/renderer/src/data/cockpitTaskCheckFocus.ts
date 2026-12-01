/**
 * 运行状态面板逐任务「核对持久记录」结束后的键盘焦点。
 *
 * 核对期间按钮禁用并显示「核对中…」，焦点从按钮退回页面；进入终态后按钮恢复
 * 可用时交回该按钮，按钮已不存在（如任务结束）时不强行聚焦；用户已移动到其它
 * 控件时不抢占。
 */
export function shouldFocusTaskCheck(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
