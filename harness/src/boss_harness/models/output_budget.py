"""Wire-byte limits for retained model text, thinking and tool arguments."""
from __future__ import annotations

import json
import math
from collections.abc import Hashable, Iterable, Iterator

MAX_TOOL_ARGUMENT_BYTES = 1024 * 1024
MAX_RESPONSE_TOOL_ARGUMENT_BYTES = 1024 * 1024
MAX_RESPONSE_TEXT_BYTES = 1024 * 1024


class OutputBudgetExceeded(ValueError):
    def __init__(self, scope: str) -> None:
        super().__init__(scope)
        self.scope = scope


class ToolArgumentRepetitionExceeded(OutputBudgetExceeded):
    """工具参数流式周期重复退化（[Issue #5560](https://github.com/can4hou6joeng4/boss-harness/issues/5560)）。

    继承自 ``OutputBudgetExceeded``，复用既有的流错误收敛与回合失败处理路径；
    ``scope`` 固定为可操作的中文提示，说明模型参数流退化、本回合未正常完成。
    """

    def __init__(self) -> None:
        super().__init__("工具参数流式重复退化，本回合未正常完成；请调整请求后明确发起新回合，不会自动重试。")


def utf8_size_at_most(value: str, remaining: int, *, scope: str = "工具参数超过本地字节上限") -> int:
    """Return UTF-8 size if it fits, rejecting before encoding an oversized value."""
    if len(value) > remaining:
        raise OutputBudgetExceeded(scope)
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("模型输出包含非法 Unicode") from None
    if size > remaining:
        raise OutputBudgetExceeded(scope)
    return size


class ToolArgumentBudget:
    """工具参数的单一计费口径：按每个 index 保留字节的原始 UTF-8 高水位合计。

    ``account`` 按原始 UTF-8 片段增量入账；``snapshot`` 的遍历阶段按解码后值的紧凑 JSON
    逐字符估算，仅作编码前的保守预检上界，编码后仍调用 ``account`` 以实际原始 UTF-8
    字节入账，因此估算口径与 account 的实际字节口径只在编码前后存在已知差异，最终水位
    以实际入账字节为准；``reconcile`` 把该 index 的已入账贡献回冲为 ``max(current, size)``，
    重复对账或权威值缩短都不会叠加，``_response_bytes`` 始终等于各 index 高水位之和。
    ``OutputBudgetExceeded.scope`` 前缀标明触发路径（account / snapshot / reconcile）。
    """

    def __init__(self) -> None:
        self._response_bytes = 0
        self._tool_bytes: dict[int, int] = {}

    def account(self, index: int, value: str, *, _scope: str = "account") -> None:
        current = self._tool_bytes.get(index, 0)
        delta = utf8_size_at_most(
            value, MAX_TOOL_ARGUMENT_BYTES - current,
            scope=f"工具参数入账（{_scope}）超过本地字节上限",
        )
        if delta > MAX_RESPONSE_TOOL_ARGUMENT_BYTES - self._response_bytes:
            raise OutputBudgetExceeded(f"本轮工具参数入账（{_scope}）超过总字节上限")
        self._tool_bytes[index] = current + delta
        self._response_bytes += delta

    def snapshot(self, index: int, value: dict[str, object]) -> str:
        """Bound decoded initial input before allocating its compact JSON encoding."""
        remaining = min(MAX_TOOL_ARGUMENT_BYTES - self._tool_bytes.get(index, 0),
                        MAX_RESPONSE_TOOL_ARGUMENT_BYTES - self._response_bytes)
        nodes = 0

        def account(amount: int) -> None:
            nonlocal remaining
            remaining -= amount
            if remaining < 0:
                raise OutputBudgetExceeded("工具参数快照（snapshot）超过本地字节上限")

        def string(text: str) -> None:
            account(2)
            if len(text) > remaining:
                raise OutputBudgetExceeded("工具参数快照（snapshot）超过本地字节上限")
            for character in text:
                code = ord(character)
                if character in ('"', "\\", "\b", "\t", "\n", "\f", "\r"):
                    account(2)
                elif code < 0x20:
                    account(6)
                elif 0xD800 <= code <= 0xDFFF:
                    raise ValueError("工具参数包含非法 Unicode")
                else:
                    account(1 if code <= 0x7F else 2 if code <= 0x7FF else 3 if code <= 0xFFFF else 4)

        def visit(item: object, depth: int = 0) -> None:
            nonlocal nodes
            nodes += 1
            if depth > 64 or nodes > 32768:
                raise ValueError("工具参数结构超过本地上限")
            if type(item) is str:
                string(item)
            elif item is None or type(item) is bool:
                account(4 if item is None or item else 5)
            elif type(item) is int:
                if item.bit_length() > max(remaining, 0) * 4:
                    raise OutputBudgetExceeded("工具参数快照（snapshot）超过本地字节上限")
                account(len(str(item)))
            elif type(item) is float and math.isfinite(item):
                account(len(json.dumps(item)))
            elif type(item) is dict:
                account(2)
                for offset, (key, child) in enumerate(item.items()):
                    if type(key) is not str:
                        raise ValueError("工具参数对象键不是文本")
                    account(1 + bool(offset))
                    string(key)
                    visit(child, depth + 1)
            elif type(item) is list:
                account(2)
                for offset, child in enumerate(item):
                    account(bool(offset))
                    visit(child, depth + 1)
            else:
                raise ValueError("工具参数不是 JSON 值")

        visit(value)
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        self.account(index, encoded, _scope="snapshot")
        return encoded

    def reconcile(self, index: int, authoritative: str) -> None:
        """回冲该 index 的高水位差额；重复或缩短的权威值不会叠加计费。"""
        current = self._tool_bytes.get(index, 0)
        size = utf8_size_at_most(
            authoritative, MAX_TOOL_ARGUMENT_BYTES,
            scope="工具参数对账（reconcile）超过本地字节上限",
        )
        retained = max(current, size)
        if retained > MAX_RESPONSE_TOOL_ARGUMENT_BYTES - (self._response_bytes - current):
            raise OutputBudgetExceeded("本轮工具参数对账（reconcile）超过总字节上限")
        self._response_bytes += retained - current
        self._tool_bytes[index] = retained


