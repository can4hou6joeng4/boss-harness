"""Conservative overflow classification at the trusted provider error boundary.

Pi d5b3de22d0e24a3e9c38a9410d3329b099717283 ai/utils/overflow separates overflow
from transient retries. This adapter accepts only an exact OpenAI error code,
bounded provider-specific context rejections, or Anthropic's typed numeric prompt
rejection. Length stops, estimates and generic request byte limits are not overflow.
"""
from __future__ import annotations

import errno
import importlib
import re
import socket
from typing import Literal

from boss_harness.models.secret import redact_secrets
from boss_harness.models.types import ModelErrorInfo, Usage


ErrorSource = Literal["http_error", "stream_error", "transport_error"]
_PROVIDER_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_QUOTA_CODES = frozenset({"insufficient_quota", "billing_hard_limit_reached", "billing_error",
                          "usage_limit_error", "credits_exhausted"})
_TRANSIENT_CODES = frozenset({"rate_limit_exceeded", "rate_limit_error", "server_error",
                              "service_unavailable_error", "overloaded_error"})
_TRANSIENT_STATUSES = frozenset({408, 409, 500, 502, 503, 504})
#: Anthropic 对外诊断把 529 overloaded 明确标为可重试；裸 429 仍可能表示额度耗尽，
#: 诊断保持未知，但自动重试沿用包含 429 的既有状态集合。
_ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES = _TRANSIENT_STATUSES | {529}
ANTHROPIC_RETRYABLE_STATUSES = _ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES | {429}
#: 两条线路自动重试共用的唯一权威状态集合（408/409/429/500/502/503/504/529）。
#: 529 overloaded 对 OpenAI 兼容网关同样按瞬时处理；公开诊断口径不变——OpenAI 侧
#: 529 与裸 429 仍返回 retryable=None（可能只是限流或额度耗尽），仅自动重试按可重试。
RETRYABLE_STATUSES = ANTHROPIC_RETRYABLE_STATUSES
#: 停止恢复信号只用于窄门控上下文恢复，不参与错误事件的 CONTEXT_OVERFLOW 判定。
StopRecoverySignal = Literal["silent_overflow", "early_length"]
#: 与上下文校准 ``MAX_REQUEST_TOKENS`` 同界的防御性上限；用于拒绝明显不可信的合成 usage。
_MAX_STOP_TOKENS = 50_000_000
_ANTHROPIC_PROMPT_LIMIT = re.compile(
    r"prompt is too long:\s*([0-9]+) tokens\s*>\s*([0-9]+) maximum\.?",
    re.IGNORECASE,
)
_LLAMA_CONTEXT_EXHAUSTED = re.compile(r"context size has been exceeded\.?", re.IGNORECASE)
#: 词边界固定为 ASCII：``\b`` 的接受集合随 Unicode 版本扩大（3.14 的 Unicode 16.0 新增
#: Garay 等数字），错误原文里紧邻新增数字的前缀会让同一消息在不同版本上得出不同的溢出判定。
_LITELLM_CONTEXT_WINDOW = re.compile(
    r"^litellm\.ContextWindowExceededError:.*?Context Window exceeded for given call\."
    r".*?(?<![A-Za-z0-9_])Max Input Tokens=([0-9]{1,12}),\s*Got=([0-9]{1,12})(?![A-Za-z0-9_])",
    re.DOTALL,
)
_MAX_LITELLM_ERROR_MESSAGE = 2048
_PROXY_BODY_TOO_LARGE = re.compile(r"(?:request body|payload) too large\.?", re.IGNORECASE)
_MAX_PROXY_ERROR_MESSAGE = 512
_TRANSPORT_CAUSE_BY_TYPE = {
    "ConnectTimeout": "connect_timeout",
    "ReadTimeout": "read_timeout",
    "WriteTimeout": "write_timeout",
    "PoolTimeout": "pool_timeout",
    "TimeoutException": "timeout",
    "TimeoutError": "timeout",
    "gaierror": "dns_error",
    "SSLError": "tls_error",
    "CertificateError": "tls_error",
    "ConnectError": "connect_error",
    "ConnectionRefusedError": "connect_error",
    "ReadError": "read_error",
    "WriteError": "write_error",
    "RemoteProtocolError": "protocol_error",
    "LocalProtocolError": "protocol_error",
    "ProtocolError": "protocol_error",
    "ConnectionError": "connection_error",
    "ConnectionResetError": "connection_error",
    "ConnectionAbortedError": "connection_error",
    "BrokenPipeError": "connection_error",
    "OSError": "os_error",
}
_TRANSPORT_ERRNO_CODES = frozenset({
    "ECONNABORTED", "ECONNREFUSED", "ECONNRESET", "EHOSTUNREACH",
    "ENETUNREACH", "ETIMEDOUT", "EPIPE",
})
_TRANSPORT_SOCKET_CODES = {
    value: name for name in ("EAI_AGAIN", "EAI_NONAME")
    if type(value := getattr(socket, name, None)) is int
}
_TRANSPORT_LABELS = {
    "connect_timeout": "连接建立超时",
    "read_timeout": "读取响应超时",
    "write_timeout": "发送请求超时",
    "pool_timeout": "等待连接资源超时",
    "timeout": "传输超时",
    "dns_error": "域名解析失败",
    "tls_error": "TLS 连接失败",
    "connect_error": "连接建立失败",
    "read_error": "读取响应失败",
    "write_error": "发送请求失败",
    "protocol_error": "传输协议错误",
    "connection_error": "连接中断",
    "os_error": "底层网络错误",
    "unknown": "传输原因未识别",
}
#: 用户可见失败文案的唯一真源：只由分类标签与结构化字段构成，不回显上游原文。
_FAILURE_LABELS = {
    "quota": "模型配额已用尽，请检查账单或更换模型",
    "rate_limit": "模型请求被限流，稍后自动重试",
    "transient": "模型服务暂时不可用，稍后自动重试",
    "auth": "模型服务认证失败，请检查凭据或权限",
    "overflow": "模型上下文窗口已超出",
}
_FAILURE_CATEGORY_CODES = {
    "quota": _QUOTA_CODES | {"1308"},
    "rate_limit": frozenset({"rate_limit_exceeded", "rate_limit_error"}),
}


