#!/usr/bin/env python3
"""核对用量 CSV 导出的公式防护、RFC 4180 转义、未知字段与按码点截断语义。

用量弹窗的「复制 CSV」会把已经加载的用量写进剪贴板，通常粘贴到电子表格。
单元格必须以单引号压制会被当成公式的前缀，含分隔符或换行时按 RFC 4180
加引号并翻倍内部双引号；没有已验证请求时不能把未知写成 0，费用没有价目
来源不输出。这里固定这些安全与格式契约，并直接运行真实 `usageClip()`，
确认 emoji 等补充平面字符按 Unicode 码点而非 UTF-16 码元计算 40 字符上限。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPORT = "apps/desktop/src/renderer/src/data/usageReport.ts"
CONTEXT_PANEL = "apps/desktop/src/renderer/src/components/ContextPanel.tsx"
SHARED = "packages/shared/src/index.ts"
TIME_FORMAT = "apps/desktop/src/renderer/src/data/timeFormat.ts"
TURN_TIMING = "apps/desktop/src/renderer/src/data/turnTiming.ts"

EXPECTED_BEHAVIORS = 13

NODE_SCRIPT = """\
import { usageClip } from "./usageReport.ts";

let passed = 0;
function expect(label: string, actual: unknown, expected: unknown): void {
  if (actual !== expected) {
    console.error(
      `FAIL ${label}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
    );
    process.exit(1);
  }
  passed += 1;
}

const emoji = "\\u{1F600}";
expect("空内容回退", usageClip("", "fallback"), "fallback");
expect("未提供回退", usageClip(undefined, "fallback"), "fallback");
expect("空白回退", usageClip(" \\n\\t ", "fallback"), "fallback");
expect("折叠空白", usageClip("  a\\n\\tb   c  ", "fallback"), "a b c");
expect("40 ASCII 保留", usageClip("a".repeat(40), "fallback"), "a".repeat(40));
expect("41 ASCII 截断", usageClip("a".repeat(41), "fallback"), "a".repeat(40) + "…");
expect("21 emoji 保留", usageClip(emoji.repeat(21), "fallback"), emoji.repeat(21));
expect("40 emoji 保留", usageClip(emoji.repeat(40), "fallback"), emoji.repeat(40));
expect("41 emoji 截断", usageClip(emoji.repeat(41), "fallback"), emoji.repeat(40) + "…");
expect(
  "混合 40 码点保留",
  usageClip(emoji.repeat(20) + "a".repeat(20), "fallback"),
  emoji.repeat(20) + "a".repeat(20),
);
expect(
  "混合 41 码点截断",
  usageClip(emoji.repeat(20) + "a".repeat(21), "fallback"),
  emoji.repeat(20) + "a".repeat(20) + "…",
);
const cutAtAstral = usageClip("a".repeat(39) + emoji + "x", "fallback");
expect("在补充平面边界前截断", cutAtAstral, "a".repeat(39) + emoji + "…");
expect(
  "结果无孤立代理",
  /[\\uD800-\\uDBFF](?![\\uDC00-\\uDFFF])|(?<![\\uD800-\\uDBFF])[\\uDC00-\\uDFFF]/.test(cutAtAstral),
  false,
);
console.log(`PASS ${passed}`);
"""

FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    "export const USAGE_REASONS: Record<string, string> = {",
    'missing: "未上报用量", invalidType: "字段类型错误", negative: "含负数", outOfRange: "超出合理范围",',
    'inconsistent: "字段互相矛盾", zero: "全部为零", unknownProvider: "未知 provider",',
    "export const USAGE_JOB_REASONS: Record<string, string> = {",
    'threshold: "触达阈值", budget: "预算不足", overflow: "上下文溢出",',
    'if (job.kind === "branchSummary") return "分支摘要";',
    'if (job.kind === "compaction") return job.reason ? "自动压缩" : "手动压缩";',
    'return job.origin === "user" ? "用户摘要" : job.origin === "model" ? "模型摘要" : "摘要任务";',
    "return bucket.unreportedRequests ?? 0;",
    "return bucket.verifiedRequests === 0 || value === null ? null : value;",
    "const known = Object.prototype.hasOwnProperty.call(USAGE_REASONS, reason) ? USAGE_REASONS[reason] : undefined;",
    "return known ?? reason;",
    "const USAGE_CLIP_LIMIT = 40;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    'const value = (text ?? "").replace(/\\s+/g, " ").trim();',
    "if (!value) return fallback;",
    "return codePointLength(value) > USAGE_CLIP_LIMIT ? `${sliceCodePoints(value, USAGE_CLIP_LIMIT)}…` : value;",
    "export const USAGE_CSV_COLUMNS = [",
    '"类别", "回合", "说明", "模型", "provider", "请求", "计入请求", "未计入请求", "未上报请求",',
    '"输入", "未缓存输入", "缓存读取", "缓存写入", "输出", "推理", "未计入原因",',
    "] as const;",
    "const FORMULA_PREFIX = /^[=+\\-@\\t\\r]/;",
    'if (value === null || value === "") return "";',
    "const text = String(value);",
    "const safe = FORMULA_PREFIX.test(text) ? `'${text}` : text;",
    'return /[",\\r\\n]/.test(safe) ? `"${safe.replace(/"/g, \'""\')}"` : safe;',
    "const emptyRow = (): Cell[] => Array.from({ length: USAGE_CSV_COLUMNS.length }, () => null);",
    "cells[0] = category;",
    "cells[2] = note;",
    "const reasonText = usageReasonEntries(bucket).map(({ label, count }) => `${label} ${formatCount(count)} 次`).join(\"、\");",
    "const jobs = data.summaryJobs ?? [];",
    "const timing = turnTimingLabel(turn);",
    'const note = [usageClip(context.inputOf(turn.turnId), turn.turnId), timing ?? ""].filter(Boolean).join(" · ");',
    'note: data.view === "branch" ? "当前分支（只统计当前分支上的回合）" : "全部记录（包含已切离分支上的回合）",',
    "const total = data.summaryJobCount ?? jobs.length;",
)

ORDERED = (
    # 摘要任务明细说明列的组成顺序：来源、原因、当前生效、覆盖回合，空段不输出。
    (
        "usageJobSource(job),",
        "job.reason ? USAGE_JOB_REASONS[job.reason] ?? job.reason : \"\",",
        'job.active ? "当前生效" : "",',
        'job.throughTurnId && job.throughTurnId !== job.turnId ? `摘要至 ${context.turnLabel(job.throughTurnId)}` : "",',
        '.filter(Boolean).join(" · ") || job.jobId;',
    ),
    # 合计行字段顺序必须与表头一致。
    (
        "options.category,",
        'options.turn ?? "",',
        'options.note ?? "",',
        '(options.models ?? []).join("、"),',
        '(options.providers ?? []).join("、"),',
        "bucket.requests,",
        "bucket.verifiedRequests,",
        "bucket.unverifiedRequests,",
        "usageUnreported(bucket),",
        "usageAmount(bucket, bucket.promptTokens),",
        "usageAmount(bucket, bucket.uncachedInputTokens),",
        "usageAmount(bucket, bucket.cacheReadTokens),",
        "usageAmount(bucket, bucket.cacheWriteTokens),",
        "usageAmount(bucket, bucket.outputTokens),",
        "usageAmount(bucket, bucket.reasoningTokens),",
        "reasonText,",
    ),
    # 行序：合计、缓存未命中、摘要任务、明细、每回合，最后是两类截断说明。
    (
        "rows.push(bucketRow(data.totals, {",
        "if (data.cacheWaste) {",
        'rows.push(noteRow("缓存未命中", `未命中 ${formatCount(data.cacheWaste.missedTokens)} token（${formatCount(data.cacheWaste.missCount)} 次）`));',
        "if (data.cacheWaste?.compaction) {",
        'rows.push(noteRow("压缩前后", `压缩 ${formatCount(compaction.count)} 次；输入 ${formatCount(compaction.beforePromptTokens)} → ${formatCount(compaction.afterPromptTokens)} token，缓存读取 ${formatCount(compaction.beforeCacheReadTokens)} → ${formatCount(compaction.afterCacheReadTokens)} token`));',
        "if (data.summaryTasks.requests > 0) {",
        'rows.push(bucketRow(data.summaryTasks, { category: "摘要任务合计"',
        "for (const job of jobs) {",
        "rows.push(bucketRow(job, {",
        "for (const turn of data.turns) {",
        "rows.push(bucketRow(turn, {",
        "if (data.truncated) {",
        'rows.push(noteRow("说明", `每回合用量仅包含前 ${formatCount(data.turns.length)} 个，共 ${formatCount(data.turnCount)} 个有记录的回合`));',
        "if (data.summaryJobsTruncated) {",
        'rows.push(noteRow("说明", `摘要任务明细仅包含最近 ${formatCount(jobs.length)} 个，共 ${formatCount(total)} 个`));',
        'const lines = [USAGE_CSV_COLUMNS.join(","), ...rows.map(row => row.map(cell).join(","))];',
        'return lines.join("\\r\\n") + "\\r\\n";',
    ),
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


# 会话上下文面板与用量弹窗展示同一个压缩触发原因，必须用同一套词。
CONTEXT_PANEL_FRAGMENTS = (
    "const COMPACTION_REASONS: Record<string, string> = {",
    'threshold: "触达阈值", budget: "预算不足", overflow: "上下文溢出",',
    "{COMPACTION_REASONS[job.reason] ?? job.reason}",
)


def _rewrite(
    source: str, replacements: tuple[tuple[str, str], ...], label: str
) -> str:
    rewritten = source
    for before, after in replacements:
        if before not in rewritten:
            raise ValueError(f"{label} 的导入已变化：{before}")
        rewritten = rewritten.replace(before, after)
    return rewritten


def _check_behaviors() -> int:
    usage_report = _rewrite(
        _read(REPORT),
        (
            ('from "@boss-harness/shared"', 'from "./shared.ts"'),
            ('from "./turnTiming"', 'from "./turnTiming.ts"'),
        ),
        REPORT,
    )
    turn_timing = _rewrite(
        _read(TURN_TIMING),
        (
            ('from "@boss-harness/shared"', 'from "./shared.ts"'),
            ('from "./timeFormat"', 'from "./timeFormat.ts"'),
        ),
        TURN_TIMING,
    )
    time_format = _rewrite(
        _read(TIME_FORMAT),
        (('from "@boss-harness/shared"', 'from "./shared.ts"'),),
        TIME_FORMAT,
    )
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        (folder / "usageReport.ts").write_text(usage_report, encoding="utf-8")
        (folder / "turnTiming.ts").write_text(turn_timing, encoding="utf-8")
        (folder / "timeFormat.ts").write_text(time_format, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("用量说明截断行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"用量说明截断行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def check_usage_report() -> tuple[int, int]:
    report = _read(REPORT)
    checked = 0
    checked += _expect(FRAGMENTS, report, REPORT)
    checked += _expect(CONTEXT_PANEL_FRAGMENTS, _read(CONTEXT_PANEL), CONTEXT_PANEL)
    for group in ORDERED:
        checked += _ordered(group, report, REPORT)
    # 反向断言：公式前缀只认一份正则；单元格不得直接返回原文；原因键不得绕过自有属性检查；
    # 用量说明不得退回 UTF-16 截断；费用没有价目来源，不得出现在表头。
    if report.count("FORMULA_PREFIX") != 2:
        raise ValueError(f"{REPORT} 的 FORMULA_PREFIX 只能声明一次并在 cell 中判断一次")
    checked += 1
    if "return String(value)" in report:
        raise ValueError(f"{REPORT} 的单元格必须经过公式前缀与 RFC 4180 转义，不得直接返回原文")
    checked += 1
    if re.search(r"USAGE_REASONS\[reason\]\s*\?\?\s*reason", report):
        raise ValueError(f"{REPORT} 的原因键必须先用 hasOwnProperty 判定，不得直接读取原型链")
    checked += 1
    if "safeSlice" in report or "value.length" in report:
        raise ValueError(f"{REPORT} 的用量说明必须按 Unicode 码点截断，不得按 UTF-16 长度或偏移")
    checked += 1
    if report.count("USAGE_CLIP_LIMIT") != 3:
        raise ValueError(f"{REPORT} 的 USAGE_CLIP_LIMIT 只能声明一次，并同时用于判断与截断")
    checked += 1
    columns = re.search(r"USAGE_CSV_COLUMNS = \[(.*?)\] as const;", report, re.DOTALL)
    if not columns:
        raise ValueError(f"{REPORT} 缺少 USAGE_CSV_COLUMNS 定义")
    checked += 1
    if "费用" in columns.group(1) or "cost" in columns.group(1).lower():
        raise ValueError(f"{REPORT} 不输出费用列：没有价目来源")
    checked += 1
    return checked, _check_behaviors()


def main() -> int:
    try:
        structure, behavior = check_usage_report()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"用量 CSV 核对失败，{error}", file=sys.stderr)
        return 2
    print(f"用量 CSV 一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