class ResponseTextBudget:
    """Bound text and thinking together before provider or session accumulation."""
    def __init__(self) -> None:
        self._response_bytes = 0
        self._item_bytes: dict[Hashable, int] = {}

    @staticmethod
    def size(value: str, remaining: int = MAX_RESPONSE_TEXT_BYTES) -> int:
        return utf8_size_at_most(value, remaining,
            scope="模型文本与思考输出超过本地 UTF-8 字节上限")

    def account(self, index: Hashable, fragment: str) -> None:
        size = self.size(fragment, MAX_RESPONSE_TEXT_BYTES - self._response_bytes)
        self._response_bytes += size
        self._item_bytes[index] = self._item_bytes.get(index, 0) + size

    def reconcile(self, index: Hashable, authoritative: str) -> None:
        self.reconcile_size(index, self.size(authoritative))

    def reconcile_parts(self, index: Hashable, parts: list[str], *, separator: str = "") -> str:
        size = 0
        separator_bytes = self.size(separator)
        for offset, part in enumerate(parts):
            if offset:
                size += separator_bytes
            size += self.size(part, MAX_RESPONSE_TEXT_BYTES - size)
        self.reconcile_size(index, size)
        return separator.join(parts)

    def reconcile_size(self, index: Hashable, size: int) -> None:
        self.ensure_size(index, size)
        current = self._item_bytes.get(index, 0)
        self._response_bytes += max(0, size - current)
        self._item_bytes[index] = max(current, size)

    def ensure_size(self, index: Hashable, size: int) -> None:
        """Check an authoritative assembled size before retaining another part."""
        current = self._item_bytes.get(index, 0)
        delta = max(0, size - current)
        if delta > MAX_RESPONSE_TEXT_BYTES - self._response_bytes:
            raise OutputBudgetExceeded("模型文本与思考输出超过本地 UTF-8 字节上限")

    def reconcile_response(self, parts: Iterable[str]) -> None:
        """Check a complete response without assuming provider indexes survive compaction."""
        size = 0
        for part in parts:
            size += self.size(part, MAX_RESPONSE_TEXT_BYTES - size)
        self._response_bytes = max(self._response_bytes, size)


def bounded_error(prefix: str, detail: str, *, maximum: int = 512) -> str:
    """Keep provider diagnostics bounded without splitting a UTF-8 character."""
    if len(prefix) + len(detail) <= maximum:
        value = prefix + detail
        try:
            if len(value.encode("utf-8")) <= maximum:
                return value
        except UnicodeEncodeError:
            pass
    suffix = "…"
    out: list[str] = []
    size = 0
    for part in (prefix, detail):
        for char in part:
            if 0xD800 <= ord(char) <= 0xDFFF:
                char = "\ufffd"
            char_size = len(char.encode("utf-8"))
            if size + char_size > maximum - len(suffix.encode("utf-8")):
                return "".join(out) + suffix
            out.append(char)
            size += char_size
    return "".join(out)


