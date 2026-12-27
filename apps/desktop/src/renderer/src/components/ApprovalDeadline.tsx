import { useLocalNow } from "../data/useLocalNow";
import { IconClock } from "./Icons";
import { approvalRemainingText, approvalUrgency } from "../data/pendingApprovals";
import "../styles/approval-deadline.css";

/** 审批卡到期倒计时：复用本机时间 hook，按 15 秒重绘，页面重新可见时立即刷新。 */
export function ApprovalDeadline({ deadline }: { deadline: number }) {
  const now = useLocalNow();
  const urgency = approvalUrgency(deadline, now);
  // 到期时间不可读时不显示倒计时，避免把未知显示成正常。
  if (urgency === "unknown") return null;
  return <span className={`approval-deadline approval-deadline-surface is-${urgency}`} title="审批等待时间有限；到期后按未批准处理。"><IconClock size={12} />{approvalRemainingText(deadline, now)}</span>;
}
