#!/usr/bin/env python3
"""核对应用内模型配置。

配置保存在桌面主进程：凭据经 Electron safeStorage 加密后写盘，渲染层只看到是否
已设置。`modelSettings.ts` 保持纯函数（校验、环境变量映射、脱敏视图、持久化解析），
`modelSettingsStore.ts` 负责注入加密接口与原子写盘。本脚本静态核对两个模块、主进程
接线、preload 桥与设置页表单，并用 Node 直接加载真实模块覆盖映射、校验、合并与
存储行为（含加密不可用、解密失败、写盘失败、读取失败与恢复）。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "harness/src"))

from model_endpoint_cases import ENDPOINT_CASES, ENDPOINT_SECRETS  # noqa: E402
from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.config_errors import ModelConfigError  # noqa: E402
from boss_harness.models.provider import resolve_config  # noqa: E402

SETTINGS = "apps/desktop/src/main/modelSettings.ts"
STORE = "apps/desktop/src/main/modelSettingsStore.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
BRIDGE = "apps/desktop/src/preload/bridge.ts"
PRELOAD = "apps/desktop/src/preload/index.ts"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
MODEL_FOCUS = "apps/desktop/src/renderer/src/data/modelActionFocus.ts"
RECOVERY = "apps/desktop/src/renderer/src/data/modelRecoveryNotice.ts"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

SETTINGS_FRAGMENTS = (
    " * 配置保存在桌面主进程：凭据经 Electron safeStorage 加密后写盘，渲染层只看到",
    " * 是否已设置。这里保持纯函数，不访问 Electron 与文件系统，便于在 Node 里直接",
    'import { codePointLength } from "@boss-harness/shared";',
    "export const MODEL_ENV_KEYS = [",
    '"BOSS_HARNESS_PROVIDER",',
    '"BOSS_HARNESS_OPENAI_BASE_URL",',
    '"BOSS_HARNESS_OPENAI_MODEL",',
    '"BOSS_HARNESS_OPENAI_API_KEY",',
    '"ANTHROPIC_BASE_URL",',
    '"BOSS_HARNESS_ANTHROPIC_MODEL",',
    '"ANTHROPIC_API_KEY",',
    '"BOSS_HARNESS_EFFORT",',
    "export function validateSettingsInput(input: unknown): SettingsValidation {",
    "export function keyPlan(input: ModelSettingsInput): KeyAction[] {",
    "export function modelEnv(settings: ModelSettingsPlain | null, fallbackProvider: string): Record<string, string> {",
    "export function settingsView(",
    "export function parseStoredSettings(text: string): ModelSettingsStored | null {",
    "export function parseStoredSettingsDetailed(text: string): StoredSettingsParse {",
    "export function serializeStoredSettings(settings: ModelSettingsStored): string {",
    "export function plainFromStored(",
    "const MAX_MODEL = 200;",
    "const CONTROL = /[\\u0000-\\u001f\\u007f]/;",
    r"const MODEL_WHITESPACE = /[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;",
    "export function normalizeBaseUrl(raw: string): { ok: true; value: string } | { ok: false; message: string } {",
    r"const NON_ASCII = /[^\x00-\x7f]/;",
    r"const SAFE_PATH = /^(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*$/;",
    "const HOST_NAME = /^[a-z0-9._-]+$/;",
    "function validHostLabels(host: string): boolean {",
    'if (labels.length > 1 && labels.at(-1) === "") labels.pop();',
    "function normalizedHostname(host: string): string | null {",
    "if (NON_ASCII.test(host)) return null;",
    "if (!HOST_NAME.test(normalized) || ambiguousIpv4Host(normalized)) return null;",
    "if (NON_ASCII.test(raw)) {",
    "端点只能包含 ASCII 字符；Unicode 主机请改用 punycode，路径请改用 UTF-8 百分号编码",
    "if (codePointLength(trimmed) > MAX_BASE_URL) {",
    "端点主机名不符合安全要求",
    "if (expectedHost !== null && parsed.hostname !== expectedHost) {",
    "function hasDotSegment(path: string): boolean {",
    "function ambiguousIpv4Host(host: string): boolean {",
    "端点路径不能包含分号参数；凭据请填入凭据字段",
    "if (!SAFE_PATH.test(rawPath)) {",
    "端点路径不能包含点段（. 或 ..）",
    "端点不能使用缩写、前导零或超范围的 IPv4 地址",
    "if (parsed.username !== \"\" || parsed.password !== \"\") {",
    "if (parsed.search !== \"\" || parsed.hash !== \"\" || /[?#]/.test(trimmed)) {",
    "if (parsed.pathname !== (rawPath || \"/\")) {",
    'if (/\\s/.test(apiKey)) return { ok: false, message: `${label}的凭据不能包含空白字符` };',
    "const baseUrl = normalizeBaseUrl(rawBaseUrl);",
    "const model = text(route.model, \"模型\", MAX_MODEL, codePointLength);",
    'if (MODEL_WHITESPACE.test(model.value)) return { ok: false, message: `${label}的模型不能包含空白字符` };',
    "const requested = (settings === null || settings.provider === \"inherit\" ? fallbackProvider : settings.provider)",
    ".trim().toLowerCase();",
    "const provider = requested === \"codex\" ? \"openai\" : requested;",
    "apiKeySet: keyState !== \"unreadable\" && value.apiKey !== \"\",",
    "if (settings.version !== MODEL_SETTINGS_VERSION) {",
    # 未来版本细分：只有无符号整数字面量写法、无溢出的严格更大版本才归类
    # future-version；浮点、指数、负数等畸形版本落入 invalid 失败关闭。
    "export const MODEL_SETTINGS_VERSION = 1;",
    'const FUTURE_VERSION = /^(?:0|[1-9][0-9]*)$/;',
    "if (typeof settings.version === \"number\" && Number.isSafeInteger(settings.version)",
    "&& settings.version > MODEL_SETTINGS_VERSION",
    "&& FUTURE_VERSION.test(String(settings.version))) {",
    "return { kind: \"future-version\", version: settings.version };",
    "export type ModelSettingsLoadState = \"missing\" | \"valid\" | \"unreadable\" | \"malformed\" | \"future-version\";",
    "  loadState: ModelSettingsLoadState,",
    "if (!openai.ok || !anthropic.ok) return { kind: \"invalid\" };",
)

STORE_FRAGMENTS = (
    "export interface ModelSettingsCrypto {",
    "encrypt(value: string): string;",
    "decrypt(value: string): string;",
    "export class ModelSettingsStore {",
    "view(): ModelSettingsView {",
    "return settingsView(this.#plain, this.#stored !== null, this.#crypto.available(), this.#keyState, this.#loadState);",
    "if (!openai.ok || !anthropic.ok) {\n      return { ok: false, code: \"invalid-input\", message: \"模型端点不符合安全要求，未保存任何更改。\" };\n    }",
    # 五态 loadState：确认缺失 / 已加载 / 读不到 / 畸形 / 未来版本。
    "#loadState: ModelSettingsLoadState = \"missing\";",
    "this.#loadState = \"valid\";",
    "this.#loadState = \"malformed\";",
    "this.#loadState = \"future-version\";",
    "this.#loadState = \"unreadable\";",
    "this.#loadState = \"missing\";",
    # 读不到拒绝保存；畸形状态修复保存前重读磁盘提取密文；未来版本一律拒绝。
    "if (this.#loadState === \"unreadable\") {",
    "if (this.#loadState === \"malformed\") {",
    "const preserved = this.#diskPreservedEncrypted();",
    "if (this.#loadState === \"future-version\") {",
    "模型配置无法解析，未保存更改；请重新输入或重置模型配置。",
    "模型配置由更高版本的应用写入，未保存更改；请升级应用或重置模型配置。",
    # 显式重置：默认 v1、不含旧凭据，重置前重读磁盘核对，不覆盖已修复文件。
    "export function defaultModelSettingsStored(): ModelSettingsStored {",
    "  reset(): ModelSettingsSaveResult {",
    "模型配置读取失败，未重置；请稍后重试。",
    "当前模型配置有效，无需重置。",
    "磁盘上的模型配置已被修改，未重置；请重新读取后再试。",
    "#diskParseStillStale(): boolean {",
    "#diskPreservedEncrypted(): { openai: string; anthropic: string } | null {",
    "#writeDefault(): ModelSettingsSaveResult {",
    "#preservedEncrypted: { openai: string; anthropic: string } | null = null;",
    "this.#preservedEncrypted = this.#extractPreservedEncrypted(text);",
    "openai: this.#stored?.openai.apiKeyEncrypted ?? this.#preservedEncrypted?.openai ?? \"\",",
    "return { ok: false, code: \"encryption-unavailable\", message: \"系统凭据加密不可用，无法保存凭据；可只保存端点与模型。\" };",
    "return { ok: false, code: \"read-failed\", message: \"模型配置读取失败，未保存更改；请稍后重试。\" };",
    "return { ok: false, code: \"write-failed\", message: \"模型配置写入失败，当前运行配置未改变。\" };",
    "this.#write(stored);",
    "this.#stored = stored;",
    "const keys = {",
    "this.#plain = plainFromStored(stored, keys);",
    "this.#keyState = this.#keyStateOf(stored);",
    "if ((error as { code?: unknown }).code !== \"ENOENT\") {",
    "let tempSequence = 0;",
    "export function modelSettingsTempPath(file: string): string {",
    "tempSequence = (tempSequence + 1) % 1_000_000;",
    "return `${file}.${process.pid}.${Date.now().toString(36)}.${tempSequence.toString(36)}.tmp`;",
    "const temporary = modelSettingsTempPath(this.#file);",
    "const handle = openSync(temporary, \"wx\", 0o600);",
    "writeSync(handle, serializeStoredSettings(stored), 0, \"utf8\");",
    "fsyncSync(handle);",
    "closeSync(handle);",
    "renameSync(temporary, this.#file);",
    "if ((error as NodeJS.ErrnoException)?.code !== \"EEXIST\") {",
    "try { return this.#crypto.decrypt(value); } catch { return null; }",
    "return values.every(value => this.#decrypt(value) !== null) ? \"stored\" : \"unreadable\";",
)

HARNESS_FRAGMENTS = (
    "import { MODEL_ENV_KEYS, modelEnv, validateSettingsInput } from \"./modelSettings\";",
    "import { ModelSettingsStore } from \"./modelSettingsStore\";",
    "modelStore ??= new ModelSettingsStore(join(app.getPath(\"userData\"), \"model-settings.json\"), {",
    "available: () => safeStorage.isEncryptionAvailable(),",
    "encrypt: (value) => safeStorage.encryptString(value).toString(\"base64\"),",
    "decrypt: (value) => safeStorage.decryptString(Buffer.from(value, \"base64\")),",
    "Object.assign(modelEnvTarget, modelEnv(modelSettingsStore().plain(), chooseProviderOverride(process.env.BOSS_HARNESS_PROVIDER)));",
    "get: () => modelEnvTarget[key] ?? process.env[key]",
    "...modelEnvTarget, PYTHONIOENCODING: \"utf-8\",",
    'ipcMain.handle("model-settings:read", (event): ModelSettingsView => {',
    'ipcMain.handle("model-settings:save", (event, payload: unknown): ModelSettingsSaveResult => {',
    # 显式重置入口：只写默认 v1，成功后同样刷新模型与自检环境。
    'ipcMain.handle("model-settings:reset", (event): ModelSettingsSaveResult => {',
    "const result = modelSettingsStore().reset();",
    "const validated = validateSettingsInput(payload);",
    "const result = modelSettingsStore().save(validated.value);",
    "refreshModelEnv();",
    "refreshStartupCheckEnv();",
)

BRIDGE_FRAGMENTS = (
    "modelSettings(): Promise<ModelSettingsView>;",
    "saveModelSettings(input: ModelSettingsInput): Promise<ModelSettingsSaveResult>;",
    "resetModelSettings(): Promise<ModelSettingsSaveResult>;",
)

PRELOAD_FRAGMENTS = (
    "modelSettings(): Promise<ModelSettingsView> {",
    "saveModelSettings(input: ModelSettingsInput): Promise<ModelSettingsSaveResult> {",
    "resetModelSettings(): Promise<ModelSettingsSaveResult> {",
    'return ipcRenderer.invoke("model-settings:read") as Promise<ModelSettingsView>;',
    'return ipcRenderer.invoke("model-settings:save", input) as Promise<ModelSettingsSaveResult>;',
    'return ipcRenderer.invoke("model-settings:reset") as Promise<ModelSettingsSaveResult>;',
)

MODEL_FOCUS_FRAGMENTS = (
    " * 模型配置动作（保存模型配置、重启内核）结束后的焦点接管。",
    "export function shouldFocusModelAction(",
    "return present && (idle || onTrigger);",
)

# 恢复待重启判定保持纯函数：只有「此前无效或读不到 → 现在有效」且内核在运行时
# 才提示；首次启动即有效不误报。
RECOVERY_FRAGMENTS = (
    " * 模型配置从无效恢复后的待重启判定。",
    "export function modelRecoveryPendingRestart(",
    '  if (!harnessUp) return false;',
    '  if (next !== "valid") return false;',
    '  return previous === "malformed" || previous === "future-version" || previous === "unreadable";',
)

FORM_FRAGMENTS = (
    "const [modelView, setModelView] = useState<ModelSettingsView | null>(null);",
    "const [modelKeys, setModelKeys] = useState({ openai: \"\", anthropic: \"\" });",
    "void window.boss.modelSettings()",
    # 读取失败可重试：版本号只接受最新一次读取，迟到回执不能覆盖重试结果。
    "const loadModelSettings = (): void => {",
    "current !== modelLoadVersion.current",
    'data-model-action="reload"',
    # 重试入口有忙碌态与焦点结算：读取期间禁用并显示「正在读取」，成功后交给线路选择，
    # 失败时交回按钮；首次自动读取不移动焦点。
    "const [modelLoading, setModelLoading] = useState(false);",
    "disabled={modelLoading}",
    'data-model-loading',
    "const reloadModelSettings = (): void => {",
    "const target = modelDraft !== null ? modelProviderSelect.current : modelReloadButton.current;",
    "void window.boss.saveModelSettings(input)",
    "setModelKeys({ openai: \"\", anthropic: \"\" });",
    # 五态状态行：只有 valid 才描述启动环境 / 凭据现状；unreadable / malformed /
    # future-version 各自给出现状说明与安全出路，不暴露误导性的环境状态。
    'import { modelRecoveryPendingRestart } from "../data/modelRecoveryNotice";',
    "const [modelLoadState, setModelLoadState] = useState<ModelSettingsView[\"loadState\"] | null>(null);",
    "const [modelRecoveryPending, setModelRecoveryPending] = useState(false);",
    "if (modelRecoveryPendingRestart(modelLoadState, view.loadState, harnessUp)) {",
    "{modelView && modelView.loadState === \"valid\" && <p className=\"settings-row-description\" role=\"status\">",
    "已暂停使用与保存，不会覆盖原文件",
    'data-model-load-unreadable',
    'data-model-load-malformed',
    "普通保存不会覆盖原文件；请重新输入端点与凭据后保存，或重置为默认配置。",
    'data-model-load-future',
    "请升级应用，或重置为默认配置（会丢弃该文件，不含旧凭据）。",
    'data-model-recovery-pending',
    "已恢复读取到有效的模型配置；内核仍以旧配置运行，重启内核或重新连接后新配置才生效。",
    # 重置二次确认：第一次点击只进入确认态，确认按钮再次点击才调用主进程；
    # 取消回焦重置按钮；只有 malformed / future-version 状态显示重置入口。
    "const [modelResetArmed, setModelResetArmed] = useState(false);",
    "const [modelResetting, setModelResetting] = useState(false);",
    "const resetModelSettings = (): void => {",
    "if (!modelResetArmed) {",
    "void window.boss.resetModelSettings()",
    'data-model-action="reset"',
    "确认重置模型配置？",
    "const cancelModelReset = (): void => {",
    'data-model-reset-cancel',
    "(modelView?.loadState === \"malformed\" || modelView?.loadState === \"future-version\")",
    # 保存被拒绝且本地尚无读取状态时重读磁盘，状态行与磁盘现状保持一致。
    "if (modelLoadState === null) loadModelSettings();",
    # 内核重建后恢复提示不再成立。
    "if (modelPendingRestart) setModelRecoveryPending(false);",
    # inherit 提示与实际注入一致：默认线路按启动环境解析，保存过的同线路字段仍覆盖环境。
    '线路按启动环境的默认线路解析；保存过的同线路端点、模型与凭据仍会覆盖环境中的同名配置，推理强度也以这里保存的值为准。如需让环境变量完全生效，请切到对应线路清空已保存字段或勾选清除凭据。',
    "if (!shouldFocusModelAction(target !== null, active === null || active === document.body, onTrigger)) return;",
    "const restartModelKernel = (): void => {",
    "void reconnectHarness()",
    'data-model-action="restart"',
    'data-model-action="save"',
    "type=\"password\" autoComplete=\"off\"",
    # 保存期间表单不可编辑：回执会重写草稿并清空凭据输入，在途输入不能被静默覆盖。
    "disabled={modelSaving}",
)

NODE_SETTINGS_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const {
  modelEnv, validateSettingsInput, keyPlan, settingsView, normalizeBaseUrl,
  parseStoredSettings, parseStoredSettingsDetailed,
} = await import(pathToFileURL(process.argv[2]).href);

const route = (value = {}) => ({ baseUrl: "", model: "", apiKey: "", ...value });
const settings = (provider, openai = {}, anthropic = {}, effort = "") => ({
  provider, openai: route(openai), anthropic: route(anthropic), effort,
});
const summarize = value => value.ok ? { ok: true, value: value.value } : { ok: false };
const baseUrlCases = JSON.parse(process.argv[3]).map(([label, input, normalized]) => {
  const result = normalizeBaseUrl(input);
  const validated = validateSettingsInput({
    provider: "openai", openai: { baseUrl: input }, anthropic: {}, effort: "",
  });
  return {
    label, ok: result.ok, value: result.ok ? result.value : "",
    message: result.ok ? "" : result.message,
    validated: validated.ok, validatedMessage: validated.ok ? "" : validated.message,
    expectedAccepted: normalized !== null, expectedValue: normalized ?? "",
  };
});
const modelBounds = [
  ["ascii-200", "openai", "m".repeat(200)],
  ["ascii-201", "openai", "m".repeat(201)],
  ["ascii-256", "openai", "m".repeat(256)],
  ["emoji-128", "openai", "😀".repeat(128)],
  ["emoji-129", "openai", "😀".repeat(129)],
  ["emoji-200", "openai", "😀".repeat(200)],
  ["emoji-201", "openai", "😀".repeat(201)],
  ["mixed-200", "openai", "a😀".repeat(100)],
  ["mixed-201", "openai", "a😀".repeat(100) + "a"],
  ["padded", "openai", "  gpt-5  "],
  ["space", "openai", "gpt 5"],
  ["tab", "openai", "gpt\t5"],
  ["ideographic-space", "openai", "gpt\u30005"],
  ["unicode-nel", "openai", "gpt\u00855"],
  ["anthropic-emoji-200", "anthropic", "😀".repeat(200)],
  ["anthropic-emoji-201", "anthropic", "😀".repeat(201)],
  ["anthropic-space", "anthropic", "gpt 5"],
].map(([label, provider, input]) => {
  const result = validateSettingsInput({
    provider,
    openai: provider === "openai" ? { model: input } : {},
    anthropic: provider === "anthropic" ? { model: input } : {},
  });
  return {
    label, input, codePoints: Array.from(input).length, utf16: input.length,
    ok: result.ok, value: result.ok ? result.value[provider].model : null,
    message: result.ok ? "" : result.message,
  };
});

process.stdout.write(JSON.stringify({
  env: [
    modelEnv(null, "openai"),
    modelEnv(settings("inherit"), "openai"),
    modelEnv(settings("inherit"), "anthropic"),
    modelEnv(settings("openai", { baseUrl: "https://api.example.com/v1", model: "gpt-5", apiKey: "sk-x" }, {}, "high")),
    modelEnv(settings("openai")),
    modelEnv(settings("anthropic", {}, { baseUrl: "https://anthropic.example.com", model: "claude-sonnet-5-5", apiKey: "sk-a" })),
    modelEnv(settings("none", { baseUrl: "https://ignored", model: "ignored", apiKey: "ignored" }, {}, "low")),
    modelEnv(settings("openai", { model: "gpt-5" })),
    modelEnv(settings("inherit", { baseUrl: "https://saved.example.com/v1", model: "saved", apiKey: "sk-saved" }), "openai"),
    modelEnv(settings("inherit", {}, { baseUrl: "https://saved-anthropic.example.com", model: "saved-claude", apiKey: "sk-saved-a" }), "anthropic"),
    modelEnv(settings("inherit", { baseUrl: "https://alias.example.com/v1", model: "alias", apiKey: "sk-alias" }), "codex"),
    modelEnv(settings("inherit", { baseUrl: "https://case.example.com/v1", model: "case", apiKey: "sk-case" }), " OpenAI "),
    modelEnv(settings("inherit", {}, { baseUrl: "https://alias-anthropic.example.com", model: "alias-claude", apiKey: "sk-alias-a" }), "ANTHROPIC"),
  ],
  validate: [
    summarize(validateSettingsInput({ provider: "openai", openai: { baseUrl: "  https://api.example.com/v1  ", model: " gpt-5 ", apiKey: "  sk-x  " }, anthropic: {}, effort: "high" })),
    summarize(validateSettingsInput({ provider: "unknown" })),
    summarize(validateSettingsInput({ provider: "openai", openai: { baseUrl: "ftp://example.com" } })),
    summarize(validateSettingsInput({ provider: "openai", openai: { baseUrl: "https://example.com/" + "a".repeat(2048) } })),
    summarize(validateSettingsInput("nope")),
    summarize(validateSettingsInput({ provider: "openai", openai: { apiKey: "sk x" } })),
    summarize(validateSettingsInput({ provider: "openai", effort: "extreme" })),
    summarize(validateSettingsInput({ provider: "openai", openai: { model: "gpt-5" } })),
  ],
  baseUrlCases,
  modelBounds,
  keyPlan: keyPlan({ provider: "openai", openai: { baseUrl: "", model: "" }, anthropic: { baseUrl: "", model: "m", apiKey: "" }, effort: "" })
    .map(action => ({ route: action.route, action: action.action })),
  view: settingsView(settings("openai", { model: "gpt-5", apiKey: "sk-secret" }, { model: "claude", apiKey: "sk-ant" }, "high"), true, true, "stored", "valid"),
  viewUnreadable: settingsView(settings("openai", { model: "gpt-5", apiKey: "" }), true, true, "unreadable", "valid"),
  viewUnsafe: settingsView(settings("openai", {
    baseUrl: "https://user:fixture-secret@example.com/v1?api_key=fixture-token",
    model: "gpt-5", apiKey: "sk-secret",
  }), true, true, "stored", "malformed"),
  // 五态 loadState 的视图透传与未来版本解析细分。
  viewFuture: settingsView(null, false, true, "none", "future-version"),
  viewUnreadableLoad: settingsView(null, false, true, "none", "unreadable"),
  viewMissing: settingsView(null, false, true, "none", "missing"),
  parse: [
    parseStoredSettings(JSON.stringify({ version: 1, provider: "openai", openai: { baseUrl: "", model: "", apiKeyEncrypted: "" }, anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" })) !== null,
    parseStoredSettings("not json") === null,
    parseStoredSettings(JSON.stringify({ version: 2 })) === null,
    parseStoredSettings(JSON.stringify({ version: 1, provider: "openai", openai: {}, anthropic: {} })) === null,
  ],
  // 未来版本只认严格合法的整数字面量：2、42 归类 future-version；
  // 浮点、指数、负数、零、布尔、字符串版本一律 malformed。
  futureVersions: [
    ["v2", 2, "future-version", 2],
    ["v42", 42, "future-version", 42],
    ["float", 1.5, "invalid", null],
    ["exponent", 2e-1, "invalid", null],
    ["negative", -1, "invalid", null],
    ["zero", 0, "invalid", null],
    ["bool", true, "invalid", null],
    ["string", "2", "invalid", null],
  ].map(([label, version, kind, futureVersion]) => {
    const result = parseStoredSettingsDetailed(JSON.stringify({ version }));
    return {
      label, kind: result.kind,
      futureVersion: result.kind === "future-version" ? result.version : null,
      expectedKind: kind, expectedFutureVersion: futureVersion,
    };
  }),
  parseDetailed: [
    ["valid", { version: 1, provider: "openai",
      openai: { baseUrl: " HTTPS://API.EXAMPLE.COM:443/v1/ ", model: "gpt-5", apiKeyEncrypted: "enc" },
      anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }],
    ["userinfo", { version: 1, provider: "openai",
      openai: { baseUrl: "https://user:fixture-secret@example.com/v1", model: "gpt-5", apiKeyEncrypted: "enc" },
      anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }],
    ["query", { version: 1, provider: "openai",
      openai: { baseUrl: "https://example.com/v1?api_key=fixture-token", model: "gpt-5", apiKeyEncrypted: "enc" },
      anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }],
    ["fragment", { version: 1, provider: "openai",
      openai: { baseUrl: "https://example.com/v1#fixture-fragment", model: "gpt-5", apiKeyEncrypted: "enc" },
      anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }],
    ["future-v2", { version: 2, provider: "openai",
      openai: { baseUrl: "https://api.example.com/v1", model: "gpt-5", apiKeyEncrypted: "enc" },
      anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }],
  ].map(([label, value]) => {
    const result = parseStoredSettingsDetailed(JSON.stringify(value));
    return {
      label, kind: result.kind,
      openaiBaseUrl: result.kind === "ok" ? result.settings.openai.baseUrl : "",
      anthropicBaseUrl: result.kind === "ok" ? result.settings.anthropic.baseUrl : "",
    };
  }),
}));
"""

