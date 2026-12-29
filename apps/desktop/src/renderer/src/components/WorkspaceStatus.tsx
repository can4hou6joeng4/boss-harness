export interface WorkspaceStatusProps {
  preview: boolean;
  harnessUp: boolean;
}

export function WorkspaceStatus({ preview, harnessUp }: WorkspaceStatusProps) {
  return <div className="workspace-status workspace-status-surface" role="status"><span className={preview || !harnessUp ? "status-dot preview" : "status-dot"} />{preview ? "界面预览 · 使用示例数据" : harnessUp ? "已连接本地招聘 Harness" : "本地招聘 Harness 未连接"}<span className="status-divider">·</span>{preview ? "对外操作由你确认" : "新会话默认只读"}</div>;
}
