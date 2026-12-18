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
#: ``!#$%&'*+-.^_`|~`` 与 ASCII 字母数字，首字符同样属于该集合；因此 `Custom.Scheme`、
#: `SigV4+AWS.1` 与数字 / 标点开头的合法 scheme 也必须识别并保留 scheme 本身。嵌套 JSON
#: 字符串按反斜杠层数线性扫描，只替换敏感键（含 Authorization / Proxy-Authorization）的
#: 值；不递归解码，普通文本与未命中结构逐字保留。
_AUTH_TOKEN_CHARS = r"A-Za-z0-9!#$%&'*+\-.^_`|~"
_PATTERNS = (
    re.compile(
        r"(?i)(?<![A-Za-z0-9_])(bearer|basic)\s+[A-Za-z0-9._\-+/=~]{6,}"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)(digest|token)\s+[^\n]+"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)"
        r"(?!(?i:bearer|basic|digest|token)(?![" + _AUTH_TOKEN_CHARS + r"]))"
        r"([" + _AUTH_TOKEN_CHARS + r"]+)\s+[^\n]{6,}"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)"
        r"(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)"
        r"(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(\")([A-Za-z0-9._\-+/=~]{6,})\""
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(')([A-Za-z0-9._\-+/=~]{6,})'"
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(\")"
        r"(?=[A-Za-z0-9._\-+/=~]{6,})([^\n]+)(?=\n|$)"
        r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(')"
        r"(?=[A-Za-z0-9._\-+/=~]{6,})([^\n]+)(?=\n|$)"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)(\")"
        r"(?=[^\"\n]{6,})([^\n]+)(?=\n|$)"
        r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)(')"
        r"(?=[^'\n]{6,})([^\n]+)(?=\n|$)"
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
        r"|(?s:-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----(?:(?!-----BEGIN ).)*?-----END [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----)"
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
    r"|token|secret|password|passwd|passphrase|credentials?"
    r"|authorization|proxy-authorization)"
    r"(?![A-Za-z0-9_])"
)
_COOKIE_KEY = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(cookie|set-cookie)(?![A-Za-z0-9_])"
)
_ESCAPED_KEY_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
)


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
    if match.group(19):
        quote = match.group(20)
        return f"{match.group(19)} {quote}{_REDACTED}{quote}"
    if match.group(22):
        return f"{match.group(22)} {match.group(23)}{_REDACTED}"
    if match.group(25):
        return f"{match.group(25)} {match.group(26)}{_REDACTED}"
    if match.group(28):
        return (f"{match.group(28)}{match.group(29)}"
                f"{match.group(30)}{_REDACTED}")
    return f"{match.group(32)}{match.group(33)}{match.group(34)}{_REDACTED}"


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


def _is_sensitive_key(key: str) -> bool:
    """嵌套 JSON 的键名沿用顶层敏感键判定，覆盖厂商前缀 / 后缀与 Cookie。"""
    return _ASSIGNMENT_KEY.search(key) is not None or _COOKIE_KEY.search(key) is not None


def _escaped_quote_token(text: str, start: int) -> tuple[int, int, str] | None:
    """读取反斜杠转义引号；返回 (反斜杠层数, 键值起点, 完整 token)。"""
    if start >= len(text) or text[start] != "\\":
        return None
    cursor = start
    while cursor < len(text) and text[cursor] == "\\":
        cursor += 1
    count = cursor - start
    if cursor < len(text) and text[cursor] == '"':
        return count, cursor + 1, text[start:cursor + 1]
    if text.startswith("u0022", cursor):
        return count, cursor + 5, text[start:cursor + 5]
    return None


def _backslashes_before(text: str, position: int) -> int:
    count = 0
    cursor = position - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count


def _escaped_value_end(
    text: str, start: int, backslashes: int, token: str,
) -> tuple[int, int] | None:
    """按当前转义层的层级模数定位闭合引号，保留值内反斜杠与字面量。"""
    unicode_quote = token.endswith("u0022")
    modulus = 4 * backslashes if unicode_quote else 2 * (backslashes + 1)
    cursor = start
    length = len(text)
    while cursor < length:
        char = text[cursor]
        if char == "\n":
            return None
        if unicode_quote:
            if char != "u" or not text.startswith("u0022", cursor):
                cursor += 1
                continue
            token_end = cursor + 5
        else:
            if char != '"':
                cursor += 1
                continue
            token_end = cursor + 1
        count = _backslashes_before(text, cursor)
        if count >= backslashes and count % modulus == backslashes:
            return cursor - backslashes, token_end
        cursor = token_end
    return None


def _redact_escaped_pairs(text: str) -> tuple[str, int]:
    """线性扫描任意转义层数的敏感键值对，只替换值本体。"""
    edits: list[tuple[int, int, str]] = []
    count = 0
    index = 0
    length = len(text)
    while index < length:
        if text[index] != "\\":
            index += 1
            continue
        opening = _escaped_quote_token(text, index)
        if opening is None:
            while index < length and text[index] == "\\":
                index += 1
            continue
        backslashes, key_start, key_token = opening
        key_end = key_start
        while key_end < length and text[key_end] in _ESCAPED_KEY_CHARS:
            key_end += 1
        if key_end == key_start or not text.startswith(key_token, key_end):
            index = key_start
            continue
        key = text[key_start:key_end]
        if not _is_sensitive_key(key):
            index = key_start
            continue
        position = key_end + len(key_token)
        while position < length and text[position] in " \t\r\n":
            position += 1
        if position >= length or text[position] != ":":
            index = key_start
            continue
        position += 1
        while position < length and text[position] in " \t\r\n":
            position += 1
        value_token = _escaped_quote_token(text, position)
        if value_token is None or value_token[0] != backslashes:
            index = key_start
            continue
        _, value_start, marker = value_token
        closing = _escaped_value_end(text, value_start, backslashes, marker)
        if closing is None:
            line_end = text.find("\n", value_start)
            if line_end < 0:
                line_end = length
            if line_end - value_start >= 6:
                edits.append((value_start, line_end, _REDACTED))
                count += 1
            index = line_end
            continue
        value_end, closing_end = closing
        if value_end - value_start >= 6:
            edits.append((value_start, value_end, _REDACTED))
            count += 1
        index = closing_end
    return _json_edits(text, edits), count


def _redact_nested_json(text: str) -> str:
    """脱敏转义 JSON 片段；按输入线性扫描，普通文本逐字保留。"""
    if not text:
        return text
    transformed, _ = _redact_escaped_pairs(text)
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
