import {
  IconCopy,
  IconEdit,
  IconQuote,
  IconRewind,
  IconThumbsDown,
  IconThumbsUp,
} from "./Icons";
import type { MessageItem } from "../data/mockData";
import type { CopyFeedback } from "../data/clipboardCopy";
import type { MessageFeedbackChoice } from "../data/messageFeedback";

export interface MessageActionToolbarProps {
  copyText?: string;
  archived: boolean;
  copyFeedback?: CopyFeedback | null;
  feedbackChoice?: MessageFeedbackChoice;
  feedbackNote?: string;
  retryTitle: string;
  retryBlocked: string | null;
  canEditContext: boolean;
  onCopy: () => void;
  onEditContext: () => void;
  onQuote: () => void;
  onRetry: () => void;
  onToggleFeedback: (choice: MessageFeedbackChoice) => void;
}

export function MessageActionToolbar({
  copyText, archived, copyFeedback, feedbackChoice, feedbackNote, retryTitle, retryBlocked,
  canEditContext, onCopy, onEditContext, onQuote, onRetry, onToggleFeedback,
}: MessageActionToolbarProps) {
  return <div className="msg-action-toolbar msg-toolbar-surface" role="group" aria-label="消息操作">
    {copyText && <>
      <button
        className="msg-action-btn"
        title={copyFeedback && !copyFeedback.ok ? `复制失败：${copyFeedback.reason}` : "复制"}
        aria-label="复制"
        type="button"
        onClick={onCopy}
      >
        <IconCopy size={13} />
      </button>
      {copyFeedback && <span
        role="status"
        style={{ alignSelf: "center", fontSize: 11, color: copyFeedback.ok ? "var(--accent-green)" : "var(--text-muted)" }}
      >{copyFeedback.ok ? "已复制" : "复制失败"}</span>}
    </>}
    {canEditContext && <button
      className="msg-action-btn"
      title="编辑后续模型上下文"
      aria-label="编辑后续模型上下文"
      type="button"
      onClick={onEditContext}
    ><IconEdit size={13} /></button>}
    {copyText && <button
      className="msg-action-btn"
      title="引用"
      aria-label="引用"
      type="button"
      onClick={onQuote}
    >
      <IconQuote size={13} />
    </button>}
    {!archived && <button
      className="msg-action-btn"
      title={retryTitle}
      aria-label={retryTitle}
      type="button"
      disabled={retryBlocked !== null}
      onClick={onRetry}
    >
      <IconRewind size={13} />
    </button>}
    <button
      className={`msg-action-btn ${feedbackChoice === "up" ? "active" : ""}`}
      title={feedbackChoice === "up" ? "取消「有帮助」标记（仅保存在本机）" : "有帮助（仅保存在本机）"}
      aria-label={feedbackChoice === "up" ? "取消「有帮助」标记" : "有帮助"}
      aria-pressed={feedbackChoice === "up"}
      type="button"
      style={feedbackChoice === "up" ? { color: "var(--accent-green)" } : undefined}
      onClick={() => onToggleFeedback("up")}
    >
      <IconThumbsUp size={13} />
    </button>
    <button
      className={`msg-action-btn ${feedbackChoice === "down" ? "active" : ""}`}
      title={feedbackChoice === "down" ? "取消「需要改进」标记（仅保存在本机）" : "需要改进（仅保存在本机）"}
      aria-label={feedbackChoice === "down" ? "取消「需要改进」标记" : "需要改进"}
      aria-pressed={feedbackChoice === "down"}
      type="button"
      style={feedbackChoice === "down" ? { color: "var(--accent-error)" } : undefined}
      onClick={() => onToggleFeedback("down")}
    >
      <IconThumbsDown size={13} />
    </button>
    {feedbackNote && <span
      role="status"
      style={{ alignSelf: "center", fontSize: 11, color: "var(--text-muted)" }}
    >{feedbackNote}</span>}
  </div>;
}
