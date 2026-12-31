"""模型配置的固定错误原因；说明与建议不接受配置值或原始异常。"""
from __future__ import annotations

from typing import Literal


ModelConfigErrorCode = Literal[
    "MODEL_PROVIDER_UNKNOWN",
    "MODEL_MAX_TOKENS_INVALID",
    "MODEL_REQUEST_TIMEOUT_INVALID",
    "MODEL_STREAM_STALL_TIMEOUT_INVALID",
    "MODEL_SERVER_FALLBACK_INVALID",
    "MODEL_PROMPT_CACHE_INVALID",
    "MODEL_PROMPT_CACHE_TTL_INVALID",
    "MODEL_PROMPT_CACHE_KEY_INVALID",
    "MODEL_ENDPOINT_MISSING",
    "MODEL_ENDPOINT_INVALID",
    "MODEL_CREDENTIAL_MISSING",
    "MODEL_CODEX_UNREADABLE",
    "MODEL_CODEX_TOML_UNAVAILABLE",
    "MODEL_CODEX_INVALID_TOML",
    "MODEL_CODEX_NOT_FILE",
    "MODEL_CODEX_WIRE_API_UNSUPPORTED",
    "MODEL_CODEX_TOO_LARGE",
    "MODEL_CODEX_TOKEN_INVALID",
]

_DIAGNOSTICS: dict[ModelConfigErrorCode, tuple[str, str]] = {
    "MODEL_PROVIDER_UNKNOWN": (
        "模型供应商取值无法识别。",
        "将 BOSS_HARNESS_PROVIDER 设为 none、anthropic、openai、codex 或 auto。"
        "内核 CLI 取消设置或 auto 时自动选择；桌面端未设置或空白按 openai，"
        "须显式 auto 才自动选择。",
    ),
    "MODEL_MAX_TOKENS_INVALID": (
        "模型输出上限必须是正整数。",
        "将 BOSS_HARNESS_MAX_TOKENS 设为正整数，或取消设置以使用默认值。",
    ),
    "MODEL_REQUEST_TIMEOUT_INVALID": (
        "模型请求总时限必须是 1 到 3600 的整数秒。",
        "将 BOSS_HARNESS_MODEL_REQUEST_TIMEOUT_SECONDS 设为 1 到 3600 的整数，或取消设置以使用默认值。",
    ),
    "MODEL_STREAM_STALL_TIMEOUT_INVALID": (
        "模型流式请求的停滞时限必须是 1 到 3600 的整数秒。",
        "将 BOSS_HARNESS_MODEL_STREAM_STALL_TIMEOUT_SECONDS 设为 1 到 3600 的整数，或取消设置以使用默认值。",
    ),
    "MODEL_SERVER_FALLBACK_INVALID": (
        "服务端回退开关的取值无法识别。",
        "将 BOSS_HARNESS_SERVER_FALLBACK 设为 1、true、yes、on 之一以开启，或 0、false、no、off 之一以关闭，或取消设置以按端点取默认值。",
    ),
    "MODEL_PROMPT_CACHE_INVALID": (
        "提示缓存开关的取值无法识别。",
        "将 BOSS_HARNESS_PROMPT_CACHE 设为 0、false、no、off 之一以关闭，或 1、true、yes、on 之一以开启，或取消设置以使用默认的开启。",
    ),
    "MODEL_PROMPT_CACHE_TTL_INVALID": (
        "提示缓存保留时长的取值无法识别。",
        "将 BOSS_HARNESS_PROMPT_CACHE_TTL 设为当前线路支持的值（Anthropic：5m 或 1h；OpenAI：30m 或 1h），或取消设置以保持默认请求体不变。",
    ),
    "MODEL_PROMPT_CACHE_KEY_INVALID": (
        "OpenAI 提示缓存键开关的取值无法识别。",
        "将 BOSS_HARNESS_PROMPT_CACHE_KEY 设为 0、false、no、off 之一以关闭，或 1、true、yes、on 之一以开启，或取消设置以保持默认关闭。",
    ),
    "MODEL_ENDPOINT_MISSING": (
        "OpenAI 线路缺少端点。",
        "设置 BOSS_HARNESS_OPENAI_BASE_URL，或在有效 Codex profile 的 provider 中配置 base_url。",
    ),
    "MODEL_ENDPOINT_INVALID": (
        "模型端点格式不安全或不合法。",
        "仅使用 http:// 或 https:// 地址，并移除用户名、密码、查询参数、片段、分号路径参数与点段；"
        "主机使用标准 IPv4、IPv6 或 punycode 域名，凭据请单独配置。",
    ),
    "MODEL_CREDENTIAL_MISSING": (
        "OpenAI 线路缺少凭据。",
        "设置 BOSS_HARNESS_OPENAI_API_KEY，或在有效 Codex profile 的 provider 中配置 experimental_bearer_token 或 env_key 指向的环境变量。",
    ),
    "MODEL_CODEX_UNREADABLE": (
        "无法读取 Codex 模型配置文件。",
        "核对 BOSS_HARNESS_CODEX_CONFIG、CODEX_HOME 或默认 Codex 配置的路径与读取权限。",
    ),
    "MODEL_CODEX_TOML_UNAVAILABLE": (
        "当前 Python 解释器无法解析 Codex TOML 配置。",
        "改用 Python 3.11 或更高版本，或显式设置 OpenAI 模型、端点与凭据以跳过该文件。",
    ),
    "MODEL_CODEX_INVALID_TOML": (
        "Codex 模型配置的 TOML 格式无效。",
        "检查 Codex 配置的 TOML 语法与 UTF-8 编码；完整显式模型配置可跳过该文件。",
    ),
    "MODEL_CODEX_NOT_FILE": (
        "Codex 模型配置路径不是普通文件。",
        "将 BOSS_HARNESS_CODEX_CONFIG 指向配置文件，或核对 CODEX_HOME 下的 config.toml。",
    ),
    "MODEL_CODEX_WIRE_API_UNSUPPORTED": (
        "Codex 模型配置的 wire_api 不受支持。",
        "本内核仅支持 OpenAI Responses；选择支持 Responses 的端点并将 wire_api 设为 responses，或使用完整显式 OpenAI 配置跳过该文件。",
    ),
    "MODEL_CODEX_TOO_LARGE": (
        "Codex 模型配置文件超过大小上限。",
        "配置文件不得超过 1 MiB；精简 Codex 配置或改用完整显式 OpenAI 配置跳过该文件。",
    ),
    "MODEL_CODEX_TOKEN_INVALID": (
        "Codex 模型配置的 experimental_bearer_token 不是字符串。",
        "把 experimental_bearer_token 写成带引号的字符串，或改用 env_key 指向的环境变量提供凭据。",
    ),
}


class ModelConfigError(ValueError):
    """可按固定码诊断的解析错误；保持既有 ValueError 捕获方式。"""

    def __init__(self, code: ModelConfigErrorCode) -> None:
        self.code = code
        self.message, self.hint = _DIAGNOSTICS[code]
        super().__init__(self.message + self.hint)
