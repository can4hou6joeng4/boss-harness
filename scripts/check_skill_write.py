#!/usr/bin/env python3
"""核对技能创建、替换与删除的独占、原子、摘要与来源投影口径。

`SkillCatalog` 从 workspace 根逐级打开目录描述符，`create` 在技能根目录描述符
上独占 `mkdir`，写入经 `workspace_fs.write_atomic_file` 以临时文件、fsync、
`fchmod`、相对目录描述符 `os.replace` 发布，失败清理空目录与临时文件。
`replace` / `delete` 只操作已核验的普通目录描述符，摘要一致后才写入或先
unlink 后 rmdir；祖先、技能目录或 `SKILL.md` 为符号链接时均拒绝且不触达
外部目标。`create` 与 `replace` 成功后返回工作区来源，并记录当前实际存在的
只读覆盖层。这里固定静态边界，并用临时目录做行为回归。
"""

from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness import resources as resources_module  # noqa: E402
from boss_harness.resources import SkillCatalog  # noqa: E402

RESOURCES = "harness/src/boss_harness/resources.py"
WORKSPACE_FS = "harness/src/boss_harness/workspace_fs.py"
_REAL_SCANDIR = os.scandir

CREATE_ORDER = (
    "def create(self, skill_id: Any, content: Any) -> dict:",
    "if not isinstance(skill_id, str) or not self.SKILL_ID.match(skill_id):",
    'raise ValueError("技能 id 只能包含小写字母、数字、下划线与连字符，且不超过 64 字符")',
    "if not isinstance(content, str):",
    'raise ValueError("技能正文必须是字符串")',
    'data = content.encode("utf-8")',
    "if len(data) > self.MAX_SKILL_BYTES:",
    'raise ValueError(f"技能正文不得超过 {self.MAX_SKILL_BYTES} 字节")',
    "if not data.strip():",
    'raise ValueError("技能正文不能为空")',
    "with open_workspace_chain(self.workspace, self._root_parts, create=True) as chain:",
    "chain.verify()",
    "root_fd = chain.fd",
    "os.mkdir(skill_id, 0o755, dir_fd=root_fd)",
    "except FileExistsError:",
    'raise ValueError("同名技能已存在，不会覆盖") from None',
    "directory_fd = -1",
    "directory_fd, _ = open_child_directory(",
    "root_fd, skill_id, component_index=len(self._root_parts) + 1)",
    "def verify_target() -> None:",
    "chain.verify()",
    "verify_directory_entry(",
    "root_fd, skill_id, directory_fd,",
    "len(self._root_parts) + 1)",
    "verify_target()",
    "write_atomic_file(",
    'directory_fd, "SKILL.md", data, 0o644, ".SKILL-",',
    "verify=verify_target)",
    "except BaseException:",
    "try:",
    "chain.verify()",
    "if directory_fd >= 0:",
    "verify_directory_entry(",
    "root_fd, skill_id, directory_fd,",
    "len(self._root_parts) + 1)",
    "os.rmdir(skill_id, dir_fd=root_fd)",
    "except (OSError, WorkspacePathError):",
    "pass",
    "raise",
    "finally:",
    "if directory_fd >= 0:",
    "os.close(directory_fd)",
    "chain.verify()",
    "os.fsync(root_fd)",
    "for index, created in enumerate(chain.created, start=1):",
    "if created:",
    "os.fsync(chain.fd_at(index - 1))",
    "except WorkspacePathError as error:",
    'if error.reason == "symlink":',
    'raise OSError("技能目录不能是符号链接；请改为工作区内的普通目录") from None',
    "except OSError as exc:",
    'raise OSError(exc.strerror or str(exc) or "技能创建失败") from None',
    "fields = self._fields(content)",
    "return self._descriptor(",
    "skill_id, fields, hashlib.sha256(data).hexdigest(), len(data),",
    'source="workspace", overrides=self._readonly_layers(skill_id))',
)
REPLACE_ORDER = (
    "def replace(self, skill_id: Any, content: Any, expected_digest: Any) -> dict:",
    "skill_id = self._existing_id(skill_id)",
    "if not isinstance(content, str):",
    'data = content.encode("utf-8")',
    "if len(data) > self.MAX_SKILL_BYTES:",
    "if not data.strip():",
    'if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):',
    'raise ValueError("技能摘要格式无效")',
    "chain = open_workspace_chain(self.workspace, (*self._root_parts, skill_id))",
    "except WorkspacePathError as error:",
    'if error.reason == "missing":',
    "if self._readonly_layer(skill_id):",
    'raise ValueError("技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它") from None',
    'raise ValueError("技能不存在或不可编辑") from None',
    "with chain:",
    "try:",
    "chain.verify()",
    "except WorkspacePathError as error:",
    "loaded = self._decode_skill(",
    'read_regular_file(chain.fd, "SKILL.md", self.MAX_SKILL_BYTES)',
    "if loaded is None:",
    'raise ValueError("技能文件不可读取或超过大小限制")',
    "if loaded[2] != expected_digest:",
    'raise ValueError("技能内容已变化，请刷新后重试")',
    "try:",
    "chain.verify()",
    "write_atomic_file(",
    'chain.fd, "SKILL.md", data, 0o644, ".SKILL-",',
    "verify=chain.verify)",
    "except OSError as exc:",
    'raise OSError(exc.strerror or str(exc) or "技能写入失败") from None',
    "fields = self._fields(content)",
    "return self._descriptor(",
    "skill_id, fields, hashlib.sha256(data).hexdigest(), len(data),",
    'source="workspace", overrides=self._readonly_layers(skill_id))',
)
DELETE_ORDER = (
    "def delete(self, skill_id: Any, expected_digest: Any) -> dict:",
    "skill_id = self._existing_id(skill_id)",
    'if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):',
    'raise ValueError("技能摘要格式无效")',
    "chain = open_workspace_chain(self.workspace, (*self._root_parts, skill_id))",
    "except WorkspacePathError as error:",
    'if error.reason == "missing":',
    "if self._readonly_layer(skill_id):",
    'raise ValueError("技能来自只读来源，不能删除") from None',
    'raise ValueError("技能不存在或不可删除") from None',
    "with chain:",
    "try:",
    "chain.verify()",
    "except WorkspacePathError as error:",
    "loaded = self._decode_skill(",
    'read_regular_file(chain.fd, "SKILL.md", self.MAX_SKILL_BYTES)',
    "if loaded is None:",
    'raise ValueError("技能文件不可读取或超过大小限制")',
    "if loaded[2] != expected_digest:",
    'raise ValueError("技能内容已变化，请刷新后重试")',
    "with os.scandir(chain.fd) as scan:",
    "entries = [entry.name for entry in scan]",
    'if entries != ["SKILL.md"]:',
    'raise ValueError("技能目录还包含其他文件，请先手动清理后再删除")',
    "try:",
    "chain.verify()",
    'os.unlink("SKILL.md", dir_fd=chain.fd)',
    "chain.verify()",
    "os.rmdir(skill_id, dir_fd=chain.parent_fd)",
    "os.fsync(chain.parent_fd)",
    'return {"id": skill_id, "digest": expected_digest}',
)
ATOMIC_ORDER = (
    "def write_atomic_file(parent_fd: int, name: str, data: bytes, mode: int,",
    "prefix: str, *,",
    "verify: Callable[[], None] | None = None) -> None:",
    "def verify_chain() -> None:",
    "if verify is not None:",
    "verify()",
    "verify_chain()",
    "existing = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)",
    "for _attempt in range(128):",
    "verify_chain()",
    'candidate = f"{prefix}{uuid.uuid4().hex}.tmp"',
    "os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW",
    "0o600, dir_fd=parent_fd)",
    "verify_chain()",
    'with os.fdopen(descriptor, "wb") as handle:',
    "os.fchmod(handle.fileno(), mode)",
    "os.fsync(handle.fileno())",
    "if current is not None and not stat.S_ISREG(current.st_mode):",
    "verify_chain()",
    "os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)",
    "temporary = None",
    "os.fsync(parent_fd)",
    "finally:",
    "os.unlink(temporary, dir_fd=parent_fd)",
    "except OSError:",
    "pass",
)
CHAIN_FRAGMENTS = (
    "class _DirectoryStep:",
    "def parent_fd(self) -> int:",
    "return self._descriptors[-2]",
    "def verify(self) -> None:",
    "for step in self._steps:",
    "verify_directory_entry(",
    "step.parent_fd, step.name, step.directory_fd, step.component_index)",
    "self._steps = ()",
    "def open_workspace_chain(workspace: Path, parts: Sequence[str], *,",
    "create: bool = False) -> OpenedDirectory:",
    "descriptors = [_open_root(workspace, follow_root_symlink=False)]",
    "parent_fd = descriptors[-1]",
    "descriptor, made = open_child_directory(",
    "steps.append(_DirectoryStep(parent_fd, part, descriptor, index))",
    "return OpenedDirectory(tuple(descriptors), tuple(created), tuple(steps))",
)
VERIFY_ORDER = (
    "def verify_directory_entry(parent_fd: int, name: str, directory_fd: int,",
    "os.stat(name, dir_fd=parent_fd, follow_symlinks=False)",
    "opened = os.fstat(directory_fd)",
    "if stat.S_ISLNK(observed.st_mode):",
    "if not stat.S_ISDIR(observed.st_mode) or not stat.S_ISDIR(opened.st_mode):",
    "if (observed.st_dev, observed.st_ino) != (opened.st_dev, opened.st_ino):",
)
EXISTING_ID_ORDER = (
    "def _existing_id(cls, skill_id: Any) -> str:",
    "if not isinstance(skill_id, str) or not skill_id or len(skill_id) > cls.MAX_EXISTING_SKILL_ID:",
    'raise ValueError("技能 id 必须是 1–200 字符的目录名")',
    'if (skill_id in {".", ".."} or "/" in skill_id or "\\\\" in skill_id',
    "or any(ord(ch) < 32 or ord(ch) == 127 for ch in skill_id)):",
    'raise ValueError("技能 id 不能包含路径分隔符或控制字符")',
    "return skill_id",
)
SKILL_TEXT = "---\nname: Demo\ndescription: 演示技能\n---\n正文"
UPDATED_SKILL_TEXT = "---\nname: Demo\ndescription: 演示技能\n---\n更新正文"


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"缺少方法 SkillCatalog.{name}")


