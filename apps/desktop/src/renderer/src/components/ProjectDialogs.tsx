import { ModalSurface } from "./ModalSurface";
import "../styles/new-project.css";
import type { ProjectFolder } from "../data/mockData";
import { PROJECT_NAME_MAX_LENGTH } from "../data/projectName";

export interface ProjectDialogsProps {
  newProject: boolean;
  projectName: string;
  projectNameTooLong: boolean;
  preferencesSaveFailed: boolean;
  onCloseNewProject: () => void;
  onProjectNameChange: (name: string) => void;
  onCreateProject: () => void;
  renameProject: ProjectFolder | null;
  folderName: string;
  folderNameTooLong: boolean;
  onCloseRenameProject: () => void;
  onFolderNameChange: (name: string) => void;
  onRenameProject: () => void;
  removeProject: ProjectFolder | null;
  onCloseRemoveProject: () => void;
  onRemoveProject: () => void;
  returnFocus: () => HTMLElement | null;
}

export function ProjectDialogs({
  newProject,
  projectName,
  projectNameTooLong,
  preferencesSaveFailed,
  onCloseNewProject,
  onProjectNameChange,
  onCreateProject,
  renameProject,
  folderName,
  folderNameTooLong,
  onCloseRenameProject,
  onFolderNameChange,
  onRenameProject,
  removeProject,
  onCloseRemoveProject,
  onRemoveProject,
  returnFocus,
}: ProjectDialogsProps) {
  return <>
    {newProject && <ModalSurface title="新建项目" onClose={onCloseNewProject} className="compact-dialog new-project-surface"><form className="dialog-form new-project-form" onSubmit={event => { event.preventDefault(); onCreateProject(); }}><label>项目名称<input autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2} value={projectName} onChange={event => onProjectNameChange(event.target.value)} placeholder="例如：核心产研团队招聘" /></label><p>{preferencesSaveFailed ? "创建一个项目分组；本机存储不可用，重启后不会保留。" : "创建一个保存在此设备上的项目分组。"}</p>{projectNameTooLong && <p className="context-panel-warning" role="alert">项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符</p>}<button className="solid-button" disabled={!projectName.trim() || projectNameTooLong}>创建项目</button></form></ModalSurface>}
    {renameProject && <ModalSurface title="更改项目显示名称" onClose={onCloseRenameProject} className="compact-dialog" returnFocus={returnFocus}><form className="dialog-form" onSubmit={event => { event.preventDefault(); onRenameProject(); }}><label>项目名称<input autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2} value={folderName} onChange={event => onFolderNameChange(event.target.value)} /></label><p>{preferencesSaveFailed ? "显示名称只在本次运行有效；本机存储不可用。" : "显示名称保存在此设备上。"}</p>{folderNameTooLong && <p className="context-panel-warning" role="alert">项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符</p>}<button className="solid-button" disabled={!folderName.trim() || folderNameTooLong}>保存</button></form></ModalSurface>}
    {removeProject && <ModalSurface title="移除本地分组" onClose={onCloseRemoveProject} className="compact-dialog" returnFocus={returnFocus}><div className="dialog-form"><p>移除“{removeProject.name}”后，其中的聊天会回到原项目。</p><div className="dialog-actions"><button className="secondary-button" onClick={onCloseRemoveProject}>取消</button><button className="solid-button danger-button" onClick={onRemoveProject}>移除分组</button></div></div></ModalSurface>}
  </>;
}
