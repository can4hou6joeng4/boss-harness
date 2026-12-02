import { formatCount } from "@boss-harness/shared";

/** 队列 live region 的增量播报：只在待处理或可见数量变化时给出简短摘要，不朗读整个队列与操作按钮。 */
export interface QueueLiveCounts {
  /** 待处理条目数（排队、投递中或暂停）。 */
  pending: number;
  /** 当前界面实际显示的条目数。 */
  visible: number;
  /** 内核投影被截断或界面只显示部分条目时为 true。 */
  truncated: boolean;
}

/** 用一条短摘要替代整段队列播报；截断时补充界面显示数量。 */
export function queueLiveStatus({ pending, visible, truncated }: QueueLiveCounts): string {
  const pendingText = formatCount(pending);
  const visibleText = formatCount(visible);
  return truncated ? `队列：${pendingText} 项待处理，界面显示 ${visibleText} 项` : `队列：${pendingText} 项待处理`;
}
