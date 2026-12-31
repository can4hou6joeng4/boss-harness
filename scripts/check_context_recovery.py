#!/usr/bin/env python3
"""核对上下文压缩恢复只推进摘要代际、保留原始错误并复用替换请求。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
import os
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
import types
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness import agent  # noqa: E402
from boss_harness.compaction import ContextCompactionFailed  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage,
    ModelErrorInfo,
    StreamEvent,
    TextBlock,
    UserMessage,
)
from boss_harness.session import Entry, SessionStore  # noqa: E402
from doc_counts import require_documented_counts  # noqa: E402

MODULE = "harness/src/boss_harness/agent.py"
CONTEXT = "harness/src/boss_harness/context.py"
DOCS = "docs/TECHNICAL_REFERENCE.md"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING_MODE",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
RECOVERY_FRAGMENTS = (
    "def _summary_generation(self, thread_id: str) -> tuple[str, Any] | None:",
    'if entry.get("type") != "context_checkpoint":',
    'return (str(entry.get("id")), payload.get("sourceDigest"))',
    "if recovered_request is not None:",
    "request = recovered_request",
    "recovered_request = None",
    'fingerprint_stage="final",',
    "steering_applied=False)",
    "generation_before = self._summary_generation(thread_id)",
    "except ContextCompactionFailed:",
    "reservation.release()",
    "replacement = None",
    "except ModelRequestRejected as exc:",
    "advanced = False",
    "messages = self._history_messages(replacement, external_messages)",
    "advanced = self._summary_generation(thread_id) != generation_before",
    "if advanced and reservation.commit():",
    "overflow_retried = True",
    "loop_guard.reset()",
    "recovered_request = replacement",
    "continue",
    "recovery_blocked = True",
    'self.append_agent(thread_id, f"模型调用失败：{error}", status="failed")',
    'details["errorInfo"] = self.last_stream_error.event_payload()',
    "recoveryAttempted=overflow_retried",
    "recoveryBlocked=recovery_blocked",
)
ORDER_FRAGMENTS = (
    "generation_before = self._summary_generation(thread_id)",
    "except ContextCompactionFailed:",
    "reservation.release()",
    "advanced = self._summary_generation(thread_id) != generation_before",
    "if advanced and reservation.commit():",
)
FORBIDDEN_RECOVERY = (
    "except ContextCompactionFailed:\n                                return self._context_failed(thread_id, exc)",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(label)
    return 1


def _expect_equal(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"上下文恢复行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


@contextmanager
def _clean_environment():
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        yield


class _OverflowProvider:
    id = "openai"

    def __init__(self, on_stream=None) -> None:
        self.requests = []
        self.calls = 0
        self.on_stream = on_stream

    def stream(self, request):
        self.requests.append(request)
        self.calls += 1
        if self.on_stream is not None:
            self.on_stream()
        yield StreamEvent(type="start")
        if self.calls == 1:
            yield StreamEvent(
                type="error",
                error="context length exceeded",
                error_info=ModelErrorInfo(
                    provider="openai", source="stream_error", code="CONTEXT_OVERFLOW"),
            )
            return
        yield StreamEvent(type="text_delta", content_index=0, delta="done")
        yield StreamEvent(type="done", reason="stop", message=AssistantMessage(
            blocks=(TextBlock(text="done"),), stop_reason="stop"))


class _TrackingBudget(agent.ModelRecoveryBudget):
    last: "_TrackingBudget | None" = None

    def __init__(self) -> None:
        super().__init__(retries=1)
        self.reserve_calls = 0
        _TrackingBudget.last = self

    def reserve_retry(self, cancel_event=None):
        self.reserve_calls += 1
        return super().reserve_retry(cancel_event)


def _runner(directory: str, provider, *, notifications: list,
            context_check=None, stage_steering=None, request_preparer=None,
            recover_context=None):
    store = SessionStore(Path(directory) / "sessions")
    thread_id = store.create("context recovery probe")["id"]
    runner = agent.TurnRunner(
        sessions=store,
        tool_bridge=types.SimpleNamespace(cancel_event=None),
        handlers={},
        provider=provider,
        config=ModelConfig(provider="openai", model="probe"),
        notify=lambda method, payload=None: notifications.append((method, payload or {})),
        system_prompt="probe system",
        max_model_requests=4,
        context_check=context_check,
        stage_steering=stage_steering,
        request_preparer=request_preparer,
        recover_context=recover_context,
    )
    runner.turn_id = "turn-probe"
    store.record_turn(thread_id, "turn-probe", "running")
    runner.append_user(thread_id, "probe")
    return store, thread_id, runner


def _source_checks() -> int:
    source = _read(MODULE)
    checked = 0
    for fragment in RECOVERY_FRAGMENTS:
        if fragment not in source:
            raise ValueError(f"{MODULE} 缺少上下文恢复片段：{fragment}")
        checked += 1
    anchor = source.find("generation_before = self._summary_generation(thread_id)")
    if anchor < 0:
        raise ValueError(f"{MODULE} 缺少恢复代际锚点")
    recovery_slice = source[anchor:]
    positions = []
    for fragment in ORDER_FRAGMENTS:
        index = recovery_slice.find(fragment)
        if index < 0:
            raise ValueError(f"{MODULE} 恢复分支缺少顺序片段：{fragment}")
        positions.append(index)
        checked += 1
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        raise ValueError("上下文恢复代际比较、释放与提交顺序变化")
    checked += 1
    for forbidden in FORBIDDEN_RECOVERY:
        if forbidden in source:
            raise ValueError("压缩失败不得调用 _context_failed 覆盖原始模型错误")
        checked += 1
    context_source = _read(CONTEXT)
    for fragment in ("def checkpoint() -> Entry:", "source_digest != plan[\"sourceDigest\"]",
                     '"digestVersion": plan["digestVersion"], "checkpointDigest": plan["checkpointDigest"]'):
        if fragment not in context_source:
            raise ValueError(f"{CONTEXT} 缺少恢复片段：{fragment}")
        checked += 1
    return checked


def _invalid_recovery_checks(mode: str) -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        provider = _OverflowProvider()
        notifications: list[tuple[str, dict]] = []
        recover_calls = 0

        def recover(request):
            nonlocal recover_calls
            recover_calls += 1
            if mode == "raised":
                raise ContextCompactionFailed(
                    "CONTEXT_RECOVERY_UNAVAILABLE", "压缩失败且未推进摘要代际")
            return replace(request, messages=(UserMessage("未推进代际的替换历史"),))

        with patch.object(agent, "ModelRecoveryBudget", _TrackingBudget):
            store, thread_id, runner = _runner(
                directory, provider, notifications=notifications,
                recover_context=recover)
            status = runner.run(thread_id, threading.Event())
            budget = _TrackingBudget.last

        checked += _expect_equal((status, provider.calls, len(provider.requests)),
                                 ("error", 1, 1), f"无效压缩 {mode} 不重试")
        checked += _expect_equal(recover_calls, 1, f"无效压缩 {mode} 只尝试一次恢复")
        checked += _expect(budget is not None and budget.reserve_calls == 1,
                           f"无效压缩 {mode} 只预留一次")
        checked += _expect_equal(budget.remaining if budget else None, 1,
                                 f"无效压缩 {mode} 不消耗恢复预算")
        errors = [payload for method, payload in notifications if method == "session/error"]
        checked += _expect_equal(len(errors), 1, f"无效压缩 {mode} 只发一次错误通知")
        details = errors[0] if errors else {}
        checked += _expect_equal(details.get("message"), "context length exceeded",
                                 f"无效压缩 {mode} 保留原始错误消息")
        checked += _expect_equal(details.get("code"), "CONTEXT_OVERFLOW",
                                 f"无效压缩 {mode} 保留原始错误码")
        checked += _expect_equal(
            details.get("errorInfo"),
            {"provider": "openai", "source": "stream_error", "code": "CONTEXT_OVERFLOW"},
            f"无效压缩 {mode} 保留原始 errorInfo")
        checked += _expect_equal(
            (details.get("recoveryAttempted"), details.get("recoveryBlocked")),
            (False, False), f"无效压缩 {mode} 标记未恢复")
        serialized = repr(notifications)
        checked += _expect("CONTEXT_RECOVERY_UNAVAILABLE" not in serialized
                           and "压缩失败且未推进摘要代际" not in serialized,
                           f"无效压缩 {mode} 不得用压缩错误覆盖原始错误")
        checked += _expect("CONTEXT_RECOVERY_UNAVAILABLE" not in repr(store.read_items(thread_id)),
                           f"无效压缩 {mode} 不持久化压缩失败")
    return checked


def _valid_recovery_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        notifications: list[tuple[str, dict]] = []
        stage_calls: list[object] = []
        context_calls: list[tuple] = []
        prepare_calls: list[object] = []
        snapshots: list[tuple[int, int, int]] = []
        recover_calls = 0
        provider = _OverflowProvider(
            lambda: snapshots.append((len(stage_calls), len(context_calls), len(prepare_calls))))

        def stage_steering():
            stage_calls.append(object())
            return [], lambda: None

        def context_check(messages, system_prompt):
            context_calls.append((tuple(messages), system_prompt))

        def request_preparer(request):
            prepare_calls.append(request)
            return request, {}

        def recover(request):
            nonlocal recover_calls
            recover_calls += 1
            store.append_checkpoint(thread_id, lambda: Entry(
                type="context_checkpoint",
                payload={"summary": "恢复后的历史", "throughTurnId": "turn-probe",
                         "sourceDigest": "a" * 64, "digestVersion": 1,
                         "checkpointDigest": "b" * 64}))
            return replace(request, messages=(UserMessage("恢复后的历史"),))

        with patch.object(agent, "ModelRecoveryBudget", _TrackingBudget):
            store, thread_id, runner = _runner(
                directory, provider, notifications=notifications,
                context_check=context_check, stage_steering=stage_steering,
                request_preparer=request_preparer, recover_context=recover)
            status = runner.run(thread_id, threading.Event())
            budget = _TrackingBudget.last

        checked += _expect_equal((status, provider.calls, len(provider.requests)),
                                 ("completed", 2, 2), "有效压缩只重试一次")
        checked += _expect_equal(recover_calls, 1, "有效压缩只调用一次恢复")
        checked += _expect(budget is not None and budget.reserve_calls == 1,
                           "有效压缩只预留一次恢复")
        checked += _expect_equal(budget.remaining if budget else None, 0,
                                 "有效压缩提交一次恢复预算")
        checked += _expect_equal(snapshots, [(1, 1, 1), (1, 1, 1)],
                                 "重试前不重跑转向接收、上下文检查与请求预处理")
        checked += _expect_equal(len(context_calls), 1, "上下文检查只执行一次")
        checked += _expect_equal(len(prepare_calls), 1, "请求预处理只执行一次")
        checked += _expect_equal(
            provider.requests[1].messages if len(provider.requests) > 1 else None,
            (UserMessage("恢复后的历史"),), "重试复用替换请求")
        checked += _expect_equal(
            [method for method, _ in notifications if method == "session/error"], [],
            "有效恢复不产生会话错误")
        entries = store.read_entries(thread_id)
        checkpoints = [entry for entry in entries if entry.get("type") == "context_checkpoint"]
        checked += _expect_equal(len(checkpoints), 1, "有效恢复写入摘要检查点")
    return checked


def check_context_recovery() -> tuple[int, int]:
    structure = _source_checks()
    behavior = 0
    behavior += _invalid_recovery_checks("raised")
    behavior += _invalid_recovery_checks("returned")
    behavior += _valid_recovery_checks()
    require_documented_counts(_read(DOCS), DOCS, "check_context_recovery.py", structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_context_recovery()
    except ValueError as error:
        print(f"上下文恢复核对失败，{error}", file=sys.stderr)
        return 2
    print(f"上下文恢复一致：{structure} 项代际、错误与预算校验、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
