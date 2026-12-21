#!/usr/bin/env python3
"""核对附件添加的工作区边界、配额与原子发布。

`AttachmentStore.add` 只读取工作区内受支持后缀的普通文本文件：路径解析后必须
仍在允许根下，路径段不得命中保留目录或以 `.env` 开头；打开使用
`O_RDONLY | O_NONBLOCK | O_NOFOLLOW`，再按描述符确认普通文件，读取上限为
2 MiB + 1。正文必须是 UTF-8，摘要为 SHA-256。`_publish_object` 先查重，再按
增量计数判定字节与对象两项配额；候选文件为 `tmp-` + uuid，独占创建、fsync 后
`os.replace` 发布，记账完成才回调，finally 清理临时名。`add` 在发布之后失败时
清理未引用对象；配额只由实际发布与删除记账，引用仍在时继续占用。这里先按
源码顺序固定这些边界，再用临时工作区、合成会话与真实 `SessionStore` 执行
`add`、配额判定、删除释放、失败回退、重启与并发一致性校验。
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import gc
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
SESSION = "harness/src/boss_harness/session.py"
sys.path.insert(0, str(ROOT / "harness/src"))

import boss_harness.session as session_module  # noqa: E402
from boss_harness.resources import (  # noqa: E402
    _MAX_ATTACHMENT_STORAGE_LIMIT,
    AttachmentQuotaExceeded,
    AttachmentStorageLimits,
    AttachmentStore,
)
from boss_harness.session import SessionStore  # noqa: E402

ADD_ORDER = (
    "def add(self, thread_id: str, path: str) -> dict:",
    "self.sessions.require_thread(thread_id)",
    "if not isinstance(path, str) or not path:",
    'raise ValueError("path 必须是工作区内的文本文件")',
    "source = _resolved_or_absolute(self.allowed_root / path)",
    "relative = (source.relative_to(self.allowed_root)",
    "if source.is_relative_to(self.allowed_root) else None)",
    "if (relative is None or source.suffix.casefold() not in self.EXTENSIONS",
    'or any(p in {".git", "node_modules", ".venv", ".boss-cli", ".boss-harness"}',
    'or p.startswith(".env")',
    "for p in (part.casefold() for part in relative.parts))):",
    'raise ValueError("附件必须是工作区内支持的文本文件")',
    'descriptor = os.open(source, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))',
    'raise ValueError("附件必须是工作区内可读取的普通文本文件") from None',
    "if not stat.S_ISREG(os.fstat(descriptor).st_mode):",
    'raise ValueError("附件必须是工作区内的普通文本文件")',
    "data = handle.read(self.MAX_BYTES + 1)",
    "if len(data) > self.MAX_BYTES:",
    'raise ValueError("文本附件不得超过 2 MiB")',
    'data.decode("utf-8")',
    'raise ValueError("文本附件必须是 UTF-8 文本") from None',
    "digest = hashlib.sha256(data).hexdigest()",
    'attachment = {"id": uuid.uuid4().hex, "name": wire_text(source.name), "digest": digest,',
    '"bytes": len(data), "mediaType": "text/plain; charset=utf-8"}',
    "published = False",
    "def mark_published() -> None:",
    "published = True",
    "self.sessions.append_attachment(",
    'thread_id, Entry(type="attachment", payload=attachment),',
    "lambda: self._publish_object(digest, data, mark_published),",
    "except BaseException:",
    "if published:",
    "self.sessions.cleanup_unreferenced_attachments([digest])",
    "return attachment",
)
INIT_ORDER = (
    "def __init__(self, sessions: SessionStore, root: Path, allowed_root: Path,",
    'self.root = _attachment_path(root, "附件根路径")',
    "sessions_attachments_root = getattr(self.sessions, \"attachments_root\", None)",
    'raise ValueError("会话存储缺少附件根")',
    'expected_root = _attachment_path(sessions_attachments_root, "会话附件根路径")',
    "if not _attachment_roots_match(self.root, expected_root):",
    'raise ValueError("附件根与会话附件根不一致")',
    "ensure_private_directory(self.root)",
    'raise ValueError("附件根与会话附件根不一致")',
    "self._root_binding = _bind_attachment_roots(",
    "self._usage = _attachment_usage(self.root)",
    "for path in self.root.iterdir():",
    'raise ValueError("附件状态必须是普通文件")',
    "restrict_private_file(path)",
    "self._usage.reset(used_bytes, used_objects)",
    "self.sessions.observe_attachment_deletions(self._usage.release)",
    "self.sessions.initialize_attachment_storage(prepare)",
)
USAGE_RESET_ORDER = (
    "def reset(self, used_bytes: int, used_objects: int) -> None:",
    "self._used_bytes = used_bytes",
    "self._used_objects = used_objects",
)
USAGE_RETAIN_ORDER = (
    "def retain(self, size: int) -> None:",
    "self._used_bytes += size",
    "self._used_objects += 1",
)
USAGE_RELEASE_ORDER = (
    "def release(self, size: int) -> None:",
    "self._used_bytes = max(0, self._used_bytes - size)",
    "self._used_objects = max(0, self._used_objects - 1)",
)
PUBLISH_ORDER = (
    "def _publish_object(self, digest: str, data: bytes, on_published: Callable[[], None]) -> None:",
    "existing = self._read_object(digest, len(data))",
    "if existing is not None:",
    "return",
    "used_bytes, used_objects = self._storage_usage()",
    "exceeds_bytes = used_bytes + len(data) > self.limits.max_bytes",
    "exceeds_objects = used_objects + 1 > self.limits.max_objects",
    "if exceeds_bytes or exceeds_objects:",
    "raise AttachmentQuotaExceeded(self.limits, used_bytes, used_objects, len(data))",
    'temporary = self.root / ("tmp-" + uuid.uuid4().hex)',
    "descriptor = open_private_file(temporary, os.O_WRONLY | os.O_EXCL)",
    "handle.write(data)",
    "handle.flush()",
    "os.fsync(handle.fileno())",
    "os.replace(temporary, self.root / digest)",
    "self._usage.retain(len(data))",
    "on_published()",
    "temporary.unlink(missing_ok=True)",
)
READ_OBJECT_ORDER = (
    "def _read_object(self, digest: str, expected_bytes: int) -> bytes | None:",
    "path = self.root / digest",
    "observed = path.lstat()",
    "except FileNotFoundError:",
    "return None",
    "if (not stat.S_ISREG(observed.st_mode) or observed.st_uid != os.getuid()",
    "or observed.st_nlink != 1 or observed.st_size != expected_bytes):",
    'raise ValueError("附件内容已损坏；请重新添加")',
    "restrict_private_file(path)",
    'descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))',
    "opened = os.fstat(descriptor)",
    "if ((opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino)",
    "data = handle.read(self.MAX_BYTES + 1)",
    'raise ValueError("附件内容不可读取；请重新添加") from None',
    "os.close(descriptor)",
    'if (len(data) != expected_bytes or hashlib.sha256(data).hexdigest() != digest):',
    "return data",
)
STORAGE_ORDER = (
    "def _storage_usage(self) -> tuple[int, int]:",
    "root_stat = self.root.lstat()",
    "except FileNotFoundError:",
    'raise ValueError("附件目录不可用") from None',
    "if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid != os.getuid():",
    'raise ValueError("附件目录不可信，写入已停止")',
    "return self._usage.snapshot()",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _method(tree: ast.Module, source: str, name: str, class_name: str = "AttachmentStore") -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"缺少方法 {class_name}.{name}")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def check_attachment_add() -> int:
    source = _read(RESOURCES)
    session_source = _read(SESSION)
    tree = ast.parse(source)
    add = _method(tree, source, "add")
    publish = _method(tree, source, "_publish_object")
    read_object = _method(tree, source, "_read_object")
    storage = _method(tree, source, "_storage_usage")
    initialize = _method(tree, source, "__init__")
    usage_release = _method(tree, source, "release", "_AttachmentUsage")
    checked = _ordered(ADD_ORDER, add, RESOURCES)
    checked += _ordered(INIT_ORDER, initialize, RESOURCES)
    checked += _ordered(USAGE_RESET_ORDER, _method(tree, source, "reset", "_AttachmentUsage"), RESOURCES)
    checked += _ordered(USAGE_RETAIN_ORDER, _method(tree, source, "retain", "_AttachmentUsage"), RESOURCES)
    checked += _ordered(USAGE_RELEASE_ORDER, usage_release, RESOURCES)
    checked += _ordered(PUBLISH_ORDER, publish, RESOURCES)
    checked += _ordered(READ_OBJECT_ORDER, read_object, RESOURCES)
    checked += _ordered(STORAGE_ORDER, storage, RESOURCES)
    # 工作区路径：解析后仍须在允许根下，后缀与保留路径段都受限于固定集合。
    if add.count("source.is_relative_to(self.allowed_root)") != 1:
        raise ValueError(f"{RESOURCES} 的附件路径必须限定在允许根下")
    checked += 1
    if add.count("source.suffix.casefold() not in self.EXTENSIONS") != 1:
        raise ValueError(f"{RESOURCES} 的附件后缀必须匹配固定扩展名集合")
    checked += 1
    if add.count('p.startswith(".env")') != 1:
        raise ValueError(f"{RESOURCES} 的附件路径必须拒绝环境文件")
    checked += 1
    if add.count("part.casefold() for part in relative.parts") != 1:
        raise ValueError(f"{RESOURCES} 的保留路径段必须按 casefold 归一后比较")
    checked += 1
    if "O_NOFOLLOW" not in add or "O_NONBLOCK" not in add:
        raise ValueError(f"{RESOURCES} 的附件必须非阻塞且不跟随符号链接打开")
    checked += 1
    if add.count("self.MAX_BYTES + 1") != 1 or add.count("if len(data) > self.MAX_BYTES:") != 1:
        raise ValueError(f"{RESOURCES} 的附件必须读取上限 + 1 字节后拒绝超限")
    checked += 1
    if add.count('data.decode("utf-8")') != 1:
        raise ValueError(f"{RESOURCES} 的附件必须是 UTF-8 文本")
    checked += 1
    if add.count("name\": wire_text(source.name)") != 1:
        raise ValueError(f"{RESOURCES} 的附件名必须经 wire_text 降级")
    checked += 1
    # 发布标记：只在发布回调中置一次，失败路径按标记决定是否清理。
    if add.count("def mark_published() -> None:\n            nonlocal published\n            published = True") != 1:
        raise ValueError(f"{RESOURCES} 的发布标记必须只置一次")
    checked += 1
    if add.count("self.sessions.cleanup_unreferenced_attachments([digest])") != 1:
        raise ValueError(f"{RESOURCES} 的发布失败必须清理未引用对象")
    checked += 1
    if "self._used_bytes" in add or "self._used_objects" in add:
        raise ValueError(f"{RESOURCES} 的失败回退不得直接改写配额计数")
    checked += 1
    if add.count('                except Exception:\n') != 1 or "                else:" in add:
        raise ValueError(f"{RESOURCES} 的清理失败不得影响原异常")
    checked += 1
    if "\n            raise\n        return attachment" not in add:
        raise ValueError(f"{RESOURCES} 的失败必须重新抛出原异常")
    checked += 1
    # 配额初始化：启动清理临时文件后再全量校验并计量，随后登记真实删除回调。
    if "self.sessions.initialize_attachment_storage(prepare)" not in initialize:
        raise ValueError(f"{RESOURCES} 的启动计量必须在附件写锁内进行")
    checked += 1
    if "self._usage = _attachment_usage(self.root)" not in initialize:
        raise ValueError(f"{RESOURCES} 的配额账本必须按附件根路径共享")
    checked += 1
    if initialize.index("observe_attachment_deletions") > initialize.index(
            "initialize_attachment_storage"):
        raise ValueError(f"{RESOURCES} 的删除回调必须在初始化写锁内、返回前登记")
    checked += 1
    if usage_release.count("max(0, self._used_bytes - size)") != 1 or usage_release.count(
            "max(0, self._used_objects - 1)") != 1:
        raise ValueError(f"{RESOURCES} 的配额释放必须按实际删除对象扣减且不得为负")
    checked += 1
    if "_ATTACHMENT_USAGES: weakref.WeakValueDictionary" not in source:
        raise ValueError(f"{RESOURCES} 的配额账本必须按附件根弱引用共享")
    checked += 1
    if ("_attachment_storage_key(root)" not in source
            or "_ATTACHMENT_USAGES.get(key)" not in source):
        raise ValueError(f"{RESOURCES} 的配额账本必须按规范化附件根查找")
    checked += 1
    if ("os.path.samefile(left, right)" not in source
            or "同一附件根不能归属不同会话根" not in source
            or "同一会话根不能使用不同附件根" not in source):
        raise ValueError(f"{RESOURCES} 的附件根必须唯一绑定会话根并识别路径别名")
    checked += 1
    if ("_ATTACHMENT_ROOT_BINDINGS: dict[" not in source
            or "weakref.ReferenceType[_AttachmentRootBinding]" in source
            or "_ATTACHMENT_ROOT_BINDINGS[sessions_key] = binding" not in source):
        raise ValueError(f"{RESOURCES} 的附件根绑定必须由进程级强引用注册表保留")
    checked += 1
    if ("def _path_component_key(name: str) -> str:" not in session_source
            or 'unicodedata.normalize("NFC", name).casefold()' not in session_source
            or "def _existing_path_case(path: Path) -> Path:" not in session_source
            or "selected = entry.name" not in session_source
            or "_path_component_key(entry.name) != part_key" not in session_source
            or 'return ("path", os.path.normcase(os.path.realpath(' not in session_source):
        raise ValueError(f"{SESSION} 的附件根身份必须使用 Unicode 规范化真实路径")
    checked += 1
    # 发布：先查重，再按两项配额判定，临时文件独占创建后 fsync 替换。
    if publish.count("existing = self._read_object(digest, len(data))") != 1:
        raise ValueError(f"{RESOURCES} 的附件发布必须先查重")
    checked += 1
    if publish.count("exceeds_bytes = used_bytes + len(data) > self.limits.max_bytes") != 1:
        raise ValueError(f"{RESOURCES} 的附件字节配额必须严格大于")
    checked += 1
    if publish.count("exceeds_objects = used_objects + 1 > self.limits.max_objects") != 1:
        raise ValueError(f"{RESOURCES} 的附件对象配额必须严格大于")
    checked += 1
    if publish.count('temporary = self.root / ("tmp-" + uuid.uuid4().hex)') != 1:
        raise ValueError(f"{RESOURCES} 的附件临时名必须使用 tmp- 前缀")
    checked += 1
    if publish.count("os.O_WRONLY | os.O_EXCL") != 1:
        raise ValueError(f"{RESOURCES} 的附件临时文件必须独占创建")
    checked += 1
    if publish.count("os.fsync(handle.fileno())") != 1:
        raise ValueError(f"{RESOURCES} 的附件候选文件必须 fsync")
    checked += 1
    if publish.count("os.replace(temporary, self.root / digest)") != 1:
        raise ValueError(f"{RESOURCES} 的附件必须原子替换发布")
    checked += 1
    if publish.count("self._usage.retain(len(data))") != 1:
        raise ValueError(f"{RESOURCES} 的附件发布必须先记账")
    checked += 1
    if publish.index("self._usage.retain(len(data))") > publish.index("on_published()"):
        raise ValueError(f"{RESOURCES} 的附件回调必须在记账之后")
    checked += 1
    if publish.count("temporary.unlink(missing_ok=True)") != 1:
        raise ValueError(f"{RESOURCES} 的附件临时文件必须在 finally 清理")
    checked += 1
    # 读取对象：lstat、打开后 fstat 与内容摘要三层校验。
    if read_object.count('raise ValueError("附件内容已损坏；请重新添加")') != 3:
        raise ValueError(f"{RESOURCES} 的附件读取必须有三处损坏判定")
    checked += 1
    if read_object.count("O_NOFOLLOW") != 1 or read_object.count("O_NONBLOCK") != 1:
        raise ValueError(f"{RESOURCES} 的附件读取必须非阻塞且不跟随符号链接")
    checked += 1
    if read_object.count("os.close(descriptor)") != 1:
        raise ValueError(f"{RESOURCES} 的附件读取必须关闭未移交的描述符")
    checked += 1
    if read_object.count("hashlib.sha256(data).hexdigest() != digest") != 1:
        raise ValueError(f"{RESOURCES} 的附件读取必须复核 SHA-256")
    checked += 1
    # 配额快照：只校验目录身份并返回增量计数，不重扫对象。
    if "iterdir" in storage:
        raise ValueError(f"{RESOURCES} 的配额读取不得重扫附件目录")
    checked += 1
    if "class AttachmentQuotaExceeded(" not in source:
        raise ValueError(f"{RESOURCES} 缺少 AttachmentQuotaExceeded")
    checked += 1
    return checked


def _index_write_available(path: Path) -> bool:
    connection = sqlite3.connect(path, timeout=0.2, isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        return False
    else:
        connection.execute("ROLLBACK")
        return True
    finally:
        connection.close()


class _Sessions:
    def __init__(self, *, fail_before_publish: Exception | None = None,
                 fail_after_publish: Exception | None = None,
                 fail_cleanup: Exception | None = None) -> None:
        self.entries: list = []
        self.cleaned: list[list[str]] = []
        self.threads: list[str] = []
        self.observers: list = []
        self.root: Path | None = None
        self.attachments_root: Path | None = None
        self.fail_before_publish = fail_before_publish
        self.fail_after_publish = fail_after_publish
        self.fail_cleanup = fail_cleanup

    def require_thread(self, thread_id: str) -> None:
        self.threads.append(thread_id)

    def append_attachment(self, thread_id: str, entry, publish) -> None:
        if self.fail_before_publish is not None:
            raise self.fail_before_publish
        publish()
        if self.fail_after_publish is not None:
            raise self.fail_after_publish
        self.entries.append(entry)

    def cleanup_unreferenced_attachments(self, digests: list[str]) -> None:
        self.cleaned.append(list(digests))
        if self.fail_cleanup is not None:
            raise self.fail_cleanup
        referenced = {entry.payload.get("digest") for entry in self.entries
                      if entry.type == "attachment" and isinstance(entry.payload, dict)}
        for digest in digests:
            if digest in referenced or self.attachments_root is None:
                continue
            path = self.attachments_root / digest
            try:
                original = path.lstat()
            except FileNotFoundError:
                continue
            path.unlink()
            for observer in self.observers:
                observer(original.st_size)

    def initialize_attachment_storage(self, prepare):
        return prepare()

    def observe_attachment_deletions(self, observer) -> None:
        if observer not in self.observers:
            self.observers.append(observer)


def _store(base: Path, name: str, sessions: _Sessions,
           limits: AttachmentStorageLimits | None = None) -> tuple[AttachmentStore, Path]:
    workspace = base / f"{name}-workspace"
    workspace.mkdir(parents=True)
    state = base / f"{name}-state"
    sessions.root = base / f"{name}-sessions"
    sessions.root.mkdir()
    sessions.attachments_root = state
    store = AttachmentStore(sessions, state, workspace,
                            limits=limits if limits is not None else AttachmentStorageLimits())
    return store, workspace


def _real_store(base: Path, name: str, *, max_bytes: int = 64,
                max_objects: int = 4) -> tuple[SessionStore, AttachmentStore, Path]:
    state = base / name
    workspace = state / "workspace"
    workspace.mkdir(parents=True)
    sessions = SessionStore(state / "sessions", attachments_root=state / "attachments")
    store = AttachmentStore(sessions, state / "attachments", workspace,
                            limits=AttachmentStorageLimits(max_bytes=max_bytes,
                                                           max_objects=max_objects))
    return sessions, store, workspace


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"附件添加行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"附件添加行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    except Exception as error:
        raise ValueError(
            f"附件添加行为变化 {label}：期望 ValueError，实际 {type(error).__name__}") from None
    raise ValueError(f"附件添加行为变化 {label}：未抛出错误")


def _expect_quota(call, label: str, **expected: int) -> int:
    try:
        call()
    except AttachmentQuotaExceeded as error:
        checked = _expect_value(
            str(error), "附件存储空间或对象数量已达到上限；请清理状态目录或调整内核配置",
            label + "消息")
        data = error.data
        checked += _expect_value(data.get("code"), "ATTACHMENT_STORAGE_LIMIT", label + "数据码")
        for key, value in expected.items():
            checked += _expect_value(data.get(key), value, f"{label} {key}")
        return checked
    except Exception as error:
        raise ValueError(
            f"附件添加行为变化 {label}：期望 AttachmentQuotaExceeded，实际 "
            f"{type(error).__name__}") from None
    raise ValueError(f"附件添加行为变化 {label}：未抛出错误")


def _read_limit(value: str) -> int:
    name = AttachmentStore.MAX_STORAGE_BYTES_ENV
    previous = os.environ.get(name)
    os.environ[name] = value
    try:
        return AttachmentStore._read_limit(name, 99)
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


def _behavior_checks() -> int:
    checked = 0
    message_path = "path 必须是工作区内的文本文件"
    message_workspace = "附件必须是工作区内支持的文本文件"
    message_readable = "附件必须是工作区内可读取的普通文本文件"
    message_regular = "附件必须是工作区内的普通文本文件"
    message_corrupt = "附件内容已损坏；请重新添加"
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        sessions = _Sessions()
        store, workspace = _store(base, "paths", sessions)
        (workspace / "notes.txt").write_text("hello", encoding="utf-8")

        checked += _expect_error(lambda: store.add("thread-1", ""), message_path, "空路径")
        checked += _expect_error(lambda: store.add("thread-1", 123), message_path, "非字符串路径")
        checked += _expect_error(lambda: store.add("thread-1", "../escape.txt"),
                                 message_workspace, "越界路径")
        (workspace / "notes.bin").write_text("x", encoding="utf-8")
        checked += _expect_error(lambda: store.add("thread-1", "notes.bin"),
                                 message_workspace, "不支持后缀")
        (workspace / ".git").mkdir()
        (workspace / ".git" / "hook.txt").write_text("x", encoding="utf-8")
        checked += _expect_error(lambda: store.add("thread-1", ".git/hook.txt"),
                                 message_workspace, "保留目录")
        (workspace / ".env").write_text("SECRET=1", encoding="utf-8")
        checked += _expect_error(lambda: store.add("thread-1", ".env"),
                                 message_workspace, ".env 文件")
        # 带支持后缀的 .env 前缀文件只能被路径段规则拒绝，隔离后缀检查。
        (workspace / ".env.txt").write_text("SECRET=1", encoding="utf-8")
        checked += _expect_error(lambda: store.add("thread-1", ".env.txt"),
                                 message_workspace, ".env 前缀")
        # 保留目录、环境文件与后缀的大小写无关变体必须同样拒绝（casefold 归一）。
        # 本地磁盘可能大小写不敏感，无法并存 .git/.GIT 等真实目录；这里为每个
        # 保留段建唯一真实目录，再用各种大小写变体路径断言拒绝，直接验证
        # 字符串层 casefold 归一而非文件系统行为，判定与磁盘大小写策略无关。
        casefold_reserve_cases = (
            (".git", (".GIT", ".Git", ".gIt")),
            ("node_modules", ("NODE_MODULES", "Node_Modules", "nODE_modules")),
            (".venv", (".VENV", ".Venv", ".vEnv")),
            (".boss-cli", (".BOSS-CLI", ".Boss-Cli", ".BOSS-cli")),
            (".boss-harness", (".BOSS-HARNESS", ".Boss-Harness", ".BOSS-harness")),
        )
        for reserved, variants in casefold_reserve_cases:
            directory = "casefold-" + reserved.strip(".")
            (workspace / directory).mkdir()
            (workspace / directory / "sample.txt").write_text("x", encoding="utf-8")
            for variant in variants:
                checked += _expect_error(
                    lambda variant=variant, directory=directory: store.add(
                        "thread-1", f"{variant}/{directory}/sample.txt"),
                    message_workspace, f"{reserved} 大小写变体 {variant}")
        env_case_variants = (".ENV", ".Env.TXT", ".env.LOCAL", ".eNv.md", ".ENV.LOCAL")
        for name in env_case_variants:
            if not (workspace / name).exists():
                (workspace / name).write_text("SECRET=1", encoding="utf-8")
            checked += _expect_error(lambda name=name: store.add("thread-1", name),
                                     message_workspace, f".env 大小写变体 {name}")
        # 大写扩展名与保留段无关，按 casefold 归一后仍应正常读取。
        (workspace / "UPPER.TXT").write_text("hello", encoding="utf-8")
        checked += _expect_value(store.add("thread-1", "UPPER.TXT")["bytes"], 5,
                                 "大写后缀可读取")
        checked += _expect_error(lambda: store.add("thread-1", "missing.txt"),
                                 message_readable, "缺失文件")
        (workspace / "folder.txt").mkdir()
        checked += _expect_error(lambda: store.add("thread-1", "folder.txt"),
                                 message_regular, "目录")
        (base / "outside.txt").write_text("secret", encoding="utf-8")
        (workspace / "escape-link.txt").symlink_to(base / "outside.txt")
        checked += _expect_error(lambda: store.add("thread-1", "escape-link.txt"),
                                 message_workspace, "符号链接越界")
        # 工作区内链接先解析再打开：记录按目标文件名与内容登记。
        (workspace / "alias.txt").symlink_to(workspace / "notes.txt")
        alias = store.add("thread-1", "alias.txt")
        checked += _expect_value((alias["name"], alias["digest"]),
                                 ("notes.txt", hashlib.sha256(b"hello").hexdigest()),
                                 "符号链接按解析目标读取")
        (workspace / "huge.txt").write_bytes(b"a" * (AttachmentStore.MAX_BYTES + 1))
        checked += _expect_error(lambda: store.add("thread-1", "huge.txt"),
                                 "文本附件不得超过 2 MiB", "超限文件")
        (workspace / "binary.txt").write_bytes(b"\xff\xfe")
        checked += _expect_error(lambda: store.add("thread-1", "binary.txt"),
                                 "文本附件必须是 UTF-8 文本", "非 UTF-8")

        success_sessions = _Sessions()
        success_store, success_ws = _store(base, "success", success_sessions)
        (success_ws / "notes.txt").write_text("hello", encoding="utf-8")
        attachment = success_store.add("thread-1", "notes.txt")
        digest = hashlib.sha256(b"hello").hexdigest()
        checked += _expect_value(
            (attachment["name"], attachment["bytes"], attachment["mediaType"]),
            ("notes.txt", 5, "text/plain; charset=utf-8"), "记录字段")
        checked += _expect_value(attachment["digest"], digest, "内容摘要")
        checked += _expect_value(len(attachment["id"]), 32, "附件 id 长度")
        checked += _expect_value(
            all(char in "0123456789abcdef" for char in attachment["id"]), True,
            "附件 id 十六进制")
        checked += _expect_value((success_store._used_bytes, success_store._used_objects),
                                 (5, 1), "添加后计数")
        checked += _expect_value((success_store.root / digest).read_bytes(), b"hello",
                                 "对象落盘")
        checked += _expect_value(success_sessions.threads, ["thread-1"], "会话校验")
        checked += _expect_value(
            (success_sessions.entries[0].type, success_sessions.entries[0].payload),
            ("attachment", attachment), "发布条目")

        again = success_store.add("thread-1", "notes.txt")
        checked += _expect_value(again["id"] != attachment["id"], True, "重复添加新 id")
        checked += _expect_value((success_store._used_bytes, success_store._used_objects),
                                 (5, 1), "重复添加不重复计数")
        checked += _expect_value(len(list(success_store.root.iterdir())), 1,
                                 "重复添加不重复落盘")

        empty_sessions = _Sessions()
        empty_store, empty_ws = _store(base, "empty", empty_sessions)
        (empty_ws / "empty.txt").write_bytes(b"")
        empty = empty_store.add("thread-1", "empty.txt")
        checked += _expect_value(
            (empty["bytes"], empty_store._used_bytes, empty_store._used_objects),
            (0, 0, 1), "空文件")

        boundary_sessions = _Sessions()
        boundary_store, boundary_ws = _store(
            base, "boundary", boundary_sessions,
            AttachmentStorageLimits(max_bytes=5, max_objects=10))
        (boundary_ws / "five.txt").write_text("hello", encoding="utf-8")
        boundary_store.add("thread-1", "five.txt")
        checked += _expect_value((boundary_store._used_bytes, boundary_store._used_objects),
                                 (5, 1), "字节配额等于上限允许")

        quota_sessions = _Sessions()
        quota_store, quota_ws = _store(
            base, "bytes-quota", quota_sessions,
            AttachmentStorageLimits(max_bytes=4, max_objects=10))
        (quota_ws / "five.txt").write_text("hello", encoding="utf-8")
        checked += _expect_quota(
            lambda: quota_store.add("thread-1", "five.txt"), "字节配额",
            usedBytes=0, limitBytes=4, requestedBytes=5, usedObjects=0,
            limitObjects=10, requestedObjects=1)
        checked += _expect_value((quota_store._used_bytes, quota_store._used_objects),
                                 (0, 0), "配额拒绝不计数")
        checked += _expect_value(list(quota_store.root.iterdir()), [], "配额拒绝不落盘")

        objects_sessions = _Sessions()
        objects_store, objects_ws = _store(
            base, "objects-quota", objects_sessions,
            AttachmentStorageLimits(max_bytes=1024, max_objects=1))
        (objects_ws / "a.txt").write_text("aaa", encoding="utf-8")
        (objects_ws / "b.txt").write_text("bbb", encoding="utf-8")
        objects_store.add("thread-1", "a.txt")
        checked += _expect_quota(
            lambda: objects_store.add("thread-1", "b.txt"), "对象配额",
            usedBytes=3, limitBytes=1024, requestedBytes=3, usedObjects=1,
            limitObjects=1, requestedObjects=1)
        checked += _expect_value((objects_store._used_bytes, objects_store._used_objects),
                                 (3, 1), "对象配额拒绝不计数")

        dedupe_sessions = _Sessions()
        dedupe_store, dedupe_ws = _store(
            base, "dedupe-quota", dedupe_sessions,
            AttachmentStorageLimits(max_bytes=3, max_objects=1))
        (dedupe_ws / "a.txt").write_text("aaa", encoding="utf-8")
        dedupe_store.add("thread-1", "a.txt")
        dedupe_store.add("thread-1", "a.txt")
        checked += _expect_value((dedupe_store._used_bytes, dedupe_store._used_objects),
                                 (3, 1), "去重优先于配额")

        fail_sessions = _Sessions(fail_after_publish=RuntimeError("发布后失败"))
        fail_store, fail_ws = _store(base, "rollback", fail_sessions)
        (fail_ws / "a.txt").write_text("hello", encoding="utf-8")
        try:
            fail_store.add("thread-1", "a.txt")
        except RuntimeError as error:
            checked += _expect_value(str(error), "发布后失败", "原异常重新抛出")
        else:
            raise ValueError("附件添加行为变化 发布后失败：未抛出错误")
        checked += _expect_value(fail_sessions.cleaned, [[digest]], "发布失败清理未引用对象")
        checked += _expect_value((fail_store._used_bytes, fail_store._used_objects),
                                 (0, 0), "清理成功回退计数")

        pre_sessions = _Sessions(fail_before_publish=RuntimeError("发布前失败"))
        pre_store, pre_ws = _store(base, "pre-failure", pre_sessions)
        (pre_ws / "a.txt").write_text("hello", encoding="utf-8")
        try:
            pre_store.add("thread-1", "a.txt")
        except RuntimeError as error:
            checked += _expect_value(str(error), "发布前失败", "发布前异常原样抛出")
        else:
            raise ValueError("附件添加行为变化 发布前失败：未抛出错误")
        checked += _expect_value(pre_sessions.cleaned, [], "未发布失败不清理")
        checked += _expect_value((pre_store._used_bytes, pre_store._used_objects),
                                 (0, 0), "未发布失败不计数")

        both_sessions = _Sessions(fail_after_publish=RuntimeError("发布后失败"),
                                  fail_cleanup=RuntimeError("清理失败"))
        both_store, both_ws = _store(base, "cleanup-failure", both_sessions)
        (both_ws / "a.txt").write_text("hello", encoding="utf-8")
        try:
            both_store.add("thread-1", "a.txt")
        except RuntimeError as error:
            checked += _expect_value(str(error), "发布后失败", "清理失败仍抛原异常")
        else:
            raise ValueError("附件添加行为变化 清理失败：未抛出错误")
        checked += _expect_value((both_store._used_bytes, both_store._used_objects),
                                 (5, 1), "清理失败不回退计数")

        guard_sessions = _Sessions()
        guard_store, guard_ws = _store(base, "missing-root", guard_sessions)
        (guard_ws / "a.txt").write_text("hello", encoding="utf-8")
        guard_store.root.rmdir()
        checked += _expect_error(lambda: guard_store.add("thread-1", "a.txt"),
                                 "附件目录不可用", "目录缺失")

        file_sessions = _Sessions()
        file_store, file_ws = _store(base, "file-root", file_sessions)
        (file_ws / "a.txt").write_text("hello", encoding="utf-8")
        file_store.root.rmdir()
        file_store.root.write_text("x", encoding="utf-8")
        checked += _expect_error(lambda: file_store._storage_usage(),
                                 "附件目录不可信，写入已停止", "配额读取拒绝非目录")

        tampered_sessions = _Sessions()
        tampered_store, tampered_ws = _store(base, "tampered-object", tampered_sessions)
        (tampered_ws / "a.txt").write_text("hello", encoding="utf-8")
        (tampered_store.root / digest).write_bytes(b"HELLO")
        checked += _expect_error(lambda: tampered_store.add("thread-1", "a.txt"),
                                 message_corrupt, "对象内容被替换")

        short_sessions = _Sessions()
        short_store, short_ws = _store(base, "short-object", short_sessions)
        (short_ws / "a.txt").write_text("hello", encoding="utf-8")
        (short_store.root / digest).write_bytes(b"hell")
        checked += _expect_error(lambda: short_store.add("thread-1", "a.txt"),
                                 message_corrupt, "对象长度不符")

        link_sessions = _Sessions()
        link_store, link_ws = _store(base, "linked-object", link_sessions)
        (link_ws / "a.txt").write_text("hello", encoding="utf-8")
        (link_store.root / digest).write_bytes(b"hello")
        os.link(link_store.root / digest, link_store.root / "linked")
        checked += _expect_error(lambda: link_store.add("thread-1", "a.txt"),
                                 message_corrupt, "对象硬链接")

        limit_name = AttachmentStore.MAX_STORAGE_BYTES_ENV
        limit_message = f"{limit_name} 必须是 1 至 {_MAX_ATTACHMENT_STORAGE_LIMIT} 的十进制整数"
        checked += _expect_value(_read_limit(""), 99, "空白环境变量取默认值")
        checked += _expect_value(_read_limit("   "), 99, "全空白环境变量取默认值")
        checked += _expect_value(_read_limit(" 7 "), 7, "带空白数字")
        checked += _expect_error(lambda: _read_limit("0"), limit_message, "零值")
        checked += _expect_error(lambda: _read_limit("abc"), limit_message, "非数字")
        checked += _expect_error(lambda: _read_limit("9" * 20), limit_message, "超长数字")

        bytes_name = AttachmentStore.MAX_STORAGE_BYTES_ENV
        objects_name = AttachmentStore.MAX_STORAGE_OBJECTS_ENV
        previous_bytes = os.environ.get(bytes_name)
        previous_objects = os.environ.get(objects_name)
        os.environ[bytes_name] = "7"
        os.environ[objects_name] = "3"
        try:
            limits = AttachmentStore.limits_from_environment()
        finally:
            for name, previous in ((bytes_name, previous_bytes), (objects_name, previous_objects)):
                if previous is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = previous
        checked += _expect_value((limits.max_bytes, limits.max_objects), (7, 3),
                                 "环境变量组合")
    return checked


def _consistency_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)

        # 默认布局允许附件根尚不存在，但 AttachmentStore 必须与 SessionStore
        # 声明的附件根一致；不一致在创建目录或计量前失败关闭。
        layout = base / "layout"
        layout_sessions = SessionStore(layout / "sessions")
        layout_store = AttachmentStore(
            layout_sessions, layout / "attachments", layout / "workspace",
            limits=AttachmentStorageLimits())
        checked += _expect_value(
            (layout_store.root, layout_store.root.is_dir()),
            ((layout / "attachments").resolve(), True), "默认附件布局")
        other_attachments = layout / "other-attachments"
        checked += _expect_error(
            lambda: AttachmentStore(
                layout_sessions, other_attachments, layout / "workspace",
                limits=AttachmentStorageLimits()),
            "附件根与会话附件根不一致", "附件根与会话根不一致")
        checked += _expect_value(
            other_attachments.exists(), False, "根不一致时不创建附件目录")
        checked += _expect_error(
            lambda: AttachmentStore(
                layout_sessions, "", layout / "workspace",
                limits=AttachmentStorageLimits()),
            "附件根路径不能为空", "空附件根")
        checked += _expect_error(
            lambda: AttachmentStore(
                layout_sessions, None, layout / "workspace",
                limits=AttachmentStorageLimits()),
            "附件根路径必须是有效路径", "非路径附件根")

        # 不存在的目标根按默认布局创建；相对路径、尾分隔符和符号链接别名
        # 指向同一目录时仍应通过。
        missing = base / "missing"
        missing_sessions = SessionStore(
            missing / "sessions", attachments_root=missing / "attachments")
        missing_store = AttachmentStore(
            missing_sessions, missing / "attachments", missing / "workspace",
            limits=AttachmentStorageLimits())
        checked += _expect_value(
            missing_store.root.is_dir(), True, "不存在附件根按匹配路径创建")
        relative_root = os.path.relpath(
            layout_sessions.attachments_root, Path.cwd()) + os.sep
        relative_store = AttachmentStore(
            layout_sessions, relative_root, layout / "workspace",
            limits=AttachmentStorageLimits())
        checked += _expect_value(
            relative_store.root, layout_sessions.attachments_root,
            "相对路径与尾分隔符规范化")

        linked = base / "linked"
        real_attachments = linked / "real"
        real_attachments.mkdir(parents=True)
        attachment_link = linked / "attachments-link"
        os.symlink(real_attachments, attachment_link)
        linked_sessions = SessionStore(
            linked / "sessions", attachments_root=attachment_link)
        linked_store = AttachmentStore(
            linked_sessions, attachment_link, linked / "workspace",
            limits=AttachmentStorageLimits())
        checked += _expect_value(
            (linked_sessions.attachments_root, linked_store.root),
            (real_attachments.resolve(), real_attachments.resolve()),
            "符号链接附件根规范化")
        other_real = linked / "other"
        other_real.mkdir()
        other_link = linked / "other-link"
        os.symlink(other_real, other_link)
        checked += _expect_error(
            lambda: AttachmentStore(
                linked_sessions, other_link, linked / "workspace",
                limits=AttachmentStorageLimits()),
            "附件根与会话附件根不一致", "符号链接指向其他目录")

        case_base = base / "case"
        case_root = case_base / "attachments"
        case_root.mkdir(parents=True)
        case_alias = case_root.with_name(case_root.name.swapcase())
        case_sessions = SessionStore(
            case_base / "sessions", attachments_root=case_alias)
        if case_alias.exists() and os.path.samefile(case_root, case_alias):
            case_store = AttachmentStore(
                case_sessions, case_root, case_base / "workspace",
                limits=AttachmentStorageLimits())
            checked += _expect_value(
                case_store.root, case_root.resolve(), "大小写别名规范化")
        else:
            checked += _expect_error(
                lambda: AttachmentStore(
                    case_sessions, case_root, case_base / "workspace",
                    limits=AttachmentStorageLimits()),
                "附件根与会话附件根不一致", "大小写不同的独立目录")

        # 一个附件根只能归属一个会话根；同一会话根也不能切换附件根。
        shared_root = base / "binding" / "shared"
        shared_root.mkdir(parents=True)
        owner_a = SessionStore(
            base / "binding" / "a" / "sessions", attachments_root=shared_root)
        root_owner_store = AttachmentStore(
            owner_a, shared_root, base / "binding" / "workspace",
            limits=AttachmentStorageLimits())
        owner_b = SessionStore(
            base / "binding" / "b" / "sessions", attachments_root=shared_root)
        checked += _expect_error(
            lambda: AttachmentStore(
                owner_b, shared_root, base / "binding" / "workspace",
                limits=AttachmentStorageLimits()),
            "同一附件根不能归属不同会话根", "跨会话根共享附件根")

        same_sessions = base / "binding" / "same" / "sessions"
        first_root = base / "binding" / "first"
        second_root = base / "binding" / "second"
        first_owner = SessionStore(same_sessions, attachments_root=first_root)
        first_root_store = AttachmentStore(
            first_owner, first_root, base / "binding" / "workspace",
            limits=AttachmentStorageLimits())
        second_owner = SessionStore(same_sessions, attachments_root=second_root)
        checked += _expect_error(
            lambda: AttachmentStore(
                second_owner, second_root, base / "binding" / "workspace",
                limits=AttachmentStorageLimits()),
            "同一会话根不能使用不同附件根", "同一会话根切换附件根")

        gc_sessions = base / "binding" / "gc" / "sessions"
        gc_first_root = base / "binding" / "gc" / "first"
        gc_second_root = base / "binding" / "gc" / "second"
        gc_owner = SessionStore(gc_sessions, attachments_root=gc_first_root)
        gc_store = AttachmentStore(
            gc_owner, gc_first_root, base / "binding" / "workspace",
            limits=AttachmentStorageLimits())
        del gc_store
        gc.collect()
        gc_second_owner = SessionStore(gc_sessions, attachments_root=gc_second_root)
        checked += _expect_error(
            lambda: AttachmentStore(
                gc_second_owner, gc_second_root, base / "binding" / "workspace",
                limits=AttachmentStorageLimits()),
            "同一会话根不能使用不同附件根",
            "AttachmentStore 回收后仍禁止切换附件根")

        unicode_base = base / "unicode-binding"
        unicode_nfc = "caf\u00e9"
        unicode_nfd = unicodedata.normalize("NFD", unicode_nfc)
        unicode_root = unicode_base / unicode_nfc
        unicode_alias = unicode_base / unicode_nfd
        unicode_workspace = unicode_base / "workspace"
        unicode_root.mkdir(parents=True)
        unicode_workspace.mkdir()
        if unicode_alias.exists() and os.path.samefile(unicode_root, unicode_alias):
            unicode_sessions = SessionStore(
                unicode_base / "sessions", attachments_root=unicode_root)
            unicode_sessions_alias = SessionStore(
                unicode_base / "sessions", attachments_root=unicode_alias)
            unicode_limits = AttachmentStorageLimits(max_bytes=10, max_objects=2)
            unicode_store = AttachmentStore(
                unicode_sessions, unicode_root, unicode_workspace, limits=unicode_limits)
            unicode_store_alias = AttachmentStore(
                unicode_sessions_alias, unicode_alias, unicode_workspace,
                limits=unicode_limits)
            checked += _expect_value(
                os.path.samefile(unicode_store.root, unicode_store_alias.root), True,
                "NFC/NFD 路径别名指向同一实际目录")
            checked += _expect_value(
                session_module._attachment_storage_key(unicode_store.root),
                session_module._attachment_storage_key(unicode_store_alias.root),
                "NFC/NFD 路径别名使用同一存储键")
            unicode_thread = unicode_sessions.create("Unicode 别名")["id"]
            (unicode_workspace / "alias.txt").write_text("hello", encoding="utf-8")
            unicode_store.add(unicode_thread, "alias.txt")
            checked += _expect_value(
                (unicode_store._used_bytes, unicode_store._used_objects,
                 unicode_store_alias._used_bytes, unicode_store_alias._used_objects),
                (5, 1, 5, 1), "NFC/NFD 别名共享配额账本")
            other_unicode_sessions = SessionStore(
                unicode_base / "other-sessions", attachments_root=unicode_alias)
            checked += _expect_error(
                lambda: AttachmentStore(
                    other_unicode_sessions, unicode_alias, unicode_workspace,
                    limits=unicode_limits),
                "同一附件根不能归属不同会话根",
                "NFC/NFD 别名不能让不同会话根共享附件根")
            unicode_sessions.delete_thread(unicode_thread)
            checked += _expect_value(
                (unicode_store._used_bytes, unicode_store._used_objects,
                 unicode_store_alias._used_bytes, unicode_store_alias._used_objects),
                (0, 0, 0, 0), "NFC/NFD 别名共享删除释放")
        else:
            unicode_alias.mkdir()
            unicode_sessions = SessionStore(
                unicode_base / "sessions", attachments_root=unicode_alias)
            checked += _expect_error(
                lambda: AttachmentStore(
                    unicode_sessions, unicode_root, unicode_workspace,
                    limits=AttachmentStorageLimits()),
                "附件根与会话附件根不一致",
                "不同 Unicode 规范形式的独立目录不得合并")

        # 两个 SessionStore 同根时允许共享，且最后配额位不会被旧基线突破。
        same_state = base / "same-root"
        same_attachments = same_state / "attachments"
        same_root_sessions_a = SessionStore(
            same_state / "sessions", attachments_root=same_attachments)
        same_root_sessions_b = SessionStore(
            same_state / "sessions", attachments_root=same_attachments)
        same_limits = AttachmentStorageLimits(max_bytes=5, max_objects=1)
        same_store_a = AttachmentStore(
            same_root_sessions_a, same_attachments, same_state / "workspace",
            limits=same_limits)
        same_store_b = AttachmentStore(
            same_root_sessions_b, same_attachments, same_state / "workspace",
            limits=same_limits)
        same_thread_a = same_root_sessions_a.create("一")["id"]
        same_thread_b = same_root_sessions_a.create("二")["id"]
        same_workspace = same_state / "workspace"
        same_workspace.mkdir()
        (same_workspace / "a.txt").write_text("hello", encoding="utf-8")
        (same_workspace / "b.txt").write_text("world", encoding="utf-8")
        same_store_a.add(same_thread_a, "a.txt")
        checked += _expect_quota(
            lambda: same_store_b.add(same_thread_b, "b.txt"),
            "两个 SessionStore 同根共享配额",
            usedBytes=5, limitBytes=5, requestedBytes=5, usedObjects=1,
            limitObjects=1, requestedObjects=1)

        # 启动先清理临时对象再计量：残留临时文件不占配额。
        startup = base / "startup"
        attachments_root = startup / "attachments"
        attachments_root.mkdir(parents=True, mode=0o700)
        retained = b"hello"
        retained_digest = hashlib.sha256(retained).hexdigest()
        (attachments_root / retained_digest).write_bytes(retained)
        os.chmod(attachments_root / retained_digest, 0o600)
        stale_temp = attachments_root / ("tmp-" + "a" * 32)
        stale_temp.write_bytes(b"x" * 50)
        os.chmod(stale_temp, 0o600)
        sessions = SessionStore(startup / "sessions", attachments_root=attachments_root)
        store = AttachmentStore(sessions, attachments_root, startup / "workspace",
                                limits=AttachmentStorageLimits(max_bytes=5, max_objects=1))
        checked += _expect_value(stale_temp.exists(), False, "启动清理残留临时文件")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "启动清理后再计量")
        workspace = startup / "workspace"
        workspace.mkdir(parents=True)
        thread_id = sessions.create("启动")["id"]
        (workspace / "same.txt").write_bytes(retained)
        store.add(thread_id, "same.txt")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "临时文件不阻塞复用已有对象")

        # 删除会话后按实际删除的对象释放配额。
        sessions, store, workspace = _real_store(base, "delete", max_bytes=5, max_objects=1)
        first = sessions.create("一")["id"]
        second = sessions.create("二")["id"]
        (workspace / "first.txt").write_text("hello", encoding="utf-8")
        (workspace / "second.txt").write_text("world", encoding="utf-8")
        store.add(first, "first.txt")
        checked += _expect_quota(
            lambda: store.add(second, "second.txt"), "删除前配额",
            usedBytes=5, limitBytes=5, requestedBytes=5, usedObjects=1,
            limitObjects=1, requestedObjects=1)
        sessions.delete_thread(first)
        checked += _expect_value((store._used_bytes, store._used_objects), (0, 0),
                                 "删除会话释放配额")
        checked += _expect_value(list(store.root.iterdir()), [], "删除会话清理对象")
        store.add(second, "second.txt")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "释放后可重新写入")

        # 仍有其他会话引用时保留占用，最后一个引用删除后才释放。
        sessions, store, workspace = _real_store(base, "shared-quota",
                                                 max_bytes=10, max_objects=2)
        first = sessions.create("一")["id"]
        second = sessions.create("二")["id"]
        (workspace / "shared.txt").write_text("hello", encoding="utf-8")
        store.add(first, "shared.txt")
        store.add(second, "shared.txt")
        sessions.delete_thread(first)
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "仍有共享引用时保留占用")
        sessions.delete_thread(second)
        checked += _expect_value((store._used_bytes, store._used_objects), (0, 0),
                                 "最后一个引用删除后释放占用")

        # 发布后、写入引用前失败：清理实际删除对象并释放配额。
        sessions, store, workspace = _real_store(base, "rollback-real",
                                                 max_bytes=5, max_objects=1)
        thread_id = sessions.create("回退")["id"]
        (workspace / "a.txt").write_text("hello", encoding="utf-8")
        original_fsync = session_module._fsync_directory
        calls = {"count": 0}

        def fail_first_fsync(path: Path) -> None:
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("目录同步失败")
            original_fsync(path)

        session_module._fsync_directory = fail_first_fsync
        try:
            try:
                store.add(thread_id, "a.txt")
            except RuntimeError as error:
                checked += _expect_value(str(error), "目录同步失败", "真实回退原异常")
            else:
                raise ValueError("附件添加行为变化 真实回退：未抛出错误")
        finally:
            session_module._fsync_directory = original_fsync
        checked += _expect_value(list(store.root.iterdir()), [], "未引用对象实际删除")
        checked += _expect_value((store._used_bytes, store._used_objects), (0, 0),
                                 "实际删除后释放配额")
        (workspace / "b.txt").write_text("world", encoding="utf-8")
        store.add(thread_id, "b.txt")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "回退释放后可重新写入")

        # 引用已写入而索引刷新失败：对象仍被引用，不能盲目扣减配额。
        sessions, store, workspace = _real_store(base, "index-failure",
                                                 max_bytes=5, max_objects=1)
        thread_id = sessions.create("索引")["id"]
        (workspace / "a.txt").write_text("hello", encoding="utf-8")
        original_index = sessions._index_thread

        def failing_index(thread_id: str, connection) -> None:
            raise RuntimeError("索引刷新失败")

        sessions._index_thread = failing_index
        try:
            try:
                store.add(thread_id, "a.txt")
            except RuntimeError as error:
                checked += _expect_value(str(error), "索引刷新失败", "索引失败原异常")
            else:
                raise ValueError("附件添加行为变化 索引失败：未抛出错误")
        finally:
            sessions._index_thread = original_index
        digest = hashlib.sha256(b"hello").hexdigest()
        checked += _expect_value((store.root / digest).exists(), True, "引用仍在时保留对象")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "引用仍在时不回退配额")
        entries = sessions.read_entries(thread_id)
        attachment = next(entry["payload"] for entry in entries if entry["type"] == "attachment")
        checked += _expect_value(store.read(thread_id, attachment["id"])["content"], "hello",
                                 "索引失败后引用仍可读")
        (workspace / "b.txt").write_text("world", encoding="utf-8")
        checked += _expect_quota(
            lambda: store.add(thread_id, "b.txt"), "索引失败后仍受配额限制",
            usedBytes=5, limitBytes=5, requestedBytes=5, usedObjects=1,
            limitObjects=1, requestedObjects=1)
        reopened_sessions = SessionStore(base / "index-failure" / "sessions",
                                         attachments_root=base / "index-failure" / "attachments")
        reopened_store = AttachmentStore(
            reopened_sessions, base / "index-failure" / "attachments", workspace,
            limits=AttachmentStorageLimits(max_bytes=5, max_objects=1))
        checked += _expect_value(
            (reopened_store._used_bytes, reopened_store._used_objects), (5, 1),
            "重启扫描保留引用对象配额")
        sessions.delete_thread(thread_id)
        checked += _expect_value((store._used_bytes, store._used_objects), (0, 0),
                                 "索引失败会话删除后释放配额")

        # 重启完成待删除会话后，附件配额按剩余磁盘对象计量。
        sessions, store, workspace = _real_store(base, "recover-delete",
                                                 max_bytes=5, max_objects=1)
        removed = sessions.create("待删")["id"]
        (workspace / "removed.txt").write_text("hello", encoding="utf-8")
        store.add(removed, "removed.txt")
        sessions._write_delete_intent(removed, sessions.read_entries(removed))
        reopened_sessions = SessionStore(base / "recover-delete" / "sessions",
                                         attachments_root=base / "recover-delete" / "attachments")
        reopened_store = AttachmentStore(
            reopened_sessions, base / "recover-delete" / "attachments", workspace,
            limits=AttachmentStorageLimits(max_bytes=5, max_objects=1))
        checked += _expect_value(
            (reopened_sessions.path_for(removed).exists(), reopened_store._used_bytes,
             reopened_store._used_objects), (False, 0, 0), "重启完成删除后配额归零")
        kept = reopened_sessions.create("新会话")["id"]
        (workspace / "kept.txt").write_text("world", encoding="utf-8")
        reopened_store.add(kept, "kept.txt")
        checked += _expect_value((reopened_store._used_bytes, reopened_store._used_objects),
                                 (5, 1), "恢复删除后可重新写入")

        # 并发争抢最后一个配额位：恰好一个成功，计数与磁盘一致。
        sessions, store, workspace = _real_store(base, "race-quota",
                                                 max_bytes=16, max_objects=1)
        first = sessions.create("一")["id"]
        second = sessions.create("二")["id"]
        (workspace / "a.txt").write_text("hello", encoding="utf-8")
        (workspace / "b.txt").write_text("world", encoding="utf-8")
        barrier = threading.Barrier(2)
        results: list[object] = []

        def race_add(thread_id: str, relative: str) -> None:
            barrier.wait()
            try:
                results.append(store.add(thread_id, relative))
            except Exception as error:
                results.append(error)

        workers = [threading.Thread(target=race_add, args=(first, "a.txt")),
                   threading.Thread(target=race_add, args=(second, "b.txt"))]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        checked += _expect_value(
            (sum(isinstance(item, dict) for item in results),
             sum(isinstance(item, AttachmentQuotaExceeded) for item in results)),
            (1, 1), "并发争抢最后配额位")
        files = list(store.root.iterdir())
        checked += _expect_value(
            (store._used_bytes, store._used_objects),
            (sum(path.stat().st_size for path in files), len(files)),
            "并发配额计数与磁盘一致")
        checked += _expect_value((store._used_bytes, store._used_objects), (5, 1),
                                 "并发后仅保留一个对象")

        # 并发新增与删除：无论谁先获得写锁，结束后计数都与磁盘一致。
        for round_number in range(4):
            sessions, store, workspace = _real_store(
                base, f"race-delete-{round_number}", max_bytes=5, max_objects=1)
            owner = sessions.create("持有")["id"]
            newcomer = sessions.create("新增")["id"]
            (workspace / "a.txt").write_text("hello", encoding="utf-8")
            (workspace / "b.txt").write_text("world", encoding="utf-8")
            store.add(owner, "a.txt")
            barrier = threading.Barrier(2)
            outcomes: dict[str, object] = {}
            errors: list[BaseException] = []

            def delete_owner() -> None:
                barrier.wait()
                try:
                    outcomes["delete"] = sessions.delete_thread(owner)
                except BaseException as error:
                    errors.append(error)

            def add_new() -> None:
                barrier.wait()
                try:
                    outcomes["add"] = store.add(newcomer, "b.txt")
                except BaseException as error:
                    outcomes["add"] = error

            workers = [threading.Thread(target=delete_owner),
                       threading.Thread(target=add_new)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            checked += _expect_value(errors, [], f"并发删除第 {round_number} 轮无异常")
            if isinstance(outcomes["add"], AttachmentQuotaExceeded):
                store.add(newcomer, "b.txt")
            elif not isinstance(outcomes["add"], dict):
                raise ValueError(
                    f"附件添加行为变化 并发新增第 {round_number} 轮："
                    f"未预期 {type(outcomes['add']).__name__}: {outcomes['add']}")
            files = list(store.root.iterdir())
            checked += _expect_value(
                (store._used_bytes, store._used_objects),
                (sum(path.stat().st_size for path in files), len(files)),
                f"并发删除与新增第 {round_number} 轮计数一致")
            checked += _expect_value(
                (store._used_bytes, store._used_objects), (5, 1),
                f"并发删除与新增第 {round_number} 轮仅保留新对象")

        # 两个 SessionStore 并发启动与删除：启动扫描持有跨实例写事务，且删除后
        # 共享账本立即同步，不能留下幽灵占用。
        state = base / "dual-startup"
        workspace = state / "workspace"
        workspace.mkdir(parents=True)
        attachments = state / "attachments"
        sessions_a = SessionStore(state / "sessions", attachments_root=attachments)
        store_a = AttachmentStore(sessions_a, attachments, workspace,
                                  limits=AttachmentStorageLimits(max_bytes=10, max_objects=2))
        owner = sessions_a.create("并发启动")["id"]
        (workspace / "first.txt").write_text("hello", encoding="utf-8")
        first_attachment = store_a.add(owner, "first.txt")
        object_path = store_a.root / first_attachment["digest"]
        sessions_b = SessionStore(state / "sessions", attachments_root=attachments)
        scan_entered = threading.Event()
        release_scan = threading.Event()
        scan_threads: list[threading.Thread] = []
        scanned_store: dict[str, object] = {}
        original_lstat = Path.lstat

        def paused_lstat(path: Path):
            observed = original_lstat(path)
            if (scan_threads and threading.current_thread() is scan_threads[0]
                    and path == object_path):
                scan_entered.set()
                if not release_scan.wait(5):
                    raise TimeoutError("并发启动扫描等待超时")
            return observed

        def initialize_second_store() -> None:
            scan_threads.append(threading.current_thread())
            try:
                scanned_store["store"] = AttachmentStore(
                    sessions_b, attachments, workspace,
                    limits=AttachmentStorageLimits(max_bytes=10, max_objects=2))
            except BaseException as error:
                scanned_store["error"] = error

        scanner = threading.Thread(target=initialize_second_store)
        deletion: dict[str, object] = {}
        deleter: threading.Thread | None = None
        transaction_attempted = threading.Event()
        original_transaction = sessions_a._index.transaction

        @contextmanager
        def tracked_transaction():
            transaction_attempted.set()
            with original_transaction() as connection:
                yield connection

        try:
            Path.lstat = paused_lstat
            scanner.start()
            if not scan_entered.wait(5):
                raise ValueError("附件添加行为变化 并发启动：扫描未进入预期位置")
            checked += _expect_value(
                _index_write_available(sessions_a.database_path), False,
                "启动扫描持有跨实例写事务")
            sessions_a._index.transaction = tracked_transaction

            def delete_first_owner() -> None:
                try:
                    deletion["event"] = sessions_a.delete_thread(owner)
                except BaseException as error:
                    deletion["error"] = error

            deleter = threading.Thread(target=delete_first_owner)
            deleter.start()
            checked += _expect_value(
                transaction_attempted.wait(5), True, "并发删除进入共享写事务竞争")
        finally:
            release_scan.set()
            if scanner.ident is not None:
                scanner.join(5)
            if deleter is not None and deleter.ident is not None:
                deleter.join(5)
            sessions_a._index.transaction = original_transaction
            Path.lstat = original_lstat
        if scanner.is_alive():
            raise ValueError("附件添加行为变化 并发启动：启动线程未结束")
        if "store" not in scanned_store:
            error = scanned_store.get("error")
            raise ValueError(f"附件添加行为变化 并发启动：{type(error).__name__}: {error}")
        if deleter is None:
            raise ValueError("附件添加行为变化 并发删除：删除线程未启动")
        if deleter.is_alive():
            raise ValueError("附件添加行为变化 并发删除：删除线程未结束")
        if "error" in deletion:
            raise ValueError(f"附件添加行为变化 并发删除：{deletion['error']}")
        store_b = scanned_store["store"]
        checked += _expect_value(object_path.exists(), False, "并发启动后删除对象已清理")
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects),
            (0, 0, 0, 0), "并发启动与删除后双实例共享配额归零")

        # 两个 AttachmentStore 共享同一附件根的增量账本：一个实例新增后另一个必须
        # 立即看到，删除释放后两边同步，不能以旧基线突破配额。
        state = base / "dual-quota"
        workspace = state / "workspace"
        workspace.mkdir(parents=True)
        attachments = state / "attachments"
        sessions_a = SessionStore(state / "sessions", attachments_root=attachments)
        sessions_b = SessionStore(state / "sessions", attachments_root=attachments)
        limits = AttachmentStorageLimits(max_bytes=10, max_objects=2)
        store_a = AttachmentStore(sessions_a, attachments, workspace, limits=limits)
        store_b = AttachmentStore(sessions_b, attachments, workspace, limits=limits)
        first = sessions_a.create("一")["id"]
        second = sessions_a.create("二")["id"]
        third = sessions_a.create("三")["id"]
        (workspace / "first.txt").write_text("hello", encoding="utf-8")
        (workspace / "second.txt").write_text("world", encoding="utf-8")
        (workspace / "third.txt").write_text("extra", encoding="utf-8")
        store_a.add(first, "first.txt")
        store_a.add(second, "second.txt")
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects),
            (10, 2, 10, 2), "双实例共享新增后的配额")
        checked += _expect_quota(
            lambda: store_b.add(third, "third.txt"), "双实例旧基线不得突破配额",
            usedBytes=10, limitBytes=10, requestedBytes=5, usedObjects=2,
            limitObjects=2, requestedObjects=1)
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects, len(list(attachments.iterdir()))),
            (10, 2, 10, 2, 2), "双实例拒绝后配额与磁盘一致")
        sessions_a.delete_thread(first)
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects),
            (5, 1, 5, 1), "双实例共享删除后的配额")
        store_b.add(third, "third.txt")
        files = list(attachments.iterdir())
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects,
             sum(path.stat().st_size for path in files), len(files)),
            (10, 2, 10, 2, 10, 2), "双实例删除后新增与磁盘一致")

        # 双实例并发争抢最后配额位：SQLite 写事务与共享账本共同保证仅一个成功。
        state = base / "dual-race"
        workspace = state / "workspace"
        workspace.mkdir(parents=True)
        attachments = state / "attachments"
        sessions_a = SessionStore(state / "sessions", attachments_root=attachments)
        sessions_b = SessionStore(state / "sessions", attachments_root=attachments)
        race_limits = AttachmentStorageLimits(max_bytes=5, max_objects=1)
        store_a = AttachmentStore(sessions_a, attachments, workspace, limits=race_limits)
        store_b = AttachmentStore(sessions_b, attachments, workspace, limits=race_limits)
        first = sessions_a.create("一")["id"]
        second = sessions_a.create("二")["id"]
        (workspace / "a.txt").write_text("hello", encoding="utf-8")
        (workspace / "b.txt").write_text("world", encoding="utf-8")
        barrier = threading.Barrier(2)
        outcomes: list[object] = []

        def race_instance(store: AttachmentStore, thread_id: str, relative: str) -> None:
            barrier.wait()
            try:
                outcomes.append(store.add(thread_id, relative))
            except Exception as error:
                outcomes.append(error)

        workers = [
            threading.Thread(target=race_instance, args=(store_a, first, "a.txt")),
            threading.Thread(target=race_instance, args=(store_b, second, "b.txt")),
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        checked += _expect_value(
            (sum(isinstance(item, dict) for item in outcomes),
             sum(isinstance(item, AttachmentQuotaExceeded) for item in outcomes)),
            (1, 1), "双实例并发争抢最后配额位")
        files = list(attachments.iterdir())
        checked += _expect_value(
            (store_a._used_bytes, store_a._used_objects,
             store_b._used_bytes, store_b._used_objects,
             sum(path.stat().st_size for path in files), len(files)),
            (5, 1, 5, 1, 5, 1), "双实例并发后配额与磁盘一致")
    return checked


def main() -> int:
    try:
        checked = check_attachment_add()
        scenarios = _behavior_checks() + _consistency_checks()
    except (ValueError, SyntaxError) as error:
        print(f"附件添加核对失败，{error}", file=sys.stderr)
        return 2
    print(f"附件添加一致：{checked} 项边界、配额与发布校验、{scenarios} 个行为场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
