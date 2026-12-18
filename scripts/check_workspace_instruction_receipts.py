#!/usr/bin/env python3
"""核对工作区说明回执的状态、字节数、摘要与保存结果判定。

`workspaceInstructions.ts` 被技能与工具页和上下文面板编辑器共用：状态只允许四种
枚举，字节数允许 `null` 但否则必须是非负安全整数，摘要允许 `null` 但否则必须是
64 位小写十六进制，保存回执只接受 `loaded` / `empty` 并携带正整数上限、非空路径
与有效摘要。同时核对协议字段、桌面桥接传参、主进程精确参数白名单，以及
`WORKSPACE_INSTRUCTIONS_CONFLICT` 能经主进程保留并在渲染层解包。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/workspaceInstructions.ts"
PROTOCOL = "packages/protocol/src/index.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
SECURITY = "apps/desktop/src/main/security.ts"
EDITOR = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
SECTION = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx"
RPC_ERRORS = "apps/desktop/src/main/rpcErrors.ts"
RPC_UNWRAP = "apps/desktop/src/renderer/src/data/harnessRpcErrors.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    'const STATUSES: ReadonlySet<string> = new Set(["loaded", "empty", "too_large", "unreadable"]);',
    "export function workspaceInstructionStatusOf(value: unknown): WorkspaceInstructionsState[\"status\"] | null {",
    "return typeof value === \"string\" && STATUSES.has(value)",
    "? value as WorkspaceInstructionsState[\"status\"] : null;",
    "export function workspaceInstructionBytesOf(value: unknown): number | null | undefined {",
    "if (value === null) return null;",
    'if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) return value;',
    "return undefined;",
    "export function workspaceInstructionDigestOf(value: unknown): string | null | undefined {",
    'if (typeof value === "string" && /^[a-f0-9]{64}$/.test(value)) return value;',
    "export function workspaceInstructionWriteOf(value: unknown): WorkspaceInstructionsWriteResponse | null {",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return null;',
    "const status = workspaceInstructionStatusOf(raw.status);",
    'if (status !== "loaded" && status !== "empty") return null;',
    "const bytes = workspaceInstructionBytesOf(raw.bytes);",
    "if (bytes === null || bytes === undefined) return null;",
    'if (typeof raw.limitBytes !== "number" || !Number.isSafeInteger(raw.limitBytes) || raw.limitBytes <= 0) return null;',
    'if (typeof raw.path !== "string" || !raw.path || raw.path.length > 4096) return null;',
    "const digest = workspaceInstructionDigestOf(raw.digest);",
    "if (digest === null || digest === undefined) return null;",
    "return { path: raw.path, bytes, status, limitBytes: raw.limitBytes, digest };",
)

PROTOCOL_FRAGMENTS = (
    "export interface WorkspaceInstructionsText {",
    "  /** 原始文件字节的 SHA-256（64 位小写十六进制）；无文件、无法读取原始字节或超过摘要核对上限时为 `null`。 */",
    "  digest: string | null;",
    " * `expectedDigest` 必须与当前原始文件摘要（64 位小写十六进制）一致；仅无候选文件时允许传 `null` 创建。",
    "export interface WorkspaceInstructionsWriteParams {",
    "  content: string;",
    "  expectedDigest: string | null;",
    "export interface WorkspaceInstructionsWriteResponse {",
    "  digest: string;",
    "WORKSPACE_INSTRUCTIONS_CONFLICT",
)

BRIDGE_FRAGMENTS = (
    "export const writeWorkspaceInstructions = (content: string, expectedDigest: string | null): Promise<WorkspaceInstructionsWriteResponse> =>",
    "contextRequest(ClientMethods.contextInstructionsWrite, { content, expectedDigest });",
)

SECURITY_FRAGMENTS = (
    "function validWorkspaceInstructionsWrite(params: unknown): params is { content: string; expectedDigest: string | null } {",
    "const keys = Reflect.ownKeys(params);",
    'Object.hasOwn(params, "content") && Object.hasOwn(params, "expectedDigest")',
    'typeof params.content === "string" && Buffer.byteLength(params.content, "utf8") <= 8 * 1024',
    "params.expectedDigest === null ||",
    '(typeof params.expectedDigest === "string" && /^[a-f0-9]{64}$/.test(params.expectedDigest)))',
    'if (payload.method === "context/instructions/write" && !validWorkspaceInstructionsWrite(params)) {',
)

EDITOR_FRAGMENTS = (
    'import { workspaceInstructionBytesOf, workspaceInstructionDigestOf, workspaceInstructionStatusOf, workspaceInstructionWriteOf } from "../data/workspaceInstructions";',
    "const [baselineDigest, setBaselineDigest] = useState<string | null>(null);",
    "const digest = workspaceInstructionDigestOf(value?.digest);",
    "|| digest === undefined) {",
    "setBaselineDigest(digest);",
    "const baselineMatches = info !== null && baselineDigest === info.digest;",
    "const canSave = info !== null && baselineMatches",
    'const saveBlockedReason = info === null || canSave ? "" : !baselineMatches',
    "const expectedDigest = baselineDigest;",
    "const response = await writeWorkspaceInstructions(payload, expectedDigest);",
    "setBaselineDigest(saved.digest);",
    '&& (data as { code?: unknown }).code === "WORKSPACE_INSTRUCTIONS_CONFLICT");',
    "setError(isInstructionsConflict(cause)",
    "const reloadFocus = useRef(false);",
    "reloadFocus.current = true;",
    'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-instructions-reload]") ?? null;',
    'data-instructions-reload onClick={reload} disabled={loading || saving || !props.connected}>{loading ? "正在读取…" : "重新读取"}</button>',
    "内核中的工作区说明已更新；已保留你尚未保存的修改，可按最新摘要重新保存。",
    "内核中的工作区说明已删除；已保留你尚未保存的修改，保存将重新创建文件。",
    "内核中的工作区说明已在重新连接后更新；已保留你尚未保存的修改，请重新读取核对后再保存。",
    "已重新读取内核中的工作区说明。",
)

SECTION_FRAGMENTS = (
    'import { workspaceInstructionBytesOf, workspaceInstructionDigestOf, workspaceInstructionStatusOf } from "../data/workspaceInstructions";',
    "|| workspaceInstructionDigestOf(value.digest) === undefined",
)

RPC_FRAGMENTS = (
    '"context/instructions/write",',
    "if (preservesRpcError(request.method) && error instanceof HarnessRpcError && error.code !== -32603) {",
    "return { __harnessRpcError: { code: error.code, message: error.message, data: error.data } };",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const {
  workspaceInstructionStatusOf, workspaceInstructionBytesOf, workspaceInstructionDigestOf, workspaceInstructionWriteOf,
} = await import(pathToFileURL(process.argv[1]).href);
const { preservesRpcError } = await import(pathToFileURL(process.argv[2]).href);
const { throwIfHarnessRpcError } = await import(pathToFileURL(process.argv[3]).href);
const digest = "0123456789abcdef".repeat(4);
const write = over => workspaceInstructionWriteOf({
  path: "AGENTS.md", bytes: 12, status: "loaded", limitBytes: 32768, digest, ...over,
});
let rejected;
try {
  throwIfHarnessRpcError({
    __harnessRpcError: {
      code: -32004,
      message: "工作区说明内容已变化，请刷新后重试",
      data: { code: "WORKSPACE_INSTRUCTIONS_CONFLICT" },
    },
  });
} catch (error) {
  rejected = error;
}
const result = {
  statuses: ["loaded", "empty", "too_large", "unreadable", "RUNNING", "", null, 42, {}]
    .map(workspaceInstructionStatusOf),
  bytes: [
    0, 123, null, -1, 1.5, "12", undefined, Number.MAX_SAFE_INTEGER,
    Number.POSITIVE_INFINITY, Number.NaN,
  ].map(workspaceInstructionBytesOf),
  digests: [
    null, digest, "a".repeat(64), "A".repeat(64), "a".repeat(63), "a".repeat(65),
    "g".repeat(64), 42, undefined, {}, true,
  ].map(workspaceInstructionDigestOf),
  writes: [
    write({}),
    write({ status: "empty", bytes: 0 }),
    workspaceInstructionWriteOf(null),
    workspaceInstructionWriteOf([]),
    write({ status: "too_large" }),
    write({ status: undefined }),
    write({ bytes: null }),
    write({ bytes: undefined }),
    write({ bytes: -1 }),
    write({ limitBytes: 0 }),
    write({ limitBytes: -1 }),
    write({ limitBytes: 1.5 }),
    write({ limitBytes: "32768" }),
    write({ limitBytes: undefined }),
    write({ path: "" }),
    write({ path: "x".repeat(4097) }),
    write({ path: 42 }),
    write({ extra: "ignored" }),
    write({ digest: null }),
    write({ digest: undefined }),
    write({ digest: "A".repeat(64) }),
    write({ digest: "a".repeat(63) }),
    write({ digest: "a".repeat(65) }),
    write({ digest: "g".repeat(64) }),
    write({ digest: 42 }),
    write({ digest: "" }),
  ],
  rpc: [
    preservesRpcError("context/instructions/write"),
    preservesRpcError("context/instructions/unknown"),
    rejected?.rpcError === true,
    rejected?.code,
    rejected?.message,
    rejected?.data?.code,
  ],
};
process.stdout.write(JSON.stringify(result));
"""

