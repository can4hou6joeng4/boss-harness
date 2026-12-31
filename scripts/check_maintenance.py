#!/usr/bin/env python3
"""核对索引修复的清单、移动与回滚边界。

maintenance.py 只移动索引文件，从不改写会话日志与事件：清单大小与摘要来自同一
描述符，移动前再次核对路径身份，成功与失败路径都以目录 fsync 收尾。检查核对
源码结构，并在临时状态目录中执行成功、拒绝与回滚场景。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness import maintenance  # noqa: E402
from boss_harness.session import Entry, SessionStore  # noqa: E402

MODULE = "harness/src/boss_harness/maintenance.py"
INDEX_FILES = ("state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm")
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
USER_GUIDE = "docs/USER_GUIDE.md"

CONSTANT_FRAGMENTS = (
    'STATE_MARKERS = frozenset({".owner.lock", "sessions", "state.sqlite3"})',
    'names = ("state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm")',
    'backup = root / "repairs" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")',
    '+ uuid.uuid4().hex[:8])',
)
MANIFEST_FRAGMENTS = (
    "uid = os.getuid()",
    "original = path.lstat()",
    "if not stat.S_ISREG(original.st_mode) or original.st_uid != uid:",
    'raise ValueError("状态文件必须是当前用户拥有的普通文件")',
    "restrict_private_file(path)",
    "descriptor = open_private_file(path, os.O_RDONLY)",
    'with os.fdopen(descriptor, "rb") as handle:',
    "opened = os.fstat(handle.fileno())",
    # 打开路径与 lstat 之间可能被替换：dev/ino 不一致就拒绝，不摘要未知文件。
    "if ((opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino)",
    "or not stat.S_ISREG(opened.st_mode) or opened.st_uid != uid):",
    'raise ValueError("状态文件已变化，请重试索引修复")',
    "digest = hashlib.sha256()",
    "while chunk := handle.read(1024 * 1024):",
    "digest.update(chunk)",
    "size += len(chunk)",
    'return {"bytes": size, "sha256": digest.hexdigest()}',
)
REPAIR_FRAGMENTS = (
    "root = resolve_private_path(root)",
    "root.lstat()",
    "except FileNotFoundError:",
    'raise ValueError("状态目录不存在，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR") from None',
    "names_present = {entry.name for entry in os.scandir(root)}",
    "if names_present and names_present.isdisjoint(STATE_MARKERS):",
    'raise ValueError("目标目录不是内核状态目录，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR")',
    # 占用锁会创建目录，必须晚于上面两次只读核对。
    "owner = StateDirectoryOwner(root)",
    "ensure_private_directory(backup)",
    'intent = backup / "intent.json"',
    'intent_tmp = backup / ".intent.json.tmp"',
    "descriptor = open_private_file(intent_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)",
    'output.write((json.dumps(list(names), indent=2) + "\\n").encode())',
    "os.replace(intent_tmp, intent)",
    "_fsync_directory(backup)",
    "manifest = []",
    "original = source.lstat()",
    "entry = _manifest_entry(source)",
    "visible = source.lstat()",
    "if ((visible.st_dev, visible.st_ino) != (original.st_dev, original.st_ino)",
    "or not stat.S_ISREG(visible.st_mode)):",
    'manifest.append({"name": name, **entry})',
    "os.replace(source, backup / name)",
    "moved.append(name)",
    'descriptor = open_private_file(backup / "manifest.json", os.O_WRONLY | os.O_EXCL)',
    'with os.fdopen(descriptor, "wb") as output:',
    'output.write((json.dumps(manifest, indent=2) + "\\n").encode())',
    "output.flush()",
    "os.fsync(output.fileno())",
    "intent.unlink()",
    "_fsync_directory(backup)",
    "_fsync_directory(root)",
    "rebuilding = True",
    'store = SessionStore(root / "sessions")',
    "count = len(store.list_threads(include_archived=True))",
    "cursor = store.latest_event_cursor()",
    "skipped = sorted(store.unreadable_threads)",
    "store.close()",
    'summary = {"repaired": True, "backupPath": str(backup), "threads": count,',
    '"eventCursor": cursor}',
    'summary["skipped"] = skipped',
    "return summary",
)
RECOVERY_FRAGMENTS = (
    "moved_failed = False",
    "rollback_errors: list[str] = []",
    "stranded: list[str] = []",
    "candidate_errors: list[str] = []",
    "if rebuilding:",
    'failed = backup / "failed-candidate"',
    "ensure_private_directory(failed)",
    "restrict_private_file(source)",
    "visible = source.lstat()",
    "状态文件已变化，请重试索引修复",
    'conflict = root / (".conflict-" + uuid.uuid4().hex[:8] + "-" + name)',
    "os.replace(source, conflict)",
    "os.link(conflict, failed / name, follow_symlinks=False)",
    '" (保留于 " + str(conflict)',
    'candidate_errors.append(name + ": " + str(candidate_error))',
    "moved_failed = True",
    "for name in moved:",
    "target = root / name",
    # 回滚先核对根目录是否已有同名新文件，存在则改名为冲突副本，避免静默覆盖。
    "target.lstat()",
    'os.replace(target, root / (".conflict-" + uuid.uuid4().hex[:8] + "-" + name))',
    "os.replace(backup / name, target)",
    # 单步失败不中断其余回滚：记录错误与滞留文件，结束后聚合上报。
    "except Exception as rollback_exc:",
    'rollback_errors.append(name + ": " + str(rollback_exc))',
    "stranded.append(name)",
    '"目录同步: " + str(fsync_error)',
    # 失败路径同样先同步新候选目录与备份，最后同步状态根目录，再沿原异常上报。
    "if moved_failed:",
    "_fsync_directory(failed)",
    "_fsync_directory(backup)",
    "_fsync_directory(root)",
    "if rollback_errors or candidate_errors:",
    "raise RuntimeError(",
    '"索引修复失败且恢复不完整；原始错误: " + str(original)',
    'details.append("滞留备份目录: " + ", ".join(stranded))',
    '"候选错误: " + "; ".join(candidate_errors)',
    ") from original",
    "raise",
    "finally:\n        owner.close()",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "`maintenance.py` 的索引修复必须先用 `lstat` 核对状态目录存在并在缺失时以固定说明拒绝"),
    (USER_GUIDE, "该命令不改写日志内容，也不能恢复已被删除或篡改的原始记录"),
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


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"索引修复行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_rejected(call, message: str, label: str) -> None:
    try:
        call()
    except ValueError as error:
        _expect_value(str(error), message, label)
    else:
        raise ValueError(f"索引修复应拒绝 {label}")


def _expect_failure(call, message: str, label: str) -> None:
    try:
        call()
    except RuntimeError as error:
        _expect_value(str(error), message, label)
    else:
        raise ValueError(f"索引修复应报告 {label}")


def _seed_state(root: Path) -> tuple[str, bytes, dict[str, bytes], str]:
    store = SessionStore(root / "sessions")
    thread = store.create("修复演示")
    store.append(thread["id"], Entry("item", payload={"text": "保留"}))
    store.append_event("演示/事件", {"threadId": thread["id"]})
    log = (root / "sessions" / f"{thread['id']}.jsonl").read_bytes()
    cursor = store.latest_event_cursor()
    store.close()
    (root / "state.sqlite3-wal").write_bytes(b"wal-demo")
    (root / "state.sqlite3-shm").write_bytes(b"shm-demo")
    return thread["id"], log, {name: (root / name).read_bytes() for name in INDEX_FILES}, cursor


def _manifest(names: dict[str, bytes]) -> list[dict]:
    return [{"name": name, "bytes": len(names[name]), "sha256": hashlib.sha256(names[name]).hexdigest()}
            for name in INDEX_FILES if name in names]


def _behavior_checks() -> int:
    missing_message = "状态目录不存在，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR"
    foreign_message = "目标目录不是内核状态目录，未执行索引修复；核对 --state-dir 或 BOSS_HARNESS_DIR"
    with TemporaryDirectory() as directory:
        base = Path(directory)
        absent = base / "absent"
        _expect_rejected(lambda: maintenance.repair_index(absent), missing_message, "缺失路径")
        _expect_value(absent.exists(), False, "缺失路径未被创建")

        foreign = base / "foreign"
        foreign.mkdir()
        (foreign / "notes.txt").write_text("保留", encoding="utf-8")
        _expect_rejected(lambda: maintenance.repair_index(foreign), foreign_message, "陌生目录")
        _expect_value(sorted(path.name for path in foreign.iterdir()), ["notes.txt"], "陌生目录未被写入")

        empty = base / "empty"
        empty.mkdir()
        empty_summary = maintenance.repair_index(empty)
        empty_backup = Path(empty_summary["backupPath"])
        _expect_value(empty_summary["repaired"], True, "空目录修复标记")
        _expect_value(empty_summary["threads"], 0, "空目录会话数")
        _expect_value(empty_summary["eventCursor"], "0", "空目录事件游标")
        _expect_value("skipped" in empty_summary, False, "空目录跳过列表")
        _expect_value(json.loads((empty_backup / "manifest.json").read_text(encoding="utf-8")),
                      [], "空目录清单")
        _expect_value((empty / "state.sqlite3").exists(), True, "空目录重建索引")
        _expect_value(sorted(path.name for path in empty_backup.iterdir()), ["manifest.json"],
                      "正常完成只保留清单，不含 intent")

        state = base / "state"
        thread_id, log, before, cursor = _seed_state(state)
        summary = maintenance.repair_index(state)
        backup = Path(summary["backupPath"])
        _expect_value((summary["repaired"], summary["threads"]), (True, 1), "状态目录修复结果")
        _expect_value(summary["eventCursor"], cursor, "状态目录事件游标")
        _expect_value("skipped" in summary, False, "状态目录跳过列表")
        _expect_value(backup.resolve().parent, (state / "repairs").resolve(), "备份位于修复目录")
        _expect_value(json.loads((backup / "manifest.json").read_text(encoding="utf-8")),
                      _manifest(before), "状态目录清单")
        _expect_value({name: (backup / name).read_bytes() for name in INDEX_FILES}, before, "备份文件内容")
        _expect_value((state / "sessions" / f"{thread_id}.jsonl").read_bytes(), log, "会话日志保持不变")
        _expect_value((state / "state.sqlite3").exists(), True, "状态目录重建索引")
        _expect_value((backup / "intent.json").exists(), False, "状态目录修复完成删除 intent")

        # 备份目录有 intent 无 manifest：模拟移动中途失败，保留待恢复名单供自检诊断。
        interrupted = base / "interrupted"
        interrupted_thread, interrupted_log, interrupted_before, _ = _seed_state(interrupted)
        original_replace_move = os.replace
        move_count = 0

        def _fail_mid_move(src, dst, **kwargs):
            nonlocal move_count
            if Path(dst).parent.parent.name == "repairs" and Path(dst).name == "state.sqlite3-wal":
                move_count += 1
                raise OSError("模拟移动中途中断")
            return original_replace_move(src, dst, **kwargs)

        with patch("os.replace", side_effect=_fail_mid_move):
            try:
                maintenance.repair_index(interrupted)
                raise ValueError("移动中途失败场景应抛出异常")
            except OSError as error:
                _expect_value("模拟移动中途中断" in str(error), True,
                              "移动中途失败保留原始原因")
        interrupted_backup = next((interrupted / "repairs").iterdir())
        _expect_value(json.loads((interrupted_backup / "intent.json").read_text(encoding="utf-8")),
                      list(INDEX_FILES), "中断备份保留待移动名单 intent")
        _expect_value((interrupted_backup / "manifest.json").exists(), False,
                      "中断备份没有完成清单 manifest")
        _expect_value((interrupted / "state.sqlite3").read_bytes(), interrupted_before["state.sqlite3"],
                      "中断回滚恢复根目录索引")
        _expect_value((interrupted / "sessions" / f"{interrupted_thread}.jsonl").read_bytes(),
                      interrupted_log, "中断回滚保留会话日志")

        early = base / "early"
        early_thread, early_log, early_before, _ = _seed_state(early)
        with patch.object(maintenance, "SessionStore", side_effect=RuntimeError("模拟重建失败")):
            _expect_failure(lambda: maintenance.repair_index(early), "模拟重建失败", "重建失败")
        early_backup = next((early / "repairs").iterdir())
        _expect_value({name: (early / name).read_bytes() for name in INDEX_FILES}, early_before, "重建失败回滚")
        _expect_value((early / "sessions" / f"{early_thread}.jsonl").read_bytes(), early_log,
                      "重建失败日志保持不变")
        _expect_value(json.loads((early_backup / "manifest.json").read_text(encoding="utf-8")),
                      _manifest(early_before), "重建失败清单")
        _expect_value(list((early_backup / "failed-candidate").iterdir()), [], "重建失败没有新候选")

        class _LateFailure(SessionStore):
            def latest_event_cursor(self) -> str:
                raise RuntimeError("模拟重建后失败")

        late = base / "late"
        late_thread, late_log, late_before, _ = _seed_state(late)
        with patch.object(maintenance, "SessionStore", _LateFailure):
            _expect_failure(lambda: maintenance.repair_index(late), "模拟重建后失败", "重建后失败")
        late_backup = next((late / "repairs").iterdir())
        _expect_value({name: (late / name).read_bytes() for name in INDEX_FILES}, late_before,
                      "重建后失败回滚")
        _expect_value((late / "sessions" / f"{late_thread}.jsonl").read_bytes(), late_log,
                      "重建后失败日志保持不变")
        _expect_value(sorted(path.name for path in (late_backup / "failed-candidate").iterdir()),
                      ["state.sqlite3"], "重建后失败保留新候选")

        # F2：回滚时根目录已被外部写入器生成新 -wal/-shm，验证不静默覆盖。
        conflict = base / "conflict"
        conflict_thread, conflict_log, conflict_before, _ = _seed_state(conflict)
        # 直接模拟：repair_index 的 rebuilding 阶段失败后，根目录已有外部写入器
        # 生成的新 -wal/-shm。用 patch 让 SessionStore 初始化后立即写入冲突文件
        # 并抛异常，同时阻止 failed-candidate 移动阶段移走它们。
        class _ConflictDuringRebuild(SessionStore):
            def __init__(self, root, **kwargs):
                # 跳过真实 SessionStore 初始化，避免 SQLite 干扰文件状态
                self.root = Path(root)
                self.database_path = self.root.parent / "state.sqlite3"
                self.unreadable_threads = set()
                # 模拟外部写入器在重建期间生成新 -wal/-shm
                (self.database_path.with_name(self.database_path.name + "-wal")).write_bytes(b"new-wal-data")
                (self.database_path.with_name(self.database_path.name + "-shm")).write_bytes(b"new-shm-data")

            def list_threads(self, **kwargs):
                return []

            def latest_event_cursor(self) -> str:
                raise RuntimeError("模拟重建后失败（带冲突）")

            def close(self):
                pass

        with patch.object(maintenance, "SessionStore", _ConflictDuringRebuild):
            _expect_failure(lambda: maintenance.repair_index(conflict),
                            "模拟重建后失败（带冲突）", "重建后失败（带冲突）")

        conflict_backup = next((conflict / "repairs").iterdir())
        # 根目录现在应该有冲突副本（.conflict-*）和原始备份文件
        root_entries = sorted(entry.name for entry in conflict.iterdir()
                              if entry.name.startswith(".conflict-"))
        _expect_value(len(root_entries), 2, "根目录保留两个冲突副本（-wal 和 -shm）")
        # 验证冲突副本内容是新数据（不丢失）
        conflict_data = {(conflict / name).read_bytes() for name in root_entries}
        _expect_value(conflict_data, {b"new-wal-data", b"new-shm-data"},
                      "两个冲突副本分别保留重建期间新写入的数据")
        _expect_value(sorted(path.name for path in (conflict_backup / "failed-candidate").iterdir()),
                      ["state.sqlite3-shm", "state.sqlite3-wal"],
                      "重建候选同时保留在 failed-candidate")
        # 根目录的 state.sqlite3-wal/shm 应该是原始备份恢复回来的
        _expect_value({name: (conflict / name).read_bytes() for name in INDEX_FILES},
                      conflict_before, "F2 回滚后根目录恢复原始备份文件")
        _expect_value((conflict / "sessions" / f"{conflict_thread}.jsonl").read_bytes(), conflict_log,
                      "F2 回滚后会话日志保持不变")

        # F3：回滚单步失败时保留原始异常链并列出滞留文件。
        stranded = base / "stranded"
        stranded_thread, stranded_log, stranded_before, _ = _seed_state(stranded)
        # macOS 的 /var 是 /private/var 的符号链接；repair_index 内部用解析后的路径，
        # 测试条件必须用同一解析结果，否则 startswith 不匹配。
        stranded_resolved = stranded.resolve()
        # 用假 SessionStore 精确控制：初始化时写入新 -wal/-shm（模拟外部写入器），
        # latest_event_cursor 抛原始异常；回滚阶段让第二个 os.replace 失败。
        class _StrandedRebuild(SessionStore):
            def __init__(self, root, **kwargs):
                self.root = Path(root)
                self.database_path = self.root.parent / "state.sqlite3"
                self.unreadable_threads = set()
                (self.database_path.with_name(self.database_path.name + "-wal")).write_bytes(b"new-wal-data")
                (self.database_path.with_name(self.database_path.name + "-shm")).write_bytes(b"new-shm-data")

            def list_threads(self, **kwargs):
                return []

            def latest_event_cursor(self) -> str:
                raise RuntimeError("模拟重建后失败")

            def close(self):
                pass

        original_replace = os.replace
        rollback_replace_count = 0

        def _failing_replace(src, dst, **kwargs):
            nonlocal rollback_replace_count
            src_str, dst_str = str(src), str(dst)
            # 回滚阶段：从 backup 目录到 stranded 根目录
            if "repairs" in src_str and dst_str.startswith(str(stranded_resolved)):
                rollback_replace_count += 1
                if rollback_replace_count == 2:
                    raise OSError("模拟回滚失败")
            return original_replace(src, dst, **kwargs)

        with patch.object(maintenance, "SessionStore", _StrandedRebuild):
            with patch("os.replace", _failing_replace):
                try:
                    maintenance.repair_index(stranded)
                    raise ValueError("F3 测试应该失败但成功了")
                except RuntimeError as error:
                    # 验证原始异常链保留（__cause__ 指向原始 RuntimeError）
                    _expect_value(isinstance(error.__cause__, RuntimeError), True,
                                  "F3 原始异常经 __cause__ 保留")
                    error_msg = str(error)
                    # 验证错误消息包含原始错误、回滚失败和滞留文件
                    _expect_value("模拟重建后失败" in error_msg, True,
                                  "F3 错误消息包含原始失败原因")
                    _expect_value("回滚失败" in error_msg, True,
                                  "F3 错误消息包含回滚失败标记")
                    _expect_value("滞留备份目录" in error_msg, True,
                                  "F3 错误消息列出滞留文件")

        # F4：hardlink 失败时冲突副本仍留在根目录，且原始异常链不丢失。
        link_failure = base / "link-failure"
        link_thread, link_log, link_before, _ = _seed_state(link_failure)
        original_link = maintenance.os.link

        def _fail_failed_candidate_link(source, destination, **kwargs):
            if Path(destination).parent.name == "failed-candidate":
                raise OSError("模拟 hardlink 失败")
            return original_link(source, destination, **kwargs)

        with patch.object(maintenance, "SessionStore", _LateFailure):
            with patch.object(maintenance.os, "link", side_effect=_fail_failed_candidate_link):
                try:
                    maintenance.repair_index(link_failure)
                    raise ValueError("F4 测试应该失败但成功了")
                except RuntimeError as error:
                    _expect_value(isinstance(error.__cause__, RuntimeError), True,
                                  "F4 原始异常经 __cause__ 保留")
                    error_msg = str(error)
                    _expect_value("模拟重建后失败" in error_msg, True,
                                  "F4 错误消息包含原始失败原因")
                    _expect_value("候选错误" in error_msg, True,
                                  "F4 错误消息包含候选错误")
                    _expect_value("保留于" in error_msg, True,
                                  "F4 错误消息包含冲突副本路径")
        link_conflicts = [path for path in link_failure.iterdir()
                          if path.name.startswith(".conflict-")]
        _expect_value(len(link_conflicts), 1, "F4 hardlink 失败保留冲突副本")
        _expect_value({name: (link_failure / name).read_bytes() for name in INDEX_FILES}, link_before,
                      "F4 hardlink 失败回滚全部索引")
        _expect_value((link_failure / "sessions" / f"{link_thread}.jsonl").read_bytes(), link_log,
                      "F4 hardlink 失败日志保持不变")

        # F5：failed-candidate 创建失败时仍回滚原始索引并报告候选错误。
        failed_dir = base / "failed-directory"
        failed_thread, failed_log, failed_before, _ = _seed_state(failed_dir)
        original_ensure_private_directory = maintenance.ensure_private_directory

        def _fail_failed_directory(path):
            if Path(path).name == "failed-candidate":
                raise OSError("模拟 failed-candidate 创建失败")
            return original_ensure_private_directory(path)

        with patch.object(maintenance, "SessionStore", _LateFailure):
            with patch.object(maintenance, "ensure_private_directory", _fail_failed_directory):
                try:
                    maintenance.repair_index(failed_dir)
                    raise ValueError("F5 测试应该失败但成功了")
                except RuntimeError as error:
                    _expect_value(isinstance(error.__cause__, RuntimeError), True,
                                  "F5 原始异常经 __cause__ 保留")
                    error_msg = str(error)
                    _expect_value("模拟重建后失败" in error_msg, True,
                                  "F5 错误消息包含原始失败原因")
                    _expect_value("failed-candidate" in error_msg, True,
                                  "F5 错误消息包含候选目录失败")
        _expect_value({name: (failed_dir / name).read_bytes() for name in INDEX_FILES},
                      failed_before, "F5 候选目录失败回滚全部索引")
        _expect_value((failed_dir / "sessions" / f"{failed_thread}.jsonl").read_bytes(), failed_log,
                      "F5 候选目录失败日志保持不变")

        # F6：failed-candidate 目录 fsync 失败时聚合错误并保留候选。
        fsync_failure = base / "fsync-failure"
        fsync_thread, fsync_log, fsync_before, _ = _seed_state(fsync_failure)
        original_fsync_directory = maintenance._fsync_directory

        def _fail_failed_fsync(path):
            if Path(path).name == "failed-candidate":
                raise OSError("模拟 failed-candidate fsync 失败")
            return original_fsync_directory(path)

        with patch.object(maintenance, "SessionStore", _LateFailure):
            with patch.object(maintenance, "_fsync_directory", _fail_failed_fsync):
                try:
                    maintenance.repair_index(fsync_failure)
                    raise ValueError("F6 测试应该失败但成功了")
                except RuntimeError as error:
                    _expect_value(isinstance(error.__cause__, RuntimeError), True,
                                  "F6 原始异常经 __cause__ 保留")
                    error_msg = str(error)
                    _expect_value("模拟重建后失败" in error_msg, True,
                                  "F6 错误消息包含原始失败原因")
                    _expect_value("目录同步" in error_msg, True,
                                  "F6 错误消息包含目录同步失败")
        _expect_value({name: (fsync_failure / name).read_bytes() for name in INDEX_FILES},
                      fsync_before, "F6 目录同步失败回滚全部索引")
        _expect_value((fsync_failure / "sessions" / f"{fsync_thread}.jsonl").read_bytes(), fsync_log,
                      "F6 目录同步失败日志保持不变")
        fsync_backup = next((fsync_failure / "repairs").iterdir())
        _expect_value(sorted(path.name for path in (fsync_backup / "failed-candidate").iterdir()),
                      ["state.sqlite3"], "F6 目录同步失败保留候选")

        skipped = base / "skipped"
        (skipped / "sessions").mkdir(parents=True)
        damaged = skipped / "sessions" / "0123456789ab.jsonl"
        damaged.write_bytes(b"{\n")
        skipped_summary = maintenance.repair_index(skipped)
        _expect_value((skipped_summary["threads"], skipped_summary["skipped"]), (0, ["0123456789ab"]),
                      "跳过损坏会话")
        _expect_value(damaged.read_bytes(), b"{\n", "损坏日志保持不变")

        pending = base / "pending-corrupt-backup"
        pending_store = SessionStore(pending / "sessions")
        healthy = pending_store.create("健康会话")
        target = pending_store.create("待删除会话")
        pending_store._write_delete_intent(
            target["id"], pending_store.read_entries(target["id"]))
        pending_store.close()
        corrupt_dir = pending / "repairs" / "legacy"
        corrupt_dir.mkdir(parents=True)
        corrupt = corrupt_dir / "state.sqlite3"
        corrupt.write_bytes(b"not a database")
        corrupt.chmod(0o600)
        pending_summary = maintenance.repair_index(pending)
        pending_backup = Path(pending_summary["backupPath"])
        _expect_value((pending_summary["repaired"], pending_summary["threads"]), (True, 1),
                      "损坏备份下仍完成索引修复")
        _expect_value((pending / "state.sqlite3").exists(), True, "损坏备份下仍重建索引")
        _expect_value((pending / "sessions" / f"{target['id']}.jsonl").exists(), False,
                      "待删会话日志不得因损坏备份回滚")
        _expect_value((pending / "sessions" / f".delete-{target['id']}.json").exists(), True,
                      "损坏备份存在时必须保留删除标记")
        _expect_value((pending_backup / "failed-candidate").exists(), False,
                      "损坏备份不得触发索引修复回滚")
        rebuilt = SessionStore(pending / "sessions")
        try:
            _expect_value([thread["id"] for thread in rebuilt.list_threads()], [healthy["id"]],
                          "损坏备份下修复后的索引可列出健康会话")
            _expect_value(rebuilt.has_pending_deletion(target["id"]), True,
                          "损坏备份下仍保留待删状态")
        finally:
            rebuilt.close()
        corrupt.unlink()
        recovered = SessionStore(pending / "sessions")
        try:
            _expect_value(recovered.has_pending_deletion(target["id"]), False,
                          "移除损坏备份后完成删除")
            _expect_value([thread["id"] for thread in recovered.list_threads()], [healthy["id"]],
                          "移除损坏备份后保留健康会话")
        finally:
            recovered.close()
        _expect_value((pending / "sessions" / f".delete-{target['id']}.json").exists(), False,
                      "移除损坏备份后清理删除标记")
        connection = sqlite3.connect(pending_backup / "state.sqlite3")
        try:
            backup_threads = [row[0] for row in connection.execute(
                "SELECT id FROM threads ORDER BY id")]
        finally:
            connection.close()
        _expect_value(backup_threads, [healthy["id"]], "恢复后修复备份只保留健康会话")

        damaged_index = base / "pending-damaged-index"
        damaged_store = SessionStore(damaged_index / "sessions")
        healthy = damaged_store.create("健康会话")
        target = damaged_store.create("待删除会话")
        damaged_store._write_delete_intent(
            target["id"], damaged_store.read_entries(target["id"]))
        damaged_store.close()
        (damaged_index / "state.sqlite3").write_bytes(b"not a database")
        damaged_summary = maintenance.repair_index(damaged_index)
        damaged_backup = Path(damaged_summary["backupPath"])
        _expect_value((damaged_summary["repaired"], damaged_summary["threads"]), (True, 1),
                      "损坏主索引迁移为备份后仍可修复")
        _expect_value((damaged_backup / "state.sqlite3").read_bytes(), b"not a database",
                      "损坏主索引保留在修复备份中")
        _expect_value((damaged_index / "state.sqlite3").exists(), True,
                      "损坏主索引修复后生成新索引")
        restarted = SessionStore(damaged_index / "sessions")
        try:
            _expect_value([thread["id"] for thread in restarted.list_threads()], [healthy["id"]],
                          "损坏主索引修复后可正常构造索引")
            _expect_value(restarted.has_pending_deletion(target["id"]), True,
                          "迁移出的损坏备份保留待删标记")
        finally:
            restarted.close()
        (damaged_backup / "state.sqlite3").unlink()
        recovered = SessionStore(damaged_index / "sessions")
        try:
            _expect_value(recovered.has_pending_deletion(target["id"]), False,
                          "移除损坏主索引备份后完成删除")
            _expect_value([thread["id"] for thread in recovered.list_threads()], [healthy["id"]],
                          "移除损坏主索引备份后保留健康会话")
        finally:
            recovered.close()

        locked = base / "pending-locked-backup"
        locked_store = SessionStore(locked / "sessions")
        healthy = locked_store.create("健康会话")
        target = locked_store.create("待删除会话")
        locked_store._write_delete_intent(
            target["id"], locked_store.read_entries(target["id"]))
        locked_store.close()
        legacy = locked / "repairs" / "legacy" / "state.sqlite3"
        legacy.parent.mkdir(parents=True)
        connection = sqlite3.connect(legacy)
        try:
            connection.execute("CREATE TABLE events (thread_id TEXT)")
            connection.execute("CREATE TABLE turns (thread_id TEXT)")
            connection.execute("CREATE TABLE threads (id TEXT)")
            for table, column in (("events", "thread_id"), ("turns", "thread_id"),
                                  ("threads", "id")):
                connection.executemany(
                    f"INSERT INTO {table} ({column}) VALUES (?)",
                    [(healthy["id"],), (target["id"],)])
            connection.commit()
        finally:
            connection.close()
        legacy.chmod(0o600)
        holder_ready = threading.Event()
        holder_done = threading.Event()

        def hold_and_release() -> None:
            holder = sqlite3.connect(legacy, isolation_level=None)
            try:
                holder.execute("BEGIN IMMEDIATE")
                holder_ready.set()
                time.sleep(0.25)
                holder.rollback()
            finally:
                holder.close()
                holder_done.set()

        holder_thread = threading.Thread(target=hold_and_release)
        holder_thread.start()
        try:
            if not holder_ready.wait(5):
                raise ValueError("修复备份锁定线程未能启动")
            locked_summary = maintenance.repair_index(locked)
        finally:
            holder_thread.join(10)
        if holder_thread.is_alive() or not holder_done.is_set():
            raise ValueError("修复备份锁定线程未能释放锁")
        _expect_value((locked_summary["repaired"], locked_summary["threads"]), (True, 1),
                      "锁定备份释放后仍完成索引修复")
        _expect_value((Path(locked_summary["backupPath"]) / "failed-candidate").exists(), False,
                      "锁定备份不得触发索引修复回滚")
        _expect_value((locked / "sessions" / f".delete-{target['id']}.json").exists(), False,
                      "锁定备份释放后完成删除并清理标记")
        recovered = SessionStore(locked / "sessions")
        try:
            _expect_value([thread["id"] for thread in recovered.list_threads()], [healthy["id"]],
                          "锁定备份释放后修复索引只保留健康会话")
        finally:
            recovered.close()
        connection = sqlite3.connect(legacy)
        try:
            locked_threads = [row[0] for row in connection.execute(
                "SELECT id FROM threads ORDER BY id")]
        finally:
            connection.close()
        _expect_value(locked_threads, [healthy["id"]], "锁定修复备份同步清理目标会话")
    return 14


def check_maintenance() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(MANIFEST_FRAGMENTS, module, MODULE)
    checked += _expect(REPAIR_FRAGMENTS, module, MODULE)
    checked += _expect(RECOVERY_FRAGMENTS, module, MODULE)
    # 清单：lstat → 收紧权限 → 私有描述符 → 复核身份 → 摘要 → 返回。
    checked += _ordered(
        (
            "original = path.lstat()",
            "restrict_private_file(path)",
            "descriptor = open_private_file(path, os.O_RDONLY)",
            "opened = os.fstat(handle.fileno())",
            "digest.update(chunk)",
            'return {"bytes": size, "sha256": digest.hexdigest()}',
        ),
        module,
        MODULE,
    )
    # 修复：只读核对 → 占用锁 → 备份 → 移动 → 清单 → 同步 → 重建 → 关闭。
    checked += _ordered(
        (
            "root.lstat()",
            "names_present = {entry.name for entry in os.scandir(root)}",
            "owner = StateDirectoryOwner(root)",
            "ensure_private_directory(backup)",
            'intent = backup / "intent.json"',
            "descriptor = open_private_file(intent_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)",
            "os.replace(intent_tmp, intent)",
            "_fsync_directory(backup)",
            "os.replace(source, backup / name)",
            'descriptor = open_private_file(backup / "manifest.json", os.O_WRONLY | os.O_EXCL)',
            "        _fsync_directory(backup)\n        # 清单落盘后才删除中断标记",
            "intent.unlink()",
            "_fsync_directory(root)",
            "rebuilding = True",
            'store = SessionStore(root / "sessions")',
            "store.close()",
            "return summary",
        ),
        module,
        MODULE,
    )
    # 修复不得删除或改写原始记录：只移动索引文件，日志由会话存储只读重建；
    # 唯一允许删除的是完成清单写入后的中断标记 intent.json。
    without_intent_unlink = module.replace("intent.unlink()", "", 1)
    if ("unlink(" in without_intent_unlink or "os.remove(" in without_intent_unlink
            or "shutil.rmtree" in module or "intent.unlink()" not in module
            or module.count("intent.unlink()") != 1):
        raise ValueError(f"{MODULE} 不得删除原始记录")
    if "json.dump(" in module:
        raise ValueError(f"{MODULE} 必须先生成完整清单文本再写入")
    if "handle.read()" in module:
        raise ValueError(f"{MODULE} 的摘要读取必须有界")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    return checked + 1


def main() -> int:
    try:
        checked = check_maintenance()
        scenarios = _behavior_checks()
    except (ValueError, OSError) as error:
        print(f"索引修复核对失败，{error}", file=sys.stderr)
        return 2
    print(f"索引修复一致：{checked} 项结构防护、{scenarios} 个修复场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
