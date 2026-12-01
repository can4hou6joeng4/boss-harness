/**
 * 页面重新可见时的轮询补齐。
 *
 * 分支摘要与上下文压缩任务依赖定时轮询兜底事件推送；窗口隐藏期间浏览器会
 * 节流定时器，回到前台时不应继续等下一次触发。只有页面可见状态为
 * `"visible"` 时才立即补跑一次轮询。
 */
export function shouldRefreshOnVisibility(visibilityState: string): boolean {
  return visibilityState === "visible";
}
