"""Private, bounded disk-backed projections used by frozen session snapshots."""
from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import BinaryIO
import uuid

from boss_harness.private_files import ensure_private_directory, open_private_file, restrict_private_file
from boss_harness.queue_view import (ACTIVE_QUEUE_STATUSES, MAX_QUEUE_VIEW_ITEMS,
                                     MAX_QUEUE_VIEW_TERMINAL_ITEMS, QUEUE_STATUSES,
                                     TERMINAL_QUEUE_STATUSES, project_queue, queue_record)
from boss_harness.rpc import RpcError
from boss_harness.session import (MAX_JSON_RECORD_DEPTH, MAX_SESSION_LINE_BYTES, _ITEM_ID_FIELDS,
                                  _decode_session_record, _fsync_directory, _json_depth_exceeded,
                                  _record_id)

MAX_SNAPSHOT_RECORD_BYTES = MAX_SESSION_LINE_BYTES
MAX_SNAPSHOT_SOURCE_BYTES = 1024 * 1024 * 1024
MAX_SNAPSHOT_ITEM_BYTES = 128 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 256 * 1024 * 1024
MAX_SNAPSHOT_CACHE_BYTES = 512 * 1024 * 1024
MAX_SNAPSHOTS = 16
SNAPSHOT_TTL_SECONDS = 120
MAX_STALE_SNAPSHOTS = 64
_CONTEXT_EDIT_MAX_CHARS = 32_000
_CONTEXT_EDIT_MAX_BYTES = 128 * 1024


def snapshot_leaf_changed(snapshot_id: str) -> RpcError:
    """Stable, recognizable error for a branch snapshot whose leaf moved after it was frozen."""
    return RpcError(-32011, "会话分支指针已变化，该分支快照已失效；请重新 thread/resume snapshot=true view=branch",
                    {"code": "SNAPSHOT_LEAF_CHANGED", "snapshotId": snapshot_id,
                     "recoveryMethod": "thread/resume", "view": "branch", "snapshot": True})


def _decode_text(raw: bytes) -> str:
    """快照库 TEXT 列的宽容解码；非法 UTF-8 字节按 U+FFFD 替换。

    快照库属于持久数据，可能被外部改写或损坏。Python 默认的严格解码在列含
    非法 UTF-8 时抛 ``sqlite3.OperationalError``，绕过 ``_decode_item`` /
    ``queue_record`` 的损坏处理，让分页、正文读取与队列投影变成 -32603；
    降级后条目解码失败仍走既有的「会话快照已损坏」可读错误。
    """
    return raw.decode("utf-8", "replace")


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.text_factory = _decode_text
    return connection


def snapshot_view_mismatch(snapshot_id: str, view: str) -> RpcError:
    return RpcError(-32011, "快照视图与读取视图不一致；分支快照只能用 view=branch 分页，日志快照不能用 view=branch",
                    {"code": "SNAPSHOT_VIEW_MISMATCH", "snapshotId": snapshot_id, "snapshotView": view})


def _decode_item(payload: object) -> dict:
    """解码一条快照条目：非字符串或非对象载荷按快照损坏处理。

    快照库属于持久数据，条目 `payload` 可能被外部改写或损坏。`json.loads()`
    对数组、字符串与 `null` 都会正常返回，而调用方随后按对象读取 `.items()` /
    `.get`，异常会逃逸成 `-32603`；这里统一要求解码结果是非数组对象，
    给出与其它损坏场景一致的可读提示。
    """
    if not isinstance(payload, str):
        raise ValueError("会话快照已损坏；请重新打开会话")
    # 与会话日志同一层数上限：json.loads 的递归余量随 Python 版本变化，
    # 3.10 / 3.11 对约 995 层即抛 RecursionError，3.12+ 能解析；同一份快照
    # 不能因此在一个版本上判损坏、在另一个版本上正常返回。
    if _json_depth_exceeded(payload, MAX_JSON_RECORD_DEPTH):
        raise ValueError("会话快照已损坏；请重新打开会话")
    try:
        item = json.loads(payload)
    except (TypeError, ValueError, RecursionError):
        # 深嵌套 payload 同样视为快照损坏，不能让 RecursionError 逃逸成 -32603。
        raise ValueError("会话快照已损坏；请重新打开会话") from None
    if not isinstance(item, dict):
        raise ValueError("会话快照已损坏；请重新打开会话")
    return item


def _require_item_id(item: dict) -> dict:
    """条目必须带着非空文本 id，否则读取方按快照损坏处理。

    投影与正文读取会用 id 生成结果引用（tool_results.py:222、
    item_content.py:121 在 sha256 比较之前），缺 id 时 KeyError 会绕过
    `_decode_item` 逃逸成 -32603，让整页条目分页与内容读取永久不可用。
    快照可从会话日志重建，这里给出与其它损坏场景一致的可读提示。
    """
    if not isinstance(item.get("id"), str) or not item["id"]:
        raise ValueError("会话快照已损坏；请重新打开会话")
    return item


