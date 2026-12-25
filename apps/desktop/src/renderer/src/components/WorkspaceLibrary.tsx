import { formatCount } from "@boss-harness/shared";
import { IconFolder, IconTerminal } from "./Icons";
import { formatSourceQueriedAt, shortLibraryId, type LibraryFile, type LibrarySource } from "../data/libraryFiles";
import "../styles/workspace-library.css";

export interface WorkspaceLibraryFilesProps {
  files: LibraryFile[];
  onOpenFile: (path: string) => void;
}

export function WorkspaceLibraryFiles({ files, onOpenFile }: WorkspaceLibraryFilesProps) {
  return <div className="library-grid">
    {files.map(item => <button key={item.path} onClick={() => onOpenFile(item.path)}>
      <div className="library-file-preview"><IconFolder size={32} /><span>{item.kind}</span></div>
      <strong>{item.name}</strong>
      <small>{item.directory || "会话根目录"} · +{formatCount(item.additions)} −{formatCount(item.deletions)}{item.occurrences > 1 ? ` · ${formatCount(item.occurrences)} 次` : ""}</small>
    </button>)}
  </div>;
}

export interface WorkspaceLibrarySourcesProps {
  sources: LibrarySource[];
  copyNote?: { key: string; text: string } | null;
  onCopySource: (ref: string) => void;
}

export function WorkspaceLibrarySources({ sources, copyNote = null, onCopySource }: WorkspaceLibrarySourcesProps) {
  return <ul className="library-source-list">
    {sources.map(source => <li key={source.ref}>
      <IconTerminal size={16} />
      <span><code>{source.ref}</code><small>{source.tool} · {formatSourceQueriedAt(source.queriedAt)}{source.turnId ? ` · 回合 ${shortLibraryId(source.turnId)}` : ""}</small></span>
      <button type="button" className="subtle-button" onClick={() => onCopySource(source.ref)} aria-label={`复制来源 ${source.ref}`}>复制</button>
      {copyNote?.key === `source:${source.ref}` && <em className="library-copy-note" role="status">{copyNote.text}</em>}
    </li>)}
  </ul>;
}
