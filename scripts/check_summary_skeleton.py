#!/usr/bin/env python3
"""核对压缩摘要的固定四节骨架、硬事实回收与显式上限。

`summary.py` 在摘要收口处把模型文本规范为 `Active work` / `Constraints` /
`Decisions` / `Context` 四节（空节写 `None`），从上一版摘要确定性回收丢失的
标识符与引号逐字值，并用同标签更新行豁免误判；关键节行数超限时写入显式截断
标记，规范化总长超限时以 `SummaryLimitExceeded` 拒绝。检查固定源码与接线片段，
并用纯函数对照行为验证骨架顺序、占位、回收、豁免、幂等与上限处置；与既有
`summary_is_degenerate` 互补但不重复判定。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/summary.py"
APPLICATION = "harness/src/boss_harness/application.py"
CONTEXT = "harness/src/boss_harness/context.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
USER_GUIDE = "docs/USER_GUIDE.md"

sys.path.insert(0, str(ROOT / "harness/src"))
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402
from boss_harness.summary import (  # noqa: E402
    SUMMARY_HARD_FACT_MAX_LINES,
    SUMMARY_MAX_CHARACTERS,
    SUMMARY_SECTION_LINE_LIMITS,
    SUMMARY_SECTION_PLACEHOLDER,
    SUMMARY_SECTIONS,
    SummaryLimitExceeded,
    SummarySkeletonError,
    canonicalize_summary,
    enforce_summary_limits,
    extract_hard_facts,
    finalize_compaction_summary,
    recover_hard_facts,
    summary_is_degenerate,
)

FRAGMENTS = (
    'SUMMARY_SECTIONS = ("Active work", "Constraints", "Decisions", "Context")',
    'SUMMARY_SECTION_PLACEHOLDER = "None"',
    '    "Active work": 12,',
    '    "Constraints": 8,',
    '    "Decisions": 8,',
    '    "Context": 12,',
    "SUMMARY_HARD_FACT_MAX_LINES = 8",
    "SUMMARY_MAX_CHARACTERS = 12_000",
    "class SummaryLimitExceeded(ValueError):",
    "class SummarySkeletonError(ValueError):",
    "class SummaryHardFact:",
    "def canonicalize_summary(text: str) -> str:",
    "def extract_hard_facts(summary: str) -> tuple[SummaryHardFact, ...]:",
    "def recover_hard_facts(new_summary: str, previous_summary: str, *,",
    "def enforce_summary_limits(summary: str, *,",
    'def finalize_compaction_summary(summary: str, previous_summary: str = "", *,',
    "SUMMARY_SKELETON_INSTRUCTION = (",
    "finalize_compaction_summary(",
    "except SummaryLimitExceeded as exc:",
    'raise _CompactionFailure("COMPACTION_TOO_LARGE", str(exc)) from None',
    "except SummarySkeletonError as exc:",
    'raise _CompactionFailure("COMPACTION_SUMMARY_DEGENERATE", str(exc)) from None',
    "self.context.current_checkpoint_summary(thread_id)",
    "+ SUMMARY_SKELETON_INSTRUCTION)",
    "def current_checkpoint_summary(self, thread_id: str) -> str:",
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "固定四节骨架"),
    (TECHNICAL_REFERENCE, "同标签更新行"),
    (TECHNICAL_REFERENCE, "COMPACTION_TOO_LARGE"),
    (USER_GUIDE, "摘要输出统一整理为 `Active work`、`Constraints`、`Decisions`、`Context` 四节"),
    (USER_GUIDE, "总长度超过 12 000 字符或本次预算时以 `COMPACTION_TOO_LARGE` 拒绝"),
)
EMPTY_SKELETON = (
    "## Active work\nNone\n\n"
    "## Constraints\nNone\n\n"
    "## Decisions\nNone\n\n"
    "## Context\nNone"
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"摘要骨架行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_raises(error_type, callback, label: str, contains: str = "") -> int:
    try:
        callback()
    except error_type as error:
        if contains and contains not in str(error):
            raise ValueError(
                f"摘要骨架行为变化 {label}：错误缺少 {contains!r}，实际 {str(error)!r}"
            ) from None
        return 1
    except Exception as error:
        raise ValueError(
            f"摘要骨架行为变化 {label}：期望 {error_type.__name__}，实际 {type(error).__name__}"
        ) from None
    raise ValueError(f"摘要骨架行为变化 {label}：未抛出 {error_type.__name__}")


def _structure_checks() -> int:
    module = _read(MODULE)
    application = _read(APPLICATION)
    context = _read(CONTEXT)
    missing = [fragment for fragment in FRAGMENTS if fragment not in module + application + context]
    if missing:
        raise ValueError(f"摘要骨架结构缺少：{'、'.join(missing)}")
    for relative, fragment in DOC_FRAGMENTS:
        if fragment not in _read(relative):
            raise ValueError(f"{relative} 缺少摘要骨架说明：{fragment}")
    return len(FRAGMENTS) + len(DOC_FRAGMENTS)


def _behavior_checks() -> int:
    checked = 0
    checked += _expect(
        SUMMARY_SECTIONS,
        ("Active work", "Constraints", "Decisions", "Context"),
        "固定分节集合与顺序",
    )
    checked += _expect(SUMMARY_SECTION_PLACEHOLDER, "None", "空节占位")
    checked += _expect(
        SUMMARY_SECTION_LINE_LIMITS,
        {"Active work": 12, "Constraints": 8, "Decisions": 8, "Context": 12},
        "关键节硬行数上限",
    )
    checked += _expect(SUMMARY_HARD_FACT_MAX_LINES, 8, "硬事实回收行数上限")
    checked += _expect(SUMMARY_MAX_CHARACTERS, 12_000, "摘要总长硬上限")

    raw = (
        "## Context\n- 候选人：张三\n\n"
        "## Decisions\n- 推进面试\n\n"
        "## Constraints\n- 仅周一\n\n"
        "## Active work\n- 筛选简历"
    )
    canonical = canonicalize_summary(raw)
    expected = (
        "## Active work\n- 筛选简历\n\n"
        "## Constraints\n- 仅周一\n\n"
        "## Decisions\n- 推进面试\n\n"
        "## Context\n- 候选人：张三"
    )
    checked += _expect(canonical, expected, "重排固定分节并保留内容")
    checked += _expect(
        [line for line in canonical.splitlines() if line.startswith("## ")],
        ["## Active work", "## Constraints", "## Decisions", "## Context"],
        "输出标题集合固定",
    )
    checked += _expect(canonicalize_summary(canonical), canonical, "规范化幂等")
    checked += _expect(
        canonicalize_summary("## Active work\n筛选"),
        "## Active work\n筛选\n\n## Constraints\nNone\n\n"
        "## Decisions\nNone\n\n## Context\nNone",
        "缺失分节写入占位",
    )
    checked += _expect(
        canonicalize_summary("用户确认岗位"),
        "## Active work\n用户确认岗位\n\n## Constraints\nNone\n\n"
        "## Decisions\nNone\n\n## Context\nNone",
        "无标题正文归入当前工作",
    )
    checked += _expect(
        canonicalize_summary("## Active work\n- None\n## 约束\n- 目标：上海\n## 其他\n补充\n## 上下文\n背景"),
        "## Active work\nNone\n\n## Constraints\n- 目标：上海\n补充\n\n"
        "## Decisions\nNone\n\n## Context\n背景",
        "中文别名、占位列表与未知标题归一",
    )

    previous = canonicalize_summary(
        "## Active work\n- 目标：上海；候选人标识 cand_1001\n\n"
        "## Constraints\n- 用户原话：“只考虑双休岗位”\n\n"
        "## Decisions\n- 采用方案：plan_alpha\n\n"
        "## Context\n- 文件：harness/src/boss_harness/summary.py\n"
        "- 工具：boss_hr_greet\n"
        "- 链接：https://example.test/jobs?id=42\n"
    )
    facts = extract_hard_facts(previous)
    values = [fact.value for fact in facts]
    for token in ("cand_1001", "“只考虑双休岗位”", "plan_alpha",
                  "harness/src/boss_harness/summary.py", "boss_hr_greet",
                  "https://example.test/jobs?id=42"):
        checked += _expect(token in values, True, f"提取硬事实 {token}")
    labels = {fact.value: fact.label for fact in facts}
    checked += _expect(labels["cand_1001"], "目标", "硬事实保留行标签")
    checked += _expect(labels["“只考虑双休岗位”"], "用户原话", "引号值保留行标签")
    checked += _expect(extract_hard_facts("## Context\n- 结果：n/a"), (), "排除无意义占位标识")
    checked += _expect(
        [fact.value for fact in extract_hard_facts("## Context\n- 文件：summary.py.")],
        ["summary.py"],
        "句末标点不吞掉文件标识符",
    )
    checked += _expect(
        len([fact for fact in extract_hard_facts("## Context\n- 工具：boss_hr_greet 与 boss_hr_greet")
             if fact.value == "boss_hr_greet"]),
        1,
        "同事实去重",
    )

    new_summary = canonicalize_summary("## Active work\n已筛选 3 人")
    recovered = recover_hard_facts(new_summary, previous)
    for token in ("cand_1001", "“只考虑双休岗位”", "plan_alpha",
                  "harness/src/boss_harness/summary.py", "boss_hr_greet",
                  "https://example.test/jobs?id=42"):
        checked += _expect(token in recovered, True, f"丢失硬事实回收 {token}")
    checked += _expect(
        "## Decisions\n- 保留事实（采用方案）：plan_alpha" in recovered,
        True,
        "硬事实按原分节回收",
    )
    checked += _expect(
        "## Constraints\n- 保留事实（用户原话）：“只考虑双休岗位”" in recovered,
        True,
        "引号逐字值回收保留引号",
    )
    checked += _expect(recover_hard_facts(new_summary, previous), recovered, "硬事实回收纯函数稳定")
    checked += _expect(recover_hard_facts(recovered, previous), recovered, "硬事实回收幂等")
    checked += _expect(recover_hard_facts(new_summary, ""), new_summary, "无上一版摘要保持原文")

    updated = canonicalize_summary(
        "## Active work\n已筛选 3 人\n\n"
        "## Constraints\n- 用户原话：“已改为仅考虑附近岗位”"
    )
    exempted = recover_hard_facts(updated, previous)
    checked += _expect(
        "只考虑双休岗位" in exempted,
        False,
        "同标签更新行豁免旧引号值",
    )
    checked += _expect("cand_1001" in exempted, True, "同标签豁免不影响其他标签事实")
    present = canonicalize_summary(
        "## Active work\n已筛选 cand_1001\n\n## Context\n- 工具：boss_hr_greet"
    )
    deduplicated = recover_hard_facts(present, previous)
    checked += _expect(deduplicated.count("cand_1001"), 1, "新摘要已有事实不重复回收")
    checked += _expect(deduplicated.count("boss_hr_greet"), 1, "新摘要已有工具不重复回收")
    sentence_present = canonicalize_summary("## Context\n- 文件：summary.py.")
    checked += _expect(
        recover_hard_facts(sentence_present, previous).count("summary.py"),
        1,
        "句末标点已含事实不重复回收",
    )

    many_previous = canonicalize_summary(
        "## Context\n" + "\n".join(f"- 文件：file_{index}.py" for index in range(1, 6))
    )
    limited_recovery = recover_hard_facts(
        canonicalize_summary("## Active work\n已继续"), many_previous, max_facts=3
    )
    checked += _expect(limited_recovery.count("保留事实（文件）"), 2, "硬事实回收受行数上限约束")
    checked += _expect(
        "另有 3 项因行数上限未回收" in limited_recovery,
        True,
        "硬事实回收超限显式标记",
    )
    checked += _expect_raises(
        ValueError,
        lambda: recover_hard_facts(new_summary, previous, max_facts=0),
        "硬事实上限非法拒绝",
        "正整数",
    )

    long_section = canonicalize_summary(
        "## Constraints\n" + "\n".join(f"- 约束{index}" for index in range(10))
    )
    limited = enforce_summary_limits(long_section)
    constraint_body = limited.split("## Constraints\n", 1)[1].split("\n\n## Decisions", 1)[0]
    constraint_lines = constraint_body.splitlines()
    checked += _expect(len(constraint_lines), 8, "Constraints 硬行数上限")
    checked += _expect(
        constraint_lines[-1],
        "- （本节已截断：原有 10 行，保留 7 行）",
        "行数截断显式标记",
    )
    checked += _expect("约束9" in limited, False, "截断行不静默保留")
    checked += _expect(enforce_summary_limits(limited), limited, "行数截断幂等")
    big = canonicalize_summary("## Context\n" + "\n".join("x" * 1_500 for _ in range(10)))
    checked += _expect_raises(
        SummaryLimitExceeded,
        lambda: enforce_summary_limits(big),
        "总长度硬上限拒绝",
        "超过硬上限",
    )
    checked += _expect_raises(
        SummaryLimitExceeded,
        lambda: enforce_summary_limits(big, character_limit=100_000),
        "调用方不能放宽总长硬上限",
        "12000",
    )
    checked += _expect_raises(
        SummaryLimitExceeded,
        lambda: enforce_summary_limits(canonical, character_limit=20),
        "本次预算更严时拒绝",
        "20",
    )
    checked += _expect_raises(
        ValueError,
        lambda: enforce_summary_limits(canonical, character_limit=0),
        "非法字符上限拒绝",
        "正整数",
    )

    finalized = finalize_compaction_summary("用户已确认岗位，等待候选人回复。")
    checked += _expect(
        finalized,
        canonicalize_summary("用户已确认岗位，等待候选人回复。"),
        "收口生成固定骨架",
    )
    checked += _expect(finalize_compaction_summary(finalized), finalized, "收口幂等")
    checked += _expect(
        summary_is_degenerate(EMPTY_SKELETON),
        False,
        "退化判定不重复承担骨架空节校验",
    )
    checked += _expect_raises(
        SummarySkeletonError,
        lambda: finalize_compaction_summary(EMPTY_SKELETON),
        "全空骨架显式拒绝",
        "全部为空",
    )
    checked += _expect(summary_is_degenerate("## 会话摘要\nNone"), True, "既有退化判定保留")
    checked += _expect_raises(
        SummarySkeletonError,
        lambda: finalize_compaction_summary("## 会话摘要\nNone"),
        "退化占位同样无法通过骨架校验",
        "全部为空",
    )
    finalized_with_facts = finalize_compaction_summary(
        "## Active work\n继续推进", previous
    )
    checked += _expect("cand_1001" in finalized_with_facts, True, "收口接线硬事实回收")
    checked += _expect(
        finalized_with_facts.startswith("## Active work\n继续推进"),
        True,
        "收口保留新摘要正文",
    )
    checked += _expect_raises(
        SummaryLimitExceeded,
        lambda: finalize_compaction_summary("## Context\n" + "\n".join("y" * 1_500 for _ in range(10))),
        "收口拒绝总长超限",
        "超过硬上限",
    )
    return checked


def check_summary_skeleton() -> tuple[int, int]:
    structure = _structure_checks()
    behavior = _behavior_checks()
    require_documented_counts(
        _read(TECHNICAL_REFERENCE), TECHNICAL_REFERENCE,
        "check_summary_skeleton.py", structure, behavior,
    )
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_summary_skeleton()
    except (ValueError, OSError) as error:
        print(f"摘要固定骨架核对失败，{error}", file=sys.stderr)
        return 2
    print(f"摘要固定骨架一致：共 {structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