def _function(tree: ast.Module, source: str, name: str) -> str:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"缺少函数 {name}")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"技能写入行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, error_type: type[BaseException], message: str,
                  label: str) -> int:
    try:
        call()
    except error_type as error:
        if str(error) != message:
            raise ValueError(
                f"技能写入行为变化 {label}：期望 {message!r}，实际 {str(error)!r}"
            ) from None
        return 1
    except Exception as error:  # noqa: BLE001 - 区分错误类型
        raise ValueError(
            f"技能写入行为变化 {label}：期望 {error_type.__name__}，"
            f"实际 {type(error).__name__}") from None
    raise ValueError(
        f"技能写入行为变化 {label}：期望 {error_type.__name__}，实际未抛出")


def _snapshot(path: Path) -> tuple[bytes, int]:
    return path.read_bytes(), os.lstat(path).st_mtime_ns


def _tree_snapshot(root: Path) -> tuple[tuple[object, ...], ...]:
    entries: list[tuple[object, ...]] = []

    def visit(path: Path, relative: str) -> None:
        observed = os.lstat(path)
        kind = stat.S_IFMT(observed.st_mode)
        data = path.read_bytes() if stat.S_ISREG(observed.st_mode) else None
        entries.append(
            (relative, kind, observed.st_dev, observed.st_ino,
             observed.st_mtime_ns, data))
        if stat.S_ISDIR(observed.st_mode):
            with _REAL_SCANDIR(path) as scan:
                for entry in sorted(scan, key=lambda item: item.name):
                    child_relative = entry.name if relative == "." else f"{relative}/{entry.name}"
                    visit(Path(entry.path), child_relative)

    visit(root, ".")
    return tuple(entries)


