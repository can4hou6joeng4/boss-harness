import { IconTerminal } from "./Icons";
import { LibraryFileRow } from "./LibraryFileRow";
import { formatSourceQueriedAt, shortLibraryId, type LibraryFile, type LibrarySource } from "../data/libraryFiles";
import "../styles/workspace-library.css";

export interface WorkspaceLibraryFilesProps {
  files: LibraryFile[];
  onOpenFile: (path: string) => void;
}

export function WorkspaceLibraryFiles({ files, onOpenFile }: WorkspaceLibraryFilesProps) {
  return <div className="library-grid library-grid-surface">
    {files.map(item => <LibraryFileRow key={item.path} file={item} onOpenFile={onOpenFile} />)}
  </div>;
}

export interface WorkspaceLibrarySourcesProps {
  sources: LibrarySource[];
  copyNote: { key: string; text: string } | null;
  onCopySource: (ref: string) => void;
}

export function WorkspaceLibrarySources({ sources, copyNote, onCopySource }: WorkspaceLibrarySourcesProps) {
  return <ul className="library-source-list library-grid-surface">
    {sources.map(source => <li key={source.ref}>
      <IconTerminal size={16} />
      <span><code>{source.ref}</code><small>{source.tool} · {formatSourceQueriedAt(source.queriedAt)}{source.turnId ? ` · 回合 ${shortLibraryId(source.turnId)}` : ""}</small></span>
      <button type="button" className="subtle-button" onClick={() => onCopySource(source.ref)} aria-label={`复制来源 ${source.ref}`}>复制</button>
      {copyNote?.key === `source:${source.ref}` && <em className="library-copy-note" role="status">{copyNote.text}</em>}
    </li>)}
  </ul>;
}
