#!/usr/bin/env python3
"""核对工具目录摘要条目与重名校验。

`toolCatalog.ts` 把 `tool/list` 的协议条目收敛为渲染所需的 `ToolSummary`，
并检查同一清单内的工具名是否唯一。这里静态核对模块契约，并用 Node 直接加载
真实模块，覆盖对象形状、名称模式、描述清洗、布尔标记、可选输入模式存在性、
执行模式、清单上限及重名判定。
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
    "name: string;",
    "description: string;",
    "readOnly: boolean;",
    "requiresApproval: boolean;",
    'executionMode?: "sequential" | "parallel";',
    "title?: string;",
    "annotations?: ToolAnnotations;",
    "export interface ToolAnnotations {",
    "readOnlyHint: boolean;",
    "destructiveHint: boolean;",
    "idempotentHint: boolean;",
    "openWorldHint: boolean;",
    "export type ToolCatalogSummary = ToolSummary;",
    "const MAX_TOOL_COUNT = 256;",
    'const ANNOTATION_KEYS = ["readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"] as const;',
    "function safeTitle(value: unknown): string | undefined {",
    'return points.length > 128 ? `${points.slice(0, 128).join("")}…` : cleaned;',
    "function safeAnnotations(value: unknown): ToolAnnotations | undefined {",
    "if (keys.length !== ANNOTATION_KEYS.length || keys.some(key => !ANNOTATION_KEYS.includes(key as typeof ANNOTATION_KEYS[number]))) return undefined;",
    'if (ANNOTATION_KEYS.some(key => typeof raw[key] !== "boolean")) return undefined;',
    "export function toolAnnotationHints(annotations?: ToolAnnotations): string[] {",
    'if (!annotations.readOnlyHint) hints.push("写操作");',
    'if (!annotations.readOnlyHint && annotations.destructiveHint) hints.push("破坏性");',
    'if (!annotations.idempotentHint) hints.push("非幂等");',
    'if (annotations.openWorldHint) hints.push("外部");',
    "const ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;",
    r"const UNSAFE_TOOL_TEXT = /[\p{Cc}\p{Cf}]/gu;",
    "function safeToolText(value: unknown): string | null {",
    r'return value.replace(UNSAFE_TOOL_TEXT, " ").replace(/\s+/g, " ").trim();',
    "function safeDescription(value: unknown): string | null {",
    "export function toolSummaryOf(value: unknown, requireInputSchema = false): ToolSummary | null {",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return null;',
    'if (typeof raw.name !== "string" || !ID_PATTERN.test(raw.name)) return null;',
    "const description = safeDescription(raw.description);",
    "if (description === null) return null;",
    'return points.length > 600 ? `${points.slice(0, 600).join("")}…` : cleaned;',
    'if (typeof raw.readOnly !== "boolean" || typeof raw.requiresApproval !== "boolean") return null;',
    "if (raw.readOnly && raw.requiresApproval) return null;",
    'const hasInputSchema = Object.prototype.hasOwnProperty.call(raw, "inputSchema");',
    "if (requireInputSchema && !hasInputSchema) return null;",
    'if (hasInputSchema && (!raw.inputSchema || typeof raw.inputSchema !== "object" || Array.isArray(raw.inputSchema))) return null;',
    "if (raw.maxModelResultBytes !== undefined && (!Number.isSafeInteger(raw.maxModelResultBytes) || (raw.maxModelResultBytes as number) < 0)) return null;",
    'const executionMode = raw.executionMode === "sequential" || raw.executionMode === "parallel" ? raw.executionMode : undefined;',
    "if (raw.executionMode !== undefined && executionMode === undefined) return null;",
    "const title = safeTitle(raw.title);",
    "const annotations = safeAnnotations(raw.annotations);",
    "name: raw.name, description, readOnly: raw.readOnly, requiresApproval: raw.requiresApproval,",
    "...(executionMode ? { executionMode } : {}),",
    "...(title ? { title } : {}),",
    "...(annotations ? { annotations } : {}),",
    "export function toolListWithinLimit(value: unknown): value is unknown[] {",
    "return Array.isArray(value) && value.length <= MAX_TOOL_COUNT;",
    "export function uniqueToolNames(items: { name: string }[]): boolean {",
    "return new Set(items.map(item => item.name)).size === items.length;",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { toolSummaryOf, toolListWithinLimit, uniqueToolNames, toolAnnotationHints } = await import(pathToFileURL(process.argv[1]).href);
const shape = summary => summary === null ? null : {
  name: summary.name,
  descriptionLength: summary.description.length,
  readOnly: summary.readOnly,
  requiresApproval: summary.requiresApproval,
  executionMode: summary.executionMode ?? null,
  title: summary.title ?? null,
  annotations: summary.annotations ?? null,
  hints: toolAnnotationHints(summary.annotations),
  keys: Object.keys(summary).sort(),
};
const writeAnnotations = { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: true };
const readAnnotations = { readOnlyHint: true, destructiveHint: false, idempotentHint: false, openWorldHint: true };
const valid = { name: "boss_hr_greet", description: "打招呼", readOnly: false, requiresApproval: true, inputSchema: { type: "object" } };
const attempt = (value, requireInputSchema = false) => shape(toolSummaryOf(value, requireInputSchema));
const result = {
  descriptors: [
    attempt(null),
    attempt([]),
    attempt("tool"),
    attempt(valid),
    attempt({ ...valid, name: "" }),
    attempt({ ...valid, name: "x".repeat(64) }),
    attempt({ ...valid, name: "x".repeat(65) }),
    attempt({ ...valid, name: "has space" }),
    attempt({ ...valid, name: "has.dot" }),
    attempt({ ...valid, name: 42 }),
    attempt({ ...valid, description: 42 }),
    attempt({ ...valid, description: "" }),
    attempt({ ...valid, description: "  " }),
    attempt({ ...valid, description: "x".repeat(700) }),
    attempt({ ...valid, readOnly: undefined }),
    attempt({ ...valid, requiresApproval: "yes" }),
    attempt({ ...valid, inputSchema: undefined }, true),
    attempt({ ...valid, inputSchema: [] }),
    attempt({ ...valid, inputSchema: undefined }, false),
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
    attempt({ ...valid, title: "打招呼" }),
    attempt({ ...valid, title: "  打招呼  " }),
    attempt({ ...valid, title: "x".repeat(129) }),
    attempt({ ...valid, title: 42 }),
    attempt({ ...valid, title: "   " }),
    attempt({ ...valid, annotations: writeAnnotations }),
    attempt({ ...valid, annotations: readAnnotations }),
    attempt({ ...valid, annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true } }),
    attempt({ ...valid, annotations: { ...writeAnnotations, extra: true } }),
    attempt({ ...valid, annotations: { ...writeAnnotations, openWorldHint: "true" } }),
    attempt({ ...valid, annotations: [] }),
    attempt({ ...valid, name: "bad\u202Ename" }),
    attempt({ ...valid, readOnly: true, requiresApproval: true }),
    attempt({ ...valid, description: "a\u202Eb\u200Bc\u2066d\u0000e" }),
  ],
  limits: [
    toolListWithinLimit([]),
    toolListWithinLimit(Array.from({ length: 256 }, (_, i) => ({ name: `t${i}` }))),
    toolListWithinLimit(Array.from({ length: 257 }, (_, i) => ({ name: `t${i}` }))),
    toolListWithinLimit("not an array"),
    toolListWithinLimit(null),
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
    "name": "boss_hr_greet", "descriptionLength": 3, "readOnly": False, "requiresApproval": True,
    "executionMode": None, "title": None, "annotations": None, "hints": [],
    "keys": ["description", "name", "readOnly", "requiresApproval"],
}


def _base(**overrides):
    merged = dict(BASE)
    merged.update(overrides)
    return merged


EXPECTED_DESCRIPTORS = (
    None,                                          # 1: null
    None,                                          # 2: []
    None,                                          # 3: "tool"
    _base(),                                       # 4: valid
    None,                                          # 5: name: ""
    _base(name="x" * 64),                          # 6: name: "x"*64
    None,                                          # 7: name: "x"*65
    None,                                          # 8: name: "has space"
    None,                                          # 9: name: "has.dot"
    None,                                          # 10: name: 42
    None,                                          # 11: description: 42
    _base(descriptionLength=0),                    # 12: description: ""
    _base(descriptionLength=0),                    # 13: description: "  "
    _base(descriptionLength=601),                  # 14: description: "x"*700
    None,                                          # 15: readOnly: undefined
    None,                                          # 16: requiresApproval: "yes"
    None,                                          # 17: inputSchema: undefined, requireInputSchema=true
    None,                                          # 18: inputSchema: []
    None,                                          # 19: inputSchema: undefined, requireInputSchema=false
    _base(),                                       # 20: maxModelResultBytes: undefined
    _base(),                                       # 21: maxModelResultBytes: 0
    None,                                          # 22: maxModelResultBytes: -1
    None,                                          # 23: maxModelResultBytes: 1.5
    None,                                          # 24: maxModelResultBytes: "10"
    _base(executionMode="sequential", keys=["description", "executionMode", "name", "readOnly", "requiresApproval"]),  # 25
    _base(executionMode="parallel", keys=["description", "executionMode", "name", "readOnly", "requiresApproval"]),    # 26
    None,                                          # 27: executionMode: "batch"
    _base(),                                       # 28: executionMode: undefined
    _base(),                                       # 29: extra: true
    _base(title="打招呼", keys=["description", "name", "readOnly", "requiresApproval", "title"]),  # 30: title
    _base(title="打招呼", keys=["description", "name", "readOnly", "requiresApproval", "title"]),  # 31: trimmed title
    _base(title="x" * 128 + "…", keys=["description", "name", "readOnly", "requiresApproval", "title"]),  # 32: title truncate
    _base(),                                       # 33: title non-string ignored
    _base(),                                       # 34: title blank ignored
    _base(annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
          hints=["写操作", "破坏性", "非幂等", "外部"],
          keys=["annotations", "description", "name", "readOnly", "requiresApproval"]),  # 35: write annotations
    _base(annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
          hints=["非幂等", "外部"],
          keys=["annotations", "description", "name", "readOnly", "requiresApproval"]),  # 36: readonly annotations
    _base(),                                       # 37: missing annotation key ignored
    _base(),                                       # 38: extra annotation key ignored
    _base(),                                       # 39: non-bool annotation ignored
    _base(),                                       # 40: annotation array ignored
    None,                                          # 41: name with bidi control
    None,                                          # 42: readOnly && requiresApproval conflict
    _base(descriptionLength=9),                    # 43: description controls/Cf replaced with spaces
)
EXPECTED_LIMITS = (True, True, False, False, False)
EXPECTED_UNIQUE = (True, True, False, False, True, False)
LABELS = {"descriptors": "条目", "limits": "清单上限", "unique": "重名"}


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
    return (_compare(payload["descriptors"], EXPECTED_DESCRIPTORS, LABELS["descriptors"])
            + _compare(payload["limits"], EXPECTED_LIMITS, LABELS["limits"])
            + _compare(payload["unique"], EXPECTED_UNIQUE, LABELS["unique"]))


def _check_behaviors() -> int:
    return _compare_all(_node_matrix())


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_tool_catalog.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_tool_catalog.py")
    if "共 51 项结构、51 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_tool_catalog.py 检查 51 项结构、51 项行为")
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
