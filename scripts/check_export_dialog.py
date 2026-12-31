#!/usr/bin/env python3
"""核对导出弹窗的目标固定、回执失效、主进程明文确认、默认值记忆与内核错误文案。

导出会写出包含会话内容的文件，弹窗必须固定打开时的目标会话；切换目标要让旧回执
失效，保存期间锁定选项与关闭入口；包含工具结果明文必须由主进程独立弹原生确认框，
renderer 自报的 `acknowledgePlaintext: true` 不能绕过，请求只能携带固定字段。这里固定
这些顺序与反向条件，避免重构把旧回执写到新目标或绕过原生确认。
默认值只能保存视图与格式两个枚举，任一值非法整体回退，且不得夹带会话或路径。
`rpcError()` 只保留原始消息与内核错误元数据，截断与错误码后缀交给共用错误文案。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DIALOG = "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
DEFAULTS = "apps/desktop/src/renderer/src/data/exportDefaults.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
SECURITY = "apps/desktop/src/main/security.ts"
CONFIRMATION = "apps/desktop/src/main/sessionExportConfirmation.ts"
EXPORT_ERRORS = "apps/desktop/src/main/exportErrors.ts"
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
    '<ModalSurface title="导出会话" onClose={requestClose} className="context-panel export-dialog export-dialog-surface" closeDisabled={saving}>',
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
let unsafeSource = null;
let sliceSource = null;
let errorTextSource = null;
for (const statement of bridgeTree.statements) {
  if (ts.isVariableStatement(statement)) {
    for (const declaration of statement.declarationList.declarations) {
      if (ts.isIdentifier(declaration.name) && declaration.name.text === "HARNESS_ERROR_TEXT_LIMIT"
          && declaration.initializer && ts.isNumericLiteral(declaration.initializer)) {
        limitSource = statement.getText(bridgeTree);
      }
      if (ts.isIdentifier(declaration.name) && declaration.name.text === "UNSAFE_ERROR_TEXT"
          && declaration.initializer) {
        unsafeSource = statement.getText(bridgeTree);
      }
    }
  }
  if (ts.isFunctionDeclaration(statement)) {
    if (statement.name?.text === "sliceCodePoints") sliceSource = statement.getText(bridgeTree);
    if (statement.name?.text === "harnessErrorText") errorTextSource = statement.getText(bridgeTree);
  }
}
if (!rpcSource || !limitSource || !unsafeSource || !sliceSource || !errorTextSource) {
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
    unsafeSource,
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

EXPORT_SAVE_DRIVER = r"""
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const require = createRequire(process.cwd() + "/");
const ts = require("typescript");
const harnessFile = process.argv[2];
const securityFile = process.argv[3];
const confirmationFile = process.argv[4];
const errorsFile = process.argv[5];
const sharedFile = process.argv[6];

