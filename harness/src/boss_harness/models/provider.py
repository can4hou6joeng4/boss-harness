"""模型供应商抽象与配置解析。

职责边界参考 Pi 的 Provider/Models 划分：provider 只管「把一次请求变成事件流」，
模型选择与凭据解析在这里完成，调用方不接触供应商 SDK。

当前有两条真实线路，各自一套线协议：
- `anthropic`：Anthropic Messages，凭据取环境变量 `ANTHROPIC_*`；
- `openai`：OpenAI Responses，凭据与端点取自 `~/.codex/config.toml`（或 `BOSS_HARNESS_OPENAI_*`）。
另有 `none`（确定性回合，不调用模型）。
"""
from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlparse, urlsplit

from boss_harness.models.config_errors import ModelConfigError
from boss_harness.models.secret import Secret
from boss_harness.models.types import ModelRequest, StreamEvent

#: 技能规定的默认模型。用户可用 BOSS_HARNESS_MODEL 覆盖。
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_MAX_TOKENS = 64000
DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS = 600
MAX_MODEL_REQUEST_TIMEOUT_SECONDS = 3600
DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS = 120
MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS = 3600
_MAX_BASE_URL = 2048

_FIRST_PARTY_HOST = "api.anthropic.com"

#: 环境变量可被外部改写。``int()`` 的接受集合随 Unicode 版本扩大（3.14 的 Unicode 16.0
#: 新增 Garay 等十进制数字），同一文本不能在版本间得出不同结论；先固定 ASCII 文法。
_ASCII_INT = re.compile(r"[+-]?[0-9]+\Z")
_CANONICAL_IPV4 = re.compile(r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){3}\Z")
_IPV4_LIKE_LABEL = re.compile(r"(?:[0-9]+|0[xX][0-9a-fA-F]*)\Z")
_HOST_NAME = re.compile(r"[a-z0-9._-]+\Z")
_SAFE_PATH = re.compile(
    r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*\Z"
)


def _is_first_party_base_url(base_url: str | None) -> bool:
    """`base_url` 是否指向 Anthropic 官方主机。

    用主机名精确比较而非子串包含：`api.anthropic.com.evil.example` 与
    `api.anthropic.com@proxy.example` 都含有同样子串，实际却指向别处；反过来说 DNS
    主机名不区分大小写，大写的官方域名同样应算官方。`urlparse` 会小写化主机名并剥掉
    userinfo，未写 scheme 时先按网络位置补全；末尾的根点（`api.anthropic.com.`）是同一
    主机的完全限定写法，一并归一。
    """
    if base_url is None or not base_url.strip():
        # 没有自定义端点即直连官方默认地址。
        return True
    candidate = base_url.strip()
    if "://" not in candidate:
        candidate = f"//{candidate}"
    try:
        host = (urlparse(candidate).hostname or "").rstrip(".")
    except ValueError:
        # 畸形的 IPv6 字面量等解析不出主机名；交给 SDK 在真正建连时报错，
        # 判定本身不能因此让配置解析崩溃。
        return False
    return host == _FIRST_PARTY_HOST


def _canonical_ipv6(address: str) -> str | None:
    """把 IPv6 字面量写成 WHATWG URL 使用的压缩十六进制形式。"""
    if "%" in address:
        return None
    try:
        parsed = ipaddress.IPv6Address(address)
    except ValueError:
        return None
    groups = [int.from_bytes(parsed.packed[index:index + 2], "big") for index in range(0, 16, 2)]
    best_start = -1
    best_length = 0
    index = 0
    while index < len(groups):
        if groups[index] != 0:
            index += 1
            continue
        end = index
        while end < len(groups) and groups[end] == 0:
            end += 1
        if end - index > best_length:
            best_start, best_length = index, end - index
        index = end
    rendered = [f"{group:x}" for group in groups]
    if best_length < 2:
        return ":".join(rendered)
    before = ":".join(rendered[:best_start])
    after = ":".join(rendered[best_start + best_length:])
    return f"{before}::{after}"


def _ipv4_like(host: str) -> bool:
    """主机末段像 IPv4 数字时，WHATWG 会按 IPv4 而不是域名解析。"""
    candidate = host[:-1] if host.endswith(".") else host
    return bool(candidate and _IPV4_LIKE_LABEL.fullmatch(candidate.rsplit(".", 1)[-1]))


