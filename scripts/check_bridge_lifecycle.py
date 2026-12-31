#!/usr/bin/env python3
"""核对宿主工具桥的幂等清理边界。

bridge_lifecycle.py 决定桥接实例何时执行 close / dispose：清理在独立守护线程
执行并受共享关闭 deadline 约束；同一对象仅在 closer 正常返回后登记已关闭，
并发/重复调用在有界 deadline 内等待完成事件，失败不登记并允许后续重试；死引用
在扫描时剔除，清理异常只记录类型名。任一规则被放宽都会导致重复关闭、调用线程
被阻塞或泄漏异常文本，因此静态固定。
"""

from __future__ import annotations

import gc
import logging
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/bridge_lifecycle.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.bridge_lifecycle import BridgeLifecycle  # noqa: E402

FIELD_FRAGMENTS = (
    "CLOSE_TIMEOUT_SECONDS = 2.0",
    "self._lock = threading.RLock()",
    "self._closed: list[weakref.ReferenceType] = []",
    "self._active: list[_CloseAttempt] = []",
)
CLOSE_FRAGMENTS = (
    "if bridge is None:\n            return True",
    "deadline = time.monotonic() + CLOSE_TIMEOUT_SECONDS",
    "attempt, owner = self._claim(bridge)",
    "if attempt is None:\n                return True",
    "if owner and not self._launch(attempt, bridge):\n                return False",
    "if not attempt.done.is_set():",
    "remaining = deadline - time.monotonic()",
    "remaining <= 0 or not attempt.done.wait(remaining)",
    # 超时只记录固定文本，不泄漏桥对象或异常内容。
    '_LOG.warning("tool bridge cleanup timed out")',
    "if attempt.ok:\n                return True",
    # 持有关闭责任的一侧失败后直接返回，非 owner 在剩余预算内重新尝试。
    "if owner:\n                return False",
    "with self._lock:",
    "for reference in self._closed:",
    "current = reference()",
    # 已回收的桥不再保留引用，避免清理表无限增长。
    "if current is None:\n                    continue",
    "retained.append(reference)",
    "already_closed = already_closed or current is bridge",
    "self._closed = retained",
    "if already_closed:\n                return None, False",
    "for attempt in self._active:",
    "if current is None:\n                    continue",
    "if current is bridge and pending is None:\n                    pending = attempt",
    "self._active = active_retained",
    "if pending is not None:\n                return pending, False",
    "reference = weakref.ref(bridge)",
    "except TypeError:",
    "reference = None",
    "attempt = _CloseAttempt(reference)",
    "if reference is not None:\n                self._active.append(attempt)",
    # closer 在独立守护线程执行，调用线程只做有界等待。
    'closer = getattr(bridge, "close", None)',
    "if not callable(closer):",
    'closer = getattr(bridge, "dispose", None)',
    "if callable(closer):\n                    closer()",
    "except Exception as exc:",
    # 只记录异常类型名：异常消息可能包含路径或凭据。
    '_LOG.warning("tool bridge cleanup failed (%s)", type(exc).__name__)',
    "self._finish_attempt(attempt, ok)",
    "worker = threading.Thread(target=cleanup, daemon=True, name=\"bridge-cleanup\")",
    "worker.start()",
    "self._finish_attempt(attempt, False)",
    # 只有正常返回的 closer 才写入已关闭表，失败仍留待重试。
    "self._active = [item for item in self._active if item is not attempt]",
    "if ok and attempt.reference is not None:\n                self._closed.append(attempt.reference)",
    "attempt.ok = ok",
    "attempt.done.set()",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "Bridge 的 `close()` 在独立守护线程中调用，受共享关闭 deadline（默认 2 秒，与 `application.close()` 一致）约束；阻塞的 closer 不会拖住调用线程或 idle 收尾链"),
    (TECHNICAL_REFERENCE, "重复关闭在有界 deadline 内等待首次关闭完成事件；只有 closer 正常返回才登记为已关闭，失败不登记、后续调用可在剩余预算内重试。清理异常只记录类型名，不会改写任务结果。"),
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


class _Bridge:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class _Disposable:
    def __init__(self) -> None:
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1


class _Both:
    def __init__(self) -> None:
        self.closed = 0
        self.disposed = 0

    def close(self) -> None:
        self.closed += 1

    def dispose(self) -> None:
        self.disposed += 1


class _Bare:
    pass


class _Raising:
    def __init__(self) -> None:
        self.calls = 0

    def close(self) -> None:
        self.calls += 1
        raise RuntimeError("SECRET-PATH-/tmp/private")


