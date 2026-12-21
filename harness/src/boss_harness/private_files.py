"""Create or tighten owner-only state files without following symlinks."""
from __future__ import annotations

import ctypes
import errno
from functools import lru_cache
import os
from pathlib import Path
import stat
import sys
import time
from typing import Any

_ACL_TYPE_EXTENDED = 0x00000100
_ACL_EXTENDED_ALLOW = 1
_ACL_FIRST_ENTRY = 0
_ACL_NEXT_ENTRY = -1
_ACL_ENTRY_FILE_INHERIT = 1 << 5
_ACL_ENTRY_DIRECTORY_INHERIT = 1 << 6
_ACL_ENTRY_ONLY_INHERIT = 1 << 8
# Listing, traversal, mutation, or ACL-control rights can expose or replace state paths.
_ACL_DIRECTORY_PERMISSIONS = (0x00000002, 0x00000004, 0x00000008, 0x00000010,
                              0x00000020, 0x00000040, 0x00000080, 0x00000100,
                              0x00000200, 0x00000400, 0x00000800, 0x00001000,
                              0x00002000)
_IDENTITY_RETRY_SECONDS = 1.0
_IDENTITY_RETRY_INITIAL_SECONDS = 0.01
_IDENTITY_RETRY_MAX_SECONDS = 0.1
USER_SKILL_ROOT_UNTRUSTED = (
    "用户级技能目录（含符号链接目标）及其父目录必须由当前用户拥有，且不能允许组或其他用户写入；"
    "请将状态目录放到私有用户目录下，或修复相关目录的所有权、权限与 ACL 后重试。"
)
USER_SKILL_ROOT_UNSUPPORTED = (
    "当前平台无法确认用户级技能目录的所有者与私有权限；请使用支持该检查的系统，"
    "并将状态目录放到当前用户拥有的私有目录下。"
)


class _PrivateFileIdentityChanged(Exception):
    """Path was replaced between lstat and open; retry only this transient race."""


@lru_cache(maxsize=1)
def _macos_acl_api() -> tuple[Any, ...]:
    library = ctypes.CDLL(None, use_errno=True)
    acl_init = library.acl_init
    acl_init.argtypes = [ctypes.c_int]
    acl_init.restype = ctypes.c_void_p
    acl_set_fd_np = library.acl_set_fd_np
    acl_set_fd_np.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    acl_set_fd_np.restype = ctypes.c_int
    acl_free = library.acl_free
    acl_free.argtypes = [ctypes.c_void_p]
    acl_free.restype = ctypes.c_int
    acl_get_fd_np = library.acl_get_fd_np
    acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_uint32]
    acl_get_fd_np.restype = ctypes.c_void_p
    acl_get_entry = library.acl_get_entry
    acl_get_entry.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
    acl_get_entry.restype = ctypes.c_int
    acl_get_tag_type = library.acl_get_tag_type
    acl_get_tag_type.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    acl_get_tag_type.restype = ctypes.c_int
    acl_get_permset = library.acl_get_permset
    acl_get_permset.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    acl_get_permset.restype = ctypes.c_int
    acl_get_perm = library.acl_get_perm_np
    acl_get_perm.argtypes = [ctypes.c_void_p, ctypes.c_int]
    acl_get_perm.restype = ctypes.c_int
    acl_get_flagset = library.acl_get_flagset_np
    acl_get_flagset.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    acl_get_flagset.restype = ctypes.c_int
    acl_get_flag = library.acl_get_flag_np
    acl_get_flag.argtypes = [ctypes.c_void_p, ctypes.c_int]
    acl_get_flag.restype = ctypes.c_int
    return (library, acl_init, acl_set_fd_np, acl_free, acl_get_fd_np, acl_get_entry,
            acl_get_tag_type, acl_get_permset, acl_get_perm, acl_get_flagset, acl_get_flag)


def _current_uid() -> int:
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        raise OSError(errno.ENOTSUP, "当前平台不支持安全限制状态文件")
    return getuid()


