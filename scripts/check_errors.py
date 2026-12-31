#!/usr/bin/env python3
"""核对模型错误的溢出分类、重试提示、凭据脱敏与传输诊断边界。

errors.py 是可信 provider 错误边界：只有精确的 OpenAI code、有界 llama.cpp /
LiteLLM 文本与 Anthropic 带数字的 prompt 拒绝才算上下文溢出；配额耗尽不可重试，
未知 429 保持未知；provider code 经 `redact_secrets` 校验，任何会被脱敏改写的
值都不能进入 `ModelErrorInfo`、`session/error` 或 `model_error` 记录；传输诊断只
输出固定标签与白名单 errno。任一放宽都会把普通失败误判为可恢复溢出，或把供应商
原文与凭据带进诊断，因此静态固定，并直接构造错误载荷、真实回合与异常链，对照
溢出、重试、脱敏与诊断的实际判定。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

import errno
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/errors.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.agent import N_SESSION_ERROR, TurnRunner  # noqa: E402
from boss_harness.models.errors import (  # noqa: E402
    _error_payload,
    _is_overflow_source,
    _is_zhipu_usage_limit,
    _llama_context_exhausted,
    _litellm_context_window_exceeded,
    _proxy_body_too_large,
    _retryable_hint,
    _safe_provider_code,
    _transport_diagnostics,
    _valid_source,
    anthropic_error_info,
    error_category,
    failure_message,
    openai_error_info,
    transport_diagnostic,
)
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import ModelErrorInfo, StreamEvent  # noqa: E402
from boss_harness.session import SessionStore  # noqa: E402

CONSTANT_FRAGMENTS = (
    r'_PROVIDER_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")',
    '_QUOTA_CODES = frozenset({"insufficient_quota", "billing_hard_limit_reached", "billing_error",',
    '"usage_limit_error", "credits_exhausted"})',
    '_TRANSIENT_CODES = frozenset({"rate_limit_exceeded", "rate_limit_error", "server_error",',
    '"service_unavailable_error", "overloaded_error"})',
    "_TRANSIENT_STATUSES = frozenset({408, 409, 500, 502, 503, 504})",
    "_MAX_LITELLM_ERROR_MESSAGE = 2048\n",
    "_MAX_PROXY_ERROR_MESSAGE = 512\n",
    r'r"prompt is too long:\s*([0-9]+) tokens\s*>\s*([0-9]+) maximum\.?"',
    r'r"context size has been exceeded\.?"',
    r'r"^litellm\.ContextWindowExceededError:.*?Context Window exceeded for given call\."',
    r'r".*?(?<![A-Za-z0-9_])Max Input Tokens=([0-9]{1,12}),\s*Got=([0-9]{1,12})(?![A-Za-z0-9_])"',
    r'r"(?:request body|payload) too large\.?"',
)
PAYLOAD_FRAGMENTS = (
    'nested = _field(value, "error")',
    "return nested if nested is not None else value",
)
TRANSPORT_FRAGMENTS = (
    'for name in ("httpx", "httpx2"):',
    "classes.append(module.TransportError)",
    "if exc.name != name:",
    "SDK_TRANSPORT_ERRORS = _sdk_transport_errors()",
    "while current is not None and len(visited) < 8:",
    "for exception_type in type(current).__mro__:",
    "mapped = _TRANSPORT_CAUSE_BY_TYPE.get(exception_type.__name__)",
    "if code is None and isinstance(current, OSError):",
    "if isinstance(current, socket.gaierror):",
    "code = _TRANSPORT_SOCKET_CODES.get(error_number)",
    "error_name = errno.errorcode.get(error_number)",
    "if error_name in _TRANSPORT_ERRNO_CODES:",
    "linked = current.__cause__",
    "if linked is None and not current.__suppress_context__:",
    "linked = current.__context__",
    'cause = "unknown"',
    'return f"{label}（{info.transport_code}）"',
)
SOURCE_FRAGMENTS = (
    "def _valid_source(source: str, status_code: int | None) -> bool:",
    'if source == "http_error":',
    "return type(status_code) is int and 100 <= status_code <= 599",
    'if source == "stream_error":',
    "return status_code is None or (type(status_code) is int and status_code == 200)",
    'if source == "transport_error":',
    "return status_code is None",
)
CODE_FRAGMENTS = (
    "from boss_harness.models.secret import redact_secrets",
    "def _safe_provider_code(error: object) -> str | None:",
    'for field in ("code", "type"):',
    'if field == "code" and type(value) is int and value == 1308:',
    "value = str(value)",
    "if type(value) is not str:",
    "if redact_secrets(value) != value:",
    "return None",
    "if _PROVIDER_CODE.fullmatch(value):",
    "return value",
    "def _is_zhipu_usage_limit(error: object) -> bool:",
    'return (type(code) is str and code == "1308") or (type(code) is int and code == 1308)',
)
RETRY_FRAGMENTS = (
    "def _retryable_hint(error: object, status_code: int | None) -> bool | None:",
    "if _is_zhipu_usage_limit(error) or codes & _QUOTA_CODES:\n        return False",
    "if codes & _TRANSIENT_CODES or status_code in _TRANSIENT_STATUSES:\n        return True",
    "if status_code in {400, 401, 403}:\n        return False",
)
OVERFLOW_SOURCE_FRAGMENTS = (
    "def _is_overflow_source(source: str, status_code: int | None) -> bool:",
    "return type(status_code) is int and status_code == 400",
    'return source == "stream_error" and (status_code is None or status_code == 200)',
)
LLAMA_FRAGMENTS = (
    "def _llama_context_exhausted(error: object) -> bool:",
    "return (type(message) is str and len(message) <= 512\n",
    "            and _LLAMA_CONTEXT_EXHAUSTED.fullmatch(message.strip()) is not None)",
)
LITELLM_FRAGMENTS = (
    "def _litellm_context_window_exceeded(error: object) -> bool:",
    "if type(message) is not str or len(message) > _MAX_LITELLM_ERROR_MESSAGE:",
    "match = _LITELLM_CONTEXT_WINDOW.search(message)",
    "maximum, received = map(int, match.groups())",
    "return maximum > 0 and received > maximum",
)
PROXY_FRAGMENTS = (
    "def _proxy_body_too_large(error: object, *, source: str, status_code: int | None) -> bool:",
    'if source != "http_error" or status_code != 413:',
    "and _PROXY_BODY_TOO_LARGE.fullmatch(message.strip()) is not None)",
)
OPENAI_FRAGMENTS = (
    "def openai_error_info(error: object, *, source: ErrorSource,",
    'structured_overflow = type(raw_code) is str and raw_code == "context_length_exceeded"',
    "text_overflow = status_code in {400, 200} and _llama_context_exhausted(error)",
    'litellm_overflow = (source == "http_error" and status_code == 400',
    "proxy_body_overflow = _proxy_body_too_large(error, source=source, status_code=status_code)",
    "_is_overflow_source(source, status_code)",
    "and (structured_overflow or text_overflow or litellm_overflow)",
    ") or proxy_body_overflow",
    'code="CONTEXT_OVERFLOW" if overflow else None,',
    'transport_error) if source == "transport_error" else (None, None)',
    "retryable=retryable if retryable is not None else _retryable_hint(error, status_code)",
)
ANTHROPIC_FRAGMENTS = (
    "_ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES = _TRANSIENT_STATUSES | {529}",
    "ANTHROPIC_RETRYABLE_STATUSES = _ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES | {429}",
    "RETRYABLE_STATUSES = ANTHROPIC_RETRYABLE_STATUSES",
    "def anthropic_error_info(error: object, *, source: ErrorSource,",
    'and _field(payload, "type") == "invalid_request_error"',
    "and type(message) is str and len(message) <= 512):",
    "match = _ANTHROPIC_PROMPT_LIMIT.fullmatch(message.strip())",
    "actual, limit = map(int, match.groups())",
    "overflow = overflow or (limit > 0 and actual > limit)",
    "else _anthropic_retryable_hint(error, status_code)",
)
ANTHROPIC_RETRY_FRAGMENTS = (
    "def _anthropic_retryable_hint(error: object, status_code: int | None) -> bool | None:",
    "hint = _retryable_hint(error, status_code)",
    "if hint is None and status_code in _ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES:\n        return True",
    "return hint",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "仅在 OpenAI 可信错误字段精确返回 `context_length_exceeded`"),
    (TECHNICAL_REFERENCE, "裸 HTTP 413、其他 413 消息、输出 `length`、限流、认证、连接错误、任意其他错误文字或超窗 usage 均不触发此恢复"),
    (TECHNICAL_REFERENCE, "错误记录不包含响应正文、请求、响应头或凭据"),
    (TECHNICAL_REFERENCE, "经过字符集与长度筛选且不会被凭据脱敏改写的 provider code"),
    (TECHNICAL_REFERENCE, "只有已知的临时限流/服务端错误才标记可重试，含义不明的 HTTP 429 保持未知"),
)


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


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"模型错误分类行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _chained(inner: BaseException) -> BaseException:
    outer = RuntimeError("outer")
    outer.__cause__ = inner
    return outer


def _suppressed(inner: BaseException) -> BaseException:
    outer = RuntimeError("outer")
    outer.__context__ = inner
    outer.__suppress_context__ = True
    return outer


def _deep_chain(depth: int) -> BaseException:
    error: BaseException = RuntimeError("leaf")
    for _ in range(depth - 1):
        error = _chained(error)
    return error


def _behavior_checks() -> int:
    checked = 0
    # 来源校验：HTTP 需 100–599 整数，流错误只允许缺失或 200，传输错误不得带状态码。
    for source, status, expected in (
        ("http_error", 400, True),
        ("http_error", 100, True),
        ("http_error", 599, True),
        ("http_error", 99, False),
        ("http_error", 600, False),
        ("http_error", None, False),
        ("http_error", "400", False),
        ("http_error", True, False),
        ("stream_error", None, True),
        ("stream_error", 200, True),
        ("stream_error", 201, False),
        ("transport_error", None, True),
        ("transport_error", 400, False),
        ("other", 400, False),
    ):
        checked += _expect_value(_valid_source(source, status), expected,
                                 f"来源 {source}/{status!r}")

    # provider code：code / type 依次取第一个白名单值，智谱整数 1308 单独放行。
    checked += _expect_value(_safe_provider_code({"code": "context_length_exceeded"}),
                             "context_length_exceeded", "provider code")
    checked += _expect_value(_safe_provider_code({"type": "rate_limit_error"}),
                             "rate_limit_error", "type 回退")
    checked += _expect_value(_safe_provider_code({"code": "bad code", "type": "server_error"}),
                             "server_error", "非法 code 回退")
    checked += _expect_value(_safe_provider_code({"code": "x" * 129, "type": "server_error"}),
                             "server_error", "超长 code 回退")
    checked += _expect_value(_safe_provider_code({"code": ".bad", "type": "server_error"}),
                             "server_error", "首字符非法回退")
    checked += _expect_value(_safe_provider_code({"code": 1308}), "1308", "智谱整数 code")
    checked += _expect_value(_safe_provider_code({"code": 1309}), None, "其他整数 code")
    checked += _expect_value(_safe_provider_code({"code": True}), None, "布尔 code")
    checked += _expect_value(_safe_provider_code({"error": {"code": "insufficient_quota"}}),
                             "insufficient_quota", "嵌套 error")
    checked += _expect_value(_safe_provider_code(SimpleNamespace(code="server_error")),
                             "server_error", "属性载荷")

    # 智谱 1308：字符串或整数且不夹带空白，浮点不算。
    for payload, expected in (
        ({"code": "1308"}, True),
        ({"code": 1308}, True),
        ({"code": "1308 "}, False),
        ({"code": 1308.0}, False),
        ({"error": {"code": 1308}}, True),
    ):
        checked += _expect_value(_is_zhipu_usage_limit(payload), expected,
                                 f"智谱配额 {payload!r}")

    # 重试提示：配额优先于临时错误，已知临时状态可重试，400/401/403 拒绝，裸 429/529 未知。
    for payload, status, expected in (
        ({"code": "insufficient_quota"}, 500, False),
        ({"code": 1308}, 500, False),
        ({"code": "server_error"}, 400, True),
        ({}, 500, True),
        ({}, 401, False),
        ({}, 403, False),
        ({}, 429, None),
        ({}, 529, None),
        ({}, 404, None),
        ({"code": "insufficient_quota", "type": "server_error"}, 500, False),
    ):
        checked += _expect_value(_retryable_hint(payload, status), expected,
                                 f"重试提示 {payload!r}/{status}")

    # 溢出来源：HTTP 仅 400，流错误缺失或 200，传输错误永不。
    for source, status, expected in (
        ("http_error", 400, True),
        ("http_error", 401, False),
        ("http_error", None, False),
        ("stream_error", None, True),
        ("stream_error", 200, True),
        ("stream_error", 201, False),
        ("transport_error", None, False),
    ):
        checked += _expect_value(_is_overflow_source(source, status), expected,
                                 f"溢出来源 {source}/{status!r}")

    # llama 文本：去掉首尾空白后完整匹配，限 512 字符且必须有界。
    for payload, expected in (
        ({"message": "Context size has been exceeded."}, True),
        ({"message": "  context size has been exceeded  "}, True),
        ({"message": "context size has been exceeded twice"}, False),
        ({"message": "context size has been exceeded." + " " * 490}, False),
        ({"message": 1}, False),
        ({"error": {"message": "context size has been exceeded"}}, True),
    ):
        checked += _expect_value(_llama_context_exhausted(payload), expected,
                                 f"llama 溢出 {payload!r}")

    # LiteLLM：长度上限、跨行匹配、最大值为正且收到值更大。
    litellm = ("litellm.ContextWindowExceededError: boom Context Window exceeded for given "
               "call. Max Input Tokens=8192, Got=9000")
    for message, expected in (
        (litellm, True),
        (litellm.replace("Got=9000", "Got=8192"), False),
        (litellm.replace("Tokens=8192", "Tokens=0").replace("Got=9000", "Got=1"), False),
        (litellm.replace(" Max Input", "\nMax Input"), True),
        (litellm.replace("Tokens=8192", "Tokens=1234567890123"), False),
        ("x" * 2049 + litellm, False),
        # 词边界固定 ASCII：Unicode 16.0 新增数字在 3.14 属于 \w，旧 \b 会吞掉
        # 「Max」前的边界；新断言在新增数字与中文前都成立，溢出判定一致。
        (litellm.replace(" Max Input", " \U00010D44Max Input"), True),
        (litellm.replace(" Max Input", " 中文Max Input"), True),
    ):
        checked += _expect_value(_litellm_context_window_exceeded({"message": message}),
                                 expected, f"LiteLLM {message[:24]!r}")

    # 代理 413：仅 HTTP 413、完整匹配且不超过 512 字符。
    for payload, source, status, expected in (
        ({"message": "request body too large"}, "http_error", 413, True),
        ({"message": "Payload too large."}, "http_error", 413, True),
        ({"message": "  request body too large  "}, "http_error", 413, True),
        ({"message": "request body too large"}, "stream_error", 413, False),
        ({"message": "request body too large"}, "http_error", 400, False),
        ({"message": "request body too large now"}, "http_error", 413, False),
        ({"message": "request body too large" + "!" * 500}, "http_error", 413, False),
    ):
        checked += _expect_value(
            _proxy_body_too_large(payload, source=source, status_code=status), expected,
            f"代理 413 {payload!r}/{source}/{status}")

    # OpenAI 组合：结构化 / llama / LiteLLM / 代理 413，显式 retryable 覆盖提示。
    checked += _expect_value(openai_error_info({}, source="http_error"), None, "无状态码")
    checked += _expect_value(
        openai_error_info({}, source="transport_error", status_code=400), None,
        "传输带状态码")
    checked += _expect_value(
        openai_error_info({}, source="http_error", status_code=529).retryable, None,
        "OpenAI 529 保持未知")
    structured = openai_error_info({"code": "context_length_exceeded"},
                                   source="http_error", status_code=400)
    checked += _expect_value(
        (structured.provider, structured.source, structured.code, structured.status_code,
         structured.retryable),
        ("openai", "http_error", "CONTEXT_OVERFLOW", 400, False), "结构化溢出")
    checked += _expect_value(
        openai_error_info({"code": "context_length_exceeded"}, source="stream_error",
                          status_code=200).code, "CONTEXT_OVERFLOW", "流式结构化溢出")
    checked += _expect_value(
        openai_error_info({"code": "invalid_request_error"}, source="http_error",
                          status_code=400).code, None, "普通 400")
    checked += _expect_value(
        openai_error_info({"message": "context size has been exceeded"}, source="http_error",
                          status_code=400).code, "CONTEXT_OVERFLOW", "llama 文本溢出")
    checked += _expect_value(
        openai_error_info({"message": "context size has been exceeded"}, source="http_error",
                          status_code=500).code, None, "llama 仅 400")
    checked += _expect_value(
        openai_error_info({"message": litellm}, source="http_error", status_code=400).code,
        "CONTEXT_OVERFLOW", "LiteLLM 溢出")
    checked += _expect_value(
        openai_error_info({"message": litellm}, source="stream_error", status_code=200).code,
        None, "LiteLLM 仅 HTTP")
    checked += _expect_value(
        openai_error_info({"message": "payload too large"}, source="http_error",
                          status_code=413).code, "CONTEXT_OVERFLOW", "代理 413 溢出")
    checked += _expect_value(
        openai_error_info({"code": "insufficient_quota"}, source="http_error",
                          status_code=500, retryable=True).retryable, True, "显式放行重试")
    checked += _expect_value(
        openai_error_info({"code": "server_error"}, source="http_error",
                          status_code=500, retryable=False).retryable, False, "显式禁止重试")
    refused = openai_error_info({}, source="transport_error",
                                transport_error=ConnectionRefusedError(errno.ECONNREFUSED, "x"))
    checked += _expect_value((refused.transport_cause, refused.transport_code),
                             ("connect_error", "ECONNREFUSED"), "OpenAI 传输诊断")
    checked += _expect_value(transport_diagnostic(refused),
                             "连接建立失败（ECONNREFUSED）", "固定诊断文案")
    checked += _expect_value(
        openai_error_info({}, source="transport_error").transport_cause, None, "无传输异常")

    # Anthropic 组合：仅 invalid_request_error 的数字 prompt 拒绝算溢出，代理 413 同样生效。
    prompt = "prompt is too long: 210000 tokens > 200000 maximum."
    info = anthropic_error_info({"type": "invalid_request_error", "message": prompt},
                                source="http_error", status_code=400)
    checked += _expect_value(
        (info.provider, info.code, info.status_code, info.retryable),
        ("anthropic", "CONTEXT_OVERFLOW", 400, False), "Anthropic 溢出")
    checked += _expect_value(
        anthropic_error_info(
            {"type": "invalid_request_error",
             "message": "prompt is too long: 200000 tokens > 200000 maximum"},
            source="http_error", status_code=400).code, None, "达到上限不放行")
    checked += _expect_value(
        anthropic_error_info(
            {"type": "invalid_request_error",
             "message": "prompt is too long: 1 tokens > 0 maximum"},
            source="http_error", status_code=400).code, None, "零上限不放行")
    checked += _expect_value(
        anthropic_error_info({"type": "rate_limit_error", "message": prompt},
                             source="http_error", status_code=400).code, None, "类型不符")
    checked += _expect_value(
        anthropic_error_info({"type": "invalid_request_error", "message": prompt + " " * 500},
                             source="http_error", status_code=400).code, None, "超长消息")
    checked += _expect_value(
        anthropic_error_info({"message": "request body too large"}, source="http_error",
                             status_code=413).code, "CONTEXT_OVERFLOW", "Anthropic 代理 413")
    checked += _expect_value(
        anthropic_error_info({"type": "invalid_request_error", "message": prompt},
                             source="stream_error", status_code=None).code,
        "CONTEXT_OVERFLOW", "流式 Anthropic 溢出")
    checked += _expect_value(
        anthropic_error_info({"type": "invalid_request_error", "message": prompt},
                             source="http_error", status_code=400, retryable=True).retryable,
        True, "Anthropic 显式重试")
    for status, expected in (
        (408, True), (409, True), (429, None), (500, True), (502, True),
        (503, True), (504, True), (529, True), (400, False), (401, False),
        (403, False), (404, None),
    ):
        checked += _expect_value(
            anthropic_error_info({}, source="http_error", status_code=status).retryable,
            expected, f"Anthropic {status} 重试分级")
    checked += _expect_value(
        anthropic_error_info({"type": "rate_limit_error"}, source="http_error",
                             status_code=429).retryable,
        True, "Anthropic 429 已知限流码可重试")
    checked += _expect_value(
        anthropic_error_info({}, source="http_error", status_code=529,
                             retryable=False).retryable,
        False, "Anthropic 529 显式禁止重试")
    checked += _expect_value(
        anthropic_error_info({"code": "insufficient_quota"}, source="http_error",
                             status_code=529).retryable,
        False, "Anthropic 529 配额错误优先")
    reset = anthropic_error_info({}, source="transport_error",
                                 transport_error=ConnectionResetError(errno.ECONNRESET, "x"))
    checked += _expect_value((reset.transport_cause, reset.transport_code),
                             ("connection_error", "ECONNRESET"), "Anthropic 传输诊断")

    # 传输链：类型映射、白名单 errno、DNS 独立命名空间、因果链与抑制上下文。
    checked += _expect_value(_transport_diagnostics(None), (None, None), "无异常")
    checked += _expect_value(
        _transport_diagnostics(ConnectionRefusedError(errno.ECONNREFUSED, "x")),
        ("connect_error", "ECONNREFUSED"), "连接拒绝")
    checked += _expect_value(_transport_diagnostics(OSError(errno.ENOENT, "x")),
                             ("os_error", None), "非白名单 errno")
    checked += _expect_value(
        _transport_diagnostics(socket.gaierror(socket.EAI_NONAME, "x")),
        ("dns_error", "EAI_NONAME"), "DNS 命名空间")
    inner = ConnectionResetError(errno.ECONNRESET, "reset")
    checked += _expect_value(_transport_diagnostics(_chained(inner)),
                             ("connection_error", "ECONNRESET"), "因果链")
    checked += _expect_value(_transport_diagnostics(_suppressed(inner)), (None, None),
                             "抑制上下文")
    checked += _expect_value(_transport_diagnostics(_deep_chain(9)), ("unknown", None),
                             "过深因果链")
    looped = RuntimeError("loop")
    looped.__cause__ = looped
    checked += _expect_value(_transport_diagnostics(looped), (None, None), "自引用因果链")

    # 固定诊断：未知与缺失不输出成因，已知成因使用固定中文标签。
    checked += _expect_value(
        transport_diagnostic(ModelErrorInfo(provider="openai", source="transport_error")),
        None, "无诊断")
    checked += _expect_value(
        transport_diagnostic(ModelErrorInfo(provider="openai", source="transport_error",
                                            transport_cause="unknown")),
        "传输原因未识别", "未知诊断")
    checked += _expect_value(
        transport_diagnostic(ModelErrorInfo(provider="openai", source="transport_error",
                                            transport_cause="timeout")),
        "传输超时", "超时诊断")
    return checked


def _payload_checks() -> int:
    # 载荷投影：只有 error 为 None 时回退外层；假值与非字典载体都原样保留。
    checked = _expect_value(_error_payload({"error": {"code": "x"}}), {"code": "x"}, "嵌套字典")
    checked += _expect_value(
        _error_payload(SimpleNamespace(error=SimpleNamespace(code="x"))).code, "x", "嵌套对象")
    checked += _expect_value(_error_payload({"code": "x"}), {"code": "x"}, "扁平字典")
    flat = {"error": None, "code": "c"}
    checked += _expect_value(_error_payload(flat) is flat, True, "None 回退外层")
    checked += _expect_value(_error_payload({"error": 0}), 0, "零载荷")
    checked += _expect_value(_error_payload({"error": ""}), "", "空串载荷")
    checked += _expect_value((_error_payload("boom"), _error_payload(5), _error_payload(None)),
                             ("boom", 5, None), "标量与 None")
    return checked


class _ErrorProvider:
    id = "openai"

    def __init__(self, error: str, error_info: ModelErrorInfo | None) -> None:
        self.error = error
        self.error_info = error_info
        self.calls = 0

    def stream(self, request):
        self.calls += 1
        yield StreamEvent(type="start")
        yield StreamEvent(type="error", error=self.error, error_info=self.error_info)


def _run_error_turn(error: str, error_info: ModelErrorInfo | None):
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("模型错误脱敏回归")["id"]
        notifications: list[tuple[str, dict | None]] = []
        provider = _ErrorProvider(error, error_info)
        runner = TurnRunner(
            sessions=store,
            tool_bridge=SimpleNamespace(cancel_event=None),
            handlers={},
            provider=provider,
            config=ModelConfig(provider="openai", model="probe"),
            notify=lambda method, params=None: notifications.append((method, params)),
            max_model_requests=1,
        )
        runner.turn_id = "turn-provider-code"
        store.record_turn(thread_id, "turn-provider-code", "running")
        runner.append_user(thread_id, "probe")
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
        raw_log = store.path_for(thread_id).read_text(encoding="utf-8")
        return status, provider.calls, notifications, entries, raw_log


def _provider_code_checks() -> int:
    token = "abc" + "defgh"
    bearer = f"Bearer {token}"
    json_credentials = json.dumps(
        {"authorization": bearer, "api_key": token},
        ensure_ascii=False, separators=(",", ":"))
    sensitive_values = (
        ("Bearer 头", bearer),
        ("JSON 授权对象", json_credentials),
        ("JSON 授权字符串", f'{{"Authorization":"Bearer {token}"}}'),
        ("sk 前缀", "sk-" + "a" * 12),
        ("GitHub 前缀", "ghp_" + "b" * 36),
        ("AWS 前缀", "AKIA" + "A" * 16),
        ("JWT", "eyJ" + "a" * 8 + "." + "b" * 8 + "." + "c" * 4),
        ("赋值式凭据", "api_key:" + token),
    )
    checked = 0
    for label, value in sensitive_values:
        checked += _expect_value(_safe_provider_code({"code": value}), None, f"拒绝{label}")
        checked += _expect_value(
            _safe_provider_code({"code": value, "type": "rate_limit_error"}), None,
            f"{label} 命中后不回退 type")
    checked += _expect_value(
        _safe_provider_code({"type": bearer}), None, "type 字段的 Bearer 凭据同样拒绝")

    safe_values = (
        ("最短合法 code", "x"),
        ("合法短数字 code", "1308"),
        ("合法分类 code", "rate_limit_error"),
        ("合法点号 code", "error.code"),
        ("128 字符合法 code", "e" * 128),
    )
    for label, value in safe_values:
        checked += _expect_value(_safe_provider_code({"code": value}), value, label)
    checked += _expect_value(
        _safe_provider_code({"code": "bad code", "type": "server_error"}),
        "server_error", "非凭据非法 code 仍回退 type")

    at_redaction_threshold = "sk-" + "a" * 6
    checked += _expect_value(
        _safe_provider_code({"code": "sk-" + "a" * 5}), "sk-" + "a" * 5,
        "脱敏长度阈值以下的短代码保留")
    checked += _expect_value(
        _safe_provider_code({"code": at_redaction_threshold}), None,
        "脱敏长度阈值恰好命中的代码拒绝")
    checked += _expect_value(
        _safe_provider_code({"code": "e" * 129}), None,
        "129 字符 provider code 拒绝")
    checked += _expect_value(
        _safe_provider_code({"code": "sk-" + "a" * 125}), None,
        "128 字符敏感 provider code 拒绝")
    return checked


def _error_pipeline_checks() -> int:
    token = "abc" + "defgh"
    sensitive_code = "sk-" + "a" * 24
    sensitive_json = json.dumps({
        "error": {
            "type": "rate_limit_error",
            "code": sensitive_code,
            "message": f"rejected Authorization: Bearer {token}",
        },
    }).encode("utf-8")
    sensitive_info = openai_error_info(
        json.loads(sensitive_json), source="http_error", status_code=429)
    if sensitive_info is None:
        raise ValueError("模型错误分类行为变化：真实 JSON 错误未构造出 ModelErrorInfo")
    checked = _expect_value(
        (sensitive_info.provider, sensitive_info.source, sensitive_info.code,
         sensitive_info.provider_code, sensitive_info.status_code, sensitive_info.retryable),
        ("openai", "http_error", None, None, 429, True),
        "真实 JSON 错误构造的 ModelErrorInfo 不保留敏感 provider_code")
    status, calls, notifications, entries, raw_log = _run_error_turn(
        f"接口错误 429：Authorization: Bearer {token}", sensitive_info)
    session_errors = [params for method, params in notifications if method == N_SESSION_ERROR]
    checked += _expect_value(
        (status, calls, len(session_errors)),
        ("error", 1, 1), "敏感错误端到端回合终态")
    notice = session_errors[0] if session_errors else {}
    checked += _expect_value(
        (notice.get("message"), notice.get("errorInfo")),
        ("接口错误 429：Authorization: Bearer <redacted>",
         {"provider": "openai", "source": "http_error",
          "statusCode": 429, "retryable": True}),
        "session/error 不暴露凭据且省略敏感 providerCode")
    model_errors = [entry["payload"] for entry in entries if entry.get("type") == "model_error"]
    checked += _expect_value(len(model_errors), 1, "敏感错误持久化单条 model_error")
    payload = model_errors[0] if model_errors else {}
    error_info = payload.get("errorInfo") or {}
    checked += _expect_value(
        (payload.get("message"), error_info.get("provider_code"),
         error_info.get("status_code"), error_info.get("retryable")),
        ("接口错误 429：Authorization: Bearer <redacted>", None, 429, True),
        "model_error 保留现有信息结构且不含敏感 provider_code")
    checked += _expect_value(
        (sensitive_code in raw_log, token in raw_log, "<redacted>" in raw_log),
        (False, False, True), "会话日志不落敏感 code 与 Bearer")

    safe_json = json.dumps({
        "error": {
            "type": "invalid_request_error",
            "code": "rate_limit_exceeded",
            "message": "normal limit",
        },
    }).encode("utf-8")
    safe_info = openai_error_info(
        json.loads(safe_json), source="http_error", status_code=429)
    status, calls, notifications, entries, raw_log = _run_error_turn(
        "接口错误 429：rate_limit_exceeded", safe_info)
    session_errors = [params for method, params in notifications if method == N_SESSION_ERROR]
    checked += _expect_value(
        (status, calls, len(session_errors)),
        ("error", 1, 1), "非敏感错误端到端回合终态")
    notice = session_errors[0] if session_errors else {}
    checked += _expect_value(
        (notice.get("message"), notice.get("errorInfo")),
        ("接口错误 429：rate_limit_exceeded",
         {"provider": "openai", "source": "http_error", "providerCode": "rate_limit_exceeded",
          "statusCode": 429, "retryable": True}),
        "session/error 保留合法短 providerCode")
    payload = next((entry["payload"] for entry in entries
                    if entry.get("type") == "model_error"), {})
    error_info = payload.get("errorInfo") or {}
    checked += _expect_value(
        (payload.get("message"), error_info.get("provider_code"),
         error_info.get("status_code"), error_info.get("retryable"),
         "rate_limit_exceeded" in raw_log),
        ("接口错误 429：rate_limit_exceeded", "rate_limit_exceeded", 429, True, True),
        "model_error 保留合法 provider_code 与分类")

    anthropic_body = json.loads(json.dumps({
        "type": "error",
        "error": {"type": "rate_limit_error", "code": "sk-" + "b" * 24, "message": "limited"},
    }))
    anthropic_info = anthropic_error_info(
        anthropic_body, source="http_error", status_code=429)
    checked += _expect_value(
        (anthropic_info.provider, anthropic_info.provider_code, anthropic_info.retryable),
        ("anthropic", None, True), "Anthropic 同样过滤敏感 provider_code 并保留分类")
    return checked


FAILURE_FRAGMENTS = (
    '"quota": "模型配额已用尽，请检查账单或更换模型",',
    '"rate_limit": "模型请求被限流，稍后自动重试",',
    '"transient": "模型服务暂时不可用，稍后自动重试",',
    '"auth": "模型服务认证失败，请检查凭据或权限",',
    '"overflow": "模型上下文窗口已超出",',
    'def error_category(info: ModelErrorInfo | None) -> str | None:',
    'def failure_message(info: ModelErrorInfo | None, *, fallback: str = "模型请求失败") -> str:',
)


def _failure_message_checks() -> int:
    checked = 0
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="anthropic", source="http_error",
                                      provider_code="insufficient_quota",
                                      status_code=429, retryable=True)),
        "quota", "配额分类优先于限流与重试",
    )
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="anthropic", source="http_error",
                                      provider_code="rate_limit_error",
                                      status_code=500, retryable=True)),
        "rate_limit", "显式限流分类优先于瞬时",
    )
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="openai", source="http_error",
                                      status_code=429, retryable=None)),
        "rate_limit", "429 分类保持限流",
    )
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="openai", source="http_error",
                                      status_code=500, retryable=True)),
        "transient", "可重试瞬时分类",
    )
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="openai", source="http_error",
                                      status_code=401, retryable=False)),
        "auth", "认证分类",
    )
    checked += _expect_value(
        error_category(ModelErrorInfo(provider="anthropic", source="stream_error",
                                      code="CONTEXT_OVERFLOW", status_code=200)),
        "overflow", "溢出分类优先",
    )
    checked += _expect_value(
        error_category(None), None, "空诊断无分类",
    )
    cases = (
        (ModelErrorInfo(provider="anthropic", source="http_error",
                        provider_code="insufficient_quota", status_code=429,
                        retryable=True),
         "模型配额已用尽，请检查账单或更换模型"),
        (ModelErrorInfo(provider="anthropic", source="http_error",
                        provider_code="rate_limit_error", status_code=429,
                        retryable=True),
         "模型请求被限流，稍后自动重试"),
        (ModelErrorInfo(provider="openai", source="http_error",
                        provider_code="server_error", status_code=500,
                        retryable=True),
         "模型服务暂时不可用，稍后自动重试"),
        (ModelErrorInfo(provider="openai", source="http_error",
                        status_code=403, retryable=False),
         "模型服务认证失败，请检查凭据或权限"),
        (ModelErrorInfo(provider="anthropic", source="stream_error",
                        code="CONTEXT_OVERFLOW", status_code=200),
         "模型上下文窗口已超出"),
        (ModelErrorInfo(provider="openai", source="transport_error", status_code=None),
         "模型连接失败"),
        (ModelErrorInfo(provider="anthropic", source="http_error",
                        status_code=529, retryable=None),
         "接口错误 529"),
        (ModelErrorInfo(provider="openai", source="stream_error", status_code=200),
         "模型流返回错误"),
    )
    for info, expected in cases:
        checked += _expect_value(failure_message(info), expected, f"固定失败文案 {expected}")
        checked += _expect_value(
            "sk-secret-upstream" in failure_message(info), False, "固定文案不含上游原文")
    checked += _expect_value(failure_message(None), "模型请求失败", "空诊断回退")
    checked += _expect_value(
        failure_message(None, fallback="模型流处理异常"), "模型流处理异常", "自定义回退")
    return checked


def check_errors() -> int:
    module = _read(MODULE)
    checked = _expect(CONSTANT_FRAGMENTS, module, MODULE)
    checked += _expect(PAYLOAD_FRAGMENTS, module, MODULE)
    checked += _expect(TRANSPORT_FRAGMENTS, module, MODULE)
    checked += _expect(SOURCE_FRAGMENTS, module, MODULE)
    checked += _expect(CODE_FRAGMENTS, module, MODULE)
    checked += _expect(RETRY_FRAGMENTS, module, MODULE)
    checked += _expect(OVERFLOW_SOURCE_FRAGMENTS, module, MODULE)
    checked += _expect(LLAMA_FRAGMENTS, module, MODULE)
    checked += _expect(LITELLM_FRAGMENTS, module, MODULE)
    checked += _expect(PROXY_FRAGMENTS, module, MODULE)
    checked += _expect(OPENAI_FRAGMENTS, module, MODULE)
    checked += _expect(ANTHROPIC_FRAGMENTS, module, MODULE)
    checked += _expect(ANTHROPIC_RETRY_FRAGMENTS, module, MODULE)
    checked += _expect(FAILURE_FRAGMENTS, module, MODULE)
    # provider code：1308 整数规范化 → 脱敏拒绝 → 字符集与长度白名单。
    checked += _ordered(
        (
            "def _safe_provider_code(error: object) -> str | None:",
            'if field == "code" and type(value) is int and value == 1308:',
            "            value = str(value)",
            "        if type(value) is not str:",
            "        if redact_secrets(value) != value:",
            "            return None",
            "        if _PROVIDER_CODE.fullmatch(value):",
            "            return value",
        ),
        module,
        MODULE,
    )
    # 传输链：逐层身份去重 → 类型映射 → 白名单 errno → 因果链。
    checked += _ordered(
        (
            "if identity in visited:",
            "mapped = _TRANSPORT_CAUSE_BY_TYPE.get(exception_type.__name__)",
            "if error_name in _TRANSPORT_ERRNO_CODES:",
            "linked = current.__cause__",
        ),
        module,
        MODULE,
    )
    # LiteLLM：长度上限 → 匹配 → 数字比较。
    checked += _ordered(
        (
            "if type(message) is not str or len(message) > _MAX_LITELLM_ERROR_MESSAGE:",
            "match = _LITELLM_CONTEXT_WINDOW.search(message)",
            "maximum, received = map(int, match.groups())",
            "return maximum > 0 and received > maximum",
        ),
        module,
        MODULE,
    )
    # OpenAI 溢出：结构化 → llama → LiteLLM → 代理 413 → 组合。
    checked += _ordered(
        (
            "structured_overflow = type(raw_code) is str",
            "text_overflow = status_code in {400, 200}",
            "litellm_overflow = (source ==",
            "proxy_body_overflow = _proxy_body_too_large(",
            "and (structured_overflow or text_overflow or litellm_overflow)",
        ),
        module,
        MODULE,
    )
    # Anthropic 溢出：类型精确 → 有界文本 → 完整匹配 → 数字比较。
    checked += _ordered(
        (
            'and _field(payload, "type") == "invalid_request_error"',
            "and type(message) is str and len(message) <= 512):",
            "match = _ANTHROPIC_PROMPT_LIMIT.fullmatch(message.strip())",
            "overflow = overflow or (limit > 0 and actual > limit)",
        ),
        module,
        MODULE,
    )
    # 反向断言：精确匹配、有界 413 与不泄露原文。
    if "isinstance(raw_code, str)" in module:
        raise ValueError(f"{MODULE} 的结构化溢出必须使用精确类型判定")
    if "_LLAMA_CONTEXT_EXHAUSTED.search(" in module:
        raise ValueError(f"{MODULE} 的 llama 文本必须完整匹配")
    if "_ANTHROPIC_PROMPT_LIMIT.search(" in module:
        raise ValueError(f"{MODULE} 的 Anthropic 文本必须完整匹配")
    if "status_code != 413" not in module:
        raise ValueError(f"{MODULE} 的代理 413 分类必须锁定状态码")
    if "str(error)" in module or "repr(error)" in module:
        raise ValueError(f"{MODULE} 不得把异常原文写入诊断")
    if "if redact_secrets(value) != value:\n            return None" not in module:
        raise ValueError(f"{MODULE} 的 provider code 命中脱敏后必须返回 None")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    total = (checked + 1 + _behavior_checks() + _payload_checks()
             + _provider_code_checks() + _error_pipeline_checks()
             + _failure_message_checks())
    reference = _read(TECHNICAL_REFERENCE)
    if f"且正常值不变（{total} 项）。" not in reference:
        raise ValueError(
            f"{TECHNICAL_REFERENCE} 的模型错误检查计数应为「{total} 项」")
    return total


def main() -> int:
    try:
        checked = check_errors()
    except (ValueError, OSError) as error:
        print(f"模型错误分类核对失败，{error}", file=sys.stderr)
        return 2
    print(f"模型错误分类一致：{checked} 项溢出、重试与传输校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
