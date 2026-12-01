/**
 * 工作区说明的编辑入口或保存按钮重新出现后是否把键盘焦点交回。
 *
 * 关闭内联编辑器会卸载「编辑」与「保存」按钮，焦点退回页面根部；保存期间
 * 「保存」按钮被禁用，完成后也不会自动回来。入口重新出现且可用后，只有焦点
 * 仍在页面根部或该按钮时才接管；用户已移动到其它控件时不抢占。
 */
export function shouldFocusInstructionsEntry(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}

/**
 * 关闭上下文面板内联编辑器后把焦点交给谁：入口按钮优先，
 * 入口按钮不存在或仍不可用时回退到面板内仍可用的按钮。
 */
export function instructionsReopenTarget(
  entryReady: boolean,
  fallbackReady: boolean,
): "entry" | "fallback" | "none" {
  if (entryReady) return "entry";
  return fallbackReady ? "fallback" : "none";
}
