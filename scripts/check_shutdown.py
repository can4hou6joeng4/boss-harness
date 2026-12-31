#!/usr/bin/env python3
"""核对关闭等待预算与中止线程的所有权边界。

shutdown.py 的 TrackedAbort 只发信号，不执行内联中止；收尾幂等且只跑一次；
两秒预算由 runtime / application / connections 各自兑现。任一规则被放宽都不会
触发构建失败，因此静态固定。

摘要任务让出会话之后还要写完终态事件。这段收尾由临时目录里的真实 ApplicationService
与自写替身线路驱动：闸门挡在终态事件写入之前，核对关闭等待、状态目录归属与会话占用
三者的边界。
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/shutdown.py"
RUNTIME = "harness/src/boss_harness/runtime.py"
APPLICATION = "harness/src/boss_harness/application.py"
CONNECTIONS = "harness/src/boss_harness/connections.py"
PARALLEL = "harness/src/boss_harness/agent.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage, StreamEvent, TextBlock, ToolCallBlock)
from boss_harness.ownership import StateDirectoryOwner  # noqa: E402
from boss_harness.rpc import JsonRpcServer, RpcError  # noqa: E402
from boss_harness.session import Entry  # noqa: E402
from boss_harness.shutdown import TrackedAbort, join_until  # noqa: E402
from boss_harness.snapshot_store import SnapshotBuilder  # noqa: E402
from boss_harness.tool_bundle import ToolBundle, ToolDefinition  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

ENVIRONMENT_PREFIXES = ("BOSS_HARNESS_", "BOSS_CLI_", "ANTHROPIC_")
SUBPROCESS_DROP_KEYS = frozenset({
    "CODEX_HOME", "OPENAI_API_KEY", "PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP",
})
GATE_SECONDS = 10
# 关闭预算的 2 秒是设计目标而非实测墙钟；共享 CI 节点上调度抖动可达数百毫秒，
# 上界按 Issue #5023 放宽（4.0→6.0 回收超时、3.5→4.5 端到端、2.5→3.0 关闭上限），
# 下界 1.5 保留「不提前返回」语义不动。
CHILD_EXIT_SECONDS = 6.0
CHILD_END_TO_END_SECONDS = 4.5
CLOSE_MIN_SECONDS = 1.5
CLOSE_MAX_SECONDS = 3.0
CLOSER = "probe-close"
PARALLEL_CLOSER = "parallel-probe-close"
PARALLEL_SLOT_NAMES = ("a", "b")
PARALLEL_KILL_READY = "PARALLEL_KILL_READY "

CONSTANT_FRAGMENTS = (
    # 两秒预算属于内核关闭策略，不得下沉到 provider 传输层。
    "The two-second policy belongs to this harness, not to the provider transport.",
    "class TrackedAbort:",
    "def join_until(workers: Iterable[threading.Thread | None], deadline: float) -> None:",
)
FIELD_FRAGMENTS = (
    "self.done = threading.Event()",
    "self.worker: threading.Thread | None = None",
    "self._lock = threading.Lock()",
    "self._finish_lock = threading.Lock()",
    "self._started = False",
    "self._finished = False",
)
RUN_FRAGMENTS = (
    # 显式 callback 优先于 provider 的 request_abort；缺失时静默跳过。
    "if self.callback is not None:",
    'abort = getattr(self.provider, "request_abort", None)',
    "if callable(abort):",
    "abort()",
    "except Exception:",
    "finally:\n            self._finish()",
)
FINISH_FRAGMENTS = (
    "with self._finish_lock:",
    "if self._finished:",
    "self._finished = True",
    "self.done.set()",
    "self.on_done()",
)
START_FRAGMENTS = (
    "with self._lock:",
    "if self._started:",
    "self._started = True",
    "worker = None",
    "worker = threading.Thread(target=self._run, daemon=True, name=self.name)",
    "worker.start()",
    "if worker is None or worker.ident is None:",
    "self.worker = None",
    "if failed:",
    # 启动失败只退休记账，绝不回退为无界的同步 abort 钩子。
    "# Never replace failed dispatch with an unbounded inline abort hook.",
    "# on_done only retires bookkeeping and can safely run here.\n            self._finish()",
)
JOIN_FRAGMENTS = (
    "seen: set[int] = set()",
    "if (worker is None or worker is threading.current_thread() or worker.ident is None",
    "or id(worker) in seen):",
    "seen.add(id(worker))",
    "worker.join(max(0, deadline - time.monotonic()))",
)
PARALLEL_FRAGMENTS = (
    "from queue import SimpleQueue",
    "class _ParallelExecutor:",
    "self._work: SimpleQueue[Any] = SimpleQueue()",
    "if len(self._threads) < self._max_workers:",
    "daemon=True,",
    "for _ in threads:\n            self._work.put(None)",
    "with _ParallelExecutor(max_workers=limit) as executor:",
)
RUNTIME_FRAGMENTS = (
    "from boss_harness.shutdown import TrackedAbort, join_until",
    'name="turn-abort"',
    'callback=job["runner"].interrupt if interrupt else None',
    "deadline = time.monotonic() + 2 if deadline is None else deadline\n",
    "join_until(workers, deadline)",
)
APPLICATION_FRAGMENTS = (
    "from boss_harness.shutdown import TrackedAbort, join_until",
    'name="compaction-abort"',
    "deadline = time.monotonic() + 2\n",
    "self._shutdown_deadline = (deadline if self._shutdown_deadline is None",
    "else min(self._shutdown_deadline, deadline))",
    "self._shutdown_preparing += 1",
    "self.runtimes.cancel_all(interrupt=False)",
    "self.snapshots.on_idle = self._close_application_resources_if_idle",
    "or not self.snapshots.closed or self.snapshots.has_active_builds()",
    # 先派发所有取消，再触碰可能阻塞的中止钩子；期间准入保持冻结。
    "self.connections.prepare_close()\n            self.connections.request_stop_aborts()\n"
    "            self._request_compaction_aborts()\n            self.runtimes.request_stop_aborts()",
    "self._shutdown_preparing -= 1",
    # 等待顺序固定：连接、摘要、业务回合、审批线程、follow-up。
    "self.connections.wait_for_stop(deadline)\n        self._wait_compaction_jobs(deadline)\n"
    "        self.runtimes.wait_for_stop(deadline)\n"
    "        join_until([self._approval_expiry_thread], deadline)",
    "join_until(follow_up_workers, deadline)",
    'self.events.emit_until("kernel/shutdown", {"state": "stopping"}, deadline=deadline)',
    "self.lifecycle_hooks.close(deadline)",
    "self.snapshots.close(deadline=deadline)",
)
TAIL_FRAGMENTS = (
    # 登记在运行时锁内完成：等待方每轮的快照不会与之交错。
    'tail = {"owner": threading.get_ident(), "done": threading.Event()}\n'
    "        with self.runtimes.lock:\n            self._compaction_tails[id(tail)] = tail",
    # 摘除与置位同锁：等待方醒来时登记已经消失，随后的空闲判断不会被旧登记挡住。
    'with self.runtimes.lock:\n            self._compaction_tails.pop(id(tail), None)\n'
    '            tail["done"].set()',
    # 每轮重取快照：中止线程可能在工作线程让出任务之后才登记自己的收尾。
    "while time.monotonic() < deadline:\n            with self.runtimes.lock:\n"
    '                pending = [tail["done"] for tail in self._compaction_tails.values()',
    # 关闭若运行在收尾所在的线程上，不能等待自己。
    'if tail["owner"] != current]',
)
# 收尾登记先于任务让出会话：让出会回收 worker 与 abort 引用，其间不能有无人持有的空档；
# 释放放在 finally，收尾中途抛错也不能让状态目录一直被占用。
TAIL_ORDER = (
    "tail = self._retain_compaction_tail()",
    "released = self._retire_compaction_locked(job)",
    "finally:\n            self._release_compaction_tail(tail)",
)
TAIL_METHODS = ("_finish_compaction", "_compaction_abort_done")
CONNECTIONS_FRAGMENTS = (
    "from boss_harness.shutdown import join_until",
    "deadline = time.monotonic() + 2 if deadline is None else deadline\n",
    "# Never join while holding the lock needed by worker finalization.",
    "self.prepare_close()\n        self.request_stop_aborts()\n        self.wait_for_stop(deadline)",
    "join_until(workers, deadline)",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "关闭内核时，应用先冻结准入，并为业务回合、摘要任务和连接检查统一置位取消，再异步分发各自的中止。所有 worker 与 abort 共享同一个最多两秒的等待期限"),
    (TECHNICAL_REFERENCE, "`turn/interrupt` 和 `context/compact/abort` 返回的是取消请求确认，不表示 worker 或供应商连接已经退出。"),
    (TECHNICAL_REFERENCE, "摘要任务让出会话之后，终态事件、队列通知与后续唤醒仍由原线程写完：这段收尾不占用会话"),
    (TECHNICAL_REFERENCE, "冻结快照构建计入同一等待期限；关闭存储会失效并等待在途构建真正退出后再清理文件"),
    (TECHNICAL_REFERENCE, "并行工具批次只使用批内最多 `parallel_max_workers`（1–8）个 daemon worker 执行 handler，不交给解释器退出时全局 join 的 `ThreadPoolExecutor`"),
    (USER_GUIDE, "「停止并退出」会中断运行中的回合"),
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


def _method(source: str, name: str) -> str:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationService":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    return ast.get_source_segment(source, child) or ""
    raise ValueError(f"{APPLICATION} 缺少 ApplicationService.{name}")


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"关闭等待预算行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _await(event: threading.Event, label: str) -> None:
    if not event.wait(GATE_SECONDS):
        raise ValueError(f"关闭等待预算行为变化 {label}：{GATE_SECONDS} 秒内没有到达预期位置")


def _child_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith(ENVIRONMENT_PREFIXES) and key not in SUBPROCESS_DROP_KEYS
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


class _Provider:
    def __init__(self) -> None:
        self.calls = 0

    def request_abort(self) -> None:
        self.calls += 1


class _CountingThread(threading.Thread):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.joins = 0

    def join(self, timeout=None):
        self.joins += 1
        return super().join(timeout)


def _raise_abort() -> None:
    raise RuntimeError("中止失败")


def _behavior_checks() -> int:
    checked = 0
    provider = _Provider()
    events: list[str] = []
    guard = TrackedAbort(provider, lambda: events.append("done"), name="turn-abort",
                         callback=lambda: events.append("callback"))
    checked += _expect_value(guard.start(), None, "启动返回")
    checked += _expect_value(guard.done.wait(2), True, "显式回调完成")
    checked += _expect_value(events, ["callback", "done"], "回调优先与收尾")
    checked += _expect_value(provider.calls, 0, "provider 不参与")
    checked += _expect_value((guard.worker.daemon, guard.worker.name), (True, "turn-abort"),
                             "工作线程属性")
    guard.start()
    checked += _expect_value(events, ["callback", "done"], "重复启动不重跑")

    provider = _Provider()
    guard = TrackedAbort(provider, lambda: None, name="provider-abort")
    guard.start()
    checked += _expect_value(guard.done.wait(2), True, "provider 兜底完成")
    checked += _expect_value(provider.calls, 1, "provider 兜底调用")

    guard = TrackedAbort(object(), lambda: None, name="no-hook")
    guard.start()
    checked += _expect_value(guard.done.wait(2), True, "缺少钩子正常收尾")

    finished: list[int] = []
    guard = TrackedAbort(_Provider(), lambda: finished.append(1), name="raising",
                         callback=_raise_abort)
    guard.start()
    checked += _expect_value(guard.done.wait(2), True, "回调异常仍置位")
    checked += _expect_value(finished, [1], "回调异常仍收尾")

    guard = TrackedAbort(_Provider(), _raise_abort, name="bad-done", callback=lambda: None)
    guard.start()
    checked += _expect_value(guard.done.wait(2), True, "收尾异常仍置位")
    checked += _expect_value(guard._finished, True, "收尾异常仍记账")

    calls: list[int] = []
    guard = TrackedAbort(_Provider(), lambda: calls.append(1), name="idempotent")
    guard._finish()
    guard._finish()
    checked += _expect_value(calls, [1], "收尾只执行一次")
    checked += _expect_value(guard.done.is_set(), True, "直接收尾置位")

    calls = []
    guard = TrackedAbort(_Provider(), lambda: None, name="concurrent",
                         callback=lambda: calls.append(1))
    starters = [threading.Thread(target=guard.start) for _ in range(8)]
    for starter in starters:
        starter.start()
    for starter in starters:
        starter.join()
    checked += _expect_value(guard.done.wait(2), True, "并发启动完成")
    checked += _expect_value(calls, [1], "并发启动只派发一次")

    current = threading.current_thread()
    unstarted = _CountingThread(target=lambda: None, name="unstarted", daemon=True)
    finished_thread = _CountingThread(target=lambda: None, name="finished", daemon=True)
    finished_thread.start()
    finished_thread.join()
    finished_thread.joins = 0
    started = time.monotonic()
    checked += _expect_value(join_until(
        [None, current, unstarted, finished_thread, finished_thread], started + 0.2), None,
        "等待返回")
    checked += _expect_value(time.monotonic() - started < 1.0, True, "跳过不等待")
    checked += _expect_value(unstarted.joins, 0, "未启动不 join")
    checked += _expect_value(finished_thread.joins, 1, "重复线程只 join 一次")

    release = threading.Event()
    blocked = _CountingThread(target=release.wait, name="blocked", daemon=True)
    blocked.start()
    started = time.monotonic()
    join_until([blocked], started + 0.05)
    elapsed = time.monotonic() - started
    alive_at_deadline = blocked.is_alive()
    # 先释放测试线程再断言：失败路径也不能留下非守护线程拖住进程退出。
    release.set()
    blocked.join(2)
    checked += _expect_value(elapsed >= 0.01, True, "等待到截止时间")
    checked += _expect_value(elapsed < 0.5, True, "截止时间上限")
    checked += _expect_value(alive_at_deadline, True, "截止后不等待存活线程")
    checked += _expect_value(blocked.is_alive(), False, "释放后退出")
    return checked


@contextmanager
def _clean_environment(directory: str):
    # 线路发现与工具桥会读环境变量：摘要场景只用传入的替身线路，也不解析真实 CLI。
    with patch.dict(os.environ, {}, clear=False):
        for name in [key for key in os.environ if key.startswith(ENVIRONMENT_PREFIXES)]:
            os.environ.pop(name, None)
        os.environ["BOSS_CLI_BIN"] = str(Path(directory) / "no-such-cli")
        yield


class _SummaryProvider:
    """摘要线路替身：不联网；可在流内与中止钩子处停住，用来固定线程时序。"""

    id = "probe"

    def __init__(self, *, hold: bool = False) -> None:
        self.streaming, self.aborting = threading.Event(), threading.Event()
        self.stream_gate, self.abort_gate = threading.Event(), threading.Event()
        if not hold:
            self.stream_gate.set()
            self.abort_gate.set()

    def stream(self, request):
        self.streaming.set()
        self.stream_gate.wait(GATE_SECONDS)
        yield StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text="用户问候，尚未提出招聘需求。"),)))

    def request_abort(self) -> None:
        self.aborting.set()
        self.abort_gate.wait(GATE_SECONDS)


class _Kernel:
    """临时状态目录里的真实 ApplicationService；闸门挡在摘要终态事件写入之前。"""

    def __init__(self, directory: str, terminal: str, provider: _SummaryProvider) -> None:
        root = Path(directory)
        self.state = root / "state"
        (root / "workspace").mkdir()
        self.terminal, self.provider = terminal, provider
        self.entered, self.release = threading.Event(), threading.Event()
        self.job_id = ""
        server = JsonRpcServer()
        server._out = io.StringIO()
        self.service = ApplicationService(server, self.state, ModelConfig(provider="openai", model="m1"),
                                          None, provider_factory=lambda config: provider,
                                          workspace=root / "workspace")
        emit = self.service.events.emit

        def gated(method, params=None, **kwargs):
            if method == terminal and not self.release.is_set():
                self.entered.set()
                self.release.wait(GATE_SECONDS)
            return emit(method, params, **kwargs)

        self.service.events.emit = gated

    def start(self) -> None:
        service = self.service
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        self.thread_id = service.on_thread_start({})["thread"]["id"]
        service.sessions.record_turn(self.thread_id, "turn-1", "completed")
        service.sessions.append(self.thread_id, Entry(type="item", payload={
            "kind": "userMessage", "text": "你好", "turnId": "turn-1"}))
        self.job_id = service.on_context_compact_start(
            {"threadId": self.thread_id, "throughTurnId": "turn-1"})["jobId"]

    def status(self) -> str:
        return self.service.on_context_compact_read({"jobId": self.job_id})["status"]

    def archived(self) -> object:
        try:
            return self.service.on_thread_archive({"threadId": self.thread_id})["thread"]["archived"]
        except RpcError as error:
            return f"{error.code} {error}"

    def owner_free(self) -> bool:
        try:
            owner = StateDirectoryOwner(self.state)
        except OSError:
            return False
        owner.close()
        return True

    def logged(self) -> bool:
        try:
            lines = (self.state / "events.jsonl").read_bytes().splitlines()
        except OSError:
            return False
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if (record.get("method") == self.terminal
                    and (record.get("params") or {}).get("jobId") == self.job_id):
                return True
        return False

    def close(self) -> tuple[threading.Thread, dict]:
        """在另一条线程上关闭内核，并在 close() 返回的那一刻记录落盘与归属状态。"""
        outcome: dict = {}

        def run() -> None:
            started = time.monotonic()
            self.service.close()
            outcome.update(seconds=time.monotonic() - started, logged=self.logged(),
                           free=self.owner_free())

        closer = threading.Thread(target=run, name=CLOSER, daemon=True)
        closer.start()
        return closer, outcome

    def await_free(self) -> bool:
        deadline = time.monotonic() + GATE_SECONDS
        while time.monotonic() < deadline:
            if self.owner_free():
                return True
            time.sleep(0.01)
        return False

    def shutdown(self) -> None:
        # 失败路径也要放开全部闸门并等线程退出：临时目录不能在仍有写入者时被清理。
        for gate in (self.release, self.provider.stream_gate, self.provider.abort_gate):
            gate.set()
        try:
            self.service.close()
        finally:
            for thread in threading.enumerate():
                if thread.name.startswith(("compact-", "compaction-abort", CLOSER)):
                    thread.join(GATE_SECONDS)


def _close_window(outcome: dict) -> str:
    seconds = outcome.get("seconds")
    if seconds is None:
        return "期限后仍未返回"
    if seconds < CLOSE_MIN_SECONDS:
        return f"提前返回（{seconds:.2f} 秒）"
    if seconds > CLOSE_MAX_SECONDS:
        return f"超过期限上限（{seconds:.2f} 秒）"
    return "按期限返回"


def _state_owner_free(state: Path) -> bool:
    try:
        owner = StateDirectoryOwner(state)
    except OSError:
        return False
    owner.close()
    return True


@contextmanager
def _snapshot_kernel(directory: str, entered: threading.Event, release: threading.Event):
    root = Path(directory)
    (root / "workspace").mkdir()
    state = root / "state"
    server = JsonRpcServer()
    server._out = io.StringIO()
    service = ApplicationService(server, state, ModelConfig(provider="none", model="none"), None,
                                 workspace=root / "workspace")
    original_build = SnapshotBuilder.build

    def gated_build(self, source, size, live, cancelled, keep_ids=None):
        entered.set()
        if not release.wait(GATE_SECONDS):
            raise ValueError("快照构建闸门超时")
        return original_build(self, source, size, live, cancelled, keep_ids)

    try:
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        thread_id = service.on_thread_start({})["thread"]["id"]
        service.sessions.append(thread_id, Entry(type="item", payload={
            "kind": "userMessage", "text": "你好"}))
        with patch.object(SnapshotBuilder, "build", gated_build):
            yield service, state, thread_id
    finally:
        release.set()
        service.close()


def _snapshot_wait_checks() -> int:
    """关闭在期限内等到在途快照构建真正退出，再清理并释放状态目录。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        entered, release = threading.Event(), threading.Event()
        with _snapshot_kernel(directory, entered, release) as (service, state, thread_id):
            outcome: list[object] = []
            cleanup_entered, cleanup_release = threading.Event(), threading.Event()
            original_cleanup = service.snapshots._cleanup_closed_locked

            def gated_cleanup() -> bool:
                cleanup_entered.set()
                if not cleanup_release.wait(GATE_SECONDS):
                    raise ValueError("冻结快照清理闸门超时")
                return original_cleanup()

            service.snapshots._cleanup_closed_locked = gated_cleanup

            def read_snapshot() -> None:
                try:
                    outcome.append(service.on_thread_read({"threadId": thread_id, "snapshot": True}))
                except BaseException as error:
                    outcome.append(error)

            reader = threading.Thread(target=read_snapshot, name="snapshot-reader", daemon=True)
            reader.start()
            _await(entered, "冻结快照构建")
            close_result: dict = {}

            def close() -> None:
                started = time.monotonic()
                service.close()
                close_result.update(seconds=time.monotonic() - started,
                                    free=_state_owner_free(state))

            closer = threading.Thread(target=close, name=CLOSER, daemon=True)
            closer.start()
            deadline = time.monotonic() + GATE_SECONDS
            while time.monotonic() < deadline and not service.snapshots.closed:
                time.sleep(0.005)
            checked += _expect_value(service.snapshots.closed, True, "关闭进入快照关闭")
            closer.join(0.1)
            blocked = closer.is_alive()
            held = not _state_owner_free(state)
            release.set()
            cleanup_arrived = cleanup_entered.wait(GATE_SECONDS)
            during_cleanup = (
                (service.snapshots.has_active_builds(), _state_owner_free(state))
                if cleanup_arrived else None)
            if cleanup_arrived:
                service._close_application_resources_if_idle()
            after_idle_probe = (
                (service.snapshots.has_active_builds(), _state_owner_free(state))
                if cleanup_arrived else None)
            cleanup_release.set()
            reader.join(GATE_SECONDS)
            closer.join(GATE_SECONDS)
            checked += _expect_value(blocked, True, "关闭等待快照构建退出")
            checked += _expect_value(held, True, "构建活动期间不释放状态目录")
            checked += _expect_value(cleanup_arrived, True, "关闭进入快照清理")
            checked += _expect_value(during_cleanup, (True, False),
                                     "清理期间保留快照与状态目录所有权")
            checked += _expect_value(after_idle_probe, (True, False),
                                     "清理期间空闲回调不回收状态目录")
            checked += _expect_value(reader.is_alive(), False, "快照构建线程退出")
            checked += _expect_value(closer.is_alive(), False, "关闭线程退出")
            checked += _expect_value(
                bool(outcome) and isinstance(outcome[0], ValueError)
                and str(outcome[0]) == "会话快照已因删除或关闭而取消", True,
                "关闭取消快照构建")
            checked += _expect_value(close_result.get("free"), True, "关闭返回时释放状态目录")
            checked += _expect_value(list(service.snapshots.root.glob(".*.building")), [],
                                     "关闭无临时残留")
            checked += _expect_value(list(service.snapshots.root.glob("*.sqlite")), [],
                                     "关闭无快照残留")
    return checked


