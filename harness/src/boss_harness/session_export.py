"""会话只读导出（复盘与问题报告）。

职责参考 Pi MIT 固定提交 a14cdf90f0a76532f3e20bc3c01872837cef24ba 的
packages/coding-agent/src/core/session-export.ts（按当前分支序列化会话）与
export-html/（完整条目 + leaf 渲染为可阅读文档）。本模块独立实现，不复制 Pi 源码：

- 只读取已持久的会话条目，不写会话、不调用模型或工具、不发事件；
- 输出 Markdown、JSON 或自包含 HTML 文本，由外壳主进程经保存对话框写盘，内核不触碰导出目标路径；
- 默认脱敏：凭据、令牌、环境变量、本机绝对路径与附件内容一律不导出；工具结果只保留
  结构与执行状态，个人信息按工具数据中识别到的字段值在全文打码（未出现在工具数据中的
  姓名可能无法识别）；调用方显式传入 ``includeToolResults`` 才导出工具参数与结果明文
  （凭据与路径仍脱敏）；
- 区分用户输入、模型输出（模型判断）、工具调用（平台事实来源）、Harness 失败或阻断提示
  （非模型输出，不会进入后续模型上下文）、模型尝试审计投影（非模型输出）与模型生成的摘要；
- 附带当前会话的队列状态（尚未形成回合的排队、暂停与已撤回消息）；
- 输出有字节上限，超限按条目截断并在文末标注；JSON 元数据自身超限时先有界裁剪
  摘要任务明细并标注 ``summaryJobsTruncated``。
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any, Callable, Iterable

from boss_harness.compaction import verified_policy
from boss_harness.context import harness_notice as _harness_notice, tool_execution_status
from boss_harness.item_content import wire_text
from boss_harness.models.secret import redact_secrets
from boss_harness.protocol import PROTOCOL_VERSION
from boss_harness.session import (BRANCH_SUMMARY_ENTRY_TYPE, SessionStore, _parse_iso_timestamp,
                                  bounded_skill_ids, branch_summary_issue)
from boss_harness.usage import SOURCE as USAGE_SOURCE, summarize_usage

EXPORT_FORMATS = ("markdown", "json", "html")
DEFAULT_EXPORT_BYTES = 512 * 1024
MIN_EXPORT_BYTES = 64 * 1024
# 响应须低于传输单页上限（1 MiB，JSON 字符串转义会放大）。
MAX_EXPORT_BYTES = 768 * 1024
MAX_TEXT_CHARS = 16_000
MAX_RESULT_CHARS = 16_000
MAX_PII_VALUES = 4_000
MAX_QUEUE_ITEMS = 20
MAX_QUEUE_INPUT_CHARS = 800
EXPORT_SCHEMA = "boss-harness-session-export/1"
# 持久工具参数/结果可能被外部改写为任意深度；导出清理是纯 Python 递归，
# 超过解释器上限会让整个导出请求 -32603。与投影路径共用 64 层上限。
MAX_SCRUB_DEPTH = 64
DEPTH_MARK = "[嵌套层级超出显示上限]"

SECRET_MARK = "[已脱敏:凭据]"
ENV_MARK = "[已脱敏:环境变量]"
PATH_MARK = "[已脱敏:本机路径]"
PII_MARK = "[已打码:候选人信息]"
OMITTED = "[已省略]"

# 只读招聘工具的检索条件；其余参数（候选人 / 职位标识、招呼文本等）默认省略。
_SAFE_ARGUMENTS = frozenset({"keyword", "query", "page", "city", "salary", "experience", "education", "action"})
# 工具结果中视为候选人个人信息的字段（归一化：小写、去掉 _ - 空格）。
_PII_KEYS = frozenset({
    "name", "geekname", "realname", "candidatename", "fullname", "nickname", "username", "姓名", "名字",
    "phone", "mobile", "tel", "telephone", "phonenumber", "mobilephone", "手机", "手机号", "电话",
    "email", "mail", "emailaddress", "邮箱", "wechat", "weixin", "wx", "wechatid", "weixinid", "微信",
    "微信号", "resume", "resumetext", "resumecontent", "resumedesc", "resumedescription", "简历", "简历正文",
    "idcard", "身份证", "address", "地址", "住址", "contact", "联系方式",
    "geekdesc", "geekdescription", "workcontent",
})
#: 词边界与数字类固定为 ASCII。``\b`` / ``\w`` / ``\d`` 的接受集合随 Unicode 版本扩大
#: （3.14 的 Unicode 16.0 新增 Garay 等十进制数字与一批字母），新增字符会吞掉凭据前的
#: 词边界或把非 ASCII 数字串当作手机号 / 身份证，同一份导出在不同解释器上脱敏结果不同。
_PII_PATTERNS = (
    re.compile(r"[^\s@]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    re.compile(r"(?<![0-9A-Za-z])(?:\+?86[ -]?)?1[3-9][0-9](?:[ -]?[0-9]{4}){2}(?![0-9A-Za-z])"),
    re.compile(r"(?<![0-9A-Za-z])[0-9]{17}[0-9Xx](?![0-9A-Za-z])"),
    re.compile(r"(?i)(微信号?|wechat|weixin|vx|wx)(\s*[:：]?\s*)[A-Za-z0-9][-_A-Za-z0-9]{5,19}"),
)
#: 邮箱本地部所在的极大非空白、非 ``@`` 段。``[^\s@]+`` 只可能在本段末尾的 ``@``
#: 处结束，因此同一段内所有起点得到同一个域名结果，最左命中必然是段的起点；逐个
#: 起点重试同一段会让超长无空白串呈平方级回溯，这里每段只判定一次。
_EMAIL_RUN = re.compile(r"[^\s@]+")
_TOKEN_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    # Header values may be JSON-quoted (`"Authorization": "Basic …"`) or plain `Cookie: …`.
    # 边界与 redact_secrets 一致：引号开头且闭合引号后只剩 JSON 结构符或行尾时按引号串替换，
    # 否则整行都是头部值，替换到行尾，避免在头部中间的引号处提前结束。
    re.compile(
        r"(?i)(?<![A-Za-z0-9_])(cookie|set-cookie|authorization|proxy-authorization)(?![A-Za-z0-9_])"
        r"([\"']?\s*[:=]\s*)"
        r"(?:(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]\)]|$|\n))"
        r"|([^\n]+))"
    ),
    # 平台 Cookie 凭据（wt2 / __zp_* / zp_token / bst / wbg）。等号形式与 JSON 键值形式都要覆盖：
    # 键名可被单 / 双引号包裹（`"wt2": "…"`、`'wt2': '…'`），分隔符允许 `=` 或 `:` 与可选空白；
    # 值可为双 / 单引号串（闭合引号后只剩 JSON 结构符或行尾时按引号串替换、保留引号）
    # 或裸 token（到分号或空白为止）。引号 / 冒号分支沿用 _TOKEN_PATTERNS[1] 的写法。
    re.compile(
        r"(?i)(?<![A-Za-z0-9_])"
        r"(__zp_[a-z_]*|wt2|zp_token|bst|wbg)(?![A-Za-z0-9_])"
        r"([\"']?\s*[=:]\s*)"
        r"(?:(\")((?:[^\"\\\n]|\\.)*)\"(?=[ \t]*(?:[,}\]]|$|\n))"
        r"|(')((?:[^'\\\n]|\\.)*)'(?=[ \t]*(?:[,}\]]|$|\n))"
        r"|([^;\s]+))"
    ),
    re.compile(r"(?<![A-Za-z0-9_])(?=[A-Za-z0-9_+=/-]*[0-9])(?=[A-Za-z0-9_+=/-]*[A-Za-z])[A-Za-z0-9_+=/-]{40,}"),
)


def _redact_header_value(match: re.Match[str], mark: str) -> str:
    """按匹配分支替换头部值：引号串保留引号，其余整行替换。"""
    quote = match.group(3) or match.group(5) or ""
    return f"{match.group(1)}{match.group(2)}{quote}{mark}{quote}"


def _redact_platform_credential(match: re.Match[str], mark: str) -> str:
    """按匹配分支替换平台 Cookie 凭据：引号值保留引号，等号 / 冒号形式保留分隔符。"""
    quote = match.group(3) or match.group(5) or ""
    if quote:
        return f"{match.group(1)}{match.group(2)}{quote}{mark}{quote}"
    return f"{match.group(1)}={mark}"


# Vendor key prefixes (case-insensitive) and RFC 3986 userinfo, neither of which the
# generic long-token rule covers for short keys.
_KEY_PATTERN = re.compile(r"(?i)(?<![A-Za-z0-9_])(?:sk|pk|rk)-[A-Za-z0-9_-]{8,}")
_URL_USERINFO = re.compile(r"(?i)(?<![A-Za-z0-9_])([a-z][a-z0-9+.-]*://)[^\[\]/\s:@]+:[^\[\]/\s@]+@")
# Any UPPER_CASE assignment key, with or without an underscore.
# 引号值内的反斜杠转义（含 `\"` / `\'`）属于同一个值；否则会在转义引号处提前闭合。
# 赋值只匹配 key 与 =，值由 _redact_env_value() 按引号 / 标记 / 普通 token 显式解析。
_ENV_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]{2,})\s*=\s*")
_SENSITIVE_ENV = re.compile(r"(?i)(key|token|secret|password|passwd|cookie|auth|credential|session)")
# 路径段允许括号、方括号与撇号（`/Users/a (机密)/b.pdf`、`O'Brien`、`[2024]`），
# 否则脱敏会在标点处提前结束，把剩余目录与文件名原样留在导出里。
# 撇号先纳入匹配，再由 `_quoted_path_end()` 在单引号包裹路径中裁掉闭合引号；
# 这样既不会在 `O'Brien'/file` 处截断，也不会用无界前瞻引入平方级扫描。
_PATH_CHAR = r"[^\s/\\\"`<>|{}，。；：、！？《》“”‘’]"
_PATH_SEGMENT = rf"{_PATH_CHAR}+"
# 常见单段系统根路径。通用分支要求至少两段，避免把正文中的 `/help` 当成路径；
# 单段根目录（如 `/etc`）单独识别。
_ROOT_NAMES = ("Applications", "Library", "System", "Users", "Volumes", "bin", "boot",
               "dev", "etc", "home", "media", "mnt", "nix", "opt", "private", "proc",
               "root", "run", "sbin", "srv", "sys", "tmp", "usr", "var")
_SINGLE_SEGMENT_PATH = re.compile(
    r"(?<![A-Za-z0-9_:/.~-])/(?:" + "|".join(_ROOT_NAMES) + r")(?![A-Za-z0-9_/-])")
# 中文紧邻路径（`配置见/etc`）也应匹配，因此禁止位只看 ASCII 标识符字符；
# URL、分数与 `and/or` 这类斜杠词仍由前一位字母或数字挡住。
_WIN_CHAR = r"[^\s\\/\"<>|]"
_WIN_SEGMENT = rf"{_WIN_CHAR}+"
_ABSOLUTE_PATH = re.compile(
    rf"file://(?:/{_PATH_SEGMENT})+/?"
    rf"|\\\\{_WIN_SEGMENT}\\{_WIN_SEGMENT}(?:\\{_WIN_SEGMENT})*"
    rf"|(?<![A-Za-z0-9_:/.~-])(?:~|/{_PATH_SEGMENT})(?:/{_PATH_SEGMENT})+/?"
    rf"|(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?:{_WIN_SEGMENT}[\\/]?)+")
# 路径可以包含空格；只要后续 token 仍像同一条路径的延续，就一并脱敏，
# 避免 `Job Search/resume.pdf` 只遮住 `Job` 而泄漏其余部分。
_MAX_PATH_CONTINUATIONS = 8
_PATH_TOKEN_STOP = frozenset("\"`<>|{}\n\r\t，。；：、！？《》“”‘’")
_PATH_BRIDGE_CHARS = "\"'`()[]{}<>,;.:!?，。；：、！？《》“”‘’…"
_PATH_BRIDGE = frozenset(_PATH_BRIDGE_CHARS)
# 用户可控的路径标记后紧跟的尾段；由 _redact_path_marker_tails() 判定能否保留。
_PATH_MARK_TAIL = re.compile(rf"{re.escape(PATH_MARK)}([^\r\n]*)")
_MARKER_QUOTES = "\"'\u2018\u2019\u201c\u201d\u300c\u300d\u300e\u300f\u00ab\u00bb\u201e\u201a\u2039\u203a"
_MARKER_TAIL_PUNCTUATION = frozenset(",;，；.。:：!?！？、)]}）］｝》`…")
_DOTTED_NAME = re.compile(r"[^./\\\s]+\.[A-Za-z0-9]{1,10}")
_ENV_AFTER_QUOTE = frozenset(" \t\r\n,;，；.。:：!?！？、)]}」』”’）］｝》…")


class _ScrubbedJsonText(str):
    """已逐字段脱敏的序列化 JSON，不再按自由文本二次改写转义与结构。"""


def _last_path_segment(value: str) -> str:
    return re.split(r"[/\\]", value.rstrip("/\\"))[-1]


def _ascii_upper_start(value: str) -> bool:
    """路径延续只认 ASCII 大写开头；`isupper()` 的集合随 Unicode 版本扩大。"""
    return bool(value) and "A" <= value[0] <= "Z"


def _continues_path(token: str, *, previous_upper: bool) -> bool:
    """判断空白后的 token 是否仍是同一条路径，而不是紧邻的普通正文。

    只认三种证据：token 自带路径分隔符、token 形似 `name.ext`、或与 ASCII 大写
    开头的目录名同级。纯中文正文（`/etc 只是单段根`）不构成延续证据——
    无条件吞并会把正文误脱敏。
    """
    core = token.strip(_PATH_BRIDGE_CHARS)
    if not core:
        return False
    if "/" in core or "\\" in core:
        return True
    if _DOTTED_NAME.fullmatch(core) is not None:
        return True
    # `/Users/x/Job Search`：与已匹配末段同为 ASCII 大写开头的目录名。
    return previous_upper and _ascii_upper_start(token)


def _short_text(value: Any, limit: int) -> str | None:
    """持久记录中的短标量：只保留非空字符串并限长，其他类型按缺失处理。"""
    return value if isinstance(value, str) and value and len(value) <= limit else None


def _status_text(value: Any, *, default: str) -> str:
    """条目状态只接受有界字符串；畸形值显式降级，避免深嵌套对象进入 JSON 编码。"""
    if isinstance(value, str) and value and len(value) <= 64:
        return value
    return default if value is None else "unknown"


def _path_end(text: str, start: int, end: int) -> int:
    """把已匹配路径延伸到包含空格或闭合引号的后续 token；否则保留原分隔符。"""
    upper = _ascii_upper_start(_last_path_segment(text[start:end]))
    for _ in range(_MAX_PATH_CONTINUATIONS):
        token_start = end
        while (token_start < len(text)
               and (text[token_start] in " \t" or text[token_start] in _PATH_BRIDGE)):
            token_start += 1
        if token_start == end:
            break
        token_end = token_start
        while (token_end < len(text) and text[token_end] not in _PATH_TOKEN_STOP
               and not text[token_end].isspace()):
            token_end += 1
        token = text[token_start:token_end]
        if not token or not _continues_path(token, previous_upper=upper):
            break
        end = token_end
        upper = _ascii_upper_start(_last_path_segment(token))
    return end


def _rewound_path_end(text: str, start: int, end: int) -> int:
    """空格、引号或花括号切开的整段路径以分隔符或文件名收尾时，把切分点纳入脱敏。

    初始匹配在空格处截断后，向前看本行内从匹配末尾到行尾的窗口；若窗口内存在
    以路径分隔符或形似 `name.ext` 的最终文件名收尾的证据 token，说明切分点之间
    都是同一条路径的目录词：从匹配末尾继续有界吞并空白后的 token，直到抵达证据
    处。普通正文（`/Users/unknown/Job search notes`、`见 /Users/x/my 的说明`）
    之后没有路径证据，不触发吞并，不被过度脱敏。窗口覆盖到行尾而非固定 128
    字符，避免目录词总跨度超过旧窗口时证据落在窗外导致文件名残留（#4990）。
    """
    # 证据窗口限制在本行内：换行后的内容属于另一条路径或正文，
    # 跨行匹配会把下一行的路径证据误当成本行的延续。
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    window = text[end:line_end]
    if not window:
        return end
    # 窗口内最后一个以分隔符或形似 `name.ext` 收尾的 token 即整段路径证据；
    # 中文正文（`。请查收`、` 里`）不构成证据，不会掩盖文件名。
    evidence_end = -1
    for token in re.finditer(r"[^\s\"`<>|{}，。；：、！？《》“”‘’]+", window):
        core = token.group(0).strip(_PATH_BRIDGE_CHARS)
        if core and ("/" in core or "\\" in core
                     or _DOTTED_NAME.fullmatch(core) is not None):
            evidence_end = token.end()
    if evidence_end < 0:
        return end
    # 从匹配末尾继续吞并空白后的 token，直到抵达证据窗口末尾或无 token 可吞。
    limit = end + evidence_end
    position = end
    while position < len(text) and position < limit:
        token_start = position
        while (token_start < len(text)
               and (text[token_start] in " \t" or text[token_start] in _PATH_BRIDGE)):
            token_start += 1
        if token_start == position or token_start >= limit:
            break
        token_end = token_start
        while (token_end < len(text) and text[token_end] not in _PATH_TOKEN_STOP
               and not text[token_end].isspace()):
            token_end += 1
        if token_end == token_start:
            break
        position = token_end
    return position if position > end else end


def _quoted_path_end(text: str, start: int, end: int) -> int:
    """单引号包裹路径保留闭合引号；只裁掉其后没有实质内容的尾随引号。"""
    if start == 0 or text[start - 1] != "'":
        return end
    quote = text.rfind("'", start, end)
    if quote < start:
        return end
    suffix = text[quote + 1:end]
    if any(char not in _PATH_BRIDGE for char in suffix):
        return end
    return quote


def _quoted_value_end(value: str, quote: str) -> int | None:
    """返回含结束引号的值末尾；双引号按反斜杠转义，单引号按双写转义。"""
    index = 1
    while index < len(value):
        char = value[index]
        if quote == "'":
            if char == "'":
                if index + 1 < len(value) and value[index + 1] == "'":
                    index += 2
                    continue
                return index + 1
            index += 1
            continue
        if char == "\\":
            index += 2
        elif char == quote:
            return index + 1
        else:
            index += 1
    return None


def _line_end_at(text: str, start: int) -> int:
    newline = text.find("\n", start)
    carriage = text.find("\r", start)
    ends = [position for position in (newline, carriage) if position != -1]
    return min(ends) if ends else len(text)


def _paragraph_end(text: str, start: int) -> int:
    match = re.search(r"(?:\r\n|\n|\r)[ \t]*(?:\r\n|\n|\r)", text[start:])
    return start + match.start() if match else len(text)


def _marker_tail_is_safe(tail: str) -> bool:
    """完整脱敏标记后的尾段是否可原样保留（幂等，不吞普通正文）。

    允许：结束、ASCII 空格、普通标点 / 单个结束引号 / 反引号作为分隔，以及这些
    分隔后接普通正文。标记后直接贴字母数字或路径、反斜杠、Unicode 空白、起始引号
    后接正文，以及分隔后仍接引号或 Unicode 空白，继续失败关闭。
    """
    if not tail:
        return True
    if all(char == " " for char in tail):
        return True
    index = 0
    consumed_delimiter = False
    while index < len(tail):
        char = tail[index]
        if char == " " or char in _MARKER_TAIL_PUNCTUATION:
            consumed_delimiter = True
            index += 1
            continue
        if char in _MARKER_QUOTES:
            if index == len(tail) - 1:
                return True
            next_char = tail[index + 1]
            if next_char == " " or next_char in _MARKER_TAIL_PUNCTUATION:
                consumed_delimiter = True
                index += 1
                continue
            return False
        break
    if index == len(tail):
        return True
    if not consumed_delimiter:
        return False
    rest = tail[index:]
    if rest[0] in _MARKER_QUOTES or rest[0] == "\\":
        return False
    if rest[0].isspace():
        return False
    return True


def _redact_env_value(text: str, start: int, line_end: int) -> tuple[int, bool]:
    """解析赋值值：返回消费长度与是否需要替换。

    引号值按全文本扫描，可以跨行；未闭合引号消费到当前段落结束，避免吞掉后续
    段落。完整标记后若紧跟普通正文，只消费标记本身并保持幂等；直接粘连、Unicode
    空白、反斜杠或引号后接正文等可疑尾段与闭合引号后直接粘连的文本失败关闭。
    """
    if start >= line_end:
        return 0, False
    first = text[start]
    if first in " \t":
        return 0, False
    if first in "\"'":
        end = _quoted_value_end(text[start:], first)
        if end is None:
            return _paragraph_end(text, start) - start, True
        after = start + end
        after_char = text[after] if after < len(text) else ""
        attached = bool(after_char) and after_char not in _ENV_AFTER_QUOTE
        if text[start + 1:after - 1] == ENV_MARK and not attached:
            return end, False
        if attached:
            return _line_end_at(text, after) - start, True
        return end, True
    if text.startswith(ENV_MARK, start):
        tail = text[start + len(ENV_MARK):line_end]
        if _marker_tail_is_safe(tail):
            return len(ENV_MARK), False
        return line_end - start, True
    end = start
    while end < len(text) and text[end] not in " \t\r\n":
        end += 1
    return end - start, True


def _normalize_key(key: Any) -> str:
    return re.sub(r"[\s_-]", "", str(key)).lower()


class Redactor:
    """Default-deny text scrubbing; counts what it replaced for the export header."""

    def __init__(self, *, secrets: Iterable[str], paths: Iterable[str]) -> None:
        self.secrets = sorted({value for value in secrets if isinstance(value, str) and len(value) >= 6},
                              key=len, reverse=True)
        self.paths = sorted({value.rstrip("/\\") for value in paths
                             if isinstance(value, str) and len(value.rstrip("/\\")) > 1}, key=len, reverse=True)
        # A known path prefix swallows the rest of that path so no trailing segment survives.
        # 尾段与通用路径段使用同一套排除字符：括号、方括号与撇号都是合法路径字符，
        # 否则前缀会在 `/Users/x/[2024]/` 处提前截断，把文件名留在导出里。
        tail = rf"(?:[/\\\\]{_PATH_SEGMENT})*"
        self.path_patterns = [re.compile(re.escape(value) + f"(?:{tail})?") for value in self.paths]
        self.pii_values: list[str] = []
        self.counts = {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}

    def collect_personal(self, value: Any, *, depth: int = 0) -> None:
        """Remember candidate identity values from tool data so they are masked everywhere."""
        if depth > 32 or len(self.pii_values) >= MAX_PII_VALUES:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if _normalize_key(key) in _PII_KEYS:
                    self._remember(child, depth + 1)
                self.collect_personal(child, depth=depth + 1)
        elif isinstance(value, list):
            for child in value[:2_000]:
                self.collect_personal(child, depth=depth + 1)

    def _remember(self, value: Any, depth: int) -> None:
        if depth > 32 or len(self.pii_values) >= MAX_PII_VALUES:
            return
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str):
            text = value.strip()
            if 2 <= len(text) <= 4_000 and text not in self.pii_values:
                self.pii_values.append(text)
        elif isinstance(value, (list, dict)):
            for child in (value.values() if isinstance(value, dict) else value[:200]):
                self._remember(child, depth + 1)

    def finalize(self) -> None:
        self.pii_values.sort(key=len, reverse=True)

    def _sub(self, pattern: re.Pattern, repl: Any, text: str, counter: str) -> str:
        result, count = pattern.subn(repl, text)
        self.counts[counter] += count
        return result

    def _sub_emails(self, text: str) -> str:
        """与 ``_PII_PATTERNS[0].subn`` 逐字等价，但按跑段推进避免平方级回溯。"""
        pattern = _PII_PATTERNS[0]
        pieces: list[str] = []
        copied = 0
        count = 0
        position = 0
        length = len(text)
        while position < length:
            local = _EMAIL_RUN.match(text, position)
            if local is None:
                position += 1
                continue
            end = local.end()
            if end == length or text[end] != "@":
                position = end
                continue
            match = pattern.match(text, position)
            if match is None:
                position = end
                continue
            pieces.append(text[copied:match.start()])
            pieces.append(PII_MARK)
            copied = position = match.end()
            count += 1
        if count == 0:
            return text
        pieces.append(text[copied:])
        self.counts["personalInfo"] += count
        return "".join(pieces)

    def _sub_paths(self, pattern: re.Pattern, text: str) -> str:
        """Replace each path match, extending it over space-separated path tokens."""
        parts: list[str] = []
        cursor = 0
        count = 0
        for match in pattern.finditer(text):
            if match.start() < cursor:
                continue
            match_end = _quoted_path_end(text, match.start(), match.end())
            end = _path_end(text, match.start(), match_end)
            if pattern is _ABSOLUTE_PATH:
                end = _rewound_path_end(text, match.start(), end)
            if (match_end < match.end() and end < len(text)
                    and text[end] in _MARKER_QUOTES):
                line_end = _line_end_at(text, end)
                if not _marker_tail_is_safe(text[end:line_end]):
                    while end < line_end and text[end] not in " \t":
                        end += 1
            parts.append(text[cursor:match.start()])
            parts.append(PATH_MARK)
            cursor = end
            count += 1
        if not count:
            return text
        parts.append(text[cursor:])
        self.counts["paths"] += count
        return "".join(parts)

    def _redact_environment(self, text: str) -> str:
        """按赋值解析环境变量值；引号值可跨行，完整标记幂等，可疑尾段 fail closed。"""
        parts: list[str] = []
        cursor = 0
        count = 0
        line_end = -1
        while True:
            match = _ENV_ASSIGNMENT.search(text, cursor)
            if match is None:
                break
            value_start = match.end()
            if line_end < value_start:
                newline = text.find("\n", value_start)
                carriage = text.find("\r", value_start)
                ends = [position for position in (newline, carriage) if position != -1]
                line_end = min(ends) if ends else len(text)
            consumed, changed = _redact_env_value(text, value_start, line_end)
            parts.append(text[cursor:match.start()])
            if changed:
                parts.append(match.group(1) + "=" + ENV_MARK)
                count += 1
            else:
                parts.append(match.group(0))
                parts.append(text[value_start:value_start + consumed])
            cursor = value_start + consumed
        parts.append(text[cursor:])
        self.counts["environment"] += count
        return "".join(parts)

    def _redact_path_marker_tails(self, text: str) -> str:
        """完整路径标记后只保留可确认的普通正文尾段，其余失败关闭。"""
        parts: list[str] = []
        cursor = 0
        emit = 0
        count = 0
        while True:
            match = _PATH_MARK_TAIL.search(text, cursor)
            if match is None:
                break
            if _marker_tail_is_safe(match.group(1)):
                cursor = match.start() + len(PATH_MARK)
                continue
            parts.append(text[emit:match.start()])
            parts.append(PATH_MARK)
            emit = match.end()
            cursor = match.end()
            count += 1
        if not count:
            return text
        parts.append(text[emit:])
        self.counts["paths"] += count
        return "".join(parts)

    def sensitive(self, text: str) -> str:
        """Credentials, tokens, environment values and local paths; applied to every exported string."""
        for value in self.secrets:
            if value in text:
                self.counts["secrets"] += text.count(value)
                text = text.replace(value, SECRET_MARK)
        scrubbed = redact_secrets(text, extra=tuple(self.secrets))
        if scrubbed != text:
            self.counts["secrets"] += scrubbed.count("<redacted>")
            text = scrubbed.replace("<redacted>", SECRET_MARK)
        text = self._sub(_TOKEN_PATTERNS[0], SECRET_MARK, text, "secrets")
        text = self._sub(_TOKEN_PATTERNS[1],
                         lambda m: _redact_header_value(m, SECRET_MARK), text, "secrets")
        text = self._sub(_TOKEN_PATTERNS[2],
                         lambda m: _redact_platform_credential(m, SECRET_MARK), text, "secrets")
        text = self._sub(_KEY_PATTERN, SECRET_MARK, text, "secrets")
        text = self._sub(_URL_USERINFO, lambda m: m.group(1) + SECRET_MARK + "@", text, "secrets")
        text = self._redact_environment(text)
        text = self._redact_path_marker_tails(text)
        for pattern in self.path_patterns:
            text = self._sub_paths(pattern, text)
        text = self._sub_paths(_ABSOLUTE_PATH, text)
        text = self._sub_paths(_SINGLE_SEGMENT_PATH, text)
        return self._sub(_TOKEN_PATTERNS[3], SECRET_MARK, text, "secrets")

    def personal(self, text: str) -> str:
        for value in self.pii_values:
            if value in text:
                self.counts["personalInfo"] += text.count(value)
                text = text.replace(value, PII_MARK)
        text = self._sub_emails(text)
        text = self._sub(_PII_PATTERNS[1], PII_MARK, text, "personalInfo")
        text = self._sub(_PII_PATTERNS[2], PII_MARK, text, "personalInfo")
        return self._sub(_PII_PATTERNS[3], lambda m: m.group(1) + m.group(2) + PII_MARK, text, "personalInfo")

    def text(self, value: Any, *, limit: int = MAX_TEXT_CHARS) -> str:
        """Full default scrubbing for free text (titles, inputs, model output, summaries)."""
        if not isinstance(value, str):
            return ""
        return _clip(self.personal(self.sensitive(value)), limit)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…（本段已截断：原长 {len(text):,} 字符，仅保留前 {limit:,} 字符）"


def _known_secrets(extra: Iterable[str]) -> list[str]:
    values = [value for value in extra if value]
    for key, value in os.environ.items():
        if _SENSITIVE_ENV.search(key) and isinstance(value, str) and len(value) >= 8:
            values.append(value)
    return values


def _known_paths(extra: Iterable[Path | str]) -> list[str]:
    values = [str(value) for value in extra if value]
    try:
        values.append(str(Path.home()))
    except (OSError, RuntimeError):
        pass
    for value in list(values):
        try:
            values.append(str(Path(value).resolve()))
        except (OSError, RuntimeError):
            pass
    return values


def _describe_value(value: Any, redactor: "Redactor | None" = None) -> str:
    if isinstance(value, list):
        return f"列表 {len(value):,} 项"
    if isinstance(value, dict):
        keys = [(redactor.personal(redactor.sensitive(str(key))) if redactor is not None else str(key))[:40]
                for key in list(value)[:12]]
        more = "…" if len(value) > 12 else ""
        return "对象（字段：" + "、".join(keys) + more + "）"
    if value is None:
        return "空"
    if isinstance(value, bool):
        return "布尔值"
    if isinstance(value, (int, float)):
        return "数值"
    if isinstance(value, str):
        return f"文本 {len(value):,} 字符"
    return "未知类型"


def _structure(data: Any, redactor: "Redactor") -> dict:
    """Shape of tool data without values: top-level type, list sizes and (redacted) field names."""
    def name(key: Any) -> str:
        return redactor.personal(redactor.sensitive(str(key)))[:40]

    shape: dict[str, Any] = {"type": _describe_value(data, redactor)}
    if isinstance(data, dict):
        shape["fields"] = {name(key): _describe_value(value, redactor) for key, value in list(data.items())[:24]}
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        shape["itemFields"] = [name(key) for key in list(data[0])[:24]]
    return shape


def _pagination(value: Any, redactor: "Redactor") -> dict | None:
    if not isinstance(value, dict):
        return None
    out = {}
    for key in ("page", "has_more", "hasMore", "total", "total_kind", "page_size"):
        item = value.get(key)
        if item is None or isinstance(item, (bool, int, float)) or (isinstance(item, str) and len(item) <= 40):
            if key in value:
                out[key] = (redactor.personal(redactor.sensitive(item))
                            if isinstance(item, str) else item)
    return out


def _code_text(value: Any) -> str:
    """Neutralise backticks and line breaks for a code span or escaped HTML text."""
    return str(value).replace("`", "'").replace("\r", " ").replace("\n", " ")


# 正文里的行内 Markdown 定界符：链接、图片、原生 HTML、强调、删除线与表格单元。
# 尖括号与 & 使用 HTML 实体，避免 GFM 自动链接吞掉反斜杠后重新解释标签。
_INLINE_ESCAPES = str.maketrans({
    "\\": "\\\\",
    "[": "\\[",
    "]": "\\]",
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "*": "\\*",
    "_": "\\_",
    "~": "\\~",
    "|": "\\|",
})
_SINGLE_LINE_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _inline_text(value: Any) -> str:
    """Escape inline Markdown delimiters in a single line of platform/user-supplied text."""
    return _single_line_text(value).translate(_INLINE_ESCAPES)


def _single_line_text(value: Any) -> str:
    """Normalise code text to one printable line shared by Markdown inline forms."""
    return _SINGLE_LINE_CONTROLS.sub(" ", _code_text(value))


def _inline_code(value: Any) -> str:
    """A code span that cannot be broken by backticks, line breaks or control separators."""
    return "`" + _single_line_text(value) + "`"


def _duration_text(ms: int) -> str:
    """Human-readable duration; desktop and notifications mirror it via shared ``formatDurationMs``."""
    seconds = (ms + 500) // 1000
    if seconds < 1:
        return "不足 1 秒"
    if seconds < 60:
        return f"{seconds} 秒"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} 分 {rest} 秒" if rest else f"{minutes} 分"
    hours, tail = divmod(minutes, 60)
    return f"{hours} 小时 {tail} 分" if tail else f"{hours} 小时"


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO timestamp only when it carries a timezone; naive values stay unknown."""
    parsed = _parse_iso_timestamp(value)
    return parsed if parsed is not None and parsed.tzinfo is not None else None