NODE_STORE_SCRIPT = r"""
import { lstatSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const { ModelSettingsStore, modelSettingsTempPath } = await import(pathToFileURL(process.argv[2]).href);

const directory = process.argv[3];
const file = join(directory, "model-settings.json");
const readIfPresent = path => { try { return readFileSync(path, "utf8"); } catch { return null; } };
const generatedTemps = (folder, base) => readdirSync(folder)
  .filter(name => name !== `${base}.tmp` && name.startsWith(`${base}.`) && name.endsWith(".tmp"));
const codec = {
  available: () => true,
  encrypt: value => Buffer.from(`enc:${value}`).toString("base64"),
  decrypt: value => {
    const text = Buffer.from(value, "base64").toString("utf8");
    if (!text.startsWith("enc:")) throw new Error("bad ciphertext");
    return text.slice(4);
  },
};
const unavailable = { ...codec, available: () => false };
const broken = { ...codec, decrypt: () => { throw new Error("keychain reset"); } };

const input = (overrides = {}) => ({
  provider: "openai",
  openai: { baseUrl: "https://api.example.com/v1", model: "gpt-5", apiKey: "sk-secret", ...overrides },
  anthropic: { baseUrl: "", model: "" },
  effort: "high",
});

const store = new ModelSettingsStore(file, codec);
const result = {};
result.initialView = store.view();
if (result.initialView.loadState !== "missing") result.initialLoadStateMismatch = true;

result.save = store.save(input());
result.mode = (statSync(file).mode & 0o777).toString(8);
const text = readFileSync(file, "utf8");
result.leaksPlainKey = text.includes("sk-secret");
result.fileShape = JSON.parse(text);
result.viewAfterSave = store.view();
result.plainAfterSave = store.plain();

const reloaded = new ModelSettingsStore(file, codec);
result.reloadedView = reloaded.view();
result.reloadedPlain = reloaded.plain();

// 留空提交保留旧凭据，密文不变。
const before = JSON.parse(readFileSync(file, "utf8")).openai.apiKeyEncrypted;
result.keep = reloaded.save(input({ apiKey: undefined }));
result.keptCiphertext = JSON.parse(readFileSync(file, "utf8")).openai.apiKeyEncrypted === before;
result.keepPlainKey = reloaded.plain().openai.apiKey;

// 加密不可用时拒绝保存新凭据，磁盘上的已有凭据保持不变。
const blocked = new ModelSettingsStore(file, unavailable);
result.blockedView = blocked.view();
result.blockedSave = blocked.save(input({ apiKey: "sk-blocked" }));
result.blockedStillReadable = new ModelSettingsStore(file, codec).plain().openai.apiKey === "sk-secret";

// 解密失败标记 unreadable，且不丢弃密文；保存其它字段仍允许。
const brokenStore = new ModelSettingsStore(file, broken);
result.brokenView = brokenStore.view();
result.brokenSave = brokenStore.save(input({ apiKey: undefined, model: "gpt-5-mini" }));
result.brokenViewAfterSyntax = brokenStore.view();

// 空串清除凭据。
result.clear = brokenStore.save(input({ apiKey: "" }));
result.clearView = brokenStore.view();
result.clearPlainKey = brokenStore.plain().openai.apiKey;

// 写盘失败不改变内存配置。
const failed = new ModelSettingsStore(file, codec);
failed.view();
const missing = new ModelSettingsStore(join(directory, "missing", "model-settings.json"), codec);
result.missingView = missing.view();
result.missingSave = missing.save(input());
result.missingPlain = missing.plain();

// 文件存在但这次读不到（路径是目录）：视图保持默认，保存返回 read-failed 且不落盘；
// 故障消除后下一次读取重新加载并允许保存。
const blockedPath = join(directory, "blocked-settings");
mkdirSync(blockedPath);
const blockedRead = new ModelSettingsStore(blockedPath, codec);
result.readFailView = blockedRead.view();
result.readFailSave = blockedRead.save(input());
result.readFailSaveAgain = blockedRead.save(input());
result.readFailStillDirectory = statSync(blockedPath).isDirectory();
rmSync(blockedPath, { recursive: true, force: true });
result.recoveredSave = blockedRead.save(input());
result.recoveredPlainKey = blockedRead.plain().openai.apiKey;
result.recoveredFile = JSON.parse(readFileSync(blockedPath, "utf8")).openai.apiKeyEncrypted !== "";

// 读取失败（路径是目录）时视图标记 unreadable，不伪装成从未保存过。
if (result.readFailView.loadState !== "unreadable") result.readFailLoadMismatch = true;

// 未来版本文件：只报告状态，不读取内容、不进入内存；普通保存拒绝且不落盘；
// 重置写默认 v1（0600、不含旧凭据），保存与重置都不回显未来版本内容。
const futureFile = join(directory, "future-settings.json");
const futureText = JSON.stringify({
  version: 2,
  provider: "openai",
  openai: { baseUrl: "https://api.future.example.com/v1", model: "gpt-future", apiKeyEncrypted: "enc:sk-future-secret" },
  anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" },
  effort: "high",
});
writeFileSync(futureFile, futureText, { encoding: "utf8", mode: 0o600 });
const futureStore = new ModelSettingsStore(futureFile, codec);
result.futureView = futureStore.view();
result.futurePlain = futureStore.plain();
result.futureSave = futureStore.save(input({ model: "gpt-5" }));
result.futureFileUnchanged = readFileSync(futureFile, "utf8") === futureText;
result.futureReset = futureStore.reset();
result.futureResetMode = (statSync(futureFile).mode & 0o777).toString(8);
const futureResetText = readFileSync(futureFile, "utf8");
result.futureResetShape = JSON.parse(futureResetText);
result.futureResetLeaks = futureResetText.includes("sk-future-secret") || futureResetText.includes("future.example.com") || futureResetText.includes("gpt-future");
result.futureResetView = futureStore.view();
result.futureResetPlain = futureStore.plain();
// 重置后已是有效默认配置：普通保存恢复正常，重置再次调用被拒绝。
result.futureAfterSave = futureStore.save(input());
result.futureResetAgain = futureStore.reset();

// 畸形版本（浮点）按 malformed 失败关闭：普通保存拒绝，重置只写默认 v1。
const malformedFile = join(directory, "malformed-version.json");
writeFileSync(malformedFile, JSON.stringify({ version: 1.5, provider: "openai",
  openai: { baseUrl: "", model: "", apiKeyEncrypted: "" }, anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }),
  { encoding: "utf8", mode: 0o600 });
const malformedStore = new ModelSettingsStore(malformedFile, codec);
result.malformedVersionView = malformedStore.view();
result.malformedVersionSave = malformedStore.save(input());
result.malformedVersionReset = malformedStore.reset();
result.malformedVersionResetShape = JSON.parse(readFileSync(malformedFile, "utf8"));

// 无效配置查看后文件被外部修复为合法当前版本：重置不得覆盖已修复文件。
const repairedFile = join(directory, "repaired-settings.json");
writeFileSync(repairedFile, "{ not json", { encoding: "utf8", mode: 0o600 });
const repairedStore = new ModelSettingsStore(repairedFile, codec);
result.repairedInitialView = repairedStore.view();
const repairedText = JSON.stringify({ version: 1, provider: "openai",
  openai: { baseUrl: "https://api.fixed.example.com/v1", model: "gpt-fixed", apiKeyEncrypted: codec.encrypt("sk-fixed") },
  anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" });
writeFileSync(repairedFile, repairedText, { encoding: "utf8", mode: 0o600 });
result.repairedReset = repairedStore.reset();
result.repairedUnchanged = readFileSync(repairedFile, "utf8") === repairedText;

// 无效配置查看后文件被换成另一种未来版本：重置同样拒绝覆盖。
const swappedFile = join(directory, "swapped-future.json");
writeFileSync(swappedFile, "{ broken", { encoding: "utf8", mode: 0o600 });
const swappedStore = new ModelSettingsStore(swappedFile, codec);
result.swappedInitialView = swappedStore.view();
writeFileSync(swappedFile, JSON.stringify({ version: 3, provider: "openai",
  openai: { baseUrl: "", model: "", apiKeyEncrypted: "" }, anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }),
  { encoding: "utf8", mode: 0o600 });
result.swappedReset = swappedStore.reset();
result.swappedView = swappedStore.view();

// 未来版本文件在查看后被外部修复：重置拒绝覆盖，普通保存也不重读伪装成功。
const futureRepairedFile = join(directory, "future-repaired.json");
writeFileSync(futureRepairedFile, JSON.stringify({ version: 2, provider: "openai",
  openai: { baseUrl: "", model: "", apiKeyEncrypted: "" }, anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" }, effort: "" }),
  { encoding: "utf8", mode: 0o600 });
const futureRepairedStore = new ModelSettingsStore(futureRepairedFile, codec);
result.futureRepairedInitialView = futureRepairedStore.view();
writeFileSync(futureRepairedFile, repairedText, { encoding: "utf8", mode: 0o600 });
result.futureRepairedReset = futureRepairedStore.reset();
result.futureRepairedUnchanged = readFileSync(futureRepairedFile, "utf8") === repairedText;
// 外部修复后点「重新读取」：视图恢复 valid，普通保存随即成功。
const futureReload = new ModelSettingsStore(futureRepairedFile, codec);
result.futureReloadView = futureReload.view();
result.futureReloadSave = futureReload.save(input({ apiKey: undefined }));

// 加载时加密不可用、保存时恢复：保留的旧凭据必须按当前可用的解密重新进入内存，
// 视图的 keyState 与 plain() 不能一个说 stored、一个没有凭据。
const toggleFile = join(directory, "toggle-settings.json");
new ModelSettingsStore(toggleFile, codec).save(input());
let cryptoAvailable = true;
const mutable = {
  available: () => cryptoAvailable,
  encrypt: value => codec.encrypt(value),
  decrypt: value => codec.decrypt(value),
};
cryptoAvailable = false;
const hidden = new ModelSettingsStore(toggleFile, mutable);
result.toggleHiddenView = hidden.view();
result.toggleHiddenKey = hidden.plain().openai.apiKey;
cryptoAvailable = true;
result.toggleKeep = hidden.save(input({ apiKey: undefined }));
result.toggleKeyState = hidden.view().keyState;
result.togglePlainKey = hidden.plain().openai.apiKey;

// 唯一临时路径：同一毫秒连续生成也不重复，也不再命中旧固定 `${file}.tmp`。
const tempTarget = join(directory, "nested", "model-settings.json");
const tempNames = Array.from({ length: 100 }, () => modelSettingsTempPath(tempTarget));
result.tempNamesUnique = new Set(tempNames).size === tempNames.length;
result.tempNamesShaped = tempNames.every(name =>
  name.startsWith(`${tempTarget}.`) && name.endsWith(".tmp")
  && name !== `${tempTarget}.tmp` && name.includes(`.${process.pid}.`));

// 预植旧固定 `.tmp` 符号链接：不跟随写穿，最终配置是普通文件，链接本身保留。
const linkDirectory = join(directory, "legacy-symlink");
mkdirSync(linkDirectory);
const linkFile = join(linkDirectory, "model-settings.json");
const victim = join(linkDirectory, "victim.txt");
writeFileSync(victim, "DO_NOT_TOUCH", { encoding: "utf8", mode: 0o640 });
symlinkSync(victim, `${linkFile}.tmp`);
const linkStore = new ModelSettingsStore(linkFile, codec);
result.linkSave = linkStore.save(input());
result.linkKeyState = linkStore.view().keyState;
result.linkVictim = readIfPresent(victim);
result.linkVictimMode = (statSync(victim).mode & 0o777).toString(8);
result.linkTargetIsRegular = lstatSync(linkFile).isFile() && !lstatSync(linkFile).isSymbolicLink();
result.linkTargetMode = (statSync(linkFile).mode & 0o777).toString(8);
result.linkPreserved = lstatSync(`${linkFile}.tmp`).isSymbolicLink() && readIfPresent(`${linkFile}.tmp`) === "DO_NOT_TOUCH";
result.linkLeftovers = generatedTemps(linkDirectory, "model-settings.json");

// 预植旧固定 `.tmp` 普通文件：原样保留，不与配置写入互相覆盖。
const plainDirectory = join(directory, "legacy-file");
mkdirSync(plainDirectory);
const plainFile = join(plainDirectory, "model-settings.json");
writeFileSync(`${plainFile}.tmp`, "KEEP_ME", { encoding: "utf8", mode: 0o644 });
const plainStore = new ModelSettingsStore(plainFile, codec);
result.plainSave = plainStore.save(input());
result.plainPreplanted = readIfPresent(`${plainFile}.tmp`);
result.plainTargetIsRegular = lstatSync(plainFile).isFile() && !lstatSync(plainFile).isSymbolicLink();
result.plainTargetMode = (statSync(plainFile).mode & 0o777).toString(8);
result.plainLeftovers = generatedTemps(plainDirectory, "model-settings.json");

// 改名失败：只清理本次创建的临时文件，目标目录保持原样并返回 write-failed。
const renameDirectory = join(directory, "rename-fail");
mkdirSync(renameDirectory);
const renameFile = join(renameDirectory, "model-settings.json");
const renameStore = new ModelSettingsStore(renameFile, codec);
renameStore.view();
mkdirSync(renameFile);
result.renameFail = renameStore.save(input());
result.renameLeftovers = generatedTemps(renameDirectory, "model-settings.json");

// 清除后重新加载：磁盘无凭据，视图回到 none。
result.finalReload = new ModelSettingsStore(file, codec);
result.finalView = result.finalReload.view();
result.finalPlain = result.finalReload.plain();

// 端点只持久化规范化结果；拒绝含 userinfo / query 的保存且不改动磁盘。
const urlFile = join(directory, "url-settings.json");
const urlStore = new ModelSettingsStore(urlFile, codec);
result.urlInitialView = urlStore.view();
result.urlSave = urlStore.save(input({ baseUrl: "  HTTPS://API.Example.COM:443/v1/  " }));
result.urlSavedValue = JSON.parse(readFileSync(urlFile, "utf8")).openai.baseUrl;
const beforeInvalidUrl = readFileSync(urlFile, "utf8");
result.invalidUrlSave = urlStore.save(input({
  baseUrl: "https://user:fixture-secret@example.com/v1?api_key=fixture-token",
}));
result.invalidUrlUnchanged = readFileSync(urlFile, "utf8") === beforeInvalidUrl;
result.urlViewAfterInvalid = urlStore.view();

// 历史文件含 userinfo / query 时整体拒绝使用；视图与 plain() 均不返回原值。
const legacyFile = join(directory, "legacy-url-settings.json");
writeFileSync(legacyFile, JSON.stringify({
  version: 1,
  provider: "openai",
  openai: {
    baseUrl: "https://user:fixture-secret@example.com/v1?api_key=fixture-token",
    model: "gpt-5",
    apiKeyEncrypted: codec.encrypt("sk-legacy-secret"),
  },
  anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" },
  effort: "",
}), { encoding: "utf8", mode: 0o600 });
const legacyStore = new ModelSettingsStore(legacyFile, codec);
result.legacyUrlView = legacyStore.view();
result.legacyUrlPlain = legacyStore.plain();
result.legacyUrlPreserved = readIfPresent(legacyFile)?.includes("fixture-token") === true;
// 整体拒绝的历史配置在修复保存时不得抹掉另一条线路的密文。
result.legacyUrlSave = legacyStore.save({
  provider: "openai",
  openai: { baseUrl: "https://api.example.com/v1", model: "gpt-5", apiKey: undefined },
  anthropic: { baseUrl: "https://anthropic.example.com/", model: "claude-sonnet-5-5" },
  effort: "",
});
const legacySaved = JSON.parse(readFileSync(legacyFile, "utf8"));
result.legacyUrlCipherPreserved = legacySaved.openai.apiKeyEncrypted === codec.encrypt("sk-legacy-secret");
result.legacyUrlKeyRestored = legacyStore.plain()?.openai.apiKey === "sk-legacy-secret";
result.legacyUrlViewAfterSave = legacyStore.view();

process.stdout.write(JSON.stringify(result));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        # 反向占位片段用于触发占位检查；这里仍报告缺失，避免误判为通过。
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _run_node(script: str, args: list[str], timeout: int = 120) -> object:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "harness.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            completed = subprocess.run(
                ["node", "--no-warnings", str(harness), *args],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 模型配置用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 模型配置用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的模型配置结果") from None


def _check_structure() -> int:
    structure = _expect(SETTINGS_FRAGMENTS, _read(SETTINGS), SETTINGS)
    structure += _expect(STORE_FRAGMENTS, _read(STORE), STORE)
    structure += _expect(HARNESS_FRAGMENTS, _read(HARNESS), HARNESS)
    structure += _expect(BRIDGE_FRAGMENTS, _read(BRIDGE), BRIDGE)
    structure += _expect(PRELOAD_FRAGMENTS, _read(PRELOAD), PRELOAD)
    structure += _expect(MODEL_FOCUS_FRAGMENTS, _read(MODEL_FOCUS), MODEL_FOCUS)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    # 表单控件保持 10 处 `disabled={modelSaving}` 的精确计数；模型区动作按钮
    # （保存 / 重启 / 重置）在复合禁用表达式里同样包含保存互斥。
    form = _read(FORM)
    if form.count("disabled={modelSaving}") != 10:
        raise ValueError(f"{FORM} 保存期间必须禁用全部 10 个模型表单控件（当前 {form.count('disabled={modelSaving}')} 处）")
    for action in ("save", "restart", "reset"):
        if f'data-model-action="{action}"' not in form or "|| modelSaving ||" not in form:
            raise ValueError(f"{FORM} 模型动作按钮 {action} 必须在保存期间禁用")
    if form.count("|| modelSaving ||") != 6:
        raise ValueError(f"{FORM} 保存互斥必须覆盖保存 / 重启 / 重置按钮、重新连接与两个动作守卫（当前 {form.count('|| modelSaving ||')} 处）")
    structure += 1
    # 反向断言：主进程不得把明文凭据写进日志或回执；设置页保存后必须清空输入。
    harness = _read(HARNESS)
    model_focus = _read(MODEL_FOCUS)
    store = _read(STORE)
    if 'console.error("model settings"' in harness or 'console.log("model settings"' in harness:
        raise ValueError(f"{HARNESS} 不得把模型配置写入日志")
    form = _read(FORM)
    if "apiKey: modelKeys" in form:
        raise ValueError(f"{FORM} 提交前必须按留空/清除语义构造凭据，不能直接回传输入")
    if "setModelKeys({ openai: \"\", anthropic: \"\" });" not in form:
        raise ValueError(f"{FORM} 保存成功后必须清空凭据输入")
    if form.count("shouldFocusConnectionAction(") != 1:
        raise ValueError(f"{FORM} 连接动作的判定必须只出现一次；模型动作应使用 shouldFocusModelAction")
    if model_focus.count("document.") or model_focus.count("window.") or model_focus.count(".focus("):
        raise ValueError(f"{MODEL_FOCUS} 不应依赖 DOM：判定必须保持纯函数")
    structure += 5
    if "`${this.#file}.tmp`" in store:
        raise ValueError(f"{STORE} 不得使用固定 .tmp 临时路径")
    if 'openSync(temporary, "wx"' not in store:
        raise ValueError(f"{STORE} 必须以排他方式创建临时文件")
    if 'code !== "EEXIST"' not in store:
        raise ValueError(f"{STORE} 不得清理 EEXIST 路径")
    # rename 前必须 fsync：断电时 rename 元数据可能先落盘而数据页仍在缓存，
    # 凭据文件会损坏成空或半截。固定 openSync(wx) → writeSync → fsyncSync →
    # closeSync 的顺序，并保留排他创建与 EEXIST 清理语义。
    if "fsyncSync(handle)" not in store:
        raise ValueError(f"{STORE} rename 前必须 fsync 临时文件，避免断电丢凭据")
    for fragment in ('openSync(temporary, "wx", 0o600)', "writeSync(handle", "fsyncSync(handle)", "closeSync(handle)"):
        if fragment not in store:
            raise ValueError(f"{STORE} 写入路径缺少 {fragment}：须按 open→write→fsync→close 顺序刷盘")
    structure += 5
    # 反向断言：旧的三态 configState 与 #readFailed 不得残留；普通保存路径不得
    # 触发重置或未来版本覆盖；恢复判定不得依赖 DOM。
    protocol = _read(PROTOCOL)
    for text, label, banned in (
        (protocol, PROTOCOL, "configState"),
        (_read(SETTINGS), SETTINGS, "configState"),
        (store, STORE, "configState"),
        (store, STORE, "#readFailed"),
        (_read(FORM), FORM, "configState"),
    ):
        if banned in text:
            raise ValueError(f"{label} 不得残留三态 configState / #readFailed（发现 {banned}）")
    reset_body = store.split("  reset(): ModelSettingsSaveResult {", 1)[1].split("#ensureLoaded", 1)[0]
    if "this.#write(stored)" in reset_body or "keyPlan(" in reset_body:
        raise ValueError(f"{STORE} 的重置不得复用普通保存的写盘或凭据规划路径")
    if "this.#reset(" in _read(HARNESS).split('ipcMain.handle("model-settings:reset"', 1)[0]:
        raise ValueError(f"{HARNESS} 不得在重置入口之前暴露 reset")
    recovery = _read(RECOVERY)
    if recovery.count("document.") or recovery.count("window.") or recovery.count(".focus("):
        raise ValueError(f"{RECOVERY} 不应依赖 DOM：判定必须保持纯函数")
    structure += 4
    settings = _read(SETTINGS)
    if "const MAX_MODEL = 256;" in settings:
        raise ValueError(f"{SETTINGS} 的模型上限不得保留旧的 256 字符")
    if "trimmed.length > limit" in settings:
        raise ValueError(f"{SETTINGS} 的模型上限不得退回 UTF-16 长度比较")
    if "const BASE_URL =" in settings:
        raise ValueError(f"{SETTINGS} 不得保留只做正则前缀匹配的端点校验")
    if "baseUrl: value.baseUrl," in settings:
        raise ValueError(f"{SETTINGS} 的脱敏视图不得原样回传端点")
    if "const openai = normalizeBaseUrl(settings.openai.baseUrl);" not in settings:
        raise ValueError(f"{SETTINGS} 读取历史配置时必须规范化端点")
    if "const openai = normalizeBaseUrl(input.openai.baseUrl);" not in store:
        raise ValueError(f"{STORE} 保存前必须独立复核端点")
    structure += 6
    return structure


MODEL_BOUND_EXPECTATIONS = (
    ("ascii-200", "m" * 200, True, "m" * 200, ""),
    ("ascii-201", "m" * 201, False, None, "OpenAI 线路的模型超过 200 个字符"),
    ("ascii-256", "m" * 256, False, None, "OpenAI 线路的模型超过 200 个字符"),
    ("emoji-128", "😀" * 128, True, "😀" * 128, ""),
    ("emoji-129", "😀" * 129, True, "😀" * 129, ""),
    ("emoji-200", "😀" * 200, True, "😀" * 200, ""),
    ("emoji-201", "😀" * 201, False, None, "OpenAI 线路的模型超过 200 个字符"),
    ("mixed-200", "a😀" * 100, True, "a😀" * 100, ""),
    ("mixed-201", "a😀" * 100 + "a", False, None, "OpenAI 线路的模型超过 200 个字符"),
    ("padded", "  gpt-5  ", True, "gpt-5", ""),
    ("space", "gpt 5", False, None, "OpenAI 线路的模型不能包含空白字符"),
    ("tab", "gpt\t5", False, None, "OpenAI 线路的模型包含控制字符"),
    ("ideographic-space", "gpt\u30005", False, None, "OpenAI 线路的模型不能包含空白字符"),
    ("unicode-nel", "gpt\u00855", False, None, "OpenAI 线路的模型不能包含空白字符"),
    ("anthropic-emoji-200", "😀" * 200, True, "😀" * 200, ""),
    ("anthropic-emoji-201", "😀" * 201, False, None, "Anthropic 线路的模型超过 200 个字符"),
    ("anthropic-space", "gpt 5", False, None, "Anthropic 线路的模型不能包含空白字符"),
)

def _kernel_model_accepts(value: str) -> bool:
    try:
        ApplicationService._validate_model_id(value)
        return True
    except ValueError:
        return False


def _kernel_base_url(value: str) -> str | None:
    try:
        return resolve_config({
            "BOSS_HARNESS_PROVIDER": "openai",
            "BOSS_HARNESS_MODEL": "gpt-fixture",
            "BOSS_HARNESS_OPENAI_API_KEY": "sk-fixture",
            "BOSS_HARNESS_OPENAI_BASE_URL": value,
        }).base_url
    except ModelConfigError:
        return None


def _copy_settings_module(folder: Path) -> Path:
    (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
    target = folder / "modelSettings.ts"
    target.write_text(
        _read(SETTINGS).replace('from "@boss-harness/shared"', 'from "./shared.ts"'),
        encoding="utf-8",
    )
    return target


def _check_settings_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        target = _copy_settings_module(Path(directory))
        payload = _run_node(
            NODE_SETTINGS_SCRIPT,
            [str(target), json.dumps([list(case) for case in ENDPOINT_CASES], ensure_ascii=False)],
        )
    if not isinstance(payload, dict):
        raise ValueError("模型配置纯函数结果不是对象")
    expected_env = [
        {"BOSS_HARNESS_PROVIDER": "openai"},
        {"BOSS_HARNESS_PROVIDER": "openai"},
        {"BOSS_HARNESS_PROVIDER": "anthropic"},
        {"BOSS_HARNESS_PROVIDER": "openai", "BOSS_HARNESS_OPENAI_BASE_URL": "https://api.example.com/v1",
         "BOSS_HARNESS_OPENAI_MODEL": "gpt-5", "BOSS_HARNESS_OPENAI_API_KEY": "sk-x", "BOSS_HARNESS_EFFORT": "high"},
        {"BOSS_HARNESS_PROVIDER": "openai"},
        {"BOSS_HARNESS_PROVIDER": "anthropic", "ANTHROPIC_BASE_URL": "https://anthropic.example.com/",
         "BOSS_HARNESS_ANTHROPIC_MODEL": "claude-sonnet-5-5", "ANTHROPIC_API_KEY": "sk-a"},
        {"BOSS_HARNESS_PROVIDER": "none", "BOSS_HARNESS_EFFORT": "low"},
        {"BOSS_HARNESS_PROVIDER": "openai", "BOSS_HARNESS_OPENAI_MODEL": "gpt-5"},
        {"BOSS_HARNESS_PROVIDER": "openai", "BOSS_HARNESS_OPENAI_BASE_URL": "https://saved.example.com/v1",
         "BOSS_HARNESS_OPENAI_MODEL": "saved", "BOSS_HARNESS_OPENAI_API_KEY": "sk-saved"},
        {"BOSS_HARNESS_PROVIDER": "anthropic", "ANTHROPIC_BASE_URL": "https://saved-anthropic.example.com/",
         "BOSS_HARNESS_ANTHROPIC_MODEL": "saved-claude", "ANTHROPIC_API_KEY": "sk-saved-a"},
        {"BOSS_HARNESS_PROVIDER": "openai", "BOSS_HARNESS_OPENAI_BASE_URL": "https://alias.example.com/v1",
         "BOSS_HARNESS_OPENAI_MODEL": "alias", "BOSS_HARNESS_OPENAI_API_KEY": "sk-alias"},
        {"BOSS_HARNESS_PROVIDER": "openai", "BOSS_HARNESS_OPENAI_BASE_URL": "https://case.example.com/v1",
         "BOSS_HARNESS_OPENAI_MODEL": "case", "BOSS_HARNESS_OPENAI_API_KEY": "sk-case"},
        {"BOSS_HARNESS_PROVIDER": "anthropic", "ANTHROPIC_BASE_URL": "https://alias-anthropic.example.com/",
         "BOSS_HARNESS_ANTHROPIC_MODEL": "alias-claude", "ANTHROPIC_API_KEY": "sk-alias-a"},
    ]
    if payload.get("env") != expected_env:
        raise ValueError(f"模型环境变量映射不符：{payload.get('env')!r}")
    valid = payload.get("validate", [])
    if len(valid) != 8:
        raise ValueError(f"模型配置校验用例数量变化：{len(valid)}")
    expected_valid = {
        "provider": "openai",
        "openai": {"baseUrl": "https://api.example.com/v1", "model": "gpt-5", "apiKey": "sk-x"},
        "anthropic": {"baseUrl": "", "model": ""},
        "effort": "high",
    }
    if valid[0] != {"ok": True, "value": expected_valid}:
        raise ValueError(f"合法输入的规范化结果不符：{valid[0]!r}")
    for index in range(1, 7):
        if valid[index] != {"ok": False}:
            raise ValueError(f"非法输入第 {index} 个用例未被拒绝：{valid[index]!r}")
    minimal = {"provider": "openai", "openai": {"baseUrl": "", "model": "gpt-5"},
               "anthropic": {"baseUrl": "", "model": ""}, "effort": ""}
    if valid[7] != {"ok": True, "value": minimal}:
        raise ValueError(f"只填模型的合法输入结果不符：{valid[7]!r}")
    base_urls = payload.get("baseUrlCases", [])
    if not isinstance(base_urls, list) or len(base_urls) != len(ENDPOINT_CASES):
        raise ValueError(f"模型端点用例数量变化：{len(base_urls) if isinstance(base_urls, list) else base_urls!r}")
    chained = 0
    for index, (item, case) in enumerate(zip(base_urls, ENDPOINT_CASES)):
        label = case.label
        accepted = case.normalized is not None
        normalized = case.normalized or ""
        if not isinstance(item, dict) or item.get("label") != label:
            raise ValueError(f"模型端点第 {index + 1} 个用例不符：{item!r}")
        if (item.get("expectedAccepted") is not accepted or item.get("expectedValue") != normalized):
            raise ValueError(f"模型端点用例 {label} 的测试常量被改写：{item!r}")
        if item.get("ok") is not accepted or item.get("value") != normalized:
            raise ValueError(f"模型端点用例 {label} 规范化结果不符：{item!r}")
        if item.get("validated") is not accepted:
            raise ValueError(f"模型端点用例 {label} 的保存校验结论不一致：{item!r}")
        message = item.get("message")
        validated_message = item.get("validatedMessage")
        if accepted and (message != "" or validated_message != ""):
            raise ValueError(f"模型端点用例 {label} 不应产生错误：{item!r}")
        if accepted:
            # 桌面保存成功只是第一步：内核必须无条件接受同一规范化结果。
            if _kernel_base_url(item["value"]) != normalized:
                raise ValueError(f"模型端点用例 {label} 的桌面保存结果未被内核接受：{item['value']!r}")
            chained += 1
        if not accepted:
            if not isinstance(message, str) or not message or not isinstance(validated_message, str) or not validated_message:
                raise ValueError(f"模型端点用例 {label} 缺少固定错误：{item!r}")
            for secret in ENDPOINT_SECRETS:
                if secret in message or secret in validated_message:
                    raise ValueError(f"模型端点用例 {label} 的错误回显了原始输入")
    bounds = payload.get("modelBounds", [])
    if not isinstance(bounds, list) or len(bounds) != len(MODEL_BOUND_EXPECTATIONS):
        raise ValueError(f"模型码点边界用例数量变化：{len(bounds) if isinstance(bounds, list) else bounds!r}")
    for index, (item, expected) in enumerate(zip(bounds, MODEL_BOUND_EXPECTATIONS)):
        label, raw, accepted, normalized, message = expected
        if not isinstance(item, dict) or item.get("label") != label or item.get("input") != raw:
            raise ValueError(f"模型码点边界第 {index + 1} 个用例不符：{item!r}")
        if item.get("codePoints") != len(raw) or item.get("utf16") != len(raw.encode("utf-16-le")) // 2:
            raise ValueError(f"模型码点边界用例 {label} 的码点 / 码元计数不符：{item!r}")
        if item.get("ok") is not accepted or item.get("value") != normalized or item.get("message") != message:
            raise ValueError(f"模型码点边界用例 {label} 结果不符：{item!r}")
        if _kernel_model_accepts(raw) != (accepted and raw == raw.strip()):
            raise ValueError(f"模型码点边界用例 {label} 与内核原始输入判定不一致")
        if _kernel_model_accepts(normalized or "") is not accepted:
            raise ValueError(f"模型码点边界用例 {label} 的规范化结果与内核不一致")
    if payload.get("keyPlan") != [{"route": "openai", "action": "keep"}, {"route": "anthropic", "action": "clear"}]:
        raise ValueError(f"凭据动作规划不符：{payload.get('keyPlan')!r}")
    view = payload.get("view") or {}
    if view.get("openai", {}).get("apiKeySet") is not True or view.get("anthropic", {}).get("apiKeySet") is not True:
        raise ValueError(f"脱敏视图未标记已设置凭据：{view!r}")
    if view.get("loadState") != "valid":
        raise ValueError(f"合法脱敏视图状态不符：{view!r}")
    if "sk-secret" in json.dumps(view) or "sk-ant" in json.dumps(view):
        raise ValueError("脱敏视图泄露了明文凭据")
    unreadable = payload.get("viewUnreadable") or {}
    if unreadable.get("openai", {}).get("apiKeySet") is not False:
        raise ValueError(f"凭据不可解密时视图仍标记为已设置：{unreadable!r}")
    unsafe_view = payload.get("viewUnsafe") or {}
    if (unsafe_view.get("loadState") != "malformed"
            or unsafe_view.get("openai", {}).get("baseUrl") != ""
            or unsafe_view.get("openai", {}).get("apiKeySet") is not True):
        raise ValueError(f"不安全端点的脱敏视图不符：{unsafe_view!r}")
    if any(secret in json.dumps(unsafe_view) for secret in ("fixture-secret", "fixture-token")):
        raise ValueError("不安全端点的脱敏视图回显了原始输入")
    # 五态 loadState 视图透传：future-version / unreadable / missing 原样进入视图。
    for key, expected in (("viewFuture", "future-version"), ("viewUnreadableLoad", "unreadable"), ("viewMissing", "missing")):
        item = payload.get(key) or {}
        if item.get("loadState") != expected or item.get("stored") is not False:
            raise ValueError(f"{key} 的 loadState 视图不符：{item!r}")
    if payload.get("parse") != [True, True, True, True]:
        raise ValueError(f"持久化解析用例不符：{payload.get('parse')!r}")
    # 未来版本细分：严格合法的未来整数归类 future-version 并携带版本号；
    # 浮点、指数、负数、零、布尔、字符串版本一律 malformed 失败关闭。
    future_versions = payload.get("futureVersions", [])
    if not isinstance(future_versions, list) or len(future_versions) != 8:
        raise ValueError(f"未来版本细分用例数量变化：{future_versions!r}")
    for item in future_versions:
        if not isinstance(item, dict):
            raise ValueError(f"未来版本细分用例不符：{item!r}")
        if item.get("kind") != item.get("expectedKind") or item.get("futureVersion") != item.get("expectedFutureVersion"):
            raise ValueError(f"未来版本细分用例 {item.get('label')} 不符：{item!r}")
        if item.get("kind") == "future-version" and item.get("futureVersion") is None:
            raise ValueError(f"未来版本细分用例 {item.get('label')} 未携带版本号")
    parse_detailed = payload.get("parseDetailed", [])
    expected_detailed = (
        ("valid", "ok", "https://api.example.com/v1/", ""),
        ("userinfo", "invalid", "", ""),
        ("query", "invalid", "", ""),
        ("fragment", "invalid", "", ""),
        ("future-v2", "future-version", "", ""),
    )
    if not isinstance(parse_detailed, list) or len(parse_detailed) != len(expected_detailed):
        raise ValueError(f"持久化详细解析用例数量变化：{parse_detailed!r}")
    for item, expected in zip(parse_detailed, expected_detailed):
        label, kind, openai_base_url, anthropic_base_url = expected
        if not isinstance(item, dict) or (
            item.get("label"), item.get("kind"), item.get("openaiBaseUrl"), item.get("anthropicBaseUrl")
        ) != (label, kind, openai_base_url, anthropic_base_url):
            raise ValueError(f"持久化详细解析用例 {label} 不符：{item!r}")
    return (len(expected_env) + len(valid) + len(base_urls) + len(bounds)
            + 1 + 3 + 4 + len(future_versions) + len(parse_detailed) + chained)


NODE_MODEL_FOCUS_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusModelAction } = await import(pathToFileURL(process.argv[2]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusModelAction(present, idle, onTrigger))));
"""


