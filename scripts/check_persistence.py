#!/usr/bin/env python3
"""核对 SQLite 投影索引的迁移、私有权限与连接边界。

persistence.py 是可重建的派生索引：日志才是事实源。版本迁移、WAL、私有
sidecar 权限、宽容解码与逐操作连接任一被删改都不会触发构建失败，因此静态固定。

会话投影只在会话文件变化后重建：投影内容新增派生字段时，已有会话要靠投影内容版本
失效一次。这里同时固定该版本的记录位置、失效范围与启动顺序。
"""

from __future__ import annotations

import ast
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/persistence.py"
SESSION = "harness/src/boss_harness/session.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
sys.path.insert(0, str(ROOT / "harness/src"))

import boss_harness.session as session_module  # noqa: E402
import boss_harness.persistence as persistence_module  # noqa: E402
import boss_harness.private_files as private_files_module  # noqa: E402
import boss_harness.__main__ as entry_module  # noqa: E402
from boss_harness.persistence import (  # noqa: E402
    PersistenceIndex,
    PersistenceUnavailableError,
    _decode_text,
)

CONSTANT_FRAGMENTS = (
    "SCHEMA_VERSION = 2\n",
)
DECODE_FRAGMENTS = (
    # 索引可能被外部改写：非法 UTF-8 降级为 U+FFFD，而不是让读取变成内部错误。
    'return raw.decode("utf-8", "replace")',
)
INIT_FRAGMENTS = (
    "self.path = Path(path).absolute()",
    "ensure_private_directory(self.path.parent)",
    "descriptor = open_private_file(self.path, os.O_RDWR | os.O_EXCL)",
    "except FileExistsError:",
    "restrict_private_file(self.path)",
    "self._ensure_wal(connection)",
    'connection.execute("BEGIN IMMEDIATE")',
    # 更新的索引版本必须拒绝打开，不能按旧结构误读。
    "if version > SCHEMA_VERSION:",
    'raise ValueError("会话索引版本较新，请使用兼容的应用版本")',
    "if version < 1:",
    'connection.execute("PRAGMA user_version=1")',
    "if version < 2:",
    'connection.execute("UPDATE threads SET indexed_size=-1")',
    'connection.execute("PRAGMA user_version=2")',
    "connection.commit()",
    "connection.rollback()",
    'connection.execute("CREATE INDEX IF NOT EXISTS events_method_cursor ON events(method,cursor)")',
)
WAL_RETRY_FRAGMENTS = (
    "def _ensure_wal(connection: sqlite3.Connection) -> None:",
    'current = connection.execute("PRAGMA journal_mode").fetchone()',
    'if mode == "wal":',
    "return",
    'switched = connection.execute("PRAGMA journal_mode=WAL").fetchone()',
    'if switched_mode != "wal":',
    'raise PersistenceUnavailableError(_WAL_UNAVAILABLE_MESSAGE)',
    '"locked" not in message and "busy" not in message',
    "time.sleep(min(delay, remaining))",
    'raise PersistenceUnavailableError(_WAL_LOCK_TIMEOUT_MESSAGE) from None',
    "delay = min(delay * 2, _JOURNAL_MODE_RETRY_MAX_SECONDS)",
)
FIXED_ERROR_FRAGMENTS = (
    "class PersistenceUnavailableError(ValueError):",
    '_WAL_UNAVAILABLE_MESSAGE = "会话索引无法启用 WAL；确认状态目录可写且未被其他进程占用，然后重新连接。"',
    '_WAL_LOCK_TIMEOUT_MESSAGE = "会话索引等待写锁超时；确认没有其他进程长期占用状态目录，然后重新连接。"',
)
SCHEMA_FRAGMENTS = (
    "id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE,",
    "rollout_path TEXT NOT NULL, title TEXT NOT NULL,",
    "indexed_size INTEGER NOT NULL, indexed_mtime_ns INTEGER NOT NULL",
    "PRIMARY KEY(thread_id, turn_id)",
    "event_id TEXT NOT NULL UNIQUE, method TEXT NOT NULL,",
    "PRIMARY KEY(approval_id, thread_id, item_id)",
    "REFERENCES threads(id) ON DELETE CASCADE",
    "checkpoints (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
)
CONNECTION_FRAGMENTS = (
    # 每次操作独占连接：worker 线程之间不共享游标或未提交事务。
    "connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)",
    "connection.row_factory = sqlite3.Row",
    "connection.text_factory = _decode_text",
    'connection.execute("PRAGMA foreign_keys=ON")',
    'connection.execute("PRAGMA busy_timeout=10000")',
    'connection.execute("PRAGMA synchronous=FULL")',
    "connection.close()",
)
SIDECAR_FRAGMENTS = (
    'self.path.with_name(self.path.name + "-wal")',
    'self.path.with_name(self.path.name + "-shm")',
    "except FileNotFoundError:",
)
TRANSACTION_FRAGMENTS = (
    'connection.execute("BEGIN IMMEDIATE")',
    "connection.commit()",
    "connection.rollback()",
)
LOCK_PROBE = """
import sqlite3
import sys

connection = sqlite3.connect(sys.argv[1], timeout=0, isolation_level=None)
connection.execute("PRAGMA busy_timeout=250")
try:
    connection.execute("BEGIN IMMEDIATE")
except sqlite3.OperationalError as error:
    print("locked" if "locked" in str(error) else f"error:{error}")
else:
    connection.execute("ROLLBACK")
    print("acquired")
finally:
    connection.close()
"""
# 投影内容版本：先比对记录，只让含位置记录的已索引会话失效，最后写回版本；同一事务。
PROJECTION_FRAGMENTS = (
    "def _expire_outdated_projections(self) -> None:",
    "with self._lock, self._index.transaction() as connection:",
    "\"SELECT value FROM checkpoints WHERE name='threadProjection'\").fetchone()",
    'if row is not None and row["value"] == THREAD_PROJECTION_VERSION:',
    "return",
    'for indexed in connection.execute("SELECT id FROM threads WHERE indexed_size>=0").fetchall():',
    "if not isinstance(thread_id, str) or not _THREAD_ID.fullmatch(thread_id):",
    'outdated = _log_mentions_leaf(self.root / f"{thread_id}.jsonl")',
    "except FileNotFoundError:",
    "continue",
    "except OSError:",
    "outdated = True",
    "if outdated:",
    '"UPDATE threads SET indexed_size=-1,indexed_mtime_ns=-1 WHERE id=?", (thread_id,))',
    "\"INSERT INTO checkpoints(name,value) VALUES('threadProjection',?) \"",
    '"ON CONFLICT(name) DO UPDATE SET value=excluded.value", (THREAD_PROJECTION_VERSION,))',
)
# 字节扫描：两种分隔写法、分块读取并保留跨块尾部；不解析日志。
SCAN_FRAGMENTS = (
    'THREAD_PROJECTION_VERSION = "2"\n',
    "_LEAF_RECORD_MARKERS = tuple(",
    'f\'"type":{separator}"{LEAF_ENTRY_TYPE}"\'.encode("ascii") for separator in ("", " "))',
    "def _log_mentions_leaf(path: Path) -> bool:",
    "overlap = max(len(marker) for marker in _LEAF_RECORD_MARKERS) - 1",
    'with path.open("rb") as handle:',
    "while chunk := handle.read(1 << 20):",
    "window = tail + chunk",
    "if any(marker in window for marker in _LEAF_RECORD_MARKERS):",
    "return True",
    "tail = window[-overlap:]",
    "return False",
)
# 启动顺序：先恢复未完成的删除，再让过期投影失效，随后由刷新重建。
STARTUP_ORDER = (
    "self._index = PersistenceIndex(self.database_path)",
    "self._recover_deletions()",
    "self._cleanup_checkpoint_temporaries()",
    "self._expire_outdated_projections()",
    "self._refresh_threads()",
    "self._sync_events()",
)

DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "日志是事实源，SQLite 是可重建索引"),
    (TECHNICAL_REFERENCE, "会话和事件 JSONL 的冷读、事件索引重建及删除清理对无效 UTF-8、JSON、重复对象键、非有限浮点、孤立 Unicode 代理项及无效记录结构严格失败"),
    (TECHNICAL_REFERENCE, "历史错计数可退出应用后运行 `boss-harness --repair-state` 从日志重建"),
    (TECHNICAL_REFERENCE, "遗留 WAL / SHM 只在进程内没有活跃索引连接时收紧"),
    (TECHNICAL_REFERENCE, "`BEGIN IMMEDIATE` 与事务内都不得再打开或关闭 sidecar"),
    (TECHNICAL_REFERENCE, "身份变化只按 1 秒单调截止时间有界重试"),
    (USER_GUIDE, "自检不创建状态目录、不修改权限、不读取会话、不写入索引，与 `--repair-state` 互斥。"),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "PersistenceIndex":
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"{MODULE} 缺少方法 PersistenceIndex.{name}")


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


def _sequence(fragments: tuple[str, ...], text: str, label: str) -> int:
    # 片段可重复（如多个 continue）：从上一个片段之后继续查找。
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"索引持久化行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"索引持久化行为变化 {label}：期望错误 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"索引持久化行为变化 {label}：期望错误 {message!r}，实际未抛出")


def _expect_persistence_error(call, message: str, label: str) -> int:
    try:
        call()
    except PersistenceUnavailableError as error:
        if str(error) != message:
            raise ValueError(
                f"索引持久化行为变化 {label}：期望错误 {message!r}，实际 {str(error)!r}") from None
        return 1
    except Exception as error:
        raise ValueError(
            f"索引持久化行为变化 {label}：期望 PersistenceUnavailableError，实际 "
            f"{type(error).__name__}") from None
    raise ValueError(f"索引持久化行为变化 {label}：未抛出 PersistenceUnavailableError")


def _expect_raises(call, kind: type[BaseException], label: str) -> int:
    try:
        call()
    except kind:
        return 1
    except Exception as error:
        raise ValueError(
            f"索引持久化行为变化 {label}：期望 {kind.__name__}，实际 "
            f"{type(error).__name__}") from None
    raise ValueError(f"索引持久化行为变化 {label}：未抛出 {kind.__name__}")


def _database(temporary: str) -> Path:
    return Path(temporary) / "state" / "state.sqlite3"


def _private_parent(path: Path) -> None:
    path.parent.mkdir(parents=True)
    os.chmod(path.parent, 0o700)


def _thread_row(thread_id: str, session_id: str) -> tuple:
    return (thread_id, session_id, f"/tmp/{thread_id}.jsonl", "标题", None, 0,
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "{}", 0, 0)