class _NoWeak:
    __slots__ = ("closed",)

    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class _Flaky:
    def __init__(self) -> None:
        self.calls = 0

    def close(self) -> None:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("SECRET-PATH-/tmp/private")


class _BlockingClose:
    def __init__(self) -> None:
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def close(self) -> None:
        self.calls += 1
        self.started.set()
        self.release.wait(5)


class _Handler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"工具桥清理行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _behavior_checks() -> int:
    checked = 0
    lifecycle = BridgeLifecycle()
    lifecycle.close(None)
    checked += _expect_value(lifecycle._closed, [], "空桥直接返回")

    bridge = _Bridge()
    lifecycle.close(bridge)
    lifecycle.close(bridge)
    checked += _expect_value(bridge.closed, 1, "同一对象只清理一次")
    checked += _expect_value(len(lifecycle._closed), 1, "清理表登记")

    disposable = _Disposable()
    lifecycle.close(disposable)
    lifecycle.close(disposable)
    checked += _expect_value(disposable.disposed, 1, "dispose 兜底一次")

    both = _Both()
    lifecycle.close(both)
    checked += _expect_value((both.closed, both.disposed), (1, 0), "close 优先于 dispose")

    bare = _Bare()
    lifecycle.close(bare)
    checked += _expect_value(len(lifecycle._closed), 4, "无钩子仍登记")

    logger = logging.getLogger("boss_harness.bridge_lifecycle")
    handler = _Handler()
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.propagate = False
    try:
        raising = _Raising()
        checked += _expect_value(lifecycle.close(raising), False, "异常关闭返回失败")
        checked += _expect_value(raising.calls, 1, "异常关闭仅尝试一次")
        checked += _expect_value(lifecycle.close(raising), False, "异常后重复关闭仍失败")
        checked += _expect_value(raising.calls, 2, "异常后重复关闭重新尝试")
        checked += _expect_value(len(handler.records), 2, "异常各记录一次")
        record = handler.records[0]
        checked += _expect_value(record.levelno, logging.WARNING, "异常记录级别")
        message = record.getMessage()
        checked += _expect_value(message, "tool bridge cleanup failed (RuntimeError)",
                                 "异常记录类型名")
        checked += _expect_value("SECRET-PATH-/tmp/private" in message, False, "异常不落原文")
        checked += _expect_value("SECRET-PATH" in str(record.args), False, "记录参数不含原文")
        flaky = _Flaky()
        checked += _expect_value(lifecycle.close(flaky), False, "首次异常返回失败")
        checked += _expect_value(flaky.calls, 1, "首次异常尝试一次")
        checked += _expect_value(lifecycle.close(flaky), True, "失败后可重试成功")
        checked += _expect_value(flaky.calls, 2, "重试成功调用两次")
        checked += _expect_value(lifecycle.close(flaky), True, "成功后幂等")
        checked += _expect_value(flaky.calls, 2, "成功后不再调用钩子")
        checked += _expect_value(
            len(lifecycle._closed), 5, "成功才登记已关闭"
        )
        checked += _expect_value(len(handler.records), 3, "重试失败记录一次")
    finally:
        logger.propagate = previous_propagate
        logger.removeHandler(handler)

    # 阻塞 closer：调用线程在共享 deadline 内返回，重复 close 有界等待且不重复调用；
    # 释放后再次 close 等待同一完成事件并登记成功。
    timeout_logger = logging.getLogger("boss_harness.bridge_lifecycle")
    timeout_handler = _Handler()
    timeout_previous = timeout_logger.propagate
    timeout_logger.addHandler(timeout_handler)
    timeout_logger.propagate = False
    try:
        blocking = _BlockingClose()
        before = len(lifecycle._closed)
        started_at = time.monotonic()
        checked += _expect_value(
            lifecycle.close(blocking, deadline=time.monotonic() + 0.1), False,
            "阻塞 closer 超时返回失败",
        )
        elapsed = time.monotonic() - started_at
        checked += _expect_value(elapsed < 0.6, True, "阻塞 closer 不拖住调用线程")
        checked += _expect_value(blocking.started.wait(0.5), True, "阻塞 closer 已启动")
        checked += _expect_value(blocking.calls, 1, "阻塞 closer 只启动一次")
        checked += _expect_value(len(lifecycle._closed), before, "超时不登记关闭")
        started_at = time.monotonic()
        checked += _expect_value(
            lifecycle.close(blocking, deadline=time.monotonic() + 0.1), False,
            "重复关闭有界等待首次完成",
        )
        elapsed = time.monotonic() - started_at
        checked += _expect_value(elapsed < 0.6, True, "重复关闭不永久阻塞")
        checked += _expect_value(blocking.calls, 1, "重复关闭不重复启动 closer")
        timeout_messages = [entry.getMessage() for entry in timeout_handler.records]
        checked += _expect_value(
            timeout_messages.count("tool bridge cleanup timed out"), 2,
            "超时记录稳定文本",
        )
        blocking.release.set()
        checked += _expect_value(
            lifecycle.close(blocking, deadline=time.monotonic() + 1.0), True,
            "释放后重复关闭等待成功",
        )
        checked += _expect_value(blocking.calls, 1, "释放后仍只调用一次")
        checked += _expect_value(
            len(lifecycle._closed), before + 1, "成功完成后登记关闭",
        )
    finally:
        timeout_logger.propagate = timeout_previous
        timeout_logger.removeHandler(timeout_handler)

    done = threading.Event()
    other = _Bridge()

    class _Probe:
        def close(self) -> None:
            worker = threading.Thread(
                target=lambda: (lifecycle.close(other), done.set()), daemon=True,
                name="bridge-cleanup")
            worker.start()
            done.wait(2)

    lifecycle.close(_Probe())
    checked += _expect_value(done.is_set(), True, "钩子在锁外执行")
    checked += _expect_value(other.closed, 1, "并发清理完成")

    narrow = BridgeLifecycle()
    no_weak = _NoWeak()
    narrow.close(no_weak)
    narrow.close(no_weak)
    checked += _expect_value(no_weak.closed, 2, "不可弱引用不登记")
    checked += _expect_value(narrow._closed, [], "不可弱引用清理表为空")

    pruned = BridgeLifecycle()
    temporary = [_Bridge() for _ in range(50)]
    for item in temporary:
        pruned.close(item)
    del item
    temporary.clear()
    gc.collect()
    survivor = _Bridge()
    pruned.close(survivor)
    checked += _expect_value(len(pruned._closed), 1, "死引用剔除")
    return checked


