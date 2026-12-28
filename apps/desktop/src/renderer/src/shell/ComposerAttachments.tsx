import { IconClose, IconFolder } from "../components/Icons";
import { attachmentSizeText } from "../data/attachmentSize";
import type { DraftAttachment } from "../data/composerDraft";

export interface ComposerAttachmentsProps {
  attachments: readonly DraftAttachment[];
  submitting: boolean;
  onRemove: (id: string) => void;
}

export function ComposerAttachments({ attachments, submitting, onRemove }: ComposerAttachmentsProps) {
  if (!attachments.length) return null;
  return (
    <div className="attachment-list">
      {attachments.map(file => (
        <div className="attachment-chip" key={file.id} title={`${file.name} · ${attachmentSizeText(file.size)}`}>
          <IconFolder size={15} />
          <span>
            {file.name}
            <small>{attachmentSizeText(file.size)} · 文本</small>
          </span>
          <button
            type="button"
            aria-label={`移除附件 ${file.name}`}
            title={submitting ? "正在转交消息，暂不能更改附件" : "移除附件"}
            disabled={submitting}
            onClick={() => onRemove(file.id)}
          >
            <IconClose size={12} />
          </button>
        </div>
      ))}
    </div>
  );
}
