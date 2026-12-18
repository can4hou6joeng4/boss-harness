#!/usr/bin/env python3
"""核对回合循环与流式事件收尾边界。

`agent.py` 的 `run()` 与 `_stream_round()` 决定一个回合如何消费模型流、
何时重试上下文恢复、如何持久化工具批次与终态。这里固定回合状态词汇、
请求预算与偏移校验、工具批次上限先于长度截断、续接签名失败与截断都
不执行工具、重试事件成对且早于回合终态、输出预算与用量条目的资格判定、
错误与中断的归一化，以及摘要与模型结果的有界输出。行为检查直接调用
`summarize_result` 与 `tool_source`，核对摘要拼写、截断、脱敏与来源字段。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
import types

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/agent.py"

CONSTANT_FRAGMENTS = (
    "MAX_TOOL_ROUNDS = DEFAULT_MAX_MODEL_REQUESTS",
    "DEFAULT_APPROVAL_TIMEOUT_SECONDS = 300.0",
    'N_TURN_STARTED = "turn/started"',
    'N_AGENT_MESSAGE_DELTA = "agentMessage/delta"',
    'N_AGENT_THINKING_DELTA = "agentThinking/delta"',
    'N_MODEL_RETRY_STARTED = "model/retryStarted"',
    'N_MODEL_RETRY_ENDED = "model/retryEnded"',
    'N_ITEM_STARTED = "item/started"',
    'N_ITEM_COMPLETED = "item/completed"',
    'N_TOOL_CALL_STARTED = "toolCall/started"',
    'N_TOOL_CALL_EXECUTING = "toolCall/executing"',
    'N_TOOL_CALL_COMPLETED = "toolCall/completed"',
    'N_APPROVAL_REQUESTED = "approval/requested"',
    'N_THREAD_UPDATED = "thread/updated"',
    'N_SESSION_ERROR = "session/error"',
)
RUN_FRAGMENTS = (
    "max_model_requests = model_request_limit(self.max_model_requests)",
    "recovery_budget = ModelRecoveryBudget()",
    "loop_guard = LoopGuard()",
    'if type(self.request_offset) is not int or not 0 <= self.request_offset <= max_model_requests:\n                raise ValueError("模型续接请求偏移超出配置上限")',
    "for _round in range(self.request_offset, max_model_requests):",
    'if staged[0]:\n                        loop_guard.reset()',
    "if self.context_check is not None:\n                    self.context_check(messages, self.system_prompt)",
    "recovery_budget=recovery_budget,",
    'code": "CONTEXT_BUDGET_EXCEEDED"',
    'purpose="turn", request_index=_round, cancel_event=self._cancel,',
    "if self.request_preparer is not None:\n                    for commit in commits:\n                        commit()",
    "if len(calls) > MAX_TOOL_BATCH_CALLS:",
    'code": "TOOL_BATCH_LIMIT"',
    'message = "Anthropic 工具续接签名超过内核保存预算；本响应中的工具未执行。"',
    'code": "PROVIDER_CONTINUATION_TOO_LARGE"',
    'code = "MODEL_OUTPUT_TRUNCATED"',
    "请检查请求并调整输出上限后，明确发起新回合；不会自动重试。",
    "if self.stage_steering is not None and _round + 1 < max_model_requests:",
    "self.sessions.record_tool_batch(\n                    thread_id, self.turn_id, tool_batch_id, [call.id for call in calls], \"started\",",
    "except _ParallelUnavailable:",
    "results = []",
    "不要自动重试。",
    "if len(results) == len(calls):",
    "recovery_budget.consume_retry(self._cancel)",
    "（共享模型恢复次数已用尽，未启动自动上下文恢复）",
    '"outputObserved": self.last_stream_output_observed',
    "details[\"errorInfo\"] = self.last_stream_error.event_payload()",
)
STREAM_FRAGMENTS = (
    "self.last_stream_error = None",
    "self.last_stream_recoverable = False",
    "self.last_stream_output_observed = False",
    "def ensure_entry() -> Entry:",
    'self.notify(N_ITEM_STARTED, {"threadId": thread_id, "itemId": entry.id, "kind": "agentMessage"})',
    "if retry_pending is None:\n                return",
    'payload = {"threadId": thread_id, "turnId": self.turn_id, "attempt": attempt,',
    'payload["reason"] = "aborted" if reason == "aborted" else "error"',
    "self.safe_error(final_error) if final_error else \"\"",
    "if event.type == \"retry_start\":",
    '"errorMessage": self.safe_error(event.error) if event.error else ""',
    'if event.type.startswith(("text_", "thinking_", "toolcall_")):',
    'output_budget.account(("thinking", event.content_index), event.delta)',
    'output_budget.account(("text", event.content_index), event.delta)',
    'output_budget.reconcile(("thinking", event.content_index), event.text)',
    'output_budget.reconcile(("text", event.content_index), event.text)',
    "output_budget.reconcile_response(final_parts)",
    "output_observed = output_observed or bool(assistant and assistant.blocks)",
    "error = self.safe_error(event.error or \"未知错误\")",
    "if isinstance(info, ModelErrorInfo) and info.provider == self.config.provider:",
    "error = f\"{error}（传输诊断：{diagnostic}）\"",
    "if self.cancelled():\n                interrupted = True\n            else:\n                error = self.safe_error(exc)",
    "close = getattr(stream, \"close\", None)",
    "end_retry(retry_pending, \"aborted\" if stopped else \"error\", \"\" if stopped else (error or \"\"))",
    "interrupted = interrupted or self.cancelled() or (assistant is not None and assistant.stop_reason == \"aborted\")",
    'error = "模型流未返回完成事件，请重试"',
    'error = "模型返回失败状态"',
    'self.last_stream_error.code == "CONTEXT_OVERFLOW")',
    '"outputObserved": output_observed, "contextRecoveryEligible": self.last_stream_recoverable',
    'and assistant.stop_reason not in {"aborted", "error"}',
    'usage_entry["messageCount"] = len(request.messages)',
    '"status": "failed" if interrupted or error or truncated else "completed",',
    'payload["toolBatchId"] = tool_batch_id',
    'self.notify(N_ITEM_COMPLETED, {"threadId": thread_id, "itemId": entry.id, **payload})',
)
SUMMARY_FRAGMENTS = (
    "SUMMARY_TAIL_CHARS = 1024",
    "def _clip_middle(text: str, limit: int, tail: int = SUMMARY_TAIL_CHARS) -> str:",
    "if limit <= 0:",
    "actual_tail = max(0, min(tail, remaining // 2))",
    'suffix = text[-actual_tail:] if actual_tail > 0 else ""',
    "return text[:head_budget] + _OMITTED_MARKER.format(omitted) + suffix",
    "def summarize_result(result: ToolResult, limit: int = 4000) -> str:",
    'body = json.dumps(result.data, ensure_ascii=False)',
    'page = "" if result.pagination is None else " pagination=" + json.dumps(result.pagination, ensure_ascii=False)',
    'return _clip_middle(f"ok=true command={result.command}{page} data={body}", limit)',
    'code = (result.error or {}).get("code", "UNKNOWN")',
    'return _clip_middle(redact_secrets(',
    "def model_result(result: ToolResult, *, source: dict | None = None, item_id: str | None = None,",
    "max_bytes: int = DEFAULT_MODEL_TOOL_RESULT_BYTES,",
    "return model_result_content(payload, item_id, source=source, max_bytes=max_bytes,",
    "def tool_source(thread_id: str, entry: Entry, name: str) -> dict:",
    '"queriedAt": entry.timestamp}',
)
# 工具名没有输出预算与参数校验；孤立代理项必须在进入执行循环前降级，
# 否则落库与协议帧编码都会抛 UnicodeEncodeError。
TOOL_NAME_FRAGMENTS = (
    "def _wire_tool_names(message: AssistantMessage) -> AssistantMessage:",
    "replace(block, name=wire_text(block.name)) if isinstance(block, ToolCallBlock) else block",
    "return message if blocks == message.blocks else replace(message, blocks=blocks)",
    "assistant = _wire_tool_names(candidate)",
)


sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness import agent  # noqa: E402
from boss_harness.agent import summarize_result, tool_source  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.secret import Secret  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage, StreamEvent, TextBlock, ToolCallBlock, ToolSpec)
from boss_harness.session import SessionStore  # noqa: E402
from boss_harness.tool_schema import canonical_schema, validated_arguments  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"回合流行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _Unserializable:
    def __str__(self) -> str:
        return "weird"


class _Entry:
    id = "item-1"
    timestamp = "2026-11-23T00:00:00Z"


class _TurnProvider:
    """第一轮返回指定工具调用，第二轮以普通文本收尾；只用构造数据。"""

    id = "probe"

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0

    def stream(self, request):
        self.calls += 1
        yield StreamEvent(type="start")
        if self.calls == 1:
            call = ToolCallBlock(id="call-1", name=self.name, arguments={"keyword": "x"})
            yield StreamEvent(type="toolcall_end", content_index=0, tool_call=call)
            yield StreamEvent(type="done", reason="tool_use",
                              message=AssistantMessage(blocks=(call,), stop_reason="tool_use"))
            return
        yield StreamEvent(type="text_delta", content_index=0, delta="done")
        yield StreamEvent(type="done", reason="stop",
                          message=AssistantMessage(blocks=(TextBlock(text="done"),), stop_reason="stop"))


def _run_turn(tool_name: str):
    schema = canonical_schema({"type": "object", "properties": {"keyword": {"type": "string"}},
                               "required": ["keyword"], "additionalProperties": False})
    spec = ToolSpec(name="probe_search", description="probe", input_schema=json.loads(schema))
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("probe")["id"]
        provider = _TurnProvider(tool_name)
        runner = agent.TurnRunner(
            sessions=store, tool_bridge=types.SimpleNamespace(cancel_event=None),
            handlers={"probe_search": lambda bridge, args: ToolResult(
                ok=True, command="probe_search", data={"echo": args})},
            provider=provider, config=ModelConfig(provider="openai", model="probe"),
            notify=lambda method, params=None: None, tools=(spec,),
            validate_arguments=lambda tool, args: validated_arguments(schema, args),
            max_model_requests=4)
        runner.turn_id = "turn-probe"
        store.record_turn(thread_id, "turn-probe", "running")
        runner.append_user(thread_id, "probe")
        status = runner.run(thread_id, threading.Event())
        items = [entry["payload"] for entry in store.read_entries(thread_id)
                 if entry.get("type") == "item"]
        tools = [payload for payload in items if payload.get("kind") == "toolCall"]
        return status, provider.calls, tools


def _tool_name_behavior() -> int:
    checked = 0
    # 工具名含孤立代理项：按传输文本降级并作为未知工具交还模型，回合继续。
    status, calls, tools = _run_turn("probe_" + chr(0xD800))
    checked += _expect_value((status, calls), ("completed", 2), "孤立代理项回合终态")
    checked += _expect_value(
        (bool(tools), tools[-1].get("status") if tools else None,
         tools[-1].get("errorCode") if tools else None),
        (True, "failed", "NOT_SUPPORTED"), "孤立代理项按未知工具交还")
    names = [str(payload.get("toolName", "")) for payload in tools]
    checked += _expect_value(
        (any(chr(0xD800) in name for name in names),
         all(chr(0xFFFD) in name for name in names)),
        (False, True), "工具名净化后可落库")
    # 对照：合法工具名不受净化影响，照常执行。
    status, calls, tools = _run_turn("probe_search")
    checked += _expect_value((status, calls, tools[-1].get("status") if tools else None),
                             ("completed", 2, "completed"), "合法工具名照常执行")
    return checked


class _RetrySecretProvider:
    id = "openai"

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def stream(self, request):
        yield StreamEvent(type="retry_start", attempt=1, max_attempts=2, delay_ms=100,
                          error=f"Authorization: Bearer {self.secret}")
        yield StreamEvent(type="retry_end", attempt=1, reason="error",
                          error=f"api_key={self.secret}")
        yield StreamEvent(type="error", reason="error", error=f"auth failed: {self.secret}")


def _retry_redaction_behavior() -> int:
    secret = "sk-" + "test-" + "0123456789abcdef"
    notifications: list[tuple[str, dict]] = []
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        try:
            thread_id = store.create("retry probe")["id"]
            runner = agent.TurnRunner(
                sessions=store, tool_bridge=types.SimpleNamespace(cancel_event=None), handlers={},
                provider=_RetrySecretProvider(secret),
                config=ModelConfig(provider="openai", model="probe", api_key=Secret(secret),
                                   max_tokens=1024),
                notify=lambda method, payload=None: notifications.append((method, payload or {})),
                system_prompt="system", max_model_requests=1)
            runner.turn_id = "turn-retry"
            store.record_turn(thread_id, "turn-retry", "running")
            runner.append_user(thread_id, "hello")
            status = runner.run(thread_id, threading.Event())
            started = next((payload for method, payload in notifications
                            if method == "model/retryStarted"), {})
            ended = next((payload for method, payload in notifications
                          if method == "model/retryEnded"), {})
            checked = _expect_value(
                (status, secret in str(notifications),
                 "Bearer <redacted>" in started.get("errorMessage", ""),
                 "api_key=<redacted>" in ended.get("finalError", ""),
                 "<redacted>" in started.get("errorMessage", ""),
                 "<redacted>" in ended.get("finalError", "")),
                ("error", False, True, True, True, True), "重试通知脱敏")
        finally:
            store.close()
    return checked


def _behavior_checks() -> int:
    checked = 0
    # 成功结果：分页信息位于数据之前，避免截断页掩盖分页事实。
    checked += _expect_value(
        summarize_result(ToolResult(ok=True, command="search 北京", data={"rows": [1]})),
        'ok=true command=search 北京 data={"rows": [1]}', "成功结果拼写")
    paged = summarize_result(ToolResult(ok=True, command="search 北京", data={"rows": [1]},
                                        pagination={"page": 2}))
    checked += _expect_value(
        paged,
        'ok=true command=search 北京 pagination={"page": 2} data={"rows": [1]}', "分页位置")
    # 结果按插入顺序输出原样非 ASCII，不可序列化数据降级为文本。
    checked += _expect_value(
        summarize_result(ToolResult(ok=True, command="c", data="中文")),
        'ok=true command=c data="中文"', "非 ASCII 数据")
    checked += _expect_value(
        summarize_result(ToolResult(ok=True, command="c", data=_Unserializable())),
        'ok=true command=c data=weird', "不可序列化数据")
    # 超限后保留头尾，中间标记省略数；尾部带着 data 末尾。
    clipped_success = summarize_result(
        ToolResult(ok=True, command="search 北京", data={"rows": list(range(60))}), limit=80)
    checked += _expect_value(
        (clipped_success.startswith("ok=true"), clipped_success.endswith("59]}"),
         "省略" in clipped_success, len(clipped_success) <= 80),
        (True, True, True, True), "成功结果截断")
    # 失败结果：缺省字段与脱敏。
    checked += _expect_value(
        summarize_result(ToolResult(ok=False, command="greet")),
        "ok=false command=greet code=UNKNOWN message= recovery=", "错误字段缺省")
    checked += _expect_value(
        summarize_result(ToolResult(ok=False, command="greet", error={
            "code": "RISK", "message": "被限制", "recovery_action": "稍后重试"})),
        "ok=false command=greet code=RISK message=被限制 recovery=稍后重试", "错误字段拼写")
    checked += _expect_value(
        summarize_result(ToolResult(ok=False, command="greet", error={
            "code": "X", "message": "Authorization: Bearer abcdef123456"})),
        "ok=false command=greet code=X message=Authorization: Bearer <redacted> recovery=",
        "凭据脱敏")
    # 错误截断后 recovery 必须保留：它是模型判断下一步的唯一依据。
    clipped_error = summarize_result(ToolResult(ok=False, command="greet", error={
        "code": "RISK", "message": "被限制", "recovery_action": "稍后重试"}), limit=48)
    checked += _expect_value(
        (clipped_error.startswith("ok=false "), clipped_error.endswith("recovery=稍后重试"),
         len(clipped_error) <= 48),
        (True, True, True), "错误结果截断")
    # 预算比省略标记还短时只能头部截断：确保不超预算且不抛异常。
    tiny = summarize_result(ToolResult(ok=False, command="greet", error={"code": "X"}), limit=8)
    checked += _expect_value((len(tiny) <= 8, tiny.startswith("ok=false")), (True, True),
                            "极小预算退化")
    # 负预算必须返回空串，不能把负索引当成从尾部取切。
    checked += _expect_value(
        (summarize_result(ToolResult(ok=True, command="c", data="x"), limit=0),
         summarize_result(ToolResult(ok=False, command="c", error={"code": "X"}), limit=-5)),
        ("", ""), "负预算")
    # 剩余预算仅 1 字符或尾部预算为零 / 负值时，不能因 [-0:] 回卷成完整原文。
    boundary_text = "abcdefghijklmnopqrstuvwxyz0123456789"
    boundary_marker = agent._OMITTED_MARKER.format(len(boundary_text))
    boundary_limit = len(boundary_marker) + 1
    boundary = agent._clip_middle(boundary_text, boundary_limit)
    checked += _expect_value(
        (len(boundary) <= boundary_limit,
         boundary == "a" + agent._OMITTED_MARKER.format(len(boundary_text) - 1)),
        (True, True), "单字符剩余预算")
    budgets_ok = all(
        len(agent._clip_middle(boundary_text, limit, tail=tail)) <= max(limit, 0)
        for limit in range(-3, len(boundary_text) + len(boundary_marker) + 3)
        for tail in (-5, 0, 1, 2, 1024)
    )
    checked += _expect_value(budgets_ok, True, "裁剪预算矩阵")
    kept_tail = agent._clip_middle(boundary_text, len(boundary_marker) + 2)
    checked += _expect_value(
        (kept_tail == "a" + agent._OMITTED_MARKER.format(len(boundary_text) - 2) + "9",
         len(kept_tail) == len(boundary_marker) + 2),
        (True, True), "双字符预算保留尾字符")
    # 预算完全够用时不加标记，也不丢尾部。
    full = summarize_result(ToolResult(ok=True, command="c", data={"total": 3}), limit=4000)
    checked += _expect_value((full.endswith('"total": 3}'), "省略" not in full),
                            (True, True), "未超限无标记")
    # 尾部预算固定 1024：超长数据下 total 仍可读。
    rows = {"jobs": [{"id": i, "title": "job" + str(i)} for i in range(400)], "total": 400}
    big = summarize_result(ToolResult(ok=True, command="boss_hr_jobs", data=rows))
    checked += _expect_value((len(big) <= 4000, big.endswith('"total": 400}'), "省略" in big),
                            (True, True, True), "大结果尾部保留")
    # 来源字段固定形状，不随条目其他字段变化。
    checked += _expect_value(
        tool_source("thread-1", _Entry(), "boss_search"),
        {"ref": "tool:thread-1:item-1", "tool": "boss_search",
         "queriedAt": "2026-11-23T00:00:00Z"}, "工具来源")
    return checked


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def check_turn_stream() -> int:
    module = _read(MODULE)
    checked = 0
    for fragments in (CONSTANT_FRAGMENTS, RUN_FRAGMENTS, STREAM_FRAGMENTS, SUMMARY_FRAGMENTS,
                      TOOL_NAME_FRAGMENTS):
        checked += _expect(fragments, module, MODULE)
    # 批次上限必须先于长度截断与续接处理。
    checked += _ordered(
        (
            "if len(calls) > MAX_TOOL_BATCH_CALLS:",
            'if calls and self.config.provider == "anthropic":',
            'if assistant.stop_reason == "length":',
        ),
        module,
        MODULE,
    )
    # 反向断言：不得把未确认结果标成完成、不得让截断响应执行工具、不得回显原始异常。
    if '"status": "completed" if interrupted' in module:
        raise ValueError(f"{MODULE} 的终态必须在中断 / 错误 / 截断时为 failed")
    if "redact_secrets(str(exc))" in module:
        raise ValueError(f"{MODULE} 的错误文本必须经 safe_error 收敛")
    if "do_not_retry" in module:
        raise ValueError(f"{MODULE} 不得引入未定义的恢复标记")
    # 反向断言：摘要不得退回只截头部的写法（会丢掉 recovery 与 total）。
    if 'data={body}"[:limit]' in module or 'recovery={recovery}")[:limit]' in module:
        raise ValueError(f"{MODULE} 的摘要单独截头部会丢掉尾部 recovery 与 total")
    if "text[-actual_tail:]" not in module or "actual_tail = max(0," not in module:
        raise ValueError(f"{MODULE} 的摘要裁剪必须保留尾部并钳制零 / 负尾部预算")
    return checked + 2 + _behavior_checks() + _tool_name_behavior() + _retry_redaction_behavior()


def main() -> int:
    try:
        checked = check_turn_stream()
    except ValueError as error:
        print(f"回合循环核对失败，{error}", file=sys.stderr)
        return 2
    print(f"回合循环一致：{checked} 项回合、流式、终态防护与结果摘要校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
