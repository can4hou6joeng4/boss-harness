#!/usr/bin/env python3
"""核对工具参数流式周期重复退化守卫（[Issue #5560](https://github.com/can4hou6joeng4/boss-harness/issues/5560)）。

`output_budget.py` 的 `ToolArgumentRepetitionGuard` 按工具块检测流式工具参数里的周期重复
退化：模型把工具参数 JSON 流式写入时若退化为同一短片段无限重复，事件仍持续到达，绕过
「无事件即停滞」检测，只能等满总时限（默认 600s）才被杀。守卫只对 `input_json_delta`
片段判定、按块隔离、双条件（片段内自重复 + 累计长度）同时满足才触发，保守优先。

静态固定阈值常量与接入点，行为对照核对退化触发、正常内容放行、按块隔离与幂等。
不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/models/output_budget.py"
ANTHROPIC = "harness/src/boss_harness/models/anthropic_provider.py"
OPENAI = "harness/src/boss_harness/models/openai_responses.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.models.output_budget import (  # noqa: E402
    OutputBudgetExceeded,
    ToolArgumentRepetitionExceeded,
    ToolArgumentRepetitionGuard,
    TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS,
    TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT,
    TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS,
)

#: 阈值常量必须保持保守量级；放宽会让正常长参数被误杀。
CONSTANT_FRAGMENTS = (
    "TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS = 64\n",
    "TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT = 16\n",
    "TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS = 4 * 1024\n",
)
#: 异常必须继承自 OutputBudgetExceeded，复用既有流错误收敛路径。
EXCEPTION_FRAGMENTS = (
    "class ToolArgumentRepetitionExceeded(OutputBudgetExceeded):",
)
#: 两个 provider 必须在工具参数增量处接入守卫（budget.account 之后）。
ANTHROPIC_FRAGMENTS = (
    "repetition_guard = ToolArgumentRepetitionGuard()",
    "repetition_guard.account(index, fragment)",
)
OPENAI_FRAGMENTS = ANTHROPIC_FRAGMENTS


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _static_checks() -> int:
    module = _read(MODULE)
    for fragment in CONSTANT_FRAGMENTS + EXCEPTION_FRAGMENTS:
        if fragment not in module:
            raise ValueError(f"{MODULE} 缺少固定片段：{fragment!r}")
    if TOOL_ARGUMENT_REPEAT_UNIT_MAX_CHARS != 64:
        raise ValueError("unit_max 阈值被改动")
    if TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT != 16:
        raise ValueError("min_in_fragment 阈值被改动")
    if TOOL_ARGUMENT_REPEAT_MIN_TOTAL_CHARS != 4 * 1024:
        raise ValueError("min_total 阈值被改动")
    for relative, fragments in ((ANTHROPIC, ANTHROPIC_FRAGMENTS), (OPENAI, OPENAI_FRAGMENTS)):
        text = _read(relative)
        for fragment in fragments:
            if fragment not in text:
                raise ValueError(f"{relative} 缺少接入片段：{fragment!r}")
    return len(CONSTANT_FRAGMENTS) + len(EXCEPTION_FRAGMENTS) + len(ANTHROPIC_FRAGMENTS) + len(OPENAI_FRAGMENTS)


def _behavior_checks() -> int:
    count = 0

    # 1. 真实退化：同一短片段重复且累计超 4 KiB → 抛异常，且能被父类捕获。
    guard = ToolArgumentRepetitionGuard()
    raised = False
    try:
        for _ in range(70):
            guard.account(0, "c" * 70)
    except OutputBudgetExceeded:
        raised = True
    if not raised:
        raise ValueError("退化片段未触发")
    count += 1

    # 2. 正常 JSON（键值各异）累计超 4 KiB 也不触发。
    guard = ToolArgumentRepetitionGuard()
    for i in range(200):
        guard.account(0, '{"key%d": "value%d", "n": [1,2,3]}' % (i, i))
    count += 1

    # 3. 累计不足 4 KiB 的退化片段不触发（保守，避免误杀短参数）。
    guard = ToolArgumentRepetitionGuard()
    for _ in range(3):
        guard.account(0, "b" * 70)
    count += 1

    # 4. 按块隔离：块 0 退化不影响块 1。
    guard = ToolArgumentRepetitionGuard()
    try:
        for _ in range(70):
            guard.account(0, "d" * 70)
    except ToolArgumentRepetitionExceeded:
        pass
    # 块 0 已退化；块 1 的正常内容不受影响、不抛。
    guard.account(1, '{"e": 1}')
    # 块 1 再退化应独立触发（证明按块计数独立）。
    block1_raised = False
    try:
        for _ in range(70):
            guard.account(1, "g" * 70)
    except ToolArgumentRepetitionExceeded:
        block1_raised = True
    if not block1_raised:
        raise ValueError("块 1 独立退化未触发")
    count += 1

    # 5. 幂等：块一旦退化，后续调用始终抛。
    guard = ToolArgumentRepetitionGuard()
    first_raised = False
    try:
        for _ in range(70):
            guard.account(0, "f" * 70)
    except ToolArgumentRepetitionExceeded:
        first_raised = True
    second_raised = False
    try:
        guard.account(0, "normal fragment")
    except ToolArgumentRepetitionExceeded:
        second_raised = True
    if not (first_raised and second_raised):
        raise ValueError("幂等语义不符")
    count += 1

    # 6. 片段内自重复阈值边界：恰好 min_in_fragment 次触发，少一次不触发。
    unit = "z"
    if not ToolArgumentRepetitionGuard._fragment_is_degenerate(unit * TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT, 64, 16):
        raise ValueError("恰好阈值次未触发")
    if ToolArgumentRepetitionGuard._fragment_is_degenerate(unit * (TOOL_ARGUMENT_REPEAT_MIN_IN_FRAGMENT - 1), 64, 16):
        raise ValueError("不足阈值次误触发")
    count += 2

    # 7. 继承关系：退化异常是 OutputBudgetExceeded 子类。
    if not issubclass(ToolArgumentRepetitionExceeded, OutputBudgetExceeded):
        raise ValueError("退化异常未继承自 OutputBudgetExceeded")
    count += 1

    return count


def main() -> int:
    try:
        structural = _static_checks()
        behavioral = _behavior_checks()
    except (OSError, SyntaxError, ValueError) as error:
        print(f"工具参数重复退化守卫核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工具参数重复退化守卫一致：{structural} 项结构、{behavioral} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