def _replace_ancestor(original: Path, staged: Path, moved: Path,
                      replacement: str) -> tuple[Path, tuple[tuple[object, ...], ...],
                                                  tuple[tuple[object, ...], ...],
                                                  tuple[int, int, int]]:
    os.rename(original, moved)
    if replacement == "symlink":
        os.symlink(staged, original, target_is_directory=True)
        replacement_root = staged
    elif replacement == "directory":
        os.rename(staged, original)
        replacement_root = original
    else:
        raise ValueError(f"未知替换类型：{replacement}")
    observed = os.lstat(original)
    return (
        replacement_root,
        _tree_snapshot(moved),
        _tree_snapshot(replacement_root),
        (observed.st_mode, observed.st_dev, observed.st_ino),
    )


class _SwappingScan:
    def __init__(self, scan, attack) -> None:
        self._scan = scan
        self._attack = attack

    def __enter__(self):
        return self._scan

    def __exit__(self, *_exc: object) -> None:
        try:
            self._scan.close()
        finally:
            self._attack()


class _OsProxy:
    def __init__(self, *, scandir) -> None:
        self.scandir = scandir

    def __getattr__(self, name: str):
        return getattr(os, name)


def _skill_workspace(case: Path, ancestor: str):
    workspace = case / "workspace"
    skills = workspace / ".boss-harness" / "skills"
    demo = skills / "demo"
    demo.mkdir(parents=True)
    (demo / "SKILL.md").write_text(SKILL_TEXT, encoding="utf-8")
    original = workspace / ".boss-harness" if ancestor == ".boss-harness" else skills
    staged = case / "staged"
    moved = case / "moved"
    shutil.copytree(original, staged)
    return workspace, skills, original, staged, moved


