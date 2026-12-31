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
        intent = backup / "intent.json"
        intent_tmp = backup / ".intent.json.tmp"
        descriptor = open_private_file(intent_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        with os.fdopen(descriptor, "wb") as output:
            output.write((json.dumps(list(names), indent=2) + "\n").encode())
            output.flush()
            os.fsync(output.fileno())
        os.replace(intent_tmp, intent)
        # 先让待移动名单落盘，再开始移动；崩溃留下的 intent 由自检识别为中断修复。
        _fsync_directory(backup)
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
        # 清单落盘后才删除中断标记，再同步其移除；正常完成只保留 manifest.json。
        intent.unlink()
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
            try:
                ensure_private_directory(failed)
            except Exception as failed_error:
                candidate_errors.append("failed-candidate: " + str(failed_error))
            else:
                for name in names:
                    source = root / name
                    try:
                        try:
                            source_original = source.lstat()
                        except FileNotFoundError:
                            continue
                        restrict_private_file(source)
                        visible = source.lstat()
                        if ((visible.st_dev, visible.st_ino) != (source_original.st_dev, source_original.st_ino)
                                or not stat.S_ISREG(visible.st_mode)):
                            raise ValueError("状态文件已变化，请重试索引修复")
                        conflict = root / (".conflict-" + uuid.uuid4().hex[:8] + "-" + name)
                        os.replace(source, conflict)
                        try:
                            os.link(conflict, failed / name, follow_symlinks=False)
                        except Exception as link_error:
                            candidate_errors.append(
                                name + " (保留于 " + str(conflict) + " ): " + str(link_error)
                            )
                        else:
                            moved_failed = True
                    except Exception as candidate_error:
                        candidate_errors.append(name + ": " + str(candidate_error))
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
        try:
            if moved_failed:
                _fsync_directory(failed)
            _fsync_directory(backup)
            _fsync_directory(root)
        except Exception as fsync_error:
            rollback_errors.append("目录同步: " + str(fsync_error))
        if rollback_errors or candidate_errors:
            # 回滚或候选保留失败时保留原始失败原因（__cause__ 链），并聚合全部
            # 残留信息，避免一个错误遮蔽另一个错误。
            details = ["索引修复失败且恢复不完整；原始错误: " + str(original)]
            if rollback_errors:
                details.append("回滚失败: " + "; ".join(rollback_errors))
                details.append("滞留备份目录: " + ", ".join(stranded))
            if candidate_errors:
                details.append("候选错误: " + "; ".join(candidate_errors))
            raise RuntimeError(
                "；".join(details)
            ) from original
        raise
    finally:
        owner.close()
