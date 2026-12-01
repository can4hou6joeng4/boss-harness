/**
 * 「查看完整输入」对话框关闭后要接管的键盘位置。
 *
 * 读取期间「查看完整输入」按钮被禁用，Chromium 把焦点移回页面根部；弹窗随后
 * 才挂载，捕获的触发元素是 `document.body`，交还它等于不移动焦点。条目仍在
 * 队列时交还该条目的「查看完整输入」按钮；条目已离开列表（读取后内核已投递或
 * 撤回）时交给队列「刷新」按钮；两者都不可用时不移动焦点。
 */
export type QueueViewFocusTarget = "view" | "refresh" | "none";

export function queueViewFocusTarget(viewPresent: boolean, refreshPresent: boolean): QueueViewFocusTarget {
  if (viewPresent) return "view";
  if (refreshPresent) return "refresh";
  return "none";
}
