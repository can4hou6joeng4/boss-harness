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
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts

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
    'className="dialog-form new-project-form" onSubmit={event => { event.preventDefault(); onCreateProject(); }}',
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
    'className="solid-button danger-button" onClick={onRemoveProject}>移除分组</button>',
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

PARENT_SIDE_EFFECT_BLOCKS = (
    (
        "创建项目副作用",
        "const id = \"group-\" + crypto.randomUUID(); setGroups(prev => [...prev, { id, name: projectName.trim(), sessions: [] }]); setDraftProjectId(id); openRoute({ page: \"home\" });",
    ),
    (
        "重命名项目副作用",
        "setProjectAliases(prev => ({ ...prev, [renameProject.id]: folderName.trim() })); setRenameProject(null);",
    ),
    (
        "移除项目副作用",
        "const id = removeProject.id; setGroups(prev => prev.filter(folder => folder.id !== id)); setThreadGroups(prev => Object.fromEntries(Object.entries(prev).filter(([, folderId]) => folderId !== id))); if (draftProjectId === id) setDraftProjectId(\"\"); setRemoveProject(null);",
    ),
)

APP_SHELL_FORBIDDEN = (
    'title="新建项目"',
    'title="更改项目显示名称"',
    'title="移除本地分组"',
    '<form className="dialog-form"',
)

BEHAVIOR_MUTATIONS = (
    ("新建条件", "project", "newProject &&"),
    ("重命名条件", "project", "renameProject &&"),
    ("移除条件", "project", "removeProject &&"),
    ("新建标题", "project", 'title="新建项目"'),
    ("重命名标题", "project", 'title="更改项目显示名称"'),
    ("移除标题", "project", 'title="移除本地分组"'),
    ("新建表单", "project", 'className="dialog-form new-project-form" onSubmit={event => { event.preventDefault(); onCreateProject(); }}'),
    ("重命名表单", "project", 'className="dialog-form" onSubmit={event => { event.preventDefault(); onRenameProject(); }}'),
    ("项目名称受控值", "project", 'value={projectName} onChange={event => onProjectNameChange(event.target.value)}'),
    ("文件夹名称受控值", "project", 'value={folderName} onChange={event => onFolderNameChange(event.target.value)}'),
    ("移除项目名称", "project", "removeProject.name"),
    ("取消移除", "project", 'onClick={onCloseRemoveProject}>取消</button>'),
    ("确认移除", "project", 'onClick={onRemoveProject}>移除分组</button>'),
    ("移除分组危险视觉", "project", "danger-button"),
    ("项目挂载", "app", "<ProjectDialogs"),
    ("项目挂载 props", "app", "newProject="),
    ("创建副作用", "app", "crypto.randomUUID()"),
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


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _expect_count(text: str, fragment: str, expected: int, label: str) -> int:
    actual = text.count(fragment)
    if actual != expected:
        raise ValueError(f"{label} 的 {fragment} 应出现 {expected} 次，实际 {actual}")
    return 1


def _check_structure(project: str, app: str) -> int:
    checked = _expect(PROJECT_FRAGMENTS, project, str(PROJECT_DIALOGS))
    matches = list(re.finditer(r"<ProjectDialogs\b[\s\S]*?/\s*>", app))
    if len(matches) != 1:
        raise ValueError(f"{APP_SHELL} 必须恰好挂载一个 ProjectDialogs")
    project_mount = matches[0].group(0)
    checked += 1
    for prop in APP_PROPS:
        count = len(re.findall(rf"\b{re.escape(prop)}=", project_mount))
        if count != 1:
            raise ValueError(f"{APP_SHELL} 的 ProjectDialogs prop {prop} 应恰好出现一次，实际 {count}")
    checked += len(APP_PROPS)
    normalized_app = _normalize(app)
    normalized_project = _normalize(project)
    for label, block in PARENT_SIDE_EFFECT_BLOCKS:
        if block not in normalized_app:
            raise ValueError(f"{APP_SHELL} 缺少父层连续副作用：{label}")
        checked += 1
    for marker in PARENT_SIDE_EFFECTS:
        if marker in project:
            raise ValueError(f"{PROJECT_DIALOGS} 不得包含父层副作用：{marker}")
    for marker in CHILD_FORBIDDEN:
        if marker in project:
            raise ValueError(f"{PROJECT_DIALOGS} 不得包含运行时能力：{marker}")
    checked += len(CHILD_FORBIDDEN)
    checked += _expect_count(project, "<ModalSurface", 3, str(PROJECT_DIALOGS))
    checked += _expect_count(project, 'className="compact-dialog new-project-surface"', 1, str(PROJECT_DIALOGS))
    checked += _expect_count(project, 'className="compact-dialog"', 2, str(PROJECT_DIALOGS))
    checked += _expect_count(project, "returnFocus={returnFocus}", 2, str(PROJECT_DIALOGS))
    checked += _expect_count(project, "autoFocus maxLength={PROJECT_NAME_MAX_LENGTH * 2}", 2, str(PROJECT_DIALOGS))
    checked += _expect_count(project, 'className="context-panel-warning" role="alert"', 2, str(PROJECT_DIALOGS))
    checked += _expect_count(project, "项目名称最多 {PROJECT_NAME_MAX_LENGTH} 字符", 2, str(PROJECT_DIALOGS))
    for fragment in APP_SHELL_FORBIDDEN:
        if fragment in app:
            raise ValueError(f"{APP_SHELL} 不得重新包含项目弹窗展示：{fragment}")
        checked += 1
    return checked


def _check_behaviors(project: str, app: str) -> int:
    behavior = 0
    for label, source, fragment in BEHAVIOR_MUTATIONS:
        mutated_project = project
        mutated_app = app
        if source == "project":
            mutated_project = project.replace(fragment, "", 1)
        else:
            mutated_app = app.replace(fragment, "", 1)
        try:
            _check_structure(mutated_project, mutated_app)
        except ValueError:
            behavior += 1
        else:
            raise ValueError(f"行为守卫未拒绝 mutation：{label}")
    return behavior


def check_project_dialogs() -> tuple[int, int]:
    project = _read(PROJECT_DIALOGS)
    app = _read(APP_SHELL)
    structure = _check_structure(project, app)
    behavior = _check_behaviors(project, app)
    require_documented_counts(
        _read(DOCS), str(DOCS), "check_project_dialogs.py", structure, behavior
    )
    return structure, behavior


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
