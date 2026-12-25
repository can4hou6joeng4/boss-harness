import type { MessageItem } from "../data/mockData";
import { toolTimingLabel } from "../data/toolTiming";
import { useLocalNow } from "../data/useLocalNow";
import "../styles/chat-status.css";

/** 工具卡摘要行的耗时；运行中每秒刷新，完成后定格为内核测量的耗时。 */
export function ToolTiming({ toolUse }: { toolUse: NonNullable<MessageItem["toolUse"]> }) {
  const running = toolUse.endedAt === undefined && toolUse.durationMs === undefined;
  const now = useLocalNow(running, 1_000);
  const text = toolTimingLabel(toolUse, now);
  return text ? <span className="tool-timing chat-status-surface">{text}</span> : null;
}
