#!/usr/bin/env python3
"""核对分支摘要条目的逐项校验规则与读取失败原因。

`branchSummaries.ts` 校验 `context/read.branchSummaries`，非法条目丢弃并计数，
合法条目继续展示。这里静态核对模块契约，并用 Node 直接加载真实模块覆盖非数组
输入、标识上限与重复、可选引用、废弃回合数组、字符数与顺序保留等边界，以及
ASCII、emoji 与混合文本按 Unicode 码点计数时的 128 / 200 / 201 码点边界。
`BranchSummaryNotice.tsx` 的 `readError()` 按 300 个 Unicode 码点截断失败原因并
保留内核 code / data.code 后缀；这里同时用 TypeScript AST 提取并执行真实函数，
覆盖 ASCII、emoji、CJK、混合文本与回退格式。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/branchSummaries.ts"
NOTICE = "apps/desktop/src/renderer/src/components/BranchSummaryNotice.tsx"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    'import type { ContextBranchSummary } from "@boss-harness/protocol";',
    'import { codePointLength } from "@boss-harness/shared";',
    "const ENTRY_ID_LIMIT = 200;",
    "const MAX_ABANDONED_TURNS = 1000;",
    "const TURN_ID_LIMIT = 200;",
    "function text(value: unknown, limit: number): value is string {",
    'if (typeof value !== "string") return false;',
    "const length = codePointLength(value);",
    "return length > 0 && length <= limit;",
    "function optionalRef(value: unknown): string | null | undefined {",
    "if (value === undefined || value === null) return null;",
    "return text(value, TURN_ID_LIMIT) ? value : undefined;",
    " * 整段会话区落入错误边界。与同响应的 `branchSummaryIssues` 一致：非法条目丢弃并",
    "export function branchSummariesOf(value: unknown): { summaries: ContextBranchSummary[]; dropped: number } {",
    "if (!Array.isArray(value)) return { summaries: [], dropped: 0 };",
    "const seen = new Set<string>();",
    "if (!text(raw.entryId, ENTRY_ID_LIMIT) || seen.has(raw.entryId)) { dropped += 1; continue; }",
    "const targetTurnId = optionalRef(raw.targetTurnId);",
    "if (targetTurnId === undefined || fromTurnId === undefined || summaryJobId === undefined) { dropped += 1; continue; }",
    "if (!Array.isArray(abandoned) || abandoned.length > MAX_ABANDONED_TURNS",
    'if (typeof raw.characters !== "number" || !Number.isSafeInteger(raw.characters) || raw.characters < 0) { dropped += 1; continue; }',
    "seen.add(raw.entryId);",
    "abandonedTurnIds: [...abandoned],",
    "return { summaries, dropped };",
)

NOTICE_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    "const BRANCH_SUMMARY_ERROR_LIMIT = 300;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "function readError(error: unknown): string {",
    "const data = value?.data && typeof value.data === \"object\" ? value.data as Record<string, unknown> : null;",
    "const message = typeof value?.message === \"string\"",
    "? (codePointLength(value.message) > BRANCH_SUMMARY_ERROR_LIMIT",
    "? sliceCodePoints(value.message, BRANCH_SUMMARY_ERROR_LIMIT)",
    ": value.message)",
    ': "无法读取本地内核响应";',
    "const code = typeof value?.code === \"number\" ? `内核 ${value.code}${typeof data?.code === \"string\" ? ` / ${data.code}` : \"\"}` : \"\";",
    "return code ? `${message}（${code}）` : message;",
)

NODE_SCRIPT = r"""
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const { branchSummariesOf } = await import(pathToFileURL(process.argv[1]).href);
const require = createRequire(process.cwd() + "/");
const ts = require("typescript");
const componentFile = process.argv[2];
const sharedUrl = pathToFileURL(process.argv[3]).href;
const tree = ts.createSourceFile(componentFile, readFileSync(componentFile, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
let limitSource = null;
let sliceSource = null;
let readErrorSource = null;
for (const statement of tree.statements) {
  if (ts.isFunctionDeclaration(statement)) {
    if (statement.name?.text === "sliceCodePoints") sliceSource = statement.getText(tree);
    if (statement.name?.text === "readError") readErrorSource = statement.getText(tree);
  }
  if (!ts.isVariableStatement(statement)) continue;
  for (const declaration of statement.declarationList.declarations) {
    if (ts.isIdentifier(declaration.name) && declaration.name.text === "BRANCH_SUMMARY_ERROR_LIMIT"
        && declaration.initializer && ts.isNumericLiteral(declaration.initializer)) {
      limitSource = statement.getText(tree);
    }
  }
}
if (!limitSource || !sliceSource || !readErrorSource) {
  process.stdout.write(JSON.stringify({ error: "无法从 BranchSummaryNotice.tsx 提取 readError 或 300 码点上限" }));
  process.exit(0);
}
const shape = result => ({
  n: result.summaries.length,
  dropped: result.dropped,
  entries: result.summaries.map(s => ({
    idLength: s.entryId.length,
    targetTurnId: s.targetTurnId,
    fromTurnId: s.fromTurnId,
    summaryJobId: s.summaryJobId,
    abandoned: s.abandonedTurnIds.length,
    firstAbandoned: s.abandonedTurnIds[0] ?? null,
    characters: s.characters,
  })),
});
const valid = { entryId: "e1", targetTurnId: "t1", fromTurnId: "t0", abandonedTurnIds: ["a1", "a2"], summaryJobId: "j1", characters: 10 };
const emoji = "😀";
const emoji128 = emoji.repeat(128);
const emoji200 = emoji.repeat(200);
const emoji201 = emoji.repeat(201);
const mixed101 = emoji.repeat(100) + "a";
const mixedAbandoned = "a".repeat(99) + emoji.repeat(51);
const copySource = { ...valid, abandonedTurnIds: ["a1", "a2"] };
const copied = branchSummariesOf([copySource]);
copySource.abandonedTurnIds.push("a3");
const directory = mkdtempSync(join(tmpdir(), "branch-summary-read-error-"));
try {
  const modulePath = join(directory, "readError.ts");
  writeFileSync(modulePath, [
    `import { codePointLength } from ${JSON.stringify(sharedUrl)};`,
    limitSource,
    sliceSource,
    readErrorSource,
    "export { readError };",
  ].join("\n"));
  const { readError } = await import(pathToFileURL(modulePath).href);
  const readErrorShape = value => {
    const text = readError(value);
    return [text, [...text].length, text.length, text.toWellFormed() === text];
  };
  const result = {
    cases: [
      shape(branchSummariesOf(null)),
      shape(branchSummariesOf({})),
      shape(branchSummariesOf([])),
      shape(branchSummariesOf([valid])),
      shape(branchSummariesOf([{ ...valid, entryId: "" }])),
      shape(branchSummariesOf([{ ...valid, entryId: "x".repeat(201) }])),
      shape(branchSummariesOf([{ ...valid, entryId: "x".repeat(200) }])),
      shape(branchSummariesOf([valid, { ...valid, characters: 20 }])),
      shape(branchSummariesOf([{ entryId: "e1", abandonedTurnIds: [], characters: 0 }])),
      shape(branchSummariesOf([{ ...valid, targetTurnId: null, fromTurnId: null, summaryJobId: null }])),
      shape(branchSummariesOf([{ ...valid, targetTurnId: "x".repeat(201) }])),
      shape(branchSummariesOf([{ ...valid, targetTurnId: 42 }])),
      shape(branchSummariesOf([null])),
      shape(branchSummariesOf([[]])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: undefined }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: {} }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: Array.from({ length: 1001 }, (_, i) => `a${i}`) }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: Array.from({ length: 1000 }, (_, i) => `a${i}`) }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [""] }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: ["x".repeat(201)] }])),
      shape(branchSummariesOf([{ ...valid, characters: -1 }])),
      shape(branchSummariesOf([{ ...valid, characters: 1.5 }])),
      shape(branchSummariesOf([{ ...valid, characters: "10" }])),
      shape(branchSummariesOf([{ ...valid, characters: 0 }])),
      shape(branchSummariesOf([valid, { ...valid, entryId: "e2", characters: -1 }, { ...valid, characters: 30 }, { ...valid, entryId: "e3", characters: 0 }])),
      shape(branchSummariesOf([{ ...valid, entryId: emoji128 }])),
      shape(branchSummariesOf([{ ...valid, entryId: mixed101 }])),
      shape(branchSummariesOf([{ ...valid, entryId: emoji200 }])),
      shape(branchSummariesOf([{ ...valid, entryId: emoji201 }])),
      shape(branchSummariesOf([{ ...valid, entryId: emoji128 }, { ...valid, entryId: emoji128, characters: 20 }])),
      shape(branchSummariesOf([{ ...valid, targetTurnId: emoji128 }])),
      shape(branchSummariesOf([{ ...valid, fromTurnId: mixed101 }])),
      shape(branchSummariesOf([{ ...valid, summaryJobId: emoji200 }])),
      shape(branchSummariesOf([{ ...valid, summaryJobId: emoji201 }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [emoji128] }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [mixedAbandoned] }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [emoji200] }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [emoji201] }])),
      shape(branchSummariesOf([{ ...valid, abandonedTurnIds: [emoji128, mixedAbandoned] }])),
    ],
    copy: [copied.summaries[0]?.abandonedTurnIds.length ?? null],
    readErrors: [
      readErrorShape(undefined),
      readErrorShape(null),
      readErrorShape({}),
      readErrorShape({ message: 42 }),
      readErrorShape({ message: null }),
      readErrorShape("boom"),
      readErrorShape({ message: "" }),
      readErrorShape({ message: "   " }),
      readErrorShape({ message: "boom" }),
      readErrorShape({ message: "x".repeat(300) }),
      readErrorShape({ message: "x".repeat(301) }),
      readErrorShape({ message: "😀".repeat(300) }),
      readErrorShape({ message: "😀".repeat(301) }),
      readErrorShape({ message: "中".repeat(300) }),
      readErrorShape({ message: "中".repeat(301) }),
      readErrorShape({ message: "a".repeat(299) + "😀" }),
      readErrorShape({ message: "a".repeat(300) + "😀" }),
      readErrorShape({ message: "a".repeat(298) + "😀y" }),
      readErrorShape({ message: "a".repeat(298) + "😀yz" }),
      readErrorShape({ message: "boom", code: -32000 }),
      readErrorShape({ message: "boom", code: -32000, data: { code: "BAD" } }),
      readErrorShape({ message: "boom", code: 0, data: { code: "ZERO" } }),
      readErrorShape({ message: "boom", code: "32000", data: { code: "BAD" } }),
      readErrorShape({ message: "boom", code: -32000, data: { code: 42 } }),
      readErrorShape({ message: "boom", code: -32000, data: null }),
      readErrorShape({ message: "😀".repeat(301), code: -32000, data: { code: "BAD" } }),
      readErrorShape({ message: "  " + "😀".repeat(301) + "  " }),
      readErrorShape({ message: "x".repeat(301), data: { code: "BAD" } }),
    ],
  };
  process.stdout.write(JSON.stringify(result));
} finally {
  rmSync(directory, { recursive: true, force: true });
}
"""


def _entry(id_length, characters, *, target="t1", source="t0", job="j1", abandoned=2, first="a1"):
    return {
        "idLength": id_length, "targetTurnId": target, "fromTurnId": source,
        "summaryJobId": job, "abandoned": abandoned, "firstAbandoned": first,
        "characters": characters,
    }


EMPTY = {"n": 0, "dropped": 0, "entries": []}
VALID = {"n": 1, "dropped": 0, "entries": [_entry(2, 10)]}
EMOJI = "😀"
EMOJI_128 = EMOJI * 128
EMOJI_200 = EMOJI * 200
MIXED_101 = EMOJI * 100 + "a"
MIXED_ABANDONED = "a" * 99 + EMOJI * 51
EXPECTED_CASES = (
    EMPTY,
    EMPTY,
    EMPTY,
    VALID,
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 0, "entries": [_entry(200, 10)]},
    {"n": 1, "dropped": 1, "entries": [_entry(2, 10)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 0, target=None, source=None, job=None, abandoned=0, first=None)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, target=None, source=None, job=None)]},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, abandoned=1000, first="a0")]},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 0)]},
    {"n": 2, "dropped": 2, "entries": [_entry(2, 10), _entry(2, 0, target="t1", source="t0", job="j1")]},
    {"n": 1, "dropped": 0, "entries": [_entry(256, 10)]},
    {"n": 1, "dropped": 0, "entries": [_entry(201, 10)]},
    {"n": 1, "dropped": 0, "entries": [_entry(400, 10)]},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 1, "entries": [_entry(256, 10)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, target=EMOJI_128)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, source=MIXED_101)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, job=EMOJI_200)]},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, abandoned=1, first=EMOJI_128)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, abandoned=1, first=MIXED_ABANDONED)]},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, abandoned=1, first=EMOJI_200)]},
    {"n": 0, "dropped": 1, "entries": []},
    {"n": 1, "dropped": 0, "entries": [_entry(2, 10, first=EMOJI_128)]},
)
EXPECTED_COPY = (2,)
FALLBACK = "无法读取本地内核响应"


def _error_shape(text: str) -> list:
    return [text, len(text), len(text.encode("utf-16-le")) // 2, True]


EXPECTED_READ_ERRORS = (
    _error_shape(FALLBACK),
    _error_shape(FALLBACK),
    _error_shape(FALLBACK),
    _error_shape(FALLBACK),
    _error_shape(FALLBACK),
    _error_shape(FALLBACK),
    _error_shape(""),
    _error_shape("   "),
    _error_shape("boom"),
    _error_shape("x" * 300),
    _error_shape("x" * 300),
    _error_shape("😀" * 300),
    _error_shape("😀" * 300),
    _error_shape("中" * 300),
    _error_shape("中" * 300),
    _error_shape("a" * 299 + "😀"),
    _error_shape("a" * 300),
    _error_shape("a" * 298 + "😀y"),
    _error_shape("a" * 298 + "😀y"),
    _error_shape("boom（内核 -32000）"),
    _error_shape("boom（内核 -32000 / BAD）"),
    _error_shape("boom（内核 0 / ZERO）"),
    _error_shape("boom"),
    _error_shape("boom（内核 -32000）"),
    _error_shape("boom（内核 -32000）"),
    _error_shape("😀" * 300 + "（内核 -32000 / BAD）"),
    _error_shape("  " + "😀" * 298),
    _error_shape("x" * 300),
)
LABELS = {"cases": "条目", "copy": "数组复制", "readErrors": "读取失败原因"}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix() -> dict:
    try:
        result = subprocess.run(
            [
                "node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT,
                str(ROOT / TARGET), str(ROOT / NOTICE), str(ROOT / SHARED),
            ],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 分支摘要试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 分支摘要试算失败，请核对 Node.js 24+ 与 branchSummaries.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的分支摘要结果") from None
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(str(payload["error"]))
    for key in LABELS:
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"分支摘要{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"分支摘要{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _compare_all(payload: dict) -> int:
    return (
        _compare(payload["cases"], EXPECTED_CASES, LABELS["cases"])
        + _compare(payload["copy"], EXPECTED_COPY, LABELS["copy"])
        + _compare(payload["readErrors"], EXPECTED_READ_ERRORS, LABELS["readErrors"])
    )


def _check_behaviors() -> int:
    return _compare_all(_node_matrix())


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_branch_summaries.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_branch_summaries.py")
    if "共 43 项结构、68 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_branch_summaries.py 检查 43 项结构、68 项行为")
    return 2


def _check_structure() -> int:
    checked = _expect(FRAGMENTS, _read(TARGET), TARGET)
    target = _read(TARGET)
    if "value.length" in target:
        raise ValueError(f"{TARGET} 不得按 UTF-16 码元校验字符串长度")
    if target.count("codePointLength(") != 1:
        raise ValueError(f"{TARGET} 的 text() 必须唯一调用 codePointLength()")
    notice = _read(NOTICE)
    checked += _expect(NOTICE_FRAGMENTS, notice, NOTICE)
    if "safeSlice" in notice:
        raise ValueError(f"{NOTICE} 的读取失败原因必须按 Unicode 码点截断，不能退回 safeSlice")
    if "value.message.length" in notice or "value?.message.length" in notice:
        raise ValueError(f"{NOTICE} 不得按 UTF-16 码元校验读取失败原因长度")
    if notice.count("codePointLength(") != 1 or notice.count("sliceCodePoints(") != 2:
        raise ValueError(f"{NOTICE} 必须在 readError() 调用一次 codePointLength 与 sliceCodePoints")
    if notice.count("BRANCH_SUMMARY_ERROR_LIMIT") != 3:
        raise ValueError(f"{NOTICE} 的 BRANCH_SUMMARY_ERROR_LIMIT 必须只定义一次并用于判断与截取")
    return checked + 6


def check_branch_summaries() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_branch_summaries()
    except (OSError, ValueError) as error:
        print(f"分支摘要规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"分支摘要规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