def _timestamp_duration(start: Any, end: Any) -> int | None:
    """Elapsed milliseconds between two timezone-aware timestamps; reversed or bad values are unknown."""
    first, last = _parse_timestamp(start), _parse_timestamp(end)
    if first is None or last is None or last < first:
        return None
    return int(round((last - first).total_seconds() * 1000))


def _deadline_text(value: Any) -> str | None:
    """Approval deadlines are persisted as Unix seconds; export an unambiguous UTC timestamp.

    持久整数没有位数上限：``10**400`` 这类值在 ``float()`` 处就抛 ``OverflowError``。
    期限只用于展示，溢出与非有限值一样按「无期限」处理，绝不让整次导出失败。
    """
    if type(value) not in (int, float):
        return None
    try:
        if not math.isfinite(float(value)) or value <= 0:
            return None
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _fence(text: str, language: str = "text") -> str:
    longest = max((len(run) for run in re.findall(r"`+|~+", text)), default=0)
    marker = "`" * max(3, longest + 1)
    return f"{marker}{language}\n{text}\n{marker}"


def _tokens(bucket: dict) -> str:
    if bucket["requests"] == 0:
        return "无模型请求记录"
    parts = [f"模型请求 {bucket['requests']:,} 次"]
    if bucket["verifiedRequests"]:
        parts.append(f"输入 {bucket['promptTokens']:,} / 输出 {bucket['outputTokens']:,} token")
        if bucket.get("cacheReadTokens") is not None:
            parts.append(f"缓存读取 {bucket['cacheReadTokens']:,}")
        if bucket.get("cacheWriteTokens") is not None:
            parts.append(f"缓存写入 {bucket['cacheWriteTokens']:,}")
        if bucket.get("reasoningTokens") is not None:
            parts.append(f"推理 {bucket['reasoningTokens']:,}")
    unreported = bucket.get("unreportedRequests", 0)
    if unreported:
        parts.append(f"provider 未上报用量 {unreported:,} 次（不按 0 计）")
    other = bucket["unverifiedRequests"] - unreported
    if other > 0:
        reasons = "、".join(f"{key} {value}" for key, value in bucket["unverifiedReasons"].items() if key != "missing")
        parts.append(f"不可验证 {other:,} 次（{reasons}）")
    if not bucket["verifiedRequests"]:
        parts.append("无可验证的 provider 用量")
    return "；".join(parts)


