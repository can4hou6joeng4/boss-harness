#!/usr/bin/env python3
"""核对导出弹窗的目标固定、回执失效、明文确认、默认值记忆与内核错误文案。

导出会写出包含会话内容的文件，弹窗必须固定打开时的目标会话；切换目标要让旧回执
失效，保存期间锁定选项与关闭入口；包含工具结果明文必须二次确认，请求只能携带固定
字段。这里固定这些顺序与反向条件，避免重构把旧回执写到新目标或绕过确认。
默认值只能保存视图与格式两个枚举，任一值非法整体回退，且不得夹带会话或路径。
`rpcError()` 只保留原始消息与内核错误元数据，截断与错误码后缀交给共用错误文案。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DIALOG = "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
DEFAULTS = "apps/desktop/src/renderer/src/data/exportDefaults.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
SHARED = "packages/shared/src/index.ts"
DOCUMENT = "docs/TECHNICAL_REFERENCE.md"

DIALOG_FRAGMENTS = (
    "export interface ExportTarget { threadId: string; title: string }",
    'import { formatCount } from "@boss-harness/shared";',
    "function rpcError(value: unknown): Error | null {",
    "const rpc = (value as { __harnessRpcError?: { code?: unknown; message?: unknown; data?: unknown } }).__harnessRpcError;",
    'const message = typeof rpc?.message === "string" && rpc.message.trim() ? rpc.message : "内核拒绝了导出请求";',
    "const error = new Error(message);",
    'if (typeof rpc?.code === "number") {',
    "Object.assign(error, { rpcError: true, code: rpc.code, data: rpc.data });",
    "return error;",
    "const targetId = target?.threadId ?? null;",
    "const previousTargetId = useRef(targetId);",
    "if (previousTargetId.current === targetId) return;",
    "previousTargetId.current = targetId;",
    "version.current += 1;",
    'const effectiveView: ExportView = branchViews ? view : "log";',
    'const saving = status.kind === "saving";',
    "const requestClose = () => { if (!saving) onClose(); };",
    "const blocked = !connected || !window.boss?.exportSession || saving || (includeToolResults && !acknowledged);",
    "const mine = ++version.current;",
    "const response: unknown = await window.boss.exportSession({ threadId, view: effectiveView, format, includeToolResults,",
    "acknowledgePlaintext: includeToolResults && acknowledged });",
    "if (version.current !== mine) return;",
    "const failure = rpcError(response);",
    "const result = savedExportResult(response);",
    "setStatus(result.saved ? { kind: \"saved\", result } : { kind: \"canceled\" });",
    'const message = error instanceof Error && error.message ? harnessErrorText(error) : "导出失败";',
    '<ModalSurface title="导出会话" onClose={requestClose} className="context-panel export-dialog" closeDisabled={saving}>',
    'aria-label="导出范围"',
    'aria-label="导出格式"',
    "Markdown（便于阅读与粘贴）",
    "HTML（自包含，可用浏览器打开与打印）",
    "JSON（结构化，便于工具处理）",
    "data-export-include",
    "setIncludeToolResults(event.target.checked); setAcknowledged(false);",
    "data-export-ack",
    "我了解风险，仍要包含明文",
    "data-export-risk",
    "当前桌面外壳不支持会话导出，请更新桌面端后重试。",
    "本地内核未连接，暂不能导出。",
    'data-export-status="saved"',
    "status.result.truncated",
    'status.result.toolResults === "included"',
    "status.result.permissionsUnchanged",
    'data-export-status="permissions"',
    'data-export-status="canceled"',
    'data-export-status="error"',
    "已取消保存，未写入文件。",
    "number(status.result.exportedTurnCount)",
    "data-export-owner={threadId}",
    "data-export-reveal",
    'const [revealStatus, setRevealStatus] = useState<"idle" | "shown" | "missing">("idle");',
    '}, [status, targetId, clipboard.reset]);',
    "const reveal = async () => {",
    "const shown = await window.boss?.revealExported?.();",
    'setRevealStatus(shown ? "shown" : "missing");',
    "onClick={() => { void reveal(); }}",
    'data-export-reveal-status="shown"',
    'data-export-reveal-status="missing"',
    "已在文件管理器中显示。",
    "未能定位文件，请按保存的文件名手动打开。",
    'import { useClipboardCopy } from "../data/clipboardCopy";',
    "const clipboard = useClipboardCopy();",
    "data-export-copy-name",
    'void clipboard.copy(status.result.fileName, "export-file")',
    'data-export-copy-feedback="ok"',
    'data-export-copy-feedback="error"',
    "已复制文件名。",
    "复制失败：{clipboard.feedback.reason}",
    "const [initialDefaults] = useState(readExportDefaults);",
    "const [view, setView] = useState<ExportView>(initialDefaults.view);",
    "const [format, setFormat] = useState<ExportFormat>(initialDefaults.format);",
    "if (result.saved) rememberExportDefaults(view, format);",
)

DEFAULTS_FRAGMENTS = (
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    "export interface ExportDefaults {",
    'view: "branch" | "log";',
    'format: "markdown" | "json" | "html";',
    "export const EXPORT_DEFAULTS_KEY = `${UI_STORAGE_PREFIX}exportDefaults`;",
    'export const DEFAULT_EXPORT_DEFAULTS: ExportDefaults = { view: "branch", format: "markdown" };',
    "export function parseExportDefaults(raw: string | null | undefined): ExportDefaults {",
    'if (typeof raw !== "string") return DEFAULT_EXPORT_DEFAULTS;',
    "value = JSON.parse(raw);",
    "if (!valid || !formatValid) return DEFAULT_EXPORT_DEFAULTS;",
    "export function serializeExportDefaults(view: ExportDefaults[\"view\"], format: ExportDefaults[\"format\"]): string {",
    "return JSON.stringify({ view, format });",
    "export function readExportDefaults(): ExportDefaults {",
    "return parseExportDefaults(localStorage.getItem(EXPORT_DEFAULTS_KEY));",
    "export function rememberExportDefaults(view: ExportDefaults[\"view\"], format: ExportDefaults[\"format\"]): void {",
    "localStorage.setItem(EXPORT_DEFAULTS_KEY, serializeExportDefaults(view, format));",
)

NODE_SCRIPT = r"""
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const require = createRequire(process.cwd() + "/");
const ts = require("typescript");
const dialogFile = process.argv[1];
const bridgeFile = process.argv[2];
const sharedUrl = pathToFileURL(process.argv[3]).href;
const dialogTree = ts.createSourceFile(dialogFile, readFileSync(dialogFile, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
let rpcSource = null;
for (const statement of dialogTree.statements) {
  if (ts.isFunctionDeclaration(statement) && statement.name?.text === "rpcError") {
    rpcSource = statement.getText(dialogTree);
  }
}
const bridgeTree = ts.createSourceFile(bridgeFile, readFileSync(bridgeFile, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
let limitSource = null;
let sliceSource = null;
let errorTextSource = null;
for (const statement of bridgeTree.statements) {
  if (ts.isVariableStatement(statement)) {
    for (const declaration of statement.declarationList.declarations) {
      if (ts.isIdentifier(declaration.name) && declaration.name.text === "HARNESS_ERROR_TEXT_LIMIT"
          && declaration.initializer && ts.isNumericLiteral(declaration.initializer)) {
        limitSource = statement.getText(bridgeTree);
      }
    }
  }
  if (ts.isFunctionDeclaration(statement)) {
    if (statement.name?.text === "sliceCodePoints") sliceSource = statement.getText(bridgeTree);
    if (statement.name?.text === "harnessErrorText") errorTextSource = statement.getText(bridgeTree);
  }
}
if (!rpcSource || !limitSource || !sliceSource || !errorTextSource) {
  process.stdout.write(JSON.stringify({ error: "无法从导出弹窗或内核错误文案提取所需函数" }));
  process.exit(0);
}
const directory = mkdtempSync(join(tmpdir(), "export-dialog-rpc-"));
try {
  const modulePath = join(directory, "exportDialogRpc.ts");
  writeFileSync(modulePath, [
    `import { codePointLength, stripIpcErrorWrapper } from ${JSON.stringify(sharedUrl)};`,
    rpcSource,
    limitSource,
    sliceSource,
    errorTextSource,
    "export { rpcError };",
  ].join("\n"));
  const { rpcError, harnessErrorText } = await import(pathToFileURL(modulePath).href);
  const E = "😀";
  const C = "中";
  const fallback = "内核拒绝了导出请求";
  const suffix = "（内核 -32000 / BAD）";
  const wrapped = body => `Error invoking remote method 'boss:export': Error: ${body}`;
  const rpc = value => ({ __harnessRpcError: value });
  const failure = value => {
    const error = rpcError(value);
    return error instanceof Error && error.message ? harnessErrorText(error) : "导出失败";
  };
  const rawError = rpcError(rpc({ message: "raw", code: -32000, data: { code: "BAD" } }));
  const missingError = rpcError(rpc({}));
  const stringCodeError = rpcError(rpc({ message: "boom", code: "-32000", data: { code: "BAD" } }));
  const long = E.repeat(301);
  const longError = rpcError(rpc({ message: long }));
  const emoji301 = failure(rpc({ message: E.repeat(301) }));
  const codedEmoji = failure(rpc({ message: E.repeat(300), code: -32000, data: { code: "BAD" } }));
  const result = {
    ignored: [
      rpcError(null),
      rpcError(undefined),
      rpcError("boom"),
      rpcError(42),
      rpcError({}),
      rpcError({ saved: true }),
    ],
    fallback: [
      failure(rpc({})),
      failure(rpc(null)),
      failure(rpc({ message: 42 })),
      failure(rpc({ message: "" })),
      failure(rpc({ message: "   " })),
      failure(rpc({ code: -32000 })),
      failure(rpc({ message: "", code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "  ", code: 0, data: { code: "ZERO" } })),
    ],
    plain: [
      failure(rpc({ message: "boom" })),
      failure(rpc({ message: "x".repeat(300) })),
      failure(rpc({ message: "x".repeat(301) })),
      failure(rpc({ message: E.repeat(300) })),
      failure(rpc({ message: E.repeat(301) })),
      failure(rpc({ message: C.repeat(300) })),
      failure(rpc({ message: C.repeat(301) })),
      failure(rpc({ message: "a".repeat(299) + E })),
      failure(rpc({ message: "a".repeat(300) + E })),
      failure(rpc({ message: "a".repeat(298) + E + "y" })),
      failure(rpc({ message: "a".repeat(298) + E + "yz" })),
      failure(rpc({ message: "  " + E.repeat(301) + "  " })),
      failure(rpc({ message: wrapped("boom") })),
      failure(rpc({ message: wrapped(E.repeat(301)) })),
    ],
    rpc: [
      failure(rpc({ message: "boom", code: -32000 })),
      failure(rpc({ message: "boom", code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "boom", code: 0, data: { code: "ZERO" } })),
      failure(rpc({ message: "boom", code: -32000, data: { code: 42 } })),
      failure(rpc({ message: "boom", code: -32000, data: null })),
      failure(rpc({ message: wrapped("boom"), code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "x".repeat(300), code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "x".repeat(301), code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: E.repeat(300), code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: E.repeat(301), code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "a".repeat(299) + E, code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "a".repeat(300) + E, code: -32000, data: { code: "BAD" } })),
      failure(rpc({ message: "boom", code: "-32000", data: { code: "BAD" } })),
    ],
    shapes: [
      [rawError instanceof Error, rawError.message, rawError.rpcError ?? null, rawError.code ?? null, rawError.data?.code ?? null],
      [missingError instanceof Error, missingError.message, missingError.rpcError ?? null, missingError.code ?? null],
      [stringCodeError.rpcError ?? null, stringCodeError.code ?? null],
      [longError.message === long, [...longError.message].length],
      [emoji301.isWellFormed(), emoji301.length, [...emoji301].length, emoji301.endsWith("…")],
      [codedEmoji.isWellFormed(), [...codedEmoji].length, codedEmoji.length === 600 + suffix.length,
        codedEmoji.startsWith(E.repeat(300) + suffix)],
    ],
  };
  process.stdout.write(JSON.stringify(result));
} finally {
  rmSync(directory, { recursive: true, force: true });
}
"""

EMOJI = "😀"
EXPORT_RPC_FALLBACK = "内核拒绝了导出请求"
EXPORT_RPC_SUFFIX = "（内核 -32000 / BAD）"

EXPECTED = {
    "ignored": (None, None, None, None, None, None),
    "fallback": (
        EXPORT_RPC_FALLBACK,
        EXPORT_RPC_FALLBACK,
        EXPORT_RPC_FALLBACK,
        EXPORT_RPC_FALLBACK,
        EXPORT_RPC_FALLBACK,
        f"{EXPORT_RPC_FALLBACK}（内核 -32000）",
        f"{EXPORT_RPC_FALLBACK}{EXPORT_RPC_SUFFIX}",
        f"{EXPORT_RPC_FALLBACK}（内核 0 / ZERO）",
    ),
    "plain": (
        "boom",
        "x" * 300,
        "x" * 300,
        EMOJI * 300,
        EMOJI * 300,
        "中" * 300,
        "中" * 300,
        "a" * 299 + EMOJI,
        "a" * 300,
        "a" * 298 + EMOJI + "y",
        "a" * 298 + EMOJI + "y",
        "  " + EMOJI * 298,
        "boom",
        EMOJI * 300,
    ),
    "rpc": (
        "boom（内核 -32000）",
        f"boom{EXPORT_RPC_SUFFIX}",
        "boom（内核 0 / ZERO）",
        "boom（内核 -32000）",
        "boom（内核 -32000）",
        f"boom{EXPORT_RPC_SUFFIX}",
        "x" * 300 + EXPORT_RPC_SUFFIX,
        "x" * 300 + EXPORT_RPC_SUFFIX,
        EMOJI * 300 + EXPORT_RPC_SUFFIX,
        EMOJI * 300 + EXPORT_RPC_SUFFIX,
        "a" * 299 + EMOJI + EXPORT_RPC_SUFFIX,
        "a" * 300 + EXPORT_RPC_SUFFIX,
        "boom",
    ),
    "shapes": (
        [True, "raw", True, -32000, "BAD"],
        [True, EXPORT_RPC_FALLBACK, None, None],
        [None, None],
        [True, 301],
        [True, 600, 300, False],
        [True, 300 + len(EXPORT_RPC_SUFFIX), True, True],
    ),
}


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


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _run_node() -> dict:
    try:
        result = subprocess.run(
            [
                "node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT,
                str(ROOT / DIALOG), str(ROOT / BRIDGE), str(ROOT / SHARED),
            ],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 导出错误文案试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 导出错误文案试算失败，请核对 Node.js 24+、typescript 与相关源码"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的导出错误文案结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回导出错误文案矩阵")
    if payload.get("error"):
        raise ValueError(str(payload["error"]))
    return payload


def _compare_errors(payload: dict) -> int:
    total = 0
    for key, expected in EXPECTED.items():
        actual = payload.get(key)
        if not isinstance(actual, list):
            raise ValueError(f"Node 未返回 {key} 列表")
        if len(actual) != len(expected):
            raise ValueError(f"导出错误文案 {key} 用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
        for index, (got, want) in enumerate(zip(actual, expected)):
            if got != want:
                raise ValueError(
                    f"导出错误文案 {key} 第 {index + 1} 个用例不符："
                    f"期望 {_brief(want)}，实际 {_brief(got)}"
                )
        total += len(expected)
    return total


def _check_export_dialog_structure() -> int:
    dialog = _read(DIALOG)
    defaults = _read(DEFAULTS)
    harness = _read(HARNESS)
    checked = 0
    checked += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    checked += _expect(DEFAULTS_FRAGMENTS, defaults, DEFAULTS)
    # 目标切换：先记录目标，再递增版本使旧回执失效。
    checked += _ordered(
        (
            "const targetId = target?.threadId ?? null;",
            "const previousTargetId = useRef(targetId);",
            "if (previousTargetId.current === targetId) return;",
            "previousTargetId.current = targetId;",
            "version.current += 1;",
        ),
        dialog,
        DIALOG,
    )
    # 保存前先占版本，回执必须核对版本，失败与成功都按固定状态落库。
    checked += _ordered(
        (
            "const mine = ++version.current;",
            "const response: unknown = await window.boss.exportSession({",
            "if (version.current !== mine) return;",
            "const failure = rpcError(response);",
            "const result = savedExportResult(response);",
            'setStatus(result.saved ? { kind: "saved", result } : { kind: "canceled" });',
        ),
        dialog,
        DIALOG,
    )
    # 模板：关闭入口经 requestClose，保存期间关闭按钮禁用。
    checked += _ordered(
        (
            "const requestClose = () => { if (!saving) onClose(); };",
            '<ModalSurface title="导出会话" onClose={requestClose}',
            "closeDisabled={saving}>",
        ),
        dialog,
        DIALOG,
    )
    # 明文：勾选后先清空确认，确认框只在勾选后出现。
    checked += _ordered(
        (
            "data-export-include",
            "setIncludeToolResults(event.target.checked); setAcknowledged(false);",
            "data-export-ack",
            "我了解风险，仍要包含明文",
        ),
        dialog,
        DIALOG,
    )
    # 默认值：先读取初始视图与格式，保存成功后才记住本次实际选择，不得提前写回。
    checked += _ordered(
        (
            "const [initialDefaults] = useState(readExportDefaults);",
            "const [view, setView] = useState<ExportView>(initialDefaults.view);",
            "const [format, setFormat] = useState<ExportFormat>(initialDefaults.format);",
            "if (result.saved) rememberExportDefaults(view, format);",
            'setStatus(result.saved ? { kind: "saved", result } : { kind: "canceled" });',
        ),
        dialog,
        DIALOG,
    )
    # 揭示：先按主进程布尔结果落状态，按钮经 reveal 调用，不直接丢弃结果。
    checked += _ordered(
        (
            "const reveal = async () => {",
            "const shown = await window.boss?.revealExported?.();",
            'setRevealStatus(shown ? "shown" : "missing");',
        ),
        dialog,
        DIALOG,
    )
    # 主进程揭示：只操作自己记录的保存路径；文件已不在时返回 false，让渲染层给出「未能定位」。
    # 先截出处理器区块：trustedSender 等片段在其它 handler 中也会出现，全文顺序检查会误判。
    reveal_start = harness.find('ipcMain.handle("session-export:reveal"')
    reveal_end = harness.find("\n  });", reveal_start)
    if reveal_start < 0 or reveal_end < 0:
        raise ValueError(f"{HARNESS} 缺少 session-export:reveal 处理器")
    reveal = harness[reveal_start:reveal_end]
    checked += _ordered(
        (
            'ipcMain.handle("session-export:reveal", (event): boolean => {',
            "trustedSender(event);",
            "if (!lastExportPath) return false;",
            "if (!existsSync(lastExportPath)) return false;",
            "shell.showItemInFolder(lastExportPath);",
            "return true;",
        ),
        reveal,
        HARNESS,
    )
    # 反向断言：整份主进程只有一处显示调用，且参数只能是主进程记录的保存路径。
    if harness.count("shell.showItemInFolder(") != 1:
        raise ValueError(f"{HARNESS} 只允许一处 shell.showItemInFolder 调用")
    for argument in re.findall(r"shell\.showItemInFolder\(([^)]*)\)", reveal):
        if argument.strip() != "lastExportPath":
            raise ValueError(f"{HARNESS} 的显示调用只能使用 lastExportPath，不得传入渲染层提供的路径")
    # 反向断言：确认不能被短路，关闭不能绕过保存锁定，弹窗必须使用 requestClose。
    for forbidden in ("acknowledgePlaintext: true", "closeDisabled={false}", "onClose={onClose}",
                      "const requestClose = () => { onClose(); };"):
        if forbidden in dialog:
            raise ValueError(f"{DIALOG} 的导出弹窗不得包含 {forbidden}")
    if re.search(r"acknowledgePlaintext:\s*includeToolResults\s*[,}]", dialog):
        raise ValueError(f"{DIALOG} 的 acknowledgePlaintext 必须同时要求 includeToolResults 与 acknowledged")
    # 反向断言：揭示调用不得携带路径参数，结果不得再被 void 丢弃。
    for call in re.finditer(r"revealExported\?\.\(([^)]*)\)", dialog):
        if call.group(1).strip():
            raise ValueError(f"{DIALOG} 的 revealExported() 不得携带参数，路径只留在主进程")
    if re.search(r"void\s+window\.boss\?\.revealExported", dialog):
        raise ValueError(f"{DIALOG} 必须按 revealExported() 的布尔结果给出回执，不能直接丢弃")
    # 反向断言：剪贴板只复制回执中的文件名，不得复制路径或正文。
    for argument in re.findall(r"clipboard\.copy\(([^,]+),", dialog):
        if argument.strip() != "status.result.fileName":
            raise ValueError(f"{DIALOG} 的复制内容必须只是 status.result.fileName，不得包含路径或正文")
    # 反向断言：偏好只记录用户选择，不得记录界面强制的 effectiveView。
    if "rememberExportDefaults(effectiveView" in dialog:
        raise ValueError(f"{DIALOG} 的偏好必须记录 view，不得用 effectiveView 覆盖无分支会话的默认值")
    # 反向断言：偏好只存两个枚举；不得记录会话、标题、路径或正文，初始选择也不得写死。
    for forbidden in ("threadId", "title", "filePath", "suggestedFileName", "content"):
        if forbidden in defaults:
            raise ValueError(f"{DEFAULTS} 不得保存 {forbidden}，只允许视图与格式两个枚举")
    if 'useState<ExportView>("branch")' in dialog or 'useState<ExportFormat>("markdown")' in dialog:
        raise ValueError(f"{DIALOG} 的初始视图与格式必须来自 readExportDefaults()")
    if defaults.count("localStorage.setItem(") != 1:
        raise ValueError(f"{DEFAULTS} 只允许一处写入，且必须写入规范序列化结果")
    # 反向断言：导出错误原因不在组件内截断或拼装内核码，统一交给 harnessErrorText()。
    if "safeSlice" in dialog:
        raise ValueError(f"{DIALOG} 的导出失败原因必须由 harnessErrorText() 按 Unicode 码点截断，不能退回 safeSlice")
    rpc_start = dialog.find("function rpcError(")
    rpc_end = dialog.find("\n}", rpc_start)
    if rpc_start < 0 or rpc_end < 0:
        raise ValueError(f"{DIALOG} 缺少 rpcError() 函数块")
    rpc_block = dialog[rpc_start:rpc_end + 2]
    for forbidden in ("（内核", "harnessErrorText", ".slice(", "codePointLength", "300"):
        if forbidden in rpc_block:
            raise ValueError(f"{DIALOG} 的 rpcError() 不得包含本地截断或错误码后缀拼装：{forbidden}")
    if rpc_block.count("Object.assign(error, { rpcError: true, code: rpc.code, data: rpc.data });") != 1:
        raise ValueError(f"{DIALOG} 的 rpcError() 必须保留 rpcError / code / data 元数据，供共用错误文案处理")
    if dialog.count("function rpcError(") != 1 or dialog.count("rpcError(response)") != 1:
        raise ValueError(f"{DIALOG} 只允许定义并调用一次 rpcError()")
    if dialog.count("harnessErrorText(error)") != 1:
        raise ValueError(f"{DIALOG} 的导出失败必须只经一次 harnessErrorText() 展示")
    return checked + 8


def _check_documentation() -> None:
    """技术参考的导出弹窗小节必须写明揭示前的存在性核对、错误文案与对应反向断言。"""
    document = _read(DOCUMENT)
    heading = "### `check_export_dialog.py`"
    start = document.find(heading)
    if start < 0:
        raise ValueError(f"{DOCUMENT} 缺少 {heading} 小节")
    end = document.find("\n### ", start + len(heading))
    section = document[start:end if end >= 0 else len(document)]
    for fragment in (
        "主进程在显示前先核对最近一次导出的文件仍然存在",
        "不得在核对文件存在前调用显示",
        "rpcError()",
        "harnessErrorText()",
        "共 128 项结构、47 项行为",
    ):
        if fragment not in section:
            raise ValueError(f"{DOCUMENT} 的导出弹窗小节缺少：{fragment}")


def check_export_dialog() -> tuple[int, int]:
    structure = _check_export_dialog_structure()
    behavior = _compare_errors(_run_node())
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_export_dialog()
    except ValueError as error:
        print(f"导出弹窗核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出弹窗规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