def _read_source_entries(source: BinaryIO, size: int, *, maximum: int,
                         transform: Callable[[dict], dict] | None = None) -> list[dict]:
    if size > maximum:
        raise ValueError("会话文件超过冻结快照读取上限")
    source.seek(0)
    entries: list[dict] = []
    try:
        for line_number, raw in enumerate(_lines(source, size), start=1):
            if not raw.strip():
                continue
            entry = _decode_session_record(raw, line_number=line_number)
            if entry is not None:
                entries.append(transform(entry) if transform is not None else entry)
    finally:
        source.seek(0)
    return entries


def read_source_entries(source: BinaryIO, size: int, *,
                        maximum: int = MAX_SNAPSHOT_SOURCE_BYTES) -> list[dict]:
    """Decode a pinned rollout prefix once (branch projection needs the whole prefix), then rewind."""
    return _read_source_entries(source, size, maximum=maximum)


# 分支投影只需这些持久字段：条目正文、工具结果等大载荷不参与 `keepIds`、`leaf`
# 与 `turns` 的计算。`_active_entries` / `_item_owners` / `_turns` 若新增读取字段，
# 必须同步扩展此表；探针会比较轻量投影与完整条目的投影结果逐字段一致。
_PROJECTION_PAYLOAD_KEYS = {
    "item": ("revises", "kind", "status", "turnId"),
    "task_phase": ("taskId", "turnId", "ownerKind", "phase", "status", "attempt",
                   "restartLimit", "recoveryReason", "resumePolicy"),
    "tool_batch": ("turnId", "taskId"),
    "model_attempt": ("turnId",),
    "context_edit": ("targetItemId",),
    "context_checkpoint": ("throughTurnId",),
    "leaf": ("targetId",),
}


def _projection_entry(record: dict) -> dict:
    kind = record.get("type")
    payload = record.get("payload")
    if kind == "turn":
        # 公共回合元数据取 turn 载荷的全部非内部字段；回合记录数远小于条目数，
        # 保留完整载荷换取与完整投影一致的 turns 页。
        reduced = payload
    else:
        keys = _PROJECTION_PAYLOAD_KEYS.get(kind, ())
        reduced = {key: payload[key] for key in keys if key in payload}
    entry = {"id": record["id"], "type": kind, "payload": reduced}
    parent_id = record.get("parentId")
    if parent_id is not None:
        entry["parentId"] = parent_id
    if kind == "turn":
        entry["timestamp"] = record.get("timestamp", "")
    return entry


def read_projection_entries(source: BinaryIO, size: int, *,
                            maximum: int = MAX_SNAPSHOT_SOURCE_BYTES) -> list[dict]:
    """Decode a pinned prefix once, keeping only the fields the branch projection reads.

    完整 `list[dict]` 让常驻内存相对源大小放大数倍（#1978）；条目正文与工具
    结果不参与分支投影，第一遍只保留判定字段，第二遍由 `SnapshotBuilder.build`
    流式读取原始文件写入快照。
    """
    return _read_source_entries(source, size, maximum=maximum, transform=_projection_entry)


class SnapshotBuild:
    __slots__ = ("thread_id", "invalidated", "released", "started", "done")

    def __init__(self, thread_id: str) -> None:
        self.thread_id = thread_id
        self.invalidated = False
        self.released = False
        self.started = False
        self.done = threading.Event()


def _lines(source: BinaryIO, size: int):
    remaining = size
    pending = bytearray()
    skip_lf = False
    while remaining:
        chunk = source.read(min(64 * 1024, remaining))
        if not chunk:
            break
        remaining -= len(chunk)
        start = 0
        for index, value in enumerate(chunk):
            if skip_lf:
                skip_lf = False
                if value == 10:
                    start = index + 1
                    continue
            if value not in (10, 13):
                continue
            pending.extend(chunk[start:index])
            if len(pending) > MAX_SNAPSHOT_RECORD_BYTES:
                raise ValueError("会话记录超过冻结快照读取上限")
            yield bytes(pending)
            pending.clear()
            start = index + 1
            skip_lf = value == 13 and index == len(chunk) - 1
        pending.extend(chunk[start:])
        if len(pending) > MAX_SNAPSHOT_RECORD_BYTES:
            raise ValueError("会话记录超过冻结快照读取上限")
    # 与 `_iter_bounded_raw_lines_from_handle` 采用同一记录边界约定：文件末尾没有换行的
    # 那一段只可能来自中断的追加（进程在 os.write 与 fsync 之间退出或断电）。把残段当
    # 记录解码会让整个快照构建失败，而普通读取正常，用户难以自查；这里丢弃，写入端会在
    # 下次追加前截掉它。超限检查仍保留，避免残段绕过单条记录的大小上限。
    if len(pending) > MAX_SNAPSHOT_RECORD_BYTES:
        raise ValueError("会话记录超过冻结快照读取上限")


def _clean_item_fields(payload: dict) -> dict:
    """按普通会话投影的同一规则清理不可信编号字段。"""
    cleaned = dict(payload)
    for field in _ITEM_ID_FIELDS:
        if field in cleaned and not isinstance(cleaned[field], str):
            del cleaned[field]
    if "approval" in cleaned and not isinstance(cleaned["approval"], dict):
        del cleaned["approval"]
    return cleaned


