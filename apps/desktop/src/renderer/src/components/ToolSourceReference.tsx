export interface ToolSourceReferenceProps {
  sourceRef: string;
  queriedAtText: string | null;
}

export function ToolSourceReference({ sourceRef, queriedAtText }: ToolSourceReferenceProps) {
  return <div className="tool-source-reference">
    <span>来源编号</span>
    <code>{sourceRef}</code>
    {queriedAtText && <span>查询于 {queriedAtText}</span>}
  </div>;
}
