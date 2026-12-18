#!/usr/bin/env python3
"""核对技能创建、替换与删除的独占、原子、摘要与崩溃恢复口径。

`SkillCatalog` 从 workspace 根逐级打开目录描述符，`create` 先在技能根同级的
私有暂存区写满 `SKILL.md` 并 fsync，再以 `workspace_fs.rename_noreplace`
（macOS `renameatx_np(RENAME_EXCL)` / Linux `renameat2(RENAME_NOREPLACE)`）
不覆盖地原子发布；失败或中断不会在目标位置留下阻塞同 id 的空目录，只回收
满足属主、权限、名称、文件集合与非活跃锁条件的暂存目录。`replace` / `delete`
只操作已核验的普通目录描述符，摘要一致后才写入或先 unlink 后 rmdir；祖先、
技能目录或 `SKILL.md` 为符号链接时均拒绝且不触达外部目标。这里固定静态边界，
并用真实临时目录、子进程中断与并发创建做行为回归。
"""

from __future__ import annotations

import ast
import errno
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    import fcntl
except ImportError:  # pragma: no cover - workspace_fs 在不支持 dir_fd 的平台失败关闭
    fcntl = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness import resources as resources_module  # noqa: E402
from boss_harness import workspace_fs  # noqa: E402
from boss_harness.resources import SkillCatalog  # noqa: E402
from boss_harness.workspace_fs import WorkspacePathError  # noqa: E402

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
    "staging_root_fd = -1",
    "staging_fd = -1",
    "published = False",
    "chain.verify()",
    "root_fd = chain.fd",
    "if lstat_entry(root_fd, skill_id, len(self._root_parts) + 1) is not None:",
    'raise ValueError("同名技能已存在，不会覆盖") from None',
    "staging_root_fd, staging_root_created = self._open_staging_root(chain)",
    "self._cleanup_staging(staging_root_fd)",
    "staging_name, staging_fd = self._new_staging_directory(staging_root_fd)",
    "def verify_staging() -> None:",
    "chain.verify()",
    "self._verify_staging_root(chain, staging_root_fd)",
    "verify_directory_entry(",
    "staging_root_fd, staging_name, staging_fd,",
    "len(self._root_parts) + 1)",
    "verify_staging()",
    "write_atomic_file(",
    'staging_fd, "SKILL.md", data, 0o644, ".SKILL-",',
    "verify=verify_staging)",
    "os.fsync(staging_fd)",
    "rename_noreplace(",
    "staging_root_fd, staging_name, root_fd, skill_id)",
    "published = True",
    "verify_directory_entry(",
    "root_fd, skill_id, staging_fd,",
    "len(self._root_parts) + 1)",
    "os.fsync(root_fd)",
    "os.fsync(staging_root_fd)",
    "chain.verify()",
    "for index, created in enumerate(chain.created, start=1):",
    "if created:",
    "os.fsync(chain.fd_at(index - 1))",
    "if staging_root_created:",
    "os.fsync(chain.parent_fd)",
    "finally:",
    "if staging_name is not None and not published:",
    "self._discard_staging(",
    "chain, staging_root_fd, staging_name, staging_fd)",
    "if staging_fd >= 0:",
    "os.close(staging_fd)",
    "if staging_root_fd >= 0:",
    "os.close(staging_root_fd)",
    "except WorkspacePathError as error:",
    'if error.reason == "unsupported":',
    "raise OSError(WORKSPACE_FS_UNSUPPORTED) from None",
    'if error.reason == "symlink":',
    'raise OSError("技能目录不能是符号链接；请改为工作区内的普通目录") from None',
    "except OSError as exc:",
    'raise OSError(exc.strerror or str(exc) or "技能创建失败") from None',
    "fields = self._fields(content)",
    "return self._descriptor(",
    "skill_id, fields, hashlib.sha256(data).hexdigest(), len(data),",
    'source="workspace", overrides=self._readonly_layers(skill_id))',
)
STAGING_ORDER = (
    ("_verify_staging_root", (
        "if not self._staging_root_safe(os.fstat(staging_root_fd)):",
        'raise OSError(errno.EPERM, "技能暂存目录不安全")',
        "verify_directory_entry(",
        "chain.parent_fd, self.STAGING_ROOT_NAME, staging_root_fd,",
    )),
    ("_open_staging_root", (
        "chain.parent_fd, self.STAGING_ROOT_NAME, create=True, mode=0o700,",
        "self._verify_staging_root(chain, staging_root_fd)",
    )),
    ("_staging_children", (
        "with os.scandir(directory_fd) as children:",
        'child.name != "SKILL.md"',
        "self.SKILL_TEMP.fullmatch(child.name) is None",
        "os.stat(",
        "follow_symlinks=False)",
        "self._staging_file_safe(observed)",
    )),
    ("_new_staging_directory", (
        "locked_root = self._lock_directory(staging_root_fd)",
        "open_child_directory(",
        "mode=0o755,",
        "fcntl.flock(child_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)",
        "verify_directory_entry(",
    )),
    ("_cleanup_staging_entry", (
        "entry = os.stat(name, dir_fd=staging_root_fd, follow_symlinks=False)",
        "self._staging_directory_safe(entry)",
        "open_child_directory(",
        "self._lock_directory(child_fd, blocking=False)",
        "names = self._staging_children(child_fd)",
        "os.unlink(child, dir_fd=child_fd)",
        "os.rmdir(name, dir_fd=staging_root_fd)",
    )),
    ("_cleanup_staging", (
        "self._lock_directory(staging_root_fd, blocking=False)",
        "with os.scandir(staging_root_fd) as entries:",
        "self.STAGING_NAME.fullmatch(entry.name)",
        "self._cleanup_staging_entry(staging_root_fd, entry.name)",
        "os.fsync(staging_root_fd)",
    )),
    ("_discard_staging", (
        "chain.verify()",
        "self._verify_staging_root(chain, staging_root_fd)",
        "verify_directory_entry(",
        "self._staging_children(staging_fd)",
        "os.unlink(child, dir_fd=staging_fd)",
        "os.rmdir(staging_name, dir_fd=staging_root_fd)",
    )),
)
RENAME_ORDER = (
    "def rename_noreplace(source_parent_fd: int, source_name: str,",
    'if sys.platform == "darwin":',
    "flag = 0x00000004  # RENAME_EXCL",
    'symbol = "renameatx_np"',
    'elif sys.platform.startswith("linux"):',
    "flag = 0x00000001  # RENAME_NOREPLACE",
    'symbol = "renameat2"',
    "ctypes.CDLL(None, use_errno=True)",
    "ctypes.set_errno(0)",
    "os.fsencode(source_name)",
    "os.fsencode(target_name)",
    "if code in unsupported:",
    'raise WorkspacePathError("unsupported")',
    "raise OSError(code, os.strerror(code))",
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


def _staging_root(root: Path) -> Path:
    return root.parent / SkillCatalog.STAGING_ROOT_NAME


def _masked_mode(mode: int) -> int:
    current = os.umask(0)
    os.umask(current)
    return mode & ~current


def _staging_entries(root: Path) -> list[Path]:
    staging = _staging_root(root)
    if not staging.is_dir() or staging.is_symlink():
        return []
    return sorted(staging.iterdir())


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    pythonpath = str(ROOT / "harness/src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = pythonpath if not existing else pythonpath + os.pathsep + existing
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _spawn_child(code: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", code],
        env=_child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _run_child(code: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        env=_child_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _expect_child(proc: subprocess.CompletedProcess[str], returncode: int,
                  label: str) -> int:
    if proc.returncode != returncode:
        raise ValueError(
            f"技能写入子进程异常 {label}：期望退出码 {returncode}，"
            f"实际 {proc.returncode}，stderr={proc.stderr.strip()!r}")
    return 1


def _no_overwrite_checks(base: Path) -> int:
    checked = 0
    workspace = base / "overwrite-workspace"
    workspace.mkdir()
    root = workspace / ".boss-harness" / "skills"
    catalog = SkillCatalog(root, workspace=workspace)

    empty = root / "empty-target"
    empty.mkdir(parents=True)
    empty_inode = os.lstat(empty).st_ino
    problems = {item["id"]: item["reason"] for item in catalog.scan()["problems"]}
    checked += _expect_value(
        problems.get("empty-target"), "缺少 SKILL.md 文件", "空目录半成品扫描")
    checked += _expect_error(
        lambda: catalog.read("empty-target"), ValueError, "技能不存在或不可读取",
        "空目录半成品不可读")
    checked += _expect_error(
        lambda: catalog.create("empty-target", SKILL_TEXT), ValueError,
        "同名技能已存在，不会覆盖", "空目录半成品不覆盖")
    checked += _expect_value(
        (os.lstat(empty).st_ino, list(empty.iterdir())), (empty_inode, []),
        "空目录半成品原样保留")
    checked += _expect_error(
        lambda: catalog.replace("empty-target", UPDATED_SKILL_TEXT, "0" * 64),
        ValueError, "技能文件不可读取或超过大小限制", "空目录半成品不替换")
    checked += _expect_error(
        lambda: catalog.delete("empty-target", "0" * 64), ValueError,
        "技能文件不可读取或超过大小限制", "空目录半成品不删除")
    empty.rmdir()
    created = catalog.create("empty-target", SKILL_TEXT)
    checked += _expect_value(
        catalog.read("empty-target")["content"], SKILL_TEXT, "手工清理后恢复创建")
    catalog.delete("empty-target", created["digest"])

    file_target = root / "file-target"
    file_target.write_text("用户文件", encoding="utf-8")
    file_before = _snapshot(file_target)
    checked += _expect_error(
        lambda: catalog.create("file-target", SKILL_TEXT), ValueError,
        "同名技能已存在，不会覆盖", "普通文件不覆盖")
    checked += _expect_value(
        _snapshot(file_target), file_before, "普通文件原样保留")
    checked += _expect_error(
        lambda: catalog.replace("file-target", UPDATED_SKILL_TEXT, "0" * 64),
        ValueError, "技能目录必须是普通目录", "普通文件不替换")
    checked += _expect_error(
        lambda: catalog.delete("file-target", "0" * 64), ValueError,
        "技能目录必须是普通目录", "普通文件不删除")

    half = root / "half-target"
    half.mkdir()
    half_temp = half / f".SKILL-{'a' * 32}.tmp"
    half_temp.write_text("半成品", encoding="utf-8")
    half_before = _snapshot(half_temp)
    checked += _expect_error(
        lambda: catalog.create("half-target", SKILL_TEXT), ValueError,
        "同名技能已存在，不会覆盖", "历史半成品不覆盖")
    checked += _expect_value(
        (_snapshot(half_temp), sorted(path.name for path in half.iterdir())),
        (half_before, [half_temp.name]), "历史半成品原样保留")

    race_write_target = root / "race-write"
    race_write: list[int] = []
    real_write = resources_module.write_atomic_file

    def inject_write(*args, **kwargs):
        if not race_write:
            race_write_target.mkdir()
            race_write.append(os.lstat(race_write_target).st_ino)
        return real_write(*args, **kwargs)

    with patch.object(
            resources_module, "write_atomic_file", side_effect=inject_write):
        checked += _expect_error(
            lambda: catalog.create("race-write", SKILL_TEXT), ValueError,
            "同名技能已存在，不会覆盖", "暂存写入期间出现同名目标")
    checked += _expect_value(
        (os.lstat(race_write_target).st_ino, list(race_write_target.iterdir()),
         _staging_entries(root)),
        (race_write[0], [], []), "写入竞态目标与暂存保持不变")

    race_rename_target = root / "race-rename"
    race_rename: list[int] = []
    real_rename = resources_module.rename_noreplace

    def inject_rename(source_parent_fd: int, source_name: str,
                      target_parent_fd: int, target_name: str) -> None:
        if not race_rename:
            race_rename_target.mkdir()
            race_rename.append(os.lstat(race_rename_target).st_ino)
        real_rename(source_parent_fd, source_name, target_parent_fd, target_name)

    with patch.object(
            resources_module, "rename_noreplace", side_effect=inject_rename):
        checked += _expect_error(
            lambda: catalog.create("race-rename", SKILL_TEXT), ValueError,
            "同名技能已存在，不会覆盖", "原子发布边界出现同名目标")
    checked += _expect_value(
        (os.lstat(race_rename_target).st_ino,
         list(race_rename_target.iterdir()), _staging_entries(root)),
        (race_rename[0], [], []), "发布竞态目标与暂存保持不变")

    primitive = base / "rename-primitive"
    source_parent = primitive / "source"
    target_parent = primitive / "target"
    source_parent.mkdir(parents=True)
    target_parent.mkdir()
    (source_parent / "move").mkdir()
    (target_parent / "existing").mkdir()
    (target_parent / "existing" / "keep").write_text("keep", encoding="utf-8")
    source_fd = os.open(source_parent, os.O_RDONLY | os.O_DIRECTORY)
    target_fd = os.open(target_parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        error_number: int | None = None
        try:
            workspace_fs.rename_noreplace(source_fd, "move", target_fd, "existing")
        except OSError as error:
            error_number = error.errno
        checked += _expect_value(
            (error_number, (target_parent / "existing" / "keep").read_text(encoding="utf-8"),
             (source_parent / "move").exists()),
            (errno.EEXIST, "keep", True), "不覆盖原语拒绝已有目标")
        workspace_fs.rename_noreplace(source_fd, "move", target_fd, "published")
        checked += _expect_value(
            ((source_parent / "move").exists(), (target_parent / "published").is_dir()),
            (False, True), "不覆盖原语发布空目标")
    finally:
        os.close(source_fd)
        os.close(target_fd)
    return checked


def _staging_checks(base: Path) -> int:
    checked = 0
    workspace = base / "staging-workspace"
    workspace.mkdir()
    root = workspace / ".boss-harness" / "skills"
    catalog = SkillCatalog(root, workspace=workspace)
    real_write = resources_module.write_atomic_file
    observed: list[tuple[bool, list[str]]] = []

    def observe_write(*args, **kwargs):
        staging = _staging_root(root)
        observed.append((
            (root / "isolated").exists(),
            sorted(entry.name for entry in staging.iterdir())
            if staging.is_dir() else [],
        ))
        return real_write(*args, **kwargs)

    with patch.object(
            resources_module, "write_atomic_file", side_effect=observe_write):
        created = catalog.create("isolated", SKILL_TEXT)
    checked += _expect_value(
        (len(observed), observed[0][0],
         len(observed[0][1]) == 1
         and SkillCatalog.STAGING_NAME.fullmatch(observed[0][1][0]) is not None),
        (1, False, True), "写入期间目标不存在且仅使用隔离暂存")
    target = root / "isolated" / "SKILL.md"
    checked += _expect_value(
        (target.read_text(encoding="utf-8"), _staging_entries(root),
         stat.S_IMODE(os.lstat(root / "isolated").st_mode),
         stat.S_IMODE(os.lstat(_staging_root(root)).st_mode)),
        (SKILL_TEXT, [], _masked_mode(0o755), _masked_mode(0o700)),
        "发布后清理暂存并保持目录权限")
    checked += _expect_error(
        lambda: catalog.create("isolated", UPDATED_SKILL_TEXT), ValueError,
        "同名技能已存在，不会覆盖", "发布后重复创建拒绝")
    catalog.delete("isolated", created["digest"])

    with patch.object(
            resources_module, "rename_noreplace",
            side_effect=WorkspacePathError("unsupported")):
        checked += _expect_error(
            lambda: catalog.create("unsupported", SKILL_TEXT), OSError,
            resources_module.WORKSPACE_FS_UNSUPPORTED, "不覆盖发布不支持时失败关闭")
    checked += _expect_value(
        ((root / "unsupported").exists(), _staging_entries(root)),
        (False, []), "发布不支持时清理隔离暂存")

    unsafe_workspace = base / "unsafe-staging-workspace"
    unsafe_root = unsafe_workspace / ".boss-harness" / "skills"
    unsafe_root.mkdir(parents=True)
    unsafe_staging = unsafe_root.parent / SkillCatalog.STAGING_ROOT_NAME
    unsafe_staging.mkdir(mode=0o700)
    os.chmod(unsafe_staging, 0o755)
    unsafe_catalog = SkillCatalog(unsafe_root, workspace=unsafe_workspace)
    checked += _expect_error(
        lambda: unsafe_catalog.create("blocked", SKILL_TEXT), OSError,
        "技能暂存目录不安全", "不安全暂存根拒绝")
    checked += _expect_value(
        ((unsafe_root / "blocked").exists(), list(unsafe_staging.iterdir())),
        (False, []), "不安全暂存根不写入")

    file_workspace = base / "staging-file-workspace"
    file_root = file_workspace / ".boss-harness" / "skills"
    file_root.mkdir(parents=True)
    (file_root.parent / SkillCatalog.STAGING_ROOT_NAME).write_text(
        "占位", encoding="utf-8")
    file_catalog = SkillCatalog(file_root, workspace=file_workspace)
    checked += _expect_error(
        lambda: file_catalog.create("blocked", SKILL_TEXT), OSError,
        "技能目录必须是普通目录", "暂存根普通文件拒绝")
    checked += _expect_value(
        (file_root / "blocked").exists(), False, "暂存根文件占位不创建目标")

    symlink_workspace = base / "staging-link-workspace"
    symlink_root = symlink_workspace / ".boss-harness" / "skills"
    symlink_root.mkdir(parents=True)
    outside = base / "staging-outside"
    outside.mkdir()
    (symlink_root.parent / SkillCatalog.STAGING_ROOT_NAME).symlink_to(
        outside, target_is_directory=True)
    symlink_catalog = SkillCatalog(symlink_root, workspace=symlink_workspace)
    checked += _expect_error(
        lambda: symlink_catalog.create("blocked", SKILL_TEXT), OSError,
        "技能目录不能是符号链接；请改为工作区内的普通目录",
        "暂存根符号链接拒绝")
    checked += _expect_value(
        ((symlink_root / "blocked").exists(), list(outside.iterdir())),
        (False, []), "暂存根链接目标保持不变")

    swap_workspace = base / "staging-swap-workspace"
    swap_root = swap_workspace / ".boss-harness" / "skills"
    swap_root.mkdir(parents=True)
    swap_outside = base / "staging-swap-outside"
    swap_outside.mkdir()
    (swap_outside / "SKILL.md").write_text("外部", encoding="utf-8")
    swap_catalog = SkillCatalog(swap_root, workspace=swap_workspace)
    real_rename = resources_module.rename_noreplace
    swapped: list[str] = []

    def swap_staging(source_parent_fd: int, source_name: str,
                     target_parent_fd: int, target_name: str) -> None:
        moved_name = "moved-" + source_name
        os.rename(
            source_name, moved_name,
            src_dir_fd=source_parent_fd, dst_dir_fd=source_parent_fd)
        os.symlink(
            swap_outside, source_name, target_is_directory=True,
            dir_fd=source_parent_fd)
        swapped.append(moved_name)
        real_rename(source_parent_fd, source_name, target_parent_fd, target_name)

    with patch.object(
            resources_module, "rename_noreplace", side_effect=swap_staging):
        checked += _expect_error(
            lambda: swap_catalog.create("swapped", SKILL_TEXT), OSError,
            "技能目录不能是符号链接；请改为工作区内的普通目录",
            "发布前暂存目录被换为符号链接")
    checked += _expect_value(
        ((swap_root / "swapped").is_symlink(),
         (swap_outside / "SKILL.md").read_text(encoding="utf-8"), len(swapped)),
        (True, "外部", 1), "暂存换名被发布后复核拒绝且外部目标不变")
    return checked


def _cleanup_checks(base: Path) -> int:
    checked = 0
    workspace = base / "cleanup-workspace"
    workspace.mkdir()
    root = workspace / ".boss-harness" / "skills"
    root.mkdir(parents=True)
    staging = _staging_root(root)
    staging.mkdir(mode=0o700)
    os.chmod(staging, 0o700)
    catalog = SkillCatalog(root, workspace=workspace)

    abandoned = staging / ("a" * 32)
    abandoned.mkdir(mode=0o700)
    (abandoned / "SKILL.md").write_text(SKILL_TEXT, encoding="utf-8")
    os.chmod(abandoned / "SKILL.md", 0o644)
    temp_only = staging / ("b" * 32)
    temp_only.mkdir(mode=0o700)
    (temp_only / f".SKILL-{'c' * 32}.tmp").write_text("部分写入", encoding="utf-8")
    empty = staging / ("d" * 32)
    empty.mkdir(mode=0o700)

    unknown = staging / ("e" * 32)
    unknown.mkdir(mode=0o700)
    (unknown / "notes.txt").write_text("保留", encoding="utf-8")
    manual = staging / "manual"
    manual.mkdir(mode=0o700)
    (manual / "SKILL.md").write_text("保留", encoding="utf-8")
    shared = staging / ("f" * 32)
    shared.mkdir(mode=0o700)
    (shared / "SKILL.md").write_text("保留", encoding="utf-8")
    os.chmod(shared, 0o720)
    outside = base / "cleanup-outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("外部", encoding="utf-8")
    (staging / ("1" * 32)).symlink_to(outside, target_is_directory=True)
    hardlink_source = base / "cleanup-hardlink-source"
    hardlink_source.write_text("外部链接", encoding="utf-8")
    hardlinked = staging / ("2" * 32)
    hardlinked.mkdir(mode=0o700)
    os.link(hardlink_source, hardlinked / "SKILL.md")

    catalog.create("cleanup-run", SKILL_TEXT)
    checked += _expect_value(
        (abandoned.exists(), temp_only.exists(), empty.exists()),
        (False, False, False), "回收无锁且可确认属于写入的暂存目录")
    checked += _expect_value(
        (unknown.exists(), (unknown / "notes.txt").read_text(encoding="utf-8"),
         manual.exists(), shared.exists(), (staging / ("1" * 32)).is_symlink(),
         hardlinked.exists(), (outside / "SKILL.md").read_text(encoding="utf-8")),
        (True, "保留", True, True, True, True, "外部"),
        "未知内容、异常名称、权限、链接与硬链接暂存保持不动")
    catalog.delete("cleanup-run", catalog.read("cleanup-run")["digest"])

    if fcntl is not None:
        locked = staging / ("3" * 32)
        locked.mkdir(mode=0o700)
        (locked / "SKILL.md").write_text(SKILL_TEXT, encoding="utf-8")
        os.chmod(locked / "SKILL.md", 0o644)
        fd = os.open(locked, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            catalog.create("while-locked", SKILL_TEXT)
            checked += _expect_value(
                locked.exists(), True, "活跃写入锁阻止回收")
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        catalog.create("after-unlock", SKILL_TEXT)
        checked += _expect_value(
            locked.exists(), False, "释放锁后的暂存可回收")
    return checked


def _crash_checks(base: Path) -> int:
    checked = 0
    before_workspace = base / "crash-before-workspace"
    before_workspace.mkdir()
    before_root = before_workspace / ".boss-harness" / "skills"
    code_before = (
        "import os\n"
        "from pathlib import Path\n"
        "from boss_harness import resources\n"
        "def die(*args, **kwargs):\n"
        "    os._exit(91)\n"
        "resources.rename_noreplace = die\n"
        f"resources.SkillCatalog(Path({str(before_root)!r}), "
        f"workspace=Path({str(before_workspace)!r})).create('crash-before', {SKILL_TEXT!r})\n"
    )
    checked += _expect_child(
        _run_child(code_before), 91, "发布前中断")
    leftover = _staging_entries(before_root)
    checked += _expect_value(
        ((before_root / "crash-before").exists(), len(leftover),
         leftover[0].name if leftover else None,
         sorted(path.name for path in leftover[0].iterdir()) if leftover else []),
        (False, 1,
         leftover[0].name if leftover else None,
         ["SKILL.md"] if leftover else []),
        "发布前中断不留下目标目录")
    if leftover:
        checked += _expect_value(
            SkillCatalog.STAGING_NAME.fullmatch(leftover[0].name) is not None,
            True, "中断暂存使用随机完整目录名")
    before_catalog = SkillCatalog(before_root, workspace=before_workspace)
    recovered = before_catalog.create("crash-before", SKILL_TEXT)
    checked += _expect_value(
        (before_catalog.read("crash-before")["content"], _staging_entries(before_root)),
        (SKILL_TEXT, []), "中断后清理暂存并正常读取")
    replaced = before_catalog.replace(
        "crash-before", UPDATED_SKILL_TEXT, recovered["digest"])
    checked += _expect_value(
        before_catalog.read("crash-before")["content"], UPDATED_SKILL_TEXT,
        "恢复后替换")
    before_catalog.delete("crash-before", replaced["digest"])
    checked += _expect_value(
        (before_root / "crash-before").exists(), False, "恢复后删除")

    write_workspace = base / "crash-write-workspace"
    write_workspace.mkdir()
    write_root = write_workspace / ".boss-harness" / "skills"
    code_write = (
        "import os\n"
        "from pathlib import Path\n"
        "from boss_harness import resources\n"
        "def die(*args, **kwargs):\n"
        "    os._exit(92)\n"
        "resources.write_atomic_file = die\n"
        f"resources.SkillCatalog(Path({str(write_root)!r}), "
        f"workspace=Path({str(write_workspace)!r})).create('crash-write', {SKILL_TEXT!r})\n"
    )
    checked += _expect_child(
        _run_child(code_write), 92, "暂存写入前中断")
    empty_leftovers = _staging_entries(write_root)
    checked += _expect_value(
        ((write_root / "crash-write").exists(), len(empty_leftovers),
         list(empty_leftovers[0].iterdir()) if empty_leftovers else []),
        (False, 1, []), "写入前中断留下空暂存而非目标目录")
    write_catalog = SkillCatalog(write_root, workspace=write_workspace)
    write_catalog.create("crash-write", SKILL_TEXT)
    checked += _expect_value(
        (write_catalog.read("crash-write")["content"], _staging_entries(write_root)),
        (SKILL_TEXT, []), "空暂存可回收且创建恢复")

    after_workspace = base / "crash-after-workspace"
    after_workspace.mkdir()
    after_root = after_workspace / ".boss-harness" / "skills"
    code_after = (
        "import os\n"
        "from pathlib import Path\n"
        "from boss_harness import resources\n"
        "real_rename = resources.rename_noreplace\n"
        "def die_after(*args, **kwargs):\n"
        "    real_rename(*args, **kwargs)\n"
        "    os._exit(93)\n"
        "resources.rename_noreplace = die_after\n"
        f"resources.SkillCatalog(Path({str(after_root)!r}), "
        f"workspace=Path({str(after_workspace)!r})).create('crash-after', {SKILL_TEXT!r})\n"
    )
    checked += _expect_child(
        _run_child(code_after), 93, "原子发布后立即中断")
    target = after_root / "crash-after" / "SKILL.md"
    checked += _expect_value(
        (target.read_text(encoding="utf-8"), _staging_entries(after_root),
         SkillCatalog(after_root, workspace=after_workspace).read("crash-after")["content"]),
        (SKILL_TEXT, [], SKILL_TEXT), "发布后中断目标仍是完整技能")
    return checked


def _concurrency_checks(base: Path) -> int:
    checked = 0
    shared_workspace = base / "concurrent-same-workspace"
    shared_workspace.mkdir()
    shared_root = shared_workspace / ".boss-harness" / "skills"
    shared_code = (
        "import time\n"
        "from pathlib import Path\n"
        "from boss_harness import resources\n"
        "real_write = resources.write_atomic_file\n"
        "def slow_write(*args, **kwargs):\n"
        "    result = real_write(*args, **kwargs)\n"
        "    time.sleep(0.1)\n"
        "    return result\n"
        "resources.write_atomic_file = slow_write\n"
        "try:\n"
        f"    resources.SkillCatalog(Path({str(shared_root)!r}), "
        f"workspace=Path({str(shared_workspace)!r})).create('shared', {SKILL_TEXT!r})\n"
        "except ValueError as exc:\n"
        "    if str(exc) == '同名技能已存在，不会覆盖':\n"
        "        raise SystemExit(3)\n"
        "    raise\n"
    )
    shared_procs = [_spawn_child(shared_code) for _ in range(6)]
    shared_codes: list[int] = []
    try:
        for proc in shared_procs:
            proc.communicate(timeout=30)
            shared_codes.append(proc.returncode)
    finally:
        for proc in shared_procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    checked += _expect_value(
        (shared_codes.count(0), shared_codes.count(3), len(shared_codes)),
        (1, 5, 6), "六路同名并发创建仅一个成功")
    checked += _expect_value(
        ((shared_root / "shared" / "SKILL.md").read_text(encoding="utf-8"),
         _staging_entries(shared_root)),
        (SKILL_TEXT, []), "同名并发后目标完整且无暂存残留")

    distinct_workspace = base / "concurrent-distinct-workspace"
    distinct_workspace.mkdir()
    distinct_root = distinct_workspace / ".boss-harness" / "skills"
    distinct_procs: list[subprocess.Popen[str]] = []
    for index in range(4):
        distinct_id = f"slot-{index}"
        code = (
            "import time\n"
            "from pathlib import Path\n"
            "from boss_harness import resources\n"
            "real_write = resources.write_atomic_file\n"
            "def slow_write(*args, **kwargs):\n"
            "    result = real_write(*args, **kwargs)\n"
            "    time.sleep(0.1)\n"
            "    return result\n"
            "resources.write_atomic_file = slow_write\n"
            f"resources.SkillCatalog(Path({str(distinct_root)!r}), "
            f"workspace=Path({str(distinct_workspace)!r})).create({distinct_id!r}, {SKILL_TEXT!r})\n"
        )
        distinct_procs.append(_spawn_child(code))
    distinct_codes: list[int] = []
    try:
        for proc in distinct_procs:
            proc.communicate(timeout=30)
            distinct_codes.append(proc.returncode)
    finally:
        for proc in distinct_procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    checked += _expect_value(
        distinct_codes, [0, 0, 0, 0], "四路异名并发创建全部成功")
    checked += _expect_value(
        (sorted(path.name for path in distinct_root.iterdir()),
         _staging_entries(distinct_root)),
        (["slot-0", "slot-1", "slot-2", "slot-3"], []),
        "异名并发后目标完整且无暂存残留")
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
        checked += _expect_value(
            (_staging_entries(root),
             stat.S_IMODE(os.lstat(root / "demo").st_mode)),
            ([], _masked_mode(0o755)), "发布后暂存清空与技能目录权限")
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
        checked += _expect_value(
            ((root / "rollback").exists(), _staging_entries(root)),
            (False, []), "写失败不留下目标或暂存目录")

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
        checked += _no_overwrite_checks(base)
        checked += _staging_checks(base)
        checked += _cleanup_checks(base)
        checked += _crash_checks(base)
        checked += _concurrency_checks(base)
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
    staging_file = _method(tree, source, "_staging_file_safe")
    staging_directory = _method(tree, source, "_staging_directory_safe")
    staging_root = _method(tree, source, "_staging_root_safe")
    open_child = _function(fs_tree, fs_source, "open_child_directory")
    atomic = _function(fs_tree, fs_source, "write_atomic_file")
    rename = _function(fs_tree, fs_source, "rename_noreplace")
    verify = _function(fs_tree, fs_source, "verify_directory_entry")
    checked = _ordered(CREATE_ORDER, create, RESOURCES)
    checked += _ordered(REPLACE_ORDER, replace, RESOURCES)
    checked += _ordered(DELETE_ORDER, delete, RESOURCES)
    checked += _ordered(ATOMIC_ORDER, atomic, WORKSPACE_FS)
    checked += _ordered(RENAME_ORDER, rename, WORKSPACE_FS)
    checked += _ordered(VERIFY_ORDER, verify, WORKSPACE_FS)
    checked += _ordered(EXISTING_ID_ORDER, existing, RESOURCES)
    checked += _ordered(CHAIN_FRAGMENTS, fs_source, WORKSPACE_FS)
    for name, fragments in STAGING_ORDER:
        checked += _ordered(fragments, _method(tree, source, name), RESOURCES)
    # 新建：隔离暂存、不覆盖原子发布、失败清理与目录 fsync 顺序。
    if create.count("chain.verify()") != 3:
        raise ValueError(f"{RESOURCES} 的技能新建必须核验完整目录链并保持顺序")
    checked += 1
    if (create.count("verify_directory_entry(") != 2
            or create.count("self._verify_staging_root(chain, staging_root_fd)") != 1):
        raise ValueError(f"{RESOURCES} 的技能新建必须核验暂存目录仍位于原路径")
    checked += 1
    if create.count("self.SKILL_ID.match(skill_id)") != 1:
        raise ValueError(f"{RESOURCES} 的技能新建必须匹配固定 id 规则")
    checked += 1
    if (create.count("os.mkdir") != 0 or create.count("os.rmdir") != 0
            or create.count("os.unlink") != 0):
        raise ValueError(f"{RESOURCES} 的技能新建不得先在目标位置创建或删除目录")
    checked += 1
    if create.count("root_fd, skill_id, len(self._root_parts) + 1") != 2:
        raise ValueError(f"{RESOURCES} 的技能新建必须在写入前后检查同名目标")
    checked += 1
    if create.count('raise ValueError("同名技能已存在，不会覆盖") from None') != 2:
        raise ValueError(f"{RESOURCES} 的重复与竞态目标必须拒绝覆盖")
    checked += 1
    if create.count('staging_fd, "SKILL.md", data, 0o644, ".SKILL-",') != 1:
        raise ValueError(f"{RESOURCES} 的技能新建必须经目录描述符写入暂存 SKILL.md")
    checked += 1
    if create.count("rename_noreplace(") != 1:
        raise ValueError(f"{RESOURCES} 的技能新建必须不覆盖地原子发布")
    checked += 1
    if create.count("os.fsync(staging_fd)") != 1:
        raise ValueError(f"{RESOURCES} 的暂存技能目录必须在发布前 fsync")
    checked += 1
    if (create.count("os.fsync(root_fd)") != 1
            or create.count("os.fsync(staging_root_fd)") != 1
            or create.count("os.fsync(chain.fd_at(index - 1))") != 1):
        raise ValueError(f"{RESOURCES} 的新建技能必须经已打开描述符刷新发布与祖先目录")
    checked += 1
    rename_position = create.index("rename_noreplace(")
    published_position = create.index("published = True")
    discard_position = create.index("self._discard_staging(")
    if not rename_position < published_position < discard_position:
        raise ValueError(f"{RESOURCES} 的发布成功后不得执行暂存清理")
    checked += 1
    if "if staging_name is not None and not published:" not in create:
        raise ValueError(f"{RESOURCES} 的失败清理必须以尚未发布为前提")
    checked += 1
    if create.count("hashlib.sha256(data).hexdigest()") != 1:
        raise ValueError(f"{RESOURCES} 的新建技能必须返回摘要")
    checked += 1
    if create.count('raise OSError(exc.strerror or str(exc) or "技能创建失败") from None') != 1:
        raise ValueError(f"{RESOURCES} 的新建失败必须转 OSError")
    checked += 1
    # 暂存根与暂存目录必须私有、归属当前用户且严格限制回收范围。
    if "STAGING_ROOT_NAME = \".skill-staging\"" not in source:
        raise ValueError(f"{RESOURCES} 的技能暂存根名称必须固定")
    checked += 1
    if 'STAGING_NAME = re.compile(r"[0-9a-f]{32}\\Z")' not in source:
        raise ValueError(f"{RESOURCES} 的技能暂存目录名必须为 32 位小写十六进制")
    checked += 1
    if 'SKILL_TEMP = re.compile(r"\\.SKILL-[0-9a-f]{32}\\.tmp\\Z")' not in source:
        raise ValueError(f"{RESOURCES} 的技能暂存临时文件规则必须与 write_atomic_file 一致")
    checked += 1
    if "observed.st_nlink == 1" not in staging_file or "0o022" not in staging_file:
        raise ValueError(f"{RESOURCES} 的暂存回收必须拒绝多链接或他人可写文件")
    checked += 1
    if "0o022" not in staging_directory:
        raise ValueError(f"{RESOURCES} 的暂存回收必须拒绝组或其他用户可写的目录")
    checked += 1
    if "0o077" not in staging_root or "observed.st_uid == uid" not in staging_root:
        raise ValueError(f"{RESOURCES} 的技能暂存根必须仅属主可访问")
    checked += 1
    if "mode: int = 0o755" not in open_child or "os.mkdir(name, mode, dir_fd=parent_fd)" not in open_child:
        raise ValueError(f"{WORKSPACE_FS} 的 open_child_directory 必须允许显式安全创建权限")
    checked += 1
    if "os.rename(" in rename or "os.replace(" in rename:
        raise ValueError(f"{WORKSPACE_FS} 的不覆盖发布原语不得退回可能覆盖的 rename")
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
    print(f"技能写入一致：{checked} 项独占、原子与摘要校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
