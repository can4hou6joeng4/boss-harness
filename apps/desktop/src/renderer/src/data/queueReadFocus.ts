/**
 * 读取完整输入失败后要接管的键盘位置。
 *
 * 读取期间「查看完整输入」与「编辑」按钮被禁用，Chromium 把焦点移回页面
 * 根部；失败不会打开对话框，`reading` 复位后按钮重新可用，焦点却留在根部。
 * 原触发按钮重新可用时交回它；条目已离开或按钮仍不可用时交给队列「刷新」
 * 按钮；两者都不可用时不移动焦点。
 */
export type QueueReadFocusTarget = "trigger" | "refresh" | "none";

export function queueReadFailureFocusTarget(triggerPresent: boolean, refreshPresent: boolean): QueueReadFocusTarget {
  if (triggerPresent) return "trigger";
  if (refreshPresent) return "refresh";
  return "none";
}
