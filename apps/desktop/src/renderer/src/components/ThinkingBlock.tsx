import { IconSparkles } from "./Icons";

export interface ThinkingBlockProps {
  timeText: string;
  content?: string;
  onToggle: (open: boolean) => void;
}

export function ThinkingBlock({ timeText, content, onToggle }: ThinkingBlockProps) {
  return <details className="thinking-block thinking-block-surface" onToggle={event => onToggle(event.currentTarget.open)}>
    <summary className="thinking-summary">
      <IconSparkles size={12} style={{ color: "var(--accent-color)" }} />
      <span>{timeText}</span>
    </summary>
    {content && (
      <div className="thinking-content">{content}</div>
    )}
  </details>;
}