THREAD_COLUMNS = ("id,session_id,rollout_path,title,project_id,archived,created_at,"
                  "updated_at,last_turn_id,metadata_json,indexed_size,indexed_mtime_ns")


def _behavior_checks() -> int:
    checked = 0
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        index = PersistenceIndex(path)
        checked += _expect_value(stat.S_IMODE(path.stat().st_mode), 0o600, "索引文件权限")
        checked += _expect_value(stat.S_IMODE(path.parent.stat().st_mode), 0o700,
                                 "状态目录权限")
        with index.connection() as connection:
            checked += _expect_value(connection.execute("PRAGMA user_version").fetchone()[0],
                                     2, "新建索引版本")
            tables = {row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            checked += _expect_value(
                {"threads", "turns", "events", "checkpoints", "approvals"} - tables, set(),
                "必需表")
            indexes = {row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index'")}
            checked += _expect_value(
                {"threads_listing", "threads_project", "turns_listing", "events_thread",
                 "events_method_cursor", "approvals_lookup", "approvals_expiry",
                 "approvals_thread"} - indexes, set(), "必需索引")
            checked += _expect_value(connection.execute("PRAGMA foreign_keys").fetchone()[0],
                                     1, "外键启用")
            checked += _expect_value(connection.execute("PRAGMA busy_timeout").fetchone()[0],
                                     10_000, "忙等超时")
            checked += _expect_value(connection.execute("PRAGMA synchronous").fetchone()[0],
                                     2, "同步级别")
            checked += _expect_value(connection.execute("PRAGMA journal_mode").fetchone()[0],
                                     "wal", "WAL 模式")
        with index.connection() as first, index.connection() as second:
            checked += _expect_value(first is not second, True, "逐操作连接")

        with index.transaction() as connection:
            connection.execute("INSERT INTO checkpoints(name,value) VALUES('committed','1')")
        with index.connection() as connection:
            checked += _expect_value(connection.execute(
                "SELECT value FROM checkpoints WHERE name='committed'").fetchone()[0], "1",
                "事务提交")
        try:
            with index.transaction() as connection:
                connection.execute("INSERT INTO checkpoints(name,value) VALUES('rolled','1')")
                raise RuntimeError("回滚")
        except RuntimeError:
            pass
        with index.connection() as connection:
            checked += _expect_value(connection.execute(
                "SELECT value FROM checkpoints WHERE name='rolled'").fetchone(), None,
                "事务回滚")

        with index.transaction() as connection:
            connection.execute(f"INSERT INTO threads ({THREAD_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                               _thread_row("thread-1", "session-1"))
            connection.execute(
                "INSERT INTO turns (thread_id,turn_id,status,first_ordinal,last_ordinal,"
                "metadata_json) VALUES (?,?,?,?,?,?)",
                ("thread-1", "turn-1", "running", 0, 0, "{}"))
            connection.execute(
                "INSERT INTO events(event_id,method,params_json) VALUES (?,?,?)",
                ("e" * 32, "turn/started", "{}"))
        try:
            with index.transaction() as connection:
                connection.execute(
                    "INSERT INTO events(event_id,method,params_json) VALUES (?,?,?)",
                    ("e" * 32, "turn/started", "{}"))
        except sqlite3.IntegrityError:
            checked += 1
        else:
            raise ValueError("索引持久化行为变化 事件唯一约束：期望拒绝，实际写入成功")
        try:
            with index.transaction() as connection:
                connection.execute(
                    f"INSERT INTO threads ({THREAD_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    _thread_row("thread-2", "session-1"))
        except sqlite3.IntegrityError:
            checked += 1
        else:
            raise ValueError("索引持久化行为变化 会话唯一约束：期望拒绝，实际写入成功")
        with index.transaction() as connection:
            connection.execute("DELETE FROM threads WHERE id='thread-1'")
        with index.connection() as connection:
            checked += _expect_value(connection.execute(
                "SELECT COUNT(*) FROM turns WHERE thread_id='thread-1'").fetchone()[0], 0,
                "外键级联删除")

        with index.transaction() as connection:
            connection.execute(
                "INSERT INTO checkpoints(name,value) VALUES(CAST(? AS TEXT),'x')", (b"\xff",))
        with index.connection() as connection:
            row = connection.execute(
                "SELECT name FROM checkpoints WHERE value='x'").fetchone()
            checked += _expect_value(row["name"], "�", "非法 UTF-8 降级")

        checked += _expect_value(_decode_text(b"ok"), "ok", "解码合法文本")
        checked += _expect_value(_decode_text(b"\xff"), "�", "解码非法字节")
        checked += _expect_value(_decode_text("中文".encode("utf-8")), "中文", "解码非 ASCII")

    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        connection = sqlite3.connect(path)
        connection.executescript(
            "CREATE TABLE threads (id TEXT PRIMARY KEY, indexed_size INTEGER NOT NULL);"
            "CREATE TABLE events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL);"
            "PRAGMA user_version=1;")
        connection.execute("INSERT INTO threads(id,indexed_size) VALUES('aaaaaaaaaaaa',9)")
        connection.commit()
        connection.close()
        os.chmod(path, 0o600)
        index = PersistenceIndex(path)
        with index.connection() as connection:
            checked += _expect_value(connection.execute("PRAGMA user_version").fetchone()[0],
                                     2, "版本 1 迁移完成")
            tables = {row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            checked += _expect_value("approvals" in tables, True, "迁移创建批准表")
            checked += _expect_value(connection.execute(
                "SELECT indexed_size FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0], -1,
                "迁移失效旧索引")
            checked += _expect_value(connection.execute(
                "SELECT id FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0],
                "aaaaaaaaaaaa", "迁移保留数据")
        again = PersistenceIndex(path)
        with again.connection() as connection:
            checked += _expect_value(connection.execute("PRAGMA user_version").fetchone()[0],
                                     2, "重复打开幂等")

    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA user_version=3")
        connection.commit()
        connection.close()
        os.chmod(path, 0o600)
        checked += _expect_error(lambda: PersistenceIndex(path),
                                 "会话索引版本较新，请使用兼容的应用版本", "未来版本拒绝")

    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        index = PersistenceIndex(path)
        with index.transaction() as connection:
            connection.execute("INSERT INTO checkpoints(name,value) VALUES('wal','1')")
            for suffix in ("-wal", "-shm"):
                sidecar = path.with_name(path.name + suffix)
                checked += _expect_value(stat.S_IMODE(sidecar.lstat().st_mode), 0o600,
                                         f"sidecar 权限 {suffix}")
            probe = subprocess.run(
                [sys.executable, "-c", LOCK_PROBE, str(path)],
                capture_output=True, text=True, timeout=30,
            )
            checked += _expect_value(
                (probe.returncode, probe.stdout.strip()), (0, "locked"),
                "跨进程 writer 锁")
        with index.connection() as connection:
            checked += _expect_value(connection.execute(
                "SELECT value FROM checkpoints WHERE name='wal'").fetchone()[0], "1",
                "跨进程锁测试后提交")

    # DELETE 模式持写锁期间创建索引：锁释放后应在有界重试内完成 WAL 切换，
    # 且旧模式下的建表与 v1 -> v2 迁移仍由单一事务原子完成。
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        holder = sqlite3.connect(path, isolation_level=None)
        holder.execute("PRAGMA journal_mode=DELETE")
        holder.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, indexed_size INTEGER NOT NULL)")
        holder.execute("CREATE TABLE events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL)")
        holder.execute("PRAGMA user_version=1")
        holder.execute("INSERT INTO threads(id,indexed_size) VALUES('aaaaaaaaaaaa',9)")
        holder.commit()
        holder.execute("BEGIN IMMEDIATE")
        result: list[tuple[str, object]] = []
        retry_seen = threading.Event()
        original_sleep = time.sleep

        def open_after_release() -> None:
            started = time.monotonic()
            try:
                index = PersistenceIndex(path)
                elapsed = time.monotonic() - started
                result.append(("ok", (round(elapsed, 3), index)))
            except Exception as error:
                result.append(("error", error))

        def observe_retry(seconds: float) -> None:
            retry_seen.set()
            original_sleep(seconds)

        with patch.object(persistence_module.time, "sleep", observe_retry):
            worker = threading.Thread(target=open_after_release)
            worker.start()
            contended = retry_seen.wait(timeout=5)
            holder.rollback()
            holder.close()
            worker.join(timeout=15)
        checked += _expect_value(
            (worker.is_alive(), contended, len(result), result[0][0] if result else None),
            (False, True, 1, "ok"), "DELETE 锁释放后构造")
        if result and result[0][0] == "ok":
            index = result[0][1][1]
            elapsed = result[0][1][0]
            checked += _expect_value(elapsed < 5, True, "DELETE 锁释放后构造时限")
            with index.connection() as connection:
                checked += _expect_value(
                    connection.execute("PRAGMA journal_mode").fetchone()[0], "wal",
                    "DELETE 锁释放后切换 WAL")
                checked += _expect_value(
                    connection.execute("PRAGMA user_version").fetchone()[0], 2,
                    "DELETE 锁释放后迁移版本")
                checked += _expect_value(
                    connection.execute(
                        "SELECT indexed_size FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0],
                    -1, "DELETE 锁释放后旧索引失效")
                checked += _expect_value(
                    "approvals" in {row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")},
                    True, "DELETE 锁释放后批准表")
                for suffix in ("-wal", "-shm"):
                    sidecar = path.with_name(path.name + suffix)
                    if sidecar.exists():
                        checked += _expect_value(
                            stat.S_IMODE(sidecar.lstat().st_mode), 0o600,
                            f"迁移后 sidecar 权限 {suffix}")
        else:
            raise ValueError(f"索引持久化行为变化 DELETE 锁释放后构造：{result!r}")

    # 多线程首次构造同一状态目录不得因 PRAGMA journal_mode 竞态抛出 locked。
    # 单轮命中率较低，重复多轮提高对旧实现的复现率。
    with TemporaryDirectory() as temporary:
        created: list[tuple[str, object]] = []
        lock = threading.Lock()
        for trial in range(16):
            path = Path(temporary) / f"trial-{trial}" / "state" / "state.sqlite3"
            path.parent.mkdir(parents=True)
            os.chmod(path.parent, 0o700)
            barrier = threading.Barrier(8)

            def initialize(current_path: Path = path) -> None:
                barrier.wait()
                try:
                    index = PersistenceIndex(current_path)
                    outcome: tuple[str, object] = ("ok", index)
                except Exception as error:
                    outcome = ("error", error)
                with lock:
                    created.append(outcome)

            workers = [threading.Thread(target=initialize) for _ in range(8)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=20)
            checked += _expect_value(
                (all(not worker.is_alive() for worker in workers),
                 [item[0] for item in created]),
                (True, ["ok"] * len(created)), f"多线程首次构造 {trial + 1}")
            if any(item[0] != "ok" for item in created):
                break
            created.clear()
        checked += _expect_value(len(created), 0, "多线程首次构造全部完成")
        last_path = Path(temporary) / f"trial-{trial}" / "state" / "state.sqlite3"
        with PersistenceIndex(last_path).connection() as connection:
            checked += _expect_value(
                connection.execute("PRAGMA journal_mode").fetchone()[0], "wal",
                "多线程首次构造后 WAL")
            checked += _expect_value(
                connection.execute("PRAGMA user_version").fetchone()[0], 2,
                "多线程首次构造后版本")

    # 既有 WAL sidecar 权限仍应收紧为 0600，迁移保留既有数据。
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        holder = sqlite3.connect(path, isolation_level=None)
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, indexed_size INTEGER NOT NULL)")
        holder.execute(
            "CREATE TABLE events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL)")
        holder.execute("PRAGMA user_version=1")
        holder.execute("INSERT INTO threads(id,indexed_size) VALUES('aaaaaaaaaaaa',9)")
        holder.commit()
        # 保持连接打开使 -wal / -shm 存在，再人为放宽权限模拟遗留文件。
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            os.chmod(sidecar, 0o644)
        identities = {
            suffix: path.with_name(path.name + suffix).lstat().st_ino
            for suffix in ("-wal", "-shm")
        }
        index = PersistenceIndex(path)
        with index.connection() as connection:
            checked += _expect_value(
                connection.execute("PRAGMA user_version").fetchone()[0], 2,
                "遗留 sidecar 迁移版本")
            checked += _expect_value(
                connection.execute(
                    "SELECT indexed_size FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0],
                -1, "遗留 sidecar 迁移失效旧索引")
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            checked += _expect_value(
                (sidecar.lstat().st_ino, stat.S_IMODE(sidecar.lstat().st_mode)),
                (identities[suffix], 0o600), f"遗留 sidecar 权限 {suffix}")
        holder.close()

    # v1 -> v2 迁移中途失败时必须回滚整个迁移事务，不留半迁移状态。
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        connection = sqlite3.connect(path, isolation_level=None)
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, indexed_size INTEGER NOT NULL)")
        connection.execute(
            "CREATE TABLE events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL)")
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO threads(id,indexed_size) VALUES('aaaaaaaaaaaa',9)")
        connection.execute(
            "CREATE TRIGGER block_v1_migration BEFORE UPDATE ON threads "
            "BEGIN SELECT RAISE(ABORT, 'blocked'); END")
        connection.commit()
        connection.close()
        os.chmod(path, 0o600)
        checked += _expect_raises(
            lambda: PersistenceIndex(path),
            sqlite3.DatabaseError,
            "v1 迁移失败传播",
        )
        with sqlite3.connect(path, isolation_level=None) as inspected:
            checked += _expect_value(
                inspected.execute("PRAGMA user_version").fetchone()[0], 1,
                "迁移失败保留版本 1")
            checked += _expect_value(
                inspected.execute(
                    "SELECT indexed_size FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0],
                9, "迁移失败保留旧索引值")
            tables = {row[0] for row in inspected.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            checked += _expect_value("approvals" in tables, False, "迁移失败不创建批准表")
            indexes = {row[0] for row in inspected.execute(
                "SELECT name FROM sqlite_master WHERE type='index'")}
            checked += _expect_value(
                "events_method_cursor" in indexes, False, "迁移失败不创建事件索引")
            inspected.execute("DROP TRIGGER block_v1_migration")
        recovered = PersistenceIndex(path)
        with recovered.connection() as connection:
            checked += _expect_value(
                connection.execute("PRAGMA user_version").fetchone()[0], 2,
                "移除阻塞后迁移完成")
            checked += _expect_value(
                connection.execute(
                    "SELECT indexed_size FROM threads WHERE id='aaaaaaaaaaaa'").fetchone()[0],
                -1, "移除阻塞后旧索引失效")
            checked += _expect_value(
                "events_method_cursor" in {
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='index'")},
                True, "移除阻塞后创建事件索引")

    # 已经为 WAL 时先读模式，不应重复执行写模式切换。
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        initial = sqlite3.connect(path, isolation_level=None)
        initial.executescript(
            "CREATE TABLE threads (id TEXT PRIMARY KEY, indexed_size INTEGER NOT NULL);"
            "CREATE TABLE events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL);"
            "PRAGMA user_version=1;"
            "PRAGMA journal_mode=WAL;")
        initial.close()
        os.chmod(path, 0o600)
        statements: list[str] = []
        original_connection = sqlite3.connect

        class TracedConnection(sqlite3.Connection):
            def execute(self, sql: str, *args, **kwargs):
                statements.append(sql)
                return super().execute(sql, *args, **kwargs)

        def connect_traced(*args, **kwargs):
            kwargs["factory"] = TracedConnection
            return original_connection(*args, **kwargs)

        sqlite3.connect = connect_traced
        try:
            PersistenceIndex(path)
        finally:
            sqlite3.connect = original_connection
        checked += _expect_value(
            (sum("PRAGMA journal_mode" == item for item in statements),
             sum("PRAGMA journal_mode=WAL" == item for item in statements)),
            (1, 0), "WAL 已启用时避免切换")

    # SQLite 可能接受 journal_mode=WAL 但返回原模式而不抛异常；必须读取返回值并失败关闭。
    with TemporaryDirectory() as temporary:
        path = _database(temporary)
        _private_parent(path)
        connection = sqlite3.connect(f"file:{path}?vfs=unix-none", uri=True, isolation_level=None)
        try:
            connection.execute("CREATE TABLE threads (id TEXT PRIMARY KEY)")
            checked += _expect_persistence_error(
                lambda: PersistenceIndex._ensure_wal(connection),
                "会话索引无法启用 WAL；确认状态目录可写且未被其他进程占用，然后重新连接。",
                "WAL 返回非 wal",
            )
        finally:
            connection.close()

    # 锁等待耗尽必须转成固定、可安全展示的异常；非锁 OperationalError 不得重试。
    class _ModeResult:
        def __init__(self, value: str) -> None:
            self.value = value

        def fetchone(self) -> tuple[str]:
            return (self.value,)

    class _LockedConnection:
        def execute(self, statement: str) -> _ModeResult:
            if statement == "PRAGMA journal_mode":
                return _ModeResult("delete")
            raise sqlite3.OperationalError("database is locked")

    with patch.object(persistence_module.time, "monotonic", side_effect=[0.0, 20.0]):
        checked += _expect_persistence_error(
            lambda: PersistenceIndex._ensure_wal(_LockedConnection()),
            "会话索引等待写锁超时；确认没有其他进程长期占用状态目录，然后重新连接。",
            "锁等待超时固定异常",
        )

    class _BrokenConnection:
        def execute(self, statement: str) -> _ModeResult:
            if statement == "PRAGMA journal_mode":
                return _ModeResult("delete")
            raise sqlite3.OperationalError("disk I/O error")

    sleeps: list[float] = []
    with patch.object(persistence_module.time, "sleep", sleeps.append):
        try:
            PersistenceIndex._ensure_wal(_BrokenConnection())
        except sqlite3.OperationalError as error:
            checked += _expect_value(str(error), "disk I/O error", "非锁错误原样传播")
        else:
            raise ValueError("索引持久化行为变化 非锁错误：期望传播 OperationalError")
    checked += _expect_value(sleeps, [], "非锁错误不重试")

    # 入口必须把未转换的 SQLite 错误收敛为固定启动失败文案，且不回显原始路径。
    stderr = io.StringIO()
    with TemporaryDirectory() as temporary, \
            patch.object(entry_module, "_build_config", return_value=object()), \
            patch.object(entry_module, "build_provider", return_value=None), \
            patch.object(entry_module, "Harness",
                         side_effect=sqlite3.OperationalError("database is locked /private/secret")), \
            redirect_stderr(stderr):
        code = entry_module.main(
            ["--provider", "none", "--state-dir", str(Path(temporary) / "state")])
    text = stderr.getvalue()
    checked += _expect_value(
        (code, "启动失败（OperationalError）：会话索引无法初始化" in text,
         "/private/secret" not in text, "Traceback" not in text),
        (2, True, True, True), "SQLite 启动失败固定文案与脱敏")

    # sidecar 在 lstat 与 open 之间被删除并重建：身份变化应短暂重试后收紧新文件。
    with TemporaryDirectory() as temporary:
        sidecar = Path(temporary) / "state.sqlite3-shm"
        sidecar.write_bytes(b"old")
        os.chmod(sidecar, 0o644)
        original_identity = sidecar.lstat().st_ino
        original_open = os.open
        replacements: list[int] = []

        def replace_before_open(target, flags, mode=0o777, *, dir_fd=None):
            if Path(target) == sidecar and not replacements:
                replacement = sidecar.with_name(sidecar.name + ".replacement")
                descriptor = original_open(
                    replacement, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                try:
                    os.write(descriptor, b"new")
                finally:
                    os.close(descriptor)
                os.chmod(replacement, 0o644)
                sidecar.unlink()
                os.replace(replacement, sidecar)
                replacements.append(sidecar.lstat().st_ino)
            return original_open(target, flags, mode, dir_fd=dir_fd)

        with patch.object(private_files_module.os, "open", replace_before_open):
            private_files_module.restrict_private_file(sidecar)
        checked += _expect_value(
            (len(replacements), sidecar.lstat().st_ino != original_identity,
             sidecar.read_bytes(), stat.S_IMODE(sidecar.lstat().st_mode)),
            (1, True, b"new", 0o600), "sidecar 删除重建后收紧")

    # 身份变化重试不得放过符号链接替换；链接本身与目标权限都保持不被改写。
    with TemporaryDirectory() as temporary:
        target = Path(temporary) / "target"
        target.write_bytes(b"target")
        os.chmod(target, 0o644)
        sidecar = Path(temporary) / "state.sqlite3-wal"
        sidecar.write_bytes(b"old")
        os.chmod(sidecar, 0o644)
        original_open = os.open
        replaced: list[bool] = []

        def symlink_before_open(path_value, flags, mode=0o777, *, dir_fd=None):
            if Path(path_value) == sidecar and not replaced:
                sidecar.unlink()
                sidecar.symlink_to(target)
                replaced.append(True)
            return original_open(path_value, flags, mode, dir_fd=dir_fd)

        with patch.object(private_files_module.os, "open", symlink_before_open):
            checked += _expect_raises(
                lambda: private_files_module.restrict_private_file(sidecar),
                OSError,
                "sidecar 符号链接替换拒绝",
            )
        checked += _expect_value(
            (sidecar.is_symlink(), stat.S_IMODE(target.lstat().st_mode), len(replaced)),
            (True, 0o644, 1), "sidecar 符号链接替换不重试改写")

    # lstat 之后、restrict_private_file 之前 sidecar 被并发关闭的连接删除：
    # 可重建的 -shm 不应阻断 SessionStore 构造。
    with TemporaryDirectory() as temporary:
        root = (Path(temporary) / "state" / "sessions").resolve()
        root.mkdir(parents=True)
        os.chmod(root.parent, 0o700)
        os.chmod(root, 0o700)
        shm = root.parent / "state.sqlite3-shm"
        shm.write_bytes(b"")
        os.chmod(shm, 0o644)
        seen: list[str] = []
        original_lstat = Path.lstat

        def lstat_then_vanish(path: Path):
            result = original_lstat(path)
            if path == shm and not seen:
                seen.append(str(path))
                path.unlink()
            return result

        with patch.object(Path, "lstat", lstat_then_vanish):
            session_module.SessionStore(root)
        checked += _expect_value(seen, [str(shm)], "sidecar 消失时序触发")

        wal = root.parent / "state.sqlite3-wal"
        wal.write_bytes(b"")
        os.chmod(wal, 0o644)
        permission_error = PermissionError("模拟权限错误")
        original_session_restrict = session_module.restrict_private_file
        original_persistence_restrict = persistence_module.restrict_private_file

        def fail_permission(original, path: Path) -> None:
            if path == wal:
                raise permission_error
            original(path)

        with patch.object(session_module, "restrict_private_file",
                          lambda path: fail_permission(original_session_restrict, path)), \
                patch.object(persistence_module, "restrict_private_file",
                             lambda path: fail_permission(original_persistence_restrict, path)):
            checked += _expect_raises(
                lambda: session_module.SessionStore(root),
                PermissionError,
                "sidecar 非缺少错误继续传播",
            )
    return checked


def check_persistence() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(DECODE_FRAGMENTS, module, MODULE)
    checked += _expect(INIT_FRAGMENTS, module, MODULE)
    checked += _expect(SCHEMA_FRAGMENTS, module, MODULE)
    checked += _expect(CONNECTION_FRAGMENTS, module, MODULE)
    checked += _expect(SIDECAR_FRAGMENTS, module, MODULE)
    tree = ast.parse(module)
    transaction = _method(tree, module, "transaction")
    checked += _expect(TRANSACTION_FRAGMENTS, transaction, MODULE)
    if "_restrict_sidecars" in transaction:
        raise ValueError(f"{MODULE} 的事务不得在 BEGIN IMMEDIATE 后打开或关闭 sidecar")
    checked += 1
    sidecars = _method(tree, module, "_restrict_sidecars")
    checked += _ordered(
        (
            "with _CONNECTION_STATE:",
            "if _LIVE_CONNECTIONS:",
            "return",
            'self.path.with_name(self.path.name + "-wal")',
            'self.path.with_name(self.path.name + "-shm")',
            "except FileNotFoundError:",
        ),
        sidecars,
        MODULE,
    )
    connections = _method(tree, module, "connection")
    checked += _sequence(
        (
            "with _CONNECTION_STATE:",
            "_LIVE_CONNECTIONS += 1",
            "yield connection",
            "connection.close()",
            "with _CONNECTION_STATE:",
            "_LIVE_CONNECTIONS -= 1",
        ),
        connections,
        MODULE,
    )
    init = _method(tree, module, "__init__")
    if (module.count("self._restrict_sidecars()") != 1
            or init.count("self._restrict_sidecars()") != 1
            or init.index("self._restrict_sidecars()") > init.index("with self.connection()")):
        raise ValueError(f"{MODULE} 的 sidecar 权限收紧只能在打开连接前执行一次")
    checked += 1
    checked += _expect(WAL_RETRY_FRAGMENTS, module, MODULE)
    checked += _expect(FIXED_ERROR_FRAGMENTS, module, MODULE)
    start = module.find("def _ensure_wal")
    end = module.find("    def __init__", start)
    if start < 0 or end < 0:
        raise ValueError(f"{MODULE} 缺少 WAL 初始化方法或其收尾标记")
    checked += _ordered(
        (
            'current = connection.execute("PRAGMA journal_mode").fetchone()',
            'if mode == "wal":',
            'switched = connection.execute("PRAGMA journal_mode=WAL").fetchone()',
            'if switched_mode != "wal":',
            'raise PersistenceUnavailableError(_WAL_UNAVAILABLE_MESSAGE)',
        ),
        module[start:end],
        MODULE,
    )
    if 'connection.execute("PRAGMA journal_mode=WAL")' in module[:module.find("def _ensure_wal")]:
        raise ValueError(f"{MODULE} 初始化不得在确认不是 WAL 前直接切换模式")
    # 版本检查与迁移必须按 1 → 2 顺序执行，旧库才能逐步升级。
    checked += _ordered(
        (
            "if version > SCHEMA_VERSION:",
            "if version < 1:",
            "if version < 2:",
        ),
        module,
        MODULE,
    )
    # 连接先启用外键，再设置同步级别；顺序无关正确性，但固定可避免回退。
    checked += _ordered(
        (
            'connection.execute("PRAGMA foreign_keys=ON")',
            'connection.execute("PRAGMA synchronous=FULL")',
        ),
        module,
        MODULE,
    )
    # 索引文本必须宽容解码；严格解码会让损坏行变成内部错误。
    if 'decode("utf-8")' in module:
        raise ValueError(f"{MODULE} 的索引文本必须宽容解码")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    checked += 1
    session = _read(SESSION)
    start = session.find(PROJECTION_FRAGMENTS[0])
    end = session.find("    def _refresh_threads(self) -> None:", start)
    if start < 0 or end < 0:
        raise ValueError(f"{SESSION} 缺少投影失效函数或其收尾标记")
    checked += _sequence(PROJECTION_FRAGMENTS, session[start:end], SESSION)
    start = session.find(SCAN_FRAGMENTS[0])
    end = session.find("# Pi branchWithSummary()", start)
    if start < 0 or end < 0:
        raise ValueError(f"{SESSION} 缺少投影内容版本、位置记录扫描或其收尾标记")
    checked += _sequence(SCAN_FRAGMENTS, session[start:end], SESSION)
    start = session.find("class SessionStore:")
    end = session.find("    def close(self) -> None:", start)
    if start < 0 or end < 0:
        raise ValueError(f"{SESSION} 缺少会话存储构造段或其收尾标记")
    constructor = session[start:end]
    if "self.database_path.with_name" in constructor:
        # 当前主干仍由 SessionStore 直接收紧 -wal / -shm：lstat 与收紧两个阶段
        # 都必须只忽略 FileNotFoundError。
        checked += _sequence(
            (
                "for path in (self.database_path.with_name(self.database_path.name + \"-wal\"),",
                "self.database_path.with_name(self.database_path.name + \"-shm\")",
                "try:",
                "path.lstat()",
                "except FileNotFoundError:",
                "continue",
                "try:",
                "restrict_private_file(path)",
                "except FileNotFoundError:",
                "continue",
            ),
            constructor,
            SESSION,
        )
        if (constructor.count("path.lstat()") != 1
                or constructor.count("restrict_private_file(path)") != 1
                or constructor.count("except FileNotFoundError:") != 2):
            raise ValueError(f"{SESSION} 初始化只能分别捕获 lstat 与收紧阶段的缺失文件")
    else:
        # 检查点清理改动把 sidecar 收紧移交给 PersistenceIndex；此时同样必须
        # 固定 _restrict_sidecars 的路径与缺失文件处理，避免放宽安全边界。
        sidecar_start = module.find("    def _restrict_sidecars(self) -> None:")
        sidecar_end = module.find("    @contextmanager", sidecar_start)
        if sidecar_start < 0 or sidecar_end < 0:
            raise ValueError(f"{MODULE} 缺少 sidecar 权限收紧方法")
        sidecars = module[sidecar_start:sidecar_end]
        if (sidecars.count("except FileNotFoundError:") != 1
                or sidecars.count("except ") != 1):
            raise ValueError(f"{MODULE} 的 sidecar 收紧只能忽略缺失文件")
        checked += 1
    # 只看构造函数这一段：后面的列表读取也会调用刷新，整文件查找会放过颠倒的顺序。
    start = session.find(STARTUP_ORDER[0])
    end = session.find("    def close(self) -> None:", start)
    if start < 0 or end < 0:
        raise ValueError(f"{SESSION} 缺少会话存储的启动段或其收尾标记")
    checked += _sequence(STARTUP_ORDER, session[start:end], SESSION)
    # 失效函数只在启动时调用一次：放进列表刷新会让每次读取都重查版本。
    if session.count("self._expire_outdated_projections()") != 1 or session.count("_log_mentions_leaf(") != 2:
        raise ValueError(f"{SESSION} 的投影失效只能在启动时调用一次，位置记录扫描只供它使用")
    # 版本记在 checkpoints 表：提升索引结构版本会让旧版本拒绝打开同一状态目录。
    if "THREAD_PROJECTION_VERSION" in module or "threadProjection" in module:
        raise ValueError(f"{MODULE} 不得把投影内容版本并入索引结构迁移")
    if session.count("'threadProjection'") != 2 or session.count("THREAD_PROJECTION_VERSION") != 3:
        raise ValueError(f"{SESSION} 的投影内容版本只能读取一次、写回一次")
    # 整库失效会让启动解析全部会话日志；旧形态不得出现在会话存储里。
    if '"UPDATE threads SET indexed_size=-1")' in session or '"UPDATE threads SET indexed_size=-1,indexed_mtime_ns=-1")' in session:
        raise ValueError(f"{SESSION} 的投影失效必须限定到具体会话")
    return checked + 4


def main() -> int:
    try:
        checked = check_persistence()
        scenarios = _behavior_checks()
    except (ValueError, OSError) as error:
        print(f"索引持久化核对失败，{error}", file=sys.stderr)
        return 2
    print(f"索引持久化一致：{checked} 项迁移、权限、连接防护与投影内容版本、{scenarios} 个行为场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
