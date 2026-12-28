import type { RefObject } from "react";
import { ModalSurface } from "./ModalSurface";
import type { SessionItem } from "../data/mockData";
import { MAX_ALIAS_LENGTH } from "../data/aliasMigration";

export interface SessionDialogsProps {
  rename: SessionItem | null;
  name: string;
  renameBusy: boolean;
  renameNameTooLong: boolean;
  hasRenameHandler: boolean;
  renameInput: RefObject<HTMLInputElement | null>;
  renameSave: RefObject<HTMLButtonElement | null>;
  onCloseRename: () => void;
  onNameChange: (name: string) => void;
  onConfirmRename: () => void;
  deleteSession: SessionItem | null;
  deleteBusy: boolean;
  deleteDisplayName: string;
  deleteCleanup: string[];
  deleteButton: RefObject<HTMLButtonElement | null>;
  onCloseDelete: () => void;
  onConfirmDelete: () => void;
  returnFocus: () => HTMLElement | null;
}

export function SessionDialogs({
  rename,
  name,
  renameBusy,
  renameNameTooLong,
  hasRenameHandler,
  renameInput,
  renameSave,
  onCloseRename,
  onNameChange,
  onConfirmRename,
  deleteSession,
  deleteBusy,
  deleteDisplayName,
  deleteCleanup,
  deleteButton,
  onCloseDelete,
  onConfirmDelete,
  returnFocus,
}: SessionDialogsProps) {
  return <>
    {rename && <ModalSurface title="更改显示名称" onClose={() => { if (!renameBusy) onCloseRename(); }} closeDisabled={renameBusy} className="compact-dialog" returnFocus={returnFocus}><form className="dialog-form" onSubmit={event => { event.preventDefault(); onConfirmRename(); }}><label>聊天名称<input ref={renameInput} data-rename-action="input" autoFocus value={name} maxLength={MAX_ALIAS_LENGTH * 2} disabled={renameBusy} onChange={event => onNameChange(event.target.value)} /></label><p>{hasRenameHandler ? "名称会写入本地内核并随会话保存。" : "只更新此工作区的显示名称。"}</p>{renameNameTooLong && <p className="context-panel-warning" role="alert">名称最多 {MAX_ALIAS_LENGTH} 字符</p>}<button ref={renameSave} data-rename-action="save" className="solid-button" disabled={!name.trim() || renameBusy || renameNameTooLong}>{renameBusy ? "正在保存…" : "保存"}</button></form></ModalSurface>}
    {deleteSession && <ModalSurface title="删除聊天" onClose={() => { if (!deleteBusy) onCloseDelete(); }} closeDisabled={deleteBusy} className="compact-dialog" returnFocus={returnFocus}><div className="dialog-form">
      <p>“{deleteDisplayName}”及其全部消息会从本机移除，无法恢复。</p>
      {deleteCleanup.length > 0 && <p data-delete-cleanup>{`删除时还会一并清除该聊天在本机保留的${deleteCleanup.join("、")}。`}</p>}
      <p>仍有运行中的回合或排队消息时，内核会拒绝删除；请先停止当前回合。</p>
      <div className="dialog-actions">
        <button className="secondary-button" disabled={deleteBusy} onClick={onCloseDelete}>取消</button>
        <button ref={deleteButton} data-delete-chat-action="delete" className="solid-button danger-button" disabled={deleteBusy} onClick={() => { onConfirmDelete(); }}>{deleteBusy ? "正在删除…" : "删除聊天"}</button>
      </div>
    </div></ModalSurface>}
  </>;
}
