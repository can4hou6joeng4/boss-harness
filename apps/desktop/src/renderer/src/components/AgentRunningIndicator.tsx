export interface AgentRunningIndicatorProps {
  label: string;
}

export function AgentRunningIndicator({ label }: AgentRunningIndicatorProps) {
  return <div className="agent-running-indicator" role="status"><span /><span /><span /><p>{label}</p></div>;
}