def _snapshot_deadline_checks() -> int:
    """构建超过共享期限：关闭照常返回，所有权留到构建退出后释放。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        entered, release = threading.Event(), threading.Event()
        with _snapshot_kernel(directory, entered, release) as (service, state, thread_id):
            outcome: list[object] = []

            def read_snapshot() -> None:
                try:
                    outcome.append(service.on_thread_read({"threadId": thread_id, "snapshot": True}))
                except BaseException as error:
                    outcome.append(error)

            reader = threading.Thread(target=read_snapshot, name="snapshot-reader", daemon=True)
            reader.start()
            _await(entered, "冻结快照构建")
            close_result: dict = {}

            def close() -> None:
                started = time.monotonic()
                service.close()
                close_result.update(seconds=time.monotonic() - started,
                                    free=_state_owner_free(state))

            closer = threading.Thread(target=close, name=CLOSER, daemon=True)
            closer.start()
            closer.join(GATE_SECONDS)
            checked += _expect_value(_close_window(close_result), "按期限返回", "快照超期关闭")
            checked += _expect_value(close_result.get("free"), False, "构建未退出仍占用状态目录")
            checked += _expect_value(service.snapshots.has_active_builds(), True, "超期仍跟踪构建")
            release.set()
            reader.join(GATE_SECONDS)
            checked += _expect_value(reader.is_alive(), False, "超期后构建线程退出")
            deadline = time.monotonic() + GATE_SECONDS
            freed = False
            while time.monotonic() < deadline:
                if _state_owner_free(state):
                    freed = True
                    break
                time.sleep(0.01)
            checked += _expect_value(freed, True, "构建退出后释放状态目录")
            checked += _expect_value(
                bool(outcome) and isinstance(outcome[0], ValueError)
                and str(outcome[0]) == "会话快照已因删除或关闭而取消", True,
                "超期取消以可读错误收尾")
            checked += _expect_value(list(service.snapshots.root.glob(".*.building")), [],
                                     "超期后无临时残留")
    return checked


def _tail_wait_checks() -> int:
    """收尾在期限内结束：关闭等到终态事件写完才返回，其间会话不被占用。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        kernel = _Kernel(directory, "context/compactionCompleted", _SummaryProvider())
        try:
            kernel.start()
            _await(kernel.entered, "摘要终态事件")
            checked += _expect_value(kernel.status(), "completed", "收尾期间终态已公开")
            checked += _expect_value(kernel.archived(), True, "收尾不占用会话")
            closer, outcome = kernel.close()
            closer.join(0.2)
            blocked = closer.is_alive()
            kernel.release.set()
            closer.join(GATE_SECONDS)
            checked += _expect_value((blocked, outcome.get("logged")), (True, True),
                                     "关闭等待收尾且返回前终态已落盘")
            checked += _expect_value(outcome.get("free"), True, "关闭返回时状态目录已释放")
        finally:
            kernel.shutdown()
    return checked