def check_bridge_lifecycle() -> int:
    module = _read(MODULE)
    checked = _expect(FIELD_FRAGMENTS, module, MODULE)
    checked += _expect(CLOSE_FRAGMENTS, module, MODULE)
    # 判重在锁内；实际 closer 在独立守护线程执行，成功后才登记关闭。
    checked += _ordered(
        (
            "with self._lock:",
            "already_closed = already_closed or current is bridge",
            "if already_closed:\n                return None, False",
            "attempt = _CloseAttempt(reference)",
            "worker = threading.Thread(target=cleanup, daemon=True, name=\"bridge-cleanup\")",
            "worker.start()",
            "self._active = [item for item in self._active if item is not attempt]",
            "if ok and attempt.reference is not None:",
            "self._closed.append(attempt.reference)",
            "attempt.ok = ok",
            "attempt.done.set()",
        ),
        module,
        MODULE,
    )
    # 显式 close 优先，缺失时才回退 dispose。
    checked += _ordered(
        (
            'closer = getattr(bridge, "close", None)',
            "if not callable(closer):",
            'closer = getattr(bridge, "dispose", None)',
        ),
        module,
        MODULE,
    )
    # 调用侧必须在有界 deadline 内等待完成事件，不能省略等待直接返回。
    checked += _ordered(
        (
            "deadline = time.monotonic() + CLOSE_TIMEOUT_SECONDS",
            "attempt, owner = self._claim(bridge)",
            "if owner and not self._launch(attempt, bridge):",
            "remaining <= 0 or not attempt.done.wait(remaining)",
            "if attempt.ok:",
            "if owner:",
        ),
        module,
        MODULE,
    )
    # 清理异常必须被吞掉：重新抛出或记录原文都会改变任务结果或泄漏细节。
    if "raise" in module:
        raise ValueError(f"{MODULE} 的清理异常必须收敛")
    if "_LOG.exception(" in module:
        raise ValueError(f"{MODULE} 不得记录清理异常的堆栈")
    if "str(exc)" in module or "repr(exc)" in module:
        raise ValueError(f"{MODULE} 的清理日志不得包含异常原文")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    return checked + 1


def main() -> int:
    try:
        checked = check_bridge_lifecycle()
        scenarios = _behavior_checks()
    except (ValueError, OSError) as error:
        print(f"工具桥清理核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工具桥清理一致：{checked} 项幂等与异常防护、{scenarios} 个行为场景")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
