#!/usr/bin/env python3
"""核对随内核分发的内置技能。

内置技能放在 `harness/src/boss_harness/builtin_skills/<id>/SKILL.md`，随
`src/boss_harness` 包一起进入 wheel。`SkillCatalog` 接受可选的 `builtin_root`：
扫描时内置技能排在最后并按 id 去重，工作区同名技能优先，descriptor 带
`builtin: true`；读取与上下文加载按 descriptor 回到内置目录，创建 / 替换 /
删除仍只落工作区。内置目录缺失或不可读时按没有内置技能处理，不连累工作区。
这里固定接线、只读边界与每个内置技能文件的基本约束。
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

INIT_FRAGMENTS = (
    "def __init__(self, root: Path, builtin_root: Path | None = None) -> None:",
    "self.builtin_root = None if builtin_root is None else Path(os.path.abspath(builtin_root))",
)
CANDIDATE_FRAGMENTS = (
    "def _builtin_candidates(self, limit: int) -> list[tuple[str, Path]]:",
    "if self.builtin_root is None:",
    "return []",
    "entries = os.scandir(self.builtin_root)",
    "return sorted(candidates, key=lambda candidate: candidate[0])[:limit]",
)
SCAN_FRAGMENTS = (
    "seen = {skill_id for skill_id, _ in candidates}",
    "if skill_id not in seen)",
    "for skill_id, path, builtin in merged:",
    'descriptor["builtin"] = True',
)
READ_FRAGMENTS = (
    "def _skill_file(self, skill: dict) -> tuple[Path, Path]:",
    'if skill.get("builtin") and self.builtin_root is not None:',
    'return self.builtin_root / skill["id"] / "SKILL.md", self.builtin_root',
    'return self.root / skill["id"] / "SKILL.md", self.root',
)
APPLICATION_FRAGMENTS = (
    'builtin_root=Path(__file__).resolve().parent / "builtin_skills")',
)
# 只读来源只允许出现在这三个方法里；写入方法必须继续只用 create_root。
READONLY_METHODS = {"__init__", "_builtin_candidates", "_skill_file"}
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
    users = sorted(name for name, body in sections.items() if "self.builtin_root" in body)
    unexpected = [name for name in users if name not in READONLY_METHODS]
    if unexpected:
        raise ValueError(f"{RESOURCES} 的内置技能根只能在只读方法中使用：{'、'.join(unexpected)}")
    missing = sorted(READONLY_METHODS - set(users))
    if missing:
        raise ValueError(f"{RESOURCES} 的只读方法没有使用内置技能根：{'、'.join(missing)}")
    return len(users)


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


def check_builtin_skills() -> int:
    resources = _read(RESOURCES)
    constants = _skill_constants(resources)
    for name in ("MAX_SKILL_BYTES", "MAX_SKILL_DESCRIPTORS", "MAX_SKILL_NAME_CHARS",
                 "MAX_SKILL_DESCRIPTION_CHARS"):
        if name not in constants:
            raise ValueError(f"{RESOURCES} 缺少常量 {name}")
    checked = _expect(INIT_FRAGMENTS, resources, RESOURCES)
    checked += _expect(CANDIDATE_FRAGMENTS, resources, RESOURCES)
    checked += _expect(SCAN_FRAGMENTS, resources, RESOURCES)
    checked += _expect(READ_FRAGMENTS, resources, RESOURCES)
    checked += _readonly_boundary(resources)
    application = _read(APPLICATION)
    checked += _expect(APPLICATION_FRAGMENTS, application, APPLICATION)
    # hatchling 默认打包包目录内的全部文件；固定包目标，避免内置技能被换到包外。
    checked += _expect(('packages = ["src/boss_harness"]',), _read(PYPROJECT), PYPROJECT)
    skills = _builtin_skills(constants)
    print(f"内置技能目录一致：{checked} 项结构，{skills} 个技能")
    return 0


if __name__ == "__main__":
    sys.exit(check_builtin_skills())
