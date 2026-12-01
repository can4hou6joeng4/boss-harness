/**
 * 平台登录引导动作结束后的键盘焦点。
 *
 * 「打开浏览器」「取消本次登录」「重新打开」在请求期间禁用，焦点从按钮退回
 * 页面；进入终态后按钮恢复可用时交回原按钮，按钮已不存在（如打开失败后只
 * 剩「重新打开」）时回退到仍可用的登录动作；取消成功由登录流程把焦点交回
 * 输入框，这里不覆盖；用户已移动到其它控件时不抢占。
 */
export type LoginAction = "open" | "cancel" | "reopen";

export function shouldFocusLoginAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