def ensure_private_file_support() -> int:
    uid = _current_uid()
    if (sys.platform not in {"darwin", "linux"} or not hasattr(os, "fchmod")
            or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")):
        raise OSError(errno.ENOTSUP, "当前平台不支持安全限制状态文件")
    if sys.platform == "darwin":
        try:
            _macos_acl_api()
        except (AttributeError, OSError) as error:
            raise OSError(errno.ENOTSUP, "无法确认 macOS 状态文件 ACL") from error
    return uid


def _clear_extended_acl(descriptor: int) -> None:
    if sys.platform != "darwin":
        return
    try:
        _, acl_init, acl_set_fd_np, acl_free, *_ = _macos_acl_api()
    except (AttributeError, OSError) as error:
        raise OSError(errno.ENOTSUP, "无法确认 macOS 状态文件 ACL") from error
    ctypes.set_errno(0)
    acl = acl_init(0)
    if not acl:
        raise OSError(ctypes.get_errno() or errno.EIO, "无法创建空状态文件 ACL")
    try:
        ctypes.set_errno(0)
        if acl_set_fd_np(descriptor, acl, _ACL_TYPE_EXTENDED) != 0:
            raise OSError(ctypes.get_errno() or errno.EIO, "无法移除状态文件 ACL")
    finally:
        acl_free(acl)


def _has_directory_allow_acl(descriptor: int, *, reject_file_inherit: bool = False) -> bool:
    if sys.platform != "darwin":
        return False
    (_, _, _, acl_free, acl_get_fd_np, acl_get_entry, acl_get_tag_type,
     acl_get_permset, acl_get_perm, acl_get_flagset, acl_get_flag) = _macos_acl_api()
    ctypes.set_errno(0)
    acl = acl_get_fd_np(descriptor, _ACL_TYPE_EXTENDED)
    if not acl:
        error = ctypes.get_errno()
        if error in {errno.ENOENT, getattr(errno, "ENODATA", -1), getattr(errno, "ENOATTR", -1)}:
            return False
        raise OSError(error or errno.EIO, "无法检查状态目录 ACL")
    try:
        entry = ctypes.c_void_p()
        entry_id = _ACL_FIRST_ENTRY
        while True:
            ctypes.set_errno(0)
            if acl_get_entry(acl, entry_id, ctypes.byref(entry)) != 0:
                error = ctypes.get_errno()
                if error == errno.EINVAL:
                    return False
                raise OSError(error or errno.EIO, "无法读取状态目录 ACL")
            tag = ctypes.c_int()
            if acl_get_tag_type(entry, ctypes.byref(tag)) != 0:
                raise OSError(ctypes.get_errno() or errno.EIO, "无法读取状态目录 ACL")
            if tag.value == _ACL_EXTENDED_ALLOW:
                flags = ctypes.c_void_p()
                if acl_get_flagset(entry, ctypes.byref(flags)) != 0:
                    raise OSError(ctypes.get_errno() or errno.EIO, "无法读取状态目录 ACL")
                only_inherit = acl_get_flag(flags, _ACL_ENTRY_ONLY_INHERIT)
                file_inherit = acl_get_flag(flags, _ACL_ENTRY_FILE_INHERIT)
                directory_inherit = acl_get_flag(flags, _ACL_ENTRY_DIRECTORY_INHERIT)
                if only_inherit < 0 or file_inherit < 0 or directory_inherit < 0:
                    raise OSError(ctypes.get_errno() or errno.EIO, "无法读取状态目录 ACL")
                if directory_inherit:
                    return True
                if reject_file_inherit and file_inherit:
                    return True
                if not only_inherit:
                    permissions = ctypes.c_void_p()
                    if acl_get_permset(entry, ctypes.byref(permissions)) != 0:
                        raise OSError(ctypes.get_errno() or errno.EIO, "无法读取状态目录 ACL")
                    for permission in _ACL_DIRECTORY_PERMISSIONS:
                        allowed = acl_get_perm(permissions, permission)
                        if allowed < 0:
                            raise OSError(ctypes.get_errno() or errno.EIO, "无法读取状态目录 ACL")
                        if allowed:
                            return True
            entry_id = _ACL_NEXT_ENTRY
    finally:
        acl_free(acl)


def _resolve_private_target(path: Path) -> Path:
    """解析真实路径；Python 3.14 起非严格解析会放过符号链接环，需再严格核对。"""
    resolved = Path(path).resolve()
    if any(part.is_symlink() for part in (resolved, *resolved.parents)):
        return resolved.resolve(strict=True)
    return resolved


def resolve_private_path(path: Path) -> Path:
    """解析真实路径；无法解析（如符号链接环）时按目录规则错误报告。

    不展开 `~`：调用方先按正常启动的规则解析为绝对路径，环境变量中的字面 `~` 保持原样。
    """
    try:
        return _resolve_private_target(path)
    except RuntimeError as error:
        # pathlib 在解析路径时把 ELOOP 等失败包装成 RuntimeError。
        raise ValueError("状态目录路径无法解析") from error
    except OSError as error:
        if error.errno != errno.ELOOP:
            raise
        raise ValueError("状态目录路径无法解析") from error


def ensure_private_directory(path: Path, mode: int = 0o700) -> None:
    _walk_private_directory(path, mode, create=True)


def check_private_directory(path: Path) -> None:
    """只读核对目录规则与基本访问条件，不创建路径或修改权限。"""
    _walk_private_directory(path, 0o700, create=False)


def _owned_private_directory(metadata: os.stat_result, uid: int) -> bool:
    """目录必须属于当前用户且不给组或其他用户写权限。"""
    return (
        stat.S_ISDIR(metadata.st_mode)
        and getattr(metadata, "st_uid", None) == uid
        and not metadata.st_mode & 0o022
    )


def _open_trusted_directory(path: Path, uid: int) -> int:
    """打开已解析目录并核对身份、所有者、写权限与可检测的 ACL。"""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        current = path.lstat()
        if ((opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
                or not _owned_private_directory(opened, uid)
                or _has_directory_allow_acl(descriptor)):
            raise ValueError(USER_SKILL_ROOT_UNTRUSTED)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def resolve_trusted_user_skill_root(path: Path) -> Path:
    """解析用户级技能根并只接受当前用户所有的私有边界。

    返回解析后的绝对路径，后续扫描不再经过可能被替换的符号链接别名。技能根可以
    尚不存在，但其父目录必须存在、属于当前用户且不能允许组或其他用户写入。技能根
    已存在时也必须是当前用户的普通目录，且不能带可检测的扩展 ACL；无法读取所有
    者或执行平台能力核对时 fail closed。
    """
    try:
        uid = ensure_private_file_support()
    except OSError:
        raise ValueError(USER_SKILL_ROOT_UNSUPPORTED) from None
    try:
        resolved = _resolve_private_target(Path(os.path.abspath(path)))
        parent = resolved.parent
        if parent == parent.parent:
            raise ValueError(USER_SKILL_ROOT_UNTRUSTED)
        name = resolved.name
        separators = {separator for separator in (os.sep, os.altsep) if separator}
        if (not name or name in {".", ".."} or "\x00" in name
                or any(separator in name for separator in separators)):
            raise ValueError(USER_SKILL_ROOT_UNTRUSTED)
        parent_descriptor = _open_trusted_directory(parent, uid)
        try:
            try:
                observed = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
            except FileNotFoundError:
                return resolved
            if not _owned_private_directory(observed, uid):
                raise ValueError(USER_SKILL_ROOT_UNTRUSTED)
            descriptor = os.open(
                name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_descriptor)
            try:
                opened = os.fstat(descriptor)
                if ((opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino)
                        or not _owned_private_directory(opened, uid)
                        or _has_directory_allow_acl(descriptor)):
                    raise ValueError(USER_SKILL_ROOT_UNTRUSTED)
            finally:
                os.close(descriptor)
            return resolved
        finally:
            os.close(parent_descriptor)
    except ValueError as error:
        if str(error) == USER_SKILL_ROOT_UNTRUSTED:
            raise
        raise ValueError(USER_SKILL_ROOT_UNTRUSTED) from None
    except (OSError, RuntimeError):
        raise ValueError(USER_SKILL_ROOT_UNTRUSTED) from None


def _walk_private_directory(path: Path, mode: int, *, create: bool) -> None:
    uid = ensure_private_file_support()
    directory = resolve_private_path(Path(path).expanduser())
    if not directory.parts[1:]:
        raise ValueError("状态目录不能是文件系统根目录")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(directory.anchor, flags)
    try:
        for index, component in enumerate(directory.parts[1:]):
            parent = os.fstat(descriptor)
            if ((parent.st_mode & 0o022 and not parent.st_mode & stat.S_ISVTX)
                    or _has_directory_allow_acl(descriptor)):
                raise ValueError("状态目录的父目录允许其他用户修改")
            created = False
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    # 首个缺失路径只需核对已有父目录；后续路径由正常启动按私有规则创建。
                    if not os.access(".", os.W_OK | os.X_OK, dir_fd=descriptor):
                        raise PermissionError(errno.EACCES, "状态目录的已有父目录不可写或不可进入")
                    return
                try:
                    os.mkdir(component, mode, dir_fd=descriptor)
                    created = True
                except FileExistsError:
                    pass
                child = os.open(component, flags, dir_fd=descriptor)
            try:
                opened = os.fstat(child)
                current = os.stat(component, dir_fd=descriptor, follow_symlinks=False)
                if (not stat.S_ISDIR(opened.st_mode) or (opened.st_dev, opened.st_ino) !=
                        (current.st_dev, current.st_ino)):
                    raise ValueError("状态目录必须是普通目录")
                if created:
                    if opened.st_uid != uid:
                        raise ValueError("状态目录必须由当前用户拥有")
                    _clear_extended_acl(child)
                    os.fchmod(child, mode)
                    if os.listdir(child):
                        raise ValueError("新建状态目录在初始化前已被修改")
                if index == len(directory.parts[1:]) - 1:
                    if opened.st_uid != uid:
                        raise ValueError("状态目录必须由当前用户拥有")
                    if opened.st_mode & 0o022:
                        raise ValueError("状态目录允许其他用户写入")
                externally_searchable = bool(opened.st_mode & 0o055)
                if _has_directory_allow_acl(child, reject_file_inherit=externally_searchable):
                    raise ValueError("状态目录 ACL 允许其他用户访问")
                if not create and index == len(directory.parts[1:]) - 1:
                    if not os.access(".", os.R_OK | os.W_OK | os.X_OK, dir_fd=child):
                        raise PermissionError(errno.EACCES, "状态目录不可读取、写入或进入")
            except BaseException:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
    finally:
        os.close(descriptor)


def open_private_file(path: Path, flags: int) -> int:
    """Open an owned regular file without following links and restrict its mode.

    Only write access creates a missing file. A read-only caller that races
    with a removal sees FileNotFoundError instead of silently leaving an empty
    state file behind that later reads back as a corrupt durable marker.
    """
    uid = ensure_private_file_support()
    create = os.O_CREAT if flags & (os.O_WRONLY | os.O_RDWR) else 0
    descriptor = os.open(path, flags | create | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        opened = os.fstat(descriptor)
        current = path.lstat()
        if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != uid
                or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)):
            raise ValueError("状态文件必须是当前用户拥有的普通文件")
        _clear_extended_acl(descriptor)
        os.fchmod(descriptor, 0o600)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _restrict_private_file_once(path: Path) -> None:
    uid = ensure_private_file_support()
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise ValueError("状态文件必须是普通文件")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, os.O_RDONLY | nofollow)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_uid != uid:
            raise ValueError("状态文件必须是当前用户拥有的普通文件")
        if (opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino):
            raise _PrivateFileIdentityChanged
        _clear_extended_acl(descriptor)
        os.fchmod(descriptor, 0o600)
        current = path.lstat()
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise _PrivateFileIdentityChanged
    finally:
        os.close(descriptor)


def restrict_private_file(path: Path) -> None:
    """Restrict an owned regular file, rejecting links and foreign owners.

    SQLite may remove and recreate ``-wal`` / ``-shm`` sidecars while startup
    inspects them. Retry only a bounded identity change after the initial lstat;
    symlinks, non-regular files, and foreign-owned replacements still fail closed.
    """
    deadline = time.monotonic() + _IDENTITY_RETRY_SECONDS
    delay = _IDENTITY_RETRY_INITIAL_SECONDS
    while True:
        try:
            _restrict_private_file_once(path)
            return
        except _PrivateFileIdentityChanged:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("状态文件在收紧权限时持续变化") from None
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, _IDENTITY_RETRY_MAX_SECONDS)
