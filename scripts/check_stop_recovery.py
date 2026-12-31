#!/usr/bin/env python3
"""核对静默溢出与提前 length 停止的一次性有界恢复。

覆盖四组契约：`models/errors.py` 的保守停止信号分类不扩张既有错误溢出判定；
`agent.py` 以同 provider / model / 请求指纹且已校准的 usage 门控一次恢复，并复用
共享 `ModelRecoveryBudget`；`context.py` 以 append-only `context_edit` 省略失败
assistant 与未执行工具调用，不产生孤立工具结果；两条 provider 线路保留 usage
校准字段。行为侧只用离线合成流与临时目录，不联网、不读取凭据。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

from boss_harness import agent  # noqa: E402
from boss_harness.context import ContextService, request_fingerprint  # noqa: E402
from boss_harness.models.capabilities import ModelCapabilities  # noqa: E402
from boss_harness.models.errors import stop_recovery_signal  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage,
    ModelRecoveryBudget,
    ModelRequest,
    StreamEvent,
    TextBlock,
    ToolCallBlock,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from boss_harness.session import Entry, SessionStore  # noqa: E402

ERRORS_MODULE = "harness/src/boss_harness/models/errors.py"
AGENT_MODULE = "harness/src/boss_harness/agent.py"
CONTEXT_MODULE = "harness/src/boss_harness/context.py"
OPENAI_MODULE = "harness/src/boss_harness/models/openai_responses.py"
ANTHROPIC_MODULE = "harness/src/boss_harness/models/anthropic_provider.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
SCRIPT_NAME = "check_stop_recovery.py"

ERRORS_FRAGMENTS = (
    "StopRecoverySignal = Literal[\"silent_overflow\", \"early_length\"]",
    "_MAX_STOP_TOKENS = 50_000_000",
    "def stop_recovery_signal(*, provider: str, stop_reason: str, usage: Usage | None,",
    "if provider not in {\"openai\", \"anthropic\"} or usage is None:",
    "type(context_window) is not int or context_window <= 0",
    "or context_window > _MAX_STOP_TOKENS",
    "type(requested_max_tokens) is not int or requested_max_tokens <= 0",
    "fields = (usage.input, usage.output, usage.cache_read, usage.cache_write)",
    "if any(type(value) is not int or value < 0 or value > _MAX_STOP_TOKENS for value in fields):",
    "prompt_tokens = (usage.input if provider == \"openai\"",
    "else usage.input + usage.cache_read + usage.cache_write)",
    "if stop_reason == \"stop\" and prompt_tokens > context_window:",
    "return \"silent_overflow\"",
    "if stop_reason == \"length\" and usage.output < requested_max_tokens:",
    "return \"early_length\"",
    "Length stops, estimates and generic request byte limits are not overflow.",
    "code=\"CONTEXT_OVERFLOW\" if overflow else None",
)

AGENT_FRAGMENTS = (
    "self._stop_recovery_used = False",
    "def _stop_recovery_signal(self, request: ModelRequest,",
    "if assistant.stop_reason not in {\"stop\", \"length\"} or assistant.usage is None:",
    "if provider != self.config.provider or snapshot.get(\"model\") != request.model:",
    "context_window=snapshot.get(\"contextWindow\"),",
    "requested_max_tokens=snapshot.get(\"requestedOutputTokens\"))",
    "calibrated = (snapshot.get(\"usageApplied\") is True",
    "and isinstance(fingerprint, str)",
    "and fingerprint == request_fingerprint(self.config.provider, request))",
    "def _omit_stop_attempt(self, thread_id: str, *, assistant_item_id: str | None,",
    "ContextService(self.sessions).omit_failed_attempt(",
    "def _try_stop_recovery(self, thread_id: str, request: ModelRequest,",
    "if not recovery_budget.consume_retry(self._cancel):",
    "self._stop_recovery_used = True",
    "if replacement is None or tuple(replacement.messages) == tuple(request.messages):",
    "return None, None, True, \"no_progress\"",
    "self._history_messages(replacement, external_messages)",
    "stop_signal, stop_calibrated = self._stop_recovery_signal(request, assistant)",
    "if assistant.stop_reason == \"length\":",
    "code = \"MODEL_OUTPUT_TRUNCATED\"",
    "recovery = \"请检查请求并调整输出上限后，明确发起新回合；不会自动重试。\"",
    "stop_signal == \"early_length\" and stop_calibrated",
    "if attempt_stop_recovery or (stop_signal == \"early_length\" and overflow_retried):",
    "self._omit_stop_attempt(thread_id, assistant_item_id=assistant_item_id,",
    "elif stop_signal == \"early_length\" and overflow_retried:",
    "stop_recovery_blocked = \"exhausted\"",
    "if stop_signal == \"silent_overflow\" and (stop_calibrated or overflow_retried):",
    "code = \"CONTEXT_OVERFLOW\"",
    "模型响应已超出上下文窗口，本回合未正常完成；本次响应中的工具均未执行。",
    "（上下文恢复未推进请求，未重试）",
    "（本回合已进行过一次自动上下文恢复，未再次重试）",
    "def _skip_calls(self, thread_id: str, calls: tuple[ToolCallBlock, ...], batch_id: str,",
    "skipped: list[str] = []",
    "skipped.append(entry.id)",
    "return skipped",
    "if stop_signal == \"silent_overflow\" and (stop_calibrated or self._stop_recovery_used):",
)

CONTEXT_FRAGMENTS = (
    "if (edit[\"replacementText\"] is None",
    "and item.get(\"kind\") == \"toolCall\"",
    "and item.get(\"executionState\") == \"not_executed\"):",
    "def omit_failed_attempt(self, thread_id: str, *, assistant_item_id: str | None = None,",
    "Append-only omit a failed assistant attempt and its unexecuted tool calls.",
    "if (assistant is None or assistant.get(\"kind\") != \"agentMessage\"",
    "or assistant.get(\"status\") != \"failed\"):",
    "raise ValueError(\"恢复省略的助手尝试无效\")",
    "if item.get(\"kind\") == \"toolCall\" and (",
    "item.get(\"executionState\") != \"not_executed\"",
    "raise ValueError(\"恢复省略的工具调用无效\")",
    "existing = self._context_edit_entries(entries)",
    "entry = Entry(type=\"context_edit\",",
    "payload={\"targetItemId\": item_id, \"replacementText\": None})",
    "self._compaction_items(thread_id, appended)",
    "self.sessions._append_line(path, entry)",
    "self.sessions._index_thread(thread_id, connection)",
)

PROVIDER_FRAGMENTS = (
    "input=input_tokens,",
    "output=output_tokens,",
    "cache_read=(token_count(getattr(details, \"cached_tokens\", None)) or 0)",
    "cache_write=(token_count(getattr(details, \"cache_write_tokens\", None)) or 0)",
    "reasoning=(token_count(getattr(output_details, \"reasoning_tokens\", None)) or 0)",
    "if input_tokens is None or output_tokens is None:",
    "usage = {\"input_tokens\": 0, \"output_tokens\": 0,",
    "\"cache_read_input_tokens\": 0, \"cache_creation_input_tokens\": 0}",
    "start_usage = getattr(message, \"usage\", None)",
    "delta_usage = getattr(event, \"usage\", None)",
    "Usage(input=usage[\"input_tokens\"], output=usage[\"output_tokens\"],",
    "cache_read=usage[\"cache_read_input_tokens\"],",
    "cache_write=usage[\"cache_creation_input_tokens\"])",
    "if {\"input_tokens\", \"output_tokens\"} <= usage_seen else None",
    "stop_reason=mapped_stop_reason,",
    "usage=terminal_usage,",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(fragments: tuple[str, ...], module: str, label: str) -> int:
    for fragment in fragments:
        if fragment not in module:
            raise ValueError(f"{label} 缺少片段：{fragment}")
    return len(fragments)


def _ordered(fragments: tuple[str, ...], module: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = module.find(fragment)
        if index < 0:
            raise ValueError(f"{label} 缺少片段：{fragment}")
        if index <= position:
            raise ValueError(f"{label} 片段顺序变化：{fragment}")
        position = index
    return len(fragments)


def _check_structures() -> int:
    errors = _read(ERRORS_MODULE)
    agent_module = _read(AGENT_MODULE)
    context = _read(CONTEXT_MODULE)
    openai = _read(OPENAI_MODULE)
    anthropic = _read(ANTHROPIC_MODULE)
    checked = 0
    checked += _expect(ERRORS_FRAGMENTS, errors, ERRORS_MODULE)
    checked += _expect(AGENT_FRAGMENTS, agent_module, AGENT_MODULE)
    checked += _expect(CONTEXT_FRAGMENTS, context, CONTEXT_MODULE)
    checked += _expect(PROVIDER_FRAGMENTS[:6], openai, OPENAI_MODULE)
    checked += _expect(PROVIDER_FRAGMENTS[6:], anthropic, ANTHROPIC_MODULE)
    # 默认长度截断语义只能有一处，且必须保留原恢复提示原文。
    if agent_module.count("code = \"MODEL_OUTPUT_TRUNCATED\"") != 1:
        raise ValueError(f"{AGENT_MODULE} 只应保留默认 MODEL_OUTPUT_TRUNCATED 一处")
    if agent_module.count("请检查请求并调整输出上限后，明确发起新回合；不会自动重试。") != 1:
        raise ValueError(f"{AGENT_MODULE} 的默认长度截断恢复提示必须唯一")
    checked += 2
    # 恢复只在既有长度与内容分支之间出现，且早于无工具返回 completed。
    checked += _ordered(
        (
            "if assistant.stop_reason == \"length\":",
            "if stop_signal == \"silent_overflow\" and (stop_calibrated or overflow_retried):",
            "if not calls:",
        ),
        agent_module,
        AGENT_MODULE,
    )
    checked += _ordered(
        (
            "stop_signal, stop_calibrated = self._stop_recovery_signal(request, assistant)",
            "if assistant.stop_reason == \"length\":",
            "attempt_stop_recovery = (",
            "status, replacement, attempted, blocked_reason = self._try_stop_recovery(",
        ),
        agent_module,
        AGENT_MODULE,
    )
    # 反向断言：恢复不得绕过外部前缀校验，被跳过工具必须保持 not_executed 语义。
    if "messages = list(replacement.messages)" in agent_module:
        raise ValueError(f"{AGENT_MODULE} 的停止恢复必须剥离外部上下文前缀")
    skip_start = agent_module.index("def _skip_calls(")
    skip_end = agent_module.index("def _record_completed_tool_batch(", skip_start)
    skip_source = agent_module[skip_start:skip_end]
    if "execution_state=\"not_executed\"" not in skip_source or "return skipped" not in skip_source:
        raise ValueError(f"{AGENT_MODULE} 的跳过工具必须保持 not_executed 语义并返回条目")
    checked += 2
    # 真实上下文校准快照必须提供门控读取的字段。
    for field in ("requestedOutputTokens", "outputReserve", "contextWindow", "requestFingerprint", "usageApplied"):
        if f'"{field}"' not in context:
            raise ValueError(f"{CONTEXT_MODULE} 缺少预算快照字段 {field}")
        checked += 1
    # 既有严格编辑契约不受影响：省略分支只允许未执行工具调用，replace 文本仍会拒绝。
    start = context.index("def _apply_context_edits(")
    end = context.index("def _context_edit_source_digest(", start)
    apply_source = context[start:end]
    if "item.get(\"kind\") == \"toolCall\"" not in apply_source:
        raise ValueError(f"{CONTEXT_MODULE} 的省略分支缺少 toolCall 限制")
    if "replacementText\"] is None" not in apply_source:
        raise ValueError(f"{CONTEXT_MODULE} 的 toolCall 省略必须要求 replacementText 为 None")
    checked += 2
    return checked


class _Provider:
    id = "openai"

    def __init__(self, responses: list[tuple]) -> None:
        self.responses = responses
        self.calls = 0
        self.requests: list[ModelRequest] = []

    def stream(self, request: ModelRequest):
        self.requests.append(request)
        index = self.calls
        self.calls += 1
        yield StreamEvent(type="start")
        response = self.responses[min(index, len(self.responses) - 1)]
        if response[0] == "done":
            _, blocks, stop_reason, usage, reason = response
            yield StreamEvent(
                type="done",
                reason=reason,
                message=AssistantMessage(blocks=blocks, stop_reason=stop_reason, usage=usage),
            )
            return
        text = response[1]
        yield StreamEvent(type="text_delta", content_index=0, delta=text)
        yield StreamEvent(
            type="done",
            reason="stop",
            message=AssistantMessage(blocks=(TextBlock(text=text),), stop_reason="stop",
                                    usage=Usage(input=10, output=2)),
        )


def _run_turn(responses: list[tuple], *, budget: dict | None, recover=None,
              max_model_requests: int = 4) -> dict:
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("stop-recovery")["id"]
        provider = _Provider(responses)
        notifications: list[tuple[str, dict]] = []
        recover_calls: list[ModelRequest] = []

        def preparer(request: ModelRequest):
            if budget is None:
                return request, {}
            snapshot = dict(budget)
            snapshot["model"] = request.model
            return replace(request, max_tokens=snapshot.get("outputReserve", request.max_tokens)), snapshot

        def recover_fn(request: ModelRequest):
            recover_calls.append(request)
            if recover is None:
                return replace(request, messages=(*request.messages, UserMessage("压缩后上下文")))
            return recover(request)

        runner = agent.TurnRunner(
            sessions=store,
            tool_bridge=SimpleNamespace(cancel_event=threading.Event()),
            handlers={},
            provider=provider,
            config=ModelConfig(provider="openai", model="probe-model", max_tokens=128),
            notify=lambda method, params=None: notifications.append((method, dict(params or {}))),
            max_model_requests=max_model_requests,
            system_prompt="system",
        )
        runner.request_preparer = preparer if budget is not None else None
        runner.recover_context = recover_fn
        runner.turn_id = "turn-probe"
        store.record_turn(thread_id, "turn-probe", "running")
        runner.append_user(thread_id, "probe input")
        try:
            status = runner.run(thread_id, threading.Event())
            exception = None
        except Exception as exc:  # noqa: BLE001 - 探针需记录意外异常用于断言
            status = None
            exception = exc
        entries = store.read_entries(thread_id)
        return {
            "status": status,
            "exception": exception,
            "provider": provider,
            "recover_calls": recover_calls,
            "errors": [params for method, params in notifications if method == "session/error"],
            "entries": entries,
            "edits": [
                (entry["payload"].get("targetItemId"), entry["payload"].get("replacementText"))
                for entry in entries if entry.get("type") == "context_edit"
            ],
            "items": store.read_items(thread_id),
            "history": ContextService(store).history(thread_id),
        }


def _assert(condition: bool, message: str, checked: list[int]) -> None:
    if not condition:
        raise ValueError(message)
    checked[0] += 1


def _signal_behavior(checked: list[int]) -> None:
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="stop",
        usage=Usage(input=1201, output=5, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) == "silent_overflow",
        "OpenAI 静默超窗 stop 必须分类为 silent_overflow", checked)
    _assert(stop_recovery_signal(
        provider="anthropic", stop_reason="stop",
        usage=Usage(input=900, output=5, cache_read=80, cache_write=21),
        context_window=1000, requested_max_tokens=128) == "silent_overflow",
        "Anthropic 静默超窗必须计入 cache_read 与 cache_write", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=127, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) == "early_length",
        "提前 length 必须识别 output < 请求上限", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=128, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "普通 length（output 达到请求上限）不得触发", checked)
    _assert(stop_recovery_signal(
        provider="anthropic", stop_reason="length",
        usage=Usage(input=100, output=129, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "超过请求上限的 length 不得触发", checked)
    _assert(stop_recovery_signal(
        provider="anthropic", stop_reason="length",
        usage=Usage(input=100, output=127, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) == "early_length",
        "Anthropic 提前 length 必须分类为 early_length", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="stop",
        usage=Usage(input=100, output=5, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "普通 stop 不得分类", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="error",
        usage=Usage(input=1200, output=5, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "error 停止不得走静默溢出恢复", checked)
    _assert(stop_recovery_signal(
        provider="unknown", stop_reason="stop",
        usage=Usage(input=1200, output=5, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "未知 provider 不得分类", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=20, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=None) is None,
        "缺少请求上限时不得触发提前 length", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="stop",
        usage=Usage(input=1200, output=5, cache_read=0, cache_write=0),
        context_window=True, requested_max_tokens=128) is None,
        "布尔 contextWindow 不得被当作整数", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=20, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=-1) is None,
        "非正请求上限不得触发", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=20, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=50_000_001) is None,
        "超出防御上限的请求上限不得触发", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=20.0, cache_read=0, cache_write=0),  # type: ignore[arg-type]
        context_window=1000, requested_max_tokens=128) is None,
        "非整数 usage 字段不得触发", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=100, output=20, cache_read=-1, cache_write=0),
        context_window=1000, requested_max_tokens=128) is None,
        "负 usage 字段不得触发", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="stop", usage=None,
        context_window=1000, requested_max_tokens=128) is None,
        "缺少 usage 不得分类", checked)
    _assert(stop_recovery_signal(
        provider="openai", stop_reason="length",
        usage=Usage(input=2000, output=20, cache_read=0, cache_write=0),
        context_window=1000, requested_max_tokens=128) == "early_length",
        "length 只走提前截断分类，不混入静默溢出", checked)


def _gate_behavior(checked: list[int]) -> None:
    request = ModelRequest(model="probe-model", system="system",
                           messages=(UserMessage("probe input"),), max_tokens=128)
    assistant = AssistantMessage(
        blocks=(TextBlock(text="partial"),), stop_reason="stop",
        usage=Usage(input=1200, output=5, cache_read=0, cache_write=0))
    fingerprint = request_fingerprint("openai", request)
    snapshot = {
        "provider": "openai", "model": "probe-model",
        "contextWindow": 1000, "requestedOutputTokens": 128, "outputReserve": 128,
        "usageApplied": True, "requestFingerprint": fingerprint,
    }
    parent = SimpleNamespace(config=ModelConfig(provider="openai", model="probe-model", max_tokens=128),
                             last_preparation=(request, snapshot))
    signal, calibrated = agent.TurnRunner._stop_recovery_signal(parent, request, assistant)
    _assert((signal, calibrated) == ("silent_overflow", True),
            "同 provider/model/请求指纹且已校准的静默溢出必须通过门控", checked)
    wrong_provider = {**snapshot, "provider": "anthropic"}
    parent.last_preparation = (request, wrong_provider)
    _assert(agent.TurnRunner._stop_recovery_signal(parent, request, assistant) == (None, False),
            "provider 不一致不得通过门控", checked)
    wrong_model = {**snapshot, "model": "other-model"}
    parent.last_preparation = (request, wrong_model)
    _assert(agent.TurnRunner._stop_recovery_signal(parent, request, assistant) == (None, False),
            "model 不一致不得通过门控", checked)
    parent.last_preparation = (request, {**snapshot, "requestFingerprint": "0" * 64})
    signal, calibrated = agent.TurnRunner._stop_recovery_signal(parent, request, assistant)
    _assert(signal == "silent_overflow" and calibrated is False,
            "请求指纹不一致必须标记未校准", checked)
    parent.last_preparation = (request, {**snapshot, "usageApplied": False})
    signal, calibrated = agent.TurnRunner._stop_recovery_signal(parent, request, assistant)
    _assert(signal == "silent_overflow" and calibrated is False,
            "usageApplied 非真必须标记未校准", checked)
    parent.last_preparation = None
    _assert(agent.TurnRunner._stop_recovery_signal(parent, request, assistant) == (None, False),
            "缺少准备快照不得触发恢复", checked)


def _calibration_behavior(checked: list[int]) -> None:
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("calibration")["id"]
        store.record_turn(thread_id, "t1", "completed")
        store.append(thread_id, Entry(type="item", parent_id=None, payload={
            "kind": "userMessage", "text": "probe input", "turnId": "t1"}))
        request = ModelRequest(model="probe-model", system="system",
                               messages=(UserMessage("probe input"),), max_tokens=128)
        capabilities = ModelCapabilities(context_window=10000, max_output_tokens=128)
        context = ContextService(store)
        _, base_budget = context.prepare(request, capabilities, provider="openai", thread_id=thread_id)
        _assert(base_budget.get("usageApplied") is False, "无 usage 锚点时不得视为已校准", checked)
        fingerprint = request_fingerprint("openai", replace(request, max_tokens=base_budget["outputReserve"]))
        store.append(thread_id, Entry(type="model_usage", parent_id=None, payload={
            "turnId": "t1", "provider": "openai", "model": "probe-model", "eligible": True,
            "usage": {"input": 5000, "output": 10, "cache_read": 0, "cache_write": 0, "reasoning": None},
            "requestFingerprint": fingerprint, "messageCount": 1}))
        prepared, budget = context.prepare(request, capabilities, provider="openai", thread_id=thread_id)
        _assert(budget.get("usageApplied") is True, "匹配的 model_usage 锚点必须校准预算", checked)
        _assert(budget.get("requestFingerprint") == fingerprint and budget.get("model") == "probe-model",
                "校准快照必须保留请求指纹与模型", checked)
        _assert(budget.get("contextWindow") == 10000 and budget.get("requestedOutputTokens") == 128
                and budget.get("outputReserve") == 128 and prepared.max_tokens == 128,
                "校准快照必须保留窗口、请求上限与输出预留", checked)


def _run_behavior(checked: list[int]) -> None:
    budget = {"requestedOutputTokens": 128, "outputReserve": 128,
              "contextWindow": 1000, "usageApplied": True}
    early = ("done", (TextBlock(text="cut"),), "length", Usage(input=80, output=20), "length")
    done = ("text", "done")

    result = _run_turn([early, done], budget=budget)
    _assert(result["status"] == "completed" and result["exception"] is None
            and result["provider"].calls == 2 and len(result["recover_calls"]) == 1,
            "提前 length 应恢复一次后成功", checked)
    _assert(not result["errors"] and len(result["edits"]) == 1
            and result["edits"][0][1] is None,
            "提前 length 恢复应省略失败助手且不报会话错误", checked)
    recovery_assistant = [item for item in result["items"]
                          if item.get("kind") == "agentMessage" and item.get("status") == "completed"]
    _assert(len(recovery_assistant) == 1 and recovery_assistant[0].get("text") == "done",
            "恢复后助手记录应为新响应", checked)
    _assert(len(result["history"]) == 2
            and isinstance(result["history"][1], AssistantMessage)
            and result["history"][1].text() == "done",
            "恢复后历史不得包含失败助手正文", checked)
    _assert(any(entry.get("type") == "item" and entry["payload"].get("text") == "cut"
                and entry["payload"].get("status") == "failed"
                for entry in result["entries"]),
            "被省略的失败助手原始记录必须可回溯", checked)
    _assert(all(message.text != "cut" if isinstance(message, AssistantMessage) else True
                for message in result["provider"].requests[1].messages)
            and any(isinstance(message, UserMessage) and message.text == "压缩后上下文"
                    for message in result["provider"].requests[1].messages),
            "第二次请求必须使用恢复后的上下文", checked)

    result = _run_turn([early, early], budget=budget)
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 2
            and len(result["recover_calls"]) == 1,
            "每回合只允许一次提前 length 恢复", checked)
    _assert(error.get("code") == "MODEL_OUTPUT_TRUNCATED"
            and "本回合已进行过一次自动上下文恢复，未再次重试" in error.get("message", ""),
            "第二次提前 length 必须直接明确报错", checked)
    _assert(len(result["edits"]) == 2 and all(replacement is None for _, replacement in result["edits"]),
            "两次失败尝试都应被省略并保留原始记录", checked)

    ordinary = ("done", (TextBlock(text="cut"),), "length", Usage(input=80, output=128), "length")
    result = _run_turn([ordinary], budget=budget)
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 1
            and not result["recover_calls"] and not result["edits"],
            "普通 length 不得自动重试", checked)
    _assert(error.get("code") == "MODEL_OUTPUT_TRUNCATED"
            and "请检查请求并调整输出上限后，明确发起新回合；不会自动重试。" in error.get("message", ""),
            "普通 length 必须保留默认截断错误与恢复提示", checked)

    result = _run_turn([early], budget={**budget, "usageApplied": False})
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 1
            and not result["recover_calls"] and not result["edits"]
            and error.get("code") == "MODEL_OUTPUT_TRUNCATED",
            "未校准 usage 的提前 length 不得触发恢复", checked)

    silent_tool = ("done", (TextBlock(text="partial"),
                            ToolCallBlock(id="call-1", name="boss_hr_read_job", arguments={"x": 1})),
                   "stop", Usage(input=1200, output=5), "stop")
    result = _run_turn([silent_tool, done], budget=budget)
    _assert(result["status"] == "completed" and result["provider"].calls == 2
            and len(result["recover_calls"]) == 1 and not result["errors"],
            "静默超窗 stop 应恢复一次后成功", checked)
    _assert(len(result["edits"]) == 2 and all(replacement is None for _, replacement in result["edits"]),
            "静默超窗恢复必须省略失败助手与未执行工具调用", checked)
    failed_tool = next((item for item in result["items"] if item.get("kind") == "toolCall"), None)
    _assert(failed_tool is not None and failed_tool.get("status") == "failed"
            and failed_tool.get("executionState") == "not_executed",
            "静默超窗跳过的工具必须保持 not_executed 终态", checked)
    _assert(not any(isinstance(message, ToolResultsMessage) for message in result["history"])
            and all(isinstance(message, UserMessage) or (isinstance(message, AssistantMessage)
                                                          and message.text() != "partial")
                    for message in result["history"]),
            "静默超窗恢复后的历史不得产生孤立工具结果或失败正文", checked)
    _assert(all(not isinstance(message, ToolResultsMessage) for message in result["provider"].requests[1].messages)
            and any(isinstance(message, UserMessage) and message.text == "压缩后上下文"
                    for message in result["provider"].requests[1].messages),
            "下一次请求不得被失败尝试与孤立工具结果污染", checked)
    _assert(any(entry.get("type") == "item" and entry["payload"].get("text") == "partial"
                for entry in result["entries"])
            and any(entry.get("payload", {}).get("kind") == "toolCall"
                    and entry["payload"].get("executionState") == "not_executed"
                    for entry in result["entries"] if entry.get("type") == "item"),
            "静默超窗失败助手与工具原始记录必须可回溯", checked)

    silent_second = ("done", (TextBlock(text="partial"),), "stop", Usage(input=1200, output=5), "stop")
    result = _run_turn([silent_second, silent_second], budget=budget)
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 2
            and len(result["recover_calls"]) == 1,
            "每回合只允许一次静默溢出恢复", checked)
    _assert(error.get("code") == "CONTEXT_OVERFLOW"
            and "本回合已进行过一次自动上下文恢复，未再次重试" in error.get("message", ""),
            "第二次静默溢出必须直接明确报错", checked)
    _assert(len(result["edits"]) == 2, "第二次静默溢出失败尝试也应省略", checked)

    result = _run_turn([silent_second], budget={**budget, "usageApplied": False})
    _assert(result["status"] == "completed" and result["provider"].calls == 1
            and not result["recover_calls"] and not result["edits"] and not result["errors"],
            "未校准 usage 的静默 stop 必须保持原 completed 语义", checked)
    _assert(any(item.get("kind") == "agentMessage" and item.get("status") == "completed"
                and item.get("text") == "partial" for item in result["items"]),
            "未校准静默 stop 不得被改写为失败尝试", checked)

    result = _run_turn([early], budget=budget,
                       recover=lambda request: replace(request, messages=request.messages))
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 1
            and len(result["recover_calls"]) == 1 and len(result["edits"]) == 1,
            "上下文恢复未推进请求时不得重试", checked)
    _assert(error.get("code") == "MODEL_OUTPUT_TRUNCATED"
            and "上下文恢复未推进请求，未重试" in error.get("message", ""),
            "未推进恢复必须保持原始截断错误权威", checked)

    with patch.object(agent, "ModelRecoveryBudget", lambda: ModelRecoveryBudget(retries=0)):
        result = _run_turn([early], budget=budget)
    error = result["errors"][0] if result["errors"] else {}
    _assert(result["status"] == "error" and result["provider"].calls == 1
            and not result["recover_calls"],
            "共享恢复预算耗尽时不得发起恢复", checked)
    _assert(error.get("code") == "MODEL_OUTPUT_TRUNCATED"
            and "共享模型恢复次数已用尽，未启动自动上下文恢复" in error.get("message", ""),
            "预算耗尽必须保留明确阻断说明", checked)


def _projection_behavior(checked: list[int]) -> None:
    items = [
        {"id": "a1", "kind": "agentMessage", "status": "failed", "text": "partial"},
        {"id": "t1", "kind": "toolCall", "status": "failed", "executionState": "not_executed", "text": "partial"},
        {"id": "t2", "kind": "toolCall", "status": "completed", "executionState": "completed", "text": ""},
    ]
    entries = [
        {"id": "a1", "type": "item", "payload": {"kind": "agentMessage", "text": "partial", "status": "failed"}},
        {"id": "t1", "type": "item", "payload": {"kind": "toolCall", "text": ""}},
        {"id": "e3", "type": "context_edit", "payload": {"targetItemId": "t1", "replacementText": None}},
    ]
    projected = ContextService._apply_context_edits(items, entries)
    by_id = {item["id"]: item for item in projected}
    _assert(by_id["t1"].get("contextEdit", {}).get("excluded") is True
            and by_id["a1"].get("contextEdit") is None,
            "not_executed 工具调用的 None 编辑必须投影为 excluded", checked)
    for target, message in (("t2", "会话上下文编辑目标无效；已停止生成模型上下文"),):
        bad = [{"id": target, "kind": "toolCall", "status": "failed",
                "executionState": "completed", "text": ""}]
        bad_entries = [
            {"id": target, "type": "item", "payload": {"kind": "toolCall", "text": ""}},
            {"id": "e4", "type": "context_edit",
             "payload": {"targetItemId": target, "replacementText": None}},
        ]
        try:
            ContextService._apply_context_edits(bad, bad_entries)
        except ValueError as exc:
            _assert(str(exc) == message, "已完成工具调用不得被省略编辑", checked)
        else:
            raise ValueError("已完成工具调用省略未按预期拒绝")
    try:
        ContextService._apply_context_edits(items, [
            {"id": "t1", "type": "item", "payload": {"kind": "toolCall", "text": ""}},
            {"id": "e5", "type": "context_edit",
             "payload": {"targetItemId": "t1", "replacementText": "x"}},
        ])
    except ValueError as exc:
        _assert(str(exc) == "会话上下文编辑目标无效；已停止生成模型上下文",
                "工具调用的文本替换必须保持拒绝", checked)
    else:
        raise ValueError("工具调用文本替换未按预期拒绝")

    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("omit")["id"]
        store.record_turn(thread_id, "t1", "completed")
        store.append(thread_id, Entry(type="item", parent_id=None, payload={
            "kind": "agentMessage", "text": "done", "status": "completed", "turnId": "t1"}))
        items_raw = store.read_items(thread_id)
        completed_id = items_raw[0]["id"]
        context = ContextService(store)
        try:
            context.omit_failed_attempt(thread_id, assistant_item_id=completed_id)
        except ValueError as exc:
            _assert(str(exc) == "恢复省略的助手尝试无效", "完成助手不得作为恢复省略目标", checked)
        else:
            raise ValueError("完成助手省略未按预期拒绝")
        entry_count = len(store.read_entries(thread_id))
        _assert(entry_count >= 2, "负例不得追加省略记录", checked)


def _check_behavior() -> int:
    checked = [0]
    _signal_behavior(checked)
    _gate_behavior(checked)
    _calibration_behavior(checked)
    _run_behavior(checked)
    _projection_behavior(checked)
    return checked[0]


def check_stop_recovery() -> tuple[int, int]:
    structure = _check_structures()
    behavior = _check_behavior()
    docs = _read(TECHNICAL_REFERENCE)
    require_documented_counts(docs, TECHNICAL_REFERENCE, SCRIPT_NAME, structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_stop_recovery()
    except ValueError as error:
        print(f"停止恢复核对失败，{error}", file=sys.stderr)
        return 2
    print(f"停止恢复一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
