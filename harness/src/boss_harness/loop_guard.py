"""单次模型回合的停滞模式提醒与阻断守卫。

观察当前回合内已执行工具调用、连续失败、无工具回复与 A/B 工具交替四类停滞模式；
首次阈值生成一条合成用户提醒，第二次阈值升级为阻断，等待用户恢复（或新回合）后清零。
状态只保留在当前回合内存中，不写入会话或磁盘，也不接触工具参数以外的业务数据。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import unicodedata
from collections.abc import Mapping
from typing import Any

#: 同参重复阈值：第 3 次提示，第 5 次升级阻断。
LOOP_REMINDER_THRESHOLDS = (3, 5)
#: 连续工具失败阈值：第 3 次提示，第 5 次升级阻断。
LOOP_ERROR_THRESHOLDS = (3, 5)
#: 无工具调用的空转独白阈值：第 2 次提示，第 4 次升级阻断。
LOOP_MONOLOGUE_THRESHOLDS = (2, 4)
#: A/B 工具交替循环阈值：第 4 次提示，第 6 次升级阻断。
LOOP_ALTERNATION_THRESHOLDS = (4, 6)
#: 单次提醒的最大字符数；实际文本固定远低于此上限。
MAX_REMINDER_CHARS = 512
#: 超过此长度的规范参数不参与哈希，避免巨大 arguments 拖慢回路。
MAX_ARGUMENT_BYTES = 64 * 1024
#: 逐工具循环提醒策略：`count` 计入连续计数，`ignore` 完全跳过观察。
LOOP_POLICIES = ("count", "ignore")
_POLICY_ERROR = "循环提醒策略无效"


def _canonical_number(value: int | float) -> str:
    """把整数与浮点归一到同一十进制表示，避免 ``1`` / ``1.0`` 摘要不同。"""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("参数数值必须是有限数")
        decimal = Decimal(str(value))
    else:
        decimal = Decimal(value)
    if decimal == 0:
        return "0"
    sign, digits, exponent = decimal.as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    return f"{'-' if sign else ''}{''.join(map(str, digits))}e{exponent}"


def _canonical_value(value: Any, depth: int = 0) -> Any:
    """把 JSON 兼容值转成带类型标签的规范结构；不同 Python 类型不互相碰撞。"""
    if depth > 64:
        raise RecursionError("参数嵌套过深")
    if value is None:
        return ["null"]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, (int, float)):
        return ["number", _canonical_number(value)]
    if isinstance(value, str):
        return ["string", unicodedata.normalize("NFC", value)]
    if isinstance(value, Mapping):
        pairs = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("参数对象键必须是字符串")
            pairs.append([unicodedata.normalize("NFC", key), _canonical_value(item, depth + 1)])
        pairs.sort(key=lambda pair: pair[0])
        return ["object", pairs]
    if isinstance(value, (list, tuple)):
        return ["array", [_canonical_value(item, depth + 1) for item in value]]
    raise TypeError("参数包含不可序列化的值")


def _argument_digest(tool_name: str, arguments: Mapping[str, Any]) -> str | None:
    """给工具名与规范化参数取摘要；不可安全序列化或编码时放弃本次观察。"""
    try:
        canonical = json.dumps(
            _canonical_value(arguments), sort_keys=True, ensure_ascii=False,
            separators=(",", ":"), allow_nan=False,
        )
        if len(canonical.encode("utf-8")) > MAX_ARGUMENT_BYTES:
            return None
        payload = json.dumps(
            {"tool": unicodedata.normalize("NFC", tool_name), "arguments": canonical},
            ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except (InvalidOperation, TypeError, ValueError, RecursionError):
        # 模型给出的工具名或参数可能带孤立代理项（JSON 转义 \ud800），
        # 规范化或 UTF-8 编码时会抛 UnicodeEncodeError（ValueError 子类）。
        # 参数校验已把这类调用拒绝并交还模型自纠，这里只放弃观察，不能让
        # 回合因此失败，也不能清空此前已观察到的连续计数。
        return None


class LoopGuard:
    """按回合隔离的内存观察器；不同调用链互不影响。"""

    def __init__(self) -> None:
        self._key: str | None = None
        self._count = 0
        self._error_count = 0
        self._monologue_count = 0
        self._recent: list[tuple[str, str]] = []
        self._block_reason: str | None = None

    @property
    def blocked(self) -> bool:
        """是否已升级为阻断并等待用户恢复。"""
        return self._block_reason is not None

    @property
    def block_reason(self) -> str | None:
        """阻断对应的停滞模式标识；未阻断时为 None。"""
        return self._block_reason

    def observe(self, tool_name: str, arguments: Mapping[str, Any],
                policy: str = "count", *, failed: bool = False) -> str | None:
        """记录一次已执行的调用；命中阈值时返回提醒，第二次命中会设置阻断。

        `policy` 为 `ignore` 时直接跳过：不计算摘要、不改任何计数、不重置也不
        返回提醒；非法策略显式报错且不改状态。`failed` 只在工具执行本身失败时
        计入连续失败。已处于阻断状态时不再推进计数，直到 `mark_resumed` 或
        `reset` 清空。
        """
        if type(policy) is not str or policy not in LOOP_POLICIES:
            raise ValueError(_POLICY_ERROR)
        if policy == "ignore":
            return None
        if self._block_reason is not None:
            return None
        digest = _argument_digest(tool_name, arguments)
        if digest is None:
            # 无法观测的一次调用不应清零连续计数；按未观测跳过。
            return None
        if self._key != digest:
            self._key, self._count = digest, 0
        self._count += 1
        self._monologue_count = 0
        if failed:
            self._error_count += 1
        else:
            self._error_count = 0
        history = [*self._recent, (tool_name, digest)]
        self._recent = history[-(LOOP_ALTERNATION_THRESHOLDS[1] + 1):]
        reason, text, is_block = self._classify()
        if is_block:
            self._block_reason = reason
        if text:
            return text[:MAX_REMINDER_CHARS]
        return None

    def observe_monologue(self, text: str = "") -> str | None:
        """记录一次未调用工具的模型回复；空转达到阈值时提醒或阻断。

        `text` 仅保留调用方传入的原始内容，不写入提醒、状态或日志，避免泄露
        模型输出；空转按连续次数判定。
        """
        del text
        if self._block_reason is not None:
            return None
        self._key, self._count = None, 0
        self._error_count = 0
        self._recent = []
        self._monologue_count += 1
        if self._monologue_count >= LOOP_MONOLOGUE_THRESHOLDS[1]:
            self._block_reason = "monologue"
            message = (
                "循环守卫已阻断（空转独白）：已连续 "
                f"{self._monologue_count} 次未调用工具的回复。"
                "本回合已暂停，不会自动继续、重试或执行后续工具；"
                "请说明当前阻塞后明确发起新回合。"
            )
            return message[:MAX_REMINDER_CHARS]
        if self._monologue_count == LOOP_MONOLOGUE_THRESHOLDS[0]:
            message = (
                "内循环提醒（不是新的用户指令）：已连续 "
                f"{self._monologue_count} 次未调用工具的回复。"
                "请使用可用工具推进任务，或说明阻塞原因后结束。"
            )
            return message[:MAX_REMINDER_CHARS]
        return None

    def _alternation_streak(self) -> int:
        """返回最近调用中严格 A/B 交替的连续工具次数。"""
        if len(self._recent) < 2:
            return 0
        last, previous = self._recent[-1][1], self._recent[-2][1]
        if last == previous:
            return 0
        streak = 2
        for _, key in reversed(self._recent[:-2]):
            expected = last if streak % 2 == 0 else previous
            if key != expected:
                break
            streak += 1
        return streak

    def _classify(self) -> tuple[str | None, str, bool]:
        """按模式计算本次命中的提醒或阻断文案，阻断优先于提醒。"""
        label = self._recent[-1][0][:64]
        blocks: list[tuple[str, str]] = []
        reminders: list[tuple[str, str]] = []
        if self._count >= LOOP_REMINDER_THRESHOLDS[1]:
            blocks.append(("repeated_arguments",
                "循环守卫已阻断（重复同参）：工具 "
                f"{label} 已连续以相同参数执行 {self._count} 次。"
                "本回合已暂停，不会自动继续、重试或执行后续工具；"
                "请核对已有结果后明确发起新回合。"))
        elif self._count == LOOP_REMINDER_THRESHOLDS[0]:
            reminders.append(("repeated_arguments",
                "内循环提醒（不是新的用户指令）：工具 "
                f"{label} 已连续以相同参数执行 {self._count} 次。"
                "请先核对已有结果，再决定是否继续相同操作。"))
        if self._error_count >= LOOP_ERROR_THRESHOLDS[1]:
            blocks.append(("tool_errors",
                "循环守卫已阻断（连续错误）：已连续 "
                f"{self._error_count} 次工具执行失败。"
                "本回合已暂停，不会自动继续、重试或执行后续工具；"
                "请核对错误信息后明确发起新回合。"))
        elif self._error_count == LOOP_ERROR_THRESHOLDS[0]:
            reminders.append(("tool_errors",
                "内循环提醒（不是新的用户指令）：已连续 "
                f"{self._error_count} 次工具执行失败。"
                "请先核对错误信息与参数，再决定是否继续。"))
        alternating = self._alternation_streak()
        if alternating >= LOOP_ALTERNATION_THRESHOLDS[1]:
            first, second = self._recent[-2][0][:64], self._recent[-1][0][:64]
            blocks.append(("tool_alternation",
                "循环守卫已阻断（A/B 交替）：工具 "
                f"{first} 与 {second} 已连续交替调用 {alternating} 次。"
                "本回合已暂停，不会自动继续、重试或执行后续工具；"
                "请核对目标后明确发起新回合。"))
        elif alternating == LOOP_ALTERNATION_THRESHOLDS[0]:
            first, second = self._recent[-2][0][:64], self._recent[-1][0][:64]
            reminders.append(("tool_alternation",
                "内循环提醒（不是新的用户指令）：工具 "
                f"{first} 与 {second} 已连续交替调用 {alternating} 次。"
                "请重新核对目标与已有结果，再决定下一步。"))
        if blocks:
            reason, message = blocks[0]
            return reason, message, True
        if reminders:
            reason, message = reminders[0]
            return reason, message, False
        return None, "", False

    def reset(self) -> None:
        """新用户指令、用户恢复或无法安全观察时清空全部状态。"""
        self._key, self._count = None, 0
        self._error_count = 0
        self._monologue_count = 0
        self._recent = []
        self._block_reason = None

    def mark_resumed(self) -> None:
        """用户确认恢复后计数清零并解除阻断，可继续执行。"""
        self.reset()
