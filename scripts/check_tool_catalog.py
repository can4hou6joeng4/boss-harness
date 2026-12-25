#!/usr/bin/env python3
"""核对工具目录摘要与重名校验。

`toolCatalog.ts` 校验 `tool/list` 的条目并收敛为 `ToolSummary`，同时检查同一清单内的
工具名是否唯一与条目数上限。这里静态核对模块契约，并用 Node 直接加载真实模块，
覆盖对象形状、名称非空与长度、描述清洗与码点截断、布尔标记、可选输入模式与
结果预算、执行模式、多余字段忽略、重名判定与清单条数上限。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/toolCatalog.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    "export interface ToolSummary {",
    "const MAX_TOOL_COUNT = 256;",
    "const TOOL_NAME_LIMIT = 200;",
    "const DESCRIPTION_LIMIT = 600;",
    r"const UNSAFE_TOOL_TEXT = /[\p{Cc}\p{Cf}]/gu;",
    "function safeToolText(value: unknown): string | null {",
    'return value.replace(UNSAFE_TOOL_TEXT, " ").replace(/\\s+/g, " ").trim();',
    "function safeDescription(value: unknown): string | null {",
    "const cleaned = safeToolText(value);",
    "if (cleaned === null) return null;",
    "const points = Array.from(cleaned);",
    'return points.length > DESCRIPTION_LIMIT ? `${points.slice(0, DESCRIPTION_LIMIT).join("")}…` : cleaned;',
    "export function toolSummaryOf(value: unknown, requireInputSchema = false): ToolSummary | null {",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return null;',
    "const name = safeToolText(raw.name);",
    "if (!name || Array.from(name).length > TOOL_NAME_LIMIT) return null;",
    "const description = safeDescription(raw.description);",
    "if (description === null) return null;",
    'if (typeof raw.readOnly !== "boolean" || typeof raw.requiresApproval !== "boolean") return null;',
    "if (raw.readOnly && raw.requiresApproval) return null;",
    'const hasInputSchema = Object.prototype.hasOwnProperty.call(raw, "inputSchema");',
    "if (requireInputSchema && !hasInputSchema) return null;",
    'if (hasInputSchema && (!raw.inputSchema || typeof raw.inputSchema !== "object" || Array.isArray(raw.inputSchema))) return null;',
    'if (raw.maxModelResultBytes !== undefined && (!Number.isSafeInteger(raw.maxModelResultBytes) || (raw.maxModelResultBytes as number) < 0)) return null;',
    'const executionMode = raw.executionMode === "sequential" || raw.executionMode === "parallel" ? raw.executionMode : undefined;',
    "if (raw.executionMode !== undefined && executionMode === undefined) return null;",
    "...(executionMode ? { executionMode } : {}),",
    "export function toolListWithinLimit(value: unknown): value is unknown[] {",
    "return Array.isArray(value) && value.length <= MAX_TOOL_COUNT;",
    "/** 同一清单内的重复工具名会让 React key 冲突，行与权限标记无法区分。 */",
    "export function uniqueToolNames(items: { name: string }[]): boolean {",
    "return new Set(items.map(item => item.name)).size === items.length;",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { toolSummaryOf, toolListWithinLimit, uniqueToolNames } = await import(pathToFileURL(process.argv[1]).href);
const shape = tool => tool === null ? null : {
  name: tool.name,
  description: tool.description,
  readOnly: tool.readOnly,
  requiresApproval: tool.requiresApproval,
  hasSchema: "inputSchema" in tool,
  hasMax: "maxModelResultBytes" in tool,
  executionMode: tool.executionMode ?? null,
  keys: Object.keys(tool).sort(),
};
const valid = { name: "boss_hr_greet", description: "打招呼", readOnly: false, requiresApproval: true, inputSchema: { type: "object" } };
const bare = { name: "x", description: "d", readOnly: true, requiresApproval: false };
const attempt = (value, requireInputSchema = false) => shape(toolSummaryOf(value, requireInputSchema));
const emoji = "\u{1F600}";
const many = count => Array.from({ length: count }, (_, index) => ({ name: `t${index}` }));
const result = {
  summaries: [
    attempt(null),
    attempt([]),
    attempt("tool"),
    attempt(valid),
    attempt({ ...valid, name: "" }),
    attempt({ ...valid, name: "x".repeat(200) }),
    attempt({ ...valid, name: "x".repeat(201) }),
    attempt({ ...valid, name: "bad name" }),
    attempt({ ...valid, name: "工具" }),
    attempt({ ...valid, name: "boss\u202Ehr_greet" }),
    attempt({ ...valid, name: "boss\u200Bhr_greet" }),
    attempt({ ...valid, description: "before\u202Eafter\u200Bhidden" }),
    attempt({ ...valid, readOnly: true, requiresApproval: true }),
    attempt({ ...valid, name: 42 }),
    attempt({ ...valid, description: 42 }),
    attempt({ ...valid, description: "" }),
    attempt({ ...valid, description: "  打招呼\u0000\u0007\n世界  " }),
    attempt({ ...valid, description: "a".repeat(600) }),
    attempt({ ...valid, description: "a".repeat(601) }),
    attempt({ ...valid, description: emoji.repeat(600) }),
    attempt({ ...valid, description: emoji.repeat(601) }),
    attempt({ ...valid, readOnly: undefined }),
    attempt({ ...valid, requiresApproval: "yes" }),
    attempt({ ...valid, inputSchema: undefined }),
    attempt({ ...valid, inputSchema: null }),
    attempt({ ...valid, inputSchema: [] }),
    attempt({ ...valid, inputSchema: "object" }),
    attempt(bare),
    attempt({ ...valid, maxModelResultBytes: undefined }),
    attempt({ ...valid, maxModelResultBytes: 0 }),
    attempt({ ...valid, maxModelResultBytes: -1 }),
    attempt({ ...valid, maxModelResultBytes: 1.5 }),
    attempt({ ...valid, maxModelResultBytes: "10" }),
    attempt({ ...valid, executionMode: "sequential" }),
    attempt({ ...valid, executionMode: "parallel" }),
    attempt({ ...valid, executionMode: "batch" }),
    attempt({ ...valid, executionMode: undefined }),
    attempt({ ...valid, extra: true }),
    attempt({ ...valid, inputSchema: { type: "object", properties: { x: { type: "string" } } } }),
  ],
  required: [
    attempt(valid, true),
    attempt(bare, true),
    attempt({ ...valid, inputSchema: undefined }, true),
    attempt({ ...valid, inputSchema: null }, true),
    attempt({ ...valid, inputSchema: [] }, true),
  ],
  limit: [
    toolListWithinLimit([]),
    toolListWithinLimit(many(256)),
    toolListWithinLimit(many(257)),
    toolListWithinLimit(null),
    toolListWithinLimit({}),
    toolListWithinLimit("tools"),
  ],
  unique: [
    uniqueToolNames([]),
    uniqueToolNames([{ name: "a" }, { name: "b" }]),
    uniqueToolNames([{ name: "a" }, { name: "a" }]),
    uniqueToolNames([{ name: "a" }, { name: "b" }, { name: "a" }]),
    uniqueToolNames([{ name: "a" }, { name: " a " }]),
    uniqueToolNames([{ name: "" }, { name: "" }]),
  ],
};
process.stdout.write(JSON.stringify(result));
"""