def _toctou_checks(base: Path) -> int:
    checked = 0
    digest = hashlib.sha256(SKILL_TEXT.encode("utf-8")).hexdigest()
    for replacement in ("symlink", "directory"):
        for ancestor in (".boss-harness", "skills"):
            # 创建：目录已打开、技能目录已建立后才换名；原子写入前必须复核完整链。
            case = base / f"create-{ancestor[1:]}-{replacement}"
            workspace, skills, original, staged, moved = _skill_workspace(case, ancestor)
            catalog = SkillCatalog(skills, workspace=workspace)
            captured_create: list[tuple[Path, tuple[tuple[object, ...], ...],
                                        tuple[tuple[object, ...], ...],
                                        tuple[int, int, int]]] = []
            real_write = resources_module.write_atomic_file

            def attack_create(*args, **kwargs):
                if not captured_create:
                    captured_create.append(
                        _replace_ancestor(original, staged, moved, replacement))
                return real_write(*args, **kwargs)

            with patch.object(
                    resources_module, "write_atomic_file", side_effect=attack_create):
                expected = (
                    "技能目录不能是符号链接；请改为工作区内的普通目录"
                    if replacement == "symlink" else "技能目录必须是普通目录")
                checked += _expect_error(
                    lambda: catalog.create("new-skill", SKILL_TEXT), OSError, expected,
                    f"创建 {ancestor} {replacement} 换名拒绝")
            replacement_root, moved_before, replacement_before, identity = captured_create[0]
            observed = os.lstat(original)
            checked += _expect_value(
                (_tree_snapshot(moved), _tree_snapshot(replacement_root),
                 (observed.st_mode, observed.st_dev, observed.st_ino)),
                (moved_before, replacement_before, identity),
                f"创建 {ancestor} {replacement} 换名后无改动")

            # 替换：读取与摘要核对后、原子写入前换名。
            case = base / f"replace-{ancestor[1:]}-{replacement}"
            workspace, skills, original, staged, moved = _skill_workspace(case, ancestor)
            catalog = SkillCatalog(skills, workspace=workspace)
            captured_replace: list[tuple[Path, tuple[tuple[object, ...], ...],
                                         tuple[tuple[object, ...], ...],
                                         tuple[int, int, int]]] = []

            def attack_replace(*args, **kwargs):
                if not captured_replace:
                    captured_replace.append(
                        _replace_ancestor(original, staged, moved, replacement))
                return real_write(*args, **kwargs)

            with patch.object(
                    resources_module, "write_atomic_file", side_effect=attack_replace):
                checked += _expect_error(
                    lambda: catalog.replace("demo", UPDATED_SKILL_TEXT, digest),
                    ValueError, "技能目录必须是普通目录",
                    f"替换 {ancestor} {replacement} 换名拒绝")
            replacement_root, moved_before, replacement_before, identity = captured_replace[0]
            observed = os.lstat(original)
            checked += _expect_value(
                (_tree_snapshot(moved), _tree_snapshot(replacement_root),
                 (observed.st_mode, observed.st_dev, observed.st_ino)),
                (moved_before, replacement_before, identity),
                f"替换 {ancestor} {replacement} 换名后无改动")

            # 删除：枚举技能目录后、unlink 前换名。
            case = base / f"delete-{ancestor[1:]}-{replacement}"
            workspace, skills, original, staged, moved = _skill_workspace(case, ancestor)
            catalog = SkillCatalog(skills, workspace=workspace)
            captured_delete: list[tuple[Path, tuple[tuple[object, ...], ...],
                                        tuple[tuple[object, ...], ...],
                                        tuple[int, int, int]]] = []

            def attack_delete(*args, **kwargs):
                scan = _REAL_SCANDIR(*args, **kwargs)

                def replace_on_exit() -> None:
                    if not captured_delete:
                        captured_delete.append(
                            _replace_ancestor(original, staged, moved, replacement))

                return _SwappingScan(scan, replace_on_exit)

            with patch.object(
                    resources_module, "os", _OsProxy(scandir=attack_delete)):
                checked += _expect_error(
                    lambda: catalog.delete("demo", digest), ValueError,
                    "技能目录必须是普通目录",
                    f"删除 {ancestor} {replacement} 换名拒绝")
            replacement_root, moved_before, replacement_before, identity = captured_delete[0]
            observed = os.lstat(original)
            checked += _expect_value(
                (_tree_snapshot(moved), _tree_snapshot(replacement_root),
                 (observed.st_mode, observed.st_dev, observed.st_ino)),
                (moved_before, replacement_before, identity),
                f"删除 {ancestor} {replacement} 换名后无改动")
    return checked


