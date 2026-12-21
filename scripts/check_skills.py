#!/usr/bin/env python3
"""核对工作区技能加载的目录描述符、枚举与列表投影边界。"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
WORKSPACE_FS = "harness/src/boss_harness/workspace_fs.py"
RPC = "harness/src/boss_harness/rpc.py"
APPLICATION = "harness/src/boss_harness/application.py"
PRIVATE_FILES = "harness/src/boss_harness/private_files.py"
CONSTANTS = (
    "MAX_SKILL_BYTES",
    "MAX_SKILL_DESCRIPTORS",
    "MAX_EXISTING_SKILL_ID",
    "MAX_SKILL_NAME_CHARS",
    "MAX_SKILL_DESCRIPTION_CHARS",
    "MAX_SKILL_SCAN_ENTRIES",
)
READ_FRAGMENTS = (
    "os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW",
    "os.open(name, flags, dir_fd=parent_fd)",
    "opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino)",
    "handle.read(max_bytes + 1)",
)
SCAN_FRAGMENTS = (
    "open_workspace_chain(self.workspace, self._root_parts)",
    "chain.verify()",
    "with os.scandir(chain.fd) as entries:",
    'if error.reason in {"not_directory", "changed"}:',
    "entry.is_dir(follow_symlinks=False) or entry.is_symlink()",
    'read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)',
    "技能目录不能是符号链接；请改为工作区内的普通目录",
    "limit = min(limit * 2, self.MAX_SKILL_SCAN_ENTRIES)",
)
FS_FRAGMENTS = (
    "os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW",
    "os.stat(name, dir_fd=parent_fd, follow_symlinks=False)",
    "os.open(name, flags, dir_fd=parent_fd)",
    "os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)",
    "os.fchmod(handle.fileno(), mode)",
    "verify_directory_entry(parent_fd: int",
    "def verify(self) -> None:",
    "for step in self._steps:",
    "verify_directory_entry(",
    "verify: Callable[[], None] | None = None",
    "verify_chain()",
    "if (opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino):",
)
PROJECTION_FRAGMENTS = (
    'descriptor["name"] = name[:cls.MAX_SKILL_NAME_CHARS]',
    'descriptor["description"] = description[:cls.MAX_SKILL_DESCRIPTION_CHARS]',
    "problems[:self.MAX_SKILL_DESCRIPTORS]",
)
USER_ROOT_FRAGMENTS = (
    "self.state_dir = self._owner.root",
    "user_root=_user_skills_root(",
    "self.state_dir, requested_state_dir=state_dir)",
    "resolve_trusted_user_skill_root(user_root)",
    "not metadata.st_mode & 0o022",
    "USER_SKILL_ROOT_UNTRUSTED",
    "USER_SKILL_ROOT_UNSUPPORTED",
)
FORBIDDEN_ENUMERATION = re.compile(r"\.(?:glob|rglob|iterdir)\(")


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _parse(relative: str) -> ast.Module:
    try:
        return ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _assigned(tree: ast.Module) -> dict[str, ast.expr]:
    values: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                values[target.id] = node.value
    return values


def _int_expression(node: ast.expr, values: dict[str, ast.expr],
                    seen: frozenset[str] = frozenset()) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return (_int_expression(node.left, values, seen)
                * _int_expression(node.right, values, seen))
    if isinstance(node, ast.Name) and node.id not in seen and node.id in values:
        return _int_expression(values[node.id], values, seen | {node.id})
    raise ValueError("技能常量必须是正整数表达式")


def check_skills() -> tuple[int, int, int]:
    text = _read(RESOURCES)
    filesystem = _read(WORKSPACE_FS)
    application = _read(APPLICATION)
    private_files = _read(PRIVATE_FILES)
    values = _assigned(_parse(RESOURCES))
    constants: dict[str, int] = {}
    for name in CONSTANTS:
        if name not in values:
            raise ValueError(f"resources.py 缺少技能常量 {name}")
        try:
            constants[name] = _int_expression(values[name], values)
        except ValueError:
            raise ValueError(f"resources.py 的 {name} 必须是正整数表达式") from None
    rpc_values = _assigned(_parse(RPC))
    if "MAX_FRAME_BYTES" not in rpc_values:
        raise ValueError("rpc.py 缺少 MAX_FRAME_BYTES")
    frame = _int_expression(rpc_values["MAX_FRAME_BYTES"], rpc_values)
    if constants["MAX_SKILL_SCAN_ENTRIES"] < constants["MAX_SKILL_DESCRIPTORS"]:
        raise ValueError("MAX_SKILL_SCAN_ENTRIES 不得小于 MAX_SKILL_DESCRIPTORS")
    if constants["MAX_SKILL_BYTES"] > frame:
        raise ValueError("MAX_SKILL_BYTES 不得超过内核 MAX_FRAME_BYTES")
    for fragment in READ_FRAGMENTS:
        if fragment not in filesystem:
            raise ValueError(f"workspace_fs.py 的技能读取缺少：{fragment}")
    for fragment in SCAN_FRAGMENTS:
        if fragment not in text:
            raise ValueError(f"resources.py 的技能枚举缺少：{fragment}")
    for fragment in FS_FRAGMENTS:
        if fragment not in filesystem:
            raise ValueError(f"workspace_fs.py 的安全原语缺少：{fragment}")
    for fragment in PROJECTION_FRAGMENTS:
        if fragment not in text:
            raise ValueError(f"resources.py 的技能投影缺少：{fragment}")
    for fragment in USER_ROOT_FRAGMENTS:
        if fragment not in application and fragment not in private_files and fragment not in text:
            raise ValueError(f"用户级技能根信任边界缺少：{fragment}")
    if re.search(r"\bstate_dir\s*\.parent\s*/", application):
        raise ValueError("ApplicationService 不得从未规范化的状态目录推导用户级技能根")
    start = text.find("class SkillCatalog:")
    if start < 0:
        raise ValueError("resources.py 缺少 SkillCatalog")
    end = text.find("\nclass ", start + 1)
    catalog = text[start:] if end < 0 else text[start:end]
    match = FORBIDDEN_ENUMERATION.search(catalog)
    if match is not None:
        raise ValueError(f"SkillCatalog 不得使用 {match.group(0)} 枚举技能目录")
    for fragment in ("self.root /", "_read_bounded", "os.path.islink", "os.islink"):
        if fragment in catalog:
            raise ValueError(f"SkillCatalog 不得按路径读取：{fragment}")
    return (len(constants), len(READ_FRAGMENTS) + len(SCAN_FRAGMENTS) + len(USER_ROOT_FRAGMENTS),
            len(PROJECTION_FRAGMENTS) + len(FS_FRAGMENTS))


def main() -> int:
    try:
        constants, guards, projections = check_skills()
    except ValueError as error:
        print(f"工作区技能边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工作区技能边界一致：{constants} 个常量、{guards} 项读取 / 枚举 / 根信任防护、"
          f"{projections} 项投影上限")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