def _tail_deadline_checks() -> int:
    """收尾超过共享期限：关闭照常返回，状态目录留到收尾结束才释放。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        kernel = _Kernel(directory, "context/compactionCompleted", _SummaryProvider())
        try:
            kernel.start()
            _await(kernel.entered, "摘要终态事件")
            closer, outcome = kernel.close()
            closer.join(6)
            checked += _expect_value(_close_window(outcome), "按期限返回", "收尾超过期限")
            checked += _expect_value(outcome.get("free"), False, "期限后状态目录仍由收尾持有")
            kernel.release.set()
            checked += _expect_value(kernel.await_free(), True, "收尾结束后释放状态目录")
        finally:
            kernel.shutdown()
    return checked


def _tail_abort_checks() -> int:
    """中止钩子晚于工作线程结束：终态事件由中止线程写出，关闭同样等待。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        provider = _SummaryProvider(hold=True)
        kernel = _Kernel(directory, "context/compactionFailed", provider)
        try:
            kernel.start()
            _await(provider.streaming, "摘要请求")
            worker = next((thread for thread in threading.enumerate()
                           if thread.name == f"compact-{kernel.job_id[:8]}"), None)
            kernel.service.on_context_compact_abort({"jobId": kernel.job_id})
            _await(provider.aborting, "中止钩子")
            # 中止钩子仍挂起时任务无法让出：工作线程先退出，终态事件留给中止线程。
            provider.stream_gate.set()
            if worker is None:
                raise ValueError("关闭等待预算行为变化 摘要工作线程：没有找到 compact- 线程")
            worker.join(GATE_SECONDS)
            provider.abort_gate.set()
            _await(kernel.entered, "中止线程上的终态事件")
            closer, outcome = kernel.close()
            closer.join(0.2)
            blocked = closer.is_alive()
            kernel.release.set()
            closer.join(GATE_SECONDS)
            checked += _expect_value((blocked, outcome.get("logged")), (True, True),
                                     "关闭等待中止线程上的收尾")
        finally:
            kernel.shutdown()
    return checked