def _behavior_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory:
        base = Path(directory)
        workspace = base / "workspace"
        workspace.mkdir()
        root = workspace / ".boss-harness" / "skills"
        catalog = SkillCatalog(root, workspace=workspace)

        created = catalog.create("demo", SKILL_TEXT)
        target = root / "demo" / "SKILL.md"
        checked += _expect_value(
            (created["id"], created["digest"], target.read_bytes(),
             sorted(entry.name for entry in target.parent.iterdir()),
             stat.S_IMODE(os.lstat(target).st_mode)),
            ("demo", hashlib.sha256(SKILL_TEXT.encode("utf-8")).hexdigest(),
             SKILL_TEXT.encode("utf-8"), ["SKILL.md"], 0o644),
            "正常创建")
        checked += _expect_error(
            lambda: catalog.create("demo", UPDATED_SKILL_TEXT), ValueError,
            "同名技能已存在，不会覆盖", "同名创建拒绝")
        checked += _expect_value(target.read_text(encoding="utf-8"), SKILL_TEXT,
                                 "同名拒绝不改写")
        checked += _expect_error(
            lambda: catalog.replace("demo", UPDATED_SKILL_TEXT, "0" * 64),
            ValueError, "技能内容已变化，请刷新后重试", "替换摘要不符")
        checked += _expect_value(target.read_text(encoding="utf-8"), SKILL_TEXT,
                                 "替换拒绝不改写")
        replaced = catalog.replace("demo", UPDATED_SKILL_TEXT, created["digest"])
        checked += _expect_value(
            (catalog.read("demo")["content"],
             sorted(entry.name for entry in target.parent.iterdir())),
            (UPDATED_SKILL_TEXT, ["SKILL.md"]), "正常替换")
        checked += _expect_error(
            lambda: catalog.delete("demo", created["digest"]), ValueError,
            "技能内容已变化，请刷新后重试", "删除摘要不符")
        removed = catalog.delete("demo", replaced["digest"])
        checked += _expect_value(
            (removed["id"], target.parent.exists()), ("demo", False), "正常删除")

        with patch("boss_harness.resources.write_atomic_file",
                   side_effect=OSError("disk full")):
            checked += _expect_error(
                lambda: catalog.create("rollback", SKILL_TEXT), OSError,
                "disk full", "写入失败回滚")
        checked += _expect_value((root / "rollback").exists(), False,
                                 "写失败删除空技能目录")

        external_skill = base / "external" / "victim"
        external_skill.mkdir(parents=True)
        external_target = external_skill / "SKILL.md"
        external_target.write_text(SKILL_TEXT, encoding="utf-8")
        external_before = _snapshot(external_target)

        (root / "linked-dir").symlink_to(external_skill,
                                         target_is_directory=True)
        problems = {item["id"]: item["reason"]
                    for item in catalog.scan()["problems"]}
        checked += _expect_value(
            problems.get("linked-dir"), "技能目录不能是符号链接", "技能目录链接归类")
        checked += _expect_error(
            lambda: catalog.read("linked-dir"), ValueError, "技能不存在或不可读取",
            "技能目录链接不读取")
        checked += _expect_error(
            lambda: catalog.create("linked-dir", UPDATED_SKILL_TEXT), ValueError,
            "同名技能已存在，不会覆盖", "技能目录链接不覆盖")
        checked += _expect_error(
            lambda: catalog.replace("linked-dir", UPDATED_SKILL_TEXT, "0" * 64),
            ValueError, "技能目录必须是普通目录", "技能目录链接不替换")
        checked += _expect_error(
            lambda: catalog.delete("linked-dir", "0" * 64), ValueError,
            "技能目录必须是普通目录", "技能目录链接不删除")

        (root / "linked-file").mkdir()
        (root / "linked-file" / "SKILL.md").symlink_to(external_target)
        problems = {item["id"]: item["reason"]
                    for item in catalog.scan()["problems"]}
        checked += _expect_value(
            problems.get("linked-file"),
            "SKILL.md 不是普通文件（可能是符号链接或目录）", "技能文件链接归类")
        checked += _expect_error(
            lambda: catalog.replace("linked-file", UPDATED_SKILL_TEXT, "0" * 64),
            ValueError, "技能文件不可读取或超过大小限制", "技能文件链接不替换")
        checked += _expect_error(
            lambda: catalog.delete("linked-file", "0" * 64), ValueError,
            "技能文件不可读取或超过大小限制", "技能文件链接不删除")
        checked += _expect_value(_snapshot(external_target), external_before,
                                 "技能链接目标不变")

        linked_workspace = base / "linked-workspace"
        linked_workspace.mkdir()
        ancestor_target = base / "ancestor-outside"
        (ancestor_target / "skills" / "victim").mkdir(parents=True)
        ancestor_file = ancestor_target / "skills" / "victim" / "SKILL.md"
        ancestor_file.write_text(SKILL_TEXT, encoding="utf-8")
        ancestor_before = _snapshot(ancestor_file)
        (linked_workspace / ".boss-harness").symlink_to(
            ancestor_target, target_is_directory=True)
        linked_catalog = SkillCatalog(
            linked_workspace / ".boss-harness" / "skills",
            workspace=linked_workspace)
        checked += _expect_error(
            linked_catalog.list, ValueError,
            "技能目录不能是符号链接；请改为工作区内的普通目录", "祖先链接不列出")
        checked += _expect_error(
            lambda: linked_catalog.read("victim"), ValueError,
            "技能目录不能是符号链接；请改为工作区内的普通目录", "祖先链接不读取")
        checked += _expect_error(
            lambda: linked_catalog.create("created", SKILL_TEXT), OSError,
            "技能目录不能是符号链接；请改为工作区内的普通目录", "祖先链接不创建")
        checked += _expect_error(
            lambda: linked_catalog.replace("victim", UPDATED_SKILL_TEXT, "0" * 64),
            ValueError, "技能目录必须是普通目录", "祖先链接不替换")
        checked += _expect_error(
            lambda: linked_catalog.delete("victim", "0" * 64), ValueError,
            "技能目录必须是普通目录", "祖先链接不删除")
        checked += _expect_value(_snapshot(ancestor_file), ancestor_before,
                                 "祖先链接外部文件不变")
        checked += _expect_value(
            (ancestor_target / "skills" / "created").exists(), False,
            "祖先链接未创建外部目录")

        legacy_workspace = base / "legacy-workspace"
        legacy_workspace.mkdir()
        legacy_target = base / "legacy-outside"
        (legacy_target / "skills" / "victim").mkdir(parents=True)
        legacy_file = legacy_target / "skills" / "victim" / "SKILL.md"
        legacy_file.write_text(SKILL_TEXT, encoding="utf-8")
        legacy_before = _snapshot(legacy_file)
        (legacy_workspace / ".boss-cli").symlink_to(
            legacy_target, target_is_directory=True)
        legacy_catalog = SkillCatalog(
            legacy_workspace / ".boss-cli" / "skills", workspace=legacy_workspace)
        checked += _expect_error(
            legacy_catalog.list, ValueError,
            "技能目录不能是符号链接；请改为工作区内的普通目录", "旧祖先链接不列出")
        checked += _expect_value(_snapshot(legacy_file), legacy_before,
                                 "旧祖先链接外部文件不变")

        skills_workspace = base / "skills-link-workspace"
        (skills_workspace / ".boss-harness").mkdir(parents=True)
        (skills_workspace / ".boss-harness" / "skills").symlink_to(
            ancestor_target / "skills", target_is_directory=True)
        skills_catalog = SkillCatalog(
            skills_workspace / ".boss-harness" / "skills",
            workspace=skills_workspace)
        checked += _expect_error(
            skills_catalog.list, ValueError,
            "技能目录不能是符号链接；请改为工作区内的普通目录", "skills 链接不列出")
        checked += _expect_value(_snapshot(ancestor_file), ancestor_before,
                                 "skills 链接外部文件不变")
        checked += _toctou_checks(base)
    return checked