def _check_model_focus_behavior() -> int:
    payload = _run_node(NODE_MODEL_FOCUS_SCRIPT, [str(ROOT / MODEL_FOCUS)], timeout=60)
    if payload != [True, True, False, False, False]:
        raise ValueError(f"模型动作焦点判定不符：{payload!r}")
    return 5


def _check_store_behaviors() -> int:
    store_source = _read(STORE).replace('from "./modelSettings"', 'from "./modelSettings.ts"')
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        _copy_settings_module(folder)
        (folder / "modelSettingsStore.ts").write_text(store_source, encoding="utf-8")
        payload = _run_node(NODE_STORE_SCRIPT, [str(folder / "modelSettingsStore.ts"), directory])
    if not isinstance(payload, dict):
        raise ValueError("模型配置存储结果不是对象")
    label = "初始视图"
    initial = payload.get("initialView") or {}
    if (initial.get("stored") is not False or initial.get("keyState") != "none"
            or initial.get("loadState") != "missing"):
        raise ValueError(f"{label}不符：{initial!r}")
    if initial.get("provider") != "inherit":
        raise ValueError(f"{label}的默认线路不符：{initial.get('provider')!r}")
    save = payload.get("save") or {}
    if save.get("ok") is not True:
        raise ValueError(f"保存结果不符：{save!r}")
    if payload.get("mode") != "600":
        raise ValueError(f"模型配置文件权限应为 600，实际 {payload.get('mode')!r}")
    if payload.get("leaksPlainKey") is not False:
        raise ValueError("模型配置文件写入了明文凭据")
    shape = payload.get("fileShape") or {}
    if shape.get("version") != 1 or not shape.get("openai", {}).get("apiKeyEncrypted"):
        raise ValueError(f"持久化形状不符：{shape!r}")
    after = payload.get("viewAfterSave") or {}
    if (after.get("stored") is not True or after.get("keyState") != "stored"
            or after.get("loadState") != "valid" or after.get("openai", {}).get("apiKeySet") is not True):
        raise ValueError(f"保存后的视图不符：{after!r}")
    if (payload.get("plainAfterSave") or {}).get("openai", {}).get("apiKey") != "sk-secret":
        raise ValueError("保存后内存配置未持有凭据")
    reloaded = payload.get("reloadedView") or {}
    if reloaded.get("keyState") != "stored" or (payload.get("reloadedPlain") or {}).get("openai", {}).get("apiKey") != "sk-secret":
        raise ValueError("重新加载后未解密出凭据")
    if payload.get("keep") is None or payload.get("keptCiphertext") is not True or payload.get("keepPlainKey") != "sk-secret":
        raise ValueError("留空提交必须保留已保存凭据")
    if (payload.get("clearView") or {}).get("keyState") != "none" or payload.get("clearPlainKey") != "":
        raise ValueError(f"清除凭据后状态不符：{payload.get('clearView')!r}")
    blocked_view = payload.get("blockedView") or {}
    blocked_save = payload.get("blockedSave") or {}
    if blocked_view.get("keyState") != "unreadable":
        raise ValueError(f"加密不可用时视图应标记 unreadable：{blocked_view!r}")
    if blocked_save.get("ok") is not False or blocked_save.get("code") != "encryption-unavailable":
        raise ValueError(f"加密不可用时保存新凭据应被拒绝：{blocked_save!r}")
    if payload.get("blockedStillReadable") is not True:
        raise ValueError("被拒绝的保存不应改动磁盘上的已有凭据")
    broken_view = payload.get("brokenView") or {}
    broken_save = payload.get("brokenSave") or {}
    if broken_view.get("keyState") != "unreadable":
        raise ValueError(f"解密失败时视图应标记 unreadable：{broken_view!r}")
    if broken_save.get("ok") is not True:
        raise ValueError(f"凭据不可解时仍应允许保存其它字段：{broken_save!r}")
    if (payload.get("brokenViewAfterSyntax") or {}).get("keyState") != "unreadable":
        raise ValueError("保留不可解凭据时保存后仍应标记 unreadable")
    missing_save = payload.get("missingSave") or {}
    if missing_save.get("ok") is not False or missing_save.get("code") != "write-failed":
        raise ValueError(f"写盘失败应返回 write-failed：{missing_save!r}")
    if (payload.get("missingPlain") or {}) != {} and payload.get("missingPlain") is not None:
        raise ValueError(f"写盘失败时不应留下内存配置：{payload.get('missingPlain')!r}")
    read_view = payload.get("readFailView") or {}
    if read_view.get("stored") is not False or read_view.get("keyState") != "none":
        raise ValueError(f"读取失败时视图应保持默认且不声称已保存：{read_view!r}")
    if read_view.get("loadState") != "unreadable":
        raise ValueError(f"读取失败时视图应标记 unreadable：{read_view!r}")
    if payload.get("initialLoadStateMismatch") is True:
        raise ValueError("确认文件缺失时视图应标记 missing")
    for key in ("readFailSave", "readFailSaveAgain"):
        rejected = payload.get(key) or {}
        if rejected.get("ok") is not False or rejected.get("code") != "read-failed":
            raise ValueError(f"读取失败时保存应返回 read-failed：{rejected!r}")
    if payload.get("readFailStillDirectory") is not True:
        raise ValueError("读取失败时的保存不得在磁盘上留下文件")
    recovered = payload.get("recoveredSave") or {}
    if recovered.get("ok") is not True or payload.get("recoveredPlainKey") != "sk-secret" or payload.get("recoveredFile") is not True:
        raise ValueError(f"读取故障消除后未重新加载并保存：{recovered!r}")
    if payload.get("toggleHiddenKey") != "":
        raise ValueError("加密不可用时加载不应在内存中持有明文凭据")
    toggle_keep = payload.get("toggleKeep") or {}
    if toggle_keep.get("ok") is not True or payload.get("toggleKeyState") != "stored":
        raise ValueError(f"加密恢复后保留凭据保存应成功并标记 stored：{toggle_keep!r}")
    if payload.get("togglePlainKey") != "sk-secret":
        raise ValueError(f"保存后 plain() 必须按新密文重新解密：{payload.get('togglePlainKey')!r}")
    final_view = payload.get("finalView") or {}
    if final_view.get("keyState") != "none" or (payload.get("finalPlain") or {}).get("openai", {}).get("apiKey") != "":
        raise ValueError(f"清除后重新加载不应再有凭据：{final_view!r}")
    if payload.get("tempNamesUnique") is not True or payload.get("tempNamesShaped") is not True:
        raise ValueError("模型配置临时路径必须唯一且不命中固定 .tmp")
    link_save = payload.get("linkSave") or {}
    if link_save.get("ok") is not True or payload.get("linkKeyState") != "stored":
        raise ValueError(f"预植旧 .tmp 符号链接时保存应成功：{link_save!r}")
    if payload.get("linkVictim") != "DO_NOT_TOUCH" or payload.get("linkVictimMode") != "640":
        raise ValueError("预植旧 .tmp 符号链接时目标文件或其权限被改动")
    if payload.get("linkTargetIsRegular") is not True or payload.get("linkTargetMode") != "600":
        raise ValueError("预植旧 .tmp 符号链接时最终配置必须是 0600 普通文件")
    if payload.get("linkPreserved") is not True or payload.get("linkLeftovers") != []:
        raise ValueError("预植旧 .tmp 符号链接应保持原样且不得残留本次临时文件")
    plain_save = payload.get("plainSave") or {}
    if plain_save.get("ok") is not True or payload.get("plainPreplanted") != "KEEP_ME":
        raise ValueError(f"预植旧 .tmp 普通文件时保存应成功且不覆盖原文件：{plain_save!r}")
    if payload.get("plainTargetIsRegular") is not True or payload.get("plainTargetMode") != "600":
        raise ValueError("预植旧 .tmp 普通文件时最终配置必须是 0600 普通文件")
    if payload.get("plainLeftovers") != []:
        raise ValueError("预植旧 .tmp 普通文件时不得残留本次临时文件")
    rename_fail = payload.get("renameFail") or {}
    if rename_fail.get("ok") is not False or rename_fail.get("code") != "write-failed":
        raise ValueError(f"改名失败应返回 write-failed：{rename_fail!r}")
    if payload.get("renameLeftovers") != []:
        raise ValueError("改名失败后不得残留本次临时文件")
    url_initial = payload.get("urlInitialView") or {}
    if url_initial.get("stored") is not False or url_initial.get("loadState") != "missing":
        raise ValueError(f"端点保存前视图不符：{url_initial!r}")
    url_save = payload.get("urlSave") or {}
    if url_save.get("ok") is not True or payload.get("urlSavedValue") != "https://api.example.com/v1/":
        raise ValueError(f"端点保存未写入规范化结果：{url_save!r}")
    invalid_url_save = payload.get("invalidUrlSave") or {}
    if invalid_url_save.get("ok") is not False or invalid_url_save.get("code") != "invalid-input":
        raise ValueError(f"含凭据端点保存应返回 invalid-input：{invalid_url_save!r}")
    if payload.get("invalidUrlUnchanged") is not True:
        raise ValueError("含凭据端点被拒绝后不得改动磁盘配置")
    url_view = payload.get("urlViewAfterInvalid") or {}
    if url_view.get("loadState") != "valid":
        raise ValueError(f"被拒绝的端点保存不得破坏当前配置：{url_view!r}")
    legacy_view = payload.get("legacyUrlView") or {}
    if (legacy_view.get("stored") is not False or legacy_view.get("loadState") != "malformed"
            or legacy_view.get("keyState") != "none"
            or legacy_view.get("openai", {}).get("baseUrl") != ""
            or legacy_view.get("openai", {}).get("model") != ""):
        raise ValueError(f"历史含凭据配置必须整体拒绝且不回显：{legacy_view!r}")
    if payload.get("legacyUrlPlain") is not None:
        raise ValueError(f"历史含凭据配置不得进入内存：{payload.get('legacyUrlPlain')!r}")
    if payload.get("legacyUrlPreserved") is not True:
        raise ValueError("拒绝加载时不得擅自改写历史配置文件")
    if payload.get("legacyUrlCipherPreserved") is not True:
        raise ValueError("修复历史配置不得抹掉已保存的凭据密文")
    if payload.get("legacyUrlKeyRestored") is not True:
        raise ValueError("修复历史配置后已保存凭据应重新进入内存")
    legacy_after = payload.get("legacyUrlViewAfterSave") or {}
    if (legacy_after.get("loadState") != "valid"
            or legacy_after.get("openai", {}).get("apiKeySet") is not True):
        raise ValueError(f"修复历史配置后视图应恢复 loaded 并保留凭据状态：{legacy_after!r}")
    if payload.get("urlInitialView") is None or "fixture-" in json.dumps(legacy_view):
        raise ValueError("历史含凭据配置的视图回显了原始输入")
    # 未来版本：只报告状态，不读取内容、不进入内存；普通保存拒绝且不改磁盘；
    # 重置写默认 v1（0600、不含旧凭据与未来版本内容），之后保存恢复、重置拒绝。
    future_view = payload.get("futureView") or {}
    if (future_view.get("loadState") != "future-version" or future_view.get("stored") is not False
            or future_view.get("keyState") != "none" or future_view.get("openai", {}).get("model") != ""):
        raise ValueError(f"未来版本配置必须只报告状态、不读取内容：{future_view!r}")
    if payload.get("futurePlain") is not None:
        raise ValueError(f"未来版本配置不得进入内存：{payload.get('futurePlain')!r}")
    future_save = payload.get("futureSave") or {}
    if future_save.get("ok") is not False or future_save.get("code") != "read-failed":
        raise ValueError(f"未来版本配置的普通保存应被拒绝：{future_save!r}")
    if payload.get("futureFileUnchanged") is not True:
        raise ValueError("未来版本配置被拒绝的保存改动或重写了磁盘文件")
    future_reset = payload.get("futureReset") or {}
    if future_reset.get("ok") is not True:
        raise ValueError(f"未来版本配置的显式重置应写默认 v1：{future_reset!r}")
    if payload.get("futureResetMode") != "600":
        raise ValueError(f"重置后的配置文件权限应为 600，实际 {payload.get('futureResetMode')!r}")
    future_shape = payload.get("futureResetShape") or {}
    if (future_shape.get("version") != 1 or future_shape.get("provider") != "inherit"
            or future_shape.get("openai", {}).get("apiKeyEncrypted") != ""
            or future_shape.get("anthropic", {}).get("apiKeyEncrypted") != ""
            or future_shape.get("openai", {}).get("baseUrl") != ""
            or future_shape.get("openai", {}).get("model") != ""):
        raise ValueError(f"重置必须写不含旧凭据与旧字段的默认 v1：{future_shape!r}")
    if payload.get("futureResetLeaks") is True:
        raise ValueError("重置后的文件不得残留未来版本凭据、端点或模型")
    future_after = payload.get("futureResetView") or {}
    if future_after.get("loadState") != "valid" or future_after.get("stored") is not True:
        raise ValueError(f"重置后视图应恢复 valid：{future_after!r}")
    if (payload.get("futureResetPlain") or {}).get("openai", {}).get("apiKey") != "":
        raise ValueError("重置后内存配置不得持有旧凭据")
    if (payload.get("futureAfterSave") or {}).get("ok") is not True:
        raise ValueError("重置后普通保存应恢复正常")
    future_reset_again = payload.get("futureResetAgain") or {}
    if future_reset_again.get("ok") is not False or future_reset_again.get("code") != "invalid-input":
        raise ValueError(f"有效配置上的重置应被拒绝：{future_reset_again!r}")
    # 畸形版本（浮点）失败关闭：普通保存拒绝，重置只写默认 v1。
    malformed_view = payload.get("malformedVersionView") or {}
    if malformed_view.get("loadState") != "malformed":
        raise ValueError(f"浮点版本应归类 malformed：{malformed_view!r}")
    # 畸形形状但磁盘密文可提取：修复保存允许成功（端点以本次提交为准）。
    malformed_save = payload.get("malformedVersionSave") or {}
    if malformed_save.get("ok") is not True or (malformed_save.get("view") or {}).get("loadState") != "valid":
        raise ValueError(f"畸形形状配置的修复保存应成功：{malformed_save!r}")
    # 修复保存后已是有效配置：重置被拒绝（重置只针对无效 / 未来版本）。
    malformed_reset = payload.get("malformedVersionReset") or {}
    if malformed_reset.get("ok") is not False or malformed_reset.get("code") != "invalid-input":
        raise ValueError(f"有效配置上的重置应被拒绝：{malformed_reset!r}")
    # 查看无效配置后文件被外部修复：重置不得覆盖已修复文件。
    repaired_initial = payload.get("repairedInitialView") or {}
    if repaired_initial.get("loadState") != "malformed":
        raise ValueError(f"外部修复前的视图应标记 malformed：{repaired_initial!r}")
    repaired_reset = payload.get("repairedReset") or {}
    if repaired_reset.get("ok") is not False or repaired_reset.get("code") != "invalid-input":
        raise ValueError(f"已修复文件上的重置应被拒绝：{repaired_reset!r}")
    if payload.get("repairedUnchanged") is not True:
        raise ValueError("重置覆盖了已被外部修复的配置文件")
    # 查看无效配置后文件被换成另一种未来版本：重置同样拒绝覆盖。
    swapped_initial = payload.get("swappedInitialView") or {}
    if swapped_initial.get("loadState") != "malformed":
        raise ValueError(f"换版本前的视图应标记 malformed：{swapped_initial!r}")
    swapped_reset = payload.get("swappedReset") or {}
    if swapped_reset.get("ok") is not False or swapped_reset.get("code") != "invalid-input":
        raise ValueError(f"换成未来版本后的重置应被拒绝：{swapped_reset!r}")
    if (payload.get("swappedView") or {}).get("loadState") != "malformed":
        raise ValueError("重置被拒绝后视图不得改口")
    # 未来版本文件被外部修复：重置拒绝覆盖，普通保存也不重读伪装成功。
    future_repaired_initial = payload.get("futureRepairedInitialView") or {}
    if future_repaired_initial.get("loadState") != "future-version":
        raise ValueError(f"外部修复前的视图应标记 future-version：{future_repaired_initial!r}")
    future_repaired_reset = payload.get("futureRepairedReset") or {}
    if future_repaired_reset.get("ok") is not False or future_repaired_reset.get("code") != "invalid-input":
        raise ValueError(f"已修复的未来版本文件上的重置应被拒绝：{future_repaired_reset!r}")
    if payload.get("futureRepairedUnchanged") is not True:
        raise ValueError("未来版本状态下的重置改动了已修复文件")
    # 外部修复后「重新读取」恢复 valid；此后普通保存成功。
    future_reload_view = payload.get("futureReloadView") or {}
    if future_reload_view.get("loadState") != "valid":
        raise ValueError(f"外部修复后重新读取应恢复 valid：{future_reload_view!r}")
    future_reload_save = payload.get("futureReloadSave") or {}
    if future_reload_save.get("ok") is not True:
        raise ValueError(f"外部修复后的普通保存应成功：{future_reload_save!r}")
    return 88


