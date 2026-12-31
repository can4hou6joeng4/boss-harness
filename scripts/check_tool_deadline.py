#!/usr/bin/env python3
"""核对逐工具协作期限与结构化超时结算（Issue #4851）。

用合成 handler、临时会话与离线执行器（provider=none）核对：`ToolDefinition`
的可选、经校验协作期限声明；执行器只在已派发后计时，到点经可取消句柄通知
handler，不强杀线程、不谎报仍在运行的 handler 已超时；handler 真正收尾后
才结算为稳定的 `TOOL_TIMEOUT` 结构化错误，保留工具名与声明期限；派发前取消
结算 `not_executed`，已派发写工具结果无法确认时按 `outcome_unknown` 暂停；
并行批内逐工具独立计时；#4951 的关闭收尾（daemon 看门狗、不 join）不被破坏。
不访问网络、模型或招聘平台。
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.agent import TurnRunner  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.session import SessionStore  # noqa: E402
from boss_harness.tool_bundle import (  # noqa: E402
    MAX_COOPERATION_DEADLINE_SECONDS,
    ToolBundle,
    ToolDefinition,
    ToolRegistry,
)
from boss_harness.toolkit import ToolResult  # noqa: E402

_CHECKS = 0


class _Bridge:
    """离线工具桥：只承载取消 / 协作事件，不启动任何子进程。"""

    def __init__(self) -> None:
        self.cancel_event: threading.Event | None = None
        self.cooperation_event: threading.Event | None = None


class _ParallelBridge(_Bridge):
    """并行批次用的桥：需支持独立身份跟踪（weakref），供 `_new_bridge` 复用。"""


def _expect(condition: bool, label: str) -> None:
    global _CHECKS
    _CHECKS += 1
    if not condition:
        raise ValueError(f"核对失败：{label}")


def _definition(name: str = "demo_tool", *, deadline: object = None,
                requires_approval: bool = False, execution_mode: str = "sequential") -> ToolDefinition:
    return ToolDefinition(
        name=name, description="合成工具", input_schema={"type": "object", "additionalProperties": False},
        handler=lambda _bridge, _values: ToolResult(ok=True, command=name),
        requires_approval=requires_approval, execution_mode=execution_mode,
        cooperation_deadline_seconds=deadline)


# ---------- ToolDefinition / ToolRegistry 声明校验 ----------

def _definition_checks() -> None:
    none_def = _definition(deadline=None)
    _expect(none_def.cooperation_deadline_seconds is None, "未声明期限为 None")
    int_def = _definition(deadline=3)
    _expect(int_def.cooperation_deadline_seconds == 3.0, "整数期限归一为 float")
    _expect(type(int_def.cooperation_deadline_seconds) is float, "期限字段为 float")
    float_def = _definition(deadline=0.5)
    _expect(float_def.cooperation_deadline_seconds == 0.5, "小数期限保留")
    _expect(_definition(deadline=MAX_COOPERATION_DEADLINE_SECONDS).cooperation_deadline_seconds
            == MAX_COOPERATION_DEADLINE_SECONDS, "上限 86400 合法")

    for bad in (0, -1, 0.0, -0.5, True, False, "3", 86_401, float("nan"), float("inf")):
        raised = False
        try:
            _definition(deadline=bad)
        except ValueError:
            raised = True
        _expect(raised, f"非法期限被拒绝：{bad!r}")

    # 期限不进入模型可见的 ToolSpec / schema。
    spec = _definition(deadline=2).spec()
    _expect(not hasattr(spec, "cooperation_deadline_seconds"), "ToolSpec 不含期限字段")

    # 并行工具仍可声明期限。
    parallel = _definition(deadline=1, execution_mode="parallel")
    _expect(parallel.execution_mode == "parallel"
            and parallel.cooperation_deadline_seconds == 1.0, "并行工具可声明期限")


def _registry_checks() -> None:
    tools = (_definition("a", deadline=2), _definition("b"), _definition("c", deadline=5))
    registry = ToolRegistry(tools)
    deadlines = registry.tool_deadlines()
    _expect(dict(deadlines) == {"a": 2.0, "c": 5.0}, "tool_deadlines 只含声明期限的工具")
    _expect("b" not in deadlines, "未声明期限的工具不出现在映射中")
    modes = registry.execution_modes()
    _expect(set(modes) == {"a", "b", "c"}, "execution_modes 仍覆盖全部工具")


# ---------- 执行器行为 ----------

def _runner(store: SessionStore, handlers: dict, *, deadlines: dict | None = None,
            approval_required: frozenset[str] = frozenset()) -> TurnRunner:
    return TurnRunner(
        sessions=store, tool_bridge=_Bridge(), handlers=handlers, provider=None,
        config=ModelConfig(provider="none", model="none"), notify=lambda _m, _p=None: None,
        approval_required=approval_required, approval_timeout=1.0,
        tools=tuple(_definition(name).spec() for name in handlers),
        tool_deadlines=deadlines, parallel_max_workers=4)


def _last_tool(store: SessionStore, thread_id: str) -> dict:
    for entry in reversed(store.read_entries(thread_id)):
        payload = entry.get("payload") or {}
        if entry.get("type") == "item" and payload.get("kind") == "toolCall":
            return payload
    raise ValueError("未找到工具条目")


def _new_thread(store: SessionStore) -> str:
    return store.create("期限核对")["id"]


def _no_deadline_regression() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        finished = threading.Event()

        def slow_handler(_bridge, _values):
            time.sleep(0.05)
            finished.set()
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": slow_handler})
        runner.turn_id = "turn-nodl"
        runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        _expect(payload["executionState"] == "completed", "未声明期限：慢工具正常完成")
        _expect(payload["result"]["ok"] is True, "未声明期限：结果原样保留")
        _expect(finished.is_set(), "未声明期限：handler 正常返回")


def _timely_completion() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)

        def quick(_bridge, _values):
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": quick}, deadlines={"demo_tool": 5})
        runner.turn_id = "turn-timely"
        item = runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        _expect(payload["executionState"] == "completed", "期限内完成：completed")
        _expect(item.is_error is False, "期限内完成：非错误")
        _expect(payload["result"]["ok"] is True, "期限内完成：结果保留")


def _cooperative_cancel() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        saw_cancel = threading.Event()

        def cooperating(_bridge, _values):
            # handler 观察协作取消信号后主动收尾（这里忽略它继续工作，模拟到点返回）。
            time.sleep(0.15)
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": cooperating}, deadlines={"demo_tool": 0.05})
        runner.turn_id = "turn-coop"
        item = runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        error = payload["result"]["error"] or {}
        _expect(error.get("code") == "TOOL_TIMEOUT", "到点协作取消：结算 TOOL_TIMEOUT")
        _expect(payload["executionState"] == "failed", "到点协作取消：只读工具 failed")
        _expect("demo_tool" in (error.get("message") or ""), "错误说明保留工具名")
        _expect("0.05" in (error.get("message") or ""), "错误说明保留声明期限")
        _expect(isinstance(error.get("recovery_action"), str), "错误含恢复建议")
        _expect(item.is_error is True, "超时结果对模型为错误")


def _ignores_cancel_not_early() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        returned_at = threading.Event()

        def stubborn(_bridge, _values):
            # 忽略协作取消，坚持跑到自己结束（约 0.2s）；执行器不得提前谎报。
            deadline_seen = threading.Event()
            event = getattr(_bridge, "cooperation_event", None)
            if event is not None:
                # 等到协作信号置位后仍继续，再返回。
                event.wait(1.0)
                deadline_seen.set()
            time.sleep(0.05)
            returned_at.set()
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": stubborn}, deadlines={"demo_tool": 0.05})
        runner.turn_id = "turn-stubborn"
        runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        error = payload["result"]["error"] or {}
        _expect(returned_at.is_set(), "忽略取消：结算等待 handler 真实返回")
        _expect(error.get("code") == "TOOL_TIMEOUT", "忽略取消：到点仍结算 TOOL_TIMEOUT")
        _expect(payload["executionState"] == "failed", "忽略取消：只读工具 failed")


def _write_tool_outcome_unknown() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        write_tool = _definition("boss_hr_greet", deadline=0.05, requires_approval=True)
        registry = ToolRegistry((write_tool,))

        def slow_write(_bridge, _values):
            time.sleep(0.15)
            # 写工具超时后 handler 仍返回成功，但结果不可信：执行器按未知结算。
            return ToolResult(ok=True, command="boss_hr_greet")

        runner = TurnRunner(
            sessions=store, tool_bridge=_Bridge(), handlers={"boss_hr_greet": slow_write},
            provider=None, config=ModelConfig(provider="none", model="none"),
            notify=lambda _m, _p=None: None, approval_required=registry.approval_required,
            approval_timeout=1.0, tools=registry.specs(),
            tool_deadlines=registry.tool_deadlines())
        runner.turn_id = "turn-write"
        runner._await_approval = lambda _approval_id: "approve"
        runner.execute_tool(thread_id, "boss_hr_greet", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        error = payload["result"]["error"] or {}
        _expect(error.get("code") == "TOOL_TIMEOUT", "写工具超时：结算 TOOL_TIMEOUT")
        _expect(payload["executionState"] == "outcome_unknown", "写工具超时：outcome_unknown")
        _expect(runner._blocked is not None, "写工具超时：回合暂停")
        disposition = payload.get("disposition") or {}
        _expect(disposition.get("retry") == "unsafe", "写工具超时：不可安全重试")


def _race_timeout_wins() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        started = threading.Event()

        def handler(_bridge, _values):
            started.set()
            time.sleep(0.15)
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": handler}, deadlines={"demo_tool": 0.05})
        runner.turn_id = "turn-race-t"
        runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        error = payload["result"]["error"] or {}
        # 期限 0.05 远早于任何外部取消：超时确定胜出。
        _expect(error.get("code") == "TOOL_TIMEOUT", "期限先到：TOOL_TIMEOUT 胜出")


def _dispatch_cancel_not_executed() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        called = threading.Event()

        def handler(_bridge, _values):
            called.set()
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": handler}, deadlines={"demo_tool": 5})
        runner.turn_id = "turn-cancel"
        runner._cancel = threading.Event()
        runner._cancel.set()
        runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        payload = _last_tool(store, thread_id)
        _expect(not called.is_set(), "派发前取消：handler 未执行")
        _expect(payload["executionState"] == "not_executed", "派发前取消：not_executed")
        _expect((payload["result"]["error"] or {}).get("code") == "CANCELLED",
                "派发前取消：CANCELLED")


def _turn_cancel_after_dispatch() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)

        def handler(_bridge, _values):
            time.sleep(0.15)
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": handler}, deadlines={"demo_tool": 5})
        runner.turn_id = "turn-turncancel"
        runner._cancel = threading.Event()
        # 派发后、handler 返回前触发外部取消（期限 5s 远未到）。
        timer = threading.Timer(0.05, runner._cancel.set)
        timer.daemon = True
        timer.start()
        try:
            runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        finally:
            timer.cancel()
        payload = _last_tool(store, thread_id)
        error = payload["result"]["error"] or {}
        _expect(error.get("code") == "CANCELLED", "外部取消先到：CANCELLED 胜出")
        _expect(payload["executionState"] == "failed", "外部取消（已派发）：failed")


def _cancel_timeout_arbitration() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        # 期限先到、外部取消后到：两者都置位时仍按实际先到的期限判 TOOL_TIMEOUT。
        thread_timeout = _new_thread(store)

        def slow_timeout(_bridge, _values):
            time.sleep(0.16)
            return ToolResult(ok=True, command="demo_tool")

        runner_timeout = _runner(
            store, {"demo_tool": slow_timeout}, deadlines={"demo_tool": 0.05})
        runner_timeout.turn_id = "turn-deadline-first"
        cancel_event = threading.Event()
        runner_timeout._cancel = cancel_event
        timer = threading.Timer(0.11, cancel_event.set)
        timer.daemon = True
        timer.start()
        try:
            runner_timeout.execute_tool(thread_timeout, "demo_tool", {}, call_id="c1")
        finally:
            timer.cancel()
        payload = _last_tool(store, thread_timeout)
        error = payload["result"]["error"] or {}
        stamp = getattr(cancel_event, "cancel_monotonic", None)
        _expect(error.get("code") == "TOOL_TIMEOUT", "期限先到（两者都置位）：TOOL_TIMEOUT 胜出")
        _expect(type(stamp) is float and math.isfinite(stamp),
                "取消时间戳：写入有限数值 float")
        _expect(getattr(runner_timeout._cancel, "cancel_monotonic", None) == stamp,
                "取消时间戳：读取同一数值口径")

        # 外部取消先到、期限后到：两者都置位时按实际先到的取消判 CANCELLED。
        thread_cancel = _new_thread(store)

        def slow_cancel(_bridge, _values):
            time.sleep(0.16)
            return ToolResult(ok=True, command="demo_tool")

        runner_cancel = _runner(
            store, {"demo_tool": slow_cancel}, deadlines={"demo_tool": 0.08})
        runner_cancel.turn_id = "turn-cancel-first"
        cancel_first = threading.Event()
        runner_cancel._cancel = cancel_first
        timer_first = threading.Timer(0.02, cancel_first.set)
        timer_first.daemon = True
        timer_first.start()
        try:
            runner_cancel.execute_tool(thread_cancel, "demo_tool", {}, call_id="c1")
        finally:
            timer_first.cancel()
        payload_first = _last_tool(store, thread_cancel)
        error_first = payload_first["result"]["error"] or {}
        _expect(error_first.get("code") == "CANCELLED",
                "外部取消先到（两者都置位）：CANCELLED 胜出")


def _reused_cancel_event_clears_stamp() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        event = threading.Event()
        first = _runner(store, {"demo_tool": lambda _b, _v: ToolResult(ok=True, command="demo_tool")},
                        deadlines={"demo_tool": 1})
        first._cancel = event
        event.set()
        first_stamp = getattr(event, "cancel_monotonic", None)
        _expect(type(first_stamp) is float and math.isfinite(first_stamp),
                "复用取消事件：首次置位写入数值时间戳")
        event.clear()
        _expect(not hasattr(event, "cancel_monotonic"),
                "复用取消事件：clear 后不保留旧时间戳")
        event.set()
        time.sleep(0.01)
        event.clear()
        second = _runner(store, {"demo_tool": lambda _b, _v: ToolResult(ok=True, command="demo_tool")},
                         deadlines={"demo_tool": 1})
        second._cancel = event
        _expect(not hasattr(event, "cancel_monotonic"),
                "复用取消事件：新回合绑定已清除事件不继承旧时间戳")
        event.set()
        second_stamp = getattr(event, "cancel_monotonic", None)
        _expect(type(second_stamp) is float and math.isfinite(second_stamp),
                "复用取消事件：再次置位写入新的有限数值时间戳")
        _expect(second_stamp > first_stamp, "复用取消事件：新时间戳晚于旧时间戳")
        event.clear()
        setattr(event, "cancel_monotonic", 123.0)
        third = _runner(store, {"demo_tool": lambda _b, _v: ToolResult(ok=True, command="demo_tool")},
                        deadlines={"demo_tool": 1})
        third._cancel = event
        _expect(not hasattr(event, "cancel_monotonic"),
                "复用取消事件：绑定未置位事件时清除陈旧时间戳")


def _parallel_independent() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)
        barriers: dict[str, threading.Barrier] = {}

        def make_handler(name: str, delay: float):
            def handler(bridge, _values):
                event = getattr(bridge, "cooperation_event", None)
                if event is not None:
                    event.wait(1.0)
                time.sleep(delay)
                return ToolResult(ok=True, command=name)
            return handler

        # 两个并行工具：一个有短期限，一个无期限。
        tools = (_definition("fast_dl", deadline=0.05, execution_mode="parallel"),
                 _definition("slow_nodeadline", execution_mode="parallel"))
        registry = ToolRegistry(tools)
        handlers = {"fast_dl": make_handler("fast_dl", 0.15),
                    "slow_nodeadline": make_handler("slow_nodeadline", 0.15)}
        runner = TurnRunner(
            sessions=store, tool_bridge=_Bridge(), handlers=handlers, provider=None,
            config=ModelConfig(provider="none", model="none"), notify=lambda _m, _p=None: None,
            tools=registry.specs(), tool_deadlines=registry.tool_deadlines(),
            execution_modes=registry.execution_modes(), parallel_max_workers=4,
            parallel_bridge_factory=_ParallelBridge)
        runner.turn_id = "turn-parallel"
        from boss_harness.models.types import ToolCallBlock
        calls = (ToolCallBlock(id="c1", name="fast_dl", arguments={}),
                 ToolCallBlock(id="c2", name="slow_nodeadline", arguments={}))
        results = runner._execute_parallel_batch(
            thread_id, calls, batch_id="batch-1", provider_continuation=None)
        # 两条工具条目里恰有一条 TOOL_TIMEOUT、一条 completed，逐工具独立计时。
        tool_items = [e["payload"] for e in store.read_entries(thread_id)
                      if e.get("type") == "item" and (e.get("payload") or {}).get("kind") == "toolCall"
                      and (e.get("payload") or {}).get("executionState") in {"completed", "failed",
                                                                             "outcome_unknown", "not_executed"}]
        codes = sorted((((p.get("result", {}).get("error") or {}).get("code") or ""),
                        p.get("executionState") or "") for p in tool_items)
        _expect(len(tool_items) == 2, "并行批：两条工具条目都已收尾")
        _expect(any(code == "TOOL_TIMEOUT" for code, _ in codes), "并行批：有期限工具超时")
        _expect(any(state == "completed" for _, state in codes), "并行批：无期限工具正常完成")
        _expect(len(results) == 2, "并行批：两个调用都返回终态")


def _deadline_arm_does_not_block_close() -> None:
    # 看门狗是 daemon 线程、只 set 事件、不 join；确认没有非 daemon 泄漏。
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = _new_thread(store)

        def handler(_bridge, _values):
            time.sleep(0.1)
            return ToolResult(ok=True, command="demo_tool")

        runner = _runner(store, {"demo_tool": handler}, deadlines={"demo_tool": 0.02})
        runner.turn_id = "turn-close"
        runner.execute_tool(thread_id, "demo_tool", {}, call_id="c1")
        # 收尾后不应有名为 tool-deadline-* 的存活线程（Timer 已撤销或已触发退出）。
        deadline_threads = [t for t in threading.enumerate()
                            if t.name.startswith("tool-deadline-") and t.is_alive()]
        _expect(not deadline_threads, "收尾后无存活的期限看门狗线程")


def _invalid_deadline_mapping() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        for bad in ({"demo_tool": 0}, {"demo_tool": -1}, {"demo_tool": "x"}, {1: 2}):
            raised = False
            try:
                _runner(store, {"demo_tool": lambda _b, _v: ToolResult(ok=True, command="demo_tool")},
                        deadlines=bad)
            except ValueError:
                raised = True
            _expect(raised, f"非法期限映射被拒绝：{bad!r}")


def main() -> int:
    _definition_checks()
    _registry_checks()
    _no_deadline_regression()
    _timely_completion()
    _cooperative_cancel()
    _ignores_cancel_not_early()
    _write_tool_outcome_unknown()
    _race_timeout_wins()
    _dispatch_cancel_not_executed()
    _turn_cancel_after_dispatch()
    _cancel_timeout_arbitration()
    _reused_cancel_event_clears_stamp()
    _parallel_independent()
    _deadline_arm_does_not_block_close()
    _invalid_deadline_mapping()
    print(f"check_tool_deadline: {_CHECKS} 项核对通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