_TURN_STATUS = {"completed": "已完成", "interrupted": "已中断", "blocked": "已阻断", "error": "出错",
                "running": "进行中（导出时尚未结束）"}
_APPROVAL_DECISIONS = {"approve": "用户批准", "deny": "用户拒绝", "expired": "审批已失效",
                       "cancelled": "审批已取消", "unavailable": "审批通道不可用"}
_MODEL_ATTEMPT_RESULTS = {"success": "成功", "retry": "失败后重试", "error": "错误",
                          "aborted": "已中止", "incomplete": "未完整结束"}
_MODEL_ATTEMPT_STOP_REASONS = frozenset({"stop", "length", "tool_use", "error", "aborted"})


def _turn_status_label(value: Any) -> str:
    """回合状态文案；坏记录中的非字符串值按「状态不明」降级，不让整份导出失败。"""
    return _TURN_STATUS.get(value, "状态不明") if isinstance(value, str) else "状态不明"


def _approval_label(value: Any) -> str:
    """审批结论文案；None 表示等待审批，未知字符串与非字符串一律「状态不明」。"""
    if value is None:
        return "等待审批"
    return _APPROVAL_DECISIONS.get(value, "状态不明") if isinstance(value, str) else "状态不明"


class _Exporter:
    def __init__(self, sessions: SessionStore, thread_id: str, *, branch: bool,
                 include_tool_results: bool, redactor: Redactor,
                 active_summary_job_id: str | None = None,
                 entries: list[dict] | None = None) -> None:
        self.thread_id, self.branch = thread_id, branch
        self.include = include_tool_results
        self.redactor = redactor
        with sessions._lock:
            thread = sessions.get_thread(thread_id)
            if entries is None:
                entries = sessions.read_entries(thread_id)
            selected = sessions._active_entries(entries) if branch else entries
            active_entries = sessions._active_entries(entries)
            leaf = sessions._leaf_state(thread_id, entries, active_entries)
        self.thread = thread
        self.leaf = leaf
        self.entries = entries
        self.turns = [sessions._public_turn(turn) for turn in sessions._turns(selected, thread_id)]
        self.active_turn_ids = {turn["turnId"] for turn in sessions._turns(active_entries, thread_id)}
        self.items = sessions._project_items(thread_id, selected)
        usage = summarize_usage(entries, self.active_turn_ids if branch else None,
                                active_job_id=active_summary_job_id)
        self.usage_turns = {bucket["turnId"]: bucket for bucket in usage["turns"]}
        self.usage_summary, self.usage_totals = usage["summaryTasks"], usage["totals"]
        self.usage_jobs = usage["summaryJobs"]
        self.usage_job_count = usage["summaryJobCount"]
        self.usage_jobs_truncated = usage["summaryJobsTruncated"]
        order = [turn["turnId"] for turn in self.turns]
        self.positions = {turn_id: index for index, turn_id in enumerate(order)}
        self.orphan_entries = 0
        self.summaries, self.summary_issues = self._summaries(selected)
        self.checkpoints = [entry for entry in selected if entry.get("type") == "context_checkpoint"
                            and isinstance(entry.get("payload"), dict)]
        self.model_attempts = [entry for entry in selected if entry.get("type") == "model_attempt"
                               and isinstance(entry.get("payload"), dict)]
        for item in self.items:
            if item.get("kind") == "toolCall":
                result = item.get("result")
                if isinstance(result, dict):
                    redactor.collect_personal(result.get("data"))
                    redactor.collect_personal(result.get("error"))
                redactor.collect_personal(item.get("toolArguments"))
        redactor.finalize()

    def _summaries(self, entries: list[dict]) -> tuple[list[dict], list[dict]]:
        """Exportable branch summaries plus one fixed reason for every record the model never saw.

        Validation is shared with context injection, so a record cannot show up
        here as an effective summary while the model actually skipped it.
        """
        out, issues = [], []
        for entry in entries:
            payload = entry.get("payload")
            if entry.get("type") != BRANCH_SUMMARY_ENTRY_TYPE or not isinstance(payload, dict):
                continue
            reason = branch_summary_issue(payload, self.positions)
            if reason is not None:
                issues.append({"entryId": self._identifier(entry.get("id"), 200) or "", "reason": reason})
                continue
            abandoned = payload.get("abandonedTurnIds")
            out.append({"entryId": self._identifier(entry.get("id"), 200), "targetTurnId": payload.get("targetTurnId"),
                        "summary": payload["summary"].strip(), "abandonedTurnCount": len(abandoned),
                        "summaryProvider": payload.get("summaryProvider"),
                        "summaryModel": payload.get("summaryModel"), "createdAt": self._identifier(entry.get("timestamp"), 64),
                        "summaryJobId": self._job_identifier(payload.get("summaryJobId"))})
        return out, issues

    # ---------- structured units ----------

    def _arguments(self, arguments: Any) -> dict:
        if not isinstance(arguments, dict):
            return {}
        out: dict[str, Any] = {}
        for key, value in list(arguments.items())[:40]:
            name = str(key)
            if self.include:
                out[name] = value
            elif key in _SAFE_ARGUMENTS and (isinstance(value, (int, float, bool)) or value is None
                                             or (isinstance(value, str) and len(value) <= 200)
                                             or (isinstance(value, list) and len(value) <= 20
                                                 and all(isinstance(v, str) and len(v) <= 40 for v in value))):
                out[name] = value
            else:
                out[name] = f"{OMITTED}（{_describe_value(value, self.redactor)}）"
        scrubbed = self._scrub_json(out, personal=not self.include)
        return {name[:64]: value for name, value in scrubbed.items()}

    def _scrub_json(self, value: Any, *, personal: bool, _depth: int = 0) -> Any:
        if _depth > MAX_SCRUB_DEPTH:
            return DEPTH_MARK
        if isinstance(value, _ScrubbedJsonText):
            return str(value)
        if isinstance(value, str):
            text = self.redactor.sensitive(value)
            return self.redactor.personal(text) if personal else text
        if isinstance(value, list):
            return [self._scrub_json(child, personal=personal, _depth=_depth + 1) for child in value]
        if isinstance(value, dict):
            return {
                (self.redactor.personal(self.redactor.sensitive(str(key))) if personal
                 else self.redactor.sensitive(str(key))):
                self._scrub_json(child, personal=personal, _depth=_depth + 1)
                for key, child in value.items()
            }
        return value

    def _tool(self, item: dict) -> dict:
        status = tool_execution_status(item)
        # state 来自持久记录的原值（非枚举时保留原文），导出前同样默认脱敏并打码个人信息。
        status["state"] = self._identifier(status["state"], 40)
        result = item.get("result") if isinstance(item.get("result"), dict) else None
        approval = item.get("approval") if isinstance(item.get("approval"), dict) else None
        unit: dict[str, Any] = {
            "kind": "toolCall", "origin": "platform",
            "itemId": self._identifier(item.get("id"), 200),
            "toolName": self._identifier(item.get("toolName"), 200),
            "status": self._status(item.get("status"), default="unknown"),
            "execution": status,
            "errorCode": self._identifier(item.get("errorCode"), 128),
            "recoveryAction": self.redactor.text(item.get("recoveryAction"), limit=600) or None,
            "arguments": self._arguments(item.get("toolArguments")),
        }
        # 只导出真正派发过的耗时；未执行 / 被拒绝的条目即使误带字段也不显示成一次执行。
        duration = item.get("durationMs")
        if (type(duration) is int and 0 <= duration <= 2**53 - 1
                and status["executed"] is not False):
            unit["durationMs"] = duration
        if approval is not None:
            # 正常写入的 decision 是枚举、decidedAt 是时间戳；外部改写的持久记录
            # 可能塞入路径或凭据，导出仍按展示口径降级并默认脱敏。
            decision = approval.get("decision")
            if decision is not None and not (isinstance(decision, str)
                                             and decision in _APPROVAL_DECISIONS):
                decision = "unknown"
            decided_at = self._identifier(approval.get("decidedAt"), 64)
            record = {"required": True, "decision": decision,
                      "decidedAt": decided_at,
                      "description": self.redactor.text(approval.get("description"), limit=300)}
            deadline = _deadline_text(approval.get("deadline"))
            if deadline is not None:
                record["deadline"] = deadline
            unit["approval"] = record
        source = item.get("source")
        if isinstance(source, dict):
            unit["source"] = {key: self._identifier(source.get(key), 120)
                              for key in ("ref", "queriedAt")}
        if result is None:
            unit["result"] = None
        elif self.include:
            body = {key: result.get(key) for key in ("ok", "data", "pagination", "error", "hints")}
            text = json.dumps(self._scrub_json(body, personal=False), ensure_ascii=False, indent=2,
                              default=str)
            unit["result"] = {"included": True, "text": _clip(text, MAX_RESULT_CHARS)}
            unit["result"]["text"] = _ScrubbedJsonText(unit["result"]["text"])
        else:
            error = result.get("error") if isinstance(result.get("error"), dict) else None
            error_code = (self.redactor.personal(self.redactor.sensitive(error.get("code")))
                          if error is not None and isinstance(error.get("code"), str) else None)
            unit["result"] = {
                "included": False, "ok": result.get("ok") if isinstance(result.get("ok"), bool) else None,
                "data": _structure(result.get("data"), self.redactor),
                "pagination": _pagination(result.get("pagination"), self.redactor),
                "error": ({"code": error_code,
                           "message": self.redactor.text(error.get("message"), limit=600) or None}
                          if error else None),
                "hintCount": len(result["hints"]) if isinstance(result.get("hints"), list) else 0,
            }
        return unit

    def _item(self, item: dict) -> dict | None:
        kind = item.get("kind")
        if kind == "userMessage":
            text = item.get("originalInput") if isinstance(item.get("originalInput"), str) else item.get("text")
            attachments = item.get("attachments") if isinstance(item.get("attachments"), list) else []
            return {"kind": "userInput", "origin": "user",
                    "itemId": self._identifier(item.get("id"), 200),
                    "queued": bool(item.get("queueId")), "text": self.redactor.text(text),
                    "attachments": [{"mediaType": self._identifier(a.get("mediaType"), 80) or "",
                                     "bytes": a.get("bytes") if type(a.get("bytes")) is int else None}
                                    for a in attachments[:32] if isinstance(a, dict)]}
        if kind == "agentMessage":
            if _harness_notice(item):
                return {"kind": "harnessNotice", "origin": "harness",
                        "itemId": self._identifier(item.get("id"), 200),
                        "status": self._status(item.get("status"), default="failed"),
                        "text": self.redactor.text(item.get("text"))}
            thinking = item.get("thinking")
            return {"kind": "modelOutput", "origin": "model",
                    "itemId": self._identifier(item.get("id"), 200),
                    "status": self._status(item.get("status"), default="completed"),
                    "text": self.redactor.text(item.get("text")),
                    "thinkingCharacters": len(thinking) if isinstance(thinking, str) else 0}
        if kind == "toolCall":
            return self._tool(item)
        return None

    def _model_attempt(self, entry: dict) -> dict:
        payload = entry["payload"]
        attempt = payload.get("attempt")
        result = payload.get("result")
        stop_reason = payload.get("stopReason")
        duration = payload.get("durationMs")
        fingerprint = payload.get("requestFingerprint")
        usage = None
        raw_usage = payload.get("usage")
        if isinstance(raw_usage, dict):
            bounded = {key: raw_usage[key]
                       for key in ("input", "output", "cache_read", "cache_write", "reasoning")
                       if type(raw_usage.get(key)) is int and 0 <= raw_usage[key] <= 2**53 - 1}
            usage = bounded or None
        return {
            "kind": "modelAttempt", "origin": "harness",
            "entryId": self._identifier(entry.get("id"), 200),
            "attempt": attempt if type(attempt) is int and 1 <= attempt <= 1000 else None,
            "result": result if isinstance(result, str) and result in _MODEL_ATTEMPT_RESULTS else "unknown",
            "provider": self._identifier(payload.get("provider"), 64),
            "model": self.redactor.text(payload.get("model"), limit=200) or None,
            "stopReason": stop_reason if isinstance(stop_reason, str)
            and stop_reason in _MODEL_ATTEMPT_STOP_REASONS else None,
            "outputObserved": payload.get("outputObserved") is True,
            "durationMs": duration if type(duration) is int and 0 <= duration <= 2**53 - 1 else None,
            "requestFingerprint": (self._identifier(fingerprint, 64)
                                   if isinstance(fingerprint, str)
                                   and re.fullmatch(r"[a-f0-9]{64}", fingerprint) else None),
            "assistantItemId": self._identifier(payload.get("assistantItemId"), 200),
            "eventId": self._identifier(payload.get("eventId"), 128),
            "errorMessage": self.redactor.text(payload.get("errorMessage"), limit=300) or None,
            "usage": usage,
        }

    def units(self) -> list[tuple[str, dict]]:
        """Ordered (turnId, unit) list; turn headers precede their items, summaries follow their anchor."""
        by_turn: dict[str, list[dict]] = {}
        self.orphan_entries = 0
        for item in self.items:
            # Context edits only change model context; the export keeps the original record.
            unit = self._item(item)
            turn_id = item.get("turnId")
            if unit is None:
                continue
            if not isinstance(turn_id, str) or turn_id not in self.positions:
                self.orphan_entries += 1
                continue
            by_turn.setdefault(turn_id, []).append(unit)
        attempts_by_turn: dict[str, list[dict]] = {}
        for entry in self.model_attempts:
            turn_id = entry["payload"].get("turnId")
            if not isinstance(turn_id, str) or turn_id not in self.positions:
                self.orphan_entries += 1
                continue
            attempts_by_turn.setdefault(turn_id, []).append(self._model_attempt(entry))
        after: dict[str | None, list[dict]] = {}
        for summary in self.summaries:
            after.setdefault(summary["targetTurnId"], []).append({
                "kind": "branchSummary", "origin": "model", "entryId": summary["entryId"],
                "label": "模型生成的被放弃分支摘要（需核对，不扩大操作授权）",
                "abandonedTurnCount": summary["abandonedTurnCount"],
                "summaryModel": self.redactor.text(summary["summaryModel"], limit=120) or None,
                "summaryJobId": self._job_identifier(summary["summaryJobId"]),
                "createdAt": summary["createdAt"], "text": self.redactor.text(summary["summary"])})
        for entry in self.checkpoints:
            payload = entry["payload"]
            anchor = payload.get("throughTurnId")
            if not isinstance(anchor, str) or anchor not in self.positions:
                continue
            source = payload.get("origin")
            origin = source if isinstance(source, str) and source in {"model", "user"} else "unknown"
            after.setdefault(anchor, []).append({
                "kind": "compactionSummary", "origin": origin, "entryId": self._identifier(entry.get("id"), 200),
                "label": {"model": "模型生成的上下文压缩摘要（原始记录仍保留）",
                          "user": "用户提供的上下文压缩摘要（原始记录仍保留）"}.get(
                              origin, "来源未知的上下文压缩摘要（原始记录仍保留）"),
                "createdAt": self._identifier(entry.get("timestamp"), 64), "text": self.redactor.text(payload.get("summary")),
                "summaryJobId": self._job_identifier(payload.get("summaryJobId")),
                "reason": payload.get("reason") if isinstance(payload.get("reason"), str)
                and payload["reason"] in _JOB_REASON else None})
        units: list[tuple[str, dict]] = [("", unit) for unit in after.get(None, [])]
        for index, turn in enumerate(self.turns):
            turn_id = turn["turnId"]
            duration = _timestamp_duration(turn.get("startedAt"), turn.get("completedAt"))
            header = {"kind": "turn", "index": index + 1,
                      "turnId": self.redactor.personal(self.redactor.sensitive(turn_id)),
                      "status": self._status(turn.get("status"), default="unknown"),
                      "startedAt": self._identifier(turn.get("startedAt"), 64),
                      "completedAt": self._identifier(turn.get("completedAt"), 64),
                      **({"durationMs": duration} if duration is not None else {}),
                      "provider": self._identifier(turn.get("provider"), 120),
                      "model": self.redactor.text(turn.get("model"), limit=120) or None,
                      "onCurrentBranch": turn_id in self.active_turn_ids,
                      "failureCode": self._identifier(next((turn[key] for key in ("failureCode", "recoveryReason", "taskRecoveryReason")
                                           if isinstance(turn.get(key), str) and len(turn[key]) <= 120), None), 120),
                      "compactionPolicy": self._compaction_policy(turn.get("compactionPolicy")),
                      "skillIds": self._skill_ids(turn.get("skillIds")),
                      "usage": self._scrub_usage(self.usage_turns.get(turn_id)),
                      "usageLabel": _usage_line(self.usage_turns.get(turn_id))}
            units.append((turn_id, header))
            units.extend((turn_id, unit) for unit in by_turn.get(turn_id, []))
            units.extend((turn_id, unit) for unit in attempts_by_turn.get(turn_id, []))
            units.extend((turn_id, unit) for unit in after.get(turn_id, []))
        # 结构性不变量：每个导出单元的所有字符串在渲染前都至少经过一次默认脱敏。
        # 逐字段脱敏继续保留（用于计数、PII 与占位符）；新增字段即使漏接
        # Redactor.sensitive() 也不会把明文带进导出。
        return [(turn_id, self._scrub_json(unit, personal=False)) for turn_id, unit in units]

    def meta(self, server_version: str) -> dict:
        return self._scrub_json({
            "schema": EXPORT_SCHEMA, "exportedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "serverVersion": server_version, "protocolVersion": PROTOCOL_VERSION,
            "threadId": self.redactor.personal(self.redactor.sensitive(self.thread_id)),
            "title": " ".join(self.redactor.text(self.thread.get("title"), limit=200).split()),
            "createdAt": self._identifier(self.thread.get("createdAt"), 64), "view": "branch" if self.branch else "log",
            "branched": self.leaf["branched"], "turnCount": len(self.turns),
            "orphanEntries": self.orphan_entries,
            **({"branchSummaryIssues": self.summary_issues[:20],
                "branchSummaryIssueCount": len(self.summary_issues)} if self.summary_issues else {}),
            "toolResults": "included" if self.include else "omitted",
            "usage": {"source": USAGE_SOURCE, "costAvailable": False,
                      "totals": self._scrub_usage(self.usage_totals),
                      "summaryTasks": self._scrub_usage(self.usage_summary),
                      "summaryJobCount": self.usage_job_count,
                      "summaryJobsTruncated": self.usage_jobs_truncated,
                      "summaryJobs": [self._scrub_usage(job) for job in self.usage_jobs]},
        }, personal=False)

    def _job_identifier(self, value: Any) -> str | None:
        """摘要任务标识：沿用长度校验后与正文同样默认脱敏并打码个人信息。"""
        identifier = _identifier(value)
        if identifier is None:
            return None
        return self.redactor.personal(self.redactor.sensitive(identifier))

    def _identifier(self, value: Any, limit: int) -> str | None:
        """条目 / 工具 / 来源标识：沿用长度校验后与正文同样默认脱敏并打码个人信息。"""
        identifier = _short_text(value, limit)
        if identifier is None:
            return None
        return self.redactor.personal(self.redactor.sensitive(identifier))

    def _status(self, value: Any, *, default: str) -> str:
        """状态字段：正常枚举不变，外部改写塞入的异常值同样脱敏并打码个人信息。"""
        return self.redactor.personal(self.redactor.sensitive(_status_text(value, default=default)))

    def _skill_ids(self, value: Any) -> list[str]:
        """技能 id：沿用持久记录的长度与去重规则，再与正文同样默认脱敏并打码个人信息。"""
        return [self.redactor.personal(self.redactor.sensitive(skill))
                for skill in bounded_skill_ids(value)]

    def _scrub_usage(self, bucket: dict | None) -> dict | None:
        """Copy a usage bucket with its provenance strings scrubbed like other exported text.

        ``provider``/``model`` values come from persisted entries and are recorded even
        when the request is not counted, so they must not bypass default redaction.
        Numeric totals are unchanged.
        """
        if bucket is None:
            return None
        out = dict(bucket)
        for key, limit in (("providers", 80), ("models", 120)):
            values = out.get(key)
            if isinstance(values, list):
                out[key] = [self.redactor.text(value, limit=limit)
                            for value in values if isinstance(value, str)]
        # 任务与回合标识同样来自持久记录，可能被改写成本机路径或敏感值；
        # 导出在头部声明本机绝对路径一律不导出，标识不能绕过同一脱敏与统计，
        # 个人信息值也须与 entryId 等其他标识字段一样打码。
        for key in ("jobId", "turnId", "throughTurnId"):
            value = out.get(key)
            if isinstance(value, str):
                out[key] = self.redactor.personal(self.redactor.sensitive(value))[:128]
        return out

    def _compaction_policy(self, value: Any) -> dict | None:
        policy = verified_policy(value, _AUTO_COMPACTION_FIELDS)
        if policy is not None and "model" in policy:
            policy["model"] = self.redactor.text(policy["model"], limit=120) or None
        return policy

    def queue(self) -> dict:
        """Queue state that never became a turn; thread-global, so independent of the branch view."""
        latest: dict[str, tuple[str, dict]] = {}
        for entry in self.entries:
            payload = entry.get("payload")
            if entry.get("type") != "queue" or not isinstance(payload, dict):
                continue
            queue_id = payload.get("id")
            if not isinstance(queue_id, str) or not queue_id or len(queue_id) > 120:
                continue
            if not isinstance(payload.get("status"), str) or payload["status"] not in {
                    "queued", "delivering", "paused", "cancelled", "delivered"}:
                continue
            latest[queue_id] = (str(entry.get("timestamp") or ""), payload)
        ordered = sorted(latest.items(), key=lambda pair: (pair[1][0], pair[0]))
        # delivered 表示输入已持久化并进入回合；它不再是「未形成回合的队列项」，但必须
        # 参与合并，才能覆盖同一 queueId 更早的 queued / delivering 记录。
        pending = [(queue_id, record) for queue_id, record in ordered if record[1]["status"] != "delivered"]
        # 暂停项需要人工核对；即使之后又积累了更多历史项，也优先保留最近 20 个暂停项。
        keep_ids = {queue_id for queue_id, _ in pending[-MAX_QUEUE_ITEMS:]}
        paused_ids = [queue_id for queue_id, (_, payload) in pending if payload["status"] == "paused"]
        keep_ids.update(paused_ids[-MAX_QUEUE_ITEMS:])
        if len(keep_ids) > MAX_QUEUE_ITEMS:
            for queue_id, (_, payload) in pending:
                if len(keep_ids) <= MAX_QUEUE_ITEMS:
                    break
                if queue_id in keep_ids and payload["status"] != "paused":
                    keep_ids.discard(queue_id)
        items = []
        for queue_id, (_, payload) in pending:
            if queue_id not in keep_ids:
                continue
            kind = payload.get("kind")
            skill_ids = self._skill_ids(payload.get("skillIds"))
            failure = payload.get("failureCode")
            failure_code = (self.redactor.personal(self.redactor.sensitive(failure))
                            if isinstance(failure, str) and len(failure) <= 120 else None)
            items.append({
                "queueId": self._identifier(queue_id, 120),
                "kind": kind if isinstance(kind, str) and kind in {"steering", "followUp"} else "unknown",
                "status": payload["status"],
                "input": self.redactor.text(payload.get("input"), limit=MAX_QUEUE_INPUT_CHARS) or "",
                "skillCount": len(skill_ids),
                "skillIds": skill_ids,
                "failureCode": failure_code,
                # 暂停来源只导出内核拥有的有限枚举，避免损坏记录把任意文本带进导出。
                "pausedReason": payload["pausedReason"]
                if payload["status"] == "paused"
                and isinstance(payload.get("pausedReason"), str)
                and payload["pausedReason"] in _QUEUE_PAUSE_REASONS else None,
                "inputPersisted": payload.get("inputPersisted")
                if type(payload.get("inputPersisted")) is bool else None,
                "deduplicated": payload.get("deduplicated") is True,
                "autoCompaction": verified_policy(payload.get("autoCompaction"),
                                                  _QUEUE_OVERRIDE_FIELDS),
            })
        return self._scrub_json(
            {"items": items, "totalItems": len(pending), "maxItems": MAX_QUEUE_ITEMS}, personal=False)


