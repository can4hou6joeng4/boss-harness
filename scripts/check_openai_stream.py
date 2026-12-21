#!/usr/bin/env python3
"""核对 OpenAI Responses 流状态机的工具身份、终态集合与错误收敛。

`OpenAIResponsesProvider._stream_once` 把 SDK 的原始事件流映射成 StreamEvent：
`message` / `reasoning` 的 `item.id` 必须在起始、完成项与终态响应之间保持一致，
`function_call` 的 `item.id` 与 `call_id` 同样受校验；
终态响应是权威集合，流中出现但被撤回的块不能进入最终消息；已由完成项收尾的块
不得在终态重复发送结束事件，缺少完成项时仍由终态补齐唯一结束事件；参数以
`done` 事件为准且只补发后缀；协议错误必须收敛成 `error` 事件，不能把异常抛给调用方。

这里用假的 `openai` 客户端驱动真实 `_stream_once`（不联网、不调用模型），
逐类验证身份校验、增量归属、参数缓冲、坏 JSON 收敛、撤回块过滤、终态原因与
错误事件文案；同时静态固定状态机的关键拒绝分支与收尾顺序。
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
import sys
import types
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/openai_responses.py"
sys.path.insert(0, str(ROOT / "harness/src"))

# Source build 在安装依赖前运行本脚本：`openai_responses` 模块级导入 SDK，
# 这里注入最小占位模块让真实模块可导入，行为对照随后用完整假 SDK 替换。
try:
    import openai  # noqa: F401
except ModuleNotFoundError:
    _sdk_stub = types.ModuleType("openai")
    for _name in ("APIError", "APIStatusError", "APIConnectionError", "APITimeoutError",
                  "InternalServerError", "RateLimitError"):
        setattr(_sdk_stub, _name, type(_name, (Exception,), {}))
    _sdk_stub.AsyncOpenAI = None
    sys.modules["openai"] = _sdk_stub

from boss_harness.models import openai_responses  # noqa: E402
from boss_harness.models.provider import (  # noqa: E402
    DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS,
    ModelConfig,
)
from boss_harness.models.secret import Secret  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    ModelErrorInfo,
    ModelRequest,
    UserMessage,
    _TOKEN_COUNT_OVERFLOW,
)

_SECRET = "sk-test-stream-secret"

IDENTITY = (
    '            raw_item_id = getattr(item, "id", None)',
    "            identity = (",
    "            if not all(identity[1:]):",
    '                raise ValueError("工具调用缺少 call_id 或工具名")',
    "            if len(identity[1]) > 256 or len(identity[2]) > 256:",
    '                raise ValueError("工具调用标识或名称超过长度上限")',
)
REQUIRE_IDENTITY = (
    "            actual = function_call_identity(item)",
    "            expected = function_call_identities.get(index)",
    "            if expected is None or expected[1:] != actual[1:]:",
    '                raise ValueError("工具调用身份与初始输出项不一致")',
    "            if expected[0] and actual[0] and expected[0] != actual[0]:",
    '                raise ValueError("工具调用输出项标识不一致")',
    '                    raise ValueError("响应重复使用输出项标识")',
    "            function_call_identities[index] = identity",
)
REQUIRE_EVENT_ID = (
    '            event_item_id = getattr(event, "item_id", None)',
    "            if not isinstance(event_item_id, str) or not event_item_id:",
    '                raise ValueError("工具参数事件缺少输出项标识")',
    "            if identity is None or (identity[0] and event_item_id != identity[0]):",
    '                raise ValueError("工具参数事件的输出项标识不一致")',
    '                raise ValueError("工具参数事件重复使用输出项标识")',
)
CONTENT_IDENTITY = (
    "        def require_content_item_identity(",
    "            if index in content_item_ids:",
    "                expected = content_item_ids[index]",
    "            elif allow_new:",
    "                expected = None",
    '                raise ValueError("响应终态出现未起始的消息或思考输出项")',
    "            if expected and actual and expected != actual:",
    '                raise ValueError("消息或思考输出项标识不一致")',
    "            item_id = expected or actual",
    "            content_item_ids[index] = item_id",
)
ADDED = (
    '                    if kind == "response.output_item.added":',
    "                        if item_id:",
    "                            if item_id in item_ids:",
    '                                raise ValueError("响应重复使用输出项标识")',
    "                            if index in closed_output_indexes:",
    '                                raise ValueError("输出项关闭后仍收到起始事件")',
    "                            if index in output_item_types:",
    '                                raise ValueError("响应重复使用输出项索引")',
    '                            if item_type in ("reasoning", "message"):',
    "                                require_content_item_identity(index, item)",
)
FUNCTION_ADDED = (
    '                        elif item_type == "function_call":',
    "                            if index in started_function_calls:",
    '                                raise ValueError("响应重复使用工具调用索引")',
    '                                raise ValueError("工具调用初始项缺少 call_id 或工具名")',
    '                                raise ValueError("工具调用初始项标识或名称超过长度上限")',
    "                            if identity[1] in call_id_indexes:",
    '                                raise ValueError("响应重复使用工具调用 call_id")',
    '                                raise ValueError("工具调用初始参数不是文本")',
)
DELTA_GUARDS = (
    '                            if claimed not in (None, "reasoning") or index in closed_output_indexes:',
    '                                raise ValueError("思考增量没有对应的活动思考项")',
    '                            if claimed not in (None, "message") or index in closed_output_indexes:',
    '                                raise ValueError("文本增量没有对应的活动消息项")',
)
ARGUMENT_DELTA = (
    "                        if index not in started_function_calls or index in final_items_seen:",
    '                        raise ValueError("工具参数增量没有活动的工具调用")',
    '                            raise ValueError("工具调用参数终态之后仍收到增量")',
    '                            raise ValueError("工具调用参数增量不是文本")',
)
ARGUMENT_DONE = (
    "                        if index not in started_function_calls or index in arguments_done or index in final_items_seen:",
    '                        raise ValueError("工具参数终态没有对应的活动工具调用")',
    "                                delta=authoritative[len(previous):],",
)
ITEM_DONE = (
    '                        if item_type in ("reasoning", "message"):',
    "                            require_content_item_identity(item_index, item)",
    '                                raise ValueError("响应输出项类型与起始事件不一致")',
    "                            if item_index in closed_output_indexes:",
    '                                raise ValueError("响应重复关闭输出项")',
    '                                raise ValueError("工具调用终态没有对应的唯一初始项")',
)
TERMINAL = (
    '                            raise ValueError("响应终态缺少 response 对象")',
    "                        if terminal_output is None:",
    '                            raise ValueError("响应终态缺少 output 集合")',
    "                        declared_content_indexes = set(content_item_ids)",
    '                                    raise ValueError("响应终态重复使用输出项标识")',
    '                                raise ValueError("响应终态重复使用输出项索引")',
    '                                raise ValueError("响应终态输出项类型与流事件不一致")',
    '                            if item_type in ("reasoning", "message"):',
    "                                require_content_item_identity(",
    "                                    item_index, item, allow_new=not declared_content_indexes",
    '                                raise ValueError("工具调用缺少完整的 output_item.done 事件")',
    '                                    raise ValueError("响应中的工具参数终态来源冲突")',
)
END_DEDUPE = (
    '                                if item_index not in closed_output_indexes:\n'
    '                                    yield StreamEvent(type="thinking_end", content_index=item_index, text=text)',
    '                                if item_index not in closed_output_indexes:\n'
    '                                    yield StreamEvent(type="text_end", content_index=item_index, text=text)',
)
ENDING = (
    "                if started_function_calls != final_items_seen:",
    '                    raise ValueError("工具调用缺少完整的 output_item.done 事件")',
    "            blocks = {index: block for index, block in blocks.items() if index in terminal_indexes}",
    "        if not error_message and unfinished:",
    "            error_message = f\"工具调用参数不完整：{'、'.join(unfinished)}\"",
    '            _stop_reason(terminal, has_tool_calls=bool(calls)) if terminal is not None else ("error", "流在没有终态响应前结束")',
)
GUARD = (
    "        except Exception as exc:  # noqa: BLE001",
    '                error=f"模型流处理异常（{type(exc).__name__}）",',
)
API_ERROR = (
    "        except openai.APIError as exc:",
    '            body = getattr(exc, "body", None)',
    '            error_info = openai_error_info(body, source="stream_error", status_code=200)',
    "            self._last_error_retryable = _stream_error_retryable(",
    '                error=self._redact(f"接口错误 {code}：{message}"),',
    "                error_info=error_info,",
)
ERROR_USAGE = (
    "terminal_usage = _usage_from_response(terminal)",
    "blocks=(), stop_reason=\"error\", usage=_usage_from_response(response))",
    "message=(AssistantMessage(blocks=(), stop_reason=\"error\", usage=terminal_usage)",
    "usage=terminal_usage,",
)
STALL = (
    "        except StreamStalled as exc:",
    "            retryable = not self._abort_requested and pump.worker_done",
    "            self._last_error_retryable = retryable",
    '            error_info = openai_error_info(None, source="transport_error", retryable=retryable,',
    "                                           transport_error=exc)",
    '                detail = "" if retryable else "；后台清理未确认，已停止自动重试"',
    '                                  error=f"模型请求连续 {self._stream_stall_timeout} 秒无输出，判定为停滞{detail}",',
    "                                  error_info=error_info)",
    "            return",
    "        except StreamDeadlineExceeded:",
)
STALL_ORDER = (
    "        except StreamStalled as exc:",
    "        except StreamDeadlineExceeded:",
    "        except StreamAborted:",
    "        except StreamPumpCapacityExceeded:",
    "        except OutputBudgetExceeded as exc:",
)

PROBES = (
    ("function_call_identity", IDENTITY),
    ("require_function_call_identity", REQUIRE_IDENTITY),
    ("require_event_item_id", REQUIRE_EVENT_ID),
    ("require_content_item_identity", CONTENT_IDENTITY),
    ("added", ADDED),
    ("function_added", FUNCTION_ADDED),
    ("delta_guards", DELTA_GUARDS),
    ("argument_delta", ARGUMENT_DELTA),
    ("argument_done", ARGUMENT_DONE),
    ("item_done", ITEM_DONE),
    ("terminal", TERMINAL),
    ("end_dedupe", END_DEDUPE),
    ("ending", ENDING),
    ("guard", GUARD),
    ("api_error", API_ERROR),
    ("error_usage", ERROR_USAGE),
    ("stall", STALL),
)
EXCEPTION_ORDER = (
    "        except StreamStalled as exc:",
    "        except openai.APIStatusError as exc:",
    "        except openai.APIConnectionError as exc:",
    "        except SDK_TRANSPORT_ERRORS as exc:",
    "        except openai.APIError as exc:",
    "        except Exception as exc:  # noqa: BLE001",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _tree(relative: str) -> ast.Module:
    try:
        return ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "OpenAIResponsesProvider":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"openai_responses.py 缺少 OpenAIResponsesProvider.{name}")


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"OpenAI 流行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _FakeStream:
    def __init__(self, events: list, gate=None, gate_after: int = 0) -> None:
        self.events = list(events)
        self.gate = gate
        self.gate_after = gate_after
        self.sent = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.gate is not None and self.sent >= self.gate_after:
            await self.gate.wait()
        if not self.events:
            raise StopAsyncIteration
        value = self.events.pop(0)
        self.sent += 1
        if isinstance(value, BaseException):
            raise value
        return value


class _FakeResponses:
    def __init__(self, holder: dict) -> None:
        self.holder = holder

    async def create(self, **kwargs):
        self.holder["requests"] = self.holder.get("requests", 0) + 1
        return _FakeStream(self.holder["events"], self.holder.get("gate"),
                           int(self.holder.get("gate_after", 0)))


class _FakeClient:
    def __init__(self, holder: dict, **kwargs) -> None:
        self.responses = _FakeResponses(holder)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeOpenAI:
    holder: dict = {}

    def __new__(cls, **kwargs):
        return _FakeClient(cls.holder)


class _APIError(Exception):
    def __init__(self, message: str, *, body: object | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.body = body
        if isinstance(body, dict):
            raw_code = body.get("code")
            self.code = str(raw_code) if raw_code is not None else None
            raw_type = body.get("type")
            self.type = raw_type if isinstance(raw_type, str) else None
        else:
            self.code = None
            self.type = None


class _APIStatusError(_APIError):
    pass


class _APIConnectionError(_APIError):
    pass


def _install_fake_sdk() -> None:
    openai_responses.openai = types.SimpleNamespace(
        AsyncOpenAI=_FakeOpenAI, APIError=_APIError,
        APIStatusError=_APIStatusError, APIConnectionError=_APIConnectionError)


def _run_provider(events: list, *, abort: bool = False, secret: str = "k",
                  timeout: int = 120,
                  stall: int = DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS) -> tuple:
    _FakeOpenAI.holder["events"] = events
    provider = openai_responses.OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret(secret),
                    request_timeout_seconds=timeout, stream_stall_timeout=stall))
    if abort:
        provider._abort_requested = True
    request = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),))
    return provider, list(provider._stream_once(request))


def _run(events: list, *, abort: bool = False) -> list:
    return _run_provider(events, abort=abort)[1]


def _text_response_events(text: str = "正常") -> list:
    message = _message("m1", text)
    return [
        _added(0, _message("m1")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta=text),
        _terminal([message]),
    ]


def _types(result: list) -> list[str]:
    return [event.type for event in result]


def _done(result: list):
    if not result or result[-1].type != "done":
        raise ValueError(f"OpenAI 流行为变化 缺少终态：{[event.type for event in result]}")
    return result[-1]


def _last_error(result: list):
    if not result or result[-1].type != "error":
        raise ValueError(f"OpenAI 流行为变化 缺少错误终态：{[event.type for event in result]}")
    return result[-1]


def _blocks(result: list) -> list[tuple]:
    message = _done(result).message
    return [(type(block).__name__,
             getattr(block, "text", None),
             getattr(block, "thinking", None),
             dict(block.arguments) if hasattr(block, "arguments") else None)
            for block in message.blocks]


def _message(item_id: str, text: str | None = None) -> SimpleNamespace:
    content = [] if text is None else [SimpleNamespace(text=text)]
    return SimpleNamespace(type="message", id=item_id, content=content)


def _reasoning(item_id: str, parts: tuple[str, ...] = ()) -> SimpleNamespace:
    return SimpleNamespace(type="reasoning", id=item_id, summary=[SimpleNamespace(text=part) for part in parts])


def _call(item_id: str, call_id: str, name: str, arguments: str = "") -> SimpleNamespace:
    return SimpleNamespace(type="function_call", id=item_id, call_id=call_id, name=name, arguments=arguments)


def _added(index: int, item) -> SimpleNamespace:
    return SimpleNamespace(type="response.output_item.added", output_index=index, item=item)


def _item_done(index: int, item) -> SimpleNamespace:
    return SimpleNamespace(type="response.output_item.done", output_index=index, item=item)


def _terminal(output: list, *, kind: str = "response.completed", status: str = "completed",
              usage=None, **extra) -> SimpleNamespace:
    response = SimpleNamespace(status=status, output=output, usage=usage, **extra)
    return SimpleNamespace(type=kind, response=response)


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    body = _method(tree, source, "_stream_once")
    checked = 0
    for name, fragments in PROBES:
        for fragment in fragments:
            if fragment not in body:
                raise ValueError(f"_stream_once 的 {name} 分支缺少：{fragment}")
            checked += 1
    for order in (
        STALL_ORDER,
        ("def function_call_identity(", "def require_function_call_identity(",
         "def require_event_item_id(", "def require_content_item_identity("),
        ('kind == "response.output_item.added"', 'kind in _THINKING_DELTA_EVENTS',
         'kind in _TEXT_DELTA_EVENTS', 'kind == "response.function_call_arguments.delta"',
         'kind == "response.function_call_arguments.done"', 'kind == "response.output_item.done"',
         'kind in ("response.completed", "response.incomplete")'),
        ('raise ValueError("响应重复使用输出项索引")',
         "thinking_buffers[index] = [text] if text else []",
         'yield StreamEvent(type="thinking_start", content_index=index)',
         "text_buffers[index] = [text] if text else []",
         'yield StreamEvent(type="text_start", content_index=index)'),
    ):
        position = -1
        for fragment in order:
            index = body.find(fragment, position + 1)
            if index < 0:
                raise ValueError(f"_stream_once 的事件顺序缺少：{fragment}")
            position = index
            checked += 1
    position = -1
    for fragment in EXCEPTION_ORDER:
        index = body.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"_stream_once 的异常分层缺少：{fragment}")
        position = index
        checked += 1
    for fragment in ('_TEXT_DELTA_EVENTS = ("response.output_text.delta", "response.refusal.delta")',
                     '_THINKING_DELTA_EVENTS = ("response.reasoning_summary_text.delta", "response.reasoning_text.delta")'):
        if fragment not in source:
            raise ValueError(f"openai_responses.py 缺少事件白名单：{fragment}")
        checked += 1
    return checked


def _text_checks() -> int:
    checked = 0
    message = _message("m1", "你好")
    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="你好"),
                   _item_done(0, message),
                   _terminal([message])])
    types_seen = _types(result)
    checked += _expect_value(types_seen[0], "start", "文本流以 start 开始")
    checked += _expect_value("text_start" in types_seen and "text_delta" in types_seen, True, "文本流发出增量事件")
    checked += _expect_value(types_seen[-1], "done", "文本流以 done 结束")
    checked += _expect_value(_blocks(result), [("TextBlock", "你好", None, None)], "文本终态块")
    checked += _expect_value(_done(result).message.stop_reason, "stop", "文本终态原因")
    checked += _expect_value(
        (types_seen, [(event.content_index, event.text) for event in result
                      if event.type == "text_end"]),
        (["start", "text_start", "text_delta", "text_end", "done"], [(0, "你好")]),
        "正常文本完成只发一次结束事件",
    )

    authoritative = _message("m1", "最终")
    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="旧"),
                   _item_done(0, authoritative),
                   _terminal([authoritative])])
    checked += _expect_value(_blocks(result), [("TextBlock", "最终", None, None)], "完成项文本优先于增量")

    no_done = _message("m2", "终态")
    result = _run([_added(0, _message("m2")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="终态"),
                   _terminal([no_done])])
    checked += _expect_value(
        (_types(result), [event.text for event in result if event.type == "text_end"]),
        (["start", "text_start", "text_delta", "text_end", "done"], ["终态"]),
        "缺完成项时终态补齐唯一文本结束事件",
    )

    only_terminal = _message("m_only", "仅终态")
    result = _run([_terminal([only_terminal])])
    checked += _expect_value(
        (_types(result), [(event.content_index, event.text) for event in result
                          if event.type == "text_end"], _blocks(result)),
        (["start", "text_end", "done"], [(0, "仅终态")],
         [("TextBlock", "仅终态", None, None)]),
        "仅有终态文本时补齐唯一结束事件",
    )

    done_only = _message("m_done_only", "仅完成")
    result = _run([_added(0, _message("m_done_only")),
                   _item_done(0, done_only),
                   _terminal([done_only])])
    checked += _expect_value(
        (_types(result), [event.text for event in result if event.type == "text_end"]),
        (["start", "text_start", "text_end", "done"], ["仅完成"]),
        "无增量的完成项只收尾一次",
    )

    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
                   _item_done(0, _message("m1", "a")),
                   _terminal([])])
    checked += _expect_value(_blocks(result), [], "撤回的块不进入终态")

    empty = _message("m1")
    result = _run([_added(0, empty), _item_done(0, empty), _terminal([empty])])
    checked += _expect_value(_blocks(result), [("TextBlock", "", None, None)], "空文本保留空块")
    checked += _expect_value(_types(result).count("text_delta"), 0, "空文本不发增量")

    refusal = SimpleNamespace(type="message", id="m1", content=[SimpleNamespace(refusal="拒绝")])
    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.refusal.delta", output_index=0, delta="拒绝"),
                   _item_done(0, refusal),
                   _terminal([refusal])])
    checked += _expect_value(_blocks(result), [("TextBlock", "拒绝", None, None)], "拒答文本按文本块")
    checked += _expect_value([event.delta for event in result if event.type == "text_delta"], ["拒绝"],
                             "拒答增量进入文本流")

    checked += _expect_value(_types(_run([SimpleNamespace(type="response.output_text.delta", output_index=1, delta="x")])),
                             ["start", "text_delta", "error"], "未知输出项的增量按活动项接受")
    return checked


def _thinking_checks() -> int:
    checked = 0
    complete = _reasoning("r1", ("第一段", "第二段"))
    result = _run([_added(0, _reasoning("r1")),
                   SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="第一段"),
                   SimpleNamespace(type="response.reasoning_summary_part.done", output_index=0),
                   SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="第二段"),
                   _item_done(0, complete),
                   _terminal([complete])])
    checked += _expect_value(_blocks(result), [("ThinkingBlock", None, "第一段\n\n第二段", None)], "思考终态文本")
    checked += _expect_value([event.delta for event in result if event.type == "thinking_delta"],
                             ["第一段", "\n\n", "第二段"], "思考段落分隔延后")
    ends = [event for event in result if event.type == "thinking_end"]
    checked += _expect_value(
        (len(ends), [(event.content_index, event.text) for event in ends]),
        (1, [(0, "第一段\n\n第二段")]),
        "正常思考完成只发一次结束事件",
    )

    terminal_only = _reasoning("r2", ("终态思考",))
    result = _run([_added(0, _reasoning("r2")),
                   SimpleNamespace(type="response.reasoning_text.delta", output_index=0, delta="终态思考"),
                   _terminal([terminal_only])])
    ends = [event for event in result if event.type == "thinking_end"]
    checked += _expect_value(
        (_types(result), [(event.content_index, event.text) for event in ends], _blocks(result)),
        (["start", "thinking_start", "thinking_delta", "thinking_end", "done"],
         [(0, "终态思考")], [("ThinkingBlock", None, "终态思考", None)]),
        "缺完成项时终态补齐唯一思考结束事件",
    )

    only_terminal = _reasoning("r_only", ("仅终态思考",))
    result = _run([_terminal([only_terminal])])
    checked += _expect_value(
        (_types(result), [event.text for event in result if event.type == "thinking_end"]),
        (["start", "thinking_end", "done"], ["仅终态思考"]),
        "仅有终态思考时补齐唯一结束事件",
    )
    return checked


def _call_checks() -> int:
    checked = 0
    final = _call("fc1", "call1", "boss_search", '{"keyword": "x"}')
    result = _run([_added(0, _call("fc1", "call1", "boss_search")),
                   SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                                   item_id="fc1", delta='{"keyword"'),
                   SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                                   item_id="fc1", delta=': "x"}'),
                   _item_done(0, final),
                   _terminal([final])])
    checked += _expect_value(_blocks(result), [("ToolCallBlock", None, None, {"keyword": "x"})], "工具调用终态块")
    checked += _expect_value(_done(result).message.stop_reason, "tool_use", "工具调用终态原因")
    checked += _expect_value([event.delta for event in result if event.type == "toolcall_delta"],
                             ['{"keyword"', ': "x"}'], "工具参数增量")
    checked += _expect_value(_done(result).message.tool_calls()[0].id, "call1", "工具调用使用 call_id")

    authoritative = _call("fc1", "c1", "n", '{"a": 1}')
    result = _run([_added(0, _call("fc1", "c1", "n")),
                   SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                                   item_id="fc1", delta='{"a"'),
                   SimpleNamespace(type="response.function_call_arguments.done", output_index=0,
                                   item_id="fc1", arguments='{"a": 1}'),
                   _item_done(0, authoritative),
                   _terminal([authoritative])])
    checked += _expect_value([event.delta for event in result if event.type == "toolcall_delta"],
                             ['{"a"', ': 1}'], "参数终态只补新增后缀")
    checked += _expect_value(_blocks(result), [("ToolCallBlock", None, None, {"a": 1})], "参数终态权威")

    result = _run([_added(0, _call("fc1", "c1", "n")),
                   _item_done(0, _call("fc1", "c1", "n", '{"b": 2}')),
                   _terminal([_call("fc1", "c1", "n", '{"b": 2}')])])
    checked += _expect_value(_blocks(result), [("ToolCallBlock", None, None, {"b": 2})], "完成项参数作为来源")

    empty = _call("fc1", "c1", "n")
    result = _run([_added(0, _call("fc1", "c1", "n")), _item_done(0, empty), _terminal([empty])])
    checked += _expect_value(_blocks(result), [("ToolCallBlock", None, None, {})], "无参工具参数为空对象")

    broken = _call("fc1", "c1", "n", "{bad")
    result = _run([_added(0, _call("fc1", "c1", "n")),
                   SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                                   item_id="fc1", delta="{bad"),
                   _item_done(0, broken),
                   _terminal([broken])])
    error = _last_error(result)
    checked += _expect_value(error.error, "工具调用参数不完整：n", "坏参数不产生终态消息")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "坏参数错误终态缺用量时不伪造",
    )

    result = _run([_added(0, _call("fc1", "c1", "n")),
                   SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                                   item_id="fc1", delta="{bad"),
                   _item_done(0, broken),
                   _terminal([broken], usage=SimpleNamespace(input_tokens=100, output_tokens=20))])
    error = _last_error(result)
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("error", (), 100, 20), "坏参数错误终态保留用量",
    )

    conflict = _call("fc1", "c1", "n", '{"b": 2}')
    result = _run([_added(0, _call("fc1", "c1", "n")),
                   SimpleNamespace(type="response.function_call_arguments.done", output_index=0,
                                   item_id="fc1", arguments='{"a": 1}'),
                   _item_done(0, conflict),
                   _terminal([conflict])])
    error = _last_error(result)
    checked += _expect_value(error.error, "工具调用参数不完整：n", "参数来源冲突不产生终态消息")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "参数来源冲突错误终态缺用量时不伪造",
    )
    return checked


def _multi_item_checks() -> int:
    checked = 0
    reasoning = _reasoning("r0", ("先想",))
    first = _message("m1", "甲")
    call = _call("fc1", "call1", "boss_search", '{"keyword": "x"}')
    second = _message("m2", "乙!")
    result = _run([
        _added(0, _reasoning("r0")),
        _added(1, _message("m1")),
        _added(2, _call("fc1", "call1", "boss_search")),
        _added(3, _message("m2")),
        SimpleNamespace(type="response.output_text.delta", output_index=1, delta="甲"),
        SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="先想"),
        SimpleNamespace(type="response.output_text.delta", output_index=3, delta="乙"),
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=2,
                        item_id="fc1", delta='{"keyword":'),
        SimpleNamespace(type="response.output_text.delta", output_index=3, delta="!"),
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=2,
                        item_id="fc1", delta=' "x"}'),
        _item_done(0, reasoning),
        _item_done(1, first),
        _item_done(2, call),
        _item_done(3, second),
        _terminal([reasoning, first, call, second]),
    ])
    checked += _expect_value(
        _types(result),
        [
            "start",
            "thinking_start", "text_start", "toolcall_start", "text_start",
            "text_delta", "thinking_delta", "text_delta", "toolcall_delta",
            "text_delta", "toolcall_delta",
            "thinking_end", "text_end", "toolcall_end", "text_end",
            "done",
        ],
        "多输出项交错流事件序列",
    )
    checked += _expect_value(
        [(event.type, event.content_index, event.delta) for event in result
         if event.type in ("text_delta", "thinking_delta", "toolcall_delta")],
        [
            ("text_delta", 1, "甲"),
            ("thinking_delta", 0, "先想"),
            ("text_delta", 3, "乙"),
            ("toolcall_delta", 2, '{"keyword":'),
            ("text_delta", 3, "!"),
            ("toolcall_delta", 2, ' "x"}'),
        ],
        "多输出项交错增量归属",
    )
    checked += _expect_value(
        _blocks(result),
        [
            ("ThinkingBlock", None, "先想", None),
            ("TextBlock", "甲", None, None),
            ("ToolCallBlock", None, None, {"keyword": "x"}),
            ("TextBlock", "乙!", None, None),
        ],
        "思维/文本/工具混合终态",
    )
    checked += _expect_value(_done(result).message.stop_reason, "tool_use", "多输出项终止原因")

    first = _message("", "甲")
    second = _message("", "乙")
    result = _run([
        _added(0, _message("")),
        _added(1, _message("")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="甲"),
        SimpleNamespace(type="response.output_text.delta", output_index=1, delta="乙"),
        _item_done(0, first),
        _item_done(1, second),
        _terminal([first, second]),
    ])
    checked += _expect_value(
        _blocks(result),
        [("TextBlock", "甲", None, None), ("TextBlock", "乙", None, None)],
        "同类型独立索引缺失标识仍按索引隔离",
    )
    return checked


def _repeated_index_checks() -> int:
    checked = 0

    def fails(label: str, events: list, *, start_type: str, delta_type: str,
              expected_deltas: list[str]) -> int:
        result = _run(events)
        error = _last_error(result)
        types_seen = _types(result)
        count = 0
        count += _expect_value(
            (error.reason, error.error),
            ("error", "模型流处理异常（ValueError）"),
            f"{label}协议错误事件",
        )
        count += _expect_value("done" in types_seen, False, f"{label}不产出 done")
        count += _expect_value(types_seen.count(start_type), 1, f"{label}不重复发出起始事件")
        count += _expect_value(
            [event.delta for event in result if event.type == delta_type],
            expected_deltas,
            f"{label}不覆盖已有增量缓冲",
        )
        return count

    second = _message("m2", "b")
    checked += fails(
        "同类型消息复用 output_index",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
            _added(0, second),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="b"),
            _item_done(0, second),
            _terminal([second]),
        ],
        start_type="text_start", delta_type="text_delta", expected_deltas=["a"],
    )
    second = _message("", "b")
    checked += fails(
        "同类型消息无标识复用 output_index",
        [
            _added(0, _message("")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
            _added(0, second),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="b"),
            _item_done(0, second),
            _terminal([second]),
        ],
        start_type="text_start", delta_type="text_delta", expected_deltas=["a"],
    )
    second = _reasoning("r2", ("后想",))
    checked += fails(
        "同类型思考复用 output_index",
        [
            _added(0, _reasoning("r1")),
            SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="先想"),
            _added(0, second),
            SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="后想"),
            _item_done(0, second),
            _terminal([second]),
        ],
        start_type="thinking_start", delta_type="thinking_delta", expected_deltas=["先想"],
    )
    second = _reasoning("", ("后想",))
    checked += fails(
        "同类型思考无标识复用 output_index",
        [
            _added(0, _reasoning("")),
            SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="先想"),
            _added(0, second),
            SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="后想"),
            _item_done(0, second),
            _terminal([second]),
        ],
        start_type="thinking_start", delta_type="thinking_delta", expected_deltas=["先想"],
    )
    checked += fails(
        "跨类型复用 output_index",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
            _added(0, _reasoning("r1")),
            _terminal([_reasoning("r1")]),
        ],
        start_type="text_start", delta_type="text_delta", expected_deltas=["a"],
    )
    closed = _message("m2", "b")
    checked += fails(
        "关闭后同类型复用 output_index",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
            _item_done(0, _message("m1", "a")),
            _added(0, closed),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="b"),
            _terminal([closed]),
        ],
        start_type="text_start", delta_type="text_delta", expected_deltas=["a"],
    )
    checked += fails(
        "关闭后跨类型复用 output_index",
        [
            _added(0, _message("m1")),
            _item_done(0, _message("m1", "a")),
            _added(0, _reasoning("r1")),
        ],
        start_type="text_start", delta_type="text_delta", expected_deltas=[],
    )
    return checked


def _item_identity_checks() -> int:
    checked = 0

    def fails_identity(label: str, events: list, *, delta_type: str, end_type: str,
                       expected_deltas: list[str],
                       expected_ends: list[tuple[int, str]]) -> int:
        provider, result = _run_provider(events)
        types_seen = _types(result)
        error = _last_error(result)
        count = _expect_value(
            (error.reason, error.error),
            ("error", "模型流处理异常（ValueError）"),
            f"{label}协议错误事件",
        )
        count += _expect_value(
            ("done" in types_seen, provider._last_error_retryable,
             provider._last_error_retry_after),
            (False, False, None),
            f"{label}不产出 done 且不重试",
        )
        count += _expect_value(
            [event.delta for event in result if event.type == delta_type],
            expected_deltas,
            f"{label}不覆盖已有增量缓冲",
        )
        count += _expect_value(
            [(event.content_index, event.text) for event in result if event.type == end_type],
            expected_ends,
            f"{label}不重复发送结束事件",
        )
        return count

    replacement = _message("m2", "新")
    checked += fails_identity(
        "消息完成项换号",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="旧"),
            _item_done(0, replacement),
            _terminal([replacement]),
        ],
        delta_type="text_delta", end_type="text_end",
        expected_deltas=["旧"], expected_ends=[],
    )

    replacement = _reasoning("r2", ("新想",))
    checked += fails_identity(
        "思考完成项换号",
        [
            _added(0, _reasoning("r1")),
            SimpleNamespace(type="response.reasoning_summary_text.delta",
                            output_index=0, delta="旧想"),
            _item_done(0, replacement),
            _terminal([replacement]),
        ],
        delta_type="thinking_delta", end_type="thinking_end",
        expected_deltas=["旧想"], expected_ends=[],
    )

    old = _message("m1", "旧")
    replacement = _message("m2", "新")
    checked += fails_identity(
        "消息终态换号",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="旧"),
            _item_done(0, old),
            _terminal([replacement]),
        ],
        delta_type="text_delta", end_type="text_end",
        expected_deltas=["旧"], expected_ends=[(0, "旧")],
    )

    old = _reasoning("r1", ("旧想",))
    replacement = _reasoning("r2", ("新想",))
    checked += fails_identity(
        "思考终态换号",
        [
            _added(0, _reasoning("r1")),
            SimpleNamespace(type="response.reasoning_summary_text.delta",
                            output_index=0, delta="旧想"),
            _item_done(0, old),
            _terminal([replacement]),
        ],
        delta_type="thinking_delta", end_type="thinking_end",
        expected_deltas=["旧想"], expected_ends=[(0, "旧想")],
    )

    old = _message("m1", "旧")
    replacement = _message("m2", "新")
    checked += fails_identity(
        "消息终态同时携带旧新标识",
        [
            _added(0, _message("m1")),
            SimpleNamespace(type="response.output_text.delta", output_index=0, delta="旧"),
            _item_done(0, old),
            _terminal([old, replacement]),
        ],
        delta_type="text_delta", end_type="text_end",
        expected_deltas=["旧"], expected_ends=[(0, "旧")],
    )

    old = _reasoning("r1", ("旧想",))
    replacement = _reasoning("r2", ("新想",))
    checked += fails_identity(
        "思考终态同时携带旧新标识",
        [
            _added(0, _reasoning("r1")),
            SimpleNamespace(type="response.reasoning_summary_text.delta",
                            output_index=0, delta="旧想"),
            _item_done(0, old),
            _terminal([old, replacement]),
        ],
        delta_type="thinking_delta", end_type="thinking_end",
        expected_deltas=["旧想"], expected_ends=[(0, "旧想")],
    )

    message = _message("", "文本")
    reasoning = _reasoning("", ("思考",))
    result = _run([
        _added(0, _message("")),
        _added(1, _reasoning("")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="文本"),
        SimpleNamespace(type="response.reasoning_text.delta", output_index=1, delta="思考"),
        _item_done(0, message),
        _item_done(1, reasoning),
        _terminal([message, reasoning]),
    ])
    checked += _expect_value(
        (_types(result), _blocks(result)),
        (["start", "text_start", "thinking_start", "text_delta", "thinking_delta",
          "text_end", "thinking_end", "done"],
         [("TextBlock", "文本", None, None), ("ThinkingBlock", None, "思考", None)]),
        "消息与思考全程缺失 item.id 仍兼容",
    )

    message = _message("", "文本")
    reasoning = _reasoning("", ("思考",))
    result = _run([
        _added(0, _message("m1")),
        _added(1, _reasoning("r1")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="文本"),
        SimpleNamespace(type="response.reasoning_text.delta", output_index=1, delta="思考"),
        _item_done(0, message),
        _item_done(1, reasoning),
        _terminal([message, reasoning]),
    ])
    checked += _expect_value(
        (_types(result), _blocks(result)),
        (["start", "text_start", "thinking_start", "text_delta", "thinking_delta",
          "text_end", "thinking_end", "done"],
         [("TextBlock", "文本", None, None), ("ThinkingBlock", None, "思考", None)]),
        "起始后缺失 item.id 仍沿用已绑定身份",
    )

    message = _message("m_only", "仅终态")
    reasoning = _reasoning("r_only", ("仅终态思考",))
    result = _run([_terminal([message, reasoning])])
    checked += _expect_value(
        (_types(result), _blocks(result)),
        (["start", "text_end", "thinking_end", "done"],
         [("TextBlock", "仅终态", None, None),
          ("ThinkingBlock", None, "仅终态思考", None)]),
        "仅终态多输出项保持兼容",
    )
    return checked


def _mixed_checks() -> int:
    checked = 0
    reasoning = _reasoning("r1", ("先查",))
    message = _message("m1", "结果")
    call = _call("fc1", "c1", "boss_search", '{"q": "x"}')
    result = _run([
        _added(0, _reasoning("r1")),
        SimpleNamespace(type="response.reasoning_text.delta", output_index=0, delta="先查"),
        _item_done(0, reasoning),
        _added(1, _message("m1")),
        SimpleNamespace(type="response.output_text.delta", output_index=1, delta="结果"),
        _item_done(1, message),
        _added(2, _call("fc1", "c1", "boss_search")),
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=2,
                        item_id="fc1", delta='{"q":'),
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=2,
                        item_id="fc1", delta=' "x"}'),
        _item_done(2, call),
        _terminal([reasoning, message, call]),
    ])
    ends = [(event.type, event.content_index) for event in result
            if event.type in ("thinking_end", "text_end", "toolcall_end")]
    checked += _expect_value(
        ends, [("thinking_end", 0), ("text_end", 1), ("toolcall_end", 2)],
        "混合输出每项只发一次结束事件",
    )
    checked += _expect_value(
        (_blocks(result), _done(result).message.stop_reason),
        ([("ThinkingBlock", None, "先查", None),
          ("TextBlock", "结果", None, None),
          ("ToolCallBlock", None, None, {"q": "x"})],
         "tool_use"),
        "混合输出保留思考、文本与工具调用终态",
    )
    checked += _expect_value(
        _done(result).message.tool_calls()[0].id, "c1", "混合输出保留工具调用身份")
    return checked


def _terminal_checks() -> int:
    checked = 0
    message = _message("m1", "a")
    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
                   _terminal([message], kind="response.incomplete", status="incomplete",
                             incomplete_details=SimpleNamespace(reason="max_output_tokens"))])
    checked += _expect_value(_done(result).message.stop_reason, "length", "长度截断终态原因")
    checked += _expect_value(_blocks(result), [("TextBlock", "a", None, None)], "截断仍保留已收文本")
    checked += _expect_value(
        [event.text for event in result if event.type == "text_end"],
        ["a"], "截断流缺完成项时仍只补发一次文本结束",
    )

    usage = SimpleNamespace(input_tokens=5, output_tokens=2)
    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
                   _item_done(0, message),
                   _terminal([message], usage=usage)])
    checked += _expect_value((result[-1].message.usage.input, result[-1].message.usage.output),
                             (5, 2), "终态用量映射")

    huge = "9" * 4301
    for label, terminal_usage, expected in (
        ("超长输入用量", SimpleNamespace(input_tokens=huge, output_tokens="1"),
         (_TOKEN_COUNT_OVERFLOW, 1)),
        ("超长前导零用量", SimpleNamespace(input_tokens="0" * 4301, output_tokens=huge),
         (0, _TOKEN_COUNT_OVERFLOW)),
        ("超长负用量", SimpleNamespace(input_tokens="-" + huge, output_tokens="1"),
         (-_TOKEN_COUNT_OVERFLOW, 1)),
    ):
        result = _run([_added(0, _message("m1")),
                       SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
                       _item_done(0, message),
                       _terminal([message], usage=terminal_usage)])
        checked += _expect_value(_types(result)[-1], "done", f"{label}仍完成")
        checked += _expect_value(
            (result[-1].message.usage.input, result[-1].message.usage.output),
            expected, f"{label}保留溢出哨兵")
        checked += _expect_value(
            json.loads(json.dumps({"input": result[-1].message.usage.input})),
            {"input": expected[0]}, f"{label}可序列化")

    result = _run([_added(0, _message("m1")),
                   SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a")])
    checked += _expect_value(_last_error(result).error, "流在没有终态响应前结束", "缺终态收敛为错误")

    result = _run([], abort=True)
    checked += _expect_value((_last_error(result).reason, _last_error(result).error),
                             ("aborted", "请求已取消"), "中止收敛为错误")

    result = _run([SimpleNamespace(type="response.failed", response=SimpleNamespace(
        error=SimpleNamespace(code="server_error", type="service_unavailable_error", message="过载了")))])
    error = _last_error(result)
    checked += _expect_value(error.error, "接口错误 server_error：过载了", "流内失败事件")
    checked += _expect_value(
        (error.message.stop_reason, error.message.blocks, error.message.usage),
        ("error", (), None), "流内失败缺用量时不伪造",
    )

    result = _run([SimpleNamespace(type="response.failed", response=None)])
    checked += _expect_value(_last_error(result).message, None, "流内失败无终态对象不写用量")

    failed_response = SimpleNamespace(
        error=SimpleNamespace(code="server_error", type="service_unavailable_error", message="过载了"),
        usage=SimpleNamespace(input_tokens=100, output_tokens=20),
    )
    result = _run([SimpleNamespace(type="response.failed", response=failed_response)])
    error = _last_error(result)
    checked += _expect_value(
        (error.error, error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("接口错误 server_error：过载了", "error", (), 100, 20),
        "流内失败错误终态保留用量",
    )

    result = _run([
        _added(0, _message("m1")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="部分"),
        _terminal([message], kind="response.incomplete", status="incomplete",
                  incomplete_details=SimpleNamespace(reason="content_filter"),
                  usage=SimpleNamespace(input_tokens=100, output_tokens=20)),
    ])
    error = _last_error(result)
    checked += _expect_value("done" in _types(result), False, "内容过滤错误不产生 done")
    checked += _expect_value(
        (error.error, error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output),
        ("响应未完成（content_filter）", "error", (), 100, 20),
        "内容过滤错误终态保留用量",
    )

    result = _run([
        _added(0, _message("m1")),
        _terminal([message], kind="response.incomplete", status="incomplete",
                  incomplete_details=SimpleNamespace(reason="content_filter")),
    ])
    checked += _expect_value(
        (_last_error(result).message.stop_reason, _last_error(result).message.blocks,
         _last_error(result).message.usage),
        ("error", (), None), "内容过滤缺用量时不伪造",
    )

    result = _run([
        _added(0, _message("m1")),
        _terminal([message], kind="response.incomplete", status="incomplete",
                  incomplete_details=SimpleNamespace(reason="content_filter"),
                  usage=SimpleNamespace(input_tokens=100)),
    ])
    checked += _expect_value(
        (_last_error(result).message.stop_reason, _last_error(result).message.usage),
        ("error", None), "内容过滤只上报输入时不产生用量",
    )

    result = _run([
        _added(0, _message("m1")),
        _terminal([message], kind="response.incomplete", status="incomplete",
                  incomplete_details=SimpleNamespace(reason="content_filter"),
                  usage=SimpleNamespace(input_tokens=0, output_tokens=0)),
    ])
    error = _last_error(result)
    checked += _expect_value(
        (error.message.usage.input, error.message.usage.output),
        (0, 0), "错误终态显式零用量保留",
    )

    result = _run([
        _added(0, _message("m1")),
        _terminal([message], kind="response.incomplete", status="incomplete",
                  incomplete_details=SimpleNamespace(reason="content_filter"),
                  usage=SimpleNamespace(input_tokens="-" + huge, output_tokens="1")),
    ])
    error = _last_error(result)
    checked += _expect_value(
        (error.message.usage.input, error.message.usage.output),
        (-_TOKEN_COUNT_OVERFLOW, 1), "错误终态保留异常用量哨兵",
    )

    result = _run([
        _added(0, _message("m1")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="a"),
        _item_done(0, message),
        SimpleNamespace(type="response.failed", response=SimpleNamespace(
            error=SimpleNamespace(code="server_error", type="service_unavailable_error", message="过载了"))),
    ])
    checked += _expect_value(
        (_types(result), [event.text for event in result if event.type == "text_end"]),
        (["start", "text_start", "text_delta", "text_end", "error"], ["a"]),
        "失败保留已完成文本且不重复结束",
    )

    result = _run([
        _added(0, _reasoning("r1")),
        SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="半截"),
        SimpleNamespace(type="response.failed", response=SimpleNamespace(
            error=SimpleNamespace(code="server_error", type="service_unavailable_error", message="过载了"))),
    ])
    checked += _expect_value(
        (_types(result), _types(result).count("thinking_end")),
        (["start", "thinking_start", "thinking_delta", "error"], 0),
        "失败未完成思考不误发结束事件",
    )

    result = _run([
        _added(0, _message("m1")),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="半截"),
        _added(1, _reasoning("r1")),
        SimpleNamespace(type="response.reasoning_text.delta", output_index=1, delta="半截"),
    ], abort=True)
    checked += _expect_value(
        (_types(result), _last_error(result).reason, _last_error(result).error),
        (["start", "error"], "aborted", "请求已取消"),
        "取消路径不误发文本或思考结束事件",
    )

    result = _run([SimpleNamespace(type="error", code="server_error", message="temporarily unavailable")])
    checked += _expect_value(_last_error(result).error, "接口错误 server_error：temporarily unavailable",
                             "流内错误事件")
    checked += _expect_value(_last_error(result).message, None, "流内错误事件无终态消息")
    return checked


def _stream_api_error(body: object, message: str | None = None) -> _APIError:
    if message is None:
        message = (body.get("message") if isinstance(body, dict) else None) or "stream error"
    return _APIError(message, body=body)


def _api_error_checks() -> int:
    checked = 0
    provider, result = _run_provider([
        _stream_api_error({
            "code": "server_error",
            "type": "service_unavailable_error",
            "message": f"temporarily overloaded {_SECRET}",
        })
    ], secret=_SECRET)
    error = _last_error(result)
    checked += _expect_value(_types(result), ["start", "error"], "流内 APIError 事件序列")
    checked += _expect_value(
        (provider._last_error_retryable, provider._last_error_retry_after),
        (True, None), "流内瞬时 APIError 重试标记")
    checked += _expect_value(
        error.error, "接口错误 server_error：temporarily overloaded <redacted>",
        "流内 APIError 脱敏文案")
    checked += _expect_value(
        (error.reason, error.error_info),
        ("error", ModelErrorInfo(provider="openai", source="stream_error",
                                 provider_code="server_error", status_code=200,
                                 retryable=True)),
        "流内 APIError 结构化诊断")

    provider, result = _run_provider([
        _stream_api_error({"type": "rate_limit_error", "message": "slow down"})
    ])
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error, error.error_info.retryable),
        (True, "接口错误 rate_limit_error：slow down", True),
        "流内 APIError 以 type 作为错误码")

    provider, result = _run_provider([
        _stream_api_error({"type": "gateway_error", "message": "Our servers are currently overloaded."})
    ])
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.retryable,
         error.error_info.provider_code, error.error),
        (True, None, "gateway_error", "接口错误 gateway_error：Our servers are currently overloaded."),
        "流内 APIError 文本标记回退")

    for label, body, expected_info in (
        ("配额错误", {"code": "insufficient_quota", "message": f"quota exhausted {_SECRET}"},
         ModelErrorInfo(provider="openai", source="stream_error", provider_code="insufficient_quota",
                        status_code=200, retryable=False)),
        ("上下文溢出", {"code": "context_length_exceeded", "message": "context too long"},
         ModelErrorInfo(provider="openai", source="stream_error", code="CONTEXT_OVERFLOW",
                        provider_code="context_length_exceeded", status_code=200)),
        ("无效请求", {"code": "invalid_request_error", "message": f"bad request {_SECRET}"},
         ModelErrorInfo(provider="openai", source="stream_error",
                        provider_code="invalid_request_error", status_code=200)),
    ):
        provider, result = _run_provider([_stream_api_error(body)], secret=_SECRET)
        error = _last_error(result)
        checked += _expect_value(
            (provider._last_error_retryable, error.error_info),
            (False, expected_info), f"流内 APIError {label}不可重试")
        checked += _expect_value(
            (_SECRET in error.error, "接口错误 " in error.error),
            (False, True), f"流内 APIError {label}保持脱敏结构")

    provider, result = _run_provider([
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="部分输出"),
        _stream_api_error({"code": "server_error", "message": "temporarily unavailable"}),
    ])
    checked += _expect_value(
        _types(result), ["start", "text_delta", "error"], "流内 APIError 保留已产出的前缀")
    checked += _expect_value(
        (provider._last_error_retryable, _last_error(result).error_info.source),
        (True, "stream_error"), "流内 APIError 在已产出内容后仍保留结构化分类")

    provider, result = _run_provider(
        [_APIError(f"stream failed {_SECRET}", body=None)], secret=_SECRET)
    error = _last_error(result)
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.provider_code,
         error.error_info.status_code, error.error),
        (False, None, 200, "接口错误 unknown：stream failed <redacted>"),
        "流内 APIError 缺少结构化载荷时仍脱敏收敛")
    return checked


def _protocol_error_checks() -> int:
    checked = 0

    def fails(label: str, events: list) -> int:
        result = _run(events)
        error = _last_error(result)
        return _expect_value((error.error, "done" in _types(result)),
                             ("模型流处理异常（ValueError）", False), label)

    checked += fails("完成项身份不一致", [
        _added(0, _call("fc1", "c1", "n")),
        _item_done(0, _call("fc1", "c2", "n", "{}"))])
    checked += fails("重复输出项标识", [
        _added(0, _message("m1")), _added(1, _message("m1"))])
    checked += fails("重复输出项索引", [
        _added(0, _message("m1")), _added(0, _reasoning("r1"))])
    checked += fails("关闭后起始事件", [
        _added(0, _message("m1")), _item_done(0, _message("m1")), _added(0, _message("m2"))])
    checked += fails("思考增量错置", [
        _added(0, _message("m1")),
        SimpleNamespace(type="response.reasoning_summary_text.delta", output_index=0, delta="x")])
    checked += fails("参数增量无活动调用", [
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=0, item_id="fc1", delta="x")])
    checked += fails("参数终态后增量", [
        _added(0, _call("fc1", "c1", "n")),
        SimpleNamespace(type="response.function_call_arguments.done", output_index=0, item_id="fc1", arguments="{}"),
        SimpleNamespace(type="response.function_call_arguments.delta", output_index=0, item_id="fc1", delta="x")])
    checked += fails("重复关闭输出项", [
        _added(0, _message("m1")), _item_done(0, _message("m1")), _item_done(0, _message("m1"))])
    checked += fails("重复 call_id", [
        _added(0, _call("fc1", "c1", "n")), _added(1, _call("fc2", "c1", "n"))])
    checked += fails("重复工具调用索引", [
        _added(0, _call("fc1", "c1", "n")), _added(0, _call("fc2", "c2", "n"))])
    checked += fails("终态缺少 response 对象", [
        SimpleNamespace(type="response.completed", response=None)])
    checked += fails("终态缺少 output 集合", [
        SimpleNamespace(type="response.completed", response=SimpleNamespace(status="completed", output=None))])
    checked += fails("终态之后仍收到事件", [
        _terminal([_message("m1", "a")]),
        SimpleNamespace(type="response.output_text.delta", output_index=0, delta="x")])
    checked += fails("终态输出项类型与流事件不一致", [
        _added(0, _reasoning("r1")),
        _terminal([_message("r1", "x")])])
    checked += fails("已关闭输出项终态类型不一致", [
        _added(0, _message("m1")),
        _item_done(0, _message("m1", "a")),
        _terminal([_reasoning("m1", ("x",))])])
    checked += fails("已关闭输出项终态重复索引", [
        _added(0, _message("m1")),
        _item_done(0, _message("m1", "a")),
        _terminal([_message("", "b"), _message("m1", "a")])])
    checked += fails("终态重复使用输出项标识", [
        _terminal([_message("m1", "a"), _message("m1", "b")])])
    checked += fails("工具调用缺少完成项", [
        _added(0, _call("fc1", "c1", "n")),
        _terminal([_call("fc1", "c1", "n", "{}")])])
    return checked


def _lazy_abort_checks() -> int:
    checked = 0
    _install_fake_sdk()
    request = ModelRequest(model="m1", system="sys", messages=(UserMessage("hi"),))
    provider = openai_responses.OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret("k"))
    )

    _FakeOpenAI.holder.update(events=[], requests=0)
    stream = provider.stream(request)
    provider.request_abort()
    events = list(stream)
    error = _last_error(events)
    checked += _expect_value(_types(events), ["start", "error"], "首次迭代前取消事件序列")
    checked += _expect_value(
        (_FakeOpenAI.holder.get("requests", 0), error.reason, error.error,
         any(event.type == "done" or event.type.startswith(("text_", "thinking_", "toolcall_"))
             for event in events)),
        (0, "aborted", "请求已取消", False),
        "首次迭代前取消不发起请求且不产出正文或 done",
    )
    checked += _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (True, True),
        "首次迭代不清除已到达的取消状态",
    )

    _FakeOpenAI.holder.update(events=_text_response_events(), requests=0)
    reused = provider.stream(request)
    checked += _expect_value(
        (provider._abort_requested, provider._abort_event.is_set()), (False, False),
        "新流初始化取消状态",
    )
    recovered = list(reused)
    checked += _expect_value(
        (_types(recovered), _FakeOpenAI.holder.get("requests", 0),
         recovered[-1].message.text() if recovered and recovered[-1].type == "done" else None),
        (["start", "text_start", "text_delta", "text_end", "done"], 1, "正常"),
        "取消后新流正常迭代",
    )

    _FakeOpenAI.holder.update(events=_text_response_events(), requests=0)
    pending = provider.stream(request)
    provider.request_abort()
    pending.close()
    after_close = list(provider.stream(request))
    checked += _expect_value(
        (_types(after_close), _FakeOpenAI.holder.get("requests", 0)),
        (["start", "text_start", "text_delta", "text_end", "done"], 1),
        "关闭未迭代的已取消流后新流正常",
    )

    _FakeOpenAI.holder.update(events=_text_response_events(), requests=0)
    partial = provider.stream(request)
    first = next(partial)
    second = next(partial)
    requests_before_close = _FakeOpenAI.holder.get("requests", 0)
    partial.close()
    checked += _expect_value(
        (first.type, second.type, requests_before_close, provider._active_stream),
        ("start", "text_start", 1, None),
        "部分消费后关闭流清理活动句柄",
    )
    after_partial_close = list(provider.stream(request))
    checked += _expect_value(
        (_types(after_partial_close), _FakeOpenAI.holder.get("requests", 0)),
        (["start", "text_start", "text_delta", "text_end", "done"], 2),
        "部分关闭后新流正常完成",
    )

    _FakeOpenAI.holder.update(events=[
        SimpleNamespace(type="response.failed", response=SimpleNamespace(
            error=SimpleNamespace(code="server_error", type="service_unavailable_error",
                                  message="过载了"),
            usage=SimpleNamespace(input_tokens=100, output_tokens=20)))
    ], requests=0)
    normalized = openai_responses.OpenAIResponsesProvider(
        ModelConfig(provider="openai", model="m1", api_key=Secret("k"))
    )
    original_once = normalized._stream_once

    def abort_on_error(request):
        for event in original_once(request):
            if event.type == "error":
                normalized.request_abort()
            yield event

    normalized._stream_once = abort_on_error
    cancelled_error = list(normalized.stream(request))
    error = _last_error(cancelled_error)
    checked += _expect_value(
        (_types(cancelled_error), error.reason, error.error, error.error_info,
         normalized._last_error_retryable, normalized._last_error_retry_after,
         error.message.stop_reason, error.message.blocks,
         error.message.usage.input, error.message.usage.output,
         any(event.type == "done" or event.type.startswith(("text_", "thinking_", "toolcall_"))
             for event in cancelled_error)),
        (["start", "error"], "aborted", "请求已取消", None, False, None,
         "error", (), 100, 20, False),
        "取消归一化保留错误终态用量并清理错误分类",
    )
    return checked


def _stall_checks() -> int:
    checked = 0
    # 停滞先到：报「连续 N 秒无输出」，诊断按传输错误保留 provider 与可重试标记。
    _FakeOpenAI.holder["gate"] = asyncio.Event()
    _FakeOpenAI.holder["gate_after"] = 0
    provider, result = _run_provider([], timeout=60, stall=1)
    error = _last_error(result)
    checked += _expect_value(error.reason, "error", "停滞错误原因")
    checked += _expect_value(error.error, "模型请求连续 1 秒无输出，判定为停滞", "停滞错误文案")
    checked += _expect_value(
        (provider._last_error_retryable, error.error_info.provider, error.error_info.source,
         error.error_info.retryable),
        (True, "openai", "transport_error", True), "停滞诊断与重试标记")
    # `_stream_once` 结束不清理 `_active_stream`（由 `_stream` 的 finally 负责），
    # 但泵线程必须已经收尾，重试判定才可信。
    pump = provider._active_stream
    checked += _expect_value(pump is not None and pump.worker_done, True, "停滞错误路径泵收尾")
    # 停滞到期前已请求取消：仍收敛为取消终态，不带停滞诊断。
    _FakeOpenAI.holder["gate"] = asyncio.Event()
    _FakeOpenAI.holder["gate_after"] = 0
    provider, result = _run_provider([], timeout=60, stall=1, abort=True)
    checked += _expect_value((_last_error(result).reason, _last_error(result).error),
                             ("aborted", "请求已取消"), "停滞与取消竞争")
    checked += _expect_value(provider._last_error_retryable, False, "停滞取消不重试")
    # 总时限先到：仍报总时限文案，停滞不抢先。
    _FakeOpenAI.holder["gate"] = asyncio.Event()
    _FakeOpenAI.holder["gate_after"] = 0
    provider, result = _run_provider([], timeout=1, stall=60)
    checked += _expect_value(_last_error(result).error, "模型请求超过 1 秒总时限", "总时限错误文案")
    _FakeOpenAI.holder.pop("gate", None)
    _FakeOpenAI.holder.pop("gate_after", None)
    return checked


def _behavior_checks() -> int:
    _install_fake_sdk()
    checked = 0
    checked += _text_checks()
    checked += _thinking_checks()
    checked += _call_checks()
    checked += _multi_item_checks()
    checked += _mixed_checks()
    checked += _repeated_index_checks()
    checked += _item_identity_checks()
    checked += _terminal_checks()
    checked += _api_error_checks()
    checked += _protocol_error_checks()
    checked += _lazy_abort_checks()
    checked += _stall_checks()
    return checked


def check_openai_stream() -> tuple[int, int]:
    return _check_structures(), _behavior_checks()


def main() -> int:
    try:
        structures, behaviors = check_openai_stream()
    except ValueError as error:
        print(f"OpenAI 流状态机核对失败，{error}", file=sys.stderr)
        return 2
    print(f"OpenAI 流状态机一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