class _ParallelBridge:
    def __init__(self) -> None:
        self.cancel_event = None
        self.closes = 0

    def close(self) -> None:
        self.closes += 1


class _ParallelProvider:
    """第一轮返回两个并行工具调用；不会联网。"""

    id = "probe"

    def __init__(self) -> None:
        self.calls = 0

    def stream(self, request):
        self.calls += 1
        yield StreamEvent(type="start")
        if self.calls == 1:
            calls = tuple(
                ToolCallBlock(id=f"call-{slot}", name=f"probe_{slot}", arguments={"slot": slot})
                for slot in PARALLEL_SLOT_NAMES)
            for index, call in enumerate(calls):
                yield StreamEvent(type="toolcall_end", content_index=index, tool_call=call)
            yield StreamEvent(type="done", reason="tool_use",
                              message=AssistantMessage(blocks=calls, stop_reason="tool_use"))
            return
        yield StreamEvent(type="text_delta", content_index=0, delta="done")
        yield StreamEvent(type="done", reason="stop",
                          message=AssistantMessage(blocks=(TextBlock(text="done"),), stop_reason="stop"))


class _ParallelKernel:
    """临时状态目录里的真实 ApplicationService，并行 handler 全部阻塞。"""

    def __init__(self, directory: str) -> None:
        root = Path(directory)
        self.state = root / "state"
        (root / "workspace").mkdir()
        self.provider = _ParallelProvider()
        self.started = {slot: threading.Event() for slot in PARALLEL_SLOT_NAMES}
        self.release = threading.Event()
        self.bridges: list[_ParallelBridge] = []
        self.worker: threading.Thread | None = None
        self.closer: threading.Thread | None = None

        def handler(_bridge, arguments):
            self.started[arguments["slot"]].set()
            self.release.wait()
            return ToolResult(ok=True, command=f"probe_{arguments['slot']}",
                              data={"slot": arguments["slot"]})

        schema = {
            "type": "object", "properties": {"slot": {"type": "string"}},
            "required": ["slot"], "additionalProperties": False,
        }
        bundle = ToolBundle(
            id="parallel-probe",
            tools=tuple(
                ToolDefinition(name=f"probe_{slot}", description="probe", input_schema=schema,
                               handler=handler, requires_approval=False, execution_mode="parallel")
                for slot in PARALLEL_SLOT_NAMES),
            system_prompt="probe", pause_on_result=lambda result: False,
            describe_bridge=lambda bridge: {"available": False})
        server = JsonRpcServer()
        server._out = io.StringIO()

        def bridge_factory() -> _ParallelBridge:
            bridge = _ParallelBridge()
            self.bridges.append(bridge)
            return bridge

        self.service = ApplicationService(
            server, self.state, ModelConfig(provider="openai", model="m1"), None,
            provider_factory=lambda config: self.provider, workspace=root / "workspace",
            tool_bundle=bundle, bridge_factory=bridge_factory)

    def start(self) -> None:
        service = self.service
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        self.thread_id = service.on_thread_start({})["thread"]["id"]
        turn_id = service.on_turn_start({"threadId": self.thread_id, "input": "probe"})["turnId"]
        with service.runtimes.lock:
            job = service.runtimes.jobs.get(turn_id)
            self.worker = job.get("worker") if job is not None else None
        deadline = time.monotonic() + GATE_SECONDS
        for slot, event in self.started.items():
            if not event.wait(max(0.0, deadline - time.monotonic())):
                raise ValueError(f"关闭等待预算行为变化 并行工具：{slot} 的阻塞 handler 未启动")

    def owner_free(self) -> bool:
        try:
            owner = StateDirectoryOwner(self.state)
        except OSError:
            return False
        owner.close()
        return True

    def await_free(self) -> bool:
        deadline = time.monotonic() + GATE_SECONDS
        while time.monotonic() < deadline:
            if self.owner_free():
                return True
            time.sleep(0.01)
        return False

    def close(self) -> tuple[threading.Thread, dict]:
        outcome: dict = {}

        def run() -> None:
            started = time.monotonic()
            self.service.close()
            seconds = time.monotonic() - started
            workers = sorted((thread.name, thread.daemon) for thread in threading.enumerate()
                             if thread.name.startswith("tool-parallel-"))
            outcome.update(seconds=seconds, free=self.owner_free(), workers=workers)

        closer = threading.Thread(target=run, name=PARALLEL_CLOSER, daemon=True)
        self.closer = closer
        closer.start()
        return closer, outcome

    def shutdown(self) -> None:
        self.release.set()
        if self.worker is not None:
            self.worker.join(GATE_SECONDS)
        if self.closer is not None:
            self.closer.join(GATE_SECONDS)
        if self.closer is None or not self.closer.is_alive():
            try:
                self.service.close()
            except Exception:
                pass
        for thread in tuple(threading.enumerate()):
            if thread.name.startswith("tool-parallel-") and thread is not threading.current_thread():
                thread.join(GATE_SECONDS)
        if self.closer is not None:
            self.closer.join(GATE_SECONDS)