# ---------- rendering ----------

def _usage_line(bucket: dict | None) -> str:
    return "无模型请求记录" if bucket is None else _tokens(bucket)


def _model_attempt_usage_facts(usage: dict | None) -> list[str]:
    if not isinstance(usage, dict):
        return []
    facts = []
    for key, label in (("input", "输入"), ("output", "输出"), ("cache_read", "缓存读取"),
                       ("cache_write", "缓存写入"), ("reasoning", "推理")):
        value = usage.get(key)
        if type(value) is int and 0 <= value <= 2**53 - 1:
            facts.append(f"{label} {value:,} token")
    return facts


MAX_EXPORT_SUMMARY_JOBS = 20
_JOB_REASON = {"threshold": "触达阈值", "budget": "预算不足", "overflow": "上下文溢出"}


def _identifier(value: Any) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 128 else None


def _summary_job_facts(job: dict) -> list[str]:
    """One bounded, single-line description of a persisted summary-task usage bucket."""
    kind, reason, origin = job.get("kind"), job.get("reason"), job.get("origin")
    # `origin` is the summary author (model/user), not the trigger: manual
    # compaction is also generated by the model and has no recorded reason.
    facts = ["分支摘要" if kind == "branchSummary" else
             "自动压缩" if reason in _JOB_REASON else
             "手动压缩" if kind == "compaction" else
             "用户摘要" if origin == "user" else
             "模型摘要" if origin == "model" else "摘要任务"]
    if job.get("active") is True:
        facts.append("当前生效")
    job_id = job.get("jobId")
    if isinstance(job_id, str) and job_id:
        facts.append("任务 " + job_id[:64])
    turn_id = job.get("turnId")
    if isinstance(turn_id, str) and turn_id:
        facts.append("回合 " + turn_id[:64])
    through = job.get("throughTurnId")
    if isinstance(through, str) and through:
        facts.append("摘要至 " + through[:64])
    if job.get("reason") in _JOB_REASON:
        facts.append(_JOB_REASON[job["reason"]])
    models = [model[:80] for model in job.get("models", []) if isinstance(model, str)]
    if models:
        facts.append("模型 " + "、".join(models[:4]))
    facts.append(_usage_line(job))
    return facts