def utf8_chunks(value: str, maximum: int = 32 * 1024) -> Iterator[str]:
    """Yield code-point-aligned pieces bounded by raw UTF-8 bytes."""
    if maximum < 4:
        raise ValueError("UTF-8 分块上限至少为 4 字节")
    parts: list[str] = []
    size = 0
    for char in value:
        width = len(char.encode("utf-8"))
        if parts and size + width > maximum:
            yield "".join(parts)
            parts, size = [], 0
        parts.append(char)
        size += width
    if parts:
        yield "".join(parts)


#: 工具参数流式「周期重复退化」守卫的保守阈值（[Issue #5560](https://github.com/can4hou6joeng4/boss-harness/issues/5560)）。
#: 模型把工具参数 JSON 流式写入时若退化为同一短片段无限重复，事件仍持续到达，绕过
#: 「无事件即停滞」检测，只能等满总时限（默认 600s）才被杀。守卫按工具块隔离，只对
#: `input_json_delta` 片段判定，天然避开正文与长内容误杀。阈值量级参照 yetone/alma 的
#: 实战校准，保持保守：单片段内同一短单元（≤ 64 字符）连续重复 ≥ 16 次，且累计 JSON
#: 长度已达 4 KiB，才判定退化——两个条件同时满足，排除正常短参数与局部自相似。
TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS = 64
TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT = 16
TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS = 4 * 1024


class ToolArgumentRepetitionGuard:
    """按工具块检测流式工具参数里的周期重复退化；纯函数式状态机，无 I/O、无副作用。

    每个工具块（``index``）独立累计。对每个 ``input_json_delta`` 片段：

    - 片段内自重复：若片段本身以同一短单元（长度 ≤ ``TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS``）
      连续重复 ≥ ``TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT`` 次结尾，记一次「退化片段」。
    - 累计触发：当某个工具块的退化片段累计出现，且该块累计 JSON 长度已达
      ``TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS``，判定为退化。

    只对工具参数 JSON 判定、按块隔离、双条件同时满足，保守优先：正常短参数、局部自相似
    的长内容、正文文本都不会触发；只有真实的参数流退化才触发。
    """

    __slots__ = ("_unit_max", "_min_in_fragment", "_min_total",
                 "_total_chars", "_degenerate_fragments")

    def __init__(self, *, unit_max_chars: int = TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS,
                 min_in_fragment: int = TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT,
                 min_total_chars: int = TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS) -> None:
        if type(unit_max_chars) is not int or unit_max_chars < 1:
            raise ValueError("unit_max_chars 必须是正整数")
        if type(min_in_fragment) is not int or min_in_fragment < 2:
            raise ValueError("min_in_fragment 至少为 2")
        if type(min_total_chars) is not int or min_total_chars < 1:
            raise ValueError("min_total_chars 必须是正整数")
        self._unit_max = unit_max_chars
        self._min_in_fragment = min_in_fragment
        self._min_total = min_total_chars
        self._total_chars: dict[int, int] = {}
        self._degenerate_fragments: dict[int, int] = {}

    @staticmethod
    def _fragment_is_degenerate(fragment: str, unit_max: int, min_repeats: int) -> bool:
        """片段是否以同一短单元连续重复 ≥ min_repeats 次结尾（片段内自重复）。"""
        n = len(fragment)
        limit = min(unit_max, n // 2)
        if limit < 1:
            return False
        # 找最小周期：从短到长，第一个满足「末尾两段相等」的长度即极小周期。
        for unit_len in range(1, limit + 1):
            if fragment[-unit_len:] != fragment[-2 * unit_len:-unit_len]:
                continue
            repeats = 1
            pos = n - unit_len
            while pos - unit_len >= 0 and fragment[pos - unit_len:pos] == fragment[-unit_len:]:
                repeats += 1
                pos -= unit_len
            return repeats >= min_repeats
        return False

    def account(self, index: int, fragment: str) -> bool:
        """计入一个工具参数片段；返回该块是否已判定为周期重复退化。

        幂等：某块一旦判定退化，后续调用始终抛 ``ToolArgumentRepetitionExceeded``。
        退化时抛异常（继承自 ``OutputBudgetExceeded``），复用既有流错误收敛路径。
        """
        total = self._total_chars.get(index, 0) + len(fragment)
        self._total_chars[index] = total
        if self._degenerate_fragments.get(index, 0) > 0:
            raise ToolArgumentRepetitionExceeded()
        if total < self._min_total:
            return False
        if self._fragment_is_degenerate(fragment, self._unit_max, self._min_in_fragment):
            self._degenerate_fragments[index] = 1
            raise ToolArgumentRepetitionExceeded()
        return False