_PARALLEL_CHILD = r'''
import io
import json
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, sys.argv[1])

from boss_harness.application import ApplicationService
from boss_harness.models.provider import ModelConfig
from boss_harness.models.types import AssistantMessage, StreamEvent, ToolCallBlock
from boss_harness.ownership import StateDirectoryOwner
from boss_harness.rpc import JsonRpcServer
from boss_harness.tool_bundle import ToolBundle, ToolDefinition
from boss_harness.toolkit import ToolResult


class Bridge:
    def __init__(self):
        self.cancel_event = None

    def close(self):
        pass


class Provider:
    id = "probe"

    def stream(self, request):
        calls = tuple(
            ToolCallBlock(id=f"call-{slot}", name=f"probe_{slot}", arguments={"slot": slot})
            for slot in ("a", "b"))
        yield StreamEvent(type="start")
        for index, call in enumerate(calls):
            yield StreamEvent(type="toolcall_end", content_index=index, tool_call=call)
        yield StreamEvent(type="done", reason="tool_use",
                          message=AssistantMessage(blocks=calls, stop_reason="tool_use"))


started = {"a": threading.Event(), "b": threading.Event()}
release = threading.Event()


def handler(bridge, arguments):
    started[arguments["slot"]].set()
    release.wait()
    return ToolResult(ok=True, command="probe", data={"slot": arguments["slot"]})


schema = {
    "type": "object", "properties": {"slot": {"type": "string"}},
    "required": ["slot"], "additionalProperties": False,
}
bundle = ToolBundle(
    id="parallel-probe",
    tools=tuple(
        ToolDefinition(name=f"probe_{slot}", description="probe", input_schema=schema,
                       handler=handler, requires_approval=False, execution_mode="parallel")
        for slot in ("a", "b")),
    system_prompt="probe", pause_on_result=lambda result: False,
    describe_bridge=lambda bridge: {"available": False})

with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
    root = Path(directory)
    state = root / "state"
    (root / "workspace").mkdir()
    server = JsonRpcServer()
    server._out = io.StringIO()
    service = ApplicationService(
        server, state, ModelConfig(provider="openai", model="probe"), None,
        provider_factory=lambda config: Provider(), workspace=root / "workspace",
        tool_bundle=bundle, bridge_factory=Bridge)
    service.on_initialize({"clientInfo": {"name": "probe", "version": "1"},
                           "protocolVersion": "0.2.0"})
    service.on_initialized(None)
    thread_id = service.on_thread_start({})["thread"]["id"]
    service.on_turn_start({"threadId": thread_id, "input": "probe"})
    if not (started["a"].wait(10) and started["b"].wait(10)):
        raise SystemExit("parallel handlers did not start")
    before = time.monotonic()
    service.close()
    seconds = time.monotonic() - before
    try:
        owner = StateDirectoryOwner(state)
    except OSError:
        owner_free = False
    else:
        owner.close()
        owner_free = True
    workers = sorted([thread.name, bool(thread.daemon)] for thread in threading.enumerate()
                     if thread.name.startswith("tool-parallel-"))
    print("PARALLEL_SHUTDOWN_PROBE " + json.dumps({
        "seconds": seconds,
        "ownerFree": owner_free,
        "workers": workers,
    }), flush=True)
'''