def _result_facts(result: dict) -> list[str]:
    facts = [f"ok={str(result['ok']).lower() if result['ok'] is not None else '未知'}",
             "data：" + result["data"]["type"]]
    if result["data"].get("itemFields"):
        facts.append("条目字段：" + "、".join(result["data"]["itemFields"]))
    if result["data"].get("fields"):
        facts.append("字段：" + "、".join(f"{k}（{v}）" for k, v in result["data"]["fields"].items()))
    if result["pagination"] is not None:
        facts.append("分页：" + json.dumps(result["pagination"], ensure_ascii=False))
    if result["error"]:
        facts.append(f"错误：{result['error']['code'] or '—'} {result['error']['message'] or ''}".rstrip())
    if result["hintCount"]:
        facts.append(f"hints {result['hintCount']} 条未导出")
    return facts


def _render_unit(unit: dict, view_log: bool) -> str:
    kind = unit["kind"]
    if kind == "turn":
        lines = [f"## 回合 {unit['index']:,} · {_inline_code(unit['turnId'])} · "
                 f"{_turn_status_label(unit['status'])}", ""]
        meta = [f"开始：{_inline_text(unit['startedAt'] or '—')}",
                f"结束：{_inline_text(unit['completedAt'] or '—')}"]
        if "durationMs" in unit:
            meta.append(f"用时：{_duration_text(unit['durationMs'])}（{unit['durationMs']} 毫秒）")
        if unit["model"]:
            meta.append(f"模型：{_inline_text(unit['provider'] or '—')} / {_inline_text(unit['model'])}")
        if view_log:
            meta.append("在当前分支：" + ("是" if unit["onCurrentBranch"] else "否（已切离的分支）"))
        if unit["failureCode"]:
            meta.append(f"失败 / 恢复原因：{_inline_code(unit['failureCode'])}")
        if unit["compactionPolicy"]:
            meta.extend(_inline_text(fact) for fact in _compaction_facts(unit["compactionPolicy"]))
        if unit["skillIds"]:
            meta.append("本回合技能：" + "、".join(_inline_code(item) for item in unit["skillIds"]))
        lines.append("- " + "； ".join(meta))
        lines.append(f"- 用量（provider 上报，不估算、不计价）：{unit['usageLabel']}")
        return "\n".join(lines)
    if kind == "userInput":
        title = "### 用户输入" + ("（来自消息队列）" if unit["queued"] else "")
        parts = [title, "", _fence(unit["text"] or "（空）")]
        if unit["attachments"]:
            parts.append("\n附件 " + str(len(unit["attachments"])) + " 个（文件名与内容未导出）："
                         + "、".join(f"{_inline_text(a['mediaType'] or '未知类型')} "
                                    f"{a['bytes'] if a['bytes'] is not None else '?'} 字节"
                                    for a in unit["attachments"]))
        return "\n".join(parts)
    if kind == "modelOutput":
        status = "" if unit["status"] == "completed" else f"（状态：{_inline_text(unit['status'])}，可能不完整）"
        parts = [f"### 模型输出（模型判断，未经平台核实）{status}", "", _fence(unit["text"] or "（无文本）")]
        if unit["thinkingCharacters"]:
            parts.append(f"\n模型推理内容 {unit['thinkingCharacters']:,} 字符，未导出。")
        return "\n".join(parts)
    if kind == "harnessNotice":
        return "\n".join(["### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）", "",
                          _fence(unit["text"] or "（无文本）")])
    if kind == "toolCall":
        execution = unit["execution"]
        lines = [f"### 工具调用 {_inline_code(unit['toolName'])} — {execution['label']}", ""]
        executed = {True: "是", False: "否", None: "未知，需核对平台状态"}[execution["executed"]]
        lines.append(f"- 执行状态：{_inline_code(execution['state'])}"
                     f"（记录状态 {_inline_code(unit['status'])}）；已执行：{executed}"
                     + ("；外部写操作" if execution["externalWrite"] else "；只读"))
        if "durationMs" in unit:
            lines.append(f"- 耗时：{_duration_text(unit['durationMs'])}（{unit['durationMs']} 毫秒）")
        approval = unit.get("approval")
        if approval:
            decision = _approval_label(approval.get("decision"))
            line = f"- 审批：{decision}"
            if approval["decidedAt"]:
                line += f"（{_inline_text(approval['decidedAt'])}）"
            elif approval.get("deadline"):
                line += f"（审批期限：{approval['deadline']}）"
            lines.append(line)
        if unit["errorCode"]:
            lines.append(f"- 错误码：{_inline_code(unit['errorCode'])}")
        if unit["recoveryAction"]:
            lines.append(f"- 恢复建议：{_inline_text(unit['recoveryAction'])}")
        if unit.get("source"):
            lines.append("- 来源：" + "；".join(f"{key}={_inline_text(value)}"
                                              for key, value in unit["source"].items()))
        if unit["arguments"]:
            lines.append("- 参数：" + "，".join(
                f"{_inline_text(key)}={_inline_text(json.dumps(value, ensure_ascii=False))}"
                for key, value in unit["arguments"].items()))
        result = unit["result"]
        if result is None:
            lines.append("- 结果：无（未执行或尚未返回）")
        elif result["included"]:
            lines.append("- 结果明文（平台事实；含候选人个人信息，请勿外传）：")
            lines.append("")
            lines.append(_fence(result["text"], "json"))
        else:
            facts = _result_facts(result)
            lines.append("- 结果（仅结构与状态，明文已省略）：" + _inline_text("；".join(facts)))
        return "\n".join(lines)
    if kind == "modelAttempt":
        label = _MODEL_ATTEMPT_RESULTS.get(unit["result"], "状态不明")
        number = unit["attempt"] if unit["attempt"] is not None else "?"
        lines = [f"### 模型尝试 {number} · {label}（Harness 审计投影，非模型输出）", ""]
        facts = []
        if unit.get("provider") or unit.get("model"):
            facts.append(f"模型：{_inline_text(unit.get('provider') or '—')} / "
                         f"{_inline_text(unit.get('model') or '—')}")
        facts.append("已观测输出：" + ("是" if unit["outputObserved"] else "否"))
        if unit.get("stopReason"):
            facts.append(f"停止原因：{_inline_code(unit['stopReason'])}")
        if unit.get("durationMs") is not None:
            facts.append(f"耗时：{_duration_text(unit['durationMs'])}（{unit['durationMs']} 毫秒）")
        if unit.get("assistantItemId"):
            facts.append(f"助手条目：{_inline_code(unit['assistantItemId'])}")
        if unit.get("eventId"):
            facts.append(f"全局事件：{_inline_code(unit['eventId'])}")
        if unit.get("requestFingerprint"):
            facts.append(f"请求指纹：{_inline_code(unit['requestFingerprint'])}")
        if unit.get("errorMessage"):
            facts.append(f"错误：{_inline_text(unit['errorMessage'])}")
        usage = _model_attempt_usage_facts(unit.get("usage"))
        if usage:
            facts.append("用量：" + _inline_text("；".join(usage)))
        lines.append("- " + "； ".join(facts))
        return "\n".join(lines)
    if kind in {"branchSummary", "compactionSummary"}:
        extra = ""
        if kind == "branchSummary" and unit.get("abandonedTurnCount"):
            extra = f"；被放弃回合 {unit['abandonedTurnCount']} 个"
        if unit.get("summaryModel"):
            extra += f"；摘要模型 {_inline_text(unit['summaryModel'])}"
        if unit.get("summaryJobId"):
            extra += f"；摘要任务 {_inline_text(unit['summaryJobId'])}"
        if unit.get("reason") in _JOB_REASON:
            extra += f"；{_JOB_REASON[unit['reason']]}"
        return "\n".join([f"### {unit['label']}", "",
                          f"- 生成时间：{_inline_text(unit.get('createdAt') or '—')}{extra}",
                          "- 其中平台事实以原始工具结果为准，结论与推断属于模型判断。", "",
                          _fence(unit["text"] or "（空）")])
    return ""


