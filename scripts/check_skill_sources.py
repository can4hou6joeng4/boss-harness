#!/usr/bin/env python3
"""核对技能的只读来源层与随内核分发的内置技能。

只读来源有两层：用户级技能放在状态目录的上级 `skills`（默认
`~/.boss-harness/skills`），内置技能放在
`harness/src/boss_harness/builtin_skills/<id>/SKILL.md` 并随 `src/boss_harness`
进入 wheel。`SkillCatalog` 接受可选的 `user_root` 与 `builtin_root`：扫描时按
工作区 → 用户级 → 内置的顺序合并并按 id 去重，descriptor 用来源名（`user` /
`builtin`）标记只读层；读取与上下文加载按 descriptor 回到对应目录，创建 /
替换 / 删除仍只落工作区。只读目录缺失或不可读时按该层没有技能处理，不连累
其他层；工作区路径固定为 workspace 根后的字面相对组件，只读来源根允许显式
符号链接但子目录仍逐级无跟随。这里固定接线、只读边界与每个内置技能文件的
基本约束。
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
APPLICATION = "harness/src/boss_harness/application.py"
PYPROJECT = "harness/pyproject.toml"
BUILTIN = "harness/src/boss_harness/builtin_skills"

LOCATION_FRAGMENTS = (
    "def _skill_catalog_location(root: Path, workspace: Path | None) -> tuple[Path, tuple[str, ...]]:",
    "workspace_abs = Path(os.path.abspath(workspace))",
    "workspace_root = _resolved_or_absolute(workspace_abs)",
    "for base in (workspace_abs, workspace_root):",
    "parts = relative.parts",
    "if any(not is_safe_component(part) for part in parts):",
    "return workspace_root, parts",
)
INIT_FRAGMENTS = (
    "def __init__(self, root: Path, builtin_root: Path | None = None,",
    "user_root: Path | None = None, *, workspace: Path | None = None) -> None:",
    "self.workspace, self._root_parts = _skill_catalog_location(root, workspace)",
    "self.root = self.workspace.joinpath(*self._root_parts)",
    "self.user_root = None if user_root is None else Path(os.path.abspath(user_root))",
    "self.builtin_root = None if builtin_root is None else Path(os.path.abspath(builtin_root))",
)
CANDIDATE_FRAGMENTS = (
    "def _readonly_candidates(root: Path | None, limit: int) -> tuple[list[str], bool]:",
    "if root is None:",
    "return [], False",
    "root_fd = open_source_root(root)",
    "except WorkspacePathError:",
    "with os.scandir(root_fd) as entries:",
    "if not SkillCatalog._entry_is_candidate(entry):",
    "candidates.append(entry.name)",
    "os.close(root_fd)",
    "ordered = sorted(candidates)",
    "return ordered[:limit], len(ordered) > limit",
    "def _user_candidates(self, limit: int) -> tuple[list[str], bool]:",
    "return self._readonly_candidates(self.user_root, limit)",
    "def _builtin_candidates(self, limit: int) -> tuple[list[str], bool]:",
    "return self._readonly_candidates(self.builtin_root, limit)",
)
SCAN_FRAGMENTS = (
    'merged = [(skill_id, "workspace") for skill_id in candidates]',
    "readonly_dropped = False",
    'for layer, (ids, layer_dropped) in (("user", self._user_candidates(limit)),',
    '("builtin", self._builtin_candidates(limit))):',
    "readonly_dropped = readonly_dropped or layer_dropped",
    "for skill_id in ids:",
    "if skill_id not in seen:",
    "seen.add(skill_id)",
    "merged.append((skill_id, layer))",
    "for skill_id, layer in merged:",
    'if layer != "workspace":',
    "descriptor[layer] = True",
)
OPEN_FRAGMENTS = (
    "def _open_skill_directory(self, skill_id: str, layer: str) -> Iterator[int]:",
    'if layer in {"user", "builtin"}:',
    'root = self.user_root if layer == "user" else self.builtin_root',
    "root_fd = open_source_root(root)",
    "directory, _ = open_child_directory(root_fd, skill_id)",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    "yield directory",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    "with open_workspace_chain(self.workspace, (*self._root_parts, skill_id)) as chain:",
    "chain.verify()",
    "yield chain.fd",
    "chain.verify()",
)
LAYER_FRAGMENTS = (
    "def _readonly_layer(self, skill_id: str) -> str | None:",
    'for layer, root in (("user", self.user_root), ("builtin", self.builtin_root)):',
    "root_fd = open_source_root(root)",
    "observed = lstat_entry(root_fd, skill_id)",
    "if observed is not None and stat.S_ISDIR(observed.st_mode):",
    "def readonly_root(self, layer: str) -> Path | None:",
    'root = {"user": self.user_root, "builtin": self.builtin_root}.get(layer)',
    "if root is None:",
    "root_fd = open_source_root(root)",
    "with os.scandir(root_fd):",
    "return root",
)
SKILL_LAYER_FRAGMENTS = (
    "def _skill_layer(self, skill: dict) -> str | None:",
    'if skill.get("user"):',
    'return "user" if self.user_root is not None else None',
    'if skill.get("builtin"):',
    'return "builtin" if self.builtin_root is not None else None',
    'return "workspace"',
)
READ_FRAGMENTS = (
    "def _read_skill(self, skill_id: str, layer: str) -> FileRead:",
    "with self._open_skill_directory(skill_id, layer) as directory:",
    'read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)',
    "except WorkspacePathError as error:",
    'return FileRead(f"directory_{error.reason}")',
    'return FileRead("unreadable")',
)
APPLICATION_FRAGMENTS = (
    "skills_root = _skill_catalog_root(self.workspace)",
    'builtin_root=Path(__file__).resolve().parent / "builtin_skills",',
    "user_root=state_dir.parent / \"skills\",",
    "workspace=self.workspace)",
    'user_root = self.skills.readonly_root("user")',
)
# 每个只读根只允许出现在对应的只读方法里；工作区写入不得碰只读来源。
READONLY_METHODS = {
    "self.builtin_root": {"__init__", "_builtin_candidates", "_open_skill_directory",
                          "_skill_layer", "_readonly_layer", "readonly_root"},
    "self.user_root": {"__init__", "_user_candidates", "_open_skill_directory",
                       "_skill_layer", "_readonly_layer", "readonly_root"},
}
METHOD = re.compile(r"^    def (\w+)\(", re.MULTILINE)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _literal_int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left, right = _literal_int(node.left), _literal_int(node.right)
        if left is not None and right is not None:
            return left * right
    return None


def _skill_constants(source: str) -> dict[str, int]:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            constants: dict[str, int] = {}
            for statement in node.body:
                if (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                        and isinstance(statement.targets[0], ast.Name)):
                    value = _literal_int(statement.value)
                    if value is not None:
                        constants[statement.targets[0].id] = value
            return constants
    raise ValueError(f"{RESOURCES} 缺少 SkillCatalog 类")


def _readonly_boundary(source: str) -> int:
    tree = ast.parse(source)
    segment = ""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            lines = source.splitlines()
            segment = "\n".join(lines[node.lineno - 1:node.end_lineno])
            break
    if not segment:
        raise ValueError(f"{RESOURCES} 缺少 SkillCatalog 类")
    sections: dict[str, str] = {}
    matches = list(METHOD.finditer(segment))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(segment)
        sections[match[1]] = segment[match.start():end]
    checked = 0
    for attribute, allowed in READONLY_METHODS.items():
        users = sorted(name for name, body in sections.items() if attribute in body)
        unexpected = [name for name in users if name not in allowed]
        if unexpected:
            raise ValueError(f"{RESOURCES} 的 {attribute} 只能在只读方法中使用：{'、'.join(unexpected)}")
        missing = sorted(allowed - set(users))
        if missing:
            raise ValueError(f"{RESOURCES} 的只读方法没有使用 {attribute}：{'、'.join(missing)}")
        checked += len(users)
    return checked


def _builtin_skills(constants: dict[str, int]) -> int:
    directory = ROOT / BUILTIN
    if not directory.is_dir():
        raise ValueError(f"{BUILTIN} 缺失：内置技能目录必须随包分发")
    checked = 0
    ids = []
    for path in sorted(directory.iterdir()):
        if not path.is_dir():
            raise ValueError(f"{BUILTIN} 只能包含技能目录：{path.name}")
        skill = path / "SKILL.md"
        if not skill.is_file():
            raise ValueError(f"内置技能 {path.name} 缺少 SKILL.md")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", path.name):
            raise ValueError(f"内置技能 id 不合法：{path.name}")
        data = skill.read_bytes()
        if not data or len(data) > constants["MAX_SKILL_BYTES"]:
            raise ValueError(f"内置技能 {path.name} 必须非空且不超过 {constants['MAX_SKILL_BYTES']} 字节")
        source = data.decode("utf-8")
        lines = source.splitlines()
        if not lines or lines[0].strip() != "---":
            raise ValueError(f"内置技能 {path.name} 缺少 frontmatter")
        closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if closing is None:
            raise ValueError(f"内置技能 {path.name} 的 frontmatter 没有结束线")
        fields = {}
        for line in lines[1:closing]:
            match = re.match(r"^(name|description):\s*(.+)$", line)
            if match:
                if match[1] in fields:
                    raise ValueError(f"内置技能 {path.name} 的 {match[1]} 重复")
                fields[match[1]] = match[2].strip("\"'")
        if "name" not in fields or not fields["description"]:
            raise ValueError(f"内置技能 {path.name} 必须同时声明 name 与 description")
        if len(fields["name"]) > constants["MAX_SKILL_NAME_CHARS"]:
            raise ValueError(f"内置技能 {path.name} 的 name 超过展示上限")
        if len(fields["description"]) > constants["MAX_SKILL_DESCRIPTION_CHARS"]:
            raise ValueError(f"内置技能 {path.name} 的 description 超过展示上限")
        ids.append(path.name)
        checked += 1
    if not ids:
        raise ValueError(f"{BUILTIN} 至少需要一个内置技能")
    if len(ids) > constants["MAX_SKILL_DESCRIPTORS"]:
        raise ValueError(f"{BUILTIN} 的技能数超过 MAX_SKILL_DESCRIPTORS")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{BUILTIN} 的技能 id 必须唯一")
    return checked


def check_skill_sources() -> int:
    resources = _read(RESOURCES)
    constants = _skill_constants(resources)
    for name in ("MAX_SKILL_BYTES", "MAX_SKILL_DESCRIPTORS", "MAX_SKILL_NAME_CHARS",
                 "MAX_SKILL_DESCRIPTION_CHARS"):
        if name not in constants:
            raise ValueError(f"{RESOURCES} 缺少常量 {name}")
    checked = _expect(LOCATION_FRAGMENTS, resources, RESOURCES)
    checked += _expect(INIT_FRAGMENTS, resources, RESOURCES)
    checked += _expect(CANDIDATE_FRAGMENTS, resources, RESOURCES)
    checked += _expect(SCAN_FRAGMENTS, resources, RESOURCES)
    checked += _expect(OPEN_FRAGMENTS, resources, RESOURCES)
    checked += _expect(LAYER_FRAGMENTS, resources, RESOURCES)
    checked += _expect(SKILL_LAYER_FRAGMENTS, resources, RESOURCES)
    checked += _expect(READ_FRAGMENTS, resources, RESOURCES)
    checked += _readonly_boundary(resources)
    application = _read(APPLICATION)
    checked += _expect(APPLICATION_FRAGMENTS, application, APPLICATION)
    # hatchling 默认打包包目录内的全部文件；固定包目标，避免内置技能被换到包外。
    checked += _expect(('packages = ["src/boss_harness"]',), _read(PYPROJECT), PYPROJECT)
    skills = _builtin_skills(constants)
    print(f"技能来源一致：{checked} 项结构，{skills} 个内置技能")
    return 0


if __name__ == "__main__":
    sys.exit(check_skill_sources())
