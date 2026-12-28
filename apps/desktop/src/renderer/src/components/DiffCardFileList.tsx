import { formatCount } from "@boss-harness/shared";
import type { DiffFile } from "../data/mockData";

export interface DiffCardFileListProps {
  initialFiles: readonly DiffFile[];
  extraFiles: readonly DiffFile[];
  expanded: boolean;
  fileListId: string;
}

export function DiffCardFileList({ initialFiles, extraFiles, expanded, fileListId }: DiffCardFileListProps) {
  return <div id={fileListId} className="codex-diff-card__file-list">
    {initialFiles.map((file, idx) => <div key={`init-${idx}`} className="codex-diff-card__file-row">
      <span className="codex-diff-card__file-name">{file.name}</span>
      <div className="codex-diff-card__file-stats">
        <span className="codex-diff-stat--add">+{formatCount(file.additions)}</span>
        <span className="codex-diff-stat--del">−{formatCount(file.deletions)}</span>
      </div>
    </div>)}
    {expanded && extraFiles.map((file, idx) => <div key={`extra-${idx}`} className="codex-diff-card__file-row">
      <span className="codex-diff-card__file-name">{file.name}</span>
      <div className="codex-diff-card__file-stats">
        <span className="codex-diff-stat--add">+{formatCount(file.additions)}</span>
        <span className="codex-diff-stat--del">−{formatCount(file.deletions)}</span>
      </div>
    </div>)}
  </div>;
}
