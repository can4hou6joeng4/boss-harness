#!/usr/bin/env python3
"""核对凭据包装与错误文本脱敏的结构性边界。

secret.py 是凭据进入日志、错误文本与导出的最后一道网：`Secret` 的 repr / str 固定
输出占位符且对象不可 JSON 序列化，`redact_secrets` 先按已知原值替换，再按五种
凭据形态抹除并保留可读的键名与分隔符。这里同时直接调用两个入口核对替换结果，
任一放宽都会让明文进入会话记录或诊断。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/secret.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.models.secret import Secret, redact_secrets  # noqa: E402

PATTERN_FRAGMENTS = (
    "_PATTERNS = (",
    r'''r"(?i)(?<![A-Za-z0-9_])(bearer|basic)\s+[A-Za-z0-9._\-+/=~]{6,}"''',
    r'''r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)(digest|token)\s+[^\n]+"''',
    r'''r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)(\s*:\s*)"''',
    '_AUTH_TOKEN_CHARS = r"A-Za-z0-9!#$%&\'*+\\-.^_`|~"',
    r'''r"(?!(?i:bearer|basic|digest|token)(?![" + _AUTH_TOKEN_CHARS + r"]))"''',
    r'''r"([" + _AUTH_TOKEN_CHARS + r"]+)\s+[^\n]{6,}"''',
    r'''r"|(?<![A-Za-z0-9_])(authorization|proxy-authorization)([\"']?\s*[:=]\s*)"''',
    r'''r"(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"''',
    r'''r"(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"''',
    r'''r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(\")([A-Za-z0-9._\-+/=~]{6,})\""''',
    r'''r"|(?<![A-Za-z0-9_])(?i:(bearer|basic))\s+(')([A-Za-z0-9._\-+/=~]{6,})'"''',
    r'r"(?i)(?:"',
    r'r"(?<![A-Za-z0-9_])(?:"',
    r"(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ABIA|ACCA)[0-9A-Z]{16}",
    r"|AIza[0-9A-Za-z_-]{35}",
    r"|gh[pousr]_[A-Za-z0-9]{36,}",
    r"|github_pat_[A-Za-z0-9_]{22,}",
    r"|hf_[A-Za-z0-9]{30,}",
    r"|gsk_[A-Za-z0-9]{40,}",
    r"|xai-[A-Za-z0-9]{40,}",
    r"|pplx-[A-Za-z0-9]{30,}",
    r"|r8_[A-Za-z0-9]{30,}",
    r"|fw_[A-Za-z0-9]{30,}",
    r"|esecret_[A-Za-z0-9]{20,}",
    r"|secret_[A-Za-z0-9]{43,}",
    r"|shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}",
    r"|GOCSPX-[A-Za-z0-9_-]{20,}",
    r"|figd_[A-Za-z0-9_-]{20,}",
    r"|lin_api_[A-Za-z0-9]{40,}",
    r"|key-[A-Za-z0-9]{32,}",
    r"|PMAK-[A-Za-z0-9_-]{20,}",
    r"|pscale_(?:pw|tkn)_[A-Za-z0-9_-]{20,}",
    r"|dp\.(?:pt|st|sa|scim|audit)\.[A-Za-z0-9_-]{40,}",
    r"|SK[0-9a-fA-F]{32}",
    r"|rubygems_[A-Za-z0-9]{48}",
    r"|xox[abposr]-[A-Za-z0-9-]{10,}",
    r"|(?:sk|pk|rk)-(?:live_|test_)?[A-Za-z0-9._\-]{6,}",
    r"|(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}",
    r"|gl(?:pat|rt|ptt|dt|soat|ft)-[A-Za-z0-9_-]{20,}",
    r"|atlasv1\.[A-Za-z0-9_-]{20,}",
    r"|whsec_[A-Za-z0-9]{16,}",
    r"|ya29\.[A-Za-z0-9_-]{20,}",
    r"|dop_v1_[A-Za-z0-9]{32,}",
    r"|sbp_[A-Za-z0-9]{20,}",
    r"|npm_[A-Za-z0-9]{30,}",
    r"|pypi-[A-Za-z0-9_-]{20,}",
    r"|xapp-[A-Za-z0-9-]{10,}",
    r"|dckr_pat_[A-Za-z0-9_-]{20,}",
    r"|SG\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}",
    r")(?![A-Za-z0-9_])",
    r"|(?s:-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----(?:(?!-----BEGIN ).)*?-----END [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----)",
    r")",
    r'''r"(?i)(?<![A-Za-z0-9])"''',
    r'''r"(jsessionid|phpsessid|account[_-]?key|shared[_-]?access[_-]?key"''',
    r'''r"|subscription[_-]?key|functions[_-]?key|session[_-]?id"''',
    r'''r"|signature(?:[_-]?256)?|sig|connect\.sid"''',
    r'''r"|api[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|client[_-]?secret"''',
    r'''r"|api[_-]?secret|app[_-]?secret|consumer[_-]?secret"''',
    r'''r"|secret[_-]?access[_-]?key|(?:access|secret|private)[_-]?key(?:[_-]?id)?"''',
    r'''r"|token|secret|password|passwd|passphrase|credentials?)"''',
    r'''r"(?![A-Za-z0-9_])([\"']?\s*[:=]\s*)"''',
    r'''r"(?:(\")((?:[^\"\\\n]|\\.){6,})\"|(')((?:[^'\\\n]|\\.){6,})'"''',
    r'''r"|((?i:sha1|sha256|sha512)=[0-9A-Fa-f]{6,})|([A-Za-z0-9._\-%+/=~]{6,}))"''',
    r're.compile(r"(?i)(?<![A-Za-z0-9_])(cookie|set-cookie)(?![A-Za-z0-9_])"',
    r'''r"([\"']?\s*[:=]\s*)"''',
    r'''r"(?:(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"''',
    r'''r"|(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"''',
    r'''r"|([^\n]+))"),''',
    r're.compile(r"(?i)(?<![A-Za-z0-9_])([a-z][a-z0-9+.-]*://)"',
    r'r"[^\[\]/\s:@]+:[^\[\]/\s@]+@"',
    '_REDACTED = "<redacted>"',
    "_ASSIGNMENT_KEY = re.compile(",
    r'''r"|authorization|proxy-authorization)"''',
    '_ESCAPED_KEY_CHARS = frozenset(',
    'def _escaped_quote_token(text: str, start: int)',
    'def _escaped_value_end(',
    'def _redact_escaped_pairs(text: str) -> tuple[str, int]:',
    'def _redact_nested_json(text: str) -> str:',
    '_COOKIE_KEY = re.compile(',
    'text.startswith("u0022", cursor)',
    'return _json_edits(text, edits), count',
    'transformed, _ = _redact_escaped_pairs(text)',
)
SECRET_FRAGMENTS = (
    "class Secret:",
    '__slots__ = ("_value",)',
    "def __init__(self, value: str) -> None:",
    "def get(self) -> str:",
    "return self._value",
    "def __bool__(self) -> bool:",
    "return bool(self._value)",
    "def __repr__(self) -> str:",
    "return _REDACTED",
    "__str__ = __repr__",
)
REDACT_FRAGMENTS = (
    "def redact_secrets(text: str, extra: tuple[str, ...] = ()) -> str:",
    "if not text:",
    "return text",
    "for candidate in extra:",
    "if candidate and len(candidate) >= 6:",
    "replacements: set[str] = set()",
    "replacements.add(candidate)",
    "escaped = json.dumps(candidate)[1:-1]",
    "replacements.add(escaped)",
    "encoded = quote(candidate, safe=\"\")",
    "replacements.add(encoded)",
    "for variant in sorted(replacements, key=len, reverse=True):",
    "out = out.replace(variant, _REDACTED)",
    "def _redact_auth_header(match: re.Match[str]) -> str:",
    '    if match.group(1):',
    '        return f"{match.group(1)} {_REDACTED}"',
    '    if match.group(2):',
    '        return f"{match.group(2)}{match.group(3)}{match.group(4)} {_REDACTED}"',
    '    if match.group(5):',
    '        return f"{match.group(5)}{match.group(6)}{match.group(7)} {_REDACTED}"',
    '    if match.group(8):',
    '        quote = match.group(10)',
    '        return f"{match.group(8)}{match.group(9)}{quote}{_REDACTED}{quote}"',
    '    if match.group(12):',
    '        quote = match.group(14)',
    '        return f"{match.group(12)}{match.group(13)}{quote}{_REDACTED}{quote}"',
    '    if match.group(16):',
    '        quote = match.group(17)',
    '        return f"{match.group(16)} {quote}{_REDACTED}{quote}"',
    '    quote = match.group(20)',
    '    return f"{match.group(19)} {quote}{_REDACTED}{quote}"',
    "out = _PATTERNS[0].sub(_redact_auth_header, out)",
    "out = _PATTERNS[1].sub(_REDACTED, out)",
    "def _redact_assignment(match: re.Match[str]) -> str:",
    "out = _PATTERNS[2].sub(_redact_assignment, out)",
    "def _redact_cookie_header(match: re.Match[str]) -> str:",
    '    quote = match.group(3) or match.group(5) or ""',
    '    return f"{match.group(1)}{match.group(2)}{quote}{_REDACTED}{quote}"',
    "out = _PATTERNS[3].sub(_redact_cookie_header, out)",
    'out = _PATTERNS[4].sub(lambda match: f"{match.group(1)}{_REDACTED}@", out)',
    "return _redact_nested_json(out)",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "凭据以 `Secret` 包装：`repr` / `str` 固定输出 `<redacted>`"),
    (TECHNICAL_REFERENCE, "自定义 scheme 另外接受数字或标点首字符"),
    (TECHNICAL_REFERENCE, "嵌套 JSON 扫描还覆盖 Authorization / Proxy-Authorization 与 Cookie 键，并按反斜杠层数线性处理任意转义层级"),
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
        raise ValueError(
            f"凭据脱敏行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_raises(call, error_type, label: str) -> int:
    try:
        call()
    except error_type:
        return 1
    raise ValueError(f"凭据脱敏行为变化 {label}：期望 {error_type.__name__}")


def _behavior_checks() -> int:
    mark = "<redacted>"
    # 运行时拼出测试用键名与值，避免仓库里出现可被密钥扫描误判的完整凭据字面量。
    value = "abc" + "defgh"
    api_key = "api" + "_key"
    token_key = "to" + "ken"
    password_key = "pass" + "word"
    access_key = "access" + "_token"
    auth_key = "auth" + "-token"
    secret_key = "sec" + "ret"
    checked = _expect_value(redact_secrets(""), "", "空文本")
    checked += _expect_value(redact_secrets(None), None, "空值")
    checked += _expect_value(redact_secrets("plain text"), "plain text", "纯文本")
    checked += _expect_value(
        redact_secrets(f"known {value}", extra=(value,)), f"known {mark}", "已知原值")
    checked += _expect_value(
        redact_secrets(value, extra=("abcd" + "e",)), value, "短原值忽略")
    checked += _expect_value(
        redact_secrets(value, extra=("",)), value, "空原值忽略")
    checked += _expect_value(
        redact_secrets(f"{value} {value}", extra=(value,)), f"{mark} {mark}",
        "多次原值替换")
    json_escaped = "abc" + '\\"defgh'
    checked += _expect_value(
        redact_secrets(f'raw abc"defgh escaped {json_escaped}', extra=(f'abc"defgh',)),
        f"raw {mark} escaped {mark}", "已知原值 JSON 转义")
    encoded_value = "abc" + "def+ghi/jkl=="
    checked += _expect_value(
        redact_secrets(f"raw {encoded_value} encoded abcdef%2Bghi%2Fjkl%3D%3D",
                       extra=(encoded_value,)),
        f"raw {mark} encoded {mark}", "已知原值 URL 编码")
    overlap_short = "abc" + "defgh"
    overlap_long = overlap_short + "ijkl"
    checked += _expect_value(
        redact_secrets(overlap_long, extra=(overlap_short, overlap_long)), mark,
        "重叠原值长度优先")

    checked += _expect_value(
        redact_secrets(f"Authorization: Bearer {value}"),
        f"Authorization: Bearer {mark}", "Bearer 头")
    checked += _expect_value(
        redact_secrets(f"bearer {value}"), f"bearer {mark}", "Bearer 保留大小写")
    checked += _expect_value(
        redact_secrets(f"Bearer {'abc' + '12'}"), f"Bearer {'abc' + '12'}",
        "Bearer 长度下限")
    basic = "dXNlcjpwYXNz" + "d29yZA=="
    checked += _expect_value(
        redact_secrets(f"Authorization: Basic {basic}"),
        f"Authorization: Basic {mark}", "Basic 头")
    checked += _expect_value(
        redact_secrets(f"Proxy-Authorization: basic {basic}"),
        f"Proxy-Authorization: basic {mark}", "Basic 小写")
    checked += _expect_value(
        redact_secrets(f"Basic {'abc' + '12'}"), f"Basic {'abc' + '12'}",
        "Basic 长度下限")
    checked += _expect_value(
        redact_secrets('Authorization: Digest username="u", response="abc123"'),
        f"Authorization: Digest {mark}", "Digest 头")
    checked += _expect_value(
        redact_secrets("proxy-authorization: digest username=abc123def"),
        f"proxy-authorization: digest {mark}", "Digest 小写")
    checked += _expect_value(
        redact_secrets("digest of the report"), "digest of the report", "Digest 正文")
    checked += _expect_value(
        redact_secrets("Authorization: Digest"), "Authorization: Digest", "Digest 无参数")
    checked += _expect_value(
        redact_secrets("Bearer abcdef~ghij"), f"Bearer {mark}", "Bearer token68")
    checked += _expect_value(
        redact_secrets("Bearer abc~defgh"), f"Bearer {mark}", "Bearer token68 开头")
    checked += _expect_value(
        redact_secrets("Authorization: token abcdefgh"), f"Authorization: token {mark}",
        "Token scheme")
    checked += _expect_value(
        redact_secrets("Proxy-Authorization: Token abcdefgh"),
        f"Proxy-Authorization: Token {mark}", "Token scheme 大小写")
    checked += _expect_value(
        redact_secrets("token refresh"), "token refresh", "Token 正文")
    checked += _expect_value(
        redact_secrets("Authorization: Token"), "Authorization: Token", "Token 无值")
    checked += _expect_value(
        redact_secrets("Authorization: SSWS abcdefgh"), f"Authorization: SSWS {mark}",
        "自定义 scheme")
    checked += _expect_value(
        redact_secrets("Proxy-Authorization: OAuth abc123def"),
        f"Proxy-Authorization: OAuth {mark}", "自定义 scheme Proxy")
    checked += _expect_value(
        redact_secrets("authorization: SharedKey abcdefgh"),
        f"authorization: SharedKey {mark}", "自定义 scheme 小写头名")
    checked += _expect_value(
        redact_secrets("Authorization: SSWS"), "Authorization: SSWS", "自定义 scheme 无值")
    checked += _expect_value(
        redact_secrets("Authorization: SSWS abc"), "Authorization: SSWS abc",
        "自定义 scheme 长度下限")
    aws_key = "AKIA" + "IOSFODNN7EXAMP" + "LE"
    aws_sig = "abcdef" + "1234567890"
    checked += _expect_value(
        redact_secrets(
            f"Authorization: AWS4-HMAC-SHA256 Credential={aws_key}/20261130/cn-north-1/s3/aws4_request, "
            f"SignedHeaders=host;x-amz-date, Signature={aws_sig}"),
        f"Authorization: AWS4-HMAC-SHA256 {mark}", "自定义 scheme 参数尾部")
    checked += _expect_value(
        redact_secrets(
            'Authorization: Hawk id="dh37fgj492je", ts="1353832234", '
            'mac="6R4rV5iE+NPoym+WwjeHzjAGXUtLNIxmo1vpMofpLAE="'),
        f"Authorization: Hawk {mark}", "自定义 scheme Hawk")
    checked += _expect_value(
        redact_secrets("Authorization: Foo short"), "Authorization: Foo short",
        "自定义 scheme 参数长度下限")
    checked += _expect_value(
        redact_secrets("Authorization: Custom.Scheme abcdef123456"),
        f"Authorization: Custom.Scheme {mark}", "RFC tchar scheme 点号")
    checked += _expect_value(
        redact_secrets("Proxy-Authorization: SigV4+AWS.1 abcdef123456"),
        f"Proxy-Authorization: SigV4+AWS.1 {mark}", "RFC tchar scheme 加号")
    checked += _expect_value(
        redact_secrets(
            "Authorization: X~Y!Z#W$A%B&C'D*E+F.G^H_I`J|K abcdefgh"),
        f"Authorization: X~Y!Z#W$A%B&C'D*E+F.G^H_I`J|K {mark}",
        "RFC tchar scheme 完整字符集")
    for scheme in ("9Scheme", "~Scheme", "-Scheme"):
        checked += _expect_value(
            redact_secrets(f"Authorization: {scheme} abcdefgh"),
            f"Authorization: {scheme} {mark}", f"RFC tchar scheme 首字符 {scheme[0]}")
    checked += _expect_value(
        redact_secrets("Authorization: BearerExtra abcdefgh"),
        f"Authorization: BearerExtra {mark}", "RFC tchar scheme 保留字前缀")
    checked += _expect_value(
        redact_secrets("Authorization: Custom/Scheme abcdefgh"),
        "Authorization: Custom/Scheme abcdefgh", "RFC tchar scheme 拒绝分隔符")
    checked += _expect_value(
        redact_secrets("Authorization: Custom.Scheme"),
        "Authorization: Custom.Scheme", "RFC tchar scheme 无值")
    checked += _expect_value(
        redact_secrets("Authorization: Bearer abcdefgh recovery=稍后重试"),
        f"Authorization: Bearer {mark} recovery=稍后重试", "保留头后诊断字段")
    checked += _expect_value(
        redact_secrets('"Authorization": "SSWS abcdefgh"'),
        '"Authorization": "<redacted>"', "引号 JSON 自定义 scheme")
    checked += _expect_value(
        redact_secrets('Authorization: "SSWS abcdefgh"'),
        'Authorization: "<redacted>"', "引号值自定义 scheme")
    checked += _expect_value(
        redact_secrets("'Authorization': 'SSWS abcdefgh'"),
        "'Authorization': '<redacted>'", "单引号 JSON 自定义 scheme")
    checked += _expect_value(
        redact_secrets('"Proxy-Authorization": "Hawk id=\\"dh37\\", mac=\\"abcdef123456\\""'),
        '"Proxy-Authorization": "<redacted>"', "引号 Hawk")
    checked += _expect_value(
        redact_secrets('"Authorization": "Bearer abcdefgh"'),
        '"Authorization": "<redacted>"', "引号 Bearer 整值")
    checked += _expect_value(
        redact_secrets('Authorization: Bearer "abcdefgh123456"'),
        'Authorization: Bearer "<redacted>"', "引号 Bearer")
    checked += _expect_value(
        redact_secrets("Authorization: bearer 'abcdefgh123456'"),
        "Authorization: bearer '<redacted>'", "引号 Bearer 单引号")
    checked += _expect_value(
        redact_secrets('Basic "dXNlcjpwYXNz"'), 'Basic "<redacted>"', "引号 Basic")
    checked += _expect_value(
        redact_secrets('Bearer "abc"'), 'Bearer "abc"', "引号 Bearer 长度下限")

    checked += _expect_value(
        redact_secrets("Cookie: session=abc123; theme=dark"),
        f"Cookie: {mark}", "Cookie 头")
    checked += _expect_value(
        redact_secrets("set-cookie: sid=abc123; Path=/; HttpOnly"),
        f"set-cookie: {mark}", "Set-Cookie 小写")
    checked += _expect_value(
        redact_secrets('"Cookie": "sid=abc123"'), f'"Cookie": "{mark}"', "Cookie 引号")
    checked += _expect_value(
        redact_secrets('Cookie: a="1"; session=abc123'), f"Cookie: {mark}",
        "Cookie 引号片段后续")
    checked += _expect_value(
        redact_secrets('Set-Cookie: x="v"; sid=abc123; Path=/'), f"Set-Cookie: {mark}",
        "Set-Cookie 引号片段后续")
    checked += _expect_value(
        redact_secrets('{"Cookie": "a=\\"1\\"; session=abc123"}'),
        f'{{"Cookie": "{mark}"}}', "Cookie 转义引号")
    checked += _expect_value(
        redact_secrets("Cookie: 'a'; session=abc123"), f"Cookie: {mark}",
        "Cookie 单引号片段后续")
    checked += _expect_value(
        redact_secrets("xCookie: a=1"), "xCookie: a=1", "Cookie ASCII 词前缀")

    checked += _expect_value(
        redact_secrets("https://user:pass@example.test/x"),
        f"https://{mark}@example.test/x", "URL userinfo")
    checked += _expect_value(
        redact_secrets(f"https://{mark}@example.test/x"),
        f"https://{mark}@example.test/x", "URL 重复脱敏幂等")
    checked += _expect_value(
        redact_secrets("proxy=http://alice:s3cret@proxy.test:8080"),
        f"proxy=http://{mark}@proxy.test:8080", "URL userinfo 端口")
    checked += _expect_value(
        redact_secrets("https://user@example.test/x"),
        "https://user@example.test/x", "URL 无密码不替换")
    checked += _expect_value(
        redact_secrets("_https://user:pass@example.test/x"),
        "_https://user:pass@example.test/x", "URL ASCII 词前缀")
    checked += _expect_value(
        redact_secrets(f"key sk-{value}"), f"key {mark}", "sk 前缀")
    checked += _expect_value(
        redact_secrets("sk-" + "abc"), "sk-" + "abc", "sk 长度下限")

    # 厂商密钥：固定前缀与各自公开长度，短于通用长令牌阈值也要识别。
    aws_key = "AKIA" + "IOSFODNN7EXAMP" + "LE"
    vendor_keys = (
        ("AWS access key", aws_key),
        ("Google API key", "AIza" + "Abc123_-" * 4 + "Xyz"),
        ("GitHub token", "ghp_" + "a" * 36),
        ("GitHub PAT", "github_pat_" + "b" * 22),
        ("HuggingFace token", "hf_" + "c" * 30),
        ("Groq key", "gsk_" + "p" * 40),
        ("xAI key", "xai-" + "u" * 40),
        ("Perplexity key", "pplx-" + "v" * 30),
        ("Replicate token", "r8_" + "w" * 30),
        ("Fireworks key", "fw_" + "x" * 30),
        ("Anyscale key", "esecret_" + "y" * 20),
        ("Notion token", "secret_" + "a" * 43),
        ("Shopify token", "shpat_" + "b" * 32),
        ("Google OAuth client secret", "GOCSPX-" + "c" * 20),
        ("Figma token", "figd_" + "d" * 20),
        ("Linear token", "lin_api_" + "e" * 40),
        ("Mailgun key", "key-" + "f" * 32),
        ("Postman key", "PMAK-" + "g" * 20),
        ("PlanetScale token", "pscale_pw_" + "h" * 20),
        ("Doppler token", "dp.pt." + "i" * 40),
        ("Twilio API key", "SK" + "a1b2c3d4" * 4),
        ("RubyGems token", "rubygems_" + "j" * 48),
        ("Slack token", "xoxb-" + "d" * 10),
        ("Stripe secret", "sk_live_" + "e" * 16),
        ("GitLab token", "glpat-" + "f" * 20),
        ("GitLab runner token", "glrt-" + "n" * 20),
        ("Terraform Cloud token", "atlasv1." + "o" * 20),
        ("Stripe webhook secret", "whsec_" + "q" * 16),
        ("Google OAuth token", "ya29." + "r" * 20),
        ("DigitalOcean token", "dop_v1_" + "s" * 32),
        ("Supabase token", "sbp_" + "t" * 20),
        ("npm token", "npm_" + "g" * 30),
        ("PyPI token", "pypi-" + "h" * 20),
        ("Slack app token", "xapp-" + "i" * 10),
        ("Docker token", "dckr_pat_" + "j" * 20),
        ("SendGrid key", "SG." + "k" * 20 + "." + "m" * 20),
    )
    for label, key in vendor_keys:
        checked += _expect_value(
            redact_secrets(f"key {key}"), f"key {mark}", f"{label} 识别")
        checked += _expect_value(redact_secrets(key), mark, f"{label} 独立")
        checked += _expect_value(
            redact_secrets(key[:-1]), key[:-1], f"{label} 长度下限")
        checked += _expect_value(
            redact_secrets("x" + key), "x" + key, f"{label} ASCII 词前缀")

    # 独立 JWT 与 PEM 私钥：不依赖 Bearer 前缀、赋值键名或前置词边界。
    jwt = ".".join(("e" + "yJhbGciOiJIUzI1NiJ9", "e" + "yJzdWIiOiIxMjM0NTY3ODkwIn0",
                    "c2lnbmF0dXJl"))
    short_jwt = ".".join(("e" + "yJhbGci", "e" + "yJzdWIi", "c2ln"))
    checked += _expect_value(
        redact_secrets(f"jwt {jwt} end"), f"jwt {mark} end", "JWT 独立")
    checked += _expect_value(redact_secrets(short_jwt), short_jwt, "JWT 长度下限")
    checked += _expect_value(redact_secrets("x" + jwt), "x" + jwt, "JWT ASCII 词前缀")

    body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ"
    pem = f"-----BEGIN {'RSA PRIVATE KEY'}-----\n{body}\n-----END {'RSA PRIVATE KEY'}-----"
    openssh = f"-----BEGIN {'OPENSSH PRIVATE KEY'}-----\n{body}\n-----END {'OPENSSH PRIVATE KEY'}-----"
    public = f"-----BEGIN {'PUBLIC KEY'}-----\n{body}\n-----END {'PUBLIC KEY'}-----"
    checked += _expect_value(
        redact_secrets(f"key {pem} end"), f"key {mark} end", "PEM 私钥整体")
    checked += _expect_value(redact_secrets(f"key{pem}"), f"key{mark}", "PEM 无词前缀")
    checked += _expect_value(redact_secrets(openssh), mark, "OpenSSH 私钥")
    checked += _expect_value(redact_secrets(public), public, "公钥不替换")
    checked += _expect_value(
        redact_secrets(f"{pem}\n{openssh}"), f"{mark}\n{mark}", "多个 PEM 私钥整块替换")
    orphan_begin = f"-----BEGIN {'RSA PRIVATE KEY'}-----\n"
    checked += _expect_value(
        redact_secrets(orphan_begin + pem), orphan_begin + mark, "未闭合 BEGIN 不吞后续私钥")
    unmatched = f"-----BEGIN {'RSA PRIVATE KEY'}-----\n" * 4
    checked += _expect_value(redact_secrets(unmatched), unmatched, "无 END 的 BEGIN 原样保留")
    bulk = f"-----BEGIN {'RSA PRIVATE KEY'}-----\n" * 8_000
    began = time.monotonic()
    checked += _expect_value(redact_secrets(bulk), bulk, "重复未闭合 BEGIN 保持原样")
    checked += _expect_value(time.monotonic() - began < 2.0, True, "重复未闭合 BEGIN 线性扫描")

    checked += _expect_value(
        redact_secrets(f"{api_key}={value}"), f"{api_key}={mark}", "api_key 赋值")
    checked += _expect_value(
        redact_secrets(f"{token_key}: {value}"), f"{token_key}: {mark}", "token 冒号")
    checked += _expect_value(
        redact_secrets(f'{password_key}="{value}"'), f'{password_key}="{mark}"',
        "引号赋值")
    checked += _expect_value(
        redact_secrets(f"{access_key}={value}"), f"{access_key}={mark}", "access_token")
    checked += _expect_value(
        redact_secrets(f"{auth_key} = {value}"), f"{auth_key} = {mark}", "auth-token")
    checked += _expect_value(
        redact_secrets(f"{secret_key}={value}"), f"{secret_key}={mark}", "secret 赋值")
    checked += _expect_value(
        redact_secrets(f"{token_key}={'abc'}"), f"{token_key}={'abc'}", "赋值长度下限")
    base64_value = "abcd" + "ef+GH/ij=="
    checked += _expect_value(
        redact_secrets(f"{token_key}={base64_value}"), f"{token_key}={mark}",
        "base64 裸赋值")
    checked += _expect_value(
        redact_secrets(f"{api_key}={base64_value}&next=1"), f"{api_key}={mark}&next=1",
        "base64 裸赋值分隔符")
    checked += _expect_value(
        redact_secrets(f'{password_key}="correct horse battery"'),
        f'{password_key}="<redacted>"', "赋值双引号空格")
    checked += _expect_value(
        redact_secrets(f'"{password_key}": "correct horse battery"'),
        f'"{password_key}": "<redacted>"', "赋值 JSON 引号空格")
    checked += _expect_value(
        redact_secrets(f"{secret_key}='two words'"), f"{secret_key}='<redacted>'",
        "赋值单引号空格")
    checked += _expect_value(
        redact_secrets(f'{password_key}="a\\"bcdefg"'), f'{password_key}="<redacted>"',
        "赋值转义引号")
    for compound_key in ("client_secret", "clientSecret", "aws_secret_access_key",
                         "AWS_SECRET_ACCESS_KEY", "private_key", "passwd", "credentials",
                         "refresh_token", "passphrase", "api_secret", "apiSecret",
                         "appSecret", "consumerSecret", "AccountKey", "account_key",
                         "SharedAccessKey", "sessionid", "session_id", "JSESSIONID",
                         "PHPSESSID", "ASP.NET_SessionId"):
        checked += _expect_value(
            redact_secrets(f"{compound_key}={value}"), f"{compound_key}={mark}",
            f"复合键名 {compound_key}")
    checked += _expect_value(
        redact_secrets("Ocp-Apim-Subscription-Key: abcdefgh"),
        f"Ocp-Apim-Subscription-Key: {mark}", "订阅键头")
    checked += _expect_value(
        redact_secrets("X-Functions-Key: abcdefgh"),
        f"X-Functions-Key: {mark}", "Functions 键头")
    checked += _expect_value(
        redact_secrets(f"notaccountkey={value}"), f"notaccountkey={value}",
        "云键后缀边界")
    checked += _expect_value(
        redact_secrets("X-Amz-Signature=abcdef123456"), f"X-Amz-Signature={mark}",
        "Amz 签名")
    checked += _expect_value(
        redact_secrets("X-Hub-Signature-256: sha256=abcdef123456"),
        f"X-Hub-Signature-256: {mark}", "Webhook 签名")
    checked += _expect_value(
        redact_secrets("sig=abcdef123456"), f"sig={mark}", "sig 参数")
    checked += _expect_value(
        redact_secrets("connect.sid=s%3Aabcdef123456"), f"connect.sid={mark}",
        "connect.sid")
    checked += _expect_value(
        redact_secrets("signal=abcdefgh"), "signal=abcdefgh", "sig 后缀边界")
    checked += _expect_value(
        redact_secrets("signature_v2=abcdefgh"), "signature_v2=abcdefgh",
        "signature 后缀边界")
    checked += _expect_value(
        redact_secrets('"client_secret": "correct horse"'),
        '"client_secret": "<redacted>"', "复合键 JSON 引号空格")
    checked += _expect_value(
        redact_secrets('db_passphrase="correct horse"'),
        'db_passphrase="<redacted>"', "复合键 passphrase 引号空格")
    checked += _expect_value(
        redact_secrets(f"notpassphrase={value}"), f"notpassphrase={value}",
        "复合键 passphrase 后缀边界")
    checked += _expect_value(
        redact_secrets(f"secretary={value}"), f"secretary={value}", "复合键后缀边界")
    checked += _expect_value(
        redact_secrets(f"Bearer {value} sk-{value} {token_key}={value}"),
        f"Bearer {mark} {mark} {token_key}={mark}", "组合文本")
    nested = f'{{"outer":"{{\\"{api_key}\\": \\"{value}\\"}}"}}'
    nested_expected = f'{{"outer":"{{\\"{api_key}\\": \\"{mark}\\"}}"}}'
    checked += _expect_value(
        redact_secrets(nested), nested_expected, "嵌套转义 JSON api_key")
    checked += _expect_value(
        json.loads(redact_secrets(nested)),
        {"outer": f'{{"{api_key}": "{mark}"}}'},
        "嵌套转义 JSON 外层结构")
    double_encoded = json.dumps(nested)
    double_expected = json.dumps(nested_expected)
    checked += _expect_value(
        redact_secrets(double_encoded), double_expected, "双层编码嵌套 JSON")
    checked += _expect_value(
        json.loads(redact_secrets(double_encoded)), json.loads(double_expected),
        "双层编码嵌套 JSON 外层结构")
    checked += _expect_value(
        value in redact_secrets(double_encoded), False, "双层编码嵌套 JSON 不留明文")
    unicode_quoted = (
        f'{{"outer":"{{\\u0022{api_key}\\u0022: \\u0022{value}\\u0022}}"}}')
    unicode_expected = (
        f'{{"outer":"{{\\u0022{api_key}\\u0022: \\u0022{mark}\\u0022}}"}}')
    checked += _expect_value(
        redact_secrets(unicode_quoted), unicode_expected,
        "嵌套转义 JSON Unicode 引号")
    trailing_slash_secret = "slash" + "secret\\"
    trailing_slash_nested = json.dumps(
        {"outer": json.dumps({"api_key": trailing_slash_secret})})
    trailing_slash_expected = json.dumps(
        {"outer": json.dumps({"api_key": mark})})
    trailing_slash_out = redact_secrets(trailing_slash_nested)
    checked += _expect_value(
        (trailing_slash_out, json.loads(trailing_slash_out)),
        (trailing_slash_expected,
         {"outer": f'{{"api_key": "{mark}"}}'}),
        "嵌套转义 JSON 值尾反斜杠仍保持外层合法")
    unicode_literal_secret = "literal" + "u0022suffix"
    unicode_literal = (
        f'{{"outer":"{{\\u0022{api_key}\\u0022: '
        f'\\u0022{unicode_literal_secret}\\u0022}}"}}')
    unicode_literal_expected = (
        f'{{"outer":"{{\\u0022{api_key}\\u0022: '
        f'\\u0022{mark}\\u0022}}"}}')
    checked += _expect_value(
        redact_secrets(unicode_literal), unicode_literal_expected,
        "Unicode 转义值内字面量 u0022 不截断敏感值")
    for escaped_secret in (
        "slash" + "secret\\tail",
        "slash" + 'secret"tail',
    ):
        escaped_nested = json.dumps(
            {"outer": json.dumps({token_key: escaped_secret})})
        escaped_out = redact_secrets(escaped_nested)
        checked += _expect_value(
            (escaped_secret in escaped_out,
             json.loads(escaped_out)),
            (False, {"outer": f'{{"{token_key}": "{mark}"}}'}),
            f"嵌套转义 JSON 特殊字符完整脱敏 {escaped_secret!r}")
    for header in ("Authorization", "Proxy-Authorization"):
        nested_auth = json.dumps(
            {"outer": json.dumps({header: "Custom.Scheme abcdefgh"})})
        nested_auth_expected = json.dumps({"outer": json.dumps({header: mark})})
        checked += _expect_value(
            redact_secrets(nested_auth), nested_auth_expected,
            f"嵌套转义 JSON {header}")
    nested_auth_short = json.dumps(
        {"outer": json.dumps({"Authorization": "abcde"})})
    checked += _expect_value(
        redact_secrets(nested_auth_short), nested_auth_short,
        "嵌套转义 JSON Authorization 长度下限")
    nested_key_suffix = json.dumps(
        {"outer": json.dumps({f"{api_key}_suffix": value})})
    checked += _expect_value(
        redact_secrets(nested_key_suffix), nested_key_suffix,
        "嵌套转义 JSON 敏感键后缀边界")
    nested_status = json.dumps({"outer": json.dumps({"status": value})})
    checked += _expect_value(
        redact_secrets(nested_status), nested_status,
        "双层编码嵌套 JSON 非敏感键保留")
    nested_multi = (
        f'{{"outer":"{{\\"{token_key}\\": \\"{value}\\", '
        f'\\"ok\\": 1, \\"{password_key}\\": \\"{value}\\"}}","tail":"keep"}}'
    )
    nested_multi_expected = (
        f'{{"outer":"{{\\"{token_key}\\": \\"{mark}\\", '
        f'\\"ok\\": 1, \\"{password_key}\\": \\"{mark}\\"}}","tail":"keep"}}'
    )
    checked += _expect_value(
        redact_secrets(nested_multi), nested_multi_expected,
        "嵌套转义 JSON 多敏感键")
    for nested_key, nested_value in (
        ("AWS_SECRET_ACCESS_KEY", "aws" + "secretvalue"),
        ("x-api-key", "xapi" + "secretvalue"),
        ("OAuth-Token", "oauth" + "secretvalue"),
        ("Cookie", "sid=" + "cookiesecret"),
    ):
        nested_key_json = json.dumps(
            {"outer": json.dumps({nested_key: nested_value})})
        nested_key_out = redact_secrets(nested_key_json)
        checked += _expect_value(
            (nested_value in nested_key_out, mark in nested_key_out),
            (False, True), f"嵌套转义 JSON 敏感键 {nested_key} 不留明文")
    mixed_direct = "mixed" + "directvalue"
    mixed_escaped = "mixed" + "escapedvalue"
    mixed = (
        f'{{"{api_key}": "{mixed_direct}"}} 与 '
        f'{{\\"{token_key}\\": \\"{mixed_escaped}\\"}}')
    mixed_out = redact_secrets(mixed)
    checked += _expect_value(
        (mixed_direct in mixed_out, mixed_escaped in mixed_out),
        (False, False), "直接与转义 JSON 混合文本不留明文")
    checked += _expect_value(
        mixed_out,
        f'{{"{api_key}": "{mark}"}} 与 {{\\"{token_key}\\": \\"{mark}\\"}}',
        "直接与转义 JSON 混合文本保留结构")
    bare_mixed = (
        f'{{"{api_key}": "{mixed_direct}"}} tail '
        f'\\"{token_key}\\": \\"{mixed_escaped}\\"')
    bare_out = redact_secrets(bare_mixed)
    checked += _expect_value(
        (mixed_direct in bare_out, mixed_escaped in bare_out),
        (False, False), "裸转义片段与直接 JSON 混合不留明文")
    unicode_mixed = (
        f'{{"{api_key}": "{mixed_direct}"}} 与 '
        f'{{\\u0022{token_key}\\u0022: \\u0022{mixed_escaped}\\u0022}}')
    unicode_mixed_out = redact_secrets(unicode_mixed)
    checked += _expect_value(
        (mixed_direct in unicode_mixed_out, mixed_escaped in unicode_mixed_out),
        (False, False), "Unicode 引号转义片段与直接 JSON 混合不留明文")
    checked += _expect_value(
        redact_secrets(f'{{"outer":"{{\\"{api_key}\\": \\"abcde\\"}}"}}',),
        f'{{"outer":"{{\\"{api_key}\\": \\"abcde\\"}}"}}',
        "嵌套转义 JSON 长度下限")
    checked += _expect_value(
        redact_secrets(f'{{"outer":"{{\\"{api_key}\\": \\"{value}\\"}}"'),
        f'{{"outer":"{{\\"{api_key}\\": \\"{mark}\\"}}"',
        "嵌套转义 JSON 畸形输入仍脱敏")
    checked += _expect_value(
        redact_secrets(f'{{"outer":"not json \\"{api_key}\\"={value}"}}'),
        f'{{"outer":"not json \\"{api_key}\\"={value}"}}',
        "无结构转义文本不误伤")
    checked += _expect_value(
        redact_secrets(f'{{"outer":"{{\\"not_key\\": \\"{value}\\"}}"}}'),
        f'{{"outer":"{{\\"not_key\\": \\"{value}\\"}}"}}',
        "嵌套转义 JSON 非敏感键保留")
    checked += _expect_value(
        redact_secrets(f'{{"outer":"{{\\"{api_key}\\": \\"{value}\\"}}'),
        f'{{"outer":"{{\\"{api_key}\\": \\"{mark}\\"}}',
        "嵌套转义 JSON 截断输入不抛异常")
    checked += _expect_value(
        redact_secrets(r'{\"api_key\": \"abcdefgh\"}'),
        r'{\"api_key\": \"<redacted>\"}', "整段转义 JSON 脱敏")
    checked += _expect_value(
        redact_secrets(r'prefix {\"api_key\": \"abcdefgh\"} suffix'),
        r'prefix {\"api_key\": \"<redacted>\"} suffix', "转义 JSON 周边文本保留")
    checked += _expect_value(
        redact_secrets(r'{\"api_key\": \"abcde\"}'),
        r'{\"api_key\": \"abcde\"}', "整段转义 JSON 长度下限")
    checked += _expect_value(
        redact_secrets(nested_expected), nested_expected, "嵌套转义 JSON 幂等")
    deep_nested = "{" * 60 + f'\\"{api_key}\\": \\"{value}\\"' + "}" * 60
    checked += _expect_value(
        redact_secrets(deep_nested),
        "{" * 60 + f'\\"{api_key}\\": \\"{mark}\\"' + "}" * 60,
        "嵌套转义 JSON 深层输入仍脱敏")
    bounded_nodes = (
        "{" * 3000 + f'\\"{api_key}\\": \\"{value}\\"' + "}" * 3000)
    checked += _expect_value(
        redact_secrets(bounded_nodes),
        "{" * 3000 + f'\\"{api_key}\\": \\"{mark}\\"' + "}" * 3000,
        "深层括号文本仅替换敏感值并保留结构")
    trimmed_nested = redact_secrets(nested)
    checked += _expect_value(
        "abcdef" in trimmed_nested, False, "嵌套转义 JSON 不留明文")
    oversized_nested = "x" * 270000 + f'{{"outer":"{{\\"{api_key}\\": \\"{value}\\"}}"}}'
    checked += _expect_value(
        redact_secrets(oversized_nested),
        "x" * 270000 + nested_expected,
        "超长普通前缀逐字保留并脱敏嵌套敏感值")
    deep_secret = "deep" + "secretvalue"
    deep_payload = f'{{"{api_key}": "{deep_secret}"}}'
    for _ in range(10):
        deep_payload = json.dumps({"outer": deep_payload})
    deep_out = redact_secrets(deep_payload)
    checked += _expect_value(
        (deep_secret in deep_out, mark in deep_out,
         isinstance(json.loads(deep_out), dict),
         redact_secrets(deep_out) == deep_out),
        (False, True, True, True), "十层嵌套 JSON 脱敏且外层合法幂等")
    layered_secret = "layer" + "deepsecret"
    layered = f'{{\\"{api_key}\\": \\"{layered_secret}\\"}}'
    for _ in range(5):
        layered = json.dumps(layered)[1:-1]
    layered_out = redact_secrets(layered)
    checked += _expect_value(
        (layered_secret in layered_out, mark in layered_out,
         redact_secrets(layered_out) == layered_out),
        (False, True, True), "五层转义片段脱敏并保持幂等")
    unterminated_nested = (
        f'{{"outer":"{{\\"{api_key}\\": \\"{value}')
    unterminated_out = redact_secrets(unterminated_nested)
    checked += _expect_value(
        (value in unterminated_out, mark in unterminated_out),
        (False, True), "未闭合嵌套敏感值按行失败关闭")
    for truncated in (
        f'Bearer "{value}',
        f'Basic "{value}',
        f'Proxy-Authorization: Basic "{value}',
        f'"Authorization": "Custom.Scheme {value}',
        f'"Proxy-Authorization": "Custom.Scheme {value}',
    ):
        truncated_out = redact_secrets(truncated)
        checked += _expect_value(
            (value in truncated_out, mark in truncated_out),
            (False, True), f"截断引号认证失败关闭 {truncated[:40]}")
    late_secret = "late" + "secretvalue"
    late_text = "x" * 262000 + f'{{"{api_key}": "{late_secret}"}}'
    started = time.monotonic()
    late_out = redact_secrets(late_text)
    checked += _expect_value(
        (late_secret in late_out, time.monotonic() - started < 3.0),
        (False, True), "262k 文本无回溯退化且不留明文")
    million = "x" * 1_000_000
    started = time.monotonic()
    million_out = redact_secrets(million)
    checked += _expect_value(
        (million_out == million,
         time.monotonic() - started < 3.0),
        (True, True), "1M 普通文本逐字保留且无回溯退化")
    plain_oversized = "x" * 270000
    checked += _expect_value(
        redact_secrets(plain_oversized), plain_oversized,
        "270k 普通文本逐字保留")
    brace_heavy = "{" * 2100 + "}" * 2100
    checked += _expect_value(
        redact_secrets(brace_heavy), brace_heavy,
        "2100 组括号普通文本逐字保留")
    backslash_heavy = "\\" * 300000
    checked += _expect_value(
        redact_secrets(backslash_heavy), backslash_heavy,
        "300k 反斜杠普通文本逐字保留")
    both_ends = (
        f'{{"{api_key}": "{value}"}}' + "x" * 270000
        + f'{{"{token_key}": "{value}"}}')
    checked += _expect_value(
        redact_secrets(both_ends),
        f'{{"{api_key}": "{mark}"}}' + "x" * 270000
        + f'{{"{token_key}": "{mark}"}}',
        "超大文本前后凭据均脱敏且中段逐字保留")
    # 词边界固定 ASCII：Unicode 16.0 新增数字（如 U+10D44）在 3.14 属于 \w，
    # 中文也属于 \w；两者都按非词字符处理，凭据形态在新旧解释器上一致脱敏。
    for prefix in ("\U00010D44", "中文"):
        checked += _expect_value(redact_secrets(f"{prefix}Bearer {value}"),
                                 f"{prefix}Bearer {mark}", f"前缀 Bearer {prefix!r}")
        checked += _expect_value(redact_secrets(f"{prefix}basic {value}"),
                                 f"{prefix}basic {mark}", f"前缀 Basic {prefix!r}")
        checked += _expect_value(redact_secrets(f"{prefix}Cookie: sid={value}"),
                                 f"{prefix}Cookie: {mark}", f"前缀 Cookie {prefix!r}")
        checked += _expect_value(
            redact_secrets(f"{prefix}https://user:pass@example.test/x"),
            f"{prefix}https://{mark}@example.test/x", f"前缀 URL {prefix!r}")
        checked += _expect_value(redact_secrets(f"{prefix}sk-{value}"),
                                 f"{prefix}{mark}", f"前缀 sk {prefix!r}")
        for label, key in vendor_keys:
            checked += _expect_value(
                redact_secrets(f"{prefix}{key}"), f"{prefix}{mark}",
                f"前缀 {label} {prefix!r}")
        checked += _expect_value(redact_secrets(f"{prefix}{jwt}"), f"{prefix}{mark}",
                                 f"前缀 JWT {prefix!r}")
        checked += _expect_value(redact_secrets(f"{prefix}token={value}"),
                                 f"{prefix}token={mark}", f"前缀赋值 {prefix!r}")
    checked += _expect_value(redact_secrets(f"xBasic {value}"),
                             f"xBasic {value}", "Basic ASCII 词前缀")

    secret = Secret("value-123")
    checked += _expect_value(secret.get(), "value-123", "取值")
    checked += _expect_value(bool(secret), True, "非空布尔")
    checked += _expect_value(bool(Secret("")), False, "空布尔")
    checked += _expect_value(
        (str(secret), repr(secret)), (mark, mark), "占位符")
    checked += _expect_value(
        "value-123" in (str(secret) + repr(secret)), False, "明文不出现")
    checked += _expect_raises(lambda: json.dumps(secret), TypeError, "不可 JSON 序列化")
    checked += _expect_value(hasattr(secret, "__dict__"), False, "仅槽位")
    checked += _expect_raises(
        lambda: setattr(secret, "other", "x"), AttributeError, "拒绝额外属性")
    return checked


def check_secret() -> int:
    module = _read(MODULE)
    checked = _expect(PATTERN_FRAGMENTS, module, MODULE)
    checked += _expect(SECRET_FRAGMENTS, module, MODULE)
    checked += _expect(REDACT_FRAGMENTS, module, MODULE)
    # 脱敏顺序：空值短路 → 已知原值 → Bearer → 厂商密钥 → 赋值形式。
    checked += _ordered(
        (
            "if not text:",
            "for candidate in extra:",
            "out = _PATTERNS[0].sub(_redact_auth_header, out)",
            "out = _PATTERNS[1].sub(_REDACTED, out)",
            "out = _PATTERNS[2].sub(_redact_assignment, out)",
            "out = _PATTERNS[3].sub(_redact_cookie_header, out)",
            "out = _PATTERNS[4].sub(lambda match:",
            "return _redact_nested_json(out)",
        ),
        module,
        MODULE,
    )
    # 结构性保证：非 dataclass、仅一个槽位、repr 与 str 共用占位符。
    if "@dataclass" in module:
        raise ValueError(f"{MODULE} 的 Secret 不得使用 dataclass")
    patterns = module.split("_PATTERNS = (", 1)[1].split("\n)\n", 1)[0]
    if patterns.count("re.compile(") != 5:
        raise ValueError(f"{MODULE} 的凭据形态必须恰为五种")
    if 'return self._value' in module.split("def __repr__", 1)[1]:
        raise ValueError(f"{MODULE} 的 repr 不得返回明文")
    if "len(candidate) >= 6" not in module:
        raise ValueError(f"{MODULE} 的原值替换必须有长度下限")
    if '<redacted>' not in module:
        raise ValueError(f"{MODULE} 必须保留固定占位符")
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    total = checked + 1 + _behavior_checks()
    reference = _read(TECHNICAL_REFERENCE)
    if f"总项数 {total}。" not in reference:
        raise ValueError(f"{TECHNICAL_REFERENCE} 的凭据检查计数应为「总项数 {total}」")
    return total


def main() -> int:
    try:
        checked = check_secret()
    except ValueError as error:
        print(f"凭据脱敏核对失败，{error}", file=sys.stderr)
        return 2
    print(f"凭据脱敏一致：{checked} 项包装、形态、顺序防护与行为对照")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