class SnapshotBuilder:
    def __init__(self, path: Path, thread_id: str, snapshot_id: str,
                 cancelled: Callable[[], bool] | None = None) -> None:
        self.path = path
        self.thread_id = thread_id
        self.snapshot_id = snapshot_id
        if cancelled is not None and cancelled():
            raise ValueError("会话快照已因删除或关闭而取消")
        descriptor = open_private_file(path, os.O_RDWR | os.O_EXCL)
        os.close(descriptor)
        if cancelled is not None and cancelled():
            _remove_snapshot_files(path)
            raise ValueError("会话快照已因删除或关闭而取消")
        self.connection = sqlite3.connect(path, isolation_level=None)
        self.connection.execute("PRAGMA journal_mode=OFF")
        self.connection.execute("PRAGMA synchronous=OFF")
        self.connection.execute("PRAGMA cache_size=-256")
        self.connection.execute("PRAGMA temp_store=FILE")
        page_size = self.connection.execute("PRAGMA page_size").fetchone()[0]
        # 留一页余量：达到上限的那次写入由 SQLite 先抛内部错误，事后页数检查
        # 才能读到越界页数并给出可读错误，而不是从 INSERT 处逃逸成 -32603。
        max_pages = MAX_SNAPSHOT_BYTES // page_size + 1
        actual_max_pages = self.connection.execute(f"PRAGMA max_page_count={max_pages}").fetchone()[0]
        if actual_max_pages > max_pages:
            self.connection.close()
            _remove_snapshot_files(path)
            raise ValueError("无法为冻结快照设置磁盘预算")
        self.connection.execute("CREATE TABLE items (ordinal INTEGER PRIMARY KEY, item_id TEXT NOT NULL, payload TEXT NOT NULL)")
        self.connection.execute("CREATE INDEX items_by_id ON items(item_id)")
        self.connection.execute("CREATE TABLE aliases (alias TEXT PRIMARY KEY, ordinal INTEGER NOT NULL)")
        self.connection.execute("CREATE TABLE edits (item_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL, excluded INTEGER NOT NULL)")
        self.connection.execute("CREATE TABLE queue_items (queue_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)")
        self.connection.execute("CREATE INDEX queue_items_order ON queue_items(ordinal)")
        self.connection.execute("CREATE INDEX queue_items_status_order ON queue_items(status, ordinal)")
        self.count = 0
        self.item_bytes = 0
        self.queue_count = 0

    def _alias(self, item_id: str) -> int | None:
        row = self.connection.execute("SELECT ordinal FROM aliases WHERE alias=?", (item_id,)).fetchone()
        return int(row[0]) if row else None

    def _read_item(self, ordinal: int) -> dict:
        row = self.connection.execute("SELECT payload FROM items WHERE ordinal=?", (ordinal,)).fetchone()
        if row is None:
            raise ValueError("冻结快照索引不一致")
        return _decode_item(row[0])

    def _write_item(self, ordinal: int, item: dict, *, is_new: bool, previous_size: int = 0) -> None:
        encoded = json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        size = len(encoded.encode("utf-8"))
        self.item_bytes += size - previous_size
        if self.item_bytes > MAX_SNAPSHOT_ITEM_BYTES:
            raise ValueError("冻结会话超过快照条目存储上限")
        if is_new:
            self.connection.execute("INSERT INTO items(ordinal,item_id,payload) VALUES(?,?,?)",
                                     (ordinal, item["id"], encoded))
            self.count += 1
        else:
            self.connection.execute("UPDATE items SET payload=? WHERE ordinal=?", (encoded, ordinal))

    def _entry(self, entry: dict) -> None:
        entry_type = entry.get("type")
        entry_id = _record_id(entry.get("id")) or ""
        payload = entry.get("payload")
        if entry_type == "item":
            if not isinstance(payload, dict) or not entry_id:
                return
            # 与普通投影同序：先保存修订目标，再清理本条载荷；合并后再清理会误删
            # 被修订条目中原本合法的编号字段与 approval。
            target_id = _record_id(payload.get("revises")) or ""
            payload = _clean_item_fields(payload)
            if not target_id and payload.get("kind") == "toolCall" and payload.get("status") != "running":
                parent_id = _record_id(entry.get("parentId")) or ""
                parent_ordinal = self._alias(parent_id) if parent_id else None
                if parent_ordinal is not None and self._read_item(parent_ordinal).get("kind") == "toolCall":
                    target_id = parent_id
            ordinal = self._alias(target_id) if target_id else None
            if ordinal is not None:
                current = self._read_item(ordinal)
                previous_size = len(json.dumps(current, ensure_ascii=False, allow_nan=False,
                                                separators=(",", ":")).encode("utf-8"))
                merged = {**current, **payload, "id": current["id"], "threadId": self.thread_id}
                self._write_item(ordinal, merged, is_new=False, previous_size=previous_size)
            else:
                if self._alias(entry_id) is not None:
                    # 与 `_project_items` 一致：同一编号的顶层条目重复出现（外部改写或
                    # 异常写入）时保留先出现的记录，跳过后续记录；否则分页会返回两条
                    # 同 id 条目，而 `item()` 只取第一行，列表与内容读取落到不同修订。
                    return
                ordinal = self.count
                merged = {**payload, "id": entry_id, "threadId": self.thread_id}
                self._write_item(ordinal, merged, is_new=True)
            self.connection.execute("INSERT INTO aliases(alias,ordinal) VALUES(?,?) "
                                    "ON CONFLICT(alias) DO UPDATE SET ordinal=excluded.ordinal",
                                    (entry_id, ordinal))
        elif entry_type == "context_edit":
            # 展示快照与实时读取共用宽松契约：损坏的编辑记录跳过，目标按原文保留。
            # 严格校验只用于构建模型上下文；整次快照构建失败会让 thread/read
            # （snapshot）、thread/resume 与条目分页一起返回 -32602，用户无法读取历史。
            if (not isinstance(payload, dict) or set(payload) != {"targetItemId", "replacementText"}
                    or not isinstance(payload.get("targetItemId"), str)
                    or self._alias(payload["targetItemId"]) is None):
                return
            replacement = payload["replacementText"]
            if (replacement is not None and not isinstance(replacement, str)):
                return
            if (isinstance(replacement, str) and
                    (not replacement.strip() or len(replacement) > _CONTEXT_EDIT_MAX_CHARS
                     or len(replacement.encode("utf-8")) > _CONTEXT_EDIT_MAX_BYTES)):
                return
            self.connection.execute("INSERT INTO edits(item_id,entry_id,excluded) VALUES(?,?,?) "
                                    "ON CONFLICT(item_id) DO UPDATE SET entry_id=excluded.entry_id,excluded=excluded.excluded",
                                    (payload["targetItemId"], entry_id, int(replacement is None)))
        elif entry_type == "queue":
            # 与运行时队列读取同一契约：结构不完整的记录跳过，不让整次快照构建失败。
            record = queue_record(payload)
            if record is None:
                return
            encoded = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            # 队列 payload 与条目共用同一份内容存储预算：此前只统计 items 表，
            # 大量或超长的队列记录可以绕过条目上限，直到页数上限才失败。
            previous = self.connection.execute(
                "SELECT payload FROM queue_items WHERE queue_id=?", (record["id"],)).fetchone()
            previous_size = len(previous[0].encode("utf-8")) if previous and isinstance(previous[0], str) else 0
            self.item_bytes += len(encoded.encode("utf-8")) - previous_size
            if self.item_bytes > MAX_SNAPSHOT_ITEM_BYTES:
                raise ValueError("冻结会话超过快照条目存储上限")
            ordinal = self.queue_count
            self.queue_count += 1
            self.connection.execute("""INSERT INTO queue_items(queue_id,ordinal,status,payload)
                VALUES(?,?,?,?) ON CONFLICT(queue_id) DO UPDATE SET status=excluded.status,payload=excluded.payload""",
                (record["id"], ordinal, record["status"], encoded))

    def build(self, source: BinaryIO, size: int, live: dict[str, dict], cancelled,
              keep_ids: frozenset[str] | None = None) -> int:
        try:
            if cancelled():
                raise ValueError("会话快照已因删除或关闭而取消")
            if size > MAX_SNAPSHOT_SOURCE_BYTES:
                raise ValueError("会话文件超过冻结快照读取上限")
            self.connection.execute("BEGIN IMMEDIATE")
            line_count = 0
            for raw in _lines(source, size):
                line_count += 1
                if line_count % 128 == 0 and cancelled():
                    raise ValueError("会话快照已因删除或关闭而取消")
                if not raw.strip():
                    continue
                entry = _decode_session_record(raw, line_number=line_count)
                if entry is None:
                    continue
                if keep_ids is not None and entry.get("id") not in keep_ids:
                    # Branch view: records outside the frozen leaf projection never enter the snapshot.
                    continue
                self._entry(entry)
                pages = self.connection.execute("PRAGMA page_count").fetchone()[0]
                page_size = self.connection.execute("PRAGMA page_size").fetchone()[0]
                if pages * page_size > MAX_SNAPSHOT_BYTES:
                    raise ValueError("冻结会话超过快照磁盘预算")
            for item_id, delta in live.items():
                ordinal = self._alias(item_id)
                if ordinal is None or not isinstance(delta, dict):
                    continue
                item = self._read_item(ordinal)
                if item.get("status") == "running":
                    previous_size = len(json.dumps(item, ensure_ascii=False, allow_nan=False,
                                                   separators=(",", ":")).encode("utf-8"))
                    self._write_item(ordinal, {**item, **delta}, is_new=False, previous_size=previous_size)
            dangling_edit = self.connection.execute("""SELECT edits.item_id FROM edits
                LEFT JOIN items ON items.item_id=edits.item_id WHERE items.item_id IS NULL LIMIT 1""").fetchone()
            if dangling_edit is not None:
                raise ValueError("会话上下文编辑引用了不存在的条目；已停止生成模型上下文")
            if cancelled():
                raise ValueError("会话快照已因删除或关闭而取消")
            self.connection.commit()
            self.connection.close()
            self.connection = None
            restrict_private_file(self.path)
            size_on_disk = self.path.stat().st_size
            if size_on_disk > MAX_SNAPSHOT_BYTES:
                raise ValueError("冻结会话超过快照磁盘预算")
            return size_on_disk
        except sqlite3.OperationalError:
            # 触达 `max_page_count` 时 SQLite 在 INSERT 处先抛内部错误，早于事后页数
            # 检查；与预算检查同一语义，转为可读提示，不让 RPC 层返回 -32603。
            if self.connection is not None:
                self.connection.close()
                self.connection = None
            _remove_snapshot_files(self.path)
            raise ValueError("冻结快照写入失败；会话可能超过快照磁盘预算，请重新打开会话") from None
        except BaseException:
            if self.connection is not None:
                self.connection.close()
                self.connection = None
            _remove_snapshot_files(self.path)
            raise