_PARALLEL_KILLED_CHILD = r'''
import io
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, sys.argv[1])
state = Path(sys.argv[2])
workspace = Path(sys.argv[3])

from boss_harness.application import ApplicationService
from boss_harness.models.provider import ModelConfig
from boss_harness.models.types import AssistantMessage, StreamEvent, ToolCallBlock
from boss_harness.rpc import JsonRpcServer
from boss_harness.tool_bundle import ToolBundle, ToolDefinition
from boss_harness.toolkit import ToolResult


class Bridge:
    def __init__(self):
        self.cancel_event = None

    def close(self):
        pass


class Provider:
    id = "probe"

    def stream(self, request):
        calls = tuple(
            ToolCallBlock(id=f"call-{slot}", name=f"probe_{slot}", arguments={"slot": slot})
            for slot in ("a", "b"))
        yield StreamEvent(type="start")
        for index, call in enumerate(calls):
            yield StreamEvent(type="toolcall_end", content_index=index, tool_call=call)
        yield StreamEvent(type="done", reason="tool_use",
                          message=AssistantMessage(blocks=calls, stop_reason="tool_use"))


started = {"a": threading.Event(), "b": threading.Event()}
block = threading.Event()


def handler(bridge, arguments):
    started[arguments["slot"]].set()
    block.wait()
    return ToolResult(ok=True, command="probe", data={"slot": arguments["slot"]})


schema = {
    "type": "object", "properties": {"slot": {"type": "string"}},
    "required": ["slot"], "additionalProperties": False,
}
bundle = ToolBundle(
    id="parallel-kill-probe",
    tools=tuple(
        ToolDefinition(name=f"probe_{slot}", description="probe", input_schema=schema,
                       handler=handler, requires_approval=False, execution_mode="parallel")
        for slot in ("a", "b")),
    system_prompt="probe", pause_on_result=lambda result: False,
    describe_bridge=lambda bridge: {"available": False})
server = JsonRpcServer()
server._out = io.StringIO()
service = ApplicationService(
    server, state, ModelConfig(provider="openai", model="probe"), None,
    provider_factory=lambda config: Provider(), workspace=workspace,
    tool_bundle=bundle, bridge_factory=Bridge)
service.on_initialize({"clientInfo": {"name": "probe", "version": "1"},
                       "protocolVersion": "0.2.0"})
service.on_initialized(None)
thread_id = service.on_thread_start({})["thread"]["id"]
service.on_turn_start({"threadId": thread_id, "input": "probe"})
if not (started["a"].wait(10) and started["b"].wait(10)):
    raise SystemExit("parallel handlers did not start")
print("PARALLEL_KILL_READY " + json.dumps({"threadId": thread_id}), flush=True)
block.wait()
'''


