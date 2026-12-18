"""从已解析工作区根逐级访问受控路径的安全文件系统原语。

工作区内容可能来自外部仓库：``.boss-harness``、``.boss-cli``、``skills``、
技能目录与 ``CONTEXT.md`` 的任意一级都可能是符号链接，并可能在检查与使用之间
被并发替换。这里只通过目录描述符使用 ``openat`` 配合同步的
``O_DIRECTORY | O_NOFOLLOW`` 逐级打开，绝不把未经逐级验证的路径交回操作系统
重新解析。

缺少 ``dir_fd``、``O_NOFOLLOW`` 或 ``O_DIRECTORY`` 的平台不支持可靠地阻止祖先
符号链接竞争，因此所有操作 fail closed，不降级为按路径的 ``lstat`` 检查。
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import errno
import hashlib
import os
from pathlib import Path
import stat
import sys
from typing import Callable, Sequence
import uuid

WORKSPACE_FS_UNSUPPORTED = "当前平台不支持安全工作区文件访问"


class WorkspacePathError(Exception):
    """工作区路径访问失败；只携带稳定原因与组件序号，不携带任何路径。"""

    def __init__(self, reason: str, component_index: int | None = None) -> None:
        self.reason = reason
        self.component_index = component_index
        super().__init__(reason)


@dataclass(frozen=True)
class FileRead:
    """有界普通文件读取结果；状态只用于稳定产品错误分类。"""

    status: str
    data: bytes = b""
    size: int = 0


@dataclass(frozen=True)
class FileSnapshot:
    """有界普通文件快照：正文前缀与完整原始字节摘要均受上限约束。"""

    status: str
    data: bytes = b""
    size: int = 0
    digest: str | None = None


@dataclass(frozen=True)
class _DirectoryStep:
    """目录链中一级已打开目录及其在父目录中的原始名称。"""

    parent_fd: int
    name: str
    directory_fd: int
    component_index: int


def secure_access_supported() -> bool:
    """当前平台是否支持无跟随的目录描述符遍历与相对写入。"""
    supports_dir_fd = getattr(os, "supports_dir_fd", ())
    supports_fd = getattr(os, "supports_fd", ())
    supports_follow_symlinks = getattr(os, "supports_follow_symlinks", ())
    return (
        os.open in supports_dir_fd
        and os.stat in supports_dir_fd
        and os.stat in supports_follow_symlinks
        and os.mkdir in supports_dir_fd
        # CPython 不把 os.replace 列入 supports_dir_fd，但 Unix 上与支持
        # src_dir_fd / dst_dir_fd 的 os.rename 共用底层实现。
        and os.rename in supports_dir_fd
        and os.unlink in supports_dir_fd
        and os.rmdir in supports_dir_fd
        and os.scandir in supports_fd
        and hasattr(os, "fchmod")
        and hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and hasattr(os, "O_NONBLOCK")
    )


def _require_supported() -> None:
    if not secure_access_supported():
        raise WorkspacePathError("unsupported")


def is_safe_component(name: str) -> bool:
    """单个路径组件不得为空、点目录、NUL，也不得包含当前平台分隔符。"""
    if not isinstance(name, str) or not name or name in {".", ".."} or "\x00" in name:
        return False
    separators = {separator for separator in (os.sep, os.altsep) if separator}
    return not any(separator in name for separator in separators)


def _validate_component(name: str) -> None:
    if not is_safe_component(name):
        raise WorkspacePathError("invalid")


def _translate_os_error(error: OSError, component_index: int | None = None) -> WorkspacePathError:
    if isinstance(error, FileNotFoundError) or error.errno == errno.ENOENT:
        return WorkspacePathError("missing", component_index)
    if error.errno == errno.ELOOP:
        return WorkspacePathError("symlink", component_index)
    if isinstance(error, NotADirectoryError) or error.errno == errno.ENOTDIR:
        return WorkspacePathError("not_directory", component_index)
    if error.errno in {errno.EACCES, errno.EPERM}:
        return WorkspacePathError("unreadable", component_index)
    return WorkspacePathError("unreadable", component_index)


def _open_root(workspace: Path, *, follow_root_symlink: bool) -> int:
    _require_supported()
    path = os.fspath(workspace)
    try:
        observed = os.stat(path) if follow_root_symlink else os.lstat(path)
    except OSError as error:
        raise _translate_os_error(error, 0) from None
    if not follow_root_symlink and stat.S_ISLNK(observed.st_mode):
        raise WorkspacePathError("symlink", 0)
    if not stat.S_ISDIR(observed.st_mode):
        raise WorkspacePathError("not_directory", 0)
    flags = os.O_RDONLY | os.O_DIRECTORY
    if not follow_root_symlink:
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise _translate_os_error(error, 0) from None
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISDIR(opened.st_mode):
            raise WorkspacePathError("not_directory", 0)
        if (opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino):
            raise WorkspacePathError("changed", 0)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def open_source_root(root: Path) -> int:
    """打开显式配置的只读来源根；仅根自身允许符号链接，子项仍不跟随。"""
    return _open_root(root, follow_root_symlink=True)


def open_child_directory(parent_fd: int, name: str, *, create: bool = False,
                         mode: int = 0o755,
                         component_index: int | None = None) -> tuple[int, bool]:
    """以目录描述符打开单个子目录，拒绝符号链接与非目录，可失败关闭地创建。"""
    _require_supported()
    _validate_component(name)
    created = False
    try:
        observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        if not create:
            raise WorkspacePathError("missing", component_index) from None
        try:
            os.mkdir(name, mode, dir_fd=parent_fd)
            created = True
        except FileExistsError:
            pass
        except OSError as error:
            raise _translate_os_error(error, component_index) from None
        try:
            observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as error:
            raise _translate_os_error(error, component_index) from None
    except OSError as error:
        raise _translate_os_error(error, component_index) from None
    if stat.S_ISLNK(observed.st_mode):
        raise WorkspacePathError("symlink", component_index)
    if not stat.S_ISDIR(observed.st_mode):
        raise WorkspacePathError("not_directory", component_index)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
    except OSError as error:
        raise _translate_os_error(error, component_index) from None
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISDIR(opened.st_mode):
            raise WorkspacePathError("not_directory", component_index)
        if (opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino):
            raise WorkspacePathError("changed", component_index)
        return descriptor, created
    except BaseException:
        os.close(descriptor)
        raise


class OpenedDirectory:
    """持有从 workspace 根到目标目录的完整描述符链。"""

    def __init__(self, descriptors: tuple[int, ...], created: tuple[bool, ...],
                 steps: tuple[_DirectoryStep, ...]) -> None:
        self._descriptors = descriptors
        self._steps = steps
        self.created = created

    @property
    def fd(self) -> int:
        return self._descriptors[-1]

    def fd_at(self, index: int) -> int:
        return self._descriptors[index]

    @property
    def parent_fd(self) -> int:
        return self._descriptors[-2]

    def verify(self) -> None:
        """复核整条目录链的目录项、类型与 dev/inode，任何一级变化都 fail closed。"""
        if not self._descriptors:
            raise WorkspacePathError("unreadable")
        for step in self._steps:
            verify_directory_entry(
                step.parent_fd, step.name, step.directory_fd, step.component_index)

    def close(self) -> None:
        descriptors, self._descriptors = self._descriptors, ()
        self._steps = ()
        for descriptor in reversed(descriptors):
            try:
                os.close(descriptor)
            except OSError:
                pass

    def __enter__(self) -> "OpenedDirectory":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def open_workspace_chain(workspace: Path, parts: Sequence[str], *,
                         create: bool = False) -> OpenedDirectory:
    """从已解析 workspace 根逐级打开目录，返回完整描述符链。"""
    _require_supported()
    if any(not is_safe_component(part) for part in parts):
        raise WorkspacePathError("invalid")
    descriptors = [_open_root(workspace, follow_root_symlink=False)]
    created: list[bool] = []
    steps: list[_DirectoryStep] = []
    try:
        for index, part in enumerate(parts, start=1):
            parent_fd = descriptors[-1]
            descriptor, made = open_child_directory(
                parent_fd, part, create=create, component_index=index)
            descriptors.append(descriptor)
            created.append(made)
            steps.append(_DirectoryStep(parent_fd, part, descriptor, index))
    except BaseException:
        for descriptor in reversed(descriptors):
            try:
                os.close(descriptor)
            except OSError:
                pass
        raise
    return OpenedDirectory(tuple(descriptors), tuple(created), tuple(steps))


def directory_state(workspace: Path, parts: Sequence[str]) -> str:
    """返回目录链状态：directory / missing / symlink / not_directory / ...。"""
    try:
        with open_workspace_chain(workspace, parts) as chain:
            chain.verify()
            return "directory"
    except WorkspacePathError as error:
        return error.reason


def lstat_entry(parent_fd: int, name: str,
                component_index: int | None = None) -> os.stat_result | None:
    """无跟随查看当前目录中的单个条目；不存在返回 None。"""
    _require_supported()
    _validate_component(name)
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _translate_os_error(error, component_index) from None


def read_regular_file(parent_fd: int, name: str, max_bytes: int) -> FileRead:
    """从已打开目录读取有界普通文件，拒绝符号链接、目录、竞态替换与超限。"""
    _require_supported()
    _validate_component(name)
    try:
        observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return FileRead("missing")
    except OSError as error:
        translated = _translate_os_error(error)
        if translated.reason == "missing":
            return FileRead("missing")
        return FileRead("unreadable")
    if not stat.S_ISREG(observed.st_mode):
        return FileRead("not_regular")
    if observed.st_size > max_bytes:
        return FileRead("too_large", size=observed.st_size)
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    descriptor = -1
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            return FileRead("not_regular")
        if (opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino):
            return FileRead("unreadable")
        if opened.st_size > max_bytes:
            return FileRead("too_large", size=opened.st_size)
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            return FileRead("too_large")
        return FileRead("ok", data=data, size=len(data))
    except FileNotFoundError:
        return FileRead("missing")
    except OSError as error:
        if error.errno == errno.ELOOP:
            return FileRead("not_regular")
        return FileRead("unreadable")
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def read_regular_file_snapshot(parent_fd: int, name: str, max_content_bytes: int,
                               max_digest_bytes: int) -> FileSnapshot:
    """从已打开目录读取普通文件摘要与有界正文前缀。

    文件总字节数不超过 ``max_digest_bytes`` 时返回完整原始字节 SHA-256；
    超过摘要上限或读取期间增长时立即返回 ``too_large`` 且不继续扫描 EOF。
    """
    _require_supported()
    _validate_component(name)
    if max_content_bytes < 0 or max_digest_bytes < max_content_bytes:
        raise WorkspacePathError("invalid")
    try:
        observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return FileSnapshot("missing")
    except OSError as error:
        translated = _translate_os_error(error)
        return FileSnapshot("missing" if translated.reason == "missing" else "unreadable")
    if not stat.S_ISREG(observed.st_mode):
        return FileSnapshot("not_regular")
    if observed.st_size > max_digest_bytes:
        return FileSnapshot("too_large", size=observed.st_size)
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    descriptor = -1
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            return FileSnapshot("not_regular")
        if (opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino):
            return FileSnapshot("unreadable")
        if opened.st_size > max_digest_bytes:
            return FileSnapshot("too_large", size=opened.st_size)
        digest = hashlib.sha256()
        prefix = bytearray()
        total = 0
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            while total <= max_digest_bytes:
                wanted = min(64 * 1024, max_digest_bytes + 1 - total)
                chunk = handle.read(wanted)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_digest_bytes:
                    return FileSnapshot("too_large", size=total)
                digest.update(chunk)
                remaining = max_content_bytes - len(prefix)
                if remaining > 0:
                    prefix.extend(chunk[:remaining])
        return FileSnapshot("too_large" if total > max_content_bytes else "ok",
                            data=bytes(prefix), size=total, digest=digest.hexdigest())
    except FileNotFoundError:
        return FileSnapshot("missing")
    except OSError as error:
        if error.errno == errno.ELOOP:
            return FileSnapshot("not_regular")
        return FileSnapshot("unreadable")
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def write_atomic_file(parent_fd: int, name: str, data: bytes, mode: int,
                      prefix: str, *,
                      verify: Callable[[], None] | None = None) -> None:
    """在已打开目录内独占写临时文件、fsync 后原子替换目标并 fsync 目录。

    提供 ``verify`` 时，在检查目标、创建临时文件、写入正文与原子替换前重验
    完整目录链；目录项或身份变化时抛出 ``WorkspacePathError`` 并清理临时文件。
    """
    _require_supported()
    _validate_component(name)

    def verify_chain() -> None:
        if verify is not None:
            verify()

    verify_chain()
    try:
        existing = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        existing = None
    except OSError as error:
        raise _translate_os_error(error) from None
    if existing is not None and not stat.S_ISREG(existing.st_mode):
        raise WorkspacePathError("not_regular")
    descriptor = -1
    temporary: str | None = None
    try:
        for _attempt in range(128):
            verify_chain()
            candidate = f"{prefix}{uuid.uuid4().hex}.tmp"
            try:
                descriptor = os.open(
                    candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600, dir_fd=parent_fd)
                temporary = candidate
                break
            except FileExistsError:
                continue
            except OSError as error:
                raise _translate_os_error(error) from None
        if temporary is None:
            raise WorkspacePathError("unreadable")
        verify_chain()
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        try:
            current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            current = None
        except OSError as error:
            raise _translate_os_error(error) from None
        if current is not None and not stat.S_ISREG(current.st_mode):
            raise WorkspacePathError("not_regular")
        verify_chain()
        os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        temporary = None
        os.fsync(parent_fd)
    except WorkspacePathError:
        raise
    except OSError as error:
        raise _translate_os_error(error) from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=parent_fd)
            except OSError:
                pass


def rename_noreplace(source_parent_fd: int, source_name: str,
                     target_parent_fd: int, target_name: str) -> None:
    """在同一文件系统内原子移动目录项；目标存在时失败而不是覆盖。

    平台或文件系统不支持不覆盖重命名时按 ``unsupported`` 失败关闭，不退回
    可能覆盖已有目标目录的 ``os.rename``。
    """
    _require_supported()
    _validate_component(source_name)
    _validate_component(target_name)
    if sys.platform == "darwin":
        flag = 0x00000004  # RENAME_EXCL
        symbol = "renameatx_np"
    elif sys.platform.startswith("linux"):
        flag = 0x00000001  # RENAME_NOREPLACE
        symbol = "renameat2"
    else:
        raise WorkspacePathError("unsupported")
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        function = getattr(libc, symbol, None)
    except OSError:
        raise WorkspacePathError("unsupported") from None
    if function is None:
        raise WorkspacePathError("unsupported")
    function.argtypes = (
        ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
    )
    function.restype = ctypes.c_int
    ctypes.set_errno(0)
    result = function(
        source_parent_fd, os.fsencode(source_name),
        target_parent_fd, os.fsencode(target_name), flag,
    )
    if result == 0:
        return
    code = ctypes.get_errno()
    unsupported = {errno.ENOSYS, errno.EINVAL, errno.ENOTSUP,
                   getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)}
    if code in unsupported:
        raise WorkspacePathError("unsupported")
    if code in {errno.ELOOP, errno.ENOTDIR, errno.ENOENT, errno.EACCES, errno.EPERM}:
        raise _translate_os_error(OSError(code, os.strerror(code)), None) from None
    raise OSError(code, os.strerror(code))


def verify_directory_entry(parent_fd: int, name: str, directory_fd: int,
                           component_index: int | None = None) -> None:
    """确认父目录中的名称仍指向已打开目录，避免目录被移走后继续写入。"""
    _require_supported()
    _validate_component(name)
    try:
        observed = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        opened = os.fstat(directory_fd)
    except OSError as error:
        raise _translate_os_error(error, component_index) from None
    if stat.S_ISLNK(observed.st_mode):
        raise WorkspacePathError("symlink", component_index)
    if not stat.S_ISDIR(observed.st_mode) or not stat.S_ISDIR(opened.st_mode):
        raise WorkspacePathError("not_directory", component_index)
    if (observed.st_dev, observed.st_ino) != (opened.st_dev, opened.st_ino):
        raise WorkspacePathError("changed", component_index)