def _remove_snapshot_files(path: Path) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def _ensure_queue_status(connection: sqlite3.Connection) -> None:
    """旧快照迁移：新增 status 列并只回填一次有效记录的状态。"""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(queue_items)").fetchall()}
    if "status" in columns:
        return
    connection.execute("ALTER TABLE queue_items ADD COLUMN status TEXT")
    updates: list[tuple[str, str]] = []
    for queue_id, payload in connection.execute("SELECT queue_id,payload FROM queue_items").fetchall():
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError, RecursionError):
            continue
        record = queue_record(decoded)
        if record is not None:
            updates.append((record["status"], queue_id))
    if updates:
        connection.executemany("UPDATE queue_items SET status=? WHERE queue_id=?", updates)
    connection.execute("CREATE INDEX IF NOT EXISTS queue_items_status_order ON queue_items(status, ordinal)")
    connection.commit()


def _latest_queue_rows(connection: sqlite3.Connection, statuses: tuple[str, ...], limit: int,
                       counts: dict[str, int]) -> tuple[list[tuple[int, dict]], int]:
    """按已索引的 status 取指定类别最近的有效记录，单行只解码一次；坏行计入 skipped。"""
    placeholders = ",".join("?" for _ in statuses)
    cursor = connection.execute(
        f"SELECT ordinal,status,payload FROM queue_items WHERE status IN ({placeholders}) ORDER BY ordinal DESC",
        statuses)
    rows: list[tuple[int, dict]] = []
    skipped = 0
    try:
        while len(rows) < limit:
            batch = cursor.fetchmany(max(limit, 64))
            if not batch:
                break
            for ordinal, stored_status, payload in batch:
                try:
                    decoded = json.loads(payload)
                except (TypeError, ValueError, RecursionError):
                    record = None
                else:
                    record = queue_record(decoded)
                if record is None or record.get("status") != stored_status:
                    skipped += 1
                    if stored_status in counts:
                        counts[stored_status] = max(0, counts[stored_status] - 1)
                    continue
                rows.append((ordinal, record))
                if len(rows) >= limit:
                    break
    finally:
        cursor.close()
    return rows, skipped


class SnapshotStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).absolute() / "resume-snapshots"
        ensure_private_directory(self.root)
        for path in self.root.iterdir():
            if path.name.endswith((".sqlite", ".building", ".sqlite-journal", ".building-journal",
                                   ".sqlite-wal", ".building-wal", ".sqlite-shm", ".building-shm")):
                if path.is_file():
                    restrict_private_file(path)
                    path.unlink(missing_ok=True)
        self._lock = threading.RLock()
        self._snapshots: dict[str, tuple[str, Path, float, int, int]] = {}
        # snapshotId -> (view, leaf record id frozen with it); "log" snapshots ignore the leaf.
        self._bindings: dict[str, tuple[str, str | None]] = {}
        # Latest leaf record id announced per thread since start, and bounded tombstones of
        # branch snapshots invalidated by a leaf move (snapshotId -> (threadId, expiry)).
        self._current_leaf: dict[str, str | None] = {}
        self._stale: dict[str, tuple[str, float]] = {}
        self._active_builds = 0
        self._builds_by_thread: dict[str, set[SnapshotBuild]] = {}
        self._closed = False
        self._closed_event = threading.Event()
        self._active_builds_event = threading.Event()
        self._builds_drained = threading.Event()
        self._builds_drained.set()
        self._lifecycle_lock = threading.Lock()
        self._close_pending = False
        self._close_cleaned = False
        self._cleanup_worker: threading.Thread | None = None
        self.on_idle: Callable[[], None] | None = None

    def begin_build(self, thread_id: str) -> SnapshotBuild:
        with self._lock:
            if self._closed_event.is_set():
                raise ValueError("冻结快照存储已关闭")
            if self._active_builds >= 2:
                raise ValueError("冻结快照构建已达到并发上限，请稍后重试")
            build = SnapshotBuild(thread_id)
            self._builds_by_thread.setdefault(thread_id, set()).add(build)
            if self._active_builds == 0:
                self._builds_drained.clear()
            self._active_builds += 1
            with self._lifecycle_lock:
                self._active_builds_event.set()
            return build

    def cancel_build(self, build: SnapshotBuild) -> None:
        with self._lock:
            if build.started and not build.released:
                build.invalidated = True
                return
            finalized = self._release_build_locked(build)
        self._complete_build(build, finalized)

    def _finish_build(self, build: SnapshotBuild) -> None:
        with self._lock:
            finalized = self._release_build_locked(build)
        self._complete_build(build, finalized)

    def _complete_build(self, build: SnapshotBuild, finalized: bool) -> None:
        build.done.set()
        if finalized:
            self._notify_idle()

    def _release_build_locked(self, build: SnapshotBuild) -> bool:
        if build.released:
            return False
        build.released = True
        builds = self._builds_by_thread.get(build.thread_id)
        if builds is not None:
            builds.discard(build)
            if not builds:
                self._builds_by_thread.pop(build.thread_id, None)
        self._active_builds -= 1
        if self._active_builds == 0:
            self._builds_drained.set()
            if self._closed_event.is_set():
                self._cleanup_closed_locked()
                return True
            with self._lifecycle_lock:
                if not self._close_pending:
                    self._active_builds_event.clear()
        return False

    def _notify_idle(self) -> None:
        if self.on_idle is not None:
            self.on_idle()

    @property
    def closed(self) -> bool:
        return self._closed_event.is_set()

    def has_active_builds(self) -> bool:
        return self._active_builds_event.is_set()

    def _cleanup_closed_locked(self) -> bool:
        if self._close_cleaned or self._active_builds:
            return False
        for _, path, _, _, _ in self._snapshots.values():
            _remove_snapshot_files(path)
        self._snapshots.clear()
        self._bindings.clear()
        self._stale.clear()
        for pattern in (".*.building", ".*.building-journal", ".*.building-wal", ".*.building-shm",
                        "*.sqlite", "*.sqlite-journal", "*.sqlite-wal", "*.sqlite-shm"):
            for path in self.root.glob(pattern):
                path.unlink(missing_ok=True)
        with self._lifecycle_lock:
            self._close_cleaned = True
            self._close_pending = False
            self._active_builds_event.clear()
        return True

    def _prune_locked(self, now: float) -> None:
        for key in [key for key, value in self._stale.items() if value[1] <= now]:
            self._stale.pop(key, None)
        expired = [key for key, value in self._snapshots.items() if value[2] <= now]
        for key in expired:
            _, path, _, _, _ = self._snapshots.pop(key)
            self._bindings.pop(key, None)
            _remove_snapshot_files(path)
        while len(self._snapshots) > MAX_SNAPSHOTS or sum(value[4] for value in self._snapshots.values()) > MAX_SNAPSHOT_CACHE_BYTES:
            key = next(iter(self._snapshots))
            _, path, _, _, _ = self._snapshots.pop(key)
            self._bindings.pop(key, None)
            _remove_snapshot_files(path)

    def create(self, build: SnapshotBuild, snapshot_id: str, source: BinaryIO, size: int,
               live: dict[str, dict], *, keep_ids: frozenset[str] | None = None,
               view: str = "log", leaf_entry_id: str | None = None) -> tuple[int, int]:
        if build.released:
            raise ValueError("冻结快照构建已结束")
        thread_id = build.thread_id
        building = self.root / f".{snapshot_id}.{uuid.uuid4().hex}.building"
        final = self.root / f"{snapshot_id}.sqlite"
        try:
            with self._lock:
                if self._closed_event.is_set() or build.invalidated or build.released:
                    raise ValueError("会话快照已因删除或关闭而取消")
                build.started = True
                builder = SnapshotBuilder(building, thread_id, snapshot_id,
                                          cancelled=lambda: self._build_cancelled(build))
            builder.build(source, size, live, lambda: self._build_cancelled(build), keep_ids)
            count = builder.count
            with self._lock:
                if self._closed_event.is_set() or build.invalidated or build.released:
                    raise ValueError("会话快照已因删除或关闭而取消")
            os.replace(building, final)
            restrict_private_file(final)
            # `os.replace` 只让新名称对运行中进程可见；目录项尚未落盘时，成功回执后
            # 掉电会让缓存指向不存在的快照文件。发布后立即同步父目录。
            _fsync_directory(self.root)
            disk_size = final.stat().st_size
            if disk_size > MAX_SNAPSHOT_BYTES:
                raise ValueError("冻结会话超过快照磁盘预算")
            with self._lock:
                if self._closed_event.is_set() or build.invalidated or build.released:
                    raise ValueError("会话快照已因删除或关闭而取消")
                if (view == "branch" and thread_id in self._current_leaf
                        and self._current_leaf[thread_id] != leaf_entry_id):
                    raise snapshot_leaf_changed(snapshot_id)
                self._prune_locked(time.monotonic())
                while self._snapshots and (
                        len(self._snapshots) >= MAX_SNAPSHOTS
                        or sum(value[4] for value in self._snapshots.values()) + disk_size > MAX_SNAPSHOT_CACHE_BYTES):
                    key = next(iter(self._snapshots))
                    _, path, _, _, _ = self._snapshots.pop(key)
                    self._bindings.pop(key, None)
                    path.unlink(missing_ok=True)
                self._snapshots[snapshot_id] = (thread_id, final, time.monotonic() + SNAPSHOT_TTL_SECONDS,
                                                count, disk_size)
                self._bindings[snapshot_id] = (view, leaf_entry_id)
            return count, disk_size
        except BaseException:
            _remove_snapshot_files(building)
            _remove_snapshot_files(final)
            raise
        finally:
            self._finish_build(build)

    def _build_cancelled(self, build: SnapshotBuild) -> bool:
        with self._lock:
            return (self._closed_event.is_set() or build.invalidated
                    or build.released)

    def metadata(self, snapshot_id: str, thread_id: str) -> tuple[Path, int]:
        with self._lock:
            # 与 page/item/edit_state/queue 共用校验：分支叶变动后的快照必须报同一
            # 可读错误，不能只有元数据仍把它当作当前快照。
            return self._metadata_locked(snapshot_id, thread_id)

    def page(self, snapshot_id: str, thread_id: str, offset: int, limit: int,
             max_payload_bytes: int = 2 * 1024 * 1024, *,
             view: str = "log") -> tuple[list[tuple[dict, dict | None]], int]:
        with self._lock:
            path, count = self._metadata_locked(snapshot_id, thread_id)
            bound_view = self._bindings.get(snapshot_id, ("log", None))[0]
            if bound_view != view:
                raise snapshot_view_mismatch(snapshot_id, bound_view)
            if offset > count:
                raise ValueError("条目分页游标超出结果范围")
            connection = _connect(path)
            try:
                connection.execute("PRAGMA cache_size=-256")
                rows = connection.execute("""SELECT items.payload,edits.entry_id,edits.excluded
                    FROM items LEFT JOIN edits ON edits.item_id=items.item_id
                    WHERE items.ordinal>=? ORDER BY items.ordinal LIMIT ?""", (offset, limit))
                result = []
                payload_bytes = 0
                for row in rows:
                    payload = row[0]
                    if not isinstance(payload, str):
                        raise ValueError("会话快照已损坏；请重新打开会话")
                    payload_bytes += len(payload.encode("utf-8"))
                    if result and payload_bytes > max_payload_bytes:
                        break
                    # 编辑状态列与条目一样来自持久库：entry_id 必须是字符串，允许空串
                    # （与 context_edit_states 一致）；excluded 必须是 0 / 1。损坏行按
                    # 「没有编辑状态」处理，条目照常返回，不让 BLOB 标识影响编码。
                    edit = None
                    if isinstance(row[1], str) and type(row[2]) is int and row[2] in (0, 1):
                        edit = {"entryId": row[1], "excluded": row[2] == 1}
                    result.append((_require_item_id(_decode_item(payload)), edit))
            finally:
                connection.close()
            return result, count

    def item(self, snapshot_id: str, thread_id: str, item_id: str) -> dict | None:
        with self._lock:
            path, _ = self._metadata_locked(snapshot_id, thread_id)
            connection = _connect(path)
            try:
                connection.execute("PRAGMA cache_size=-256")
                row = connection.execute("SELECT payload FROM items WHERE item_id=?", (item_id,)).fetchone()
            finally:
                connection.close()
            return _require_item_id(_decode_item(row[0])) if row else None

    def edit_state(self, snapshot_id: str, thread_id: str, item_id: str) -> dict | None:
        with self._lock:
            path, _ = self._metadata_locked(snapshot_id, thread_id)
            connection = _connect(path)
            try:
                row = connection.execute("SELECT entry_id,excluded FROM edits WHERE item_id=?", (item_id,)).fetchone()
            finally:
                connection.close()
            # 与 page() 同一契约：标识或排除标记损坏时按「没有编辑状态」处理。
            if (not row or not isinstance(row[0], str)
                    or type(row[1]) is not int or row[1] not in (0, 1)):
                return None
            return {"entryId": row[0], "excluded": row[1] == 1}

    def queue(self, snapshot_id: str, thread_id: str) -> dict:
        """Bounded queue projection; terminal history is windowed, not truncated by bytes."""
        with self._lock:
            path, _ = self._metadata_locked(snapshot_id, thread_id)
            connection = _connect(path)
            try:
                connection.execute("PRAGMA cache_size=-256")
                _ensure_queue_status(connection)
                counts = {status: 0 for status in QUEUE_STATUSES}
                skipped = 0
                for status, count in connection.execute(
                        "SELECT status, COUNT(*) FROM queue_items GROUP BY status").fetchall():
                    if status in counts:
                        counts[status] += int(count)
                    else:
                        skipped += int(count)
                pending_rows, pending_skipped = _latest_queue_rows(
                    connection, ("queued", "delivering"), MAX_QUEUE_VIEW_ITEMS, counts)
                paused_rows, paused_skipped = _latest_queue_rows(
                    connection, ("paused",), MAX_QUEUE_VIEW_ITEMS, counts)
                terminal_rows, terminal_skipped = _latest_queue_rows(
                    connection, tuple(sorted(TERMINAL_QUEUE_STATUSES)),
                    MAX_QUEUE_VIEW_TERMINAL_ITEMS, counts)
                skipped += pending_skipped + paused_skipped + terminal_skipped
                # 与运行时投影同一优先顺序：暂停占位，随后待处理，最后终结窗口。
                pending_rows.sort(key=lambda row: row[0])
                paused_rows.sort(key=lambda row: row[0])
                terminal_rows.sort(key=lambda row: row[0])
                kept_paused = paused_rows[-MAX_QUEUE_VIEW_ITEMS:]
                pending_room = max(0, MAX_QUEUE_VIEW_ITEMS - len(kept_paused))
                kept_pending = pending_rows[-pending_room:] if pending_room else []
                terminal_room = max(0, min(MAX_QUEUE_VIEW_TERMINAL_ITEMS,
                                           MAX_QUEUE_VIEW_ITEMS - len(kept_pending) - len(kept_paused)))
                kept_terminal = terminal_rows[-terminal_room:] if terminal_room else []
                selected = sorted((*kept_pending, *kept_paused, *kept_terminal),
                                  key=lambda row: row[0])
                total = sum(counts.values())
                active = sum(counts[status] for status in ACTIVE_QUEUE_STATUSES)
                status_counts = {status: counts[status] for status in ("queued", "delivering", "paused")}
                # 选中行解码结果直接复用，不再按 payload 二次 json.loads。
                return project_queue([record for _, record in selected], total_items=total,
                                     active_items=active, counts=status_counts,
                                     skipped_items=skipped)
            finally:
                connection.close()

    def _metadata_locked(self, snapshot_id: str, thread_id: str) -> tuple[Path, int]:
        self._prune_locked(time.monotonic())
        stale = self._stale.get(snapshot_id)
        if stale is not None and stale[0] == thread_id:
            raise snapshot_leaf_changed(snapshot_id)
        value = self._snapshots.get(snapshot_id)
        if value is None or value[0] != thread_id:
            raise ValueError("会话快照已过期；请重新 resume")
        return value[1], value[3]

    def delete_snapshot(self, snapshot_id: str) -> None:
        with self._lock:
            value = self._snapshots.pop(snapshot_id, None)
            self._bindings.pop(snapshot_id, None)
            if value is not None:
                _remove_snapshot_files(value[1])

    def invalidate_branch(self, thread_id: str, leaf_entry_id: str | None) -> list[str]:
        """Record the thread's new leaf; branch snapshots frozen at another leaf become stale.

        Stale snapshots are removed from disk but keep a bounded tombstone until
        their TTL, so later pages and content reads fail with the same
        SNAPSHOT_LEAF_CHANGED code instead of a generic expiry.  In-flight branch
        builds compare against the recorded leaf when they register.
        """
        with self._lock:
            self._current_leaf[thread_id] = leaf_entry_id
            now = time.monotonic()
            stale = []
            for key, value in list(self._snapshots.items()):
                view, leaf = self._bindings.get(key, ("log", None))
                if value[0] != thread_id or view != "branch" or leaf == leaf_entry_id:
                    continue
                self._snapshots.pop(key, None)
                self._bindings.pop(key, None)
                _remove_snapshot_files(value[1])
                self._stale[key] = (thread_id, max(value[2], now + 1))
                stale.append(key)
            while len(self._stale) > MAX_STALE_SNAPSHOTS:
                self._stale.pop(next(iter(self._stale)))
            return stale

    def delete_thread(self, thread_id: str) -> None:
        with self._lock:
            for build in self._builds_by_thread.get(thread_id, ()):
                build.invalidated = True
            self._current_leaf.pop(thread_id, None)
            for key, value in list(self._stale.items()):
                if value[0] == thread_id:
                    self._stale.pop(key, None)
            for key, value in list(self._snapshots.items()):
                if value[0] == thread_id:
                    self._snapshots.pop(key, None)
                    self._bindings.pop(key, None)
                    _remove_snapshot_files(value[1])

    def _acquire_lock_until(self, deadline: float | None) -> bool:
        if deadline is None:
            self._lock.acquire()
            return True
        return self._lock.acquire(timeout=max(0.0, deadline - time.monotonic()))

    def _ensure_cleanup_worker(self) -> None:
        with self._lifecycle_lock:
            if self._close_cleaned:
                return
            worker = self._cleanup_worker
            if worker is not None and worker.is_alive():
                return
            worker = threading.Thread(target=self._run_deferred_cleanup,
                                      name="snapshot-close-cleanup", daemon=True)
            self._cleanup_worker = worker
            try:
                worker.start()
            except Exception:
                if worker.ident is None:
                    self._cleanup_worker = None
                    raise

    def _run_deferred_cleanup(self) -> None:
        cleaned = False
        try:
            while True:
                self._builds_drained.wait()
                with self._lock:
                    if self._close_cleaned:
                        return
                    if self._active_builds == 0:
                        cleaned = self._cleanup_closed_locked()
                        break
        finally:
            with self._lifecycle_lock:
                if self._cleanup_worker is threading.current_thread():
                    self._cleanup_worker = None
        if cleaned:
            self._notify_idle()

    def close(self, *, deadline: float | None = None) -> None:
        with self._lifecycle_lock:
            if not self._close_cleaned:
                self._close_pending = True
                self._active_builds_event.set()
            self._closed_event.set()
        self._closed = True
        if not self._acquire_lock_until(deadline):
            self._ensure_cleanup_worker()
            return
        try:
            active = [build for builds in self._builds_by_thread.values() for build in builds]
            for build in active:
                build.invalidated = True
            if not active:
                self._cleanup_closed_locked()
                return
        finally:
            self._lock.release()
        for build in active:
            timeout = None if deadline is None else max(0.0, deadline - time.monotonic())
            build.done.wait(timeout)
        if not self._acquire_lock_until(deadline):
            self._ensure_cleanup_worker()
            return
        try:
            self._cleanup_closed_locked()
        finally:
            self._lock.release()
