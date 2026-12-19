#!/usr/bin/env python3
"""核对上下文回执的必填字段与可选展示收敛。

`contextRead.ts` 直接决定上下文面板能否渲染：会话归属必须与请求一致，其余预算
计数必须是非负安全整数，`inputBudget` 接受任意安全整数（含 0 与负数，小窗口扣除
输出预留与安全余量后容量不足时内核会返回非正预算），方法 / 来源 / 模型 / 供应商
与三个布尔标记必须齐全；`usage` 与 `checkpoint` 只接受记录或 `null`。可选字段
缺失时省略，`null` 语义保留；摘要任务的记录字段复制后透传，引用沿用
`contextJob.ts` 的严格校验；分支摘要只保留数组形状。系统提示词按 64 节上限、
逐项过滤非法分节；问题清单逐项过滤并截断 20 条，总数不能少于可见条数，否则两者
都丢弃；工作区说明严格校验路径、状态、字节与上限。字符串上限按 Unicode 码点
计数，与内核 Python `len()` 一致。这里在临时目录复制 `contextRead.ts` /
`contextJob.ts` 并改写导入，用 Node 逐项核对 ASCII、emoji 与混合文本的码点边界，
以及负 / 零 / 安全整数边界 `inputBudget` 与畸形输入的拒绝。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
READ = "apps/desktop/src/renderer/src/data/contextRead.ts"
JOB = "apps/desktop/src/renderer/src/data/contextJob.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

READ_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const ID_LIMIT = 200;",
    "const TEXT_LIMIT = 4096;",
    "const MAX_SECTIONS = 64;",
    "const MAX_ISSUES = 20;",
    'const REQUEST_SOURCES: ReadonlySet<string> = new Set(["active", "preview", "default"]);',
    'const INSTRUCTION_STATUSES: ReadonlySet<string> = new Set(["loaded", "empty", "too_large", "unreadable"]);',
    "const CORE_COUNTS = [",
    '"estimatedInputTokens", "contextWindow", "outputReserve",',
    '"messageCount", "requestedOutputTokens", "modelMaxOutputTokens",',
    'const CORE_TEXTS = ["estimateMethod", "capabilitySource", "model", "provider"] as const;',
    'const CORE_FLAGS = ["capacityIsEstimate", "withinBudget", "usageApplied"] as const;',
    "const isSafeInteger = (value: unknown): value is number =>",
    'typeof value === "number" && Number.isSafeInteger(value);',
    "const isCount = (value: unknown): value is number => isSafeInteger(value) && value >= 0;",
    "const isText = (value: unknown, limit: number): value is string =>",
    'typeof value === "string" && codePointLength(value) <= limit;',
    "const plainRecord = (value: unknown): Record<string, unknown> | null =>",
    'value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;',
    'throw new Error("上下文预算回执无法识别");',
    "function optionalId(value: unknown): string | undefined {",
    "if (typeof value !== \"string\") return undefined;",
    "const length = codePointLength(value);",
    "return length > 0 && length <= ID_LIMIT ? value : undefined;",
    "function optionalNullableText(value: unknown, limit: number, allowEmpty = false): string | null | undefined {",
    "if (value === null) return null;",
    "if (typeof value !== \"string\") return undefined;",
    "const length = codePointLength(value);",
    "return length <= limit && (allowEmpty || length > 0) ? value : undefined;",
    "function workspaceInstructionsOf(value: unknown): WorkspaceInstructionsState | null | undefined {",
    "if (typeof raw.path !== \"string\") return undefined;",
    "const pathLength = codePointLength(raw.path);",
    "if (pathLength === 0 || pathLength > TEXT_LIMIT) return undefined;",
    "if (typeof raw.status !== \"string\" || !INSTRUCTION_STATUSES.has(raw.status)) return undefined;",
    "if (raw.bytes !== null && !isCount(raw.bytes)) return undefined;",
    "if (!isCount(raw.limitBytes)) return undefined;",
    "function systemPromptOf(value: unknown): SystemPromptInfo | undefined {",
    "if (!raw || !isCount(raw.bytes)) return undefined;",
    "if (raw.sections === undefined) return { bytes: raw.bytes };",
    "if (!Array.isArray(raw.sections) || raw.sections.length > MAX_SECTIONS) return undefined;",
    'if (typeof section.id !== "string") continue;',
    "const idLength = codePointLength(section.id);",
    "if (idLength === 0 || idLength > ID_LIMIT) continue;",
    "if (!isText(section.title, TEXT_LIMIT) || !isCount(section.bytes)) continue;",
    "function issuesOf(value: unknown): ContextBranchSummaryIssue[] | undefined {",
    'if (typeof issue.entryId !== "string" || codePointLength(issue.entryId) > ID_LIMIT) continue;',
    'if (typeof issue.reason !== "string") continue;',
    "const reasonLength = codePointLength(issue.reason);",
    "if (reasonLength === 0 || reasonLength > TEXT_LIMIT) continue;",
    "return issues.slice(0, MAX_ISSUES);",
    "export function contextReadOf(value: unknown, expectedThreadId: string): ContextReadResponse {",
    "if (typeof raw.threadId !== \"string\" || raw.threadId !== expectedThreadId) invalid();",
    "const threadIdLength = codePointLength(raw.threadId);",
    "if (threadIdLength === 0 || threadIdLength > ID_LIMIT) invalid();",
    'if (typeof raw.requestSource !== "string" || !REQUEST_SOURCES.has(raw.requestSource)) invalid();',
    "for (const key of CORE_COUNTS) if (!isCount(raw[key])) invalid();",
    "if (!isSafeInteger(raw.inputBudget)) invalid();",
    "if (raw.usage !== null && !plainRecord(raw.usage)) invalid();",
    "if (raw.checkpoint !== null && !plainRecord(raw.checkpoint)) invalid();",
    "if (raw.summaryUsage === null) result.summaryUsage = null;",
    "else if (plainRecord(raw.summaryUsage)) result.summaryUsage = { ...raw.summaryUsage as Record<string, unknown> };",
    'else if (plainRecord(raw.lastBudget)) result.lastBudget = { ...raw.lastBudget as Record<string, unknown> } as unknown as ContextReadResponse["lastBudget"];',
    'if (typeof checkpointIssue === "string" && codePointLength(checkpointIssue) <= TEXT_LIMIT) result.checkpointIssue = checkpointIssue;',
    "if (Array.isArray(raw.branchSummaries)) result.branchSummaries = raw.branchSummaries as ContextReadResponse[\"branchSummaries\"];",
    "if (issueTotal === undefined) {",
    "} else if (isCount(issueTotal) && issueTotal >= issues.length) {",
    "} else if (isCount(issueTotal)) {",
    "const instructions = workspaceInstructionsOf(raw.workspaceInstructions);",
    "const systemPrompt = systemPromptOf(raw.systemPromptInfo);",
    "return result;",
)

UTF16_BOUND_FRAGMENTS = (
    "value.length > 0 && value.length <= ID_LIMIT",
    "value.length > limit",
    "raw.path.length",
    "section.id.length",
    "issue.entryId.length",
    "issue.reason.length",
    "raw.threadId.length",
    "checkpointIssue.length",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { contextReadOf } = await import(pathToFileURL(process.argv[1]).href);
const core = {
  threadId: "t1", requestSource: "active",
  estimatedInputTokens: 100, estimateMethod: "heuristic", contextWindow: 200000,
  outputReserve: 1000, inputBudget: 199000, messageCount: 5,
  requestedOutputTokens: 2000, modelMaxOutputTokens: 8000,
  capabilitySource: "provider", capacityIsEstimate: true, withinBudget: false,
  model: "m", provider: "p", usageApplied: true,
  usage: null, checkpoint: null,
};
const read = (over = {}, expected = "t1") => contextReadOf({ ...core, ...over }, expected);
const thrown = (fn) => { try { fn(); return "ok"; } catch (error) { return error.message; } };
const attempted = (fn) => { try { return fn(); } catch (error) { return error.message; } };
const shape = (value) => value === undefined ? "missing" : [[...value].length, value.length];
const fieldShape = (value, key) => key in value ? shape(value[key]) : "missing";
const results = {
  core: [
    (() => {
      const value = read();
      return [Object.keys(value).length, value.threadId, value.requestSource, value.usage, value.checkpoint];
    })(),
    [
      thrown(() => read({}, "t2")),
      thrown(() => read({ threadId: "" })),
      thrown(() => read({ threadId: "x".repeat(201) })),
      thrown(() => contextReadOf(null, "t1")),
      thrown(() => contextReadOf([], "t1")),
      thrown(() => read({ requestSource: "other" })),
      thrown(() => read({ estimatedInputTokens: -1 })),
      thrown(() => read({ contextWindow: -1 })),
      thrown(() => read({ outputReserve: -1 })),
      thrown(() => read({ messageCount: -1 })),
      thrown(() => read({ requestedOutputTokens: -1 })),
      thrown(() => read({ modelMaxOutputTokens: -1 })),
      thrown(() => read({ contextWindow: 1.5 })),
      thrown(() => read({ messageCount: "5" })),
      thrown(() => read({ provider: 42 })),
      thrown(() => read({ withinBudget: "yes" })),
      thrown(() => read({ usage: "x" })),
      thrown(() => read({ checkpoint: [] })),
    ],
  ],
  inputBudget: [
    (() => {
      const smallWindow = attempted(() => {
        const value = read({
          contextWindow: 8192, outputReserve: 8192, inputBudget: -4096,
          requestedOutputTokens: 8192, modelMaxOutputTokens: 8192, withinBudget: false,
        });
        return [value.contextWindow, value.outputReserve, value.inputBudget, value.withinBudget];
      });
      return [
        [Number.MIN_SAFE_INTEGER, -4096, -1, 0, 1, Number.MAX_SAFE_INTEGER]
          .map(inputBudget => [inputBudget, attempted(() => read({ inputBudget }).inputBudget)]),
        smallWindow,
      ];
    })(),
    [
      ["float", 1.5], ["negative-float", -1.5], ["tiny-positive", Number.MIN_VALUE],
      ["unsafe-positive", Number.MAX_SAFE_INTEGER + 1],
      ["unsafe-negative", Number.MIN_SAFE_INTEGER - 1],
      ["nan", Number.NaN], ["infinity", Number.POSITIVE_INFINITY], ["negative-infinity", Number.NEGATIVE_INFINITY],
      ["string", "0"], ["negative-string", "-4096"],
      ["null", null], ["boolean", true], ["array", []], ["object", {}], ["bigint", 0n],
    ].map(([label, inputBudget]) => [label, thrown(() => read({ inputBudget }))]),
    (() => {
      const { inputBudget: _ignored, ...withoutBudget } = core;
      return thrown(() => contextReadOf(withoutBudget, "t1"));
    })(),
  ],
  optional: [
    (() => { const value = read({ turnId: "u1" }); return [value.turnId, "turnId" in read()]; })(),
    ["", "x".repeat(201), 42, null].map(turnId => "turnId" in read({ turnId })),
  ],
  flags: [
    [read({ summaryAvailable: true }), read({ summaryAvailable: false }), read({ summaryAvailable: "yes" })]
      .map(value => "summaryAvailable" in value ? value.summaryAvailable : "missing"),
  ],
  issueText: [
    [read({ checkpointIssue: "x" }), read({ checkpointIssue: "" }), read({ checkpointIssue: "x".repeat(4097) }), read({ checkpointIssue: 42 })]
      .map(value => "checkpointIssue" in value ? value.checkpointIssue.length : "missing"),
  ],
  records: [
    (() => {
      const summary = read({ summaryUsage: { a: 1 } });
      const budget = read({ lastBudget: { b: 2 } });
      const breakdown = read({ breakdown: { c: 3 } });
      return [summary.summaryUsage, budget.lastBudget, breakdown.breakdown,
        "summaryUsage" in read({ summaryUsage: "x" }), "lastBudget" in read({ lastBudget: [] }),
        "breakdown" in read({ breakdown: null })];
    })(),
    (() => {
      const value = read({ summaryUsage: null, lastBudget: null });
      return [value.summaryUsage, value.lastBudget];
    })(),
  ],
  nullable: [
    [read({ reasoningEffort: null }), read({ reasoningEffort: "high" }), read({ reasoningEffort: "" }), read({ reasoningEffort: "x".repeat(201) })]
      .map(value => "reasoningEffort" in value ? value.reasoningEffort : "missing"),
    [read({ requestFingerprint: null }), read({ requestFingerprint: "f" })]
      .map(value => "requestFingerprint" in value ? value.requestFingerprint : "missing"),
    [read({ usageAnchorTurnId: null }), read({ usageAnchorTurnId: "a" })]
      .map(value => "usageAnchorTurnId" in value ? value.usageAnchorTurnId : "missing"),
  ],
  job: [
    (() => {
      const absent = read();
      const nullJob = read({ compactionJob: null });
      const valid = read({ compactionJob: { jobId: "j1", status: "running", active: true } });
      return ["compactionJob" in absent, nullJob.compactionJob, valid.compactionJob];
    })(),
    thrown(() => read({ compactionJob: { jobId: "", status: "running", active: true } })),
  ],
  branchSummaries: [
    read({ branchSummaries: [{ entryId: "e", summary: "s" }] }).branchSummaries,
    "branchSummaries" in read({ branchSummaries: "x" }),
  ],
  issues: [
    (() => {
      const value = read({ branchSummaryIssues: [
        { entryId: "", reason: "empty-entry" }, { entryId: "e2", reason: "why" },
        { entryId: 1, reason: "bad" }, { reason: "" },
      ] });
      return [value.branchSummaryIssues, "branchSummaryIssueCount" in value];
    })(),
    (() => {
      const value = read({ branchSummaryIssues: [{ entryId: "e", reason: "why" }], branchSummaryIssueCount: 5 });
      return [value.branchSummaryIssues.length, value.branchSummaryIssueCount];
    })(),
    (() => {
      const value = read({ branchSummaryIssues: [{ entryId: "e", reason: "why" }], branchSummaryIssueCount: 0 });
      return ["branchSummaryIssues" in value, "branchSummaryIssueCount" in value];
    })(),
    (() => {
      const value = read({ branchSummaryIssueCount: 3 });
      return ["branchSummaryIssues" in value, value.branchSummaryIssueCount];
    })(),
    (() => {
      const value = read({ branchSummaryIssues: "x", branchSummaryIssueCount: 2 });
      return ["branchSummaryIssues" in value, value.branchSummaryIssueCount];
    })(),
    read({ branchSummaryIssues: Array.from({ length: 25 }, (_, index) => ({ entryId: "e" + index, reason: "why" })) }).branchSummaryIssues.length,
  ],
  instructions: [
    (() => {
      const value = read({ workspaceInstructions: { path: "/x", status: "loaded", bytes: 10, limitBytes: 100, extra: 1 } });
      return [value.workspaceInstructions, "extra" in value.workspaceInstructions];
    })(),
    [
      read({ workspaceInstructions: { path: "/x", status: "other", bytes: null, limitBytes: 1 } }),
      read({ workspaceInstructions: { path: "", status: "loaded" } }),
      read({ workspaceInstructions: { path: "/x", status: "loaded", bytes: -1, limitBytes: 1 } }),
      read({ workspaceInstructions: { path: "/x", status: "loaded", bytes: null, limitBytes: -1 } }),
      read({ workspaceInstructions: [] }),
      read({ workspaceInstructions: "x" }),
    ].map(value => "workspaceInstructions" in value ? "kept" : "missing"),
    (() => {
      const nullValue = read({ workspaceInstructions: null });
      return [nullValue.workspaceInstructions, "workspaceInstructions" in read()];
    })(),
  ],
  prompt: [
    (() => {
      const value = read({ systemPromptInfo: { bytes: 50 } });
      return [value.systemPromptInfo, "sections" in value.systemPromptInfo];
    })(),
    (() => {
      const value = read({ systemPromptInfo: { bytes: 50, sections: [
        { id: "s1", title: "t", bytes: 1 }, { id: "", title: "t", bytes: 1 },
        { id: "s2", title: 42, bytes: 1 }, null, { id: "s3", title: "t2", bytes: 2 },
      ] } });
      return [value.systemPromptInfo.sections, value.systemPromptInfo.bytes];
    })(),
    [
      read({ systemPromptInfo: { bytes: -1 } }),
      read({ systemPromptInfo: { bytes: 1, sections: Array.from({ length: 65 }, (_, index) => ({ id: "s" + index, title: "t", bytes: 1 })) } }),
      read({ systemPromptInfo: { bytes: 1, sections: "x" } }),
      read({ systemPromptInfo: "x" }),
      read({ systemPromptInfo: null }),
    ].map(value => "systemPromptInfo" in value ? "kept" : "missing"),
  ],
  usageCheckpoint: [
    (() => { const value = read({ usage: { totalTokens: 5 }, checkpoint: { id: "c" } }); return [value.usage, value.checkpoint]; })(),
  ],
  unicodeCore: [
    (() => {
      const id = "😀".repeat(200);
      const value = read({ threadId: id }, id);
      return [value.threadId === id, shape(value.threadId)];
    })(),
    thrown(() => read({ threadId: "😀".repeat(201) }, "😀".repeat(201))),
    fieldShape(read({ model: "😀".repeat(4096) }), "model"),
    thrown(() => read({ model: "😀".repeat(4097) })),
  ],
  unicodeOptional: [
    fieldShape(read({ turnId: "😀".repeat(200) }), "turnId"),
    fieldShape(read({ turnId: "😀".repeat(201) }), "turnId"),
    fieldShape(read({ turnId: "a".repeat(199) + "😀" }), "turnId"),
    fieldShape(read({ reasoningEffort: "😀".repeat(200) }), "reasoningEffort"),
    fieldShape(read({ reasoningEffort: "😀".repeat(201) }), "reasoningEffort"),
    fieldShape(read({ checkpointIssue: "😀".repeat(4096) }), "checkpointIssue"),
    fieldShape(read({ checkpointIssue: "😀".repeat(4097) }), "checkpointIssue"),
    fieldShape(read({ usageAnchorTurnId: "a".repeat(199) + "😀" }), "usageAnchorTurnId"),
  ],
  unicodeIssues: [
    (() => {
      const entryId = "😀".repeat(200), reason = "中".repeat(4096);
      const value = read({ branchSummaryIssues: [{ entryId, reason }], branchSummaryIssueCount: 1 });
      return [value.branchSummaryIssueCount, value.branchSummaryIssues.map(issue => [shape(issue.entryId), shape(issue.reason)])];
    })(),
    (() => {
      const value = read({ branchSummaryIssues: [{ entryId: "😀".repeat(201), reason: "why" }], branchSummaryIssueCount: 1 });
      return ["branchSummaryIssues" in value, value.branchSummaryIssues.length, value.branchSummaryIssueCount];
    })(),
    (() => {
      const value = read({ branchSummaryIssues: [{ entryId: "e", reason: "😀".repeat(4097) }], branchSummaryIssueCount: 1 });
      return ["branchSummaryIssues" in value, value.branchSummaryIssues.length, value.branchSummaryIssueCount];
    })(),
    shape(read({ branchSummaryIssues: [{ entryId: "a".repeat(199) + "😀", reason: "why" }] }).branchSummaryIssues[0].entryId),
  ],
  unicodeInstructions: [
    fieldShape(read({ workspaceInstructions: { path: "😀".repeat(4096), status: "loaded", bytes: 0, limitBytes: 1 } }).workspaceInstructions, "path"),
    (() => {
      const value = read({ workspaceInstructions: { path: "😀".repeat(4097), status: "loaded", bytes: 0, limitBytes: 1 } });
      return "workspaceInstructions" in value;
    })(),
  ],
  unicodePrompt: [
    (() => {
      const id = "😀".repeat(200), title = "中".repeat(4096);
      const value = read({ systemPromptInfo: { bytes: 1, sections: [{ id, title, bytes: 1 }] } });
      return value.systemPromptInfo.sections.map(section => [shape(section.id), shape(section.title)]);
    })(),
    (() => {
      const value = read({ systemPromptInfo: { bytes: 1, sections: [
        { id: "😀".repeat(201), title: "t", bytes: 1 }, { id: "ok", title: "t", bytes: 1 },
      ] } });
      return value.systemPromptInfo.sections.map(section => section.id);
    })(),
    (() => {
      const value = read({ systemPromptInfo: { bytes: 1, sections: [
        { id: "ok", title: "😀".repeat(4097), bytes: 1 }, { id: "ok2", title: "t", bytes: 1 },
      ] } });
      return value.systemPromptInfo.sections.map(section => section.id);
    })(),
  ],
};
process.stdout.write(JSON.stringify(results));
"""

