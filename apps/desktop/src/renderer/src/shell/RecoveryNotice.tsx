import type { JSX } from "react";
import { formatCount } from "@boss-harness/shared";
import type { RecoveryCandidateView, RecoveryView } from "../data/recovery";
import "../styles/recovery-notice.css";

export interface RecoveryNoticeProps {
  recovery: RecoveryView;
  continuationSupported: boolean;
  onView: (candidate: RecoveryCandidateView) => void;
  onContinue: (candidate: RecoveryCandidateView) => void;
}

/** 上次退出中断的会话清单：只展示标题 / 标识与固定原因码，续接必须回到会话区显式确认。 */
export function RecoveryNotice({ recovery, continuationSupported, onView, onContinue }: RecoveryNoticeProps): JSX.Element {
  const total = recovery.candidates.length + recovery.truncatedCount;
  const hasCandidates = recovery.candidates.length > 0;
  return <section className="recovery-notice" aria-label="上次退出中断的会话">
    {recovery.unstable && <p className="recovery-unstable" role="status">本次启动处于崩溃—续跑风险，请核对下列会话后再决定是否续接。</p>}
    {hasCandidates && <div className="recovery-summary">
      <strong>有 {formatCount(total)} 个会话因上次退出中断</strong>
      {recovery.truncated && <span>仅列出前 {formatCount(recovery.candidates.length)} 个</span>}
    </div>}
    {hasCandidates && <ul className="recovery-list">
      {recovery.candidates.map(candidate => {
        const title = candidate.title || candidate.threadId;
        const reasonCode = candidate.reasonCode ?? (candidate.eligible ? undefined : "CONTINUATION_REJECTED");
        return <li key={`${candidate.threadId}:${candidate.sourceTurnId}`} className="recovery-item">
          <span className="recovery-item-title" title={title}>{title}</span>
          {reasonCode && <code className="recovery-reason-code">{reasonCode}</code>}
          <div className="recovery-actions">
            <button type="button" className="recovery-action" onClick={() => onView(candidate)}>查看</button>
            <button type="button" className="recovery-action" disabled={!candidate.eligible || !continuationSupported}
              onClick={() => onContinue(candidate)}>续接</button>
          </div>
        </li>;
      })}
    </ul>}
  </section>;
}