def _sdk_transport_errors() -> tuple[type[Exception], ...]:
    """Use public transport types from either supported SDK dependency family."""
    classes: list[type[Exception]] = []
    for name in ("httpx", "httpx2"):
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name != name:
                raise
            continue
        classes.append(module.TransportError)
    return tuple(classes)


SDK_TRANSPORT_ERRORS = _sdk_transport_errors()


def _field(value: object, name: str) -> object:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _error_payload(value: object) -> object:
    nested = _field(value, "error")
    return nested if nested is not None else value


def _transport_diagnostics(error: BaseException | None) -> tuple[str | None, str | None]:
    """Extract fixed transport categories and allowlisted errno names only."""
    if error is None:
        return None, None

    cause: str | None = None
    code: str | None = None
    current: BaseException | None = error
    visited: set[int] = set()
    has_nested_cause = False
    while current is not None and len(visited) < 8:
        identity = id(current)
        if identity in visited:
            break
        visited.add(identity)
        if current is not error:
            has_nested_cause = True

        if cause is None:
            for exception_type in type(current).__mro__:
                mapped = _TRANSPORT_CAUSE_BY_TYPE.get(exception_type.__name__)
                if mapped is not None:
                    cause = mapped
                    break

        if code is None and isinstance(current, OSError):
            error_number = current.errno
            if type(error_number) is int:
                # getaddrinfo codes have a separate namespace and can overlap
                # ordinary errno values (for example ENOENT on macOS).
                if isinstance(current, socket.gaierror):
                    code = _TRANSPORT_SOCKET_CODES.get(error_number)
                else:
                    error_name = errno.errorcode.get(error_number)
                    if error_name in _TRANSPORT_ERRNO_CODES:
                        code = error_name

        # Match Python's displayed causal chain: an explicit cause wins over
        # context, and `raise ... from None` must not expose suppressed context.
        linked = current.__cause__
        if linked is None and not current.__suppress_context__:
            linked = current.__context__
        current = linked if isinstance(linked, BaseException) else None

    if cause is None and has_nested_cause:
        cause = "unknown"
    return cause, code


def transport_diagnostic(info: ModelErrorInfo) -> str | None:
    """Return a user-facing summary built only from fixed labels and safe codes."""
    if info.transport_cause is None:
        return None
    label = _TRANSPORT_LABELS[info.transport_cause]
    if info.transport_code is not None:
        return f"{label}（{info.transport_code}）"
    return label