EXPECTED_STATUSES = (
    "loaded", "empty", "too_large", "unreadable", None, None, None, None, None,
)
EXPECTED_BYTES = (
    0, 123, None, None, None, None, None, 9007199254740991, None, None,
)
DIGEST = "0123456789abcdef" * 4
EXPECTED_DIGESTS = (
    None, DIGEST, "a" * 64, None, None, None, None, None, None, None, None,
)
LOADED = {"path": "AGENTS.md", "bytes": 12, "status": "loaded", "limitBytes": 32768, "digest": DIGEST}
EMPTY = {"path": "AGENTS.md", "bytes": 0, "status": "empty", "limitBytes": 32768, "digest": DIGEST}
EXPECTED_WRITES = (
    LOADED,
    EMPTY,
    *((None,) * 15),
    LOADED,
    *((None,) * 8),
)
EXPECTED_RPC = (
    True,
    False,
    True,
    -32004,
    "工作区说明内容已变化，请刷新后重试",
    "WORKSPACE_INSTRUCTIONS_CONFLICT",
)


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
                str(ROOT / TARGET), str(ROOT / RPC_ERRORS), str(ROOT / RPC_UNWRAP),
            ],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 工作区说明试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 工作区说明试算失败，请核对 Node.js 24+ 与 workspaceInstructions.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的工作区说明结果") from None
    for key in ("statuses", "bytes", "digests", "writes", "rpc"):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"工作区说明{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"工作区说明{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _check_behaviors() -> int:
    payload = _node_matrix()
    checked = 0
    checked += _compare(payload["statuses"], EXPECTED_STATUSES, "状态枚举")
    checked += _compare(payload["bytes"], EXPECTED_BYTES, "字节数")
    checked += _compare(payload["digests"], EXPECTED_DIGESTS, "摘要")
    checked += _compare(payload["writes"], EXPECTED_WRITES, "保存回执")
    checked += _compare(payload["rpc"], EXPECTED_RPC, "冲突错误透传")
    return checked


def _check_structure() -> int:
    count = _expect(FRAGMENTS, _read(TARGET), TARGET)
    for path, fragments in (
        (PROTOCOL, PROTOCOL_FRAGMENTS),
        (BRIDGE, BRIDGE_FRAGMENTS),
        (SECURITY, SECURITY_FRAGMENTS),
        (EDITOR, EDITOR_FRAGMENTS),
        (SECTION, SECTION_FRAGMENTS),
        (HARNESS, RPC_FRAGMENTS[1:]),
    ):
        count += _expect(fragments, _read(path), path)
    count += _expect(RPC_FRAGMENTS[:1], _read(RPC_ERRORS), RPC_ERRORS)
    editor = _read(EDITOR)
    keep_draft = editor.find("if (keepDraft) {")
    manual_reload = editor.find("if (manualReload) {")
    baseline_update = editor.find("setBaselineDigest(digest);")
    if min(keep_draft, manual_reload, baseline_update) < 0 or not keep_draft < manual_reload < baseline_update:
        raise ValueError(f"{EDITOR} 重连保留草稿时不能提前推进摘要基线")
    count += 1
    # 摘要基线只有三条受控更新点：显式重新读取、未保留草稿的重读，以及保存结果未确认后的
    # 重读结算（`reconcileUnconfirmedSave`）。第三处必须落在该函数之后，避免在别处静默推进。
    reconcile = editor.find("const reconcileUnconfirmedSave = (payload: string, attempt: number) => {")
    updates = [index for index in range(len(editor)) if editor.startswith("setBaselineDigest(digest);", index)]
    if len(updates) != 3 or reconcile < 0 or updates[2] <= reconcile:
        raise ValueError(f"{EDITOR} 只能在显式重新读取、未保留草稿或保存未确认重读结算时更新摘要基线")
    count += 1
    return count


def _check_documentation(structure: int, behavior: int) -> int:
    docs = _read(DOCS)
    if "`check_workspace_instruction_receipts.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_instruction_receipts.py")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(
            f"{DOCS} 需说明 check_workspace_instruction_receipts.py 检查 "
            f"{structure} 项结构、{behavior} 项行为"
        )
    return 2


def check_workspace_instruction_receipts() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_instruction_receipts()
    except (OSError, ValueError) as error:
        print(f"工作区说明规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工作区说明规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