const harnessText = readFileSync(harnessFile, "utf8");
if (!harnessText.includes('ipcMain.handle("session-export:save"')) {
  throw new Error("missing session-export:save");
}
const tree = ts.createSourceFile(harnessFile, harnessText, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
let source = null;
function visit(node) {
  if (source) return;
  if (ts.isExpressionStatement(node) && ts.isCallExpression(node.expression)
      && node.expression.expression.getText(tree) === "ipcMain.handle"
      && node.expression.arguments[0]?.getText(tree) === '"session-export:save"') {
    source = node.getText(tree);
    return;
  }
  ts.forEachChild(node, visit);
}
visit(tree);
if (!source) throw new Error("cannot extract session-export:save");
const directory = mkdtempSync(join(tmpdir(), "export-save-"));
try {
  writeFileSync(join(directory, "shared.ts"), readFileSync(sharedFile, "utf8"));
  writeFileSync(join(directory, "security.ts"),
    readFileSync(securityFile, "utf8").replace('from "@boss-harness/shared"', 'from "./shared.ts"'));
  writeFileSync(join(directory, "sessionExportConfirmation.ts"), readFileSync(confirmationFile, "utf8"));
  writeFileSync(join(directory, "exportErrors.ts"), readFileSync(errorsFile, "utf8"));
  const prefix = [
    'import { basename, join } from "node:path";',
    'import { validateSessionExportRequest, validateThreadExportResponse, sessionExportFileName } from "./security.ts";',
    'import { sessionExportPlaintextConfirmationContent } from "./sessionExportConfirmation.ts";',
    'import { sessionExportWriteError } from "./exportErrors.ts";',
    "class HarnessRpcError extends Error {",
    "  constructor(message, code, data) { super(message); this.code = code; this.data = data; }",
    "}",
    "let host = null;",
    "let exportInFlight = false;",
    "let lastExportPath = null;",
    "const events = [];",
    "const consoleErrors = [];",
    "let dialogMode = { message: 0, saveCanceled: false, savePath: \"/synthetic/private-dir/private.md\" };",
    "let dialogOptions = null;",
    "let saveDialogOptions = null;",
    "let writeFailure = null;",
    "let permissionFailure = null;",
    "let parentDestroyed = false;",
    "let currentParent = null;",
    "let parentLookups = 0;",
    "let lastMessageParent = null;",
    "let lastSaveParent = null;",
    "let promptHook = null;",
    "let hostRequests = 0;",
    "let lastHostParams = null;",
    "let writeCount = 0;",
    "let lastWrite = null;",
    "let hostAvailable = true;",
    "let hostFailure = null;",
    "let hostResponse = null;",
    "let senderTrusted = true;",
    "let captured = null;",
    "const syntheticBody = \"# synthetic export body\\nsecret-marker\";",
    "function kernelResponse(params) {",
    "  const include = params?.includeToolResults === true;",
    "  return {",
    "    threadId: params.threadId, view: params.view, format: params.format,",
    "    mediaType: params.format === \"html\" ? \"text/html\" : params.format === \"json\" ? \"application/json\" : \"text/markdown\",",
    "    suggestedFileName: \"ignored.md\", content: syntheticBody, bytes: Buffer.byteLength(syntheticBody, \"utf8\"),",
    "    maxBytes: 524288, truncated: false, turnCount: 2, exportedTurnCount: 2,",
    "    toolResults: include ? \"included\" : \"omitted\",",
    "    redactions: { secrets: 1, environment: 2, paths: 3, personalInfo: 4 },",
    "  };",
    "}",
    "function installHost() {",
    "  host = hostAvailable ? {",
    "    async request(method, params) {",
    "      events.push(\"kernel:\" + method);",
    "      hostRequests += 1;",
    "      lastHostParams = params;",
    "      if (hostFailure) throw hostFailure;",
    "      if (hostResponse !== null) return hostResponse;",
    "      return kernelResponse(params);",
    "    },",
    "  } : null;",
    "}",
    "const ipcMain = { handle(_channel, handler) { captured = handler; } };",
    "const dialog = {",
    "  async showMessageBox(parent, options) {",
    "    events.push(\"messageBox\");",
    "    lastMessageParent = parent;",
    "    dialogOptions = options;",
    "    if (promptHook) await promptHook();",
    "    return { response: dialogMode.message };",
    "  },",
    "  async showSaveDialog(parent, options) {",
    "    events.push(\"saveDialog\");",
    "    lastSaveParent = parent;",
    "    saveDialogOptions = options;",
    "    return dialogMode.saveCanceled ? { canceled: true } : { canceled: false, filePath: dialogMode.savePath };",
    "  },",
    "};",
    "const app = { getPath: () => \"/synthetic/downloads\" };",
    "const BrowserWindow = { fromWebContents: () => { parentLookups += 1; return currentParent; } };",
    "function trustedSender(event) {",
    "  events.push(\"trusted\");",
    "  if (!senderTrusted || !event || !event.sender || event.sender.trusted !== true) throw new Error(\"untrusted harness IPC sender\");",
    "}",
    "async function writeSessionExport(filePath, content) {",
    "  events.push(\"write\");",
    "  writeCount += 1;",
    "  lastWrite = { filePath, content };",
    "  if (writeFailure) throw writeFailure;",
    "  return permissionFailure ? { permissionsUnchanged: false, permissionError: permissionFailure } : { permissionsUnchanged: false };",
    "}",
  ].join("\n");
  const suffix = [
    "function defaultParent() { return { id: \"synthetic-parent\", isDestroyed: () => parentDestroyed }; }",
    "function resetExportState(mode = {}, keepLastExportPath = false) {",
    "  dialogMode = { message: 0, saveCanceled: false, savePath: \"/synthetic/private-dir/private.md\", ...mode };",
    "  dialogOptions = null;",
    "  saveDialogOptions = null;",
    "  writeFailure = null;",
    "  permissionFailure = null;",
    "  parentDestroyed = false;",
    "  currentParent = defaultParent();",
    "  parentLookups = 0;",
    "  lastMessageParent = null;",
    "  lastSaveParent = null;",
    "  promptHook = null;",
    "  hostRequests = 0;",
    "  lastHostParams = null;",
    "  writeCount = 0;",
    "  lastWrite = null;",
    "  hostAvailable = true;",
    "  hostFailure = null;",
    "  hostResponse = null;",
    "  senderTrusted = true;",
    "  events.length = 0;",
    "  consoleErrors.length = 0;",
    "  if (!keepLastExportPath) lastExportPath = null;",
    "  installHost();",
    "}",
    "function setWriteFailure(value) { writeFailure = value; }",
    "function setPermissionFailure(value) { permissionFailure = value; }",
    "function setParentDestroyed(value) { parentDestroyed = value; }",
    "function setPromptHook(value) { promptHook = value; }",
    "function setHostMissing(value) { hostAvailable = !value; installHost(); }",
    "function setHostFailure(value) { hostFailure = value; }",
    "function setHostResponse(value) { hostResponse = value; }",
    "function setSenderTrusted(value) { senderTrusted = value; }",
    "function recordConsoleError(value) { consoleErrors.push(value); }",
    "function getSnapshot() {",
    "  return {",
    "    events: [...events], hostRequests, lastHostParams, writeCount, lastWrite, lastExportPath,",
    "    dialogOptions, saveDialogOptions, consoleErrors: [...consoleErrors], parentLookups,",
    "    messageUsesParent: dialogOptions !== null && lastMessageParent === currentParent,",
    "    saveUsesParent: saveDialogOptions !== null && lastSaveParent === currentParent,",
    "  };",
    "}",
    "export {",
    "  captured as handler,",
    "  resetExportState,",
    "  setWriteFailure,",
    "  setPermissionFailure,",
    "  setParentDestroyed,",
    "  setPromptHook,",
    "  setHostMissing,",
    "  setHostFailure,",
    "  setHostResponse,",
    "  setSenderTrusted,",
    "  getSnapshot,",
    "  recordConsoleError,",
    "  HarnessRpcError,",
    "};",
  ].join("\n");
  const modulePath = join(directory, "handler.ts");
  writeFileSync(modulePath, prefix + "\n" + source + "\n" + suffix + "\n");
  const imported = await import(pathToFileURL(modulePath).href);
  const handler = imported.handler;
  if (typeof handler !== "function") throw new Error("handler not registered");
  const { validateSessionExportRequest } = await import(pathToFileURL(join(directory, "security.ts")).href);
  const { sessionExportPlaintextConfirmationContent } = await import(
    pathToFileURL(join(directory, "sessionExportConfirmation.ts")).href
  );
  const savedConsoleError = console.error;
  console.error = (...args) => { imported.recordConsoleError(args.map(String).join(" ")); };
  try {
    const payload = (over = {}) => ({
      threadId: "thread-1", view: "branch", format: "markdown",
      includeToolResults: true, acknowledgePlaintext: true, ...over,
    });
    const trustedEvent = { sender: { trusted: true } };
    const call = (over) => handler(trustedEvent, payload(over));
    const safe = async (run) => {
      try { return { ok: true, value: await run() }; }
      catch (error) {
        return {
          ok: false,
          name: error instanceof Error ? error.name : null,
          message: error instanceof Error ? error.message : String(error),
        };
      }
    };
    const results = { outcomes: {}, states: {} };
    const reset = (mode, keepLastExportPath) => imported.resetExportState(mode, keepLastExportPath);
    const record = async (name, run) => {
      results.outcomes[name] = await safe(run);
      results.states[name] = imported.getSnapshot();
    };

    results.confirmation = sessionExportPlaintextConfirmationContent();
    results.validation = {
      withAck: validateSessionExportRequest(payload()),
      withoutAck: validateSessionExportRequest(payload({ acknowledgePlaintext: undefined })),
      badAck: await safe(() => validateSessionExportRequest(payload({ acknowledgePlaintext: "yes" }))),
      badInclude: await safe(() => validateSessionExportRequest(payload({ includeToolResults: "yes" }))),
      extra: await safe(() => validateSessionExportRequest(payload({ path: "/synthetic/private.md" }))),
    };

    reset({ message: 0 });
    await record("cancel", () => call());

    reset({ message: 0 });
    await record("cancelWithoutAck", () => call({ acknowledgePlaintext: false }));

    reset({ message: 2 });
    await record("unexpectedResponse", () => call());

    reset({ message: 1 });
    await record("confirm", () => call());

    reset({ message: 1 });
    await record("confirmWithoutAck", () => call({ acknowledgePlaintext: false }));

    reset({ message: 1, saveCanceled: true });
    await record("saveCancel", () => call());

    reset({ message: 1 });
    await record("omitted", () => call({ includeToolResults: false, acknowledgePlaintext: true }));

    reset({ message: 1 });
    imported.setWriteFailure(Object.assign(new Error("/synthetic/private-dir/private.md"), { code: "EACCES" }));
    await record("writeFailureFresh", () => call());

    reset({ message: 1 });
    imported.setPermissionFailure(Object.assign(new Error("/synthetic/private-dir/private.md"), { code: "EACCES" }));
    await record("permissionFailure", () => call());

    reset({ message: 1 });
    imported.setPromptHook(async () => { throw new Error("native confirmation failed"); });
    await record("promptFailure", () => call());
    reset({ message: 0 });
    await record("recoveredAfterPromptFailure", () => call({ includeToolResults: false }));

    reset({ message: 1 });
    imported.setPromptHook(async () => { imported.setParentDestroyed(true); });
    await record("parentClosedDuringPrompt", () => call());

    reset({ message: 1 });
    imported.setPromptHook(async () => { imported.setHostMissing(true); });
    await record("hostLostDuringPrompt", () => call());
    imported.setHostMissing(false);

    reset({ message: 1 });
    imported.setHostResponse({
      threadId: "thread-1", view: "branch", format: "markdown", mediaType: "text/markdown",
      suggestedFileName: "ignored.md", content: "# synthetic", bytes: 11, maxBytes: 524288,
      truncated: false, turnCount: 1, exportedTurnCount: 1, toolResults: "omitted",
      redactions: { secrets: 1, environment: 2, paths: 3, personalInfo: 4 },
    });
    await record("invalidKernelResponse", () => call());

    reset({ message: 1 });
    imported.setHostFailure(new Error("host boom"));
    await record("hostFailure", () => call());

    reset({ message: 1 });
    imported.setHostFailure(new imported.HarnessRpcError("kernel rejected", -32001, { code: "EXPORT_DENIED" }));
    await record("rpcError", () => call());

    reset({ message: 1 });
    imported.setHostFailure(new imported.HarnessRpcError("internal failure", -32603, null));
    await record("internalRpcError", () => call());

    reset({ message: 1 });
    imported.setSenderTrusted(false);
    await record("untrustedSender", () => call());

    reset({ message: 1 });
    await record("extraField", () => call({ extra: true }));

    reset({ message: 1, savePath: "/synthetic/private-dir/first.md" });
    await record("firstSuccess", () => call());
    reset({ message: 1, savePath: "/synthetic/private-dir/failed.md" }, true);
    imported.setWriteFailure(Object.assign(new Error("/synthetic/private-dir/failed.md"), { code: "EACCES" }));
    await record("writeFailureAfterSuccess", () => call());

    reset({ message: 0 });
    imported.setPromptHook(null);
    let releasePrompt;
    let enteredPrompt;
    const promptEntered = new Promise(resolve => { enteredPrompt = resolve; });
    const promptGate = new Promise(resolve => { releasePrompt = resolve; });
    imported.setPromptHook(() => { enteredPrompt(); return promptGate; });
    const firstPromise = safe(() => call());
    await promptEntered;
    results.outcomes.concurrentSecond = await safe(() => call({ threadId: "thread-2" }));
    releasePrompt();
    results.outcomes.concurrentFirst = await firstPromise;
    results.states.concurrent = imported.getSnapshot();
    imported.setPromptHook(null);

    process.stdout.write(JSON.stringify(results));
  } finally {
    console.error = savedConsoleError;
  }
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


def _run_export_save() -> dict:
    try:
        result = subprocess.run(
            [
                "node", "--input-type=module", "--no-warnings", "-e", EXPORT_SAVE_DRIVER,
                "",
                str(ROOT / HARNESS), str(ROOT / SECURITY), str(ROOT / CONFIRMATION),
                str(ROOT / EXPORT_ERRORS), str(ROOT / SHARED),
            ],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 主进程导出确认试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 主进程导出确认试算失败，请核对 Node.js 24+、typescript 与相关源码"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的导出确认行为结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回导出确认行为矩阵")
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


def _outcome(payload: dict, key: str) -> dict:
    outcomes = payload.get("outcomes")
    if not isinstance(outcomes, dict):
        raise ValueError("Node 未返回导出确认结果矩阵")
    actual = outcomes.get(key)
    if not isinstance(actual, dict):
        raise ValueError(f"Node 未返回 {key} 行为结果")
    return actual


def _state(payload: dict, key: str) -> dict:
    states = payload.get("states")
    if not isinstance(states, dict):
        raise ValueError("Node 未返回导出确认状态矩阵")
    actual = states.get(key)
    if not isinstance(actual, dict):
        raise ValueError(f"Node 未返回 {key} 状态快照")
    return actual


def _expect_case(states: dict, key: str, expected_events: list[str], requests: int,
                 writes: int, *, message_box: bool, save_dialog: bool) -> None:
    actual = states.get(key)
    if not isinstance(actual, dict):
        raise ValueError(f"Node 未返回 {key} 行为快照")
    if actual.get("events") != expected_events:
        raise ValueError(
            f"导出确认 {key} 事件顺序不符：期望 {_brief(expected_events)}，实际 {_brief(actual.get('events'))}"
        )
    if actual.get("hostRequests") != requests:
        raise ValueError(
            f"导出确认 {key} 内核请求次数不符：期望 {requests}，实际 {actual.get('hostRequests')}"
        )
    if actual.get("writeCount") != writes:
        raise ValueError(f"导出确认 {key} 写盘次数不符：期望 {writes}，实际 {actual.get('writeCount')}")
    if (actual.get("dialogOptions") is not None) != message_box:
        raise ValueError(f"导出确认 {key} 原生确认框弹出状态不符")
    if (actual.get("saveDialogOptions") is not None) != save_dialog:
        raise ValueError(f"导出确认 {key} 保存框弹出状态不符")


def _expect_ok(payload: dict, key: str) -> object:
    outcome = payload.get("outcomes", {}).get(key) if isinstance(payload.get("outcomes"), dict) else None
    if not isinstance(outcome, dict) or outcome.get("ok") is not True:
        raise ValueError(f"{key} 必须成功：{_brief(outcome)}")
    return outcome.get("value")


def _expect_error(payload: dict, key: str, expected_message: str) -> None:
    outcome = payload.get("outcomes", {}).get(key) if isinstance(payload.get("outcomes"), dict) else None
    if not isinstance(outcome, dict) or outcome.get("ok") is not False:
        raise ValueError(f"{key} 必须失败：{_brief(outcome)}")
    if outcome.get("message") != expected_message:
        raise ValueError(
            f"{key} 错误文案不符：期望 {_brief(expected_message)}，实际 {_brief(outcome.get('message'))}"
        )


def _compare_export_save(payload: dict) -> int:
    outcomes = payload.get("outcomes")
    states = payload.get("states")
    if not isinstance(outcomes, dict) or not isinstance(states, dict):
        raise ValueError("Node 未返回导出确认行为矩阵")
    if len(outcomes) != 23 or len(states) != 22:
        raise ValueError(f"导出确认场景数量不符：outcomes={len(outcomes)} states={len(states)}")

    expected_confirmation = {
        "type": "warning",
        "title": "导出会话",
        "message": "确认导出包含工具结果明文？",
        "detail": "工具参数与结果明文可能包含候选人姓名、联系方式、简历正文与平台标识等个人信息。"
                  "导出文件请仅用于本人复盘，不要上传到公开问题报告或发给无关人员；凭据与本机路径仍会脱敏。",
        "buttons": ["取消", "仍要包含明文"],
        "defaultId": 0,
        "cancelId": 0,
        "noLink": True,
    }
    if payload.get("confirmation") != expected_confirmation:
        raise ValueError(f"原生明文确认内容不符：{_brief(payload.get('confirmation'))}")
    for forbidden in ("threadId", "filePath", "content", "showSaveDialog", "writeSessionExport"):
        if forbidden in str(payload.get("confirmation")):
            raise ValueError(f"原生明文确认内容不得包含 {forbidden}")

    validation = payload.get("validation")
    if not isinstance(validation, dict):
        raise ValueError("Node 未返回导出请求校验矩阵")
    expected_with_ack = {"threadId": "thread-1", "view": "branch", "format": "markdown",
                         "includeToolResults": True, "acknowledgePlaintext": True}
    expected_without_ack = {"threadId": "thread-1", "view": "branch", "format": "markdown",
                            "includeToolResults": True, "acknowledgePlaintext": False}
    if validation.get("withAck") != expected_with_ack or validation.get("withoutAck") != expected_without_ack:
        raise ValueError("validateSessionExportRequest 必须保留显式 acknowledgePlaintext 状态但不得据此拒绝请求")
    for key in ("badAck", "badInclude", "extra"):
        actual = validation.get(key)
        if not isinstance(actual, dict) or actual.get("ok") is not False:
            raise ValueError(f"validateSessionExportRequest 的 {key} 负向校验不符：{_brief(actual)}")
        if actual.get("message") != "invalid session export request":
            raise ValueError(f"validateSessionExportRequest 的 {key} 拒绝文案不符")

    # 取消与异常响应：renderer 即使自报明文确认，也不能绕过主进程原生确认。
    for key in ("cancel", "cancelWithoutAck", "unexpectedResponse"):
        if _expect_ok(payload, key) != {"saved": False, "canceled": True}:
            raise ValueError(f"{key} 必须返回固定取消回执")
        _expect_case(states, key, ["trusted", "messageBox"], 0, 0, message_box=True, save_dialog=False)
        if states[key].get("lastHostParams") is not None:
            raise ValueError(f"{key} 取消时不得把请求参数交给内核")
        if states[key].get("messageUsesParent") is not True:
            raise ValueError(f"{key} 的原生确认必须绑定父窗口")

    # 确认通过：必须按顺序 原生确认 → 内核导出 → 保存框 → 写盘，回执不含路径与正文。
    confirm = _expect_ok(payload, "confirm")
    if not isinstance(confirm, dict) or confirm.get("saved") is not True:
        raise ValueError(f"原生确认通过后必须完成导出：{_brief(confirm)}")
    expected_receipt = {
        "saved": True, "fileName": "private.md", "bytes": 37, "truncated": False,
        "turnCount": 2, "exportedTurnCount": 2, "toolResults": "included",
        "redactions": {"secrets": 1, "environment": 2, "paths": 3, "personalInfo": 4},
    }
    if confirm != expected_receipt:
        raise ValueError(f"成功回执不符：{_brief(confirm)}")
    if "/synthetic/" in str(confirm) or "secret-marker" in str(confirm):
        raise ValueError("成功回执不得回传保存路径或导出正文")
    _expect_case(states, "confirm", ["trusted", "messageBox", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=True, save_dialog=True)
    confirm_state = states["confirm"]
    if confirm_state.get("lastHostParams") != {"threadId": "thread-1", "view": "branch", "format": "markdown",
                                               "includeToolResults": True}:
        raise ValueError(f"内核导出参数不符：{_brief(confirm_state.get('lastHostParams'))}")
    if confirm_state.get("dialogOptions") != expected_confirmation:
        raise ValueError("实际传给 dialog.showMessageBox 的确认内容不符")
    if confirm_state.get("messageUsesParent") is not True or confirm_state.get("saveUsesParent") is not True:
        raise ValueError("确认框与保存框都必须绑定同一父窗口")
    save_options = confirm_state.get("saveDialogOptions")
    if not isinstance(save_options, dict) or save_options.get("title") != "导出会话":
        raise ValueError("保存框标题不符")
    if save_options.get("defaultPath") != "/synthetic/downloads/boss-harness-session-thread-1-branch.md":
        raise ValueError(f"保存框默认文件名不符：{_brief(save_options.get('defaultPath'))}")
    if save_options.get("properties") != ["createDirectory", "showOverwriteConfirmation"]:
        raise ValueError("保存框必须保留 createDirectory 与 showOverwriteConfirmation")
    if confirm_state.get("lastExportPath") != "/synthetic/private-dir/private.md":
        raise ValueError("成功导出后主进程应记录保存路径供本地揭示使用")
    if confirm_state.get("lastWrite") != {"filePath": "/synthetic/private-dir/private.md",
                                          "content": "# synthetic export body\nsecret-marker"}:
        raise ValueError("写盘内容应与内核导出正文完全一致")

    confirm_without_ack = _expect_ok(payload, "confirmWithoutAck")
    if confirm_without_ack != confirm:
        raise ValueError("renderer 自报 acknowledgePlaintext 不应改变原生确认通过后的成功回执")
    _expect_case(states, "confirmWithoutAck",
                 ["trusted", "messageBox", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=True, save_dialog=True)

    if _expect_ok(payload, "saveCancel") != {"saved": False, "canceled": True}:
        raise ValueError("保存框取消必须返回取消回执")
    _expect_case(states, "saveCancel",
                 ["trusted", "messageBox", "kernel:thread/export", "saveDialog"],
                 1, 0, message_box=True, save_dialog=True)

    # 默认不含明文：不弹原生确认，内核参数 includeToolResults=false，回执 toolResults=omitted。
    omitted = _expect_ok(payload, "omitted")
    if not isinstance(omitted, dict) or omitted.get("saved") is not True or omitted.get("toolResults") != "omitted":
        raise ValueError("不包含工具结果明文时必须跳过确认并正常保存")
    _expect_case(states, "omitted", ["trusted", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=False, save_dialog=True)
    if states["omitted"].get("lastHostParams") != {"threadId": "thread-1", "view": "branch", "format": "markdown",
                                                   "includeToolResults": False}:
        raise ValueError("默认导出必须向内核请求 includeToolResults=false")
    if states["omitted"].get("dialogOptions") is not None:
        raise ValueError("默认不含明文时不得弹出原生确认")

    # 写盘失败：不记录新的揭示路径，错误文案与日志都不含本机路径。
    _expect_error(payload, "writeFailureFresh", "无法写入所选文件（EACCES），请换一个位置重试")
    _expect_case(states, "writeFailureFresh",
                 ["trusted", "messageBox", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=True, save_dialog=True)
    if states["writeFailureFresh"].get("lastExportPath") is not None:
        raise ValueError("写盘失败后不得把失败路径记为最近导出")
    if any("/synthetic/" in item for item in states["writeFailureFresh"].get("consoleErrors", [])):
        raise ValueError("写盘失败日志不得包含本机路径")

    # 权限收紧失败：内容已写盘，保存仍成功；日志只记 errno，不含路径。
    permission = _expect_ok(payload, "permissionFailure")
    if (not isinstance(permission, dict) or permission.get("saved") is not True
            or permission.get("permissionsUnchanged", False) is not False):
        raise ValueError(f"权限收紧失败不应阻断已完成的保存：{_brief(permission)}")
    _expect_case(states, "permissionFailure",
                 ["trusted", "messageBox", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=True, save_dialog=True)
    if not states["permissionFailure"].get("consoleErrors") or any(
        "/synthetic/" in item for item in states["permissionFailure"].get("consoleErrors", [])
    ):
        raise ValueError("权限收紧失败必须记录 errno 日志且不得包含路径")

    # 确认框抛错：失败关闭，不请求内核也不写盘；完成后可继续无明文导出。
    _expect_error(payload, "promptFailure", "native confirmation failed")
    _expect_case(states, "promptFailure", ["trusted", "messageBox"], 0, 0, message_box=True, save_dialog=False)
    recovered = _expect_ok(payload, "recoveredAfterPromptFailure")
    if not isinstance(recovered, dict) or recovered.get("saved") is not True:
        raise ValueError("确认异常后未包含明文的导出应可恢复执行")
    _expect_case(states, "recoveredAfterPromptFailure",
                 ["trusted", "kernel:thread/export", "saveDialog", "write"],
                 1, 1, message_box=False, save_dialog=True)
    if states["recoveredAfterPromptFailure"].get("dialogOptions") is not None:
        raise ValueError("默认不含明文的恢复导出不得再次弹出原生确认框")
    if states["recoveredAfterPromptFailure"].get("lastHostParams") != {
        "threadId": "thread-1", "view": "branch", "format": "markdown", "includeToolResults": False
    }:
        raise ValueError("确认异常后的默认导出参数不符")

    # 确认期间窗口关闭或宿主断开：失败关闭，不请求内核也不写盘。
    _expect_error(payload, "parentClosedDuringPrompt", "export parent was closed")
    _expect_error(payload, "hostLostDuringPrompt", "harness host is not attached")
    for key in ("parentClosedDuringPrompt", "hostLostDuringPrompt"):
        _expect_case(states, key, ["trusted", "messageBox"], 0, 0, message_box=True, save_dialog=False)

    # 内核回执与错误分支：任何不一致都不得进入写盘；可保留的 RPC 错误保留元数据。
    _expect_error(payload, "invalidKernelResponse", "kernel returned an unrecognized session export")
    _expect_case(states, "invalidKernelResponse",
                 ["trusted", "messageBox", "kernel:thread/export"], 1, 0, message_box=True, save_dialog=False)
    _expect_error(payload, "hostFailure", "host boom")
    _expect_case(states, "hostFailure",
                 ["trusted", "messageBox", "kernel:thread/export"], 1, 0, message_box=True, save_dialog=False)
    if _expect_ok(payload, "rpcError") != {
        "__harnessRpcError": {"code": -32001, "message": "kernel rejected", "data": {"code": "EXPORT_DENIED"}}
    }:
        raise ValueError("内核自定义导出拒绝必须保留 RPC 错误语义")
    _expect_case(states, "rpcError",
                 ["trusted", "messageBox", "kernel:thread/export"], 1, 0, message_box=True, save_dialog=False)
    _expect_error(payload, "internalRpcError", "internal failure")
    _expect_case(states, "internalRpcError",
                 ["trusted", "messageBox", "kernel:thread/export"], 1, 0, message_box=True, save_dialog=False)
    _expect_error(payload, "untrustedSender", "untrusted harness IPC sender")
    _expect_case(states, "untrustedSender", ["trusted"], 0, 0, message_box=False, save_dialog=False)
    _expect_error(payload, "extraField", "invalid session export request")
    _expect_case(states, "extraField", ["trusted"], 0, 0, message_box=False, save_dialog=False)

    # 成功保存后再次失败：最近导出路径保持旧值，不能指向失败的新路径。
    _expect_ok(payload, "firstSuccess")
    _expect_error(payload, "writeFailureAfterSuccess", "无法写入所选文件（EACCES），请换一个位置重试")
    if states["writeFailureAfterSuccess"].get("lastExportPath") != "/synthetic/private-dir/first.md":
        raise ValueError("再次写盘失败不得把最近导出路径改成失败的新路径")

    # 并发：第一次确认框打开期间，第二次请求不得绕过确认直接导出。
    _expect_error(payload, "concurrentSecond", "another session export is in progress")
    _expect_ok(payload, "concurrentFirst")
    if outcomes["concurrentFirst"].get("value") != {"saved": False, "canceled": True}:
        raise ValueError("原生确认期间的并发导出必须拒绝第二个请求并尊重首个取消结果")
    if states["concurrent"].get("events") != ["trusted", "messageBox", "trusted"]:
        raise ValueError(f"并发导出事件顺序不符：{_brief(states['concurrent'].get('events'))}")
    if states["concurrent"].get("hostRequests") != 0 or states["concurrent"].get("writeCount") != 0:
        raise ValueError("并发取消的导出不得请求内核或写盘")

    # 逐项计数：确认内容 1 + 请求校验 5 + 23 个行为场景。
    return 1 + 5 + 23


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
    # 主进程原生确认：在请求内核导出与保存之前弹出独立风险确认；renderer 自报字段不能绕过。
    security = _read(SECURITY)
    confirmation = _read(CONFIRMATION)
    export_start = harness.find('ipcMain.handle("session-export:save"')
    export_end = harness.find("\n  });", export_start)
    if export_start < 0 or export_end < 0:
        raise ValueError(f"{HARNESS} 缺少 session-export:save 处理器")
    export = harness[export_start:export_end]
    checked += _ordered(
        (
            "trustedSender(event);",
            "const request = validateSessionExportRequest(payload);",
            "if (request.includeToolResults) {",
            "const prompt = await dialog.showMessageBox(parent, sessionExportPlaintextConfirmationContent());",
            "if (prompt.response !== 1) return { saved: false, canceled: true };",
            'response = await host.request("thread/export"',
            "const choice = await dialog.showSaveDialog(parent, {",
            "const written = await writeSessionExport(choice.filePath, exported.content)",
        ),
        export,
        HARNESS,
    )
    checked += _ordered(
        (
            'type: "warning"',
            'message: "确认导出包含工具结果明文？"',
            'buttons: ["取消", "仍要包含明文"]',
            "defaultId: 0,",
            "cancelId: 0,",
            "noLink: true,",
        ),
        confirmation,
        CONFIRMATION,
    )
    checked += _ordered(
        (
            'detail: "工具参数与结果明文可能包含候选人姓名、联系方式、简历正文与平台标识等个人信息。"',
            "不要上传到公开问题报告或发给无关人员；凭据与本机路径仍会脱敏。",
        ),
        confirmation,
        CONFIRMATION,
    )
    # 反向断言：原生确认内容不得包含会话字段、本机路径或任何写入调用；取消回执必须直接返回。
    return_at = confirmation.find("return {")
    if return_at < 0:
        raise ValueError(f"{CONFIRMATION} 缺少确认内容返回块")
    confirmation_body = confirmation[return_at:]
    for forbidden in ("threadId", "filePath", "content", "showSaveDialog", "writeSessionExport"):
        if forbidden in confirmation_body:
            raise ValueError(f"{CONFIRMATION} 的确认内容不得包含 {forbidden}")
    if "title: \"导出会话\"" not in confirmation_body:
        raise ValueError(f"{CONFIRMATION} 的确认内容缺少固定标题")
    if "defaultId: 1" in confirmation or "cancelId: 1" in confirmation:
        raise ValueError(f"{CONFIRMATION} 的默认与取消按钮必须落在取消侧")
    if "useState(false)" not in dialog:
        raise ValueError(f"{DIALOG} 的包含工具结果明文必须默认关闭")
    if re.search(r"if \(request\.includeToolResults\)\s*\{\s*if \([^)]*acknowledgePlaintext", export):
        raise ValueError(f"{HARNESS} 的明文原生确认不得被 acknowledgePlaintext 短路")
    if "payload.includeToolResults && payload.acknowledgePlaintext !== true" in security:
        raise ValueError(f"{SECURITY} 的 validateSessionExportRequest 不得把 acknowledgePlaintext 当作独立安全边界")
    # 负向探针由真实 session-export:save 处理器行为矩阵覆盖：renderer 自报
    # acknowledgePlaintext: true 时，原生确认取消仍不得请求内核、打开保存框或写盘。
    checked += 3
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
    # 反向断言：关闭不能绕过保存锁定，弹窗必须使用 requestClose；renderer 自报确认仍须同时满足勾选。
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
    return checked + 6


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
        "主进程在请求内核导出前独立弹出原生明文确认",
        "取消时直接返回且不请求内核导出、不打开保存框、不写盘",
        "rpcError()",
        "harnessErrorText()",
        "共 145 项结构、76 项行为",
    ):
        if fragment not in section:
            raise ValueError(f"{DOCUMENT} 的导出弹窗小节缺少：{fragment}")


def check_export_dialog() -> tuple[int, int]:
    structure = _check_export_dialog_structure()
    behavior = _compare_errors(_run_node()) + _compare_export_save(_run_export_save())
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