_QUEUE_STATUS = {"queued": "排队中", "delivering": "正在投递", "paused": "已暂停", "cancelled": "已撤回"}
_QUEUE_KIND = {"steering": "转向当前回合", "followUp": "后续回合", "unknown": "类型不明"}
# 与 runtime.PAUSE_REASON_* 保持一致；未知来源不进入导出。
_QUEUE_PAUSE_REASONS = frozenset({"COMPACTION_FAILED", "THREAD_ARCHIVED", "TURN_NOT_COMPLETED", "STEERING_COMMIT_FAILED"})
_QUEUE_PAUSE_REASON_LABELS = {"COMPACTION_FAILED": "摘要未完成", "THREAD_ARCHIVED": "会话已归档",
                              "TURN_NOT_COMPLETED": "回合未完成", "STEERING_COMMIT_FAILED": "转向提交失败"}
_AUTO_COMPACTION_FIELDS = ("enabled", "triggerPercent", "keepRecentTokens",
                           "provider", "model", "effort")
_QUEUE_OVERRIDE_FIELDS = _AUTO_COMPACTION_FIELDS[:3]



def _compaction_facts(policy: dict) -> list[str]:
    details = []
    if "enabled" in policy:
        details.append("开启" if policy["enabled"] else "关闭")
    if "triggerPercent" in policy:
        details.append(f"阈值 {policy['triggerPercent']}%")
    if "keepRecentTokens" in policy:
        details.append(f"保留最近 {policy['keepRecentTokens']:,} token")
    facts = ["自动压缩：" + " · ".join(details)] if details else []
    if any(key in policy for key in ("provider", "model", "effort")):
        line = f"摘要线路：{policy.get('provider') or '—'} / {policy.get('model') or '—'}"
        if policy.get("effort"):
            line += f" · {policy['effort']}"
        facts.append(line)
    return facts


def _queue_facts(item: dict, *, code: bool = False) -> list[str]:
    """队列项事实。``code`` 为真时供 Markdown 使用：标识符为行内代码，其余文本逐项中和，可直接拼接。"""
    facts = []
    if item["inputPersisted"] is not None:
        facts.append("输入是否已写入会话：" + ("是" if item["inputPersisted"] else "否"))
    if item["status"] == "paused" and item["failureCode"]:
        facts.append("失败码：" + (_inline_code(item["failureCode"]) if code else str(item["failureCode"])))
    pause_label = _QUEUE_PAUSE_REASON_LABELS.get(item["pausedReason"] or "")
    if item["status"] == "paused" and pause_label:
        facts.append(f"暂停原因：{pause_label}")
    if item["deduplicated"]:
        facts.append("与既有请求关联")
    if item["skillIds"]:
        values = [_inline_code(value) if code else value for value in item["skillIds"]]
        facts.append("技能：" + "、".join(values))
    elif item["skillCount"]:
        facts.append(f"技能：{item['skillCount']} 项")
    if item["autoCompaction"]:
        facts.extend(_inline_text(fact) if code else fact
                     for fact in _compaction_facts(item["autoCompaction"]))
    return facts


def _queue_heading(item: dict) -> str:
    return (f"队列项 {_inline_code(item['queueId'])} · "
            f"{_QUEUE_KIND.get(item['kind'], '类型不明')} · {_QUEUE_STATUS.get(item['status'], '状态不明')}")


def _bounded_queue(queue: dict, limit: int) -> dict:
    """在字节预算内保留至多 ``limit`` 个队列项；暂停项优先，输出仍按原顺序。

    未发生投影或预算截断时返回原有三键结构，只有确实截断才附加导出计数。
    """
    items = queue["items"]
    if limit <= 0:
        selected = []
    elif limit >= len(items):
        selected = items
    else:
        paused = [index for index, item in enumerate(items) if item["status"] == "paused"]
        kept = set(paused[-limit:])
        remaining = limit - len(kept)
        if remaining:
            others = [index for index, item in enumerate(items) if item["status"] != "paused"]
            kept.update(others[-remaining:])
        selected = [item for index, item in enumerate(items) if index in kept]
    bounded = {**queue, "items": selected}
    if len(selected) < queue["totalItems"]:
        bounded.update({"exportedItems": len(selected), "truncated": True,
                        "budgetTruncated": len(selected) < len(items)})
    return bounded


def _render_queue_markdown(queue: dict) -> str:
    items = queue["items"]
    if not items:
        return ""
    parts = ["## 消息队列（未形成回合）", "",
             "> 当前会话的队列状态，与导出视图无关；以下消息没有对应的已记录回合。", ""]
    if queue["totalItems"] > len(items):
        limit = "受导出上限限制仅列出" if queue.get("budgetTruncated") else "最多列出"
        parts += [f"- 共 {queue['totalItems']:,} 个未形成回合的队列项，{limit} {len(items):,} 个（暂停项优先）。", ""]
    for item in items:
        parts += [f"### {_queue_heading(item)}", ""]
        facts = _queue_facts(item, code=True)
        if facts:
            # 各项已在 _queue_facts 中中和；整行再中和会把行内代码的反引号替换掉。
            parts += ["- " + "； ".join(facts), ""]
        parts += [_fence(item["input"] or "（空）"), ""]
    return "\n".join(parts).rstrip()


def _render_markdown(meta: dict, units: list[tuple[str, dict]], counts: dict, total_units: int,
                     max_bytes: int, queue: dict) -> str:
    view_log = meta["view"] == "log"
    usage = meta["usage"]
    header = [
        "# BOSS Harness 会话导出", "",
        "> 用于复盘与问题报告。默认已脱敏：凭据、令牌、环境变量、本机绝对路径与附件内容不导出。"
        + ("**本文件包含工具参数与结果明文（未再做个人信息打码，可能含候选人姓名、联系方式、简历等），请勿外传或上传到公开问题报告。**"
           if meta["toolResults"] == "included"
           else "工具结果只保留结构与执行状态；个人信息按工具数据中识别到的字段值打码，"
                "未出现在工具数据中的姓名或联系方式可能无法识别，对外发送前请自行核对。"),
        "",
        f"- 会话：{_inline_code(meta['threadId'])}（标题：{_inline_text(meta['title']) or '—'}）",
        f"- 视图：{'完整日志（含已切离分支）' if view_log else '当前分支'}；回合 {meta['turnCount']:,} 个",
        f"- 导出时间：{meta['exportedAt']}；内核 {meta['serverVersion']}；协议 {meta['protocolVersion']}",
        f"- 工具结果明文：{'已包含' if meta['toolResults'] == 'included' else '未包含'}",
        f"- 会话用量（{usage['source']}，费用未计价）：{_tokens(usage['totals'])}",
    ]
    if usage["summaryTasks"]["requests"]:
        header.append(f"- 摘要任务用量：{_tokens(usage['summaryTasks'])}")
    jobs = usage.get("summaryJobs") or []
    if jobs:
        shown = jobs[-MAX_EXPORT_SUMMARY_JOBS:]
        header.append(f"- 摘要任务明细：最近 {len(shown):,} / {usage.get('summaryJobCount', len(jobs)):,} 个任务")
        header += [f"  - {_inline_text('；'.join(_summary_job_facts(job)))}" for job in shown]
    if queue["totalItems"]:
        header.append(f"- 消息队列：{queue['totalItems']:,} 个未形成回合的队列项")
    header += ["", "内容来源：「用户输入」为操作者原文；「模型输出」与模型生成的摘要属于模型判断，需核对；"
               "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；"
               "提示不会进入后续模型上下文，审计投影也不进入模型历史或用量计数；"
               "「工具调用」的执行状态与结果来自招聘平台工具，是平台事实的来源。", ""]
    body = [_render_unit(unit, view_log) for _, unit in units]
    queue_block = _render_queue_markdown(queue)
    if queue_block:
        body.append(queue_block)
    footer = ["", "---", "",
              f"脱敏统计：凭据 / 令牌 {counts['secrets']:,} 处，环境变量 {counts['environment']:,} 处，"
              f"本机路径 {counts['paths']:,} 处，候选人信息 {counts['personalInfo']:,} 处。"]
    if len(units) < total_units:
        footer.append(f"\n**已截断**：超出导出上限 {max_bytes:,} 字节，仅包含前 {len(units):,} / {total_units:,} 个条目；"
                      "其余回合与条目未导出。")
    if queue.get("budgetTruncated"):
        footer.append(f"\n**已截断**：消息队列超出导出上限 {max_bytes:,} 字节，仅列出 "
                      f"{len(queue['items']):,} / {queue['totalItems']:,} 个未形成回合的队列项（暂停项优先）；"
                      "未列出的项仍保留在会话队列中。")
    if meta.get("orphanEntries"):
        footer.append(f"\n另有 {meta['orphanEntries']:,} 个条目无法归属到任何回合（记录不完整），未导出。")
    if meta.get("branchSummaryIssueCount"):
        listed = "； ".join(
            (_inline_code(issue["entryId"]) if issue["entryId"] else "缺少条目 id")
            + f"（{_inline_text(issue['reason'])}）"
            for issue in meta.get("branchSummaryIssues") or [])
        footer.append(f"\n另有 {meta['branchSummaryIssueCount']} 条被放弃分支摘要记录未通过校验，未导出为摘要"
                      f"{'：' + listed if listed else ''}；这些摘要不会进入模型上下文，原始记录仍保留在会话日志中。")
    return "\n".join(header) + "\n" + "\n\n".join(body) + "\n" + "\n".join(footer) + "\n"


