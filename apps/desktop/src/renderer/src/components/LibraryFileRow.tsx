import { formatCount } from "@boss-harness/shared";
import { IconFolder } from "./Icons";
import type { LibraryFile } from "../data/libraryFiles";

export interface LibraryFileRowProps {
  file: LibraryFile;
  onOpenFile: (path: string) => void;
}

export function LibraryFileRow({ file, onOpenFile }: LibraryFileRowProps) {
  return <button type="button" onClick={() => onOpenFile(file.path)}>
    <div className="library-file-preview"><IconFolder size={32} /><span>{file.kind}</span></div>
    <strong>{file.name}</strong>
    <small>{file.directory || "会话根目录"} · +{formatCount(file.additions)} −{formatCount(file.deletions)}{file.occurrences > 1 ? ` · ${formatCount(file.occurrences)} 次` : ""}</small>
  </button>;
}