BASE = {
    "name": "boss_hr_greet", "description": "打招呼", "readOnly": False, "requiresApproval": True,
    "hasSchema": False, "hasMax": False, "executionMode": None,
    "keys": ["description", "name", "readOnly", "requiresApproval"],
}
MODE_KEYS = ["description", "executionMode", "name", "readOnly", "requiresApproval"]
EMOJI = "\U0001F600"


def _base(**overrides):
    merged = dict(BASE)
    merged.update(overrides)
    return merged


EXPECTED_SUMMARIES = (
    None, None, None, _base(), None, _base(name="x" * 200), None,
    _base(name="bad name"), _base(name="工具"),
    _base(name="boss hr_greet"), _base(name="boss hr_greet"),
    _base(description="before after hidden"), None, None, None,
    _base(description=""), _base(description="打招呼 世界"),
    _base(description="a" * 600), _base(description="a" * 600 + "…"),
    _base(description=EMOJI * 600), _base(description=EMOJI * 600 + "…"),
    None, None, None, None, None, None,
    _base(name="x", description="d", readOnly=True, requiresApproval=False),
    _base(), _base(), None, None, None,
    _base(executionMode="sequential", keys=MODE_KEYS),
    _base(executionMode="parallel", keys=MODE_KEYS), None, _base(), _base(), _base(),
)
EXPECTED_REQUIRED = (_base(), None, None, None, None)
EXPECTED_LIMIT = (True, True, False, False, False, False)
EXPECTED_UNIQUE = (True, True, False, False, True, False)
LABELS = {"summaries": "摘要", "required": "必填输入模式", "limit": "清单条数上限", "unique": "重名"}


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
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(ROOT / TARGET)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 工具目录试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 工具目录试算失败，请核对 Node.js 24+ 与 toolCatalog.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的工具目录结果") from None
    for key in LABELS:
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"工具目录{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"工具目录{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _compare_all(payload: dict) -> int:
    return (_compare(payload["summaries"], EXPECTED_SUMMARIES, LABELS["summaries"])
            + _compare(payload["required"], EXPECTED_REQUIRED, LABELS["required"])
            + _compare(payload["limit"], EXPECTED_LIMIT, LABELS["limit"])
            + _compare(payload["unique"], EXPECTED_UNIQUE, LABELS["unique"]))


def _check_behaviors() -> int:
    return _compare_all(_node_matrix())


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_tool_catalog.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_tool_catalog.py")
    if "共 32 项结构、56 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_tool_catalog.py 检查 32 项结构、56 项行为")
    return 2


def check_tool_catalog() -> tuple[int, int]:
    structure = _expect(FRAGMENTS, _read(TARGET), TARGET)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_tool_catalog()
    except (OSError, ValueError) as error:
        print(f"工具目录规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工具目录规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
