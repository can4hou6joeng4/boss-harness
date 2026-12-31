import { isLoginPauseCode } from "../data/loginPause";

export interface ToolOutcomeMetaProps {
  errorCode?: string;
  recoveryAction?: string;
  onLogin?: () => void;
}

export function ToolOutcomeMeta({ errorCode, recoveryAction, onLogin }: ToolOutcomeMetaProps) {
  return <>
    {errorCode && <div className="tool-outcome-meta"><span>错误码</span><code>{errorCode}</code></div>}
    {recoveryAction && <div className="tool-outcome-meta"><span>恢复建议</span><span>{recoveryAction}</span></div>}
    {onLogin && isLoginPauseCode(errorCode) && <button type="button" className="tool-login-action" onClick={onLogin}>重新登录</button>}
  </>;
}
