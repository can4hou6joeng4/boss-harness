"""SQLite projection index; JSONL rollout and event journals remain rebuildable sources.

Schema version 2 adds a rebuildable, parameter-free approval projection.
Each operation owns its SQLite connection, so worker threads never share a cursor or
an uncommitted transaction. WAL readers do not block the single serialized writer.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from boss_harness.private_files import ensure_private_directory, open_private_file, restrict_private_file


SCHEMA_VERSION = 2
# POSIX 记录锁属于进程：关闭任意指向同一 inode 的描述符都会释放本进程在该文件上的
# 全部 fcntl 锁。SQLite 的 WAL 写锁位于 state.sqlite3-shm，因此只要本进程还有索引
# 连接，就不得 open/close sidecar 来收紧权限。
_CONNECTION_STATE = threading.Lock()
_LIVE_CONNECTIONS = 0
_JOURNAL_MODE_RETRY_SECONDS = 10.0
_JOURNAL_MODE_RETRY_INITIAL_SECONDS = 0.01
_JOURNAL_MODE_RETRY_MAX_SECONDS = 0.1
_WAL_UNAVAILABLE_MESSAGE = "会话索引无法启用 WAL；确认状态目录可写且未被其他进程占用，然后重新连接。"
_WAL_LOCK_TIMEOUT_MESSAGE = "会话索引等待写锁超时；确认没有其他进程长期占用状态目录，然后重新连接。"


class PersistenceUnavailableError(ValueError):
    """索引初始化失败的固定可展示原因，不携带 SQLite 原文或本地路径。"""


def _decode_text(raw: bytes) -> str:
    """索引库 TEXT 列的宽容解码；非法 UTF-8 字节按 U+FFFD 替换。

    索引属于持久数据，可能被外部改写或损坏。Python 默认的严格解码会抛
    ``sqlite3.OperationalError``（不是 ValueError），让内核启动或 ``thread/list``
    直接变成内部错误；降级后损坏的 JSON 走既有 ``_IndexedMetadataError``
    重建路径，其它文本列由读取方按陈旧值处理。
    """
    return raw.decode("utf-8", "replace")


class PersistenceIndex:
    @staticmethod
    def _ensure_wal(connection: sqlite3.Connection) -> None:
        """Read the current mode first; only switch to WAL when it is not active.

        SQLite's journal_mode write can fail immediately with SQLITE_BUSY when
        another connection holds a write transaction on a non-WAL database,
        without honoring busy_timeout. Retry only that bounded, transient case
        so a legitimately released lock resolves and an unreleased lock still
        fails within the configured timeout.
        """
        deadline = time.monotonic() + _JOURNAL_MODE_RETRY_SECONDS
        delay = _JOURNAL_MODE_RETRY_INITIAL_SECONDS
        while True:
            try:
                current = connection.execute("PRAGMA journal_mode").fetchone()
                mode = str(current[0]).lower() if current is not None else ""
                if mode == "wal":
                    return
                switched = connection.execute("PRAGMA journal_mode=WAL").fetchone()
                switched_mode = str(switched[0]).lower() if switched is not None else ""
                if switched_mode != "wal":
                    raise PersistenceUnavailableError(_WAL_UNAVAILABLE_MESSAGE)
                return
            except sqlite3.OperationalError as error:
                message = str(error).lower()
                if "locked" not in message and "busy" not in message:
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise PersistenceUnavailableError(_WAL_LOCK_TIMEOUT_MESSAGE) from None
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, _JOURNAL_MODE_RETRY_MAX_SECONDS)

    def __init__(self, path: Path) -> None:
        self.path = Path(path).absolute()
        ensure_private_directory(self.path.parent)
        self._restrict_sidecars()
        try:
            descriptor = open_private_file(self.path, os.O_RDWR | os.O_EXCL)
        except FileExistsError:
            restrict_private_file(self.path)
        else:
            os.close(descriptor)
        with self.connection() as connection:
            self._ensure_wal(connection)
            connection.execute("BEGIN IMMEDIATE")
            try:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version > SCHEMA_VERSION:
                    raise ValueError("会话索引版本较新，请使用兼容的应用版本")
                if version < 1:
                    for statement in (
                        """CREATE TABLE threads (
                            id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE,
                            rollout_path TEXT NOT NULL, title TEXT NOT NULL,
                            project_id TEXT, archived INTEGER NOT NULL DEFAULT 0,
                            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                            last_turn_id TEXT, metadata_json TEXT NOT NULL,
                            indexed_size INTEGER NOT NULL, indexed_mtime_ns INTEGER NOT NULL
                        )""",
                        "CREATE INDEX threads_listing ON threads(archived, updated_at DESC, id DESC)",
                        "CREATE INDEX threads_project ON threads(project_id, archived, updated_at DESC, id DESC)",
                        """CREATE TABLE turns (
                            thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                            turn_id TEXT NOT NULL, status TEXT NOT NULL,
                            first_ordinal INTEGER NOT NULL, last_ordinal INTEGER NOT NULL,
                            metadata_json TEXT NOT NULL,
                            PRIMARY KEY(thread_id, turn_id)
                        )""",
                        "CREATE INDEX turns_listing ON turns(thread_id, first_ordinal, turn_id)",
                        """CREATE TABLE events (
                            cursor INTEGER PRIMARY KEY AUTOINCREMENT,
                            event_id TEXT NOT NULL UNIQUE, method TEXT NOT NULL,
                            thread_id TEXT, params_json TEXT NOT NULL
                        )""",
                        "CREATE INDEX events_thread ON events(thread_id, cursor)",
                        "CREATE TABLE checkpoints (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
                    ):
                        connection.execute(statement)
                    connection.execute("PRAGMA user_version=1")
                    version = 1
                if version < 2:
                    for statement in (
                        """CREATE TABLE approvals (
                            approval_id TEXT NOT NULL,
                            thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                            item_id TEXT NOT NULL, turn_id TEXT NOT NULL, tool_name TEXT NOT NULL,
                            deadline REAL NOT NULL, params_digest TEXT NOT NULL,
                            decision TEXT, status TEXT NOT NULL, execution_state TEXT NOT NULL,
                            PRIMARY KEY(approval_id, thread_id, item_id)
                        )""",
                        "CREATE INDEX approvals_lookup ON approvals(approval_id)",
                        "CREATE INDEX approvals_expiry ON approvals(decision, deadline, thread_id)",
                        "CREATE INDEX approvals_thread ON approvals(thread_id, decision)",
                    ):
                        connection.execute(statement)
                    connection.execute("UPDATE threads SET indexed_size=-1")
                    connection.execute("PRAGMA user_version=2")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            connection.execute("CREATE INDEX IF NOT EXISTS events_method_cursor ON events(method,cursor)")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        global _LIVE_CONNECTIONS
        with _CONNECTION_STATE:
            _LIVE_CONNECTIONS += 1
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.text_factory = _decode_text
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=10000")
            connection.execute("PRAGMA synchronous=FULL")
            yield connection
        finally:
            try:
                if connection is not None:
                    connection.close()
            finally:
                with _CONNECTION_STATE:
                    _LIVE_CONNECTIONS -= 1

    def _restrict_sidecars(self) -> None:
        # 只在进程内没有活跃索引连接时收紧遗留 sidecar；事务内关闭 sidecar
        # 描述符会释放 SQLite 的 POSIX WAL 锁。新建的 WAL/SHM 由 SQLite 继承
        # 数据库的 0600 权限，无需在事务内再次打开。
        with _CONNECTION_STATE:
            if _LIVE_CONNECTIONS:
                return
            for path in (self.path.with_name(self.path.name + "-wal"),
                         self.path.with_name(self.path.name + "-shm")):
                try:
                    restrict_private_file(path)
                except FileNotFoundError:
                    pass

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