def _normalized_hostname(host: str) -> str | None:
    """规范化 ASCII/Punycode 域名或点分十进制 IPv4；非 ASCII 一律拒绝。"""
    try:
        normalized = host.encode("ascii").decode("ascii").lower()
    except UnicodeEncodeError:
        return None
    labels = normalized.split(".")
    if labels and labels[-1] == "":
        labels.pop()
    if not labels or any(not 1 <= len(label) <= 63 for label in labels):
        return None
    if _ipv4_like(normalized):
        if normalized.endswith(".") or _CANONICAL_IPV4.fullmatch(normalized) is None:
            # `1.2.3.4.5`、`127.1`、前导零与十六进制写法在 WHATWG 中会被改写
            # 或拒绝；内核不猜测歧义 IPv4。
            return None
        try:
            if any(int(part) > 255 for part in normalized.split(".")):
                return None
        except ValueError:
            return None
    if _HOST_NAME.fullmatch(normalized) is None:
        return None
    return normalized


def _has_dot_segment(path: str) -> bool:
    """路径中是否含原始或百分号编码的点段；不完整解码其余转义。"""
    for segment in path.split("/"):
        if re.sub(r"%2e", ".", segment, flags=re.IGNORECASE) in {".", ".."}:
            return True
    return False


def _normalized_base_url(raw: str) -> str | None:
    """同桌面端同口径校验并规范化模型端点；不合法或含凭据时返回 None。

    只接受 http/https，拒绝 userinfo、query、fragment、控制字符、空白、反斜杠、
    分号矩阵参数、点段、方括号非 IPv6 主机与歧义 IPv4；原始端点只能包含 ASCII，
    主机名只接受 ASCII/Punycode 并小写，路径只接受 ASCII 安全字符或 `%HH`；
    IP 字面量压缩为规范写法；省略协议默认端口，补全根路径 `/`，保留路径尾部斜杠。
    不发起网络请求，也不回显原始值。
    """
    if any(ord(char) > 0x7F for char in raw):
        return None
    # 只裁剪 ASCII 空白；U+001C–U+001F 等控制字符必须留给下面的检查拒绝，
    # 不能被 `str.strip()` 静默抹掉后接受。
    candidate = raw.strip(" \t\n\r\v\f")
    if not candidate:
        return None
    if len(candidate) > _MAX_BASE_URL:
        return None
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in candidate):
        return None
    if any(char.isspace() for char in candidate):
        return None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", candidate) is None:
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if not parsed.netloc or parsed.netloc.startswith("/") or "\\" in parsed.netloc:
        return None
    if "\\" in candidate:
        # WHATWG URL 会把反斜杠当作路径分隔符；内核不接受这种歧义写法。
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None
    if parsed.query or parsed.fragment or "?" in candidate or "#" in candidate:
        return None
    netloc = parsed.netloc
    if netloc.startswith("["):
        closing = netloc.find("]")
        if closing == -1:
            return None
        remainder = netloc[closing + 1:]
        if remainder and not remainder.startswith(":"):
            return None
        normalized_host = _canonical_ipv6(netloc[1:closing])
        if normalized_host is None:
            return None
    else:
        if "[" in netloc or "]" in netloc:
            return None
        if netloc.count(":") > 1:
            return None
        host = netloc.rsplit(":", 1)[0] if ":" in netloc else netloc
        if "%" in host:
            return None
        normalized_host = _normalized_hostname(host)
        if normalized_host is None:
            return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if not normalized_host:
        return None
    if port is not None and not 0 <= port <= 65535:
        return None
    authority = f"[{normalized_host}]" if netloc.startswith("[") else normalized_host
    if port is not None and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        authority = f"{authority}:{port}"
    if ";" in parsed.path or re.search(r"%3b", parsed.path, flags=re.IGNORECASE):
        return None
    if _SAFE_PATH.fullmatch(parsed.path) is None:
        return None
    if _has_dot_segment(parsed.path):
        return None
    path = parsed.path or "/"
    normalized = f"{scheme}://{authority}{path}"
    return normalized if len(normalized) <= _MAX_BASE_URL else None


ProviderName = Literal["anthropic", "openai", "none"]

#: 显式接受的值；`codex` 是 `openai` 的别名，便于按来源称呼这条线路。
_EXPLICIT_PROVIDERS = {"none", "anthropic", "openai", "codex"}