NODE_RECOVERY_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelRecoveryPendingRestart } = await import(pathToFileURL(process.argv[2]).href);
process.stdout.write(JSON.stringify({
  malformedRecovered: modelRecoveryPendingRestart("malformed", "valid", true),
  futureRecovered: modelRecoveryPendingRestart("future-version", "valid", true),
  unreadableRecovered: modelRecoveryPendingRestart("unreadable", "valid", true),
  firstLaunchValid: modelRecoveryPendingRestart(null, "valid", true),
  missingToValid: modelRecoveryPendingRestart("missing", "valid", true),
  validToValid: modelRecoveryPendingRestart("valid", "valid", true),
  recoveredButDown: modelRecoveryPendingRestart("malformed", "valid", false),
  stillInvalid: modelRecoveryPendingRestart("malformed", "malformed", true),
  toFuture: modelRecoveryPendingRestart("valid", "future-version", true),
  toUnreadable: modelRecoveryPendingRestart("malformed", "unreadable", true),
}));
"""


def _check_recovery_behavior() -> int:
    payload = _run_node(NODE_RECOVERY_SCRIPT, [str(ROOT / RECOVERY)], timeout=60)
    if payload != {
        "malformedRecovered": True,
        "futureRecovered": True,
        "unreadableRecovered": True,
        "firstLaunchValid": False,
        "missingToValid": False,
        "validToValid": False,
        "recoveredButDown": False,
        "stillInvalid": False,
        "toFuture": False,
        "toUnreadable": False,
    }:
        raise ValueError(f"恢复待重启判定不符：{payload!r}")
    return 10


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_settings.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_settings.py")
    if "[`check_model_settings.py`](#check_model_settingspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_settings.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_settings.py 检查 {summary}")
    for fragment in ("safeStorage", "覆盖启动环境", "脱敏", "0600"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_settings.py 小节缺少「{fragment}」说明")


def check_model_settings() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_settings_behaviors()
    behavior += _check_model_focus_behavior()
    behavior += _check_store_behaviors()
    behavior += _check_recovery_behavior()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_settings()
    except (OSError, ValueError) as error:
        print(f"模型配置规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"模型配置规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