def check_skill_write() -> int:
    source = _read(RESOURCES)
    tree = ast.parse(source)
    fs_source = _read(WORKSPACE_FS)
    fs_tree = ast.parse(fs_source)
    create = _method(tree, source, "create")
    replace = _method(tree, source, "replace")
    delete = _method(tree, source, "delete")
    existing = _method(tree, source, "_existing_id")
    atomic = _function(fs_tree, fs_source, "write_atomic_file")
    verify = _function(fs_tree, fs_source, "verify_directory_entry")
    checked = _ordered(CREATE_ORDER, create, RESOURCES)
    checked += _ordered(REPLACE_ORDER, replace, RESOURCES)
    checked += _ordered(DELETE_ORDER, delete, RESOURCES)
    checked += _ordered(ATOMIC_ORDER, atomic, WORKSPACE_FS)
    checked += _ordered(VERIFY_ORDER, verify, WORKSPACE_FS)
    checked += _ordered(EXISTING_ID_ORDER, existing, RESOURCES)
    checked += _ordered(CHAIN_FRAGMENTS, fs_source, WORKSPACE_FS)
    # 新建：id 规则、独占创建、失败回退与目录 fsync 顺序。
    if create.count("chain.verify()") != 4:
        raise ValueError(f"{RESOURCES} 的技能新建必须核验完整目录链并保持顺序")
    checked += 1
    if create.count("verify_directory_entry(") != 2:
        raise ValueError(f"{RESOURCES} 的技能新建必须核验技能目录仍位于原路径")
    checked += 1
    if create.count("self.SKILL_ID.match(skill_id)") != 1:
        raise ValueError(f"{RESOURCES} 的技能新建必须匹配固定 id 规则")
    checked += 1
    if create.count("os.mkdir(skill_id, 0o755, dir_fd=root_fd)") != 1:
        raise ValueError(f"{RESOURCES} 的技能目录必须在已打开技能根上独占创建")
    checked += 1
    if create.count('raise ValueError("同名技能已存在，不会覆盖") from None') != 1:
        raise ValueError(f"{RESOURCES} 的重复技能必须拒绝覆盖")
    checked += 1
    if create.count("os.rmdir(skill_id, dir_fd=root_fd)") != 1:
        raise ValueError(f"{RESOURCES} 的写入失败必须经目录描述符回退空目录")
    checked += 1
    if (create.count("os.fsync(root_fd)") != 1
            or create.count("os.fsync(chain.fd_at(index - 1))") != 1):
        raise ValueError(f"{RESOURCES} 的新建技能必须刷新技能根与新建祖先")
    checked += 1
    if create.count("hashlib.sha256(data).hexdigest()") != 1:
        raise ValueError(f"{RESOURCES} 的新建技能必须返回摘要")
    checked += 1
    if create.count('source="workspace", overrides=self._readonly_layers(skill_id)') != 1:
        raise ValueError(f"{RESOURCES} 的新建技能必须返回工作区来源与实际覆盖层")
    checked += 1
    if create.index("return self._descriptor(") < create.index("write_atomic_file("):
        raise ValueError(f"{RESOURCES} 的新建描述必须在原子写入成功后返回")
    checked += 1
    if create.count('raise OSError(exc.strerror or str(exc) or "技能创建失败") from None') != 1:
        raise ValueError(f"{RESOURCES} 的新建失败必须转 OSError")
    checked += 1
    # 原子写入：临时名、fsync、权限、替换、目录 fsync 与失败清理。
    if (create.count('directory_fd, "SKILL.md", data, 0o644, ".SKILL-",') != 1
            or create.count("verify=verify_target)") != 1):
        raise ValueError(f"{RESOURCES} 的新建必须经目录描述符原子写入")
    checked += 1
    if atomic.count("verify_chain()") != 5:
        raise ValueError(f"{WORKSPACE_FS} 的原子写入必须在关键步骤前复核目录链")
    checked += 1
    if atomic.count('candidate = f"{prefix}{uuid.uuid4().hex}.tmp"') != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能临时文件必须使用固定前缀与独占名称")
    checked += 1
    if atomic.count("os.fsync(handle.fileno())") != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能候选文件必须 fsync")
    checked += 1
    if atomic.count("os.fchmod(handle.fileno(), mode)") != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能文件必须在描述符上设置权限")
    checked += 1
    if atomic.count("os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)") != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能必须经目录描述符原子替换")
    checked += 1
    if atomic.count("os.fsync(parent_fd)") != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能发布必须刷新目录")
    checked += 1
    if atomic.count("os.unlink(temporary, dir_fd=parent_fd)") != 1:
        raise ValueError(f"{WORKSPACE_FS} 的技能失败必须清理临时文件")
    checked += 1
    if "finally:" not in atomic:
        raise ValueError(f"{WORKSPACE_FS} 的技能临时文件必须在 finally 中清理")
    checked += 1
    if "except OSError:\n                pass" not in atomic:
        raise ValueError(f"{WORKSPACE_FS} 的技能清理失败不得影响原异常")
    checked += 1
    # 替换：摘要格式、目录检查、当前摘要一致后才原子写入。
    if replace.count("self._existing_id(skill_id)") != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须校验目录名")
    checked += 1
    if replace.count('re.fullmatch(r"[a-f0-9]{64}", expected_digest)') != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须校验摘要格式")
    checked += 1
    if replace.count("open_workspace_chain(self.workspace, (*self._root_parts, skill_id))") != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须从 workspace 根逐级打开技能目录")
    checked += 1
    if (replace.count("chain.verify()") != 2
            or replace.count("verify=chain.verify)") != 1):
        raise ValueError(f"{RESOURCES} 的技能替换必须在读写与发布前核验完整目录链")
    checked += 1
    if replace.count('if loaded[2] != expected_digest:') != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须核对当前摘要")
    checked += 1
    if replace.count('chain.fd, "SKILL.md", data, 0o644, ".SKILL-",') != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须经目录描述符原子写入")
    checked += 1
    if replace.count('source="workspace", overrides=self._readonly_layers(skill_id)') != 1:
        raise ValueError(f"{RESOURCES} 的技能替换必须返回工作区来源与实际覆盖层")
    checked += 1
    if replace.index("return self._descriptor(") < replace.index("write_atomic_file("):
        raise ValueError(f"{RESOURCES} 的技能描述必须在原子替换成功后返回")
    checked += 1
    if replace.count('raise OSError(exc.strerror or str(exc) or "技能写入失败") from None') != 1:
        raise ValueError(f"{RESOURCES} 的技能替换失败必须转 OSError")
    checked += 1
    # 删除：当前摘要、目录内容与先 unlink 后 rmdir。
    if delete.count("self._existing_id(skill_id)") != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须校验目录名")
    checked += 1
    if delete.count('re.fullmatch(r"[a-f0-9]{64}", expected_digest)') != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须校验摘要格式")
    checked += 1
    if delete.count("open_workspace_chain(self.workspace, (*self._root_parts, skill_id))") != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须从 workspace 根逐级打开技能目录")
    checked += 1
    if delete.count("chain.verify()") != 3:
        raise ValueError(f"{RESOURCES} 的技能删除必须在读取、unlink 与 rmdir 前核验完整目录链")
    checked += 1
    if delete.count('if loaded[2] != expected_digest:') != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须核对当前摘要")
    checked += 1
    if delete.count("with os.scandir(chain.fd) as scan:") != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须枚举已打开的技能目录")
    checked += 1
    if delete.count('if entries != ["SKILL.md"]:') != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须要求目录只有 SKILL.md")
    checked += 1
    unlink = delete.index('os.unlink("SKILL.md", dir_fd=chain.fd)')
    rmdir = delete.index("os.rmdir(skill_id, dir_fd=chain.parent_fd)")
    if unlink > rmdir:
        raise ValueError(f"{RESOURCES} 的技能删除必须先 unlink 再 rmdir")
    checked += 1
    if delete.count("os.fsync(chain.parent_fd)") != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须刷新父目录")
    checked += 1
    if delete.count('return {"id": skill_id, "digest": expected_digest}') != 1:
        raise ValueError(f"{RESOURCES} 的技能删除必须回执摘要")
    checked += 1
    # 目录名：单层、无控制字符、长度受限于既有 id 上限。
    if existing.count('skill_id in {".", ".."}') != 1:
        raise ValueError(f"{RESOURCES} 的技能目录名不得是点目录")
    checked += 1
    if existing.count('"/" in skill_id') != 1:
        raise ValueError(f"{RESOURCES} 的技能目录名不得包含路径分隔符")
    checked += 1
    if existing.count("ord(ch) < 32 or ord(ch) == 127") != 1:
        raise ValueError(f"{RESOURCES} 的技能目录名不得包含控制字符")
    checked += 1
    if existing.count("len(skill_id) > cls.MAX_EXISTING_SKILL_ID") != 1:
        raise ValueError(f"{RESOURCES} 的技能目录名必须限制长度")
    checked += 1
    # 旧路径写入辅助必须彻底退场，SkillCatalog 不得回到按路径拼接或替换。
    start = source.find("class SkillCatalog:")
    end = source.find("\nclass ", start + 1)
    catalog = source[start:] if end < 0 else source[start:end]
    for legacy in ("_write_atomic", "_ensure_directory", "_require_directory",
                   "tempfile", "os.replace(", "self.create_root", "os.mkdir(target"):
        if legacy in catalog:
            raise ValueError(f"{RESOURCES} 的 SkillCatalog 不得保留旧路径写入：{legacy}")
    checked += 1
    return checked + _behavior_checks()


def main() -> int:
    try:
        checked = check_skill_write()
    except (ValueError, SyntaxError) as error:
        print(f"技能写入核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能写入一致：{checked} 项独占、原子、摘要与来源校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
