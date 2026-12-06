import { formatCount } from "@boss-harness/shared";

/**
 * 通知面板隐藏状态区的数量播报。
 *
 * 面板打开期间会静默重读列表，数量变化需要让屏幕阅读器用户得知；刷新时刻与
 * 到期倒计时不进入文本，否则每 15 秒都会重复播报同一数量。
 * 内核持久总数可用时优先使用，截断时如实说明还有未显示条目。
 */
export function pendingAnnouncement(count: number, total?: number, truncated = false): string {
  const pending = Math.max(count, total ?? 0);
  if (pending <= 0) return "目前没有新通知";
  return `${formatCount(pending)} 项等待你确认${truncated ? "（仍有其他项未显示）" : ""}`;
}
