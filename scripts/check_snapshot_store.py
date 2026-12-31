#!/usr/bin/env python3
"""核对冻结快照存储的预算、发布顺序与宽容读取边界。

snapshot_store.py 把会话投影写入私有 SQLite 快照：记录、条目、源文件与缓存各有
上限，构建在临时文件完成后才原子发布并同步目录，读取对损坏行宽容降级。任一预算
或顺序被删改都不会触发构建失败，因此静态固定；随后用临时目录、内存源与合成
SQLite 实际执行解码、投影、分页与生命周期。
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/snapshot_store.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.rpc import RpcError  # noqa: E402
from boss_harness.snapshot_store import (  # noqa: E402
    MAX_SNAPSHOT_RECORD_BYTES,
    SnapshotBuilder,
    SnapshotStore,
    _clean_item_fields,
    _decode_item,
    _decode_text,
    _lines,
    _require_item_id,
    read_projection_entries,
    read_source_entries,
)

CONSTANT_FRAGMENTS = (
    "MAX_SNAPSHOT_RECORD_BYTES = MAX_SESSION_LINE_BYTES\n",
    "MAX_SNAPSHOT_SOURCE_BYTES = 1024 * 1024 * 1024\n",
    "MAX_SNAPSHOT_ITEM_BYTES = 128 * 1024 * 1024\n",
    "MAX_SNAPSHOT_BYTES = 256 * 1024 * 1024\n",
    "MAX_SNAPSHOT_CACHE_BYTES = 512 * 1024 * 1024\n",
    "MAX_SNAPSHOTS = 16\n",
    "SNAPSHOT_TTL_SECONDS = 120\n",
    "MAX_STALE_SNAPSHOTS = 64\n",
    "_CONTEXT_EDIT_MAX_CHARS = 32_000\n",
    "_CONTEXT_EDIT_MAX_BYTES = 128 * 1024\n",
)
DECODE_FRAGMENTS = (
    # 快照库可被外部改写：非法 UTF-8 降级而不是让分页变成内部错误。
    'return raw.decode("utf-8", "replace")',
    "connection.text_factory = _decode_text",
    "if not isinstance(payload, str):",
    'raise ValueError("会话快照已损坏；请重新打开会话")',
    "except (TypeError, ValueError, RecursionError):",
    "raise ValueError(\"会话快照已损坏；请重新打开会话\") from None",
    "if not isinstance(item, dict):",
    "if not isinstance(item.get(\"id\"), str) or not item[\"id\"]:",
)
LINE_FRAGMENTS = (
    "chunk = source.read(min(64 * 1024, remaining))",
    "if len(pending) > MAX_SNAPSHOT_RECORD_BYTES:",
    'raise ValueError("会话记录超过冻结快照读取上限")',
    "yield bytes(pending)",
)
READ_FRAGMENTS = (
    "if size > maximum:",
    'raise ValueError("会话文件超过冻结快照读取上限")',
    "source.seek(0)",
    "finally:\n        source.seek(0)",
)
CLEAN_FRAGMENTS = (
    "cleaned = dict(payload)",
    "del cleaned[field]",
    'del cleaned["approval"]',
)
PROJECTION_FRAGMENTS = (
    "_PROJECTION_PAYLOAD_KEYS = {",
    '"model_attempt": ("turnId",),',
    "keys = _PROJECTION_PAYLOAD_KEYS.get(kind, ())",
    "reduced = {key: payload[key] for key in keys if key in payload}",
)
BUILDER_FRAGMENTS = (
    "cancelled: Callable[[], bool] | None = None",
    "if cancelled is not None and cancelled():\n            raise ValueError(\"会话快照已因删除或关闭而取消\")",
    "descriptor = open_private_file(path, os.O_RDWR | os.O_EXCL)",
    "os.close(descriptor)",
    'self.connection.execute("PRAGMA journal_mode=OFF")',
    'self.connection.execute("PRAGMA synchronous=OFF")',
    'self.connection.execute("PRAGMA cache_size=-256")',
    'self.connection.execute("PRAGMA temp_store=FILE")',
    # 预算换算留一页余量：超限由 SQLite 先抛内部错误，事后再给出可读说明。
    "max_pages = MAX_SNAPSHOT_BYTES // page_size + 1",
    "self.connection.execute(f\"PRAGMA max_page_count={max_pages}\")",
    "if actual_max_pages > max_pages:",
    'raise ValueError("无法为冻结快照设置磁盘预算")',
    'CREATE TABLE items (ordinal INTEGER PRIMARY KEY, item_id TEXT NOT NULL, payload TEXT NOT NULL)',
    "CREATE INDEX items_by_id ON items(item_id)",
    'CREATE TABLE aliases (alias TEXT PRIMARY KEY, ordinal INTEGER NOT NULL)',
    'CREATE TABLE edits (item_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL, excluded INTEGER NOT NULL)',
    'CREATE TABLE queue_items (queue_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)',
    "CREATE INDEX queue_items_order ON queue_items(ordinal)",
    "CREATE INDEX queue_items_status_order ON queue_items(status, ordinal)",
)
WRITE_FRAGMENTS = (
    "encoded = json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(\",\", \":\"))",
    "size = len(encoded.encode(\"utf-8\"))",
    "self.item_bytes += size - previous_size",
    "if self.item_bytes > MAX_SNAPSHOT_ITEM_BYTES:",
    'raise ValueError("冻结会话超过快照条目存储上限")',
    "INSERT INTO items(ordinal,item_id,payload) VALUES(?,?,?)",
    "UPDATE items SET payload=? WHERE ordinal=?",
)
ENTRY_FRAGMENTS = (
    # 先保存修订目标再清理本条载荷：合并后再清理会误删合法编号。
    'target_id = _record_id(payload.get("revises")) or ""',
    "payload = _clean_item_fields(payload)",
    "if self._alias(entry_id) is not None:",
    "ordinal = self.count",
    'merged = {**payload, "id": entry_id, "threadId": self.thread_id}',
    "ON CONFLICT(alias) DO UPDATE SET ordinal=excluded.ordinal",
    # 上下文编辑与队列记录沿用宽松契约：损坏条目跳过，不让整次构建失败。
    'set(payload) != {"targetItemId", "replacementText"}',
    "len(replacement) > _CONTEXT_EDIT_MAX_CHARS",
    'len(replacement.encode("utf-8")) > _CONTEXT_EDIT_MAX_BYTES',
    "record = queue_record(payload)",
    'self.item_bytes += len(encoded.encode("utf-8")) - previous_size',
    "INSERT INTO queue_items(queue_id,ordinal,status,payload)",
    "ON CONFLICT(queue_id) DO UPDATE SET status=excluded.status,payload=excluded.payload",
    '(record["id"], ordinal, record["status"], encoded)',
)
BUILD_FRAGMENTS = (
    "self.connection.execute(\"BEGIN IMMEDIATE\")",
    "if line_count % 128 == 0 and cancelled():",
    'raise ValueError("会话快照已因删除或关闭而取消")',
    "if keep_ids is not None and entry.get(\"id\") not in keep_ids:",
    "if pages * page_size > MAX_SNAPSHOT_BYTES:",
    'raise ValueError("冻结会话超过快照磁盘预算")',
    "for item_id, delta in live.items():",
    'if item.get("status") == "running":',
    "dangling_edit = self.connection.execute",
    "if dangling_edit is not None:",
    'raise ValueError("会话上下文编辑引用了不存在的条目；已停止生成模型上下文")',
    "self.connection.commit()",
    "self.connection.close()",
    "self.connection = None",
    "restrict_private_file(self.path)",
    "size_on_disk = self.path.stat().st_size",
    "if size_on_disk > MAX_SNAPSHOT_BYTES:",
    "return size_on_disk",
    "except sqlite3.OperationalError:",
    "_remove_snapshot_files(self.path)",
    'raise ValueError("冻结快照写入失败；会话可能超过快照磁盘预算，请重新打开会话") from None',
    "except BaseException:",
)
REMOVE_FRAGMENTS = (
    'for suffix in ("", "-journal", "-wal", "-shm"):',
    "Path(str(path) + suffix).unlink(missing_ok=True)",
)
STORE_FRAGMENTS = (
    'self.root = Path(root).absolute() / "resume-snapshots"',
    "ensure_private_directory(self.root)",
    "for path in self.root.iterdir():",
    'path.name.endswith((".sqlite", ".building", ".sqlite-journal", ".building-journal",',
    "self._lock = threading.RLock()",
    "self._snapshots: dict[str, tuple[str, Path, float, int, int]] = {}",
    "self._bindings: dict[str, tuple[str, str | None]] = {}",
    "self._current_leaf: dict[str, str | None] = {}",
    "self._stale: dict[str, tuple[str, float]] = {}",
    "self._active_builds = 0",
    "self._builds_by_thread: dict[str, set[SnapshotBuild]] = {}",
    "self._closed = False",
    "self._closed_event = threading.Event()",
    "self._active_builds_event = threading.Event()",
    "self._builds_drained = threading.Event()",
    "self._builds_drained.set()",
    "self._lifecycle_lock = threading.Lock()",
    "self._close_pending = False",
    "self._close_cleaned = False",
    "self._cleanup_worker: threading.Thread | None = None",
    "self.on_idle: Callable[[], None] | None = None",
)
BEGIN_FRAGMENTS = (
    'raise ValueError("冻结快照存储已关闭")',
    "if self._active_builds >= 2:",
    'raise ValueError("冻结快照构建已达到并发上限，请稍后重试")',
    "self._builds_by_thread.setdefault(thread_id, set()).add(build)",
    "if self._active_builds == 0:\n                self._builds_drained.clear()",
    "self._active_builds += 1",
    "with self._lifecycle_lock:\n                self._active_builds_event.set()",
)
BUILD_STATE_FRAGMENTS = (
    '__slots__ = ("thread_id", "invalidated", "released", "started", "done")',
    "self.started = False",
    "self.done = threading.Event()",
)
CANCEL_FRAGMENTS = (
    "def cancel_build(self, build: SnapshotBuild) -> None:",
    "if build.started and not build.released:\n                build.invalidated = True\n                return",
    "finalized = self._release_build_locked(build)",
    "self._complete_build(build, finalized)",
)
RELEASE_FRAGMENTS = (
    "def _finish_build(self, build: SnapshotBuild) -> None:",
    "finalized = self._release_build_locked(build)",
    "self._complete_build(build, finalized)",
    "def _complete_build(self, build: SnapshotBuild, finalized: bool) -> None:",
    "build.done.set()",
    "if finalized:\n            self._notify_idle()",
    "if build.released:",
    "build.released = True",
    "builds.discard(build)",
    "self._builds_by_thread.pop(build.thread_id, None)",
    "self._active_builds -= 1",
    "self._builds_drained.set()",
    "if self._closed_event.is_set():",
    "self._cleanup_closed_locked()",
    "return True",
    "with self._lifecycle_lock:",
    "if not self._close_pending:",
    "self._active_builds_event.clear()",
)
IDLE_FRAGMENTS = (
    "@property\n    def closed(self) -> bool:",
    "return self._closed_event.is_set()",
    "def has_active_builds(self) -> bool:",
    "return self._active_builds_event.is_set()",
    "def _cleanup_closed_locked(self) -> bool:",
    "if self._close_cleaned or self._active_builds:",
    "return False",
    "for _, path, _, _, _ in self._snapshots.values():",
    "_remove_snapshot_files(path)",
    "self._snapshots.clear()",
    "self._bindings.clear()",
    "self._stale.clear()",
    'for pattern in (".*.building", ".*.building-journal", ".*.building-wal", ".*.building-shm",',
    "path.unlink(missing_ok=True)",
    "with self._lifecycle_lock:\n            self._close_cleaned = True\n"
    "            self._close_pending = False\n"
    "            self._active_builds_event.clear()",
    "return True",
)
PRUNE_FRAGMENTS = (
    "for key in [key for key, value in self._stale.items() if value[1] <= now]:",
    "expired = [key for key, value in self._snapshots.items() if value[2] <= now]",
    "while len(self._snapshots) > MAX_SNAPSHOTS or sum(value[4] for value in self._snapshots.values()) > MAX_SNAPSHOT_CACHE_BYTES:",
    "_remove_snapshot_files(path)",
)
CREATE_FRAGMENTS = (
    "if build.released:",
    'raise ValueError("冻结快照构建已结束")',
    "building = self.root / f\".{snapshot_id}.{uuid.uuid4().hex}.building\"",
    "final = self.root / f\"{snapshot_id}.sqlite\"",
    "if self._closed_event.is_set() or build.invalidated or build.released:",
    # 构造必须以同一把锁与取消检查绑定，关闭不能插入两者之间。
    "with self._lock:\n                if self._closed_event.is_set() or build.invalidated or build.released:\n"
    "                    raise ValueError(\"会话快照已因删除或关闭而取消\")\n"
    "                build.started = True\n"
    "                builder = SnapshotBuilder(building, thread_id, snapshot_id,\n"
    "                                          cancelled=lambda: self._build_cancelled(build))",
    "builder.build(source, size, live, lambda: self._build_cancelled(build), keep_ids)",
    "os.replace(building, final)",
    "restrict_private_file(final)",
    # 原子改名的目录项必须立即落盘，成功回执后掉电不能留下悬空缓存。
    "_fsync_directory(self.root)",
    "disk_size = final.stat().st_size",
    "if disk_size > MAX_SNAPSHOT_BYTES:",
    "if (view == \"branch\" and thread_id in self._current_leaf",
    "raise snapshot_leaf_changed(snapshot_id)",
    "self._prune_locked(time.monotonic())",
    "self._snapshots[snapshot_id] = (thread_id, final, time.monotonic() + SNAPSHOT_TTL_SECONDS,",
    "self._bindings[snapshot_id] = (view, leaf_entry_id)",
    "_remove_snapshot_files(building)\n            _remove_snapshot_files(final)",
    "finally:\n            self._finish_build(build)",
)
PAGE_FRAGMENTS = (
    'bound_view = self._bindings.get(snapshot_id, ("log", None))[0]',
    "if bound_view != view:",
    "raise snapshot_view_mismatch(snapshot_id, bound_view)",
    "if offset > count:",
    'raise ValueError("条目分页游标超出结果范围")',
    "payload_bytes += len(payload.encode(\"utf-8\"))",
    "if result and payload_bytes > max_payload_bytes:",
    "if isinstance(row[1], str) and type(row[2]) is int and row[2] in (0, 1):",
    "result.append((_require_item_id(_decode_item(payload)), edit))",
)
EDIT_FRAGMENTS = (
    "row = connection.execute(\"SELECT entry_id,excluded FROM edits WHERE item_id=?\", (item_id,)).fetchone()",
    "if (not row or not isinstance(row[0], str)",
    "or type(row[1]) is not int or row[1] not in (0, 1)):",
    "return None",
    'return {"entryId": row[0], "excluded": row[1] == 1}',
)
QUEUE_FRAGMENTS = (
    'columns = {row[1] for row in connection.execute("PRAGMA table_info(queue_items)").fetchall()}',
    'connection.execute("ALTER TABLE queue_items ADD COLUMN status TEXT")',
    'connection.execute("SELECT queue_id,payload FROM queue_items").fetchall()',
    "connection.execute(\"CREATE INDEX IF NOT EXISTS queue_items_status_order ON queue_items(status, ordinal)\")",
    "SELECT ordinal,status,payload FROM queue_items WHERE status IN ({placeholders}) ORDER BY ordinal DESC",
    "record = queue_record(decoded)",
    "if record is None or record.get(\"status\") != stored_status:",
    "counts[stored_status] = max(0, counts[stored_status] - 1)",
    "rows.append((ordinal, record))",
    '"SELECT status, COUNT(*) FROM queue_items GROUP BY status"',
    "_ensure_queue_status(connection)",
    "tuple(sorted(TERMINAL_QUEUE_STATUSES))",
    "MAX_QUEUE_VIEW_TERMINAL_ITEMS",
    "kept_paused = paused_rows[-MAX_QUEUE_VIEW_ITEMS:]",
    "pending_room = max(0, MAX_QUEUE_VIEW_ITEMS - len(kept_paused))",
    "selected = sorted((*kept_pending, *kept_paused, *kept_terminal),",
    "return project_queue([record for _, record in selected], total_items=total,",
    "active_items=active, counts=status_counts,",
    "skipped_items=skipped)",
)
QUEUE_FORBIDDEN = (
    "SELECT ordinal,payload FROM queue_items ORDER BY ordinal",
    "for ordinal, payload in rows:",
    "pending: deque[tuple[int, str]]",
    "selected = sorted((*pending, *paused, *terminal)",
    "for _, payload in selected:",
)
METADATA_FRAGMENTS = (
    "self._prune_locked(time.monotonic())",
    "stale = self._stale.get(snapshot_id)",
    "raise snapshot_leaf_changed(snapshot_id)",
    "if value is None or value[0] != thread_id:",
    'raise ValueError("会话快照已过期；请重新 resume")',
)
INVALIDATE_FRAGMENTS = (
    "self._current_leaf[thread_id] = leaf_entry_id",
    "for key, value in list(self._snapshots.items()):",
    "if value[0] != thread_id or view != \"branch\" or leaf == leaf_entry_id:",
    "self._stale[key] = (thread_id, max(value[2], now + 1))",
    "while len(self._stale) > MAX_STALE_SNAPSHOTS:",
)
CLOSE_FRAGMENTS = (
    "def close(self, *, deadline: float | None = None) -> None:",
    "def _acquire_lock_until(self, deadline: float | None) -> bool:",
    "def _ensure_cleanup_worker(self) -> None:",
    "def _run_deferred_cleanup(self) -> None:",
    'name="snapshot-close-cleanup", daemon=True',
    "if self._close_cleaned:\n                return",
    "if worker is not None and worker.is_alive():\n                return",
    "self._lock.acquire(timeout=max(0.0, deadline - time.monotonic()))",
    "with self._lifecycle_lock:\n            if not self._close_cleaned:\n"
    "                self._close_pending = True\n"
    "                self._active_builds_event.set()\n"
    "            self._closed_event.set()",
    "self._closed = True",
    "if not self._acquire_lock_until(deadline):\n"
    "            self._ensure_cleanup_worker()\n            return",
    "active = [build for builds in self._builds_by_thread.values() for build in builds]",
    "for build in active:\n                build.invalidated = True",
    "if not active:\n                self._cleanup_closed_locked()\n                return",
    "timeout = None if deadline is None else max(0.0, deadline - time.monotonic())",
    "build.done.wait(timeout)",
    "self._builds_drained.wait()",
    "if self._close_cleaned:\n                        return",
    "if self._active_builds == 0:\n                        cleaned = self._cleanup_closed_locked()\n"
    "                        break",
    "if self._cleanup_worker is threading.current_thread():\n"
    "                    self._cleanup_worker = None",
    "if cleaned:\n            self._notify_idle()",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "普通读取和冻结快照不会静默省略中间记录，失败时不发布部分快照"),
    (TECHNICAL_REFERENCE, "冻结快照用于读取一致的历史切面，不会让模型重新执行已经完成的工具。"),
    (TECHNICAL_REFERENCE, "冻结快照构建在存储检查锁内复查取消并构造构建器，取消回调在创建临时文件前再次核对，"
                          "构建入口及提交前也都会复查取消；冻结快照存储关闭会立即拒绝新构建并使在途构建失效，"
                          "等待其真正退出后才删除临时与已发布快照文件，关闭期限到达时先行返回，清理留到构建退出"
                          "或取锁超时后的单一守护补偿线程完成；清理完成前活跃构建与待清理状态都保持所有权，"
                          "不会在文件尚未删完时回收状态目录。"),
    (TECHNICAL_REFERENCE, "取消已开始的构建只标记失效并等待其自身退出；未开始的构建才直接释放槽位。"),
    (USER_GUIDE, "`thread/read` 和 `thread/resume` 的 `snapshot` 使用布尔 true / false，不能用字符串或 null。true 返回冻结快照，缺省或 false 返回普通读取。"),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    # 取每个片段的首次出现位置：允许跳过的子序列会漏掉提前插入的重复片段。
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def check_snapshot_store() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(DECODE_FRAGMENTS, module, MODULE)
    checked += _expect(LINE_FRAGMENTS, module, MODULE)
    checked += _expect(READ_FRAGMENTS, module, MODULE)
    checked += _expect(CLEAN_FRAGMENTS, module, MODULE)
    checked += _expect(PROJECTION_FRAGMENTS, module, MODULE)
    checked += _expect(BUILDER_FRAGMENTS, module, MODULE)
    checked += _expect(WRITE_FRAGMENTS, module, MODULE)
    checked += _expect(ENTRY_FRAGMENTS, module, MODULE)
    checked += _expect(BUILD_FRAGMENTS, module, MODULE)
    checked += _expect(REMOVE_FRAGMENTS, module, MODULE)
    checked += _expect(STORE_FRAGMENTS, module, MODULE)
    checked += _expect(BEGIN_FRAGMENTS, module, MODULE)
    checked += _expect(BUILD_STATE_FRAGMENTS, module, MODULE)
    checked += _expect(CANCEL_FRAGMENTS, module, MODULE)
    checked += _expect(RELEASE_FRAGMENTS, module, MODULE)
    checked += _expect(IDLE_FRAGMENTS, module, MODULE)
    checked += _expect(PRUNE_FRAGMENTS, module, MODULE)
    checked += _expect(CREATE_FRAGMENTS, module, MODULE)
    checked += _expect(PAGE_FRAGMENTS, module, MODULE)
    checked += _expect(EDIT_FRAGMENTS, module, MODULE)
    checked += _expect(QUEUE_FRAGMENTS, module, MODULE)
    for fragment in QUEUE_FORBIDDEN:
        if fragment in module:
            raise ValueError(f"{MODULE} 回退到全表解码或二次解码：{fragment}")
    checked += len(QUEUE_FORBIDDEN)
    queue_body = module[module.index("    def queue(self"):module.index("    def _metadata_locked")]
    if "json.loads(" in queue_body:
        raise ValueError(f"{MODULE} 队列投影方法仍在持锁期间直接解码 payload")
    checked += 1
    checked += _expect(METADATA_FRAGMENTS, module, MODULE)
    checked += _expect(INVALIDATE_FRAGMENTS, module, MODULE)
    checked += _expect(CLOSE_FRAGMENTS, module, MODULE)
    close_failure = ("if not self._acquire_lock_until(deadline):\n"
                     "            self._ensure_cleanup_worker()\n            return")
    if module.count(close_failure) != 2:
        raise ValueError(f"{MODULE} 的两个关闭取锁超时分支都必须启动清理补偿")
    cleanup_body = module[module.index("    def _cleanup_closed_locked"):
                         module.index("    def _prune_locked")]
    checked += _ordered(
        (
            "if self._close_cleaned or self._active_builds:",
            "path.unlink(missing_ok=True)",
            "self._close_cleaned = True",
            "self._close_pending = False",
            "self._active_builds_event.clear()",
        ),
        cleanup_body,
        f"{MODULE} 关闭清理",
    )
    release_body = module[module.index("    def _release_build_locked"):
                          module.index("    def _notify_idle")]
    checked += _ordered(
        (
            "self._active_builds -= 1",
            "self._builds_drained.set()",
            "if self._closed_event.is_set():",
            "self._cleanup_closed_locked()",
            "return True",
            "if not self._close_pending:",
            "self._active_builds_event.clear()",
        ),
        release_body,
        f"{MODULE} 构建释放",
    )
    worker_body = module[module.index("    def _run_deferred_cleanup"):
                         module.index("    def close(")]
    checked += _ordered(
        (
            "self._builds_drained.wait()",
            "with self._lock:",
            "if self._close_cleaned:",
            "if self._active_builds == 0:",
            "cleaned = self._cleanup_closed_locked()",
            "self._cleanup_worker = None",
            "if cleaned:",
            "self._notify_idle()",
        ),
        worker_body,
        f"{MODULE} 延迟清理",
    )
    close_body = module[module.index("    def close("):]
    checked += _ordered(
        (
            "with self._lifecycle_lock:",
            "self._close_pending = True",
            "self._active_builds_event.set()",
            "self._closed_event.set()",
            "self._closed = True\n        if not self._acquire_lock_until(deadline):\n"
            "            self._ensure_cleanup_worker()\n            return\n        try:\n"
            "            active =",
            "for build in active:\n                build.invalidated = True",
            "if not active:\n                self._cleanup_closed_locked()\n                return",
            "build.done.wait(timeout)\n        if not self._acquire_lock_until(deadline):\n"
            "            self._ensure_cleanup_worker()\n            return\n        try:\n"
            "            self._cleanup_closed_locked()",
        ),
        close_body,
        f"{MODULE} 关闭顺序",
    )
    # 构建器：临时文件 → 建库 → 写入 → 提交关闭 → 收紧权限 → 磁盘预算 → 返回。
    checked += _ordered(
        (
            "if cancelled is not None and cancelled():\n            raise ValueError",
            "descriptor = open_private_file(path, os.O_RDWR | os.O_EXCL)",
            "os.close(descriptor)",
            "if cancelled is not None and cancelled():\n            _remove_snapshot_files(path)",
            'self.connection.execute("PRAGMA journal_mode=OFF")',
            "max_pages = MAX_SNAPSHOT_BYTES // page_size + 1",
            "CREATE INDEX items_by_id ON items(item_id)",
            "CREATE TABLE queue_items (queue_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)",
            "CREATE INDEX queue_items_order ON queue_items(ordinal)",
            "CREATE INDEX queue_items_status_order ON queue_items(status, ordinal)",
            "if cancelled():\n                raise ValueError(\"会话快照已因删除或关闭而取消\")\n"
            "            if size > MAX_SNAPSHOT_SOURCE_BYTES:",
            "self.connection.execute(\"BEGIN IMMEDIATE\")",
            "if cancelled():\n                raise ValueError(\"会话快照已因删除或关闭而取消\")\n"
            "            self.connection.commit()",
            "self.connection.commit()",
            "restrict_private_file(self.path)",
            "size_on_disk = self.path.stat().st_size",
            "return size_on_disk",
            "except sqlite3.OperationalError:",
            "except BaseException:",
        ),
        module,
        MODULE,
    )
    # 发布：构建 → 原子改名 → 收紧权限 → 目录同步 → 叶校验 → 登记缓存。
    checked += _ordered(
        (
            "build.started = True",
            "builder = SnapshotBuilder(building, thread_id, snapshot_id,\n"
            "                                          cancelled=lambda: self._build_cancelled(build))",
            "raise ValueError(\"会话快照已因删除或关闭而取消\")\n            os.replace(building, final)",
            "restrict_private_file(final)",
            "_fsync_directory(self.root)",
            "disk_size = final.stat().st_size",
            "raise snapshot_leaf_changed(snapshot_id)",
            "self._snapshots[snapshot_id] = (thread_id, final, time.monotonic() + SNAPSHOT_TTL_SECONDS,",
            "return count, disk_size",
            "_remove_snapshot_files(building)\n            _remove_snapshot_files(final)",
            "finally:\n            self._finish_build(build)",
        ),
        module,
        MODULE,
    )
    # 读取：视图校验 → 游标校验 → 载荷预算 → 编辑状态 → 条目校验。
    checked += _ordered(
        (
            "if bound_view != view:",
            "if offset > count:",
            "if result and payload_bytes > max_payload_bytes:",
            "if isinstance(row[1], str) and type(row[2]) is int and row[2] in (0, 1):",
            "result.append((_require_item_id(_decode_item(payload)), edit))",
        ),
        module,
        MODULE,
    )
    # 条目合并：先保存修订目标再清理载荷，重复 id 保留先出现的记录。
    checked += _ordered(
        (
            'target_id = _record_id(payload.get("revises")) or ""',
            "payload = _clean_item_fields(payload)",
            "if self._alias(entry_id) is not None:",
        ),
        module,
        MODULE,
    )
    # 失效：记录新叶 → 只处理同线程分支快照 → 移除并留墓碑 → 墓碑有界。
    checked += _ordered(
        (
            "self._current_leaf[thread_id] = leaf_entry_id",
            "for key, value in list(self._snapshots.items()):",
            "self._stale[key] = (thread_id, max(value[2], now + 1))",
            "while len(self._stale) > MAX_STALE_SNAPSHOTS:",
        ),
        module,
        MODULE,
    )
    # 所有序列化都必须拒绝 NaN 并保留非 ASCII；严格 UTF-8 解码会让损坏行变成内部错误。
    if module.count("json.dumps(") != module.count("allow_nan=False"):
        raise ValueError(f"{MODULE} 的每个 json.dumps 都必须 allow_nan=False")
    if 'decode("utf-8")' in module:
        raise ValueError(f"{MODULE} 的快照文本必须宽容解码")
    # 清理只按缺失容忍；裸 unlink 会把并发删除变成构建失败。
    if ".unlink()" in module:
        raise ValueError(f"{MODULE} 的清理必须容忍文件已缺失")
    if "shutil.rmtree" in module or "os.remove(" in module:
        raise ValueError(f"{MODULE} 不得删除快照目录之外的路径")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    return checked + 1


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"冻结快照行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"冻结快照行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    except Exception as error:
        raise ValueError(
            f"冻结快照行为变化 {label}：期望 ValueError，实际 {type(error).__name__}") from None
    raise ValueError(f"冻结快照行为变化 {label}：未抛出错误")


def _expect_rpc(call, code: int, message: str, expected: dict, label: str) -> int:
    try:
        call()
    except RpcError as error:
        checked = _expect_value(error.code, code, label + "错误码")
        checked += _expect_value(str(error), message, label + "消息")
        for key, value in expected.items():
            checked += _expect_value(error.data.get(key), value, f"{label} {key}")
        return checked
    except Exception as error:
        raise ValueError(
            f"冻结快照行为变化 {label}：期望 RpcError，实际 {type(error).__name__}") from None
    raise ValueError(f"冻结快照行为变化 {label}：未抛出错误")


def _jsonl(*records: dict) -> io.BytesIO:
    raw = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    return io.BytesIO(raw.encode("utf-8"))


def _record(kind: str, record_id: str, payload: dict, **extra: object) -> dict:
    return {"type": kind, "id": record_id, "timestamp": "2026-01-01T00:00:00Z",
            "payload": payload, **extra}


def _snapshot_db(path: Path, items: list[tuple[int, str, str]],
                 edits: list[tuple[str, object, int]] = ()) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE items (ordinal INTEGER PRIMARY KEY, item_id TEXT NOT NULL, payload TEXT NOT NULL)")
        connection.execute(
            "CREATE TABLE edits (item_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL, excluded INTEGER NOT NULL)")
        connection.executemany("INSERT INTO items VALUES (?, ?, ?)", items)
        connection.executemany("INSERT INTO edits VALUES (?, ?, ?)", edits)
        connection.commit()
    finally:
        connection.close()


def _queue_snapshot_db(path: Path, rows: list[tuple[str, int, str | None, str]], *,
                       legacy: bool = False) -> None:
    connection = sqlite3.connect(path)
    try:
        if legacy:
            connection.execute(
                "CREATE TABLE queue_items (queue_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL, payload TEXT NOT NULL)")
            connection.executemany(
                "INSERT INTO queue_items VALUES (?, ?, ?)",
                [(queue_id, ordinal, payload) for queue_id, ordinal, _, payload in rows])
        else:
            connection.execute(
                "CREATE TABLE queue_items (queue_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL, "
                "status TEXT NOT NULL, payload TEXT NOT NULL)")
            connection.executemany(
                "INSERT INTO queue_items VALUES (?, ?, ?, ?)",
                [(queue_id, ordinal, status, payload) for queue_id, ordinal, status, payload in rows])
        connection.commit()
    finally:
        connection.close()


def _queue_payload(queue_id: str, status: str) -> str:
    return json.dumps({"id": queue_id, "kind": "followUp", "status": status,
                       "input": f"input-{queue_id}"}, ensure_ascii=False)


def _register(store: SnapshotStore, snapshot_id: str, thread_id: str, path: Path, count: int,
              *, expires: float | None = None, view: str = "log",
              leaf: str | None = None) -> None:
    deadline = time.monotonic() + 60 if expires is None else expires
    store._snapshots[snapshot_id] = (thread_id, path, deadline, count, 0)
    store._bindings[snapshot_id] = (view, leaf)


def _snapshot_source() -> tuple[io.BytesIO, int]:
    header = {"type": "session", "id": "s1", "timestamp": "", "payload": {}}
    first = _record("item", "i1", {"id": "i1", "kind": "message"})
    source = _jsonl(header, first)
    return source, len(source.getvalue())


class _ReadTrackingSource(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        return super().read(size)


def _await_event(event: threading.Event, label: str) -> None:
    if not event.wait(2):
        raise ValueError(f"冻结快照行为变化 {label}：2 秒内没有到达预期位置")


def _join_thread(thread: threading.Thread, label: str) -> None:
    thread.join(2)
    if thread.is_alive():
        raise ValueError(f"冻结快照行为变化 {label}：后台线程未退出")


def _gated_builder(entered: threading.Event, release: threading.Event):
    original = SnapshotBuilder.build

    def blocked(self, source, size, live, cancelled, keep_ids=None):
        entered.set()
        if not release.wait(2):
            raise ValueError("冻结快照构建闸门超时")
        return original(self, source, size, live, cancelled, keep_ids)

    return blocked


def _build_ownership_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)

        normal = SnapshotStore(base / "normal")
        build = normal.begin_build("thread-1")
        checked += _expect_value(normal.has_active_builds(), True, "登记构建活跃")
        source, size = _snapshot_source()
        count, disk_size = normal.create(build, "a" * 32, source, size, {})
        checked += _expect_value((count, disk_size > 0), (1, True), "正常构建发布")
        checked += _expect_value(normal.has_active_builds(), False, "构建完成释放")
        checked += _expect_value(normal.page("a" * 32, "thread-1", 0, 10)[1], 1, "正常构建分页")
        normal.close()
        checked += _expect_value(normal.closed, True, "正常关闭标记")
        checked += _expect_value(list(normal.root.glob("*.sqlite")), [], "正常关闭清理")

        cancelled = SnapshotStore(base / "cancelled")
        build = cancelled.begin_build("thread-1")
        cancelled.close(deadline=time.monotonic())
        checked += _expect_value((cancelled.closed, cancelled.has_active_builds()), (True, True),
                                 "超期关闭保留在途构建")
        source, size = _snapshot_source()
        checked += _expect_error(lambda: cancelled.create(build, "b" * 32, source, size, {}),
                                 "会话快照已因删除或关闭而取消", "关闭后拒绝构建")
        checked += _expect_value(list(cancelled.root.glob(".*.building")), [],
                                 "已取消构建不创建临时文件")
        checked += _expect_value(cancelled.has_active_builds(), False, "取消构建释放槽位")
        cancelled.close()

        waiting = SnapshotStore(base / "waiting")
        build = waiting.begin_build("thread-1")
        close_finished = threading.Event()

        def finish_waiting_close() -> None:
            waiting.close()
            close_finished.set()

        closer = threading.Thread(target=finish_waiting_close, name="snapshot-close-wait",
                                  daemon=True)
        closer.start()
        checked += _expect_value(close_finished.wait(0.05), False, "关闭等待未结束构建")
        waiting.cancel_build(build)
        _join_thread(closer, "等待构建关闭线程")
        checked += _expect_value(close_finished.is_set(), True, "取消后关闭完成")

        constructor = SnapshotStore(base / "constructor")
        constructor_idle = threading.Event()
        constructor.on_idle = constructor_idle.set
        build = constructor.begin_build("thread-1")
        in_ctor, release_ctor = threading.Event(), threading.Event()
        original_init = SnapshotBuilder.__init__

        def gated_init(self, path: Path, thread_id: str, snapshot_id: str, *,
                       cancelled=None) -> None:
            in_ctor.set()
            if not release_ctor.wait(2):
                raise ValueError("冻结快照构造闸门超时")
            original_init(self, path, thread_id, snapshot_id, cancelled=cancelled)

        ctor_outcome: list[object] = []
        source, size = _snapshot_source()

        def run_constructor_create() -> None:
            try:
                ctor_outcome.append(constructor.create(build, "c" * 32, source, size, {}))
            except BaseException as error:
                ctor_outcome.append(error)

        close_seconds: list[float] = []
        with patch.object(SnapshotBuilder, "__init__", gated_init):
            worker = threading.Thread(target=run_constructor_create, name="snapshot-constructor",
                                      daemon=True)
            worker.start()
            _await_event(in_ctor, "构建器构造入口")

            def close_constructor() -> None:
                started = time.monotonic()
                constructor.close(deadline=started + 0.05)
                close_seconds.append(time.monotonic() - started)

            closer = threading.Thread(target=close_constructor, name="snapshot-constructor-close",
                                      daemon=True)
            closer.start()
            closer.join(1.0)
            returned_before_release = not closer.is_alive()
            probe: list[object] = []

            def probe_closed_state() -> None:
                probe.extend((constructor.closed, constructor._closed,
                              constructor.has_active_builds(), constructor_idle.is_set()))

            probe_thread = threading.Thread(target=probe_closed_state,
                                            name="snapshot-constructor-probe", daemon=True)
            probe_thread.start()
            probe_thread.join(1.0)
            state_probe_unblocked = not probe_thread.is_alive()
            release_ctor.set()
            _join_thread(closer, "构造器关闭线程")
            _join_thread(worker, "构造器构建线程")
        checked += _expect_value(returned_before_release, True, "构造阻塞时关闭按期限返回")
        checked += _expect_value(
            bool(close_seconds) and 0.03 <= close_seconds[0] < 1.0, True,
            "构造阻塞时关闭不等待构造释放")
        checked += _expect_value(
            (state_probe_unblocked, probe), (True, [True, True, True, False]),
            "关闭状态与活跃构建查询不被构造锁阻塞")
        checked += _expect_value(
            bool(ctor_outcome) and isinstance(ctor_outcome[0], ValueError)
            and str(ctor_outcome[0]) == "会话快照已因删除或关闭而取消", True,
            "构造前已关闭以可读错误收尾")
        checked += _expect_value(constructor_idle.wait(2), True, "构造取消后通知空闲")
        checked += _expect_value(constructor.has_active_builds(), False, "构造取消释放构建")
        checked += _expect_value(list(constructor.root.glob(".*.building")), [],
                                 "关闭后构造无临时残留")

        cleanup_owner = SnapshotStore(base / "cleanup-owner")
        cleanup_idle = threading.Event()
        cleanup_owner.on_idle = cleanup_idle.set
        cleanup_path = cleanup_owner.root / "held.sqlite"
        cleanup_path.write_bytes(b"held")
        _register(cleanup_owner, "h" * 32, "thread-1", cleanup_path, 0)
        build = cleanup_owner.begin_build("thread-1")
        cleanup_owner.close(deadline=time.monotonic())
        cleanup_entered, cleanup_release = threading.Event(), threading.Event()
        original_cleanup = cleanup_owner._cleanup_closed_locked

        def gated_cleanup() -> bool:
            cleanup_entered.set()
            if not cleanup_release.wait(2):
                raise ValueError("冻结快照清理闸门超时")
            return original_cleanup()

        cleanup_owner._cleanup_closed_locked = gated_cleanup
        cleanup_outcome: list[object] = []

        def cancel_closed_build() -> None:
            try:
                cleanup_owner.cancel_build(build)
            except BaseException as error:
                cleanup_outcome.append(error)

        worker = threading.Thread(target=cancel_closed_build, name="snapshot-cleanup-owner",
                                  daemon=True)
        worker.start()
        _await_event(cleanup_entered, "关闭清理入口")
        during_cleanup = (cleanup_owner.closed, cleanup_owner.has_active_builds(),
                          cleanup_path.exists(), cleanup_idle.is_set(),
                          cleanup_owner.closed and not cleanup_owner.has_active_builds())
        cleanup_release.set()
        _join_thread(worker, "关闭清理线程")
        checked += _expect_value(cleanup_outcome, [], "关闭清理异常")
        checked += _expect_value(
            during_cleanup, (True, True, True, False, False),
            "清理完成前保留状态目录所有权")
        checked += _expect_value(cleanup_idle.wait(2), True, "清理完成后通知空闲")
        checked += _expect_value(
            (cleanup_owner.has_active_builds(), cleanup_path.exists()), (False, False),
            "清理完成释放状态目录所有权")

        delayed_close = SnapshotStore(base / "delayed-close")
        delayed_idle = threading.Event()
        delayed_close.on_idle = delayed_idle.set
        delayed_path = delayed_close.root / "delayed.sqlite"
        delayed_path.write_bytes(b"delayed")
        _register(delayed_close, "d" * 32, "thread-1", delayed_path, 0)
        lock_held, release_lock = threading.Event(), threading.Event()

        def hold_store_lock() -> None:
            with delayed_close._lock:
                lock_held.set()
                release_lock.wait(2)

        holder = threading.Thread(target=hold_store_lock, name="snapshot-lock-holder", daemon=True)
        holder.start()
        _await_event(lock_held, "存储锁持有")
        started = time.monotonic()
        delayed_close.close(deadline=started + 0.05)
        close_seconds = time.monotonic() - started
        during_timeout = (delayed_close.closed, delayed_close.has_active_builds(),
                          delayed_path.exists(), delayed_idle.is_set())
        release_lock.set()
        _join_thread(holder, "存储锁持有线程")
        checked += _expect_value(
            bool(0.03 <= close_seconds < 1.0), True, "取锁超时仍按期限返回")
        checked += _expect_value(
            during_timeout, (True, True, True, False),
            "取锁超时后清理前保留所有权")
        checked += _expect_value(delayed_idle.wait(2), True, "取锁超时后锁释放完成清理")
        checked += _expect_value(
            (delayed_close.has_active_builds(), delayed_path.exists()), (False, False),
            "取锁超时后释放所有权并删除文件")

        blocked_store = SnapshotStore(base / "blocked")
        build = blocked_store.begin_build("thread-1")
        entered, release = threading.Event(), threading.Event()
        source, size = _snapshot_source()
        blocked_outcome: list[object] = []

        def run_blocked_create() -> None:
            try:
                blocked_outcome.append(blocked_store.create(build, "d" * 32, source, size, {}))
            except BaseException as error:
                blocked_outcome.append(error)

        with patch.object(SnapshotBuilder, "build", _gated_builder(entered, release)):
            worker = threading.Thread(target=run_blocked_create, name="snapshot-blocked",
                                      daemon=True)
            worker.start()
            _await_event(entered, "阻塞构建入口")
            temp_before = [path.name for path in blocked_store.root.glob(".*.building")]
            checked += _expect_value(len(temp_before), 1, "阻塞构建临时文件")
            blocked_closed = threading.Event()
            close_entered = threading.Event()

            def close_blocked() -> None:
                close_entered.set()
                blocked_store.close()
                blocked_closed.set()

            closer = threading.Thread(target=close_blocked, name="snapshot-blocked-close",
                                      daemon=True)
            closer.start()
            _await_event(close_entered, "阻塞构建关闭线程")
            checked += _expect_value(blocked_closed.wait(0.1), False, "关闭阻塞等待构建退出")
            checked += _expect_value(
                [path.name for path in blocked_store.root.glob(".*.building")], temp_before,
                "关闭不删除活动临时文件")
            release.set()
            _join_thread(closer, "阻塞构建关闭线程")
            _join_thread(worker, "阻塞构建线程")
        checked += _expect_value(
            bool(blocked_outcome) and isinstance(blocked_outcome[0], ValueError)
            and str(blocked_outcome[0]) == "会话快照已因删除或关闭而取消", True,
            "阻塞取消以可读错误收尾")
        checked += _expect_value(list(blocked_store.root.glob(".*.building")), [],
                                 "阻塞关闭清理临时文件")
        checked += _expect_value(blocked_store.has_active_builds(), False, "阻塞关闭释放构建")

        running = SnapshotStore(base / "running")
        build = running.begin_build("thread-1")
        entered, release = threading.Event(), threading.Event()
        source, size = _snapshot_source()
        running_outcome: list[object] = []

        def run_running_create() -> None:
            try:
                running_outcome.append(running.create(build, "f" * 32, source, size, {}))
            except BaseException as error:
                running_outcome.append(error)

        with patch.object(SnapshotBuilder, "build", _gated_builder(entered, release)):
            worker = threading.Thread(target=run_running_create, name="snapshot-running",
                                      daemon=True)
            worker.start()
            _await_event(entered, "运行中取消场景构建入口")
            temp_before = [path.name for path in running.root.glob(".*.building")]
            close_entered, close_finished = threading.Event(), threading.Event()

            def close_running() -> None:
                close_entered.set()
                running.close()
                close_finished.set()

            closer = threading.Thread(target=close_running, name="snapshot-running-close",
                                      daemon=True)
            closer.start()
            _await_event(close_entered, "运行中取消场景关闭入口")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and not running.closed:
                time.sleep(0.005)
            running.cancel_build(build)
            checked += _expect_value(
                (running.closed, running.has_active_builds(), close_finished.wait(0.1)),
                (True, True, False), "取消运行中构建不提前结束关闭")
            checked += _expect_value(
                [path.name for path in running.root.glob(".*.building")], temp_before,
                "取消运行中构建保留活动临时文件")
            release.set()
            _join_thread(closer, "运行中取消场景关闭线程")
            _join_thread(worker, "运行中取消场景构建线程")
        checked += _expect_value(
            bool(running_outcome) and isinstance(running_outcome[0], ValueError)
            and str(running_outcome[0]) == "会话快照已因删除或关闭而取消", True,
            "运行中取消以可读错误收尾")
        checked += _expect_value(
            (running.has_active_builds(), list(running.root.glob(".*.building"))),
            (False, []), "运行中取消退出后关闭清理")

        deadline_store = SnapshotStore(base / "deadline")
        idle = threading.Event()
        deadline_store.on_idle = idle.set
        build = deadline_store.begin_build("thread-1")
        entered, release = threading.Event(), threading.Event()
        source, size = _snapshot_source()
        deadline_outcome: list[object] = []

        def run_deadline_create() -> None:
            try:
                deadline_outcome.append(deadline_store.create(build, "e" * 32, source, size, {}))
            except BaseException as error:
                deadline_outcome.append(error)

        with patch.object(SnapshotBuilder, "build", _gated_builder(entered, release)):
            worker = threading.Thread(target=run_deadline_create, name="snapshot-deadline",
                                      daemon=True)
            worker.start()
            _await_event(entered, "超期场景构建入口")
            temp_before = [path.name for path in deadline_store.root.glob(".*.building")]
            started = time.monotonic()
            deadline_store.close(deadline=started + 0.05)
            elapsed = time.monotonic() - started
            checked += _expect_value(0.03 <= elapsed < 1.0, True, "超期关闭按期限返回")
            checked += _expect_value(
                (deadline_store.closed, deadline_store.has_active_builds(), idle.is_set()),
                (True, True, False), "超期保留在途构建与清理")
            checked += _expect_value(
                [path.name for path in deadline_store.root.glob(".*.building")], temp_before,
                "超期不清理活动临时文件")
            release.set()
            _join_thread(worker, "超期构建线程")
        checked += _expect_value(
            bool(deadline_outcome) and isinstance(deadline_outcome[0], ValueError)
            and str(deadline_outcome[0]) == "会话快照已因删除或关闭而取消", True,
            "超期取消以可读错误收尾")
        checked += _expect_value(idle.wait(2), True, "最后构建退出通知空闲")
        checked += _expect_value(deadline_store.has_active_builds(), False, "超期后构建槽位释放")
        checked += _expect_value(list(deadline_store.root.glob(".*.building")), [],
                                 "超期后清理临时文件")

        direct = SnapshotStore(base / "direct")
        builder = SnapshotBuilder(direct.root / ".entry.building", "thread-1", "f" * 32)
        source, _ = _snapshot_source()
        tracked = _ReadTrackingSource(source.getvalue())
        checked += _expect_error(lambda: builder.build(tracked, len(tracked.getvalue()), {}, lambda: True),
                                 "会话快照已因删除或关闭而取消", "构建入口复查取消")
        checked += _expect_value(tracked.read_sizes, [], "入口取消不读取会话源")
        checked += _expect_value(list(direct.root.glob(".entry*")), [],
                                 "入口取消清理临时文件")
        direct.close()
    return checked


def _behavior_checks() -> int:
    checked = 0
    message_corrupt = "会话快照已损坏；请重新打开会话"
    message_expired = "会话快照已过期；请重新 resume"
    checked += _expect_value(_decode_text(b"abc"), "abc", "合法文本解码")
    checked += _expect_value(_decode_text("你好".encode("utf-8")), "你好", "非 ASCII 解码")
    checked += _expect_value(_decode_text(b"a\xffb"), "a�b", "非法字节降级")
    checked += _expect_value(_decode_item('{"id": "a"}'), {"id": "a"}, "条目解码")
    for label, payload in (("非字符串", b'{"id": "a"}'), ("非法 JSON", "not json"),
                           ("数组", "[1]"), ("字符串", '"x"'), ("null", "null"),
                           ("深嵌套", "[" * 50000 + "]" * 50000),
                           # 3.10 / 3.11 的 json.loads 在约 995 层抛 RecursionError，
                           # 3.12+ 能解析；解析前按会话日志同一上限拒绝，结论不随版本变化。
                           ("可解析深嵌套", '{"id": "a", "payload": '
                            + "[" * 1200 + "]" * 1200 + "}")):
        checked += _expect_error(lambda: _decode_item(payload), message_corrupt,
                                 f"条目载荷 {label}")
    item = {"id": "a"}
    checked += _expect_value(_require_item_id(item), item, "条目 id 校验")
    for label, value in (("缺失", {}), ("空串", {"id": ""}), ("非字符串", {"id": 1})):
        checked += _expect_error(lambda: _require_item_id(value), message_corrupt,
                                 f"条目 id {label}")

    checked += _expect_value(list(_lines(io.BytesIO(b"a\nb"), 3)), [b"a"], "无换行残段丢弃")
    checked += _expect_value(list(_lines(io.BytesIO(b"a\n\nb\n"), 5)), [b"a", b"", b"b"],
                             "空行保留")
    checked += _expect_value(list(_lines(io.BytesIO(b"a\r\nb\r\n"), 6)),
                             [b"a", b"", b"b", b""], "CRLF 双分隔保留空行")
    boundary = b"a" * 65535 + b"\r" + b"\n" + b"next\n"
    checked += _expect_value(list(_lines(io.BytesIO(boundary), len(boundary))),
                             [b"a" * 65535, b"next"], "跨块 CRLF")
    checked += _expect_value(list(_lines(io.BytesIO(b"a\nb\n"), 2)), [b"a"], "按 size 截断")
    oversized = b"x" * (MAX_SNAPSHOT_RECORD_BYTES + 1) + b"\n"
    checked += _expect_error(lambda: list(_lines(io.BytesIO(oversized), len(oversized))),
                             "会话记录超过冻结快照读取上限", "超限记录")

    header = {"type": "session", "id": "s1", "timestamp": "", "payload": {}}
    first = _record("item", "i1", {"id": "i1", "kind": "message"})
    second = _record("turn", "r1", {"turnId": "turn-1", "status": "completed"})
    source = _jsonl(header, first, second)
    size = len(source.getvalue())
    entries = read_source_entries(source, size)
    checked += _expect_value(entries, [first, second], "跳过会话头")
    checked += _expect_value(source.tell(), 0, "读取后回绕")
    source = io.BytesIO(json.dumps(header).encode() + b"\n\n"
                        + json.dumps(first).encode() + b"\n")
    checked += _expect_value(read_source_entries(source, len(source.getvalue())), [first],
                             "跳过空行")
    malformed = {"type": "item", "id": "i1", "payload": {}}
    source = _jsonl(header, malformed)
    checked += _expect_error(lambda: read_source_entries(source, len(source.getvalue())),
                             "会话日志第 2 行格式无效，读取已停止", "格式错误行号")
    source = _jsonl(first)
    checked += _expect_error(lambda: read_source_entries(source, len(source.getvalue()),
                                                         maximum=1),
                             "会话文件超过冻结快照读取上限", "源读取上限")

    projection_source = _jsonl(
        first,
        _record("turn", "r2", {"turnId": "turn-2", "secret": "drop"}, parentId="i1"),
        _record("model_attempt", "ma1", {"turnId": "turn-2", "attempt": 1,
                                         "errorMessage": "drop"}),
    )
    projected = read_projection_entries(
        projection_source, len(projection_source.getvalue()))
    checked += _expect_value(projected[0], {
        "id": "i1", "type": "item",
        "payload": {"kind": "message"},
    }, "条目投影裁剪")
    checked += _expect_value(projected[1]["payload"], {"turnId": "turn-2", "secret": "drop"},
                             "回合载荷保留")
    checked += _expect_value((projected[1]["parentId"], projected[1]["timestamp"]),
                             ("i1", "2026-01-01T00:00:00Z"), "回合父链与时间")
    checked += _expect_value(projected[2], {
        "id": "ma1", "type": "model_attempt", "payload": {"turnId": "turn-2"},
    }, "模型尝试投影仅保留归属")
    cleaned = _clean_item_fields({"turnId": 1, "kind": "message", "approval": "x",
                                  "revises": 2, "toolBatchId": "batch-1"})
    checked += _expect_value(cleaned, {"kind": "message", "toolBatchId": "batch-1"},
                             "编号字段清理")

    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        store = SnapshotStore(base / "state")
        checked += _expect_value(store.root, (base / "state" / "resume-snapshots").absolute(),
                                 "快照根目录")
        checked += _expect_value(stat.S_IMODE(store.root.stat().st_mode), 0o700, "根目录权限")
        (store.root / "stale.sqlite").write_text("x", encoding="utf-8")
        (store.root / "stale.building").write_text("x", encoding="utf-8")
        (store.root / "keep.txt").write_text("x", encoding="utf-8")
        reopened = SnapshotStore(base / "state")
        checked += _expect_value(
            sorted(path.name for path in reopened.root.iterdir()), ["keep.txt"],
            "陈旧快照文件清理")

        page_path = reopened.root / "page.sqlite"
        _snapshot_db(page_path,
                     [(0, "i0", json.dumps({"id": "i0", "n": 1})),
                      (1, "i1", json.dumps({"id": "i1", "n": 2}))],
                     [("i0", "entry-1", 1), ("i1", "entry-2", 2)])
        _register(reopened, "page", "thread-1", page_path, 2)
        rows, count = reopened.page("page", "thread-1", 0, 2)
        checked += _expect_value(count, 2, "分页总数")
        checked += _expect_value(rows[0], ({"id": "i0", "n": 1},
                                           {"entryId": "entry-1", "excluded": True}),
                                 "分页首条与编辑状态")
        checked += _expect_value(rows[1][1], None, "损坏编辑状态降级")
        checked += _expect_value(reopened.page("page", "thread-1", 1, 2)[0],
                                 [({"id": "i1", "n": 2}, None)], "分页偏移")
        checked += _expect_value(reopened.page("page", "thread-1", 2, 2)[0], [],
                                 "偏移等于总数")
        checked += _expect_error(lambda: reopened.page("page", "thread-1", 3, 2),
                                 "条目分页游标超出结果范围", "偏移超出范围")
        checked += _expect_value(len(reopened.page("page", "thread-1", 0, 2,
                                                   max_payload_bytes=1)[0]), 1,
                                 "载荷预算截断")
        checked += _expect_rpc(
            lambda: reopened.page("page", "thread-1", 0, 2, view="branch"), -32011,
            "快照视图与读取视图不一致；分支快照只能用 view=branch 分页，日志快照不能用 view=branch",
            {"code": "SNAPSHOT_VIEW_MISMATCH", "snapshotId": "page",
             "snapshotView": "log"}, "视图不匹配")
        checked += _expect_value(reopened.metadata("page", "thread-1"), (page_path, 2),
                                 "元数据")
        checked += _expect_value(reopened.item("page", "thread-1", "i0"),
                                 {"id": "i0", "n": 1}, "条目读取")
        checked += _expect_value(reopened.item("page", "thread-1", "missing"), None,
                                 "缺失条目")
        checked += _expect_value(reopened.edit_state("page", "thread-1", "i0"),
                                 {"entryId": "entry-1", "excluded": True}, "编辑状态")
        checked += _expect_value(reopened.edit_state("page", "thread-1", "i1"), None,
                                 "损坏编辑状态")

        corrupt_path = reopened.root / "corrupt.sqlite"
        _snapshot_db(corrupt_path, [(0, "bad", json.dumps({"n": 3}))])
        _register(reopened, "corrupt", "thread-1", corrupt_path, 1)
        checked += _expect_error(lambda: reopened.page("corrupt", "thread-1", 0, 1),
                                 message_corrupt, "分页损坏条目")
        checked += _expect_error(lambda: reopened.item("corrupt", "thread-1", "bad"),
                                 message_corrupt, "条目读取损坏载荷")
        checked += _expect_error(lambda: reopened.metadata("missing", "thread-1"),
                                 message_expired, "未知快照")

        expired_path = reopened.root / "expired.sqlite"
        expired_path.write_text("x", encoding="utf-8")
        _register(reopened, "expired", "thread-1", expired_path, 0,
                  expires=time.monotonic() - 1)
        checked += _expect_error(lambda: reopened.metadata("expired", "thread-1"),
                                 message_expired, "过期快照")
        checked += _expect_value(expired_path.exists(), False, "过期文件删除")

        branch_path = reopened.root / "branch.sqlite"
        branch_path.write_text("x", encoding="utf-8")
        log_path = reopened.root / "log.sqlite"
        log_path.write_text("x", encoding="utf-8")
        other_path = reopened.root / "other.sqlite"
        other_path.write_text("x", encoding="utf-8")
        _register(reopened, "branch-1", "thread-1", branch_path, 0, view="branch",
                  leaf="leaf-old")
        _register(reopened, "log-1", "thread-1", log_path, 0)
        _register(reopened, "branch-2", "thread-2", other_path, 0, view="branch",
                  leaf="leaf-old")
        checked += _expect_value(reopened.invalidate_branch("thread-1", "leaf-new"),
                                 ["branch-1"], "分支失效列表")
        checked += _expect_value(branch_path.exists(), False, "失效快照文件删除")
        checked += _expect_value((log_path.exists(), other_path.exists()), (True, True),
                                 "其他快照保留")
        checked += _expect_rpc(
            lambda: reopened.metadata("branch-1", "thread-1"), -32011,
            "会话分支指针已变化，该分支快照已失效；请重新 thread/resume snapshot=true view=branch",
            {"code": "SNAPSHOT_LEAF_CHANGED", "snapshotId": "branch-1",
             "recoveryMethod": "thread/resume", "view": "branch", "snapshot": True},
            "失效墓碑")
        checked += _expect_value(reopened.invalidate_branch("thread-1", "leaf-new"), [],
                                 "重复失效无快照")
        same_path = reopened.root / "same.sqlite"
        same_path.write_text("x", encoding="utf-8")
        _register(reopened, "branch-3", "thread-1", same_path, 0, view="branch",
                  leaf="leaf-new")
        checked += _expect_value(reopened.invalidate_branch("thread-1", "leaf-new"), [],
                                 "同叶分支保留")

        reopened.delete_snapshot("log-1")
        checked += _expect_value(log_path.exists(), False, "按快照删除文件")
        reopened.delete_snapshot("log-1")
        checked += _expect_value(reopened.metadata("branch-2", "thread-2"),
                                 (other_path, 0), "删除不影响其他会话")

        build = reopened.begin_build("thread-2")
        second_build = reopened.begin_build("thread-1")
        checked += _expect_error(lambda: reopened.begin_build("thread-3"),
                                 "冻结快照构建已达到并发上限，请稍后重试", "并发构建上限")
        reopened.cancel_build(build)
        reopened.cancel_build(build)
        third = reopened.begin_build("thread-3")
        checked += _expect_value(reopened._active_builds, 2, "取消后释放槽位")
        reopened.cancel_build(third)
        reopened.cancel_build(second_build)

        build = reopened.begin_build("thread-2")
        reopened.delete_thread("thread-2")
        checked += _expect_value(build.invalidated, True, "删除会话标记构建失效")
        checked += _expect_value(other_path.exists(), False, "删除会话快照文件")
        checked += _expect_value(reopened.metadata("branch-3", "thread-1"),
                                 (same_path, 0), "按会话删除不影响其他会话")
        reopened.cancel_build(build)

        legacy_queue_path = reopened.root / "legacy-queue.sqlite"
        legacy_rows = [
            ("q0", 0, None, _queue_payload("q0", "queued")),
            ("p0", 1, None, _queue_payload("p0", "paused")),
            ("d0", 2, None, _queue_payload("d0", "delivered")),
            ("bad-json", 3, None, "{"),
            ("bad-status", 4, None, json.dumps({"id": "u0", "kind": "followUp", "status": "unknown", "input": "x"})),
            ("missing-input", 5, None, json.dumps({"id": "u1", "kind": "followUp", "status": "queued"})),
        ]
        _queue_snapshot_db(legacy_queue_path, legacy_rows, legacy=True)
        _register(reopened, "legacy-queue", "thread-1", legacy_queue_path, 3)
        legacy_queue = reopened.queue("legacy-queue", "thread-1")
        checked += _expect_value(
            (legacy_queue["totalItems"], legacy_queue["activeItems"], legacy_queue["skippedItems"]),
            (3, 2, 3), "旧快照队列迁移与坏行计数")
        checked += _expect_value(
            (legacy_queue["counts"], [item["id"] for item in legacy_queue["items"]]),
            ({"queued": 1, "delivering": 0, "paused": 1}, ["q0", "p0", "d0"]), "旧快照有效记录回填")
        connection = sqlite3.connect(legacy_queue_path)
        try:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(queue_items)").fetchall()}
            statuses = connection.execute(
                "SELECT queue_id,status FROM queue_items ORDER BY queue_id").fetchall()
            index_names = {row[1] for row in connection.execute("PRAGMA index_list(queue_items)").fetchall()}
        finally:
            connection.close()
        checked += _expect_value("status" in columns, True, "旧快照新增状态列")
        checked += _expect_value(
            dict(statuses), {"bad-json": None, "bad-status": None, "d0": "delivered",
                             "missing-input": None, "p0": "paused", "q0": "queued"},
            "迁移仅回填有效状态")
        checked += _expect_value("queue_items_status_order" in index_names, True, "状态覆盖索引")

        corrupt_queue_path = reopened.root / "corrupt-queue.sqlite"
        _queue_snapshot_db(corrupt_queue_path, [
            ("q0", 0, "queued", _queue_payload("q0", "queued")),
            ("q1", 1, "queued", _queue_payload("q1", "queued")),
            ("broken", 2, "queued", "not-json"),
            ("mismatch", 3, "paused", _queue_payload("mismatch", "delivered")),
            ("d0", 4, "delivered", _queue_payload("d0", "delivered")),
        ])
        _register(reopened, "corrupt-queue", "thread-1", corrupt_queue_path, 5)
        corrupt_queue = reopened.queue("corrupt-queue", "thread-1")
        checked += _expect_value(
            (corrupt_queue["totalItems"], corrupt_queue["activeItems"], corrupt_queue["skippedItems"]),
            (3, 2, 2), "状态列坏行与错列记录扣减")
        checked += _expect_value(
            (corrupt_queue["counts"], [item["id"] for item in corrupt_queue["items"]]),
            ({"queued": 2, "delivering": 0, "paused": 0}, ["q0", "q1", "d0"]), "坏行不进入投影")

        window_queue_path = reopened.root / "window-queue.sqlite"
        _queue_snapshot_db(window_queue_path, [
            *[(f"d-{ordinal}", ordinal, "delivered", _queue_payload(f"d-{ordinal}", "delivered"))
              for ordinal in range(100)],
            *[(f"q-{ordinal}", 100 + ordinal, "queued", _queue_payload(f"q-{ordinal}", "queued"))
              for ordinal in range(10)],
        ])
        _register(reopened, "window-queue", "thread-1", window_queue_path, 110)
        original_loads = json.loads
        with patch("boss_harness.snapshot_store.json.loads", side_effect=original_loads) as loader:
            window_queue = reopened.queue("window-queue", "thread-1")
        checked += _expect_value(loader.call_count <= 80, True, "队列窗口不整表解码")
        checked += _expect_value(
            (window_queue["totalItems"], window_queue["activeItems"], window_queue["skippedItems"],
             window_queue["truncated"]),
            (110, 10, 0, True), "终态窗口计数")
        expected_window_ids = [f"d-{ordinal}" for ordinal in range(50, 100)] + [
            f"q-{ordinal}" for ordinal in range(10)]
        checked += _expect_value([item["id"] for item in window_queue["items"]], expected_window_ids,
                                 "终态只取最新窗口")

        long_queue_path = reopened.root / "long-queue.sqlite"
        _queue_snapshot_db(long_queue_path, [
            *[(f"q-{ordinal}", ordinal, "queued", _queue_payload(f"q-{ordinal}", "queued"))
              for ordinal in range(220)],
            *[(f"p-{ordinal}", 220 + ordinal, "paused", _queue_payload(f"p-{ordinal}", "paused"))
              for ordinal in range(100)],
            *[(f"t-{ordinal}", 320 + ordinal, "delivered", _queue_payload(f"t-{ordinal}", "delivered"))
              for ordinal in range(1200)],
        ])
        _register(reopened, "long-queue", "thread-1", long_queue_path, 1520)
        with patch("boss_harness.snapshot_store.json.loads", side_effect=original_loads) as loader:
            long_queue = reopened.queue("long-queue", "thread-1")
        checked += _expect_value(loader.call_count < 500, True, "千条终态仍只解码有界窗口")
        checked += _expect_value(
            (long_queue["totalItems"], long_queue["activeItems"], long_queue["skippedItems"],
             long_queue["counts"], len(long_queue["items"])),
            (1520, 320, 0, {"queued": 220, "delivering": 0, "paused": 100}, 200),
            "长队列计数与有界投影")
        expected_long_ids = [f"q-{ordinal}" for ordinal in range(120, 220)] + [
            f"p-{ordinal}" for ordinal in range(100)]
        checked += _expect_value([item["id"] for item in long_queue["items"]], expected_long_ids,
                                 "暂停与待处理优先保留")

        reopened.close()
        checked += _expect_value(same_path.exists(), False, "关闭删除快照文件")
        checked += _expect_value(reopened._snapshots, {}, "关闭清空缓存")
        reopened.close()
        checked += _expect_error(lambda: reopened.begin_build("thread-1"),
                                 "冻结快照存储已关闭", "关闭后拒绝构建")
    return checked + _build_ownership_checks()


def main() -> int:
    try:
        checked = check_snapshot_store()
        scenarios = _behavior_checks()
    except ValueError as error:
        print(f"冻结快照存储核对失败，{error}", file=sys.stderr)
        return 2
    print(f"冻结快照存储一致：{checked} 项预算、发布与读取防护、{scenarios} 个行为场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