@dataclass(frozen=True)
class ModelConfig:
    provider: ProviderName
    model: str = DEFAULT_MODEL
    max_tokens: int = DEFAULT_MAX_TOKENS
    effort: str | None = None
    thinking: Mapping[str, object] | None = None
    base_url: str | None = None
    #: 服务端 fallback 是 beta 能力，仅在直连官方域名时默认开启。
    server_side_fallback: bool = False
    #: openai 线路的 bearer 凭据，用 Secret 包装：repr 脱敏，且不可 JSON 序列化。
    api_key: Secret | None = None
    request_timeout_seconds: int = DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS
    #: 流式请求的停滞时限：连续这段时间没有任何流事件即判停滞，与总时限分开。
    stream_stall_timeout: int = DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS
    #: Anthropic 线路是否为回合请求设置提示缓存断点；其他线路不读取。
    prompt_cache: bool = True
    #: 可选的提示缓存保留时长；未设置时请求体不增加任何新字段。
    prompt_cache_ttl: str | None = None
    #: OpenAI 线路是否附带按会话线程稳定派生的 prompt_cache_key；默认关闭。
    prompt_cache_key: bool = False


class Provider(Protocol):
    id: str

    def stream(self, request: ModelRequest) -> Iterator[StreamEvent]:
        """产出一条事件流；生成开始后的失败必须以 `error` 事件终止，不抛异常。"""
        ...


def _configured_model(env: Mapping[str, str], *names: str) -> str:
    """按顺序取第一个去除空白后非空的模型变量；只有空白的值视为未设置，不遮蔽后面的变量。"""
    for name in names:
        value = (env.get(name) or "").strip()
        if value:
            return value
    return ""


def _has_configured_value(env: Mapping[str, str], *names: str) -> bool:
    """按顺序检查是否有变量去除空白后非空；只有空白的值视为未设置。"""
    return any((env.get(name) or "").strip() for name in names)


