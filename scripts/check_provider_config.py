#!/usr/bin/env python3
"""核对模型端点判定、请求时限、输出上限与凭据解析的配置边界。

`_is_first_party_base_url` 决定 Anthropic 端点是否按官方主机处理：主机名必须精确
比较，大小写、尾根点、端口与路径不影响结果，前缀伪装、userinfo 与畸形 IPv6 不得
误判为官方。`_server_side_fallback` 解析 `BOSS_HARNESS_SERVER_FALLBACK`：未设置取
默认，空白视为关闭，只接受固定开关写法，未知取值在严格模式失败且不回显原文。
`_prompt_cache` 解析 `BOSS_HARNESS_PROMPT_CACHE`：未设置与空白都是开启，只接受同一组
开关写法，拼错的关闭写法不得被当作开启，只有 anthropic 线路读取并严格校验。
`_prompt_cache_ttl` 与 `_prompt_cache_key` 解析默认关闭的缓存保留时长与 OpenAI
缓存路由键开关：未设置时不发送新字段，非法值在对应线路严格失败且不回显原文。
`_request_timeout_seconds` 与 `_max_tokens` 把空白视为未设置，按整数解析并收敛到
固定错误码；`_configured_model`、`_has_configured_value` 与 `has_anthropic_credential`
让纯空白占位值不遮蔽后续变量。`resolve_config` 按显式参数 > `BOSS_HARNESS_PROVIDER` >
凭据自动选择的顺序解析线路，模型按命令行 > 通用变量 > 线路专属变量 > 默认取值；
`_openai_config` 只在缺项时读取 Codex 文件，缺端点与缺凭据返回固定错误码。这里静态固定
解析分支，并直接调用这些函数核对边界。不访问网络或模型。
"""

from __future__ import annotations

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/provider.py"
CONFIG_ERRORS = "harness/src/boss_harness/models/config_errors.py"

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "harness/src"))
from model_endpoint_cases import ENDPOINT_CASES, ENDPOINT_SECRETS  # noqa: E402
from boss_harness.models.config_errors import ModelConfigError  # noqa: E402
from boss_harness.models.provider import (  # noqa: E402
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS,
    MAX_MODEL_REQUEST_TIMEOUT_SECONDS,
    MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS,
    _EXPLICIT_PROVIDERS,
    _FIRST_PARTY_HOST,
    _MAX_BASE_URL,
    _SWITCH_OFF,
    _SWITCH_ON,
    _configured_model,
    _has_configured_value,
    _is_first_party_base_url,
    _max_tokens,
    _normalized_base_url,
    _openai_config,
    _prompt_cache,
    _prompt_cache_key,
    _prompt_cache_ttl,
    _request_timeout_seconds,
    _server_side_fallback,
    _stream_stall_timeout,
    has_anthropic_credential,
    resolve_config,
)