_EXPORT_MAX_DEPTH = 256


def _export_json_too_deep(value: Any) -> bool:
    """显式深度上限，不依赖 json.dumps 的递归异常（Python 3.14 起行为不同）。"""
    pending: list[tuple[Any, int]] = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > _EXPORT_MAX_DEPTH:
            return True
        if isinstance(current, dict):
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, (list, tuple)):
            pending.extend((child, depth + 1) for child in current)
    return False


def _render_json(meta: dict, units: list[tuple[str, dict]], counts: dict, total_units: int,
                 max_bytes: int, queue: dict) -> str:
    turns: list[dict] = []
    preamble: list[dict] = []
    for _, unit in units:
        if unit["kind"] == "turn":
            turns.append({**unit, "entries": []})
        elif turns:
            turns[-1]["entries"].append(unit)
        else:
            preamble.append(unit)
    document = {**meta, "redaction": {"marks": {"secret": SECRET_MARK, "environment": ENV_MARK,
                                                 "path": PATH_MARK, "personalInfo": PII_MARK},
                                       "counts": dict(counts)},
                "origins": {"user": "用户输入", "model": "模型判断", "platform": "平台事实（工具结果）",
                            "harness": "Harness 审计投影、失败或阻断提示（非模型输出）"},
                "beforeFirstTurn": preamble, "turns": turns, "queue": queue,
                "truncated": len(units) < total_units or queue.get("budgetTruncated", False),
                "exportedEntries": len(units), "totalEntries": total_units, "maxBytes": max_bytes}
    if _export_json_too_deep(document):
        raise ValueError("导出内容嵌套过深，无法编码为 JSON，已停止导出")
    try:
        return json.dumps(document, ensure_ascii=False, indent=2, default=str, allow_nan=False) + "\n"
    except RecursionError:
        # 标量收敛后仍可能有合法深度的嵌套保留在导出文档里；编码失败时
        # 返回可读错误，而不是让 -32603 逃逸成不可解释的内部错误。
        raise ValueError("导出内容嵌套过深，无法编码为 JSON，已停止导出") from None
    except ValueError:
        # 非有限数值会让严格 JSON 解析器拒绝整份文档；宁可返回可读错误，
        # 也不静默产出无法被 jq / JSON.parse 读取的「成功」导出。
        raise ValueError("导出内容包含无法编码的非有限数值，已停止导出") from None


_HTML_STYLE = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 62rem; padding: 2rem 1rem 4rem; background: Canvas; color: CanvasText;
  font: 15px/1.65 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif; }
h1 { font-size: 1.5rem; margin: 0 0 .5rem; }
h2 { font-size: 1.15rem; margin: 0; }
h3 { font-size: 1rem; margin: 0 0 .5rem; }
h4 { font-size: .95rem; margin: 1rem 0 .25rem; }
p { margin: .35rem 0; }
ul { margin: .25rem 0 .5rem; padding-left: 1.25rem; }
li { margin: .15rem 0; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .92em; }
pre { margin: .5rem 0; padding: .75rem; overflow-x: auto; white-space: pre-wrap; word-break: break-word;
  background: color-mix(in srgb, CanvasText 6%, Canvas); border-radius: 8px; }
