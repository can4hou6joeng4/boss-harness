#!/usr/bin/env python3
"""对照子进程输出捕获的溢出、失败与收尾口径。

`BoundedProcessOutput` 用三个 daemon 线程读取 stdout / stderr 并向 stdin 写入：
POSIX 真实管道切换为非阻塞并按不受 `FD_SETSIZE` 限制的 `select.poll` 轮询，所有
线程共享同一条单调截止时间；内存流与非 POSIX 回退阻塞访问并检查 `_stop`，无
`read1` 时显式回退 `stream.read(CHUNK_BYTES)`，但阻塞中的非 POSIX 读取仍无法被
`abort()` 打断，只能依赖管道关闭或上层不等待；POSIX 写入循环与溢出排空各有独立
放弃期限，到期置 `_stop`、关闭 stdin 并标记 abandoned。任一操作抛异常设置
`failed`，全部线程结束后设置 `done`；`join` 只做共享截止时间内的有界等待，返回
非 settled 时自行置 `_stop`，`settled` 区分正常收尾与放弃等待，`alive` 报告是否
仍有已启动且存活的线程，`close_unstarted` 只关闭尚未启动线程对应的管道。本脚本
用本地 Python 子进程、真实管道与自定义流做行为对照，不访问网络、模型或招聘平台。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/process_io.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.process_io import BoundedProcessOutput  # noqa: E402

READ_ORDER = (
    "descriptor = self._descriptor(stream)",
    "if descriptor is None:",
    'reader = getattr(stream, "read1", None)',
    "if not callable(reader):",
    "reader = stream.read",
    "while not self._stop.is_set() and not self.overflow.is_set():",
    "chunk = reader(self.CHUNK_BYTES)",
    "if not chunk:",
    "if self._stop.is_set():",
    "self._abandoned = True",
    "if not self._record(chunk, destination):",
    "if self._stop.is_set():",
    "self._abandoned = True",
    "os.set_blocking(descriptor, False)",
    "poller = select.poll()",
    "poller.register(descriptor, select.POLLIN)",
    "drain_deadline: float | None = None",
    "while not self._stop.is_set():",
    "if self.overflow.is_set() and drain_deadline is None:",
    "drain_deadline = time.monotonic() + self.TEARDOWN_TIMEOUT_SECONDS",
    "remaining = drain_deadline - time.monotonic()",
    "if remaining <= 0:",
    "self._abandoned = True",
    "self._stop.set()",
    "poller.poll(max(1, int(timeout * 1000)))",
    "chunk = os.read(descriptor, self.CHUNK_BYTES)",
    "except BlockingIOError:",
    "if not chunk:",
    "if self.overflow.is_set():",
    "if not self._record(chunk, destination):",
    "self._abandoned = True",
    "stream.close()",
)

RECORD_ORDER = (
    "with self._lock:",
    "if self.overflow.is_set():",
    "if self._bytes + len(chunk) > self._limit:",
    "self.overflow.set()",
    "self._bytes += len(chunk)",
    "destination.extend(chunk)",
)

RUN_ORDER = (
    "try:",
    "operation(*args)",
    "except Exception:",
    "with self._lock:",
    "self.failed = True",
    "finally:",
    "self._remaining -= 1",
    "if self._remaining == 0:",
    "self.done.set()",
)

WRITE_ORDER = (
    'payload = text.encode("utf-8")',
    "descriptor = self._descriptor(stream)",
    "if descriptor is None:",
    "stream.write(payload)",
    "stream.flush()",
    "except BrokenPipeError:",
    "os.set_blocking(descriptor, False)",
    "poller = select.poll()",
    "poller.register(descriptor, select.POLLOUT)",
    "write_deadline = time.monotonic() + self.TEARDOWN_TIMEOUT_SECONDS",
    "while offset < len(payload) and not self._stop.is_set():",
    "remaining = write_deadline - time.monotonic()",
    "if remaining <= 0:",
    "self._stop.set()",
    "self._abandoned = True",
    "break",
    "timeout = min(self.POLL_SECONDS, remaining)",
    "poller.poll(max(1, int(timeout * 1000)))",
    "written = os.write(descriptor, payload[offset:offset + self.CHUNK_BYTES])",
    "except BlockingIOError:",
    "offset += written",
    "if offset < len(payload):",
    "self._stop.set()",
    "self._abandoned = True",
    "stream.flush()",
    "except BrokenPipeError:",
    "stream.close()",
)

DESCRIPTOR_ORDER = (
    'if os.name != "posix":',
    "return None",
    "descriptor = stream.fileno()",
    "except (AttributeError, OSError, ValueError):",
    "return descriptor if isinstance(descriptor, int) else None",
)

JOIN_ORDER = (
    "if deadline is None:",
    "deadline = time.monotonic() + max(0.0, timeout)",
    "for thread in self._threads:",
    "if thread.ident is not None:",
    "thread.join(max(0.0, deadline - time.monotonic()))",
    "stopped = not self.alive()",
    "if not stopped or not self.settled():",
    "self._stop.set()",
    "return stopped",
)

SETTLED_ORDER = (
    "return not self.alive() and not self._abandoned",
)

ABORT_ORDER = (
    "self._abandoned = True",
    "self._stop.set()",
)

ALIVE_ORDER = (
    "return any(thread.ident is not None and thread.is_alive() for thread in self._threads)",
)

CLOSE_ORDER = (
    "for thread, stream in zip(self._threads, self._pipes):",
    "if thread.ident is None:",
    "stream.close()",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "BoundedProcessOutput":
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"缺少 BoundedProcessOutput.{name}")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"进程输出捕获行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _Recorder:
    """按块返回固定字节的读取流，可注入异常。"""

    def __init__(self, payload: bytes = b"", *, error: Exception | None = None,
                 chunk: int | None = None) -> None:
        self.payload = payload
        self.error = error
        self.chunk = chunk
        self.closed = False

    def read1(self, size: int) -> bytes:
        if self.error is not None:
            raise self.error
        take = size if self.chunk is None else min(size, self.chunk)
        data, self.payload = self.payload[:take], self.payload[take:]
        return data

    def close(self) -> None:
        self.closed = True


class _Writer:
    def __init__(self) -> None:
        self.data = b""
        self.flushed = False
        self.closed = False

    def write(self, chunk: bytes) -> None:
        self.data += chunk

    def flush(self) -> None:
        self.flushed = True

    def close(self) -> None:
        self.closed = True


class _BrokenWriter(_Writer):
    def write(self, chunk: bytes) -> None:
        raise BrokenPipeError()


class _Blocking:
    def __init__(self) -> None:
        self.gate = threading.Event()
        self.closed = False

    def read1(self, size: int) -> bytes:
        self.gate.wait(5)
        return b""

    def close(self) -> None:
        self.closed = True


class _BlockingWriter(_Writer):
    def __init__(self) -> None:
        super().__init__()
        self.gate = threading.Event()

    def write(self, chunk: bytes) -> None:
        self.gate.wait(5)
        self.data += chunk


class _FakeProcess:
    def __init__(self, stdout, stderr, stdin=None) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.stdin = stdin


class _ReadOnly:
    """只实现 read(size)、故意没有 read1 的阻塞流，验证非 POSIX 显式回退。"""

    def __init__(self, payload: bytes = b"", *, chunk: int | None = None) -> None:
        self.payload = payload
        self.chunk = chunk
        self.sizes: list[int] = []
        self.closed = False
        self.on_read = None

    def read(self, size: int) -> bytes:
        self.sizes.append(size)
        if self.on_read is not None:
            self.on_read()
        take = size if self.chunk is None else min(size, self.chunk)
        data, self.payload = self.payload[:take], self.payload[take:]
        return data

    def close(self) -> None:
        self.closed = True


def _high_fd_checks() -> int:
    if os.name != "posix":
        print("高 fd 真实管道检查跳过：仅 POSIX 支持高编号文件描述符管道")
        return 0
    try:
        import fcntl
        import resource
    except ImportError:
        print("高 fd 真实管道检查跳过：当前平台缺少 fcntl 或 resource 模块")
        return 0

    minimum_fd = 1104
    required_limit = minimum_fd + 2
    original_limits = None
    stdout_read = stdout_write = stdin_read = stdin_write = None
    high_stdout = high_stdin = None
    stdout_stream = stdin_stream = None
    guard = None
    checked = 0
    try:
        try:
            soft_limit, hard_limit = resource.getrlimit(resource.RLIMIT_NOFILE)
            hard_is_unlimited = hard_limit == resource.RLIM_INFINITY
            if not hard_is_unlimited and hard_limit < required_limit:
                print(
                    f"高 fd 真实管道检查跳过：RLIMIT_NOFILE soft={soft_limit}，"
                    f"hard={hard_limit}，不足以容纳两个 fd >= {minimum_fd}"
                )
                return 0
            soft_is_unlimited = soft_limit == resource.RLIM_INFINITY
            if not soft_is_unlimited and soft_limit < required_limit:
                target_soft_limit = (
                    minimum_fd + 64
                    if hard_is_unlimited
                    else min(hard_limit, minimum_fd + 64)
                )
                resource.setrlimit(
                    resource.RLIMIT_NOFILE, (target_soft_limit, hard_limit)
                )
                original_limits = (soft_limit, hard_limit)
        except (OSError, ValueError) as error:
            print(f"高 fd 真实管道检查跳过：无法调整 RLIMIT_NOFILE（{error}）")
            return 0
        stdout_read, stdout_write = os.pipe()
        stdin_read, stdin_write = os.pipe()
        high_stdout = fcntl.fcntl(stdout_read, fcntl.F_DUPFD, minimum_fd)
        os.close(stdout_read)
        stdout_read = None
        high_stdin = fcntl.fcntl(stdin_write, fcntl.F_DUPFD, minimum_fd)
        os.close(stdin_write)
        stdin_write = None
        stdout_stream = os.fdopen(high_stdout, "rb", buffering=0)
        high_stdout = None
        stdin_stream = os.fdopen(high_stdin, "wb", buffering=0)
        high_stdin = None
        checked += _expect(
            (stdout_stream.fileno() >= minimum_fd, stdin_stream.fileno() >= minimum_fd),
            (True, True),
            "高 fd 真实管道定位",
        )
        os.write(stdout_write, b"high-fd-output")
        os.close(stdout_write)
        stdout_write = None
        guard = BoundedProcessOutput(
            _FakeProcess(stdout_stream, _Recorder(), stdin_stream),
            "high-fd",
            1024,
        )
        guard.start()
        checked += _expect(guard.join(2), True, "高 fd 真实管道收尾")
        checked += _expect(
            (bytes(guard.stdout), guard.failed, guard.settled(), guard.done.is_set()),
            (b"high-fd-output", False, True, True),
            "高 fd 真实管道输出",
        )
        with os.fdopen(stdin_read, "rb", buffering=0) as reader:
            stdin_read = None
            received = reader.read()
        checked += _expect(
            (received, guard.alive()),
            (b"high-fd", False),
            "高 fd 真实管道输入",
        )
        return checked
    finally:
        if guard is not None and guard.alive():
            guard.abort()
            guard.join(2)
        for stream in (stdout_stream, stdin_stream):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        for descriptor in (stdout_read, stdout_write, stdin_read, stdin_write,
                           high_stdout, high_stdin):
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
        if original_limits is not None:
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, original_limits)
            except (OSError, ValueError) as error:
                raise ValueError(f"无法恢复 RLIMIT_NOFILE soft limit（{error}）") from error


def check_process_io() -> int:
    source = _read(MODULE)
    tree = ast.parse(source)
    checked = _ordered(READ_ORDER, _method(tree, source, "_read"), "_read")
    if "select.select(" in source:
        raise ValueError("进程输出捕获行为变化：仍使用受 FD_SETSIZE 限制的 select.select")
    checked += 1
    checked += _ordered(RECORD_ORDER, _method(tree, source, "_record"), "_record")
    checked += _ordered(RUN_ORDER, _method(tree, source, "_run"), "_run")
    checked += _ordered(WRITE_ORDER, _method(tree, source, "_write"), "_write")
    checked += _ordered(DESCRIPTOR_ORDER, _method(tree, source, "_descriptor"), "_descriptor")
    checked += _ordered(JOIN_ORDER, _method(tree, source, "join"), "join")
    join_method = _method(tree, source, "join")
    if "thread.join(timeout)" in join_method:
        raise ValueError("进程输出捕获行为变化 join：仍按线程重复等待完整 timeout")
    checked += 1
    checked += _ordered(SETTLED_ORDER, _method(tree, source, "settled"), "settled")
    checked += _ordered(ABORT_ORDER, _method(tree, source, "abort"), "abort")
    checked += _ordered(ALIVE_ORDER, _method(tree, source, "alive"), "alive")
    checked += _ordered(CLOSE_ORDER, _method(tree, source, "close_unstarted"), "close_unstarted")
    init = _method(tree, source, "__init__")
    checked += _ordered((
        "CHUNK_BYTES = 64 * 1024",
        "POLL_SECONDS = 0.05",
        "TEARDOWN_TIMEOUT_SECONDS = 1.0",
    ), source, "CHUNK_BYTES")
    checked += _ordered((
        "self._remaining = 2 + (stdin is not None)",
        "self._stop = threading.Event()",
        "self._abandoned = False",
        'threading.Thread(target=self._run, args=(self._read, process.stdout, self.stdout)',
        'threading.Thread(target=self._run, args=(self._read, process.stderr, self.stderr)',
        "self._threads.append(threading.Thread(target=self._run,",
        "args=(self._write, process.stdin, stdin)",
        "self._pipes = [process.stdout, process.stderr] + ([process.stdin] if stdin is not None else [])",
    ), init, "__init__")
    if BoundedProcessOutput.CHUNK_BYTES != 64 * 1024:
        raise ValueError(f"{MODULE} 的分块上限必须是 64 KiB")
    checked += 1
    if BoundedProcessOutput.TEARDOWN_TIMEOUT_SECONDS != 1.0:
        raise ValueError(f"{MODULE} 的收尾放弃期限必须是 1.0 秒")
    checked += 1
    # 行为：两条读取流聚合到各自缓冲，全部结束后 done 置位。
    stdout, stderr = _Recorder(b"out"), _Recorder(b"err")
    guard = BoundedProcessOutput(_FakeProcess(stdout, stderr), None, 1024)
    guard.start()
    joined = guard.join(2)
    checked += _expect((bytes(guard.stdout), bytes(guard.stderr), guard.overflow.is_set(),
                        guard.failed, guard.done.is_set(), joined, guard.alive()),
                       (b"out", b"err", False, False, True, True, False), "流聚合")
    # 行为：标准输入按 UTF-8 写入真实子进程并读回。
    process = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    guard = BoundedProcessOutput(process, "你好", 1024)
    guard.start()
    joined = guard.join(5)
    try:
        process.wait(timeout=5)
        waited = True
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
        waited = False
    checked += _expect((bytes(guard.stdout), guard.failed, joined, guard.done.is_set(), waited),
                       ("你好".encode("utf-8"), False, True, True, True), "标准输入往返")
    checked += _high_fd_checks()
    # 行为：跨块累计超过上限时停止读取，不写入超限块。
    guard = BoundedProcessOutput(_FakeProcess(_Recorder(b"x" * 80, chunk=30), _Recorder()), None, 50)
    guard.start()
    guard.join(2)
    checked += _expect((guard.overflow.is_set(), bytes(guard.stdout), len(guard.stdout) <= 50),
                       (True, b"x" * 30, True), "跨块溢出")
    guard = BoundedProcessOutput(_FakeProcess(_Recorder(b"x" * 80), _Recorder()), None, 50)
    guard.start()
    guard.join(2)
    checked += _expect((guard.overflow.is_set(), bytes(guard.stdout)), (True, b""), "单块溢出")
    # 行为：读取异常置 failed，其他流仍完成，done 只在线程全部结束后置位。
    guard = BoundedProcessOutput(_FakeProcess(_Recorder(error=OSError("broken")),
                                              _Recorder(b"ok")), None, 1024)
    guard.start()
    joined = guard.join(2)
    checked += _expect((guard.failed, bytes(guard.stdout), bytes(guard.stderr),
                        guard.done.is_set(), joined), (True, b"", b"ok", True, True), "读取失败")
    # 行为：标准输入写入后冲刷并关闭，断管被容忍且不标记失败。
    writer = _Writer()
    guard = BoundedProcessOutput(_FakeProcess(_Recorder(), _Recorder(), writer), "hi", 1024)
    guard.start()
    guard.join(2)
    checked += _expect((writer.data, writer.flushed, writer.closed, guard.failed),
                       (b"hi", True, True, False), "标准输入写入")
    writer = _BrokenWriter()
    guard = BoundedProcessOutput(_FakeProcess(_Recorder(), _Recorder(), writer), "hi", 1024)
    guard.start()
    guard.join(2)
    checked += _expect((guard.failed, writer.closed, guard.done.is_set()), (False, True, True),
                       "断管容忍")
    # 行为：join 有界等待，未停止时 alive 为真，释放后正常收尾。
    blocking = _Blocking()
    guard = BoundedProcessOutput(_FakeProcess(blocking, _Recorder()), None, 1024)
    guard.start()
    checked += _expect(guard.join(0.05), False, "有界等待")
    checked += _expect(guard.alive(), True, "超时仍存活")
    checked += _expect(guard._stop.is_set(), True, "超时置停止位")
    blocking.gate.set()
    checked += _expect(guard.join(5), True, "释放后收尾")
    checked += _expect((guard.alive(), guard.done.is_set(), blocking.closed),
                       (False, True, True), "收尾状态")
    # 行为：三个阻塞流共享同一条截止时间，不按线程线性放大等待。
    stdout, stderr, writer = _Blocking(), _Blocking(), _BlockingWriter()
    guard = BoundedProcessOutput(_FakeProcess(stdout, stderr, writer), "payload", 1024)
    guard.start()
    joined = guard.join(0.25)
    checked += _expect(joined, False, "多流共享截止时间")
    checked += _expect((guard.alive(), guard.settled()), (True, False), "共享截止时间后未确认收尾")
    stdout.gate.set()
    stderr.gate.set()
    writer.gate.set()
    checked += _expect(guard.join(2), True, "释放多流后收尾")
    checked += _expect((guard.alive(), guard.settled(), guard.done.is_set(), writer.closed),
                       (False, True, True, True), "多流释放后收尾状态")
    # 行为：真实管道被后代持有且写入背压时，abort 让全部 I/O 线程退出，
    # 但 settled 仍为假，不能把放弃读取当作完整收尾。
    if os.name == "posix":
        stdout_read, stdout_write = os.pipe()
        stderr_read, stderr_write = os.pipe()
        stdin_read, stdin_write = os.pipe()
        streams = []
        guard = None
        try:
            stdout_stream = os.fdopen(stdout_read, "rb", buffering=0)
            streams.append(stdout_stream)
            stderr_stream = os.fdopen(stderr_read, "rb", buffering=0)
            streams.append(stderr_stream)
            stdin_stream = os.fdopen(stdin_write, "wb", buffering=0)
            streams.append(stdin_stream)
            guard = BoundedProcessOutput(
                _FakeProcess(stdout_stream, stderr_stream, stdin_stream),
                "x" * (2 * 1024 * 1024),
                1024,
            )
            guard.start()
            time.sleep(0.1)
            checked += _expect(guard.join(0.1), False, "真实管道阻塞有界等待")
            checked += _expect(guard.settled(), False, "真实管道超时未确认收尾")
            guard.abort()
            checked += _expect(guard.join(2), True, "真实管道中止后线程退出")
            checked += _expect((guard.alive(), guard.settled(), guard.done.is_set(), guard.failed),
                               (False, False, True, False), "真实管道中止状态")
            leaked = [thread.name for thread in threading.enumerate()
                      if thread.name.startswith("boss-cli-") and thread.is_alive()]
            checked += _expect(leaked, [], "真实管道中止无线程泄漏")
        finally:
            if guard is not None and guard.alive():
                guard.abort()
                guard.join(2)
            for stream in streams:
                try:
                    stream.close()
                except OSError:
                    pass
            for descriptor in (stdout_write, stderr_write, stdin_read):
                try:
                    os.close(descriptor)
                except OSError:
                    pass
    # 行为：非 POSIX 回退对无 read1 的流显式调用 read(CHUNK_BYTES)，并保留聚合。
    reader = _ReadOnly(b"hello", chunk=2)
    guard = BoundedProcessOutput(_FakeProcess(reader, _Recorder()), None, 1024)
    guard.start()
    joined = guard.join(2)
    checked += _expect((bytes(guard.stdout), joined, guard.failed, reader.closed,
                        guard._abandoned, guard.settled()),
                       (b"hello", True, False, True, False, True), "无 read1 回退聚合")
    checked += _expect(reader.sizes, [BoundedProcessOutput.CHUNK_BYTES] * 4, "回退读取大小")
    # 行为：非 POSIX 回退循环响应 abort()/_stop，不继续读取并标记 abandoned。
    reader = _ReadOnly(b"abcdef")
    guard = BoundedProcessOutput(_FakeProcess(reader, _Recorder()), None, 1024)
    reader.on_read = guard.abort
    guard.start()
    joined = guard.join(2)
    checked += _expect((joined, len(reader.sizes), bytes(guard.stdout), guard.failed,
                        guard._abandoned, guard.settled(), reader.closed),
                       (True, 1, b"", False, True, False, True), "回退中止")
    # 行为：POSIX 管道长期写满时，写入线程在独立期限后放弃并关闭 stdin。
    if os.name == "posix":
        stdin_read, stdin_write = os.pipe()
        stdin_stream = None
        guard = None
        try:
            stdin_stream = os.fdopen(stdin_write, "wb", buffering=0)
            guard = BoundedProcessOutput(
                _FakeProcess(_Recorder(), _Recorder(), stdin_stream),
                "x" * (4 * 1024 * 1024),
                1024,
            )
            started = time.monotonic()
            guard.start()
            joined = guard.join(2.5)
            elapsed = time.monotonic() - started
            checked += _expect((joined, elapsed >= 0.5, elapsed < 2.4,
                                guard._abandoned, guard.settled(), guard.failed,
                                guard.done.is_set()),
                               (True, True, True, True, False, False, True),
                               "写入期限放弃")
            leaked = [thread.name for thread in threading.enumerate()
                      if thread.name.startswith("boss-cli-") and thread.is_alive()]
            checked += _expect(leaked, [], "写入期限无线程泄漏")
        finally:
            if guard is not None and guard.alive():
                guard.abort()
                guard.join(2)
            if stdin_stream is not None and not stdin_stream.closed:
                stdin_stream.close()
            os.close(stdin_read)
    # 行为：POSIX 溢出后持续排空也受独立期限约束，到期标记 abandoned 退出。
    if os.name == "posix":
        stdout_read, stdout_write = os.pipe()
        stdout_stream = None
        guard = None
        try:
            stdout_stream = os.fdopen(stdout_read, "rb", buffering=0)
            os.write(stdout_write, b"123456789")
            guard = BoundedProcessOutput(
                _FakeProcess(stdout_stream, _Recorder()), None, 4
            )
            started = time.monotonic()
            guard.start()
            joined = guard.join(2.5)
            elapsed = time.monotonic() - started
            checked += _expect((joined, elapsed >= 0.5, elapsed < 2.4,
                                guard.overflow.is_set(), guard._abandoned,
                                guard.settled(), guard.failed, bytes(guard.stdout)),
                               (True, True, True, True, True, False, False, b""),
                               "溢出排空期限")
        finally:
            if guard is not None and guard.alive():
                guard.abort()
                guard.join(2)
            if stdout_stream is not None and not stdout_stream.closed:
                stdout_stream.close()
            os.close(stdout_write)
    # 行为：close_unstarted 只关闭未启动线程对应的管道。
    stdout, stderr, writer = _Recorder(), _Recorder(), _Writer()
    guard = BoundedProcessOutput(_FakeProcess(stdout, stderr, writer), "x", 1024)
    guard.close_unstarted()
    checked += _expect((stdout.closed, stderr.closed, writer.closed), (True, True, True),
                       "未启动关闭")
    return checked


def main() -> int:
    try:
        checked = check_process_io()
    except (ValueError, SyntaxError) as error:
        print(f"进程输出捕获核对失败，{error}", file=sys.stderr)
        return 2
    print(f"进程输出捕获一致：{checked} 项溢出、失败与收尾校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