HOST_FRAGMENTS = (
    '_FIRST_PARTY_HOST = "api.anthropic.com"',
    "if base_url is None or not base_url.strip():",
    "candidate = base_url.strip()",
    'if "://" not in candidate:\n        candidate = f"//{candidate}"',
    'host = (urlparse(candidate).hostname or "").rstrip(".")',
    "except ValueError:",
    "return host == _FIRST_PARTY_HOST",
)
SWITCH_FRAGMENTS = (
    '_SWITCH_ON = frozenset({"1", "true", "yes", "on"})',
    '_SWITCH_OFF = frozenset({"0", "false", "no", "off"})',
    'raw = env.get("BOSS_HARNESS_SERVER_FALLBACK")',
    "if raw is None:\n        return default",
    "value = raw.strip().lower()",
    "if not value or value in _SWITCH_OFF:",
    "if value in _SWITCH_ON:",
    "if not strict:\n        return default",
    'raise ModelConfigError("MODEL_SERVER_FALLBACK_INVALID")',
)
CACHE_FRAGMENTS = (
    "prompt_cache: bool = True",
    'value = (env.get("BOSS_HARNESS_PROMPT_CACHE") or "").strip().lower()',
    "if not value or value in _SWITCH_ON:\n        return True",
    "if value in _SWITCH_OFF:\n        return False",
    "if not strict:\n        return True",
    'raise ModelConfigError("MODEL_PROMPT_CACHE_INVALID")',
    'prompt_cache=_prompt_cache(env, strict=resolved == "anthropic"),',
)
CACHE_OPTION_FRAGMENTS = (
    "prompt_cache_ttl: str | None = None",
    "prompt_cache_key: bool = False",
    'prompt_cache_ttl=_prompt_cache_ttl(env, provider=resolved, strict=resolved == "anthropic"),',
    'prompt_cache_ttl=_prompt_cache_ttl(env, provider="openai", strict=True),',
    "prompt_cache_key=_prompt_cache_key(env),",
    "_PROMPT_CACHE_TTL_VALUES = {",
    '"anthropic": frozenset({"5m", "1h"}),',
    '"openai": frozenset({"30m", "1h"}),',
    'value = (env.get("BOSS_HARNESS_PROMPT_CACHE_TTL") or "").strip().lower()',
    'raise ModelConfigError("MODEL_PROMPT_CACHE_TTL_INVALID")',
    'value = (env.get("BOSS_HARNESS_PROMPT_CACHE_KEY")',
    'env.get("BOSS_HARNESS_OPENAI_PROMPT_CACHE_KEY") or "").strip().lower()',
    'raise ModelConfigError("MODEL_PROMPT_CACHE_KEY_INVALID")',
)
TIMEOUT_FRAGMENTS = (
    'raw = (env.get("BOSS_HARNESS_MODEL_REQUEST_TIMEOUT_SECONDS") or "").strip()',
    "if not raw:\n        return DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS",
    'if _ASCII_INT.fullmatch(raw) is None:\n'
    '        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID")',
    'except ValueError:\n        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID") from None',
    'if not 1 <= seconds <= MAX_MODEL_REQUEST_TIMEOUT_SECONDS:\n'
    '        raise ModelConfigError("MODEL_REQUEST_TIMEOUT_INVALID")',
)
STALL_TIMEOUT_FRAGMENTS = (
    "DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS = 120",
    "MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS = 3600",
    'raw = (env.get("BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS") or "").strip()',
    "if not raw:\n        return DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS",
    'if _ASCII_INT.fullmatch(raw) is None:\n'
    '        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID")',
    'except ValueError:\n'
    '        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID") from None',
    'if not 1 <= seconds <= MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS:\n'
    '        raise ModelConfigError("MODEL_STREAM_STALL_TIMEOUT_INVALID")',
    "stream_stall_timeout: int = DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS",
    "stream_stall_timeout=_stream_stall_timeout(env),",
)
BASE_URL_FRAGMENTS = (
    "_MAX_BASE_URL = 2048",
    "def _normalized_base_url(raw: str) -> str | None:",
    "def _canonical_ipv6(address: str) -> str | None:",
    "def _ipv4_like(host: str) -> bool:",
    "def _normalized_hostname(host: str) -> str | None:",
    "def _has_dot_segment(path: str) -> bool:",
    "_SAFE_PATH = re.compile(",
    "if re.match(r\"^[A-Za-z][A-Za-z0-9+.-]*:\", candidate) is None:",
    'if scheme not in {"http", "https"}:',
    'if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:',
    'if parsed.query or parsed.fragment or "?" in candidate or "#" in candidate:',
    "parsed = urlsplit(candidate)",
    "if len(candidate) > _MAX_BASE_URL:",
    "if any(ord(char) > 0x7F for char in raw):",
    'raw_anthropic_base_url = (env.get("ANTHROPIC_BASE_URL") or "").strip(" \\t\\n\\r\\v\\f")',
    'explicit_url = (env.get("BOSS_HARNESS_OPENAI_BASE_URL") or "").strip(" \\t\\n\\r\\v\\f")',
    "normalized_host = _canonical_ipv6(netloc[1:closing])",
    'if netloc.count(":") > 1:',
    "normalized_host = _normalized_hostname(host)",
    'host.encode("ascii").decode("ascii").lower()',
    "if not labels or any(not 1 <= len(label) <= 63 for label in labels):",
    'if ";" in parsed.path or re.search(r"%3b", parsed.path, flags=re.IGNORECASE):',
    "if _SAFE_PATH.fullmatch(parsed.path) is None:",
    "if _has_dot_segment(parsed.path):",
    "if not normalized_host:",
    'normalized = f"{scheme}://{authority}{path}"',
    "return normalized if len(normalized) <= _MAX_BASE_URL else None",
)
TOKENS_FRAGMENTS = (
    'raw = (env.get("BOSS_HARNESS_MAX_TOKENS") or "").strip()',
    "if not raw:\n        return DEFAULT_MAX_TOKENS",
    'if _ASCII_INT.fullmatch(raw) is None:\n'
    '        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID")',
    'except ValueError:\n        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID") from None',
    'if value <= 0:\n        raise ModelConfigError("MODEL_MAX_TOKENS_INVALID")',
)
MODEL_HELPER_FRAGMENTS = (
    'value = (env.get(name) or "").strip()',
    "if value:\n            return value",
    'return any((env.get(name) or "").strip() for name in names)',
    'return _has_configured_value(env, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")',
)
PROVIDER_FRAGMENTS = (
    'if override:\n        env["BOSS_HARNESS_MODEL"] = override',
    'requested = (\n        provider if provider is not None else env.get("BOSS_HARNESS_PROVIDER") or ""\n    ).strip().lower()',
    'if requested == "codex":\n        requested = "openai"',
    'if requested == "auto":\n        requested = ""',
    "if requested and requested not in _EXPLICIT_PROVIDERS:",
    'raise ModelConfigError("MODEL_PROVIDER_UNKNOWN")',
    'resolved = "anthropic" if has_anthropic_credential(env) else "none"',
    'model=_configured_model(env, "BOSS_HARNESS_MODEL", "BOSS_HARNESS_ANTHROPIC_MODEL") '
    "or DEFAULT_MODEL",
    "return _openai_config(env)",
)
# `MODEL_PROVIDER_UNKNOWN` 的固定建议必须列全五个合法取值（含 `auto`），并区分内核 CLI
# 与桌面端的自动选择口径：内核取消设置或 `auto` 都按凭据自动选择；桌面端未设置或空白
# 时使用 `openai`，只有显式 `auto` 才交给内核自动选择。缺任一片段都会误导桌面用户以为
# 「取消设置」即可自动选择其他线路。
PROVIDER_HINT_FRAGMENTS = (
    "none、anthropic、openai、codex 或 auto",
    "内核 CLI 取消设置或 auto 时自动选择",
    "桌面端未设置或空白按 openai",
    "须显式 auto 才自动选择",
)
OPENAI_FRAGMENTS = (
    'explicit_model = _configured_model(env, "BOSS_HARNESS_MODEL", "BOSS_HARNESS_OPENAI_MODEL")',
    "profile = None if all((explicit_model, explicit_url, explicit_key)) "
    "else load_profile(environ=env, strict=True)",
    "if not file_key and profile and profile.env_key:",
    "raw_base_url = explicit_url or (profile.base_url if profile else None)",
    "base_url = _normalized_base_url(raw_base_url) if raw_base_url else None",
    'if not raw_base_url:\n        raise ModelConfigError("MODEL_ENDPOINT_MISSING")',
    'if base_url is None:\n        raise ModelConfigError("MODEL_ENDPOINT_INVALID")',
    'if not raw_key:\n        raise ModelConfigError("MODEL_CREDENTIAL_MISSING")',
    "api_key=Secret(raw_key)",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_value(actual: object, expected: object, label: str) -> int:
    if actual != expected:
        raise ValueError(f"模型配置边界变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_code(
    call,
    code: str,
    label: str,
    *,
    absent: str | tuple[str, ...] | None = None,
) -> int:
    try:
        call()
    except ModelConfigError as error:
        if error.code != code:
            raise ValueError(f"{label}：错误码 {error.code!r}，期望 {code!r}") from None
        absent_values = (absent,) if isinstance(absent, str) else absent
        if absent_values is not None and any(value in str(error) for value in absent_values):
            raise ValueError(f"{label}：错误文案回显了原始取值") from None
        return 1
    raise ValueError(f"{label}：未抛出 ModelConfigError")


def _expect_error(call, label: str) -> int:
    return _expect_code(call, "MODEL_SERVER_FALLBACK_INVALID", label,
                        absent="mystery-value-9")


def _behavior_checks() -> int:
    checked = _expect_value(_FIRST_PARTY_HOST, "api.anthropic.com", "官方主机常量")
    # 端点判定：空白与官方写法为真；主机名精确比较，大小写与尾点归一，端口与路径忽略。
    for value in (None, "", "   ", "https://api.anthropic.com", "https://API.ANTHROPIC.COM",
                  "https://api.anthropic.com.", "https://API.ANTHROPIC.COM.",
                  "https://api.anthropic.com:8443/v1", "api.anthropic.com",
                  "http://api.anthropic.com/v1", " https://api.anthropic.com "):
        checked += _expect_value(_is_first_party_base_url(value), True, f"官方端点 {value!r}")
    for value in ("https://api.anthropic.com.evil.example",
                  "https://api.anthropic.com@proxy.example",
                  "https://evil.example/api.anthropic.com",
                  "https://[::1", "https://[::1]", "https://evil.example"):
        checked += _expect_value(_is_first_party_base_url(value), False, f"非官方端点 {value!r}")
    # 回退开关：未设置取默认；空白与关闭写法为关闭；开启写法为开启。
    checked += _expect_value((_server_side_fallback({}, True, strict=True),
                              _server_side_fallback({}, False, strict=True)),
                             (True, False), "未设置取默认")
    for raw in ("", "  ", "off", " OFF ", "0", "no", "false"):
        checked += _expect_value(
            _server_side_fallback({"BOSS_HARNESS_SERVER_FALLBACK": raw}, True, strict=True),
            False, f"关闭写法 {raw!r}")
    for raw in ("1", "TRUE", "Yes", "on", "  On  "):
        checked += _expect_value(
            _server_side_fallback({"BOSS_HARNESS_SERVER_FALLBACK": raw}, False, strict=True),
            True, f"开启写法 {raw!r}")
    # 未知取值：严格模式失败且不回显原文；非严格模式回退默认。
    checked += _expect_error(
        lambda: _server_side_fallback(
            {"BOSS_HARNESS_SERVER_FALLBACK": "mystery-value-9"}, True, strict=True),
        "未知取值严格失败")
    checked += _expect_value(
        (_server_side_fallback({"BOSS_HARNESS_SERVER_FALLBACK": "mystery-value-9"}, True,
                               strict=False),
         _server_side_fallback({"BOSS_HARNESS_SERVER_FALLBACK": "mystery-value-9"}, False,
                               strict=False)),
        (True, False), "未知取值回退默认")
    checked += _expect_value((frozenset(_SWITCH_ON), frozenset(_SWITCH_OFF)),
                             (frozenset({"1", "true", "yes", "on"}),
                              frozenset({"0", "false", "no", "off"})), "开关集合")
    return checked


def _base_url_checks() -> int:
    checked = _expect_value(_MAX_BASE_URL, 2048, "端点长度上限")
    anthropic_invalid = {
        "BOSS_HARNESS_PROVIDER": "anthropic",
        "ANTHROPIC_API_KEY": "sk-anthropic-fixture",
    }
    checked += _expect_value(_normalized_base_url("http://127.0.0.1:8080/v1"),
                             "http://127.0.0.1:8080/v1", "端点 IPv4 回环")
    for case in ENDPOINT_CASES:
        checked += _expect_value(
            _normalized_base_url(case.raw),
            case.normalized,
            f"共享端点用例 {case.label}",
        )
        if case.normalized is None:
            checked += _expect_code(
                lambda raw=case.raw: resolve_config(
                    {**anthropic_invalid, "ANTHROPIC_BASE_URL": raw}),
                "MODEL_ENDPOINT_INVALID",
                f"Anthropic 共享端点用例 {case.label}",
                absent=ENDPOINT_SECRETS,
            )
        else:
            checked += _expect_value(
                resolve_config(
                    {**anthropic_invalid, "ANTHROPIC_BASE_URL": case.raw}).base_url,
                case.normalized,
                f"Anthropic 共享端点用例 {case.label}",
            )
    checked += _expect_value(
        resolve_config({
            "BOSS_HARNESS_PROVIDER": "none",
            "ANTHROPIC_BASE_URL": "https://user:fixture-secret@example.com/v1",
        }).provider,
        "none", "none 线路忽略无关的不安全端点")
    openai = {
        "BOSS_HARNESS_PROVIDER": "openai",
        "BOSS_HARNESS_MODEL": "gpt-fixture",
        "BOSS_HARNESS_OPENAI_API_KEY": "sk-openai-fixture",
    }
    for case in ENDPOINT_CASES:
        if case.normalized is None:
            checked += _expect_code(
                lambda raw=case.raw: resolve_config(
                    {**openai, "BOSS_HARNESS_OPENAI_BASE_URL": raw}, "openai"),
                "MODEL_ENDPOINT_INVALID",
                f"OpenAI 共享端点用例 {case.label}",
                absent=ENDPOINT_SECRETS,
            )
        else:
            checked += _expect_value(
                resolve_config(
                    {**openai, "BOSS_HARNESS_OPENAI_BASE_URL": case.raw}, "openai").base_url,
                case.normalized,
                f"OpenAI 共享端点用例 {case.label}",
            )
    return checked


def _cache_outcome(env: dict[str, str], *, strict: bool = True) -> object:
    """返回解析结果；失败时返回错误码，让期望不符的用例带着自己的标签报告。"""
    try:
        return _prompt_cache(env, strict=strict)
    except ModelConfigError as error:
        return error.code


def _cache_checks() -> int:
    name = "BOSS_HARNESS_PROMPT_CACHE"
    # 提示缓存开关：未设置与空白都是开启（与回退开关的「空值为关闭」不同）。
    checked = _expect_value((_cache_outcome({}), _cache_outcome({}, strict=False)),
                            (True, True), "缓存开关未设置为开启")
    for raw in ("", "  ", "\t\n"):
        checked += _expect_value(_cache_outcome({name: raw}), True, f"缓存开关空白 {raw!r}")
    for raw in ("1", "TRUE", "Yes", "on", "  On  "):
        checked += _expect_value(_cache_outcome({name: raw}), True, f"缓存开启写法 {raw!r}")
    for raw in ("0", "FALSE", "No", "off", "  Off  "):
        checked += _expect_value(_cache_outcome({name: raw}), False, f"缓存关闭写法 {raw!r}")
    # 拼错的关闭写法不得被当作开启：网关拒绝该字段时，用户以为已经关闭。
    for raw in ("offf", "disabled", "none", "2", "o ff"):
        checked += _expect_value(_cache_outcome({name: raw}), "MODEL_PROMPT_CACHE_INVALID",
                                 f"缓存开关近似写法 {raw!r}")
    checked += _expect_code(lambda: _prompt_cache({name: "mystery-value-9"}, strict=True),
                            "MODEL_PROMPT_CACHE_INVALID", "缓存开关未知取值不回显原文",
                            absent="mystery-value-9")
    checked += _expect_value(_cache_outcome({name: "mystery-value-9"}, strict=False), True,
                             "缓存开关非严格按默认")
    # 两个开关互不影响：关闭回退不关闭缓存。
    checked += _expect_value(_cache_outcome({"BOSS_HARNESS_SERVER_FALLBACK": "off"}), True,
                             "缓存开关不读取回退开关")
    return checked


def _resolved_cache(env: dict[str, str], provider: str | None = None) -> object:
    """返回解析出的缓存开关；失败时返回错误码，让期望不符的用例带着自己的标签报告。"""
    try:
        return resolve_config(env, provider).prompt_cache
    except ModelConfigError as error:
        return error.code


def _ttl_outcome(env: dict[str, str], *, provider: str = "anthropic",
                 strict: bool = True) -> object:
    try:
        return _prompt_cache_ttl(env, provider=provider, strict=strict)
    except ModelConfigError as error:
        return error.code


def _key_outcome(env: dict[str, str]) -> object:
    try:
        return _prompt_cache_key(env)
    except ModelConfigError as error:
        return error.code


def _cache_option_checks() -> int:
    ttl_name = "BOSS_HARNESS_PROMPT_CACHE_TTL"
    key_name = "BOSS_HARNESS_PROMPT_CACHE_KEY"
    # 保留时长：默认不发送；每条线路只接受自己的取值，大小写与空白归一。
    checked = _expect_value((_ttl_outcome({}), _ttl_outcome({}, strict=False)),
                            (None, None), "缓存时长未设置时不发送")
    for raw in ("", "  ", "\t\n"):
        checked += _expect_value(_ttl_outcome({ttl_name: raw}), None,
                                 f"缓存时长空白不发送 {raw!r}")
    for raw in ("5m", " 5M ", "1H"):
        checked += _expect_value(_ttl_outcome({ttl_name: raw}), raw.strip().lower(),
                                 f"Anthropic 缓存时长 {raw!r}")
    for raw in ("30m", " 30M ", "1h"):
        checked += _expect_value(
            _ttl_outcome({ttl_name: raw}, provider="openai"), raw.strip().lower(),
            f"OpenAI 缓存时长 {raw!r}")
    checked += _expect_value(_ttl_outcome({ttl_name: "30m"}), "MODEL_PROMPT_CACHE_TTL_INVALID",
                             "Anthropic 拒绝 OpenAI 专属时长")
    checked += _expect_value(_ttl_outcome({ttl_name: "5m"}, provider="openai"),
                             "MODEL_PROMPT_CACHE_TTL_INVALID",
                             "OpenAI 拒绝 Anthropic 专属时长")
    checked += _expect_value(_ttl_outcome({ttl_name: "mystery-value-9"}, strict=False), None,
                             "缓存时长非严格回退不发送")
    checked += _expect_value(_ttl_outcome({ttl_name: "mystery-value-9"}, provider="none",
                                          strict=False), None,
                             "none 线路不发送缓存时长")
    checked += _expect_code(
        lambda: _prompt_cache_ttl({ttl_name: "mystery-value-9"}, provider="anthropic",
                                  strict=True),
        "MODEL_PROMPT_CACHE_TTL_INVALID", "缓存时长未知取值不回显原文",
        absent="mystery-value-9")
    # 路由键开关：默认关闭；关闭/空白与开启写法均接受，未知取值失败且不回显。
    for env in ({}, {key_name: ""}, {key_name: "  "}, {key_name: "0"},
                {key_name: "FALSE"}, {key_name: " no "}, {key_name: "off"}):
        checked += _expect_value(_key_outcome(env), False, f"缓存键默认关闭 {env!r}")
    for env in ({key_name: "1"}, {key_name: "TRUE"}, {key_name: " yes "},
                {key_name: "on"}, {"BOSS_HARNESS_OPENAI_PROMPT_CACHE_KEY": "on"}):
        checked += _expect_value(_key_outcome(env), True, f"缓存键开启写法 {env!r}")
    checked += _expect_value(_key_outcome({key_name: "mystery-value-9"}),
                             "MODEL_PROMPT_CACHE_KEY_INVALID", "缓存键未知取值")
    checked += _expect_code(
        lambda: _prompt_cache_key({key_name: "mystery-value-9"}),
        "MODEL_PROMPT_CACHE_KEY_INVALID", "缓存键未知取值不回显原文",
        absent="mystery-value-9")
    return checked


def _model_env_checks() -> int:
    checked = _expect_value((DEFAULT_MAX_TOKENS, DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS,
                             MAX_MODEL_REQUEST_TIMEOUT_SECONDS),
                            (64000, 600, 3600), "默认预算常量")
    # 请求时限：未设置与纯空白取默认，去掉首尾空白后按整数解析，1 与 3600 都在界内。
    timeout_name = "BOSS_HARNESS_MODEL_REQUEST_TIMEOUT_SECONDS"
    checked += _expect_value(_request_timeout_seconds({}),
                             DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS, "时限缺省")
    for raw in ("", "   "):
        checked += _expect_value(_request_timeout_seconds({timeout_name: raw}),
                                 DEFAULT_MODEL_REQUEST_TIMEOUT_SECONDS, f"时限空白 {raw!r}")
    checked += _expect_value((_request_timeout_seconds({timeout_name: " 30 "}),
                              _request_timeout_seconds({timeout_name: "1"}),
                              _request_timeout_seconds({timeout_name: "3600"}),
                              _request_timeout_seconds({timeout_name: " 600 "})),
                             (30, 1, 3600, 600), "时限取值")
    for raw, absent in (("0", None), ("3601", "3601"), ("-5", "-5"), ("soon", "soon"),
                        ("\U00010D44", None), ("４", None)):
        checked += _expect_code(
            lambda raw=raw: _request_timeout_seconds({timeout_name: raw}),
            "MODEL_REQUEST_TIMEOUT_INVALID", f"时限非法 {raw!r}", absent=absent)
    # 停滞时限：未设置与纯空白取默认 120，1 与 3600 在界内，越界与非法写法不回显原文。
    checked += _expect_value(
        (DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS, MAX_MODEL_STREAM_STALL_TIMEOUT_SECONDS),
        (120, 3600), "停滞时限默认常量")
    stall_name = "BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS"
    checked += _expect_value(_stream_stall_timeout({}),
                             DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS, "停滞时限缺省")
    for raw in ("", "   "):
        checked += _expect_value(_stream_stall_timeout({stall_name: raw}),
                                 DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS,
                                 f"停滞时限空白 {raw!r}")
    checked += _expect_value((_stream_stall_timeout({stall_name: " 1 "}),
                              _stream_stall_timeout({stall_name: "120"}),
                              _stream_stall_timeout({stall_name: "3600"})),
                             (1, 120, 3600), "停滞时限取值")
    for raw, absent in (("0", None), ("3601", "3601"), ("-5", "-5"), ("later", "later"),
                        ("\U00010D44", None), ("４", None)):
        checked += _expect_code(
            lambda raw=raw: _stream_stall_timeout({stall_name: raw}),
            "MODEL_STREAM_STALL_TIMEOUT_INVALID", f"停滞时限非法 {raw!r}", absent=absent)
    # 输出上限：未设置与纯空白取默认，去掉首尾空白后按正整数解析，错误不回显原文。
    tokens_name = "BOSS_HARNESS_MAX_TOKENS"
    checked += _expect_value(_max_tokens({}), DEFAULT_MAX_TOKENS, "上限缺省")
    for raw in ("", "  "):
        checked += _expect_value(_max_tokens({tokens_name: raw}),
                                 DEFAULT_MAX_TOKENS, f"上限空白 {raw!r}")
    checked += _expect_value((_max_tokens({tokens_name: " 1 "}),
                              _max_tokens({tokens_name: "128000"})),
                             (1, 128000), "上限取值")
    for raw, absent in (("0", None), ("-1", "-1"), ("lots", "lots"),
                        ("\U00010D44", None), ("４", None)):
        checked += _expect_code(
            lambda raw=raw: _max_tokens({tokens_name: raw}),
            "MODEL_MAX_TOKENS_INVALID", f"上限非法 {raw!r}", absent=absent)
    # 模型变量：按顺序取第一个去空白后非空的值；纯空白不遮蔽后续变量。
    checked += _expect_value((_configured_model({}, "A"), _configured_model({"A": "  "}, "A")),
                             ("", ""), "模型变量缺省")
    checked += _expect_value(_configured_model({"A": "  ", "B": " model-b "}, "A", "B"),
                             "model-b", "模型变量跳过空白")
    checked += _expect_value(_configured_model({"A": "model-a", "B": "model-b"}, "A", "B"),
                             "model-a", "模型变量优先级")
    checked += _expect_value((_has_configured_value({}, "A", "B"),
                              _has_configured_value({"A": " ", "B": ""}, "A", "B"),
                              _has_configured_value({"A": " ", "B": "x"}, "A", "B")),
                             (False, False, True), "凭据存在判定")
    # Anthropic 凭据：两项去空白后任一非空即可；空键占位不遮蔽令牌。
    checked += _expect_value(has_anthropic_credential({}), False, "Anthropic 凭据缺省")
    checked += _expect_value((has_anthropic_credential({"ANTHROPIC_API_KEY": "k"}),
                              has_anthropic_credential({"ANTHROPIC_AUTH_TOKEN": "t"})),
                             (True, True), "Anthropic 单项凭据")
    checked += _expect_value(has_anthropic_credential(
        {"ANTHROPIC_API_KEY": "  ", "ANTHROPIC_AUTH_TOKEN": "t"}), True, "空键不遮蔽令牌")
    checked += _expect_value(has_anthropic_credential(
        {"ANTHROPIC_API_KEY": "  ", "ANTHROPIC_AUTH_TOKEN": " "}), False, "Anthropic 全空白")
    return checked


def _default_model_env(openai_env: dict[str, str], directory: str) -> dict[str, str]:
    """缺省模型解析用的 OpenAI 环境：指向不存在的 Codex 文件，走默认模型。"""
    return {**openai_env,
            "BOSS_HARNESS_CODEX_CONFIG": str(Path(directory) / "missing.toml"),
            "BOSS_HARNESS_MODEL": "", "BOSS_HARNESS_OPENAI_MODEL": ""}


def _resolve_checks() -> int:
    checked = _expect_value(sorted(_EXPLICIT_PROVIDERS),
                            ["anthropic", "codex", "none", "openai"], "显式线路集合")
    anthropic_env = {"ANTHROPIC_API_KEY": "sk-test"}
    # 线路优先级：显式参数 > 环境变量 > 按凭据自动选择；空白凭据不算已配置。
    checked += _expect_value(
        resolve_config({**anthropic_env, "BOSS_HARNESS_PROVIDER": "anthropic"}, "none").provider,
        "none", "显式参数优先")
    checked += _expect_value(
        resolve_config({**anthropic_env, "BOSS_HARNESS_PROVIDER": "none"}).provider,
        "none", "环境变量线路")
    checked += _expect_value(resolve_config(anthropic_env).provider, "anthropic", "凭据自动选择")
    checked += _expect_value((resolve_config({}).provider,
                              resolve_config({"ANTHROPIC_API_KEY": "  ",
                                              "ANTHROPIC_AUTH_TOKEN": ""}).provider),
                             ("none", "none"), "无凭据退回 none")
    checked += _expect_value(resolve_config({"BOSS_HARNESS_PROVIDER": "auto"}).provider,
                             "none", "auto 按自动选择")
    openai_env = {
        "BOSS_HARNESS_MODEL": "gpt-x",
        "BOSS_HARNESS_OPENAI_BASE_URL": "https://openai.example/v1",
        "BOSS_HARNESS_OPENAI_API_KEY": "sk-openai-9",
    }
    codex_config = resolve_config({**openai_env, "BOSS_HARNESS_PROVIDER": "codex"})
    checked += _expect_value((codex_config.provider, codex_config.base_url),
                             ("openai", "https://openai.example/v1"), "codex 别名")
    checked += _expect_code(lambda: resolve_config({"BOSS_HARNESS_PROVIDER": "bogus-line"}),
                            "MODEL_PROVIDER_UNKNOWN", "未知线路", absent="bogus-line")
    # 模型覆盖顺序：命令行 > 通用环境变量 > 线路专属变量 > 默认。
    checked += _expect_value(
        resolve_config(anthropic_env, model_override="cmd-model").model,
        "cmd-model", "命令行模型优先")
    checked += _expect_value(
        resolve_config({**anthropic_env, "BOSS_HARNESS_MODEL": "env-model",
                        "BOSS_HARNESS_ANTHROPIC_MODEL": "line-model"}).model,
        "env-model", "通用模型变量")
    checked += _expect_value(
        resolve_config({**anthropic_env, "BOSS_HARNESS_ANTHROPIC_MODEL": " line-model "}).model,
        "line-model", "线路专属模型变量")
    checked += _expect_value(resolve_config(anthropic_env).model, DEFAULT_MODEL, "模型默认值")
    # Anthropic 线路：端点去空白，思考开关与回退开关按线路严格性生效。
    config = resolve_config({**anthropic_env, "ANTHROPIC_BASE_URL": " https://proxy.example/v1 ",
                             "BOSS_HARNESS_THINKING": "summarized",
                             "BOSS_HARNESS_SERVER_FALLBACK": " 0 "})
    checked += _expect_value(
        (config.base_url, config.thinking, config.server_side_fallback),
        ("https://proxy.example/v1", {"type": "adaptive", "display": "summarized"}, False),
        "Anthropic 线路字段")
    checked += _expect_value(resolve_config(anthropic_env).server_side_fallback,
                             True, "官方端点回退默认")
    checked += _expect_value(
        resolve_config({"BOSS_HARNESS_PROVIDER": "none",
                        "BOSS_HARNESS_SERVER_FALLBACK": "mystery"}).server_side_fallback,
        True, "none 线路不因开关失败")
    checked += _expect_code(
        lambda: resolve_config({**anthropic_env, "BOSS_HARNESS_SERVER_FALLBACK": "mystery"}),
        "MODEL_SERVER_FALLBACK_INVALID", "anthropic 线路严格失败")
    # 提示缓存：默认开启且不随端点变化；只有 anthropic 线路读取并严格校验。
    checked += _expect_value(
        (_resolved_cache(anthropic_env),
         _resolved_cache({**anthropic_env, "ANTHROPIC_BASE_URL": "https://proxy.example/v1"})),
        (True, True), "缓存默认开启且不随端点变化")
    checked += _expect_value(
        _resolved_cache({**anthropic_env, "BOSS_HARNESS_PROMPT_CACHE": " Off "}),
        False, "anthropic 线路关闭缓存")
    checked += _expect_value(
        _resolved_cache({"BOSS_HARNESS_PROVIDER": "none", "BOSS_HARNESS_PROMPT_CACHE": "mystery"}),
        True, "none 线路不因缓存开关失败")
    # 停滞时限走两条真实配置路径：缺省取默认，显式值生效，非法值抛出固定码。
    checked += _expect_value(
        (resolve_config(anthropic_env).stream_stall_timeout,
         resolve_config({**anthropic_env, "BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS": " 45 "})
         .stream_stall_timeout),
        (DEFAULT_MODEL_STREAM_STALL_TIMEOUT_SECONDS, 45), "anthropic 线路停滞时限")
    checked += _expect_code(
        lambda: resolve_config({**anthropic_env,
                                "BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS": "mystery"}),
        "MODEL_STREAM_STALL_TIMEOUT_INVALID", "anthropic 线路停滞时限非法", absent="mystery")
    checked += _expect_code(
        lambda: resolve_config({**anthropic_env, "BOSS_HARNESS_PROMPT_CACHE": "mystery-value-9"}),
        "MODEL_PROMPT_CACHE_INVALID", "anthropic 线路缓存开关严格失败", absent="mystery-value-9")
    checked += _expect_value(
        _resolved_cache({**openai_env, "BOSS_HARNESS_PROMPT_CACHE": "mystery"}, "openai"),
        True, "openai 线路不读取缓存开关")
    # 缓存时长与路由键：显式 opt-in 才进入配置；默认值不改变请求。
    checked += _expect_value(
        (resolve_config(anthropic_env).prompt_cache_ttl,
         resolve_config({**anthropic_env, "BOSS_HARNESS_PROMPT_CACHE_TTL": " 1H "}).prompt_cache_ttl),
        (None, "1h"), "Anthropic 缓存时长默认不发送并支持显式开启")
    checked += _expect_code(
        lambda: resolve_config({**anthropic_env, "BOSS_HARNESS_PROMPT_CACHE_TTL": "mystery-value-9"}),
        "MODEL_PROMPT_CACHE_TTL_INVALID", "Anthropic 缓存时长严格失败",
        absent="mystery-value-9")
    checked += _expect_value(
        (resolve_config({"BOSS_HARNESS_PROVIDER": "none",
                         "BOSS_HARNESS_PROMPT_CACHE_TTL": "mystery"}).prompt_cache_ttl,
         _resolved_cache({"BOSS_HARNESS_PROVIDER": "none",
                          "BOSS_HARNESS_PROMPT_CACHE": "mystery"})),
        (None, True), "none 线路忽略缓存选项")
    openai_default = resolve_config(openai_env, "openai")
    openai_opt_in = resolve_config({
        **openai_env, "BOSS_HARNESS_PROMPT_CACHE_TTL": "30m",
        "BOSS_HARNESS_PROMPT_CACHE_KEY": "on"}, "openai")
    checked += _expect_value(
        (openai_default.prompt_cache_ttl, openai_default.prompt_cache_key,
         openai_opt_in.prompt_cache_ttl, openai_opt_in.prompt_cache_key),
        (None, False, "30m", True), "OpenAI 缓存选项默认关闭并可显式开启")
    checked += _expect_code(
        lambda: resolve_config({**openai_env, "BOSS_HARNESS_PROMPT_CACHE_KEY": "mystery-value-9"},
                               "openai"),
        "MODEL_PROMPT_CACHE_KEY_INVALID", "OpenAI 缓存键严格失败", absent="mystery-value-9")
    checked += _expect_code(
        lambda: resolve_config({**openai_env, "BOSS_HARNESS_PROMPT_CACHE_TTL": "mystery-value-9"},
                               "openai"),
        "MODEL_PROMPT_CACHE_TTL_INVALID", "OpenAI 缓存时长严格失败", absent="mystery-value-9")
    # OpenAI：完整显式配置跳过 Codex 文件；缺项时缺失文件按未配置处理。
    with TemporaryDirectory() as directory:
        full = {**openai_env, "BOSS_HARNESS_CODEX_CONFIG": directory}
        openai_config = resolve_config(full, "openai")
        checked += _expect_value(
            (openai_config.provider, openai_config.model, openai_config.api_key.get(),
             "sk-openai-9" in repr(openai_config)),
            ("openai", "gpt-x", "sk-openai-9", False), "OpenAI 完整显式配置")
        missing = {"BOSS_HARNESS_CODEX_CONFIG": str(Path(directory) / "missing.toml")}
        checked += _expect_code(lambda: resolve_config(missing, "openai"),
                                "MODEL_ENDPOINT_MISSING", "OpenAI 缺端点")
        checked += _expect_code(
            lambda: resolve_config({**missing,
                                    "BOSS_HARNESS_OPENAI_BASE_URL": "https://openai.example/v1"},
                                   "openai"),
            "MODEL_CREDENTIAL_MISSING", "OpenAI 缺凭据")
        default_model = resolve_config(
            {**missing, "BOSS_HARNESS_OPENAI_BASE_URL": "https://openai.example/v1",
             "BOSS_HARNESS_OPENAI_API_KEY": "sk-openai-9"}, "openai")
        checked += _expect_value(default_model.model, DEFAULT_MODEL, "OpenAI 模型默认值")
        checked += _expect_value(
            resolve_config({**_default_model_env(openai_env, directory),
                            "BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS": " 90 "},
                           "openai").stream_stall_timeout,
            90, "openai 线路停滞时限")
        if sys.version_info >= (3, 11):
            codex_file = Path(directory) / "codex.toml"
            codex_env = {
                "BOSS_HARNESS_PROVIDER": "openai",
                "BOSS_HARNESS_CODEX_CONFIG": str(codex_file),
            }
            codex_file.write_text(
                'model = "gpt-codex-fixture"\n'
                'model_provider = "fixture"\n'
                "\n"
                "[model_providers.fixture]\n"
                'base_url = "  HTTPS://API.Codex.Example:443/v1/  "\n'
                'experimental_bearer_token = "sk-codex-fixture"\n'
                'wire_api = "responses"\n',
                encoding="utf-8",
            )
            codex_config = resolve_config(codex_env, "openai")
            checked += _expect_value(
                (codex_config.base_url, codex_config.api_key.get()),
                ("https://api.codex.example/v1/", "sk-codex-fixture"),
                "Codex profile 合法端点规范化",
            )
            for raw, absent in (
                ("https://user:fixture-secret@example.com/v1", "fixture-secret"),
                ("https://example.com/v1?api_key=fixture-token", "fixture-token"),
                ("https://example.com/v1#fixture-fragment", "fixture-fragment"),
                ("\u00a0https://example.com/v1", "\u00a0https://example.com/v1"),
            ):
                codex_file.write_text(
                    'model = "gpt-codex-fixture"\n'
                    'model_provider = "fixture"\n'
                    "\n"
                    "[model_providers.fixture]\n"
                    f'base_url = "{raw}"\n'
                    'experimental_bearer_token = "sk-codex-fixture"\n',
                    encoding="utf-8",
                )
                checked += _expect_code(
                    lambda: resolve_config(codex_env, "openai"),
                    "MODEL_ENDPOINT_INVALID",
                    f"Codex profile 不安全端点 {raw!r}",
                    absent=(absent, "sk-codex-fixture"),
                )
    return checked


def check_provider_config() -> int:
    module = _read(MODULE)
    checked = _expect(HOST_FRAGMENTS, module, MODULE)
    checked += _expect(SWITCH_FRAGMENTS, module, MODULE)
    checked += _expect(CACHE_FRAGMENTS, module, MODULE)
    checked += _expect(CACHE_OPTION_FRAGMENTS, module, MODULE)
    checked += _expect(TIMEOUT_FRAGMENTS, module, MODULE)
    checked += _expect(STALL_TIMEOUT_FRAGMENTS, module, MODULE)
    checked += _expect(TOKENS_FRAGMENTS, module, MODULE)
    # 环境变量先过 ASCII 数字文法，避免 3.14 的 Unicode 16 新增数字改变接受集合。
    if "_ASCII_INT = re.compile(" not in module:
        raise ValueError(f"{MODULE} 必须固定 ASCII 数字文法")
    checked += 1
    checked += _expect(MODEL_HELPER_FRAGMENTS, module, MODULE)
    checked += _expect(PROVIDER_FRAGMENTS, module, MODULE)
    checked += _expect(OPENAI_FRAGMENTS, module, MODULE)
    checked += _expect(BASE_URL_FRAGMENTS, module, MODULE)
    # 固定建议文案必须区分内核 CLI 与桌面端的自动选择口径，避免把「取消设置」
    # 当成通用建议误导桌面用户以为会自动切换到其他线路。
    checked += _expect(PROVIDER_HINT_FRAGMENTS, _read(CONFIG_ERRORS), CONFIG_ERRORS)
    checked += _behavior_checks()
    checked += _base_url_checks()
    checked += _cache_checks()
    checked += _cache_option_checks()
    checked += _model_env_checks()
    checked += _resolve_checks()
    return checked + 1


def main() -> int:
    try:
        checked = check_provider_config()
    except ValueError as error:
        print(f"模型配置边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"模型配置边界一致：{checked} 项端点、回退、缓存开关、时限、上限、凭据与线路解析防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