.notice { padding: .75rem; border-left: 4px solid #c2410c; background: color-mix(in srgb, #c2410c 8%, Canvas); }
.meta { padding-left: 1.25rem; }
section { margin: 1.5rem 0 0; padding: 1rem; border: 1px solid color-mix(in srgb, CanvasText 18%, Canvas);
  border-radius: 10px; }
section.turn > h2 { display: flex; gap: .5rem; align-items: baseline; flex-wrap: wrap; }
.turn-meta { color: color-mix(in srgb, CanvasText 75%, Canvas); }
.badge { font-size: .8em; padding: .1rem .45rem; border-radius: 999px;
  border: 1px solid color-mix(in srgb, CanvasText 30%, Canvas); }
.entry { margin-top: 1rem; padding-top: .75rem; border-top: 1px dashed color-mix(in srgb, CanvasText 20%, Canvas); }
.entry.user h3 { color: #1d4ed8; }
.entry.model h3 { color: #7c3aed; }
.entry.harness h3 { color: #b91c1c; }
.entry.model-attempt h3 { color: #475569; }
.entry.tool h3 { color: #047857; }
.entry.tool.write h3 { color: #b45309; }
.entry.summary h3 { color: #0369a1; }
.entry.queue h3 { color: #b45309; }
.plaintext { border-left: 3px solid #b45309; }
footer { margin-top: 2rem; padding-top: 1rem; border-top: 1px solid color-mix(in srgb, CanvasText 25%, Canvas);
  color: color-mix(in srgb, CanvasText 80%, Canvas); }
@media print { body { max-width: none; padding: 0; } section { break-inside: avoid; } }
"""


def _h(value: Any) -> str:
    return escape(str(value), quote=True)


def _turn_heading_html(unit: dict, view_log: bool) -> str:
    status = _turn_status_label(unit["status"])
    meta = [f"开始：{unit['startedAt'] or '—'}", f"结束：{unit['completedAt'] or '—'}"]
    if "durationMs" in unit:
        meta.append(f"用时：{_duration_text(unit['durationMs'])}（{unit['durationMs']} 毫秒）")
    if unit["model"]:
        meta.append(f"模型：{unit['provider'] or '—'} / {unit['model']}")
    if view_log:
        meta.append("在当前分支：" + ("是" if unit["onCurrentBranch"] else "否（已切离的分支）"))
    if unit["failureCode"]:
        meta.append(f"失败 / 恢复原因：{unit['failureCode']}")
    if unit["compactionPolicy"]:
        meta.extend(_compaction_facts(unit["compactionPolicy"]))
    if unit["skillIds"]:
        meta.append("本回合技能：" + "、".join(unit["skillIds"]))
    return "".join([
        f'<section class="turn">',
        f'<h2>回合 {unit["index"]:,} · <code>{_h(unit["turnId"])}</code> <span class="badge">{_h(status)}</span></h2>',
        f'<p class="turn-meta">{"；".join(_h(item) for item in meta)}</p>',
        f'<p class="turn-meta">用量（provider 上报，不估算、不计价）：{_h(unit["usageLabel"])}</p>',
    ])


def _render_unit_html(unit: dict) -> str:
    kind = unit["kind"]
    if kind == "userInput":
        title = "用户输入" + ("（来自消息队列）" if unit["queued"] else "")
        parts = [f'<div class="entry user"><h3>{_h(title)}</h3>',
                 f'<pre>{_h(unit["text"] or "（空）")}</pre>']
        if unit["attachments"]:
            items = "".join(
                f'<li>{_h(a["mediaType"] or "未知类型")} {_h(a["bytes"] if a["bytes"] is not None else "?")} 字节</li>'
                for a in unit["attachments"])
            parts.append(f'<p>附件 {len(unit["attachments"])} 个（文件名与内容未导出）：</p><ul>{items}</ul>')
        parts.append("</div>")
        return "".join(parts)
    if kind == "modelOutput":
        status = "" if unit["status"] == "completed" else f"（状态：{unit['status']}，可能不完整）"
        parts = [f'<div class="entry model"><h3>模型输出（模型判断，未经平台核实）{_h(status)}</h3>',
                 f'<pre>{_h(unit["text"] or "（无文本）")}</pre>']
        if unit["thinkingCharacters"]:
            parts.append(f'<p>模型推理内容 {unit["thinkingCharacters"]:,} 字符，未导出。</p>')
        parts.append("</div>")
        return "".join(parts)
    if kind == "harnessNotice":
        return (f'<div class="entry harness"><h3>Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）</h3>'
                f'<pre>{_h(unit["text"] or "（无文本）")}</pre></div>')
    if kind == "toolCall":
        execution = unit["execution"]
        executed = {True: "是", False: "否", None: "未知，需核对平台状态"}[execution["executed"]]
        classes = "entry tool" + (" write" if execution["externalWrite"] else "")
        parts = [f'<div class="{classes}"><h3>工具调用 <code>{_h(unit["toolName"])}</code> — {_h(execution["label"])}</h3><ul>',
                 f'<li>执行状态：<code>{_h(execution["state"])}</code>（记录状态 <code>{_h(unit["status"])}</code>）；'
                 f'已执行：{executed}；{"外部写操作" if execution["externalWrite"] else "只读"}</li>']
        if "durationMs" in unit:
            parts.append(f'<li>耗时：{_h(_duration_text(unit["durationMs"]))}（{unit["durationMs"]} 毫秒）</li>')
        approval = unit.get("approval")
        if approval:
            decision = _approval_label(approval.get("decision"))
            line = f'<li>审批：{_h(decision)}'
            if approval["decidedAt"]:
                line += f'（{_h(approval["decidedAt"])}）'
            elif approval.get("deadline"):
                line += f'（审批期限：{_h(approval["deadline"])}）'
            parts.append(line + "</li>")
        if unit["errorCode"]:
            parts.append(f'<li>错误码：<code>{_h(unit["errorCode"])}</code></li>')
        if unit["recoveryAction"]:
            parts.append(f'<li>恢复建议：{_h(unit["recoveryAction"])}</li>')
        if unit.get("source"):
            parts.append("<li>来源：" + "；".join(f"{_h(key)}={_h(value)}" for key, value in unit["source"].items())
                         + "</li>")
        if unit["arguments"]:
            shown = "，".join(
                f"{_h(key)}={_h(json.dumps(value, ensure_ascii=False))}"
                for key, value in unit["arguments"].items())
            parts.append(f"<li>参数：{shown}</li>")
        result = unit["result"]
        if result is None:
            parts.append("<li>结果：无（未执行或尚未返回）</li>")
        elif result["included"]:
            parts.append(f'<li>结果明文（平台事实；含个人信息，请勿外传）：</li></ul>'
                         f'<pre class="plaintext">{_h(result["text"])}</pre>')
            return "".join(parts) + "</div>"
        else:
            parts.append(f'<li>结果（仅结构与状态，明文已省略）：{_h("；".join(_result_facts(result)))}</li>')
        parts.append("</ul></div>")
        return "".join(parts)
    if kind == "modelAttempt":
        label = _MODEL_ATTEMPT_RESULTS.get(unit["result"], "状态不明")
        number = unit["attempt"] if unit["attempt"] is not None else "?"
        items = []
        if unit.get("provider") or unit.get("model"):
            items.append(f"模型：{_h(unit.get('provider') or '—')} / {_h(unit.get('model') or '—')}")
        items.append("已观测输出：" + ("是" if unit["outputObserved"] else "否"))
        if unit.get("stopReason"):
            items.append(f"停止原因：<code>{_h(unit['stopReason'])}</code>")
        if unit.get("durationMs") is not None:
            items.append(f"耗时：{_h(_duration_text(unit['durationMs']))}（{unit['durationMs']} 毫秒）")
        if unit.get("assistantItemId"):
            items.append(f"助手条目：<code>{_h(unit['assistantItemId'])}</code>")
        if unit.get("eventId"):
            items.append(f"全局事件：<code>{_h(unit['eventId'])}</code>")
        if unit.get("requestFingerprint"):
            items.append(f"请求指纹：<code>{_h(unit['requestFingerprint'])}</code>")
        if unit.get("errorMessage"):
            items.append(f"错误：{_h(unit['errorMessage'])}")
        usage = _model_attempt_usage_facts(unit.get("usage"))
        if usage:
            items.append("用量：" + _h("；".join(usage)))
        return (f'<div class="entry harness model-attempt"><h3>模型尝试 {_h(number)} · {_h(label)}'
                f'（Harness 审计投影，非模型输出）</h3><ul>'
                + "".join(f"<li>{item}</li>" for item in items) + "</ul></div>")
    if kind in {"branchSummary", "compactionSummary"}:
        extra = []
        if kind == "branchSummary" and unit.get("abandonedTurnCount"):
            extra.append(f"被放弃回合 {unit['abandonedTurnCount']} 个")
        if unit.get("summaryModel"):
            extra.append(f"摘要模型 {unit['summaryModel']}")
        if unit.get("summaryJobId"):
            extra.append(f"摘要任务 {_code_text(unit['summaryJobId'])}")
        if unit.get("reason") in _JOB_REASON:
            extra.append(_JOB_REASON[unit["reason"]])
        extra_text = f"；{'；'.join(extra)}" if extra else ""
        return "".join([f'<div class="entry summary"><h3>{_h(unit["label"])}</h3>',
                        f'<p>生成时间：{_h(unit.get("createdAt") or "—")}{_h(extra_text)}</p>',
                        "<p>其中平台事实以原始工具结果为准，结论与推断属于模型判断。</p>",
                        f'<pre>{_h(unit["text"] or "（空）")}</pre></div>'])
    return ""


def _render_queue_html(queue: dict) -> str:
    items = queue["items"]
    if not items:
        return ""
    parts = ['<section class="queue"><h2>消息队列（未形成回合）</h2>',
             "<p>当前会话的队列状态，与导出视图无关；以下消息没有对应的已记录回合。</p>"]
    if queue["totalItems"] > len(items):
        limit = "受导出上限限制仅列出" if queue.get("budgetTruncated") else "最多列出"
        parts.append(f"<p>共 {queue['totalItems']:,} 个未形成回合的队列项，{limit} {len(items):,} 个（暂停项优先）。</p>")
    for item in items:
        kind = _QUEUE_KIND.get(item["kind"], "类型不明")
        status = _QUEUE_STATUS.get(item["status"], "状态不明")
        parts.append(f'<div class="entry queue"><h3>队列项 <code>{_h(item["queueId"])}</code> · '
                     f'{_h(kind)} · {_h(status)}</h3>')
        facts = _queue_facts(item)
        if facts:
            parts.append("<ul>" + "".join(f"<li>{_h(fact)}</li>" for fact in facts) + "</ul>")
        parts.append(f'<pre>{_h(item["input"] or "（空）")}</pre></div>')
    parts.append("</section>")
    return "".join(parts)


def _render_html(meta: dict, units: list[tuple[str, dict]], counts: dict, total_units: int,
                 max_bytes: int, queue: dict) -> str:
    view_log = meta["view"] == "log"
    usage = meta["usage"]
    notice = ("用于复盘与问题报告。默认已脱敏：凭据、令牌、环境变量、本机绝对路径与附件内容不导出。"
              + ("<strong>本文件包含工具参数与结果明文（未再做个人信息打码，可能含候选人姓名、联系方式、简历等），"
                 "请勿外传或上传到公开问题报告。</strong>"
                 if meta["toolResults"] == "included"
                 else "工具结果只保留结构与执行状态；个人信息按工具数据中识别到的字段值打码，"
                      "未出现在工具数据中的姓名或联系方式可能无法识别，对外发送前请自行核对。"))
    rows = [
        f"会话：<code>{_h(meta['threadId'])}</code>（标题：{_h(meta['title']) or '—'}）",
        f"视图：{'完整日志（含已切离分支）' if view_log else '当前分支'}；回合 {meta['turnCount']:,} 个",
        f"导出时间：{_h(meta['exportedAt'])}；内核 {_h(meta['serverVersion'])}；"
        f"协议 {_h(meta['protocolVersion'])}",
        f"工具结果明文：{'已包含' if meta['toolResults'] == 'included' else '未包含'}",
        f"会话用量（{_h(usage['source'])}，费用未计价）：{_h(_tokens(usage['totals']))}",
    ]
    if usage["summaryTasks"]["requests"]:
        rows.append(f"摘要任务用量：{_h(_tokens(usage['summaryTasks']))}")
    jobs = usage.get("summaryJobs") or []
    if jobs:
        shown = jobs[-MAX_EXPORT_SUMMARY_JOBS:]
        rows.append(f"摘要任务明细：最近 {len(shown):,} / {usage.get('summaryJobCount', len(jobs)):,} 个任务")
        rows += [f"摘要任务：{_h(_code_text('；'.join(_summary_job_facts(job))))}" for job in shown]
    if queue["totalItems"]:
        rows.append(f"消息队列：{queue['totalItems']:,} 个未形成回合的队列项")
    parts = ['<!doctype html>', '<html lang="zh-CN"><head><meta charset="utf-8">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
             '<meta name="referrer" content="no-referrer">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<title>BOSS Harness 会话导出</title>', f"<style>{_HTML_STYLE}</style></head><body>",
             "<header><h1>BOSS Harness 会话导出</h1>",
             f'<p class="notice">{notice}</p>',
             '<ul class="meta">' + "".join(f"<li>{row}</li>" for row in rows) + "</ul>",
             "<p>内容来源：「用户输入」为操作者原文；「模型输出」与模型生成的摘要属于模型判断，需核对；"
             "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；"
             "提示不会进入后续模型上下文，审计投影也不进入模型历史或用量计数；"
             "「工具调用」的执行状态与结果来自招聘平台工具，是平台事实的来源。</p></header><main>"]
    open_section = False
    for _, unit in units:
        if unit["kind"] == "turn":
            if open_section:
                parts.append("</section>")
            parts.append(_turn_heading_html(unit, view_log))
            open_section = True
        else:
            if not open_section:
                parts.append('<section class="preamble">')
                open_section = True
            parts.append(_render_unit_html(unit))
    if open_section:
        parts.append("</section>")
    queue_html = _render_queue_html(queue)
    if queue_html:
        parts.append(queue_html)
    parts.append("</main><footer>")
    parts.append(f"<p>脱敏统计：凭据 / 令牌 {counts['secrets']:,} 处，环境变量 {counts['environment']:,} 处，"
                 f"本机路径 {counts['paths']:,} 处，个人信息 {counts['personalInfo']:,} 处。</p>")
    if len(units) < total_units:
        parts.append(f"<p><strong>已截断</strong>：超出导出上限 {max_bytes:,} 字节，仅包含前 "
                     f"{len(units):,} / {total_units:,} 个条目；其余回合与条目未导出。</p>")
    if queue.get("budgetTruncated"):
        parts.append(f"<p><strong>已截断</strong>：消息队列超出导出上限 {max_bytes:,} 字节，仅列出 "
                     f"{len(queue['items']):,} / {queue['totalItems']:,} 个未形成回合的队列项（暂停项优先）；"
                     "未列出的项仍保留在会话队列中。</p>")
    if meta.get("orphanEntries"):
        parts.append(f"<p>另有 {meta['orphanEntries']:,} 个条目无法归属到任何回合（记录不完整），未导出。</p>")
    if meta.get("branchSummaryIssueCount"):
        listed = "；".join(
            (f"<code>{_h(issue['entryId'])}</code>" if issue["entryId"] else "缺少条目 id")
            + f"（{_h(issue['reason'])}）"
            for issue in meta.get("branchSummaryIssues") or [])
        parts.append(f"<p>另有 {meta['branchSummaryIssueCount']} 条被放弃分支摘要记录未通过校验，未导出为摘要"
                     f"{'：' + listed if listed else ''}；这些摘要不会进入模型上下文，原始记录仍保留在会话日志中。</p>")
    parts.append("</footer></body></html>")
    return "\n".join(parts) + "\n"


def _suggested_file_name(thread_id: str, view: str, extension: str) -> str:
    """导出文件默认名：只含固定前缀、会话 id、视图与扩展名，不带标题或路径。"""
    return f"boss-harness-session-{thread_id}-{view}.{extension}"


def _wire_bytes(text: str) -> int:
    # 会话记录可能含孤立代理项（外部改写或旧版本写入）：JSON-RPC 帧与文件都按
    # ensure_ascii=False 编码，先按 wire_text 约定降级，否则预算阶段就会抛
    # UnicodeEncodeError，让整次导出失败。
    return len(json.dumps(wire_text(text), ensure_ascii=False).encode("utf-8"))


def _fit_json_summary_jobs(meta: dict, fits: Callable[[dict], bool]) -> dict:
    """Keep the newest summary jobs that fit a JSON metadata budget.

    Only trims when the metadata-only document with all jobs is already over
    budget. The original count and aggregate usage buckets stay intact, and
    omitting jobs sets ``summaryJobsTruncated`` so readers can tell the detail
    list is incomplete. If even an empty job list does not fit, callers still
    fail with the existing header-size error.
    """
    usage = meta.get("usage")
    jobs = usage.get("summaryJobs") if isinstance(usage, dict) else None
    if not isinstance(jobs, list) or not jobs or fits(meta):
        return meta
    low, high = 0, len(jobs) - 1
    while low < high:
        middle = (low + high + 1) // 2
        candidate = {**meta, "usage": {**usage, "summaryJobs": jobs[-middle:],
                                       "summaryJobsTruncated": True}}
        if fits(candidate):
            low = middle
        else:
            high = middle - 1
    return {**meta, "usage": {**usage, "summaryJobs": jobs[-low:] if low else [],
                               "summaryJobsTruncated": True}}


def export_thread(sessions: SessionStore, thread_id: str, *, branch: bool, fmt: str,
                  include_tool_results: bool, max_bytes: int, server_version: str,
                  secrets: Iterable[str] = (), paths: Iterable[Path | str] = (),
                  active_summary_job_id: str | None = None,
                  entries: list[dict] | None = None) -> dict:
    """Render one session as a bounded, redacted document; reads only, writes nothing.

    ``active_summary_job_id`` is the caller's validated current-branch
    checkpoint job; it only marks the matching summary-task usage row.
    ``entries`` may pin the snapshot a caller already read so the document and
    that marker describe the same records.
    """
    if fmt not in EXPORT_FORMATS:
        raise ValueError("format 必须是 markdown、json 或 html")
    if type(include_tool_results) is not bool:
        raise ValueError("includeToolResults 必须是布尔值")
    if type(max_bytes) is not int or not MIN_EXPORT_BYTES <= max_bytes <= MAX_EXPORT_BYTES:
        raise ValueError(f"maxBytes 必须是 {MIN_EXPORT_BYTES} 到 {MAX_EXPORT_BYTES} 的整数")
    redactor = Redactor(secrets=_known_secrets(secrets), paths=_known_paths(paths))
    exporter = _Exporter(sessions, thread_id, branch=branch,
                         include_tool_results=include_tool_results, redactor=redactor,
                         active_summary_job_id=active_summary_job_id, entries=entries)
    units = exporter.units()
    meta = exporter.meta(server_version)
    queue = exporter.queue()
    render = {"markdown": _render_markdown, "json": _render_json, "html": _render_html}[fmt]
    counts = dict(redactor.counts)

    def queue_at(limit: int) -> dict:
        return _bounded_queue(queue, limit)

    def render_meta(meta_value: dict, unit_count: int, queue_count: int) -> str:
        return render(meta_value, units[:unit_count], counts, len(units), max_bytes,
                      queue_at(queue_count))

    if fmt == "json":
        # 元数据自身就超限时先裁剪摘要任务明细：腾出的字节直接并入条目预算，
        # 否则只能整份导出失败。裁剪只动明细列表，任务计数与聚合用量不变。
        meta = _fit_json_summary_jobs(
            meta, lambda candidate: _wire_bytes(render_meta(candidate, 0, 0)) <= max_bytes)

    def size(unit_count: int, queue_count: int) -> int:
        # Budget the escaped transport spelling: it bounds the written file and keeps the
        # response under the single-page RPC limit even for JSON-heavy content.
        return _wire_bytes(render_meta(meta, unit_count, queue_count))

    def largest(fits, low: int, high: int) -> int:
        while low < high:
            middle = (low + high + 1) // 2
            if fits(middle):
                low = middle
            else:
                high = middle - 1
        return low

    queue_total = len(queue["items"])
    keep, keep_queue = len(units), queue_total
    base = size(0, 0)
    if base > max_bytes:
        raise ValueError("会话导出头部超出大小上限")
    if size(keep, keep_queue) > max_bytes:
        available = max_bytes - base
        history_bytes = max(0, size(len(units), 0) - base)
        queue_bytes = max(0, size(0, queue_total) - base)
        if history_bytes == 0 and queue_bytes == 0:
            history_budget = queue_budget = 0
        elif history_bytes == 0:
            history_budget, queue_budget = 0, available
        elif queue_bytes == 0:
            history_budget, queue_budget = available, 0
        else:
            # 两侧按各自完整内容的字节量分预算；任一侧超出都只裁自己，避免
            # 历史很长时把预算全部吃光、队列只能整块丢弃。
            history_budget = available * history_bytes // (history_bytes + queue_bytes)
            queue_budget = available - history_budget
        keep = largest(lambda count: size(count, 0) - base <= history_budget,
                       0, len(units))
        keep_queue = largest(lambda count: size(0, count) - base <= queue_budget,
                             0, queue_total)
        if size(keep, keep_queue) > max_bytes:
            # 两段各自守预算时，固定头部只应计一次；组合仍超限就按同一比例
            # 同时收缩两类条目，再在剩余空间里逐段补回。
            scale_limit = 10_000
            scale = largest(lambda value: size(
                keep * value // scale_limit,
                keep_queue * value // scale_limit) <= max_bytes, 0, scale_limit)
            keep = keep * scale // scale_limit
            keep_queue = keep_queue * scale // scale_limit
        for _ in range(4):
            before = (keep, keep_queue)
            keep_queue = largest(lambda count: size(keep, count) <= max_bytes,
                                 keep_queue, queue_total)
            keep = largest(lambda count: size(count, keep_queue) <= max_bytes,
                           keep, len(units))
            if (keep, keep_queue) == before:
                break
    content = wire_text(render_meta(meta, keep, keep_queue))
    if _wire_bytes(content) > max_bytes:
        # 删光回合与队列项后只剩固定头部；只有连它都放不下才允许失败。
        keep, keep_queue = 0, 0
        content = wire_text(render_meta(meta, 0, 0))
        if _wire_bytes(content) > max_bytes:
            raise ValueError("会话导出头部超出大小上限")
    queue_view = queue_at(keep_queue)
    exported_turns = sum(1 for _, unit in units[:keep] if unit["kind"] == "turn")
    extension = {"markdown": "md", "json": "json", "html": "html"}[fmt]
    return {"threadId": thread_id, "view": meta["view"], "format": fmt,
            "mediaType": {"markdown": "text/markdown", "json": "application/json",
                          "html": "text/html"}[fmt],
            "suggestedFileName": _suggested_file_name(thread_id, meta["view"], extension),
            "content": content, "bytes": len(content.encode("utf-8")), "maxBytes": max_bytes,
            "truncated": keep < len(units) or queue_view.get("budgetTruncated", False),
            "turnCount": len(exporter.turns), "exportedTurnCount": exported_turns,
            "toolResults": meta["toolResults"], "redactions": counts}