SENTINEL = "上下文预算回执无法识别"
EXPECTED_CORE = (
    [18, "t1", "active", None, None],
    [SENTINEL] * 18,
)
EXPECTED_INPUT_BUDGET = (
    [
        [
            [-9007199254740991, -9007199254740991],
            [-4096, -4096],
            [-1, -1],
            [0, 0],
            [1, 1],
            [9007199254740991, 9007199254740991],
        ],
        [8192, 8192, -4096, False],
    ],
    [
        ["float", SENTINEL],
        ["negative-float", SENTINEL],
        ["tiny-positive", SENTINEL],
        ["unsafe-positive", SENTINEL],
        ["unsafe-negative", SENTINEL],
        ["nan", SENTINEL],
        ["infinity", SENTINEL],
        ["negative-infinity", SENTINEL],
        ["string", SENTINEL],
        ["negative-string", SENTINEL],
        ["null", SENTINEL],
        ["boolean", SENTINEL],
        ["array", SENTINEL],
        ["object", SENTINEL],
        ["bigint", SENTINEL],
    ],
    SENTINEL,
)
EXPECTED_OPTIONAL = (
    ["u1", False],
    [False, False, False, False],
)
EXPECTED_FLAGS = ([True, False, "missing"],)
EXPECTED_ISSUE_TEXT = ([1, 0, "missing", "missing"],)
EXPECTED_RECORDS = (
    [{"a": 1}, {"b": 2}, {"c": 3}, False, False, False],
    [None, None],
)
EXPECTED_NULLABLE = (
    [None, "high", "missing", "missing"],
    [None, "f"],
    [None, "a"],
)
EXPECTED_JOB = (
    [False, None, {"jobId": "j1", "status": "running", "active": True}],
    "摘要任务引用无法识别",
)
EXPECTED_BRANCH_SUMMARIES = ([{"entryId": "e", "summary": "s"}], False)
EXPECTED_ISSUES = (
    [[{"entryId": "", "reason": "empty-entry"}, {"entryId": "e2", "reason": "why"}], False],
    [1, 5],
    [False, False],
    [False, 3],
    [False, 2],
    20,
)
EXPECTED_INSTRUCTIONS = (
    [{"path": "/x", "status": "loaded", "bytes": 10, "limitBytes": 100}, False],
    ["missing"] * 6,
    [None, False],
)
EXPECTED_PROMPT = (
    [{"bytes": 50}, False],
    [[{"id": "s1", "title": "t", "bytes": 1}, {"id": "s3", "title": "t2", "bytes": 2}], 50],
    ["missing"] * 5,
)
EXPECTED_USAGE_CHECKPOINT = ([{"totalTokens": 5}, {"id": "c"}],)
EXPECTED_UNICODE_CORE = (
    [True, [200, 400]],
    SENTINEL,
    [4096, 8192],
    SENTINEL,
)
EXPECTED_UNICODE_OPTIONAL = (
    [200, 400],
    "missing",
    [200, 201],
    [200, 400],
    "missing",
    [4096, 8192],
    "missing",
    [200, 201],
)
EXPECTED_UNICODE_ISSUES = (
    [1, [[[200, 400], [4096, 4096]]]],
    [True, 0, 1],
    [True, 0, 1],
    [200, 201],
)
EXPECTED_UNICODE_INSTRUCTIONS = (
    [4096, 8192],
    False,
)
EXPECTED_UNICODE_PROMPT = (
    [[[200, 400], [4096, 4096]]],
    ["ok"],
    ["ok2"],
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix_for(context_read_source: str) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        shared = (ROOT / SHARED).as_uri()
        (base / "contextJob.ts").write_text(
            _read(JOB).replace('from "@boss-harness/shared"', f'from "{shared}"'),
            encoding="utf-8",
        )
        target = base / "contextRead.ts"
        target.write_text(
            context_read_source
            .replace('from "@boss-harness/shared"', f'from "{shared}"')
            .replace('from "./contextJob"', 'from "./contextJob.ts"'),
            encoding="utf-8",
        )
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 上下文回执试算失败，请核对 Node.js 24+ 与 contextRead.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的上下文回执结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回上下文回执矩阵")
    for key in ("core", "inputBudget", "optional", "flags", "issueText", "records", "nullable", "job",
                "branchSummaries", "issues", "instructions", "prompt", "usageCheckpoint",
                "unicodeCore", "unicodeOptional", "unicodeIssues", "unicodeInstructions", "unicodePrompt"):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _node_matrix() -> dict:
    return _node_matrix_for(_read(READ))


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"上下文回执{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"上下文回执{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _check_behaviors() -> int:
    payload = _node_matrix()
    checked = 0
    checked += _compare(payload["core"], EXPECTED_CORE, "核心")
    checked += _compare(payload["inputBudget"], EXPECTED_INPUT_BUDGET, "输入预算")
    checked += _compare(payload["optional"], EXPECTED_OPTIONAL, "可选标识")
    checked += _compare(payload["flags"], EXPECTED_FLAGS, "布尔")
    checked += _compare(payload["issueText"], EXPECTED_ISSUE_TEXT, "诊断文本")
    checked += _compare(payload["records"], EXPECTED_RECORDS, "记录")
    checked += _compare(payload["nullable"], EXPECTED_NULLABLE, "可空文本")
    checked += _compare(payload["job"], EXPECTED_JOB, "摘要引用")
    checked += _compare(payload["branchSummaries"], EXPECTED_BRANCH_SUMMARIES, "分支摘要")
    checked += _compare(payload["issues"], EXPECTED_ISSUES, "问题清单")
    checked += _compare(payload["instructions"], EXPECTED_INSTRUCTIONS, "工作区说明")
    checked += _compare(payload["prompt"], EXPECTED_PROMPT, "系统提示词")
    checked += _compare(payload["usageCheckpoint"], EXPECTED_USAGE_CHECKPOINT, "用量与检查点")
    checked += _compare(payload["unicodeCore"], EXPECTED_UNICODE_CORE, "核心码点边界")
    checked += _compare(payload["unicodeOptional"], EXPECTED_UNICODE_OPTIONAL, "可选字段码点边界")
    checked += _compare(payload["unicodeIssues"], EXPECTED_UNICODE_ISSUES, "问题清单码点边界")
    checked += _compare(payload["unicodeInstructions"], EXPECTED_UNICODE_INSTRUCTIONS, "工作区说明码点边界")
    checked += _compare(payload["unicodePrompt"], EXPECTED_UNICODE_PROMPT, "系统提示词码点边界")
    return checked


MUTATIONS = (
    (
        "退回非负校验",
        "if (!isSafeInteger(raw.inputBudget)) invalid();",
        "if (!isSafeInteger(raw.inputBudget)) invalid();\n"
        "if (!isCount(raw.inputBudget)) invalid();",
    ),
    (
        "把负预算钳为 0",
        "inputBudget: raw.inputBudget as number,",
        "inputBudget: Math.max(0, raw.inputBudget as number),",
    ),
    (
        "放行浮点预算",
        "if (!isSafeInteger(raw.inputBudget)) invalid();",
        "// if (!isSafeInteger(raw.inputBudget)) invalid();\n"
        'if (typeof raw.inputBudget !== "number" || !Number.isFinite(raw.inputBudget)) invalid();',
    ),
)


def _check_mutations() -> int:
    source = _read(READ)
    checker = Path(__file__).read_text(encoding="utf-8")
    lines = checker.splitlines(keepends=True)
    guard_line = '    if "inputBudget" in counts_block or "isCount(raw.inputBudget)" in source:\n'
    call_line = "    _check_mutations()\n"
    guard_indexes = [index for index, line in enumerate(lines) if line == guard_line]
    call_indexes = [index for index, line in enumerate(lines) if line == call_line]
    if len(guard_indexes) != 1 or len(call_indexes) != 1:
        raise ValueError("无法构造隔离变异验证：检查脚本缺少预期守卫或调用点")
    lines[guard_indexes[0]] = "    if False:\n"
    lines[call_indexes[0]] = "    pass\n"
    isolated_checker = "".join(lines)
    checked = 0
    for label, old, new in MUTATIONS:
        if source.count(old) != 1:
            raise ValueError(f"无法构造隔离变异「{label}」：目标片段数量不为 1")
        mutated = source.replace(old, new, 1)
        if any(fragment not in mutated for fragment in READ_FRAGMENTS):
            raise ValueError(f"隔离变异「{label}」未能保留全部结构片段")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                "scripts/check_context_read.py": isolated_checker,
                READ: mutated,
                JOB: _read(JOB),
                SHARED: _read(SHARED),
                DOCS: _read(DOCS),
            }
            for relative, content in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(root / "scripts/check_context_read.py")],
                cwd=root, capture_output=True, text=True,
            )
        if result.returncode != 2 or "上下文回执输入预算" not in result.stderr:
            raise ValueError(
                f"隔离变异「{label}」未被行为用例拒绝：exit={result.returncode} "
                f"stderr={(result.stderr or result.stdout).strip()[:240]}"
            )
        checked += 1
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    docs = _read(DOCS)
    if "`check_context_read.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_context_read.py")
    if "`inputBudget` 接受任意安全整数" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_context_read.py 对非正输入预算的校验")
    summary = f"共 {structures} 项结构、{behaviors} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_context_read.py 检查：{summary}")


def check_context_read() -> tuple[int, int]:
    source = _read(READ)
    if "codePointLength(" not in source:
        raise ValueError(f"{READ} 缺少共享 codePointLength() 校验")
    structure = _expect(READ_FRAGMENTS, source, READ)
    if any(fragment in source for fragment in UTF16_BOUND_FRAGMENTS):
        raise ValueError(f"{READ} 不得按 UTF-16 码元校验字符串上限")
    structure += len(UTF16_BOUND_FRAGMENTS) + 1
    counts_block = source.split("const CORE_COUNTS = [", 1)[1].split("] as const;", 1)[0]
    if "inputBudget" in counts_block or "isCount(raw.inputBudget)" in source:
        raise ValueError(f"{READ} 的 inputBudget 不得退回非负计数校验")
    structure += 1
    behavior = _check_behaviors()
    _check_mutations()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_context_read()
    except (OSError, ValueError) as error:
        print(f"上下文回执规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"上下文回执规则一致：{structure} 项结构、{behavior} 项行为、{len(MUTATIONS)} 项隔离变异验证")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
