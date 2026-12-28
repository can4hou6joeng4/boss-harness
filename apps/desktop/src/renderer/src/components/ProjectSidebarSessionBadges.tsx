export interface ProjectSidebarSessionBadgesProps {
  hidden: boolean;
  archived: boolean;
  completed: boolean;
  approvalText: string | null;
  approvalTitle: string | null;
  queueText: string;
  queueTitle: string;
  queuePaused: boolean;
  failed: boolean;
  failureTitle: string;
}

export function ProjectSidebarSessionBadges({
  hidden, archived, completed, approvalText, approvalTitle, queueText, queueTitle, queuePaused, failed, failureTitle,
}: ProjectSidebarSessionBadgesProps) {
  return <>
    {hidden && <span className="session-hidden-badge" title="已在侧栏隐藏；可在聊天选项中取消隐藏">已隐藏</span>}
    {archived && <span className="session-archived-badge" title="已归档；恢复后才能继续对话">已归档</span>}
    {completed && <span className="session-completed-badge" title="回合在你查看其他会话时完成；切到该会话后清除">新完成</span>}
    {approvalText && <span className="session-approval-badge" title={approvalTitle ?? undefined}>待审批 {approvalText}</span>}
    {queueText && <span className={"session-queue-badge" + (queuePaused ? " has-paused" : "")} title={queueTitle}>{queueText}</span>}
    {failed && <span className="session-failure-badge" title={failureTitle}>上次异常</span>}
  </>;
}