def _parallel_deadline_checks() -> int:
    """并行 handler 阻塞时，close() 按期限返回，状态目录留到收尾结束再释放。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory, _clean_environment(directory):
        kernel = _ParallelKernel(directory)
        try:
            kernel.start()
            closer, outcome = kernel.close()
            closer.join(GATE_SECONDS)
            checked += _expect_value(
                _close_window(outcome), "按期限返回", "并行工具阻塞关闭期限")
            checked += _expect_value(
                kernel.worker is not None and kernel.worker.is_alive(), True,
                "关闭期限返回后在途回合 worker 仍存活")
            checked += _expect_value(outcome.get("free"), False, "并行关闭返回时状态目录仍被持有")
            workers = tuple(sorted(outcome.get("workers") or []))
            checked += _expect_value(
                workers,
                (("tool-parallel-1", True), ("tool-parallel-2", True)),
                "阻塞期间并行 worker 有界且为守护线程")
            checked += _expect_value(kernel.provider.calls, 1, "关闭期间不重复请求模型")
            checked += _expect_value(kernel.owner_free(), False, "handler 返回前状态目录保持占用")
            kernel.release.set()
            checked += _expect_value(kernel.await_free(), True, "阻塞 handler 返回后释放状态目录")
            if kernel.worker is not None:
                kernel.worker.join(GATE_SECONDS)
            checked += _expect_value(
                kernel.worker is not None and not kernel.worker.is_alive(), True,
                "阻塞 handler 返回后回合 worker 退出")
            residual = tuple(thread.name for thread in threading.enumerate()
                             if thread.name.startswith("tool-parallel-"))
            checked += _expect_value(residual, (), "关闭完成后无残留并行 worker")
            bridge_state = (len(kernel.bridges),
                            tuple((bridge.closes, bridge.cancel_event) for bridge in kernel.bridges))
            checked += _expect_value(
                bridge_state,
                (4, ((1, None), (1, None), (1, None), (1, None))),
                "回合与并行工具桥各关闭一次")
        finally:
            kernel.shutdown()
    return checked


def _parallel_child_checks() -> int:
    """子进程在并行 handler 仍阻塞时正常退出，不等待解释器 atexit 的全局 join。"""
    checked = 0
    started = time.monotonic()
    process = subprocess.Popen(
        [sys.executable, "-c", _PARALLEL_CHILD, str(ROOT / "harness/src")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_child_environment())
    try:
        stdout, stderr = process.communicate(timeout=CHILD_EXIT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise ValueError(
            "关闭等待预算行为变化 并行子进程：close() 返回后被阻塞 handler 卡住，"
            f"未在 {CHILD_EXIT_SECONDS:.1f} 秒内退出"
        ) from None
    elapsed = time.monotonic() - started
    marker = "PARALLEL_SHUTDOWN_PROBE "
    line = next((candidate for candidate in stdout.splitlines()
                 if candidate.startswith(marker)), None)
    if process.returncode != 0 or line is None:
        detail = (stderr.strip().splitlines() or ["无 stderr"])[-1]
        raise ValueError(
            f"关闭等待预算行为变化 并行子进程退出：returncode={process.returncode}，{detail[:240]}")
    try:
        payload = json.loads(line[len(marker):])
    except ValueError:
        raise ValueError("关闭等待预算行为变化 并行子进程输出：探针回执无法解析") from None
    checked += _expect_value(process.returncode, 0, "并行子进程退出码")
    checked += _expect_value(
        elapsed <= CHILD_END_TO_END_SECONDS, True,
        f"并行子进程启动到退出不超过 {CHILD_END_TO_END_SECONDS:.1f} 秒（实际 {elapsed:.2f} 秒）")
    checked += _expect_value(
        _close_window(payload), "按期限返回", "并行子进程关闭期限")
    checked += _expect_value(
        payload.get("ownerFree"), False, "并行子进程关闭返回时状态目录仍被持有")
    workers = tuple(sorted((str(name), flag is True)
                           for name, flag in (payload.get("workers") or [])))
    checked += _expect_value(
        workers,
        (("tool-parallel-1", True), ("tool-parallel-2", True)),
        "并行子进程阻塞期间 worker 有界且为守护线程")
    return checked


def _parallel_killed_checks() -> int:
    """强杀仍阻塞的并行回合后，重开状态目录应把遗留工具结算为结果未知。"""
    checked = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        state = root / "state"
        workspace = root / "workspace"
        workspace.mkdir()
        process = subprocess.Popen(
            [sys.executable, "-c", _PARALLEL_KILLED_CHILD,
             str(ROOT / "harness/src"), str(state), str(workspace)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_child_environment())
        ready: dict[str, str] = {}

        def read_ready() -> None:
            if process.stdout is not None:
                ready["line"] = process.stdout.readline()

        reader = threading.Thread(target=read_ready, name="parallel-kill-ready", daemon=True)
        reader.start()
        reader.join(GATE_SECONDS)
        line = ready.get("line", "")
        if not line.startswith(PARALLEL_KILL_READY):
            process.kill()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                pass
            reader.join(5)
            stderr = process.stderr.read() if process.stderr is not None else ""
            detail = (stderr.strip().splitlines() or ["无 stderr"])[-1]
            raise ValueError(
                "关闭等待预算行为变化 强杀恢复探针：并行 handler 未在期限内启动，"
                f"{detail[:240]}")
        try:
            thread_id = json.loads(line[len(PARALLEL_KILL_READY):])["threadId"]
        except (KeyError, TypeError, ValueError):
            process.kill()
            process.communicate()
            raise ValueError("关闭等待预算行为变化 强杀恢复探针：就绪回执无法解析") from None
        process.kill()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise ValueError("关闭等待预算行为变化 强杀恢复探针：子进程未在强杀后退出") from None
        checked += _expect_value(
            process.returncode is not None and process.returncode != 0, True,
            "强杀后子进程已退出")

        server = JsonRpcServer()
        server._out = io.StringIO()
        deadline = time.monotonic() + GATE_SECONDS
        while True:
            try:
                reopened = ApplicationService(
                    server, state, ModelConfig(provider="none", model="none"), None,
                    workspace=workspace,
                    tool_bundle=ToolBundle(
                        id="parallel-kill-reopen", tools=(), system_prompt="probe",
                        pause_on_result=lambda result: False,
                        describe_bridge=lambda bridge: {"available": False}),
                    bridge_factory=_ParallelBridge)
                break
            except OSError as error:
                if time.monotonic() >= deadline:
                    raise ValueError(
                        f"关闭等待预算行为变化 强杀恢复探针：状态目录无法重新打开，{error}"
                    ) from None
                time.sleep(0.05)
        try:
            items = tuple(
                (item.get("toolName"), item.get("status"), item.get("executionState"),
                 item.get("errorCode"))
                for item in reopened.sessions.read_items(thread_id)
                if item.get("kind") == "toolCall")
            checked += _expect_value(
                items,
                (("probe_a", "failed", "outcome_unknown", "SESSION_INTERRUPTED"),
                 ("probe_b", "failed", "outcome_unknown", "SESSION_INTERRUPTED")),
                "强杀后遗留工具结算为 outcome_unknown")
            turns = tuple(
                (turn.get("status"), turn.get("recoveryReason"))
                for turn in reopened.sessions.list_turns(thread_id)["turns"])
            checked += _expect_value(
                turns, (("interrupted", "processExit"),), "强杀后回合按进程退出恢复")
        finally:
            reopened.close()
    return checked


def check_shutdown() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(FIELD_FRAGMENTS, module, MODULE)
    checked += _expect(RUN_FRAGMENTS, module, MODULE)
    checked += _expect(FINISH_FRAGMENTS, module, MODULE)
    checked += _expect(START_FRAGMENTS, module, MODULE)
    checked += _expect(JOIN_FRAGMENTS, module, MODULE)
    # 收尾必须先占锁判重，再置位 done，最后才执行 on_done。
    checked += _ordered(
        (
            "with self._finish_lock:",
            "if self._finished:",
            "self._finished = True",
            "self.done.set()",
            "self.on_done()",
        ),
        module,
        MODULE,
    )
    # 启动只许一次：标记、建线程、启动、失败清理的顺序不可回退。
    checked += _ordered(
        (
            "if self._started:",
            "self._started = True",
            "worker = None",
            "worker.start()",
            "if worker is None or worker.ident is None:",
            "self.worker = None",
            "# on_done only retires bookkeeping and can safely run here.\n            self._finish()",
        ),
        module,
        MODULE,
    )
    if "locals()" in module:
        raise ValueError(f"{MODULE} 不得用 locals() 判断启动状态")
    # 中止线程先跑 callback，再回退 request_abort，最后必须走 finally 收尾。
    checked += _ordered(
        (
            "if self.callback is not None:",
            'abort = getattr(self.provider, "request_abort", None)',
            "finally:\n            self._finish()",
        ),
        module,
        MODULE,
    )
    runtime = _read(RUNTIME)
    checked += _expect(RUNTIME_FRAGMENTS, runtime, RUNTIME)
    application = _read(APPLICATION)
    checked += _expect(APPLICATION_FRAGMENTS, application, APPLICATION)
    # 关闭顺序：冻结准入 → 取消派发 → 各域等待 → 关闭钩子与快照。
    checked += _ordered(
        (
            "self._shutdown_preparing += 1",
            "self.runtimes.cancel_all(interrupt=False)",
            "self.connections.prepare_close()",
            "self.connections.request_stop_aborts()",
            "self._shutdown_preparing -= 1",
            "self.connections.wait_for_stop(deadline)",
            "self.runtimes.wait_for_stop(deadline)",
            "self.lifecycle_hooks.close(deadline)\n        self.snapshots.close(deadline=deadline)",
        ),
        application,
        APPLICATION,
    )
    checked += _expect(TAIL_FRAGMENTS, application, APPLICATION)
    for name in TAIL_METHODS:
        checked += _ordered(TAIL_ORDER, _method(application, name), f"{APPLICATION} 的 {name}")
    connections = _read(CONNECTIONS)
    checked += _expect(CONNECTIONS_FRAGMENTS, connections, CONNECTIONS)
    parallel = _read(PARALLEL)
    checked += _expect(PARALLEL_FRAGMENTS, parallel, PARALLEL)
    # 启动失败不得同步执行中止钩子，join 不得无期限。
    if "self._run()" in module:
        raise ValueError(f"{MODULE} 禁止在启动失败时内联执行中止")
    if "worker.join()" in module:
        raise ValueError(f"{MODULE} 的 join 必须受共享期限约束")
    if "daemon=False" in module:
        raise ValueError(f"{MODULE} 的中止线程必须为守护线程")
    if "ThreadPoolExecutor" in parallel or "concurrent.futures" in parallel:
        raise ValueError(
            f"{PARALLEL} 的并行工具 worker 不得交给解释器退出时全局 join 的 ThreadPoolExecutor")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    return checked + 1


def main() -> int:
    try:
        checked = check_shutdown()
        scenarios = sum((_behavior_checks(), _tail_wait_checks(), _tail_deadline_checks(),
                         _tail_abort_checks(), _snapshot_wait_checks(), _snapshot_deadline_checks(),
                         _parallel_deadline_checks(), _parallel_child_checks(),
                         _parallel_killed_checks()))
    except (ValueError, OSError) as error:
        print(f"关闭等待预算核对失败，{error}", file=sys.stderr)
        return 2
    print(f"关闭等待预算一致：{checked} 项中止与等待防护、{scenarios} 个行为场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