def error_category(info: ModelErrorInfo | None) -> str | None:
    """Classify structured error facts into the fixed user-facing label categories."""
    if info is None:
        return None
    code = info.provider_code
    if info.code == "CONTEXT_OVERFLOW" or code == "model_context_window_exceeded":
        return "overflow"
    if code in _FAILURE_CATEGORY_CODES["quota"]:
        return "quota"
    if code in _FAILURE_CATEGORY_CODES["rate_limit"] or info.status_code == 429:
        return "rate_limit"
    if info.retryable is True or code in _TRANSIENT_CODES:
        return "transient"
    if info.status_code in {401, 403}:
        return "auth"
    return None


def failure_message(info: ModelErrorInfo | None, *, fallback: str = "模型请求失败") -> str:
    """Render a fixed user-facing failure message without upstream exception text.

    The structured ``providerCode`` / ``statusCode`` fields stay on ``ModelErrorInfo``;
    the message itself only combines fixed labels with bounded protocol status values.
    """
    category = error_category(info)
    if category is not None:
        return _FAILURE_LABELS[category]
    if info is None:
        return fallback
    if info.source == "transport_error":
        return "模型连接失败"
    if info.status_code is not None and info.status_code != 200:
        return f"接口错误 {info.status_code}"
    if info.source == "stream_error":
        return "模型流返回错误"
    return fallback


def _valid_source(source: str, status_code: int | None) -> bool:
    if source == "http_error":
        return type(status_code) is int and 100 <= status_code <= 599
    if source == "stream_error":
        # The Anthropic SDK raises an APIStatusError for SSE errors under HTTP
        # 200; Responses errors are parsed from an already-open stream.
        return status_code is None or (type(status_code) is int and status_code == 200)
    if source == "transport_error":
        return status_code is None
    return False


def _safe_provider_code(error: object) -> str | None:
    payload = _error_payload(error)
    for field in ("code", "type"):
        value = _field(payload, field)
        if field == "code" and type(value) is int and value == 1308:
            value = str(value)
        if type(value) is not str:
            continue
        if redact_secrets(value) != value:
            return None
        if _PROVIDER_CODE.fullmatch(value):
            return value
    return None


def _is_zhipu_usage_limit(error: object) -> bool:
    code = _field(_error_payload(error), "code")
    return (type(code) is str and code == "1308") or (type(code) is int and code == 1308)


def _retryable_hint(error: object, status_code: int | None) -> bool | None:
    payload = _error_payload(error)
    codes = {value for field in ("code", "type")
             if type(value := _field(payload, field)) is str and _PROVIDER_CODE.fullmatch(value)}
    if _is_zhipu_usage_limit(error) or codes & _QUOTA_CODES:
        return False
    if codes & _TRANSIENT_CODES or status_code in _TRANSIENT_STATUSES:
        return True
    if status_code in {400, 401, 403}:
        return False
    # A bare 429 can mean temporary throttling or an exhausted quota.
    return None


def _anthropic_retryable_hint(error: object, status_code: int | None) -> bool | None:
    hint = _retryable_hint(error, status_code)
    if hint is None and status_code in _ANTHROPIC_DIAGNOSTIC_TRANSIENT_STATUSES:
        return True
    return hint


def _is_overflow_source(source: str, status_code: int | None) -> bool:
    if source == "http_error":
        return type(status_code) is int and status_code == 400
    return source == "stream_error" and (status_code is None or status_code == 200)


def _llama_context_exhausted(error: object) -> bool:
    """Recognize llama.cpp's bounded decode-time KV-pool exhaustion message."""
    message = _field(_error_payload(error), "message")
    return (type(message) is str and len(message) <= 512
            and _LLAMA_CONTEXT_EXHAUSTED.fullmatch(message.strip()) is not None)


def _litellm_context_window_exceeded(error: object) -> bool:
    """Recognize LiteLLM's explicit pre-call window rejection, not generic 400 text."""
    message = _field(_error_payload(error), "message")
    if type(message) is not str or len(message) > _MAX_LITELLM_ERROR_MESSAGE:
        return False
    match = _LITELLM_CONTEXT_WINDOW.search(message)
    if match is None:
        return False
    maximum, received = map(int, match.groups())
    return maximum > 0 and received > maximum


