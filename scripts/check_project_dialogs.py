#!/usr/bin/env python3
"""核对 ProjectDialogs 的展示契约与 AppShell 的父层接线。

ProjectDialogs 只负责三个项目弹窗的受控展示；项目状态、路由、持久化和清理
副作用继续留在 AppShell。该检查同时固定关键文案、表单约束、焦点回退和唯一
挂载点，避免后续视觉抽取把行为悄悄搬进子组件或删掉可访问性契约。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT_DIALOGS = ROOT / "apps/desktop/src/renderer/src/components/ProjectDialogs.tsx"
APP_SHELL = ROOT / "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"

PROJECT_FRAGMENTS = (
    "newProject &&",
    "renameProject &&",
    "removeProject &&",
    'title="新建项目"',
    'title="更改项目显示名称"',
    'title="移除本地分组"',
    'className="compact-dialog"',
    'returnFocus={returnFocus}',
    'className="dialog-form" onSubmit={event => { event.preventDefault(); onCreateProject(); }}',
    'className="dialog-form" onSubmit={event => { event.preventDefault(); onRenameProject(); }}',
    'autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2}',
    'value={projectName} onChange={event => onProjectNameChange(event.target.value)}',
    'value={folderName} onChange={event => onFolderNameChange(event.target.value)}',
    'preferencesSaveFailed ? "创建一个项目分组；本机存储不可用，重启后不会保留。"',
    ': "创建一个保存在此设备上的项目分组。"',
    'preferencesSaveFailed ? "显示名称只在本次运行有效；本机存储不可用。"',
    ': "显示名称保存在此设备上。"',
    'className="context-panel-warning" role="alert"',
    '项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符',
    'disabled={!projectName.trim() || projectNameTooLong}',
    'disabled={!folderName.trim() || folderNameTooLong}',
    'removeProject.name',
    'onClick={onCloseRemoveProject}>取消</button>',
    'onClick={onRemoveProject}>移除分组</button>',
    'onSubmit={event => { event.preventDefault(); onCreateProject(); }}',
    'onSubmit={event => { event.preventDefault(); onRenameProject(); }}',
    'onClose={onCloseNewProject}',
    'onClose={onCloseRenameProject}',
    'onClose={onCloseRemoveProject}',
)

APP_PROPS = (
    "newProject",
    "projectName",
    "projectNameTooLong",
    "preferencesSaveFailed",
    "onCloseNewProject",
    "onProjectNameChange",
    "onCreateProject",
    "renameProject",
    "folderName",
    "folderNameTooLong",
    "onCloseRenameProject",
    "onFolderNameChange",
    "onRenameProject",
    "removeProject",
    "onCloseRemoveProject",
    "onRemoveProject",
    "returnFocus",
)

PARENT_SIDE_EFFECTS = (
    "crypto.randomUUID",
    "setGroups",
    "setDraftProjectId",
    "openRoute",
    "setProjectAliases",
    "setThreadGroups",
    "setRemoveProject",
)

CHILD_FORBIDDEN = (
    "crypto.randomUUID",
    "setGroups",
    "setDraftProjectId",
    "openRoute",
    "setProjectAliases",
    "setThreadGroups",
    "setRemoveProject",
    "window.boss",
    "ipcRenderer",
    "dangerouslySetInnerHTML",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(project: str, app: str) -> int:
    checked = _expect(PROJECT_FRAGMENTS, project, str(PROJECT_DIALOGS))
    matches = list(re.finditer(r"<ProjectDialogs\b[\s\S]*?/\s*>", app))
    if len(matches) != 1:
        raise ValueError(f"{APP_SHELL} 必须恰好挂载一个 ProjectDialogs")
    project_mount = matches[0].group(0)
    checked += 1
    for prop in APP_PROPS:
        count = project_mount.count(f"      {prop}=")
        if count != 1:
            raise ValueError(f"{APP_SHELL} 的 ProjectDialogs prop {prop} 应恰好出现一次，实际 {count}")
    checked += len(APP_PROPS)
    for marker in PARENT_SIDE_EFFECTS:
        if marker not in app:
            raise ValueError(f"{APP_SHELL} 缺少父层副作用：{marker}")
        if marker in project:
            raise ValueError(f"{PROJECT_DIALOGS} 不得包含父层副作用：{marker}")
    checked += len(PARENT_SIDE_EFFECTS)
    for marker in CHILD_FORBIDDEN:
        if marker in project:
            raise ValueError(f"{PROJECT_DIALOGS} 不得包含运行时能力：{marker}")
    checked += len(CHILD_FORBIDDEN)
    if project.count("<ModalSurface") != 3:
        raise ValueError(f"{PROJECT_DIALOGS} 必须保留三个 ModalSurface")
    checked += 1
    if project.count("returnFocus={returnFocus}") != 2:
        raise ValueError(f"{PROJECT_DIALOGS} 的重命名和移除弹窗必须各有一个 returnFocus")
    checked += 1
    return checked


def _check_documentation(structure: int) -> None:
    docs = _read(DOCS)
    if "`check_project_dialogs.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_project_dialogs.py")
    if f"共 {structure} 项结构、0 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_project_dialogs.py 检查 {structure} 项结构、0 项行为")


def check_project_dialogs() -> tuple[int, int]:
    project = _read(PROJECT_DIALOGS)
    app = _read(APP_SHELL)
    structure = _check_structure(project, app)
    _check_documentation(structure)
    return structure, 0


def main() -> int:
    try:
        structure, behavior = check_project_dialogs()
    except (OSError, ValueError) as error:
        print(f"项目弹窗契约核对失败，{error}", file=sys.stderr)
        return 2
    print(f"项目弹窗契约一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
