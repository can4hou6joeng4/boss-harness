"""Explicit, reversible index repair; rollouts and events are never rewritten."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from boss_harness.ownership import StateDirectoryOwner
from boss_harness.private_files import (
    ensure_private_directory,
    open_private_file,
    resolve_private_path,
    restrict_private_file,
)
from boss_harness.session import SessionStore, _fsync_directory


# 正常启动一定会留下的条目；索引文件单独丢失时，占用锁与会话目录仍能证明这是状态目录。
STATE_MARKERS = frozenset({".owner.lock", "sessions", "state.sqlite3"})


def _manifest_entry(path: Path) -> dict:
    """计算清单条目：大小与摘要必须来自同一描述符，且移动前核对路径身份。

    ``stat`` 后再按路径打开会在两步之间被外部替换，让清单里的大小和摘要来自不同
    版本；这里用 ``restrict_private_file`` 固定普通文件与权限，再按路径打开并核对
    dev/ino，最后直接从同一句柄取大小并摘要。替换发生在校验之后时 ``os.replace``
    仍可能移动新文件，因此调用方在移动前再次核对路径身份。
    """
    uid = os.getuid()
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode) or original.st_uid != uid:
        raise ValueError("状态文件必须是当前用户拥有的普通文件")
    restrict_private_file(path)
    descriptor = open_private_file(path, os.O_RDONLY)
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if ((opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino)
                or not stat.S_ISREG(opened.st_mode) or opened.st_uid != uid):
            raise ValueError("状态文件已变化，请重试索引修复")
        digest = hashlib.sha256()
        size = 0
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return {"bytes": size, "sha256": digest.hexdigest()}


def repair_index(root: Path) -> dict:
    root = resolve_private_path(root)
    # 修复只针对已有状态目录：路径写错时不新建目录、不报告「已修复」。占用锁会创建目录，须先核对。
    # 只把确实不存在当作缺失；权限不足、路径中有非目录等仍按原有的系统错误报告。
    try:
        root.lstat()
    except FileNotFoundError:
        raise ValueError("状态目录不存在，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR") from None
    # 非空却没有任何内核状态标志的目录多半是路径少写一级：不往别人的目录里写锁、索引与备份。
    # 空目录仍可修复；列目录失败（不是目录、权限不足）沿用原有的系统错误说明。
    names_present = {entry.name for entry in os.scandir(root)}
    if names_present and names_present.isdisjoint(STATE_MARKERS):
        raise ValueError("目标目录不是内核状态目录，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR")
    owner = StateDirectoryOwner(root)
    backup = root / "repairs" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    names = ("state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm")
    moved: list[str] = []
    rebuilding = False
    try:
        ensure_private_directory(backup)
        manifest = []
        for name in names:
            source = root / name
            try:
                original = source.lstat()
            except FileNotFoundError:
                continue
            entry = _manifest_entry(source)
            # 校验与移动之间路径可能被换掉；只移动校验过的那个 inode。
            visible = source.lstat()
            if ((visible.st_dev, visible.st_ino) != (original.st_dev, original.st_ino)
                    or not stat.S_ISREG(visible.st_mode)):
                raise ValueError("状态文件已变化，请重试索引修复")
            manifest.append({"name": name, **entry})
            os.replace(source, backup / name)
            moved.append(name)
        descriptor = open_private_file(backup / "manifest.json", os.O_WRONLY | os.O_EXCL)
        with os.fdopen(descriptor, "wb") as output:
            output.write((json.dumps(manifest, indent=2) + "\n").encode())
            output.flush()
            os.fsync(output.fileno())
        # 目录项要等目录 fsync 后才落盘：先备份目录（移入的文件与清单），再状态根目录
        # （库文件的移除）。顺序保证崩溃时最多留下重复副本，不会出现根目录已删而备份缺失。
        _fsync_directory(backup)
        _fsync_directory(root)
        rebuilding = True
        store = SessionStore(root / "sessions")
        count = len(store.list_threads(include_archived=True))
        cursor = store.latest_event_cursor()
        skipped = sorted(store.unreadable_threads)
        store.close()
        summary = {"repaired": True, "backupPath": str(backup), "threads": count,
                   "eventCursor": cursor}
        if skipped:
            summary["skipped"] = skipped
        return summary
    except Exception as original:
        # Keep the failed candidate as well as the original database set.
        moved_failed = False
        rollback_errors: list[str] = []
        stranded: list[str] = []
        candidate_errors: list[str] = []
        if rebuilding:
            failed = backup / "failed-candidate"
            ensure_private_directory(failed)
            for name in names:
                source = root / name
                try:
                    source.lstat()
                except FileNotFoundError:
                    continue
                restrict_private_file(source)
                conflict = root / (".conflict-" + uuid.uuid4().hex[:8] + "-" + name)
                try:
                    os.replace(source, conflict)
                    try:
                        os.link(conflict, failed / name, follow_symlinks=False)
                    except Exception as link_error:
                        candidate_errors.append(name + ": " + str(link_error))
                    else:
                        moved_failed = True
                except Exception as move_error:
                    candidate_errors.append(name + ": " + str(move_error))
        for name in moved:
            target = root / name
            try:
                # 回滚前先核对根目录是否已有同名新文件：rebuilding 期间外部写入器
                # 可能生成新的 -wal / -shm，无条件 os.replace 会静默覆盖并丢失新数据。
                # 已存在则先改名为冲突副本保留，再从备份搬入原始文件（不删除原始记录）。
                try:
                    target.lstat()
                except FileNotFoundError:
                    pass
                else:
                    os.replace(target, root / (".conflict-" + uuid.uuid4().hex[:8] + "-" + name))
                os.replace(backup / name, target)
            except Exception as rollback_exc:
                # 单步回滚失败不中断其余文件回滚：记录后继续，结束后聚合上报，避免
                # 半途失败让用户只看到回滚异常而丢失原始失败线索与滞留文件位置。
                rollback_errors.append(name + ": " + str(rollback_exc))
                stranded.append(name)
        # 回滚也改变了目录项：先同步新候选目录与备份目录，最后同步状态根目录。
        # 与成功路径相同的顺序保证崩溃时最多留下重复副本，不会让根目录先看见
        # 已删除的库文件；同步失败继续沿用原异常路径上报。
        if moved_failed:
            _fsync_directory(failed)
        _fsync_directory(backup)
        _fsync_directory(root)
        if rollback_errors:
            # 回滚自身失败时保留原始失败原因（__cause__ 链），并列出仍滞留备份目录
            # 的文件名，便于定位残留状态；正常回滚（无冲突或无失败）仍走裸 raise。
            raise RuntimeError(
                "索引修复失败且回滚不完整；原始错误: " + str(original)
                + "；回滚失败: " + "; ".join(rollback_errors)
                + "；滞留备份目录: " + ", ".join(stranded)
            ) from original
        if candidate_errors:
            raise RuntimeError(
                "索引修复失败且候选保留不完整；原始错误: " + str(original)
                + "；候选错误: " + "; ".join(candidate_errors)
            ) from original
        raise
    finally:
        owner.close()