def _proxy_body_too_large(error: object, *, source: str, status_code: int | None) -> bool:
    """Recognize only bounded, explicit proxy body-size rejections."""
    if source != "http_error" or status_code != 413:
        return False
    message = _field(_error_payload(error), "message")
    return (type(message) is str and len(message) <= _MAX_PROXY_ERROR_MESSAGE
            and _PROXY_BODY_TOO_LARGE.fullmatch(message.strip()) is not None)


def openai_error_info(error: object, *, source: ErrorSource,
                      status_code: int | None = None,
                      retryable: bool | None = None,
                      transport_error: BaseException | None = None) -> ModelErrorInfo | None:
    """Preserve bounded provider facts; classify overflow by explicit signals and source."""
    if not _valid_source(source, status_code):
        return None
    raw_code = _field(_error_payload(error), "code")
    structured_overflow = type(raw_code) is str and raw_code == "context_length_exceeded"
    text_overflow = status_code in {400, 200} and _llama_context_exhausted(error)
    litellm_overflow = (source == "http_error" and status_code == 400
                        and _litellm_context_window_exceeded(error))
    proxy_body_overflow = _proxy_body_too_large(error, source=source, status_code=status_code)
    overflow = (
        _is_overflow_source(source, status_code)
        and (structured_overflow or text_overflow or litellm_overflow)
    ) or proxy_body_overflow
    transport_cause, transport_code = (
        _transport_diagnostics(transport_error) if source == "transport_error" else (None, None)
    )
    return ModelErrorInfo(provider="openai", source=source,
                          code="CONTEXT_OVERFLOW" if overflow else None,
                          provider_code=_safe_provider_code(error), status_code=status_code,
                          retryable=retryable if retryable is not None else _retryable_hint(error, status_code),
                          transport_cause=transport_cause, transport_code=transport_code)


def anthropic_error_info(error: object, *, source: ErrorSource,
                         status_code: int | None = None,
                         retryable: bool | None = None,
                         transport_error: BaseException | None = None) -> ModelErrorInfo | None:
    """Preserve bounded provider facts; classify only typed numeric prompt overflow."""
    if not _valid_source(source, status_code):
        return None
    payload = _error_payload(error)
    message = _field(payload, "message")
    overflow = _proxy_body_too_large(error, source=source, status_code=status_code)
    if (_is_overflow_source(source, status_code)
            and _field(payload, "type") == "invalid_request_error"
            and type(message) is str and len(message) <= 512):
        match = _ANTHROPIC_PROMPT_LIMIT.fullmatch(message.strip())
        if match is not None:
            actual, limit = map(int, match.groups())
            overflow = overflow or (limit > 0 and actual > limit)
    transport_cause, transport_code = (
        _transport_diagnostics(transport_error) if source == "transport_error" else (None, None)
    )
    return ModelErrorInfo(provider="anthropic", source=source,
                          code="CONTEXT_OVERFLOW" if overflow else None,
                          provider_code=_safe_provider_code(error), status_code=status_code,
                          retryable=(retryable if retryable is not None
                                     else _anthropic_retryable_hint(error, status_code)),
                          transport_cause=transport_cause, transport_code=transport_code)


def stop_recovery_signal(*, provider: str, stop_reason: str, usage: Usage | None,
                         context_window: int | None,
                         requested_max_tokens: int | None) -> StopRecoverySignal | None:
    """Classify Pi-style silent overflow and early length stops conservatively.

    This is a separate stop-signal classifier, not an expansion of CONTEXT_OVERFLOW
    error classification: ordinary length stops, uncalibrated usage, estimates and
    unknown providers remain untouched.
    """
    if provider not in {"openai", "anthropic"} or usage is None:
        return None
    if (type(context_window) is not int or context_window <= 0
            or context_window > _MAX_STOP_TOKENS
            or type(requested_max_tokens) is not int or requested_max_tokens <= 0
            or requested_max_tokens > _MAX_STOP_TOKENS):
        return None
    fields = (usage.input, usage.output, usage.cache_read, usage.cache_write)
    if any(type(value) is not int or value < 0 or value > _MAX_STOP_TOKENS for value in fields):
        return None
    prompt_tokens = (usage.input if provider == "openai"
                     else usage.input + usage.cache_read + usage.cache_write)
    if prompt_tokens > _MAX_STOP_TOKENS:
        return None
    if stop_reason == "stop" and prompt_tokens > context_window:
        return "silent_overflow"
    if stop_reason == "length" and usage.output < requested_max_tokens:
        return "early_length"
    return None
