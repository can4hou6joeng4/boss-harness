"""凭据的包装与错误文本脱敏。

存在理由：治理文档要求凭据不得进入代码、测试样例或公开日志。只给 dataclass 字段加
`repr=False` 是不够的——`dataclasses.asdict()` 无视它，会把字段值原样吐出来；一旦有人为了
日志或快照写一行 `json.dumps(asdict(config))`，凭据就明文落盘了。

`Secret` 把这件事变成结构性保证：
- `repr` / `str` 一律输出 `<redacted>`，误打进日志也拿不到明文；
- 它不是可 JSON 序列化的对象，`json.dumps(asdict(config))` 会直接失败，而不是安静地泄漏。

`redact_secrets` 是第二道网：错误文本常被写进会话文件并推给外壳，若上游把它回显过的
Authorization 或 api_key 带回来，这里会把它抹掉。
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote

#: 常见凭据形态：Bearer / Basic / Digest / Token 及其他 token68 scheme 认证头、Cookie / Set-Cookie 头、厂商密钥与 JWT / PEM
#: 私钥、URL userinfo、以及 key/token/secret/password 的赋值形式。词边界固定为 ASCII：
#: ``\b`` 的接受集合随 Unicode 版本扩大（3.14 的 Unicode 16.0 新增 Garay 等数字），新增
#: 字符会吞掉凭据前的边界，让同一文本在不同解释器上脱敏结果不同。厂商前缀按各自公开格式
#: 固定长度（AWS / Google / GitHub / GitLab / npm / PyPI / Slack / Docker / SendGrid，以及
#: Groq / xAI / Perplexity / Replicate / Fireworks / Anyscale 等模型服务，和 Notion / Shopify /
#: Figma / Linear / Mailgun / Postman / PlanetScale / Doppler / Twilio / RubyGems 等 SaaS）；
#: AWS / Google / HuggingFace 等短密钥低于通用长令牌阈值，不能只靠高熵字符串启发式识别。
#: PEM 块由固定 armor 定界，整块替换，不要求 BEGIN 前有词边界。赋值键允许
#: 以 `_` / `-` 连接的复合形式（CLIENT_SECRET、AWS_SECRET_ACCESS_KEY），起始边界只看
#: ASCII 字母数字，避免把下划线当成词边界而漏掉凭据。
#:
#: Cookie / Set-Cookie 的头部值可以包含引号（``a="1"; sid=...``，或 JSON 日志里带转义的
#: 引号）。边界按值的起始字符区分：以引号开头且闭合引号后只剩 JSON 结构符或行尾时，按
#: 引号串替换并保留引号；否则整行都是头部值，一直替换到行尾，避免在头部中间的引号处
#: 提前结束、把其后的凭据原样留下。
#:
#: key/token/secret/password 的赋值形式同样区分引号：引号串整段替换并保留引号，允许其中
#: 出现空格与转义引号；裸值接受 6 个以上的 token68 / base64 字符（含 `+` / `/` / `=` 与
#: `~`）并保留 `%` 编码，避免把普通正文当成凭据，也避免在 base64 凭据的 `+` 处提前截断、
#: 只抹掉前缀而把其余片段留在日志里。
#:
#: RFC 9110 的 auth-scheme 是 token（`1*tchar`），字符集为
#: ``!#$%&'*+-.^_`|~`` 与 ASCII 字母数字；因此 `Custom.Scheme`、`SigV4+AWS.1` 等合法
#: scheme 也必须识别并保留 scheme 本身。嵌套 JSON 字符串只做有界解码，敏感键的值按原
#: 转义层级重新编码，既保持外层 JSON 合法，也不会无界展开深层输入。
_AUTH_TOKEN_CHARS = r"A-Za-z0-9!#$%&'*+\-.^_`|~"
_PATTERNS = (
    re.compile(
        r"(?i)(?<![A-Za-z0-9_])(bearer|basic)\s+[A-Za-z0-9._\-+/=~]{6,}"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)(digest|token)\s+[^\n]+"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)"
        r"(?!(?i:bearer|basic|digest|token)(?![" + _AUTH_TOKEN_CHARS + r"]))"
        r"([A-Za-z][" + _AUTH_TOKEN_CHARS + r"]*)\s+[^\n]{6,}"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)"
        r"(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)"
        r"(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(\")([A-Za-z0-9._\-+/=~]{6,})\""
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(')([A-Za-z0-9._\-+/=~]{6,})'"
    ),
    re.compile(
        r"(?i)(?:"
        r"(?<![A-Za-z0-9_])(?:"
        r"(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ABIA|ACCA)[0-9A-Z]{16}"
        r"|AIza[0-9A-Za-z_-]{35}"
        r"|gh[pousr]_[A-Za-z0-9]{36,}"
        r"|github_pat_[A-Za-z0-9_]{22,}"
        r"|hf_[A-Za-z0-9]{30,}"
        r"|gsk_[A-Za-z0-9]{40,}"
        r"|xai-[A-Za-z0-9]{40,}"
        r"|pplx-[A-Za-z0-9]{30,}"
        r"|r8_[A-Za-z0-9]{30,}"
        r"|fw_[A-Za-z0-9]{30,}"
        r"|esecret_[A-Za-z0-9]{20,}"
        r"|secret_[A-Za-z0-9]{43,}"
        r"|shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}"
        r"|GOCSPX-[A-Za-z0-9_-]{20,}"
        r"|figd_[A-Za-z0-9_-]{20,}"
        r"|lin_api_[A-Za-z0-9]{40,}"
        r"|key-[A-Za-z0-9]{32,}"
        r"|PMAK-[A-Za-z0-9_-]{20,}"
        r"|pscale_(?:pw|tkn)_[A-Za-z0-9_-]{20,}"
        r"|dp\.(?:pt|st|sa|scim|audit)\.[A-Za-z0-9_-]{40,}"
        r"|SK[0-9a-fA-F]{32}"
        r"|rubygems_[A-Za-z0-9]{48}"
        r"|xox[abposr]-[A-Za-z0-9-]{10,}"
        r"|(?:sk|pk|rk)-(?:live_|test_)?[A-Za-z0-9._\-]{6,}"
        r"|(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"
        r"|gl(?:pat|rt|ptt|dt|soat|ft)-[A-Za-z0-9_-]{20,}"
        r"|atlasv1\.[A-Za-z0-9_-]{20,}"
        r"|whsec_[A-Za-z0-9]{16,}"
        r"|ya29\.[A-Za-z0-9_-]{20,}"
        r"|dop_v1_[A-Za-z0-9]{32,}"
        r"|sbp_[A-Za-z0-9]{20,}"
        r"|npm_[A-Za-z0-9]{30,}"
        r"|pypi-[A-Za-z0-9_-]{20,}"
        r"|xapp-[A-Za-z0-9-]{10,}"
        r"|dckr_pat_[A-Za-z0-9_-]{20,}"
        r"|SG\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"
        r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"
        r")(?![A-Za-z0-9_])"
        r"|(?s:-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----.*?-----END [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----)"
        r")"
    ),
    re.compile(
        # 复合键名（CLIENT_SECRET / AWS_SECRET_ACCESS_KEY / PRIVATE_KEY_ID）以 `_` / `-`
        # 连接，因此赋值键的起始边界只排除 ASCII 字母数字，允许从复合键的中间段开始匹配；
        # 结尾仍要求完整的键名结束，避免把 `secretary=` 当成 `secret=`。
        r"(?i)(?<![A-Za-z0-9])"
        r"(jsessionid|phpsessid|account[_-]?key|shared[_-]?access[_-]?key"
        r"|subscription[_-]?key|functions[_-]?key|session[_-]?id"
        r"|signature(?:[_-]?256)?|sig|connect\.sid"
        r"|api[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|client[_-]?secret"
        r"|api[_-]?secret|app[_-]?secret|consumer[_-]?secret"
        r"|secret[_-]?access[_-]?key|(?:access|secret|private)[_-]?key(?:[_-]?id)?"
        r"|token|secret|password|passwd|passphrase|credentials?)"
        r"(?![A-Za-z0-9_])([\"']?\s*[:=]\s*)"
        r"(?:(\")((?:[^\"\\\n]|\\.){6,})\"|(')((?:[^'\\\n]|\\.){6,})'"
        r"|((?i:sha1|sha256|sha512)=[0-9A-Fa-f]{6,})|([A-Za-z0-9._\-%+/=~]{6,}))"
    ),
    re.compile(r"(?i)(?<![A-Za-z0-9_])(cookie|set-cookie)(?![A-Za-z0-9_])"
               r"([\"']?\s*[:=]\s*)"
               r"(?:(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"
               r"|(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"
               r"|([^\n]+))"),
    re.compile(r"(?i)(?<![A-Za-z0-9_])([a-z][a-z0-9+.-]*://)"
               r"[^\[\]/\s:@]+:[^\[\]/\s@]+@"),
)

_REDACTED = "<redacted>"
_ASSIGNMENT_KEY = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"(?:jsessionid|phpsessid|account[_-]?key|shared[_-]?access[_-]?key"
    r"|subscription[_-]?key|functions[_-]?key|session[_-]?id"
    r"|signature(?:[_-]?256)?|sig|connect\.sid"
    r"|api[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|client[_-]?secret"
    r"|api[_-]?secret|app[_-]?secret|consumer[_-]?secret"
    r"|secret[_-]?access[_-]?key|(?:access|secret|private)[_-]?key(?:[_-]?id)?"
    r"|token|secret|password|passwd|passphrase|credentials?)"
    r"(?![A-Za-z0-9_])"
)
_MAX_JSON_REDACT_DEPTH = 8
_MAX_JSON_REDACT_LAYERS = 4
_MAX_JSON_REDACT_NODES = 2048
_MAX_JSON_REDACT_CHARS = 262144


class Secret:
    """一次性凭据的包装；取值必须显式调用 `get()`。

    刻意**不写成 dataclass**：`dataclasses.asdict()` 会递归进 dataclass 并把字段值原样取出
    （这正是它绕过 `repr=False` 的原因）。普通对象它只做一次 deepcopy，于是
    `json.dumps(asdict(config))` 会因为「对象不可 JSON 序列化」直接失败，而不是安静地泄漏明文。
    """

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def get(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __repr__(self) -> str:
        return _REDACTED

    __str__ = __repr__


def _redact_auth_header(match: re.Match[str]) -> str:
    """Bearer / Basic 保留 scheme；头部认证保留头名与 scheme（含自定义 scheme），值整段替换。

    引号包裹的头部值整段替换并保留引号，JSON 键名后的引号也归入分隔符。
    """
    if match.group(1):
        return f"{match.group(1)} {_REDACTED}"
    if match.group(2):
        return f"{match.group(2)}{match.group(3)}{match.group(4)} {_REDACTED}"
    if match.group(5):
        return f"{match.group(5)}{match.group(6)}{match.group(7)} {_REDACTED}"
    if match.group(8):
        quote = match.group(10)
        return f"{match.group(8)}{match.group(9)}{quote}{_REDACTED}{quote}"
    if match.group(12):
        quote = match.group(14)
        return f"{match.group(12)}{match.group(13)}{quote}{_REDACTED}{quote}"
    if match.group(16):
        quote = match.group(17)
        return f"{match.group(16)} {quote}{_REDACTED}{quote}"
    quote = match.group(20)
    return f"{match.group(19)} {quote}{_REDACTED}{quote}"


def _redact_assignment(match: re.Match[str]) -> str:
    """按匹配分支替换赋值：引号串保留引号，裸值只替换 token 本体。"""
    quote = match.group(3) or match.group(5) or ""
    return f"{match.group(1)}{match.group(2)}{quote}{_REDACTED}{quote}"


def _redact_cookie_header(match: re.Match[str]) -> str:
    """按匹配分支替换 Cookie / Set-Cookie 值：引号串保留引号，其余整行替换。"""
    quote = match.group(3) or match.group(5) or ""
    return f"{match.group(1)}{match.group(2)}{quote}{_REDACTED}{quote}"


def _json_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    """按位置应用互不重叠的替换，保留其余字符与空白。"""
    if not edits:
        return text
    parts: list[str] = []
    cursor = 0
    for start, end, replacement in sorted(edits, key=lambda item: item[0]):
        if start < cursor:
            continue
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _redact_json_text(text: str, *, depth: int = 0) -> tuple[str, int]:
    """有界扫描 JSON / 嵌套 JSON 字符串，只替换足够长的敏感键字符串值。"""
    if not text or depth > _MAX_JSON_REDACT_DEPTH or len(text) > _MAX_JSON_REDACT_CHARS:
        return text, 0
    decoder = json.JSONDecoder()
    position = 0
    backslashes = 0
    nodes = 0
    edits: list[tuple[int, int, str]] = []
    count = 0
    while position < len(text):
        char = text[position]
        if char == "\\":
            backslashes += 1
            position += 1
            continue
        if char == '"' and backslashes % 2 == 0:
            try:
                value, string_end = decoder.raw_decode(text, position)
            except (ValueError, RecursionError):
                backslashes = 0
                position += 1
                continue
            if isinstance(value, str):
                next_position = string_end
                while next_position < len(text) and text[next_position] in " \t\r\n":
                    next_position += 1
                if next_position < len(text) and text[next_position] == ":":
                    probe = next_position + 1
                    while probe < len(text) and text[probe] in " \t\r\n":
                        probe += 1
                    if probe < len(text) and text[probe] == '"':
                        try:
                            secret_value, value_end = decoder.raw_decode(text, probe)
                        except (ValueError, RecursionError):
                            secret_value = None
                            value_end = probe
                        if (isinstance(secret_value, str)
                                and _ASSIGNMENT_KEY.fullmatch(value) is not None
                                and len(secret_value) >= 6):
                            edits.append((
                                probe,
                                value_end,
                                json.dumps(_REDACTED, ensure_ascii=False),
                            ))
                            count += 1
                            backslashes = 0
                            position = value_end
                            continue
                if "{" in value or "[" in value:
                    transformed, nested = _redact_json_text(
                        value, depth=depth + 1)
                    if nested:
                        edits.append((
                            position,
                            string_end,
                            json.dumps(transformed, ensure_ascii=False),
                        ))
                        count += nested
                position = string_end
                backslashes = 0
                continue
            backslashes = 0
            position += 1
            continue
        backslashes = 0
        if char in "{[":
            nodes += 1
            if nodes > _MAX_JSON_REDACT_NODES:
                return _json_edits(text, edits), count
        position += 1
    return _json_edits(text, edits), count


def _redact_nested_json(text: str) -> str:
    """有界处理 JSON 文本及其被转义在字符串里的嵌套 JSON 凭据。"""
    if not text or len(text) > _MAX_JSON_REDACT_CHARS:
        return text
    transformed, count = _redact_json_text(text)
    if count:
        return transformed
    if '"' not in text and '\\"' not in text and '\\u0022' not in text.lower():
        return transformed
    decoded = text
    for layer in range(1, _MAX_JSON_REDACT_LAYERS + 1):
        try:
            decoded = json.loads('"' + decoded + '"')
        except (ValueError, RecursionError):
            break
        if not isinstance(decoded, str):
            break
        nested, nested_count = _redact_json_text(decoded, depth=layer)
        if nested_count:
            for _ in range(layer):
                nested = json.dumps(nested, ensure_ascii=False)[1:-1]
            return nested
        if '\\"' not in decoded and '\\u0022' not in decoded.lower():
            break
    return transformed


def redact_secrets(text: str, extra: tuple[str, ...] = ()) -> str:
    """抹掉文本里的凭据。

    `extra` 用于传入调用方已知的凭据原值：比起靠形态猜，直接按值替换最可靠。
    原值及其 JSON 字符串转义、URL percent-encoded 变体统一收集后按长度降序替换，
    避免较短原值先命中较长原值的前缀、把尾部留在输出里。
    """
    if not text:
        return text
    out = text
    replacements: set[str] = set()
    for candidate in extra:
        if candidate and len(candidate) >= 6:
            replacements.add(candidate)
            escaped = json.dumps(candidate)[1:-1]
            if escaped != candidate:
                replacements.add(escaped)
            encoded = quote(candidate, safe="")
            if encoded != candidate:
                replacements.add(encoded)
    for variant in sorted(replacements, key=len, reverse=True):
        out = out.replace(variant, _REDACTED)
    out = _PATTERNS[0].sub(_redact_auth_header, out)
    out = _PATTERNS[1].sub(_REDACTED, out)
    out = _PATTERNS[2].sub(_redact_assignment, out)
    out = _PATTERNS[3].sub(_redact_cookie_header, out)
    out = _PATTERNS[4].sub(lambda match: f"{match.group(1)}{_REDACTED}@", out)
    return _redact_nested_json(out)