def has_anthropic_credential(env: Mapping[str, str]) -> bool:
    """Anthropic 线路是否有可用的环境凭据；两项都去除空白后为空即视为未配置。

    自动线路判断、模型目录发现与摘要线路解析共用这一规则：只含空白的 `.env`
    占位值不能让目录列出实际不可用的线路，也不能让摘要解析通过后在建 provider 时才失败。
    """
    return _has_configured_value(env, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def resolve_config(
    environ: Mapping[str, str] | None = None,
    provider: str | None = None,
    *,
    model_override: str | None = None,
) -> ModelConfig:
    """决定用哪个供应商。

    优先级：显式 `provider` 入参（来自命令行）> `BOSS_HARNESS_PROVIDER` >「有 Anthropic
    凭据就用 anthropic，否则 none」。没有可用凭据时返回 `none`，退回确定性回合。

    非空 `model_override`（来自命令行）优先于 `BOSS_HARNESS_MODEL`，其次是线路专属变量。
    OpenAI 还可从 Codex profile 补齐模型。纯空白的模型取值按未设置处理；
    自动线路判断同样忽略只有空白的 Anthropic 凭据，与启动自检、模型目录发现和
    摘要线路解析共用 `has_anthropic_credential` 这一规则。
    provider 专属变量也用于同一进程列举其他已配置线路。

    `provider` 必须在这里就参与决策，不能在解析完之后再替换 provider 字段：各线路的端点与
    凭据来源不同（anthropic 取 `ANTHROPIC_*`，openai 取 Codex 配置），事后替换会拿到另一条
    线路的端点，并丢掉这条线路的凭据。
    """
    env = dict(os.environ if environ is None else environ)
    override = (model_override or "").strip()
    if override:
        env["BOSS_HARNESS_MODEL"] = override

    requested = (
        provider if provider is not None else env.get("BOSS_HARNESS_PROVIDER") or ""
    ).strip().lower()
    if requested == "codex":
        requested = "openai"
    # 命令行的 `--provider` 以 `auto` 表示「自动选择」；环境变量里同一取值
    # 不再视为未知，避免复制命令行用法却得到 MODEL_PROVIDER_UNKNOWN。
    if requested == "auto":
        requested = ""

    if requested and requested not in _EXPLICIT_PROVIDERS:
        # 拼错的值必须响亮地失败。命令行侧用 argparse choices 拒绝未知值，环境变量侧若不校验，
        # 就会出现「以为切到了 openai，实际在跑 anthropic 甚至确定性回合」这种无声的错配。
        raise ModelConfigError("MODEL_PROVIDER_UNKNOWN")

    if requested in _EXPLICIT_PROVIDERS:
        resolved: ProviderName = requested  # type: ignore[assignment]
    else:
        resolved = "anthropic" if has_anthropic_credential(env) else "none"

    if resolved == "openai":
        return _openai_config(env)

    # 端点预处理只裁剪 ASCII 空白；Unicode 空白与 BOM 必须留给规范化器拒绝，
    # 不能在配置层被 `str.strip()` 静默抹掉。
    raw_anthropic_base_url = (env.get("ANTHROPIC_BASE_URL") or "").strip(" \t\n\r\v\f")
    base_url = raw_anthropic_base_url or None
    if resolved == "anthropic" and raw_anthropic_base_url:
        base_url = _normalized_base_url(raw_anthropic_base_url)
        if base_url is None:
            raise ModelConfigError("MODEL_ENDPOINT_INVALID")

    thinking: Mapping[str, object] | None = None
    if (env.get("BOSS_HARNESS_THINKING") or "").strip() == "summarized":
        thinking = {"type": "adaptive", "display": "summarized"}

    # none 线路不发模型请求，不因这个只属于 Anthropic 请求形状的开关而失败。
    server_side_fallback = _server_side_fallback(
        env, _is_first_party_base_url(base_url), strict=resolved == "anthropic")

    return ModelConfig(
        provider=resolved,
        model=_configured_model(env, "BOSS_HARNESS_MODEL", "BOSS_HARNESS_ANTHROPIC_MODEL") or DEFAULT_MODEL,
        max_tokens=_max_tokens(env),
        request_timeout_seconds=_request_timeout_seconds(env),
        stream_stall_timeout=_stream_stall_timeout(env),
        effort=(env.get("BOSS_HARNESS_EFFORT") or "").strip() or None,
        thinking=thinking,
        base_url=base_url,
        server_side_fallback=server_side_fallback,
        prompt_cache=_prompt_cache(env, strict=resolved == "anthropic"),
        prompt_cache_ttl=_prompt_cache_ttl(env, provider=resolved, strict=resolved == "anthropic"),
    )


def _openai_config(env: Mapping[str, str]) -> ModelConfig:
    """完整显式配置独立运行；缺项时才读取 Codex 文件补全。

    端点与凭据刻意不走 `ANTHROPIC_*`：那是另一条线路的地址，混用会把请求发错地方。
    """
    from boss_harness.models.codex_config import load_profile

    explicit_model = _configured_model(env, "BOSS_HARNESS_MODEL", "BOSS_HARNESS_OPENAI_MODEL")
    explicit_url = (env.get("BOSS_HARNESS_OPENAI_BASE_URL") or "").strip(" \t\n\r\v\f")
    explicit_key = (env.get("BOSS_HARNESS_OPENAI_API_KEY") or "").strip()
    # Optional file settings must not make a fully specified route depend on
    # unrelated local files or an interpreter's TOML parser availability.
    profile = None if all((explicit_model, explicit_url, explicit_key)) else load_profile(environ=env, strict=True)
    model = explicit_model or (profile.model if profile else "") or DEFAULT_MODEL
    raw_base_url = explicit_url or (profile.base_url if profile else None)
    base_url = _normalized_base_url(raw_base_url) if raw_base_url else None
    file_key = profile.bearer_token.get() if profile and profile.bearer_token else ""
    # Codex 官方推荐把 provider 密钥放在环境变量中；显式文件令牌保持优先以兼容既有配置。
    if not file_key and profile and profile.env_key:
        file_key = (env.get(profile.env_key) or "").strip()
    raw_key = explicit_key or file_key
    effort = (env.get("BOSS_HARNESS_EFFORT") or "").strip() or (profile.effort if profile else None)

    if not raw_base_url:
        raise ModelConfigError("MODEL_ENDPOINT_MISSING")
    if base_url is None:
        raise ModelConfigError("MODEL_ENDPOINT_INVALID")
    if not raw_key:
        raise ModelConfigError("MODEL_CREDENTIAL_MISSING")

    return ModelConfig(
        provider="openai",
        model=model,
        max_tokens=_max_tokens(env),
        request_timeout_seconds=_request_timeout_seconds(env),
        stream_stall_timeout=_stream_stall_timeout(env),
        effort=effort,
        base_url=base_url,
        api_key=Secret(raw_key),
        prompt_cache_ttl=_prompt_cache_ttl(env, provider="openai", strict=True),
        prompt_cache_key=_prompt_cache_key(env),
    )


_SWITCH_ON = frozenset({"1", "true", "yes", "on"})
_SWITCH_OFF = frozenset({"0", "false", "no", "off"})


def _server_side_fallback(env: Mapping[str, str], default: bool, *, strict: bool) -> bool:
    """未设置按端点取默认值，空值为关闭；其余须是可识别的开关写法。

    拼错或大小写不同的关闭写法若被当作开启，请求会带上网关未必支持的 beta 参数，
    因此无法识别的取值明确失败，错误不带原始取值；`strict` 为假时改用默认值。
    """
    raw = env.get("BOSS_HARNESS_SERVER_FALLBACK")
    if raw is None:
        return default
    value = raw.strip().lower()
    if not value or value in _SWITCH_OFF:
        return False
    if value in _SWITCH_ON:
        return True
    if not strict:
        return default
    raise ModelConfigError("MODEL_SERVER_FALLBACK_INVALID")


def _prompt_cache(env: Mapping[str, str], *, strict: bool) -> bool:
    """未设置、为空或只有空白时开启；其余须是可识别的开关写法。

    缓存断点不改变模型可见内容，默认开启；网关拒绝该字段时用关闭写法退出。拼错的
    关闭写法若被当作开启，请求仍会带上网关拒绝的字段，因此无法识别的取值明确失败，
    错误不带原始取值；`strict` 为假时按默认处理。
    """
    value = (env.get("BOSS_HARNESS_PROMPT_CACHE") or "").strip().lower()
    if not value or value in _SWITCH_ON:
        return True
    if value in _SWITCH_OFF:
        return False
    if not strict:
        return True
    raise ModelConfigError("MODEL_PROMPT_CACHE_INVALID")


_PROMPT_CACHE_TTL_VALUES = {
    "anthropic": frozenset({"5m", "1h"}),
    "openai": frozenset({"30m", "1h"}),
}


def _prompt_cache_ttl(env: Mapping[str, str], *, provider: str, strict: bool) -> str | None:
    """可选的缓存保留时长；未设置或空白时不发送新参数，保持默认请求体不变。"""
    value = (env.get("BOSS_HARNESS_PROMPT_CACHE_TTL") or "").strip().lower()
    if not value:
        return None
    if value in _PROMPT_CACHE_TTL_VALUES.get(provider, frozenset()):
        return value
    if not strict:
        return None
    raise ModelConfigError("MODEL_PROMPT_CACHE_TTL_INVALID")


def _prompt_cache_key(env: Mapping[str, str]) -> bool:
    """OpenAI `prompt_cache_key` 显式开关；默认关闭。

    同时接受 provider 专属别名，避免部署脚本沿用不同前缀时静默失效。
    """
    value = (env.get("BOSS_HARNESS_PROMPT_CACHE_KEY")
             or env.get("BOSS_HARNESS_OPENAI_PROMPT_CACHE_KEY") or "").strip().lower()
    if not value or value in _SWITCH_OFF:
        return False
    if value in _SWITCH_ON:
        return True
    raise ModelConfigError("MODEL_PROMPT_CACHE_KEY_INVALID")


def _request_timeout_seconds(env: Mapping[str, str]) -> int:
    raw = (env.get("BOSS_HARNESS_MODEL_REQUEST_TIMEOUT_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS
    if _ASCII_INT.fullmatch(raw) is None:
        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID")
    try:
        seconds = int(raw)
    except ValueError:
        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID") from None
    if not 1 <= seconds <= MAX_MODEL_REQUEST_TIMEOUT_SECONDS:
        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID")
    return seconds


def _stream_stall_timeout(env: Mapping[str, str]) -> int:
    """停滞时限：未设置或纯空白取默认；其余须为 1–3600 的 ASCII 十进制整数，错误不回显原文。"""
    raw = (env.get("BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS
    if _ASCII_INT.fullmatch(raw) is None:
        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID")
    try:
        seconds = int(raw)
    except ValueError:
        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID") from None
    if not 1 <= seconds <= MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS:
        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID")
    return seconds


def _max_tokens(env: Mapping[str, str]) -> int:
    """未设置、为空或只有空白用默认值；其余须为正整数，错误不带原始取值。"""
    raw = (env.get("BOSS_HARNESS_MAX_TOKENS") or "").strip()
    if not raw:
        return DEFAULT_MAX_TOKENS
    if _ASCII_INT.fullmatch(raw) is None:
        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID")
    try:
        value = int(raw)
    except ValueError:
        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID") from None
    if value <= 0:
        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID")
    return value


def build_provider(config: ModelConfig) -> Provider | None:
    """按配置构造 provider；`none` 返回 None，由调用方走确定性路径。"""
    if config.provider == "none":
        return None
    if config.provider == "openai":
        from boss_harness.models.openai_responses import OpenAIResponsesProvider

        return OpenAIResponsesProvider(config)
    from boss_harness.models.anthropic_provider import AnthropicProvider

    return AnthropicProvider(config)
