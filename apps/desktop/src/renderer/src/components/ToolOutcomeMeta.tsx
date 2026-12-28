export interface ToolOutcomeMetaProps {
  errorCode?: string;
  recoveryAction?: string;
}

export function ToolOutcomeMeta({ errorCode, recoveryAction }: ToolOutcomeMetaProps) {
  return <>
    {errorCode && <div className="tool-outcome-meta"><span>错误码</span><code>{errorCode}</code></div>}
    {recoveryAction && <div className="tool-outcome-meta"><span>恢复建议</span><span>{recoveryAction}</span></div>}
  </>;
}
