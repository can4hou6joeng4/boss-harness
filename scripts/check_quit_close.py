#!/usr/bin/env python3
"""核对退出应用时等待内核关闭、关闭重入与退出等待期间的窗口/宿主重入。

桌面主进程的 `before-quit` 此前只同步调用 `manager.dispose()`，随后进程退出：
`HarnessClient.dispose()` 的 2.5 秒 + 1 秒两级期限挂在事件循环上，主进程一退出
就不再运行，卡住的内核会成为孤儿。`HarnessHostManager.close()` 先关闭所有宿主，
再等待它们的进程与标准输入输出句柄全部关闭；桌面退出路径等它结束才真正退出。
首个 `close()` 调用进入不可逆关闭状态，拒绝此后登记的新宿主；并发的重复调用
共用同一关闭 Promise。桌面 `before-quit` 在确认后进入不可逆退出中状态，等待
宿主关闭期间，主窗口入口、通知回到工作台与 `attachHarness()` 都不能重建窗口
或登记新宿主。

这里用 Node 24 的类型剥离加载真实 `host.ts` 与 `index.ts`，启动真实子进程：
正常内核读到标准输入结束即退出，关闭在 1 秒内完成；不读标准输入、也不理会
`SIGTERM` 的假内核要等两级期限升级到 `SIGKILL`，关闭在 3.3～5.2 秒完成且进程消失。
另用真实 `harness.ts` 与 `index.ts` 配 Electron、窗口与宿主管理器桩，在关闭
Promise 未结束时触发 `second-instance`、`activate`、通知点击与直接附加，确认
没有新窗口、新宿主或重复通知/关闭，且关闭完成后才放行最终退出。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLIENT_INDEX = "packages/app-client/src/index.ts"
CLIENT_HOST = "packages/app-client/src/host.ts"
CLIENT_APPROVAL_EXPIRY = "packages/app-client/src/approvalDeadline.ts"
CLIENT_SHARED = "packages/shared/src/index.ts"
PROTOCOL = "packages/protocol/src/index.ts"
MAIN = "apps/desktop/src/main/harness.ts"
INDEX = "apps/desktop/src/main/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

# 关闭卡住时的两级期限由客户端常量决定；网络与调度抖动只放宽上界，不放宽下界。
GRACEFUL_SECONDS = 2.5
FORCE_SECONDS = 1.0
CLOSE_UPPER_MS = 5_200
NORMAL_UPPER_MS = 1_000
SECOND_UPPER_MS = 200
KERNEL_SCRIPT = """import json
import os
import signal
import sys
import time

marker = os.environ["MARKER"]
with open(marker, "a") as handle:
    handle.write("started %d\\n" % os.getpid())
if os.environ.get("MODE") == "stubborn":
    signal.signal(signal.SIGTERM, lambda *args: None)
for raw in sys.stdin:
    try:
        frame = json.loads(raw)
    except ValueError:
        continue
    if frame.get("method") == "initialize" and "id" in frame:
        print(json.dumps({"jsonrpc": "2.0", "id": frame["id"],
                          "result": {"serverName": "quit-probe",
                                     "protocolVersion": "0.2.0"}}), flush=True)
# 正常内核在标准输入结束时退出；卡住的假内核不读标准输入之后的 EOF，也不理会 SIGTERM。
if os.environ.get("MODE") == "stubborn":
    while True:
        time.sleep(0.05)
"""
NODE_DRIVER = """\
import { readFileSync } from "node:fs";
import { HarnessHostManager } from "./host.ts";

const manager = new HarnessHostManager();
const marker = process.env.MARKER ?? "";
const hostOptions = {
  clientInfo: { name: "quit-probe", version: "1.0" },
  supportsReconnect: false,
};
const host = manager.add({
  hostId: "quit-probe",
  client: {
    command: process.env.KERNEL ?? "",
    args: JSON.parse(process.env.KERNEL_ARGS ?? "[]"),
    env: { MARKER: marker, MODE: process.env.MODE ?? "" },
    onDiagnostic: () => {},
  },
  ...hostOptions,
});
const out: Record<string, unknown> = {};
try {
  const initialized = await host.ensureReady();
  out.serverName = initialized.serverName;
  out.state = host.status().state;
  const began = performance.now();
  const closing = manager.close();
  let lateHost: ReturnType<HarnessHostManager["add"]> | null = null;
  let addError = "";
  try {
    lateHost = manager.add({
      hostId: "late",
      client: {
        command: process.env.KERNEL ?? "",
        args: JSON.parse(process.env.KERNEL_ARGS ?? "[]"),
        env: { MARKER: marker, MODE: process.env.MODE ?? "" },
        onDiagnostic: () => {},
      },
      ...hostOptions,
    });
  } catch (error) {
    addError = String((error as Error)?.message ?? error);
  }
  const concurrent = manager.close();
  out.reentrantSame = concurrent === closing;
  out.hostsWhileClosing = manager.list().length;
  out.addRejectedWhileClosing = addError === "harness host manager is closing";
  out.addError = addError;
  await closing;
  out.closeMs = Math.round(performance.now() - began);
  if (lateHost) {
    lateHost.dispose();
    await lateHost.waitForClose();
  }
  out.hostsAfterClose = manager.list().length;
  let afterCloseError = "";
  try {
    manager.add({
      hostId: "after-close",
      client: {
        command: process.env.KERNEL ?? "",
        args: JSON.parse(process.env.KERNEL_ARGS ?? "[]"),
        env: { MARKER: marker, MODE: process.env.MODE ?? "" },
        onDiagnostic: () => {},
      },
      ...hostOptions,
    });
  } catch (error) {
    afterCloseError = String((error as Error)?.message ?? error);
  }
  out.addRejectedAfterClose = afterCloseError === "harness host manager is closing";
  const again = performance.now();
  await manager.close();
  out.secondCloseMs = Math.round(performance.now() - again);
  const markerText = readFileSync(marker, "utf8");
  const pid = Number((markerText.split(/\\s+/)[1] ?? "0"));
  out.startedKernels = markerText.split("\\n").filter((line) => line.startsWith("started ")).length;
  try { process.kill(pid, 0); out.kernelAlive = true; } catch { out.kernelAlive = false; }
} catch (error) {
  out.error = String((error as Error)?.message ?? error);
}
process.stdout.write(JSON.stringify(out) + "\\n", () => process.exit(0));
"""

REENTRY_DRIVER = """\
import {
  app,
  appProbe,
  BrowserWindow,
  makeQuitEvent,
  notificationProbe,
  windowProbe,
} from "./electronStub.ts";
import { appClientProbe } from "./appClientStub.ts";
import { quitConfirmationProbe } from "./quitConfirmationStub.ts";
import { attachHarness, isQuitting } from "./harness.ts";
import { stateProbe } from "./windowStateStub.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const flush = async (): Promise<void> => {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise<void>((resolve) => setImmediate(resolve));
};

await import("./index.ts");
for (let attempt = 0; attempt < 10 && windowProbe.created === 0; attempt += 1) await flush();

expect("初始主窗口只创建一次", windowProbe.created === 1);
expect("初始宿主只登记一次", appClientProbe.addCalls === 1 && appClientProbe.connections.length === 1);
expect("启动完成后尚未进入退出流程", isQuitting() === false);

const firstWindow = windowProbe.lastWindow;
const firstConnection = appClientProbe.connections[0];
if (!firstWindow || !firstConnection) throw new Error("初始窗口或宿主连接桩缺失");
firstWindow.destroyed = true;
firstWindow.emit("closed");
await flush();

for (const listener of firstConnection.notifications) {
  listener({
    jsonrpc: "2.0",
    method: "approval/requested",
    params: {
      approvalId: "approval-1",
      threadId: "thread-1",
      itemId: "item-1",
      toolName: "boss_hr_greet",
      summary: "probe",
      consequential: true,
    },
  });
}
const nativeNotification = notificationProbe.instances.at(-1);
const click = nativeNotification?.listeners("click")[0] as (() => void) | undefined;
expect("已生成可点击的审批通知", nativeNotification !== undefined && typeof click === "function");

const createdBeforeQuit = windowProbe.created;
const readsBeforeQuit = stateProbe.reads;
const addsBeforeQuit = appClientProbe.addCalls;
const connectionsBeforeQuit = appClientProbe.connections.length;

const firstQuit = makeQuitEvent();
app.emit("before-quit", firstQuit);
expect("首次退出请求被拦截等待宿主关闭", firstQuit.defaultPrevented === true);
expect("退出中状态不可逆置位", isQuitting() === true);
expect("宿主关闭入口只启动一次", appClientProbe.closeCalls === 1);

app.emit("second-instance");
await flush();
expect("second-instance 不再重建窗口或读取状态",
  windowProbe.created === createdBeforeQuit && stateProbe.reads === readsBeforeQuit);
expect("second-instance 不再登记宿主",
  appClientProbe.addCalls === addsBeforeQuit && appClientProbe.connections.length === connectionsBeforeQuit);

app.emit("activate");
await flush();
expect("activate 不再重建窗口或登记宿主",
  windowProbe.created === createdBeforeQuit && stateProbe.reads === readsBeforeQuit &&
  appClientProbe.addCalls === addsBeforeQuit);

click?.();
await flush();
expect("通知点击不再经窗口工厂重建主窗口",
  windowProbe.created === createdBeforeQuit && stateProbe.reads === readsBeforeQuit &&
  appClientProbe.addCalls === addsBeforeQuit);

const strayWindow = new BrowserWindow();
attachHarness(strayWindow);
expect("退出中 attachHarness 不再登记宿主",
  appClientProbe.addCalls === addsBeforeQuit && appClientProbe.connections.length === connectionsBeforeQuit);
expect("退出中 attachHarness 不再挂载窗口监听",
  strayWindow.listenerCount("closed") === 0 && strayWindow.listenerCount("close") === 0 &&
  strayWindow.webContents.listenerCount("did-finish-load") === 0);

const repeatedQuit = makeQuitEvent();
app.emit("before-quit", repeatedQuit);
expect("重复退出请求仍被拦截", repeatedQuit.defaultPrevented === true);
expect("重复退出请求不再次询问确认", quitConfirmationProbe.calls === 1);
expect("重复退出请求不重启宿主关闭", appClientProbe.closeCalls === 1);
expect("宿主关闭尚未完成时不会提前退出", appProbe.quitCalls === 0);

const deferred = appClientProbe.closeDeferred;
if (!deferred) throw new Error("宿主关闭 Promise 缺失");
deferred.resolve();
await flush();
expect("旧宿主关闭完成后才真正退出", appProbe.quitCalls === 1);
expect("最终退出事件不被拦截", appProbe.lastQuitPrevented === false);
expect("退出中状态在关闭完成后仍保持不可逆", isQuitting() === true);
expect("整个退出等待期间未重建窗口或登记新宿主",
  windowProbe.created === createdBeforeQuit && appClientProbe.addCalls === addsBeforeQuit);

await new Promise<void>((resolve) => {
  process.stdout.write(JSON.stringify({ passed }) + "\\n", () => resolve());
});
"""

EXPECTED_REENTRY_BEHAVIORS = 21

ELECTRON_STUB = """\
import { EventEmitter } from "node:events";

(globalThis as { __dirname?: string }).__dirname = "/tmp/boss-harness-reentry";

export type BeforeQuitEvent = { defaultPrevented: boolean; preventDefault(): void };
export function makeQuitEvent(): BeforeQuitEvent {
  return { defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
}

export const appProbe = {
  name: "",
  paths: new Map<string, string>(),
  quitCalls: 0,
  lastQuitPrevented: false,
  exitCalls: [] as number[],
};

export class FakeApp extends EventEmitter {
  dock = { setIcon() {} };
  get isPackaged(): boolean { return true; }
  setName(name: string): void { appProbe.name = name; }
  setPath(name: string, value: string): void { appProbe.paths.set(name, value); }
  getPath(name: string): string { return appProbe.paths.get(name) ?? "/tmp/boss-harness-reentry"; }
  getAppPath(): string { return "/tmp/boss-harness-reentry"; }
  getVersion(): string { return "0.0.0"; }
  requestSingleInstanceLock(): boolean { return true; }
  whenReady(): Promise<void> { return Promise.resolve(); }
  quit(): void {
    appProbe.quitCalls += 1;
    const event = makeQuitEvent();
    this.emit("before-quit", event);
    appProbe.lastQuitPrevented = event.defaultPrevented;
  }
  exit(code: number): void { appProbe.exitCalls.push(code); }
  setBadgeCount(): boolean { return true; }
}

export const app = new FakeApp();

export class FakeWebContents extends EventEmitter {
  window: BrowserWindow | null = null;
  isDestroyed(): boolean { return false; }
  send(): void {}
  isLoadingMainFrame(): boolean { return false; }
}

export const windowProbe = {
  created: 0,
  lastWindow: null as BrowserWindow | null,
  focused: null as BrowserWindow | null,
};

export class BrowserWindow extends EventEmitter {
  destroyed = false;
  minimized = false;
  shown = 0;
  focused = 0;
  webContents = new FakeWebContents();
  constructor() {
    super();
    this.webContents.window = this;
    windowProbe.lastWindow = this;
  }
  static getFocusedWindow(): BrowserWindow | null { return windowProbe.focused; }
  static fromWebContents(sender: FakeWebContents): BrowserWindow | null { return sender.window; }
  isDestroyed(): boolean { return this.destroyed; }
  isMinimized(): boolean { return this.minimized; }
  restore(): void { this.minimized = false; }
  show(): void { this.shown += 1; }
  focus(): void { this.focused += 1; }
  close(): void { this.destroyed = true; this.emit("closed"); }
}

export const notificationProbe = { instances: [] as Notification[] };

export class Notification extends EventEmitter {
  static isSupported(): boolean { return true; }
  options: unknown;
  shown = 0;
  closed = 0;
  constructor(options: unknown) {
    super();
    this.options = options;
    notificationProbe.instances.push(this);
  }
  show(): void { this.shown += 1; }
  close(): void { this.closed += 1; }
}

export const dialog = {
  showMessageBox(): Promise<never> {
    return Promise.reject(new Error("unexpected quit confirmation in reentry probe"));
  },
  showSaveDialog(): Promise<{ canceled: boolean; filePath: string }> {
    return Promise.resolve({ canceled: true, filePath: "" });
  },
};

export const ipcMain = {
  handlers: new Map<string, (...args: any[]) => unknown>(),
  handle(channel: string, handler: (...args: any[]) => unknown): void {
    this.handlers.set(channel, handler);
  },
};

export const safeStorage = {
  isEncryptionAvailable: (): boolean => false,
  encryptString: (): Buffer => Buffer.alloc(0),
  decryptString: (): string => "",
};
export const shell = { showItemInFolder(): void {} };
export const screen = {
  getAllDisplays: () => [{ workArea: { x: 0, y: 0, width: 1440, height: 900 } }],
};
"""

APP_CLIENT_STUB = """\
export const appClientProbe = {
  addCalls: 0,
  closeCalls: 0,
  connections: [] as FakeConnection[],
  closeDeferred: null as null | { promise: Promise<void>; resolve: () => void },
};

export class HarnessRpcError extends Error {
  code: number;
  data: unknown;
  constructor(message: string, code = -1, data?: unknown) {
    super(message);
    this.code = code;
    this.data = data;
  }
}

export class FakeConnection {
  hostId: string;
  notifications = new Set<(notification: unknown) => void>();
  statusListeners = new Set<(notification: unknown) => void>();
  readyCalls = 0;
  constructor(hostId: string) { this.hostId = hostId; }
  status() {
    return {
      hostId: this.hostId,
      state: "ready",
      generation: 1,
      running: true,
      reconnectAttempt: 0,
      startupFailed: false,
      wasReady: true,
      willRetry: false,
    };
  }
  ensureReady() {
    this.readyCalls += 1;
    return Promise.resolve({ serverName: "reentry-probe", protocolVersion: "0.2.0" });
  }
  onStatus(listener: (notification: unknown) => void): () => void {
    this.statusListeners.add(listener);
    return () => { this.statusListeners.delete(listener); };
  }
  onNotification(listener: (notification: unknown) => void): () => void {
    this.notifications.add(listener);
    return () => { this.notifications.delete(listener); };
  }
  request(): Promise<unknown> { return Promise.resolve({}); }
  reconnect(): Promise<unknown> { return Promise.resolve({}); }
  dispose(): void {}
}

export class HarnessHostManager {
  #hosts = new Map<string, FakeConnection>();
  add(options: { hostId: string }): FakeConnection {
    appClientProbe.addCalls += 1;
    if (this.#hosts.has(options.hostId)) throw new Error("harness host already registered");
    const connection = new FakeConnection(options.hostId);
    appClientProbe.connections.push(connection);
    this.#hosts.set(options.hostId, connection);
    return connection;
  }
  get(hostId = "local"): FakeConnection {
    const host = this.#hosts.get(hostId);
    if (!host) throw new Error("unknown harness host");
    return host;
  }
  list() { return [...this.#hosts.values()].map((host) => host.status()); }
  close(): Promise<void> {
    appClientProbe.closeCalls += 1;
    if (!appClientProbe.closeDeferred) {
      let resolve!: () => void;
      const promise = new Promise<void>((done) => { resolve = done; });
      appClientProbe.closeDeferred = { promise, resolve };
    }
    return appClientProbe.closeDeferred.promise;
  }
}
"""

QUIT_CONFIRMATION_STUB = """\
export const quitConfirmationProbe = { calls: 0 };
export function quitConfirmationContent(): null {
  quitConfirmationProbe.calls += 1;
  return null;
}
"""

APPROVAL_NOTIFICATION_STUB = """\
export function approvalNotificationContent(notification: any) {
  if (!notification || notification.method !== "approval/requested") return null;
  const params = notification.params ?? {};
  return {
    approvalId: String(params.approvalId ?? ""),
    title: "待批准：boss_hr_greet",
    body: "probe",
    threadId: String(params.threadId ?? ""),
    itemId: String(params.itemId ?? ""),
  };
}
export function rememberApproval(): boolean { return true; }
"""

TURN_NOTIFICATION_STUB = """\
export function readTurnEvent(): null { return null; }
export function recordTurnStart(): void {}
export function turnNotificationContent(): null { return null; }
"""

NOTIFICATION_REGISTRY_STUB = """\
export class NotificationRegistry {
  show(notification: { show(): void }): void { notification.show(); }
  dismiss(): boolean { return false; }
  dismissPrefix(): number { return 0; }
}
"""

PLATFORM_LOGIN_STUB = """\
export class PlatformLogin {
  constructor(_request: unknown, _publish: unknown) {}
  cancel(): void {}
  read(): unknown { return null; }
  open(): Promise<void> { return Promise.resolve(); }
  control(): Promise<void> { return Promise.resolve(); }
}
"""

STARTUP_CHECK_STUB = """\
export class ManualStartupCheck {
  request(run: () => Promise<unknown>): Promise<unknown> { return run(); }
  cancel(): void {}
}
export class StartupDiagnostics {
  result = undefined;
  constructor(_run?: unknown, _publish?: unknown) {}
  request(): void {}
  reset(): void {}
  settled(): Promise<void> { return Promise.resolve(); }
}
export function closeStartupChecks(): Promise<void> { return Promise.resolve(); }
export function runStartupCheck(): Promise<{ kind: string }> { return Promise.resolve({ kind: "ok" }); }
"""

MAIN_FRAME_PUSH_STUB = """\
export function sendToTrustedMainFrame(): void {}
export function sendToTrustedMainFrameWhenLoaded(): void {}
"""

SESSION_EXPORT_CONFIRMATION_STUB = """\
export function sessionExportPlaintextConfirmationContent(): { message: string } {
  return { message: "probe" };
}
"""

MODEL_SETTINGS_STUB = """\
export const MODEL_ENV_KEYS: string[] = [];
export function modelEnv(): Record<string, string> { return {}; }
export function validateSettingsInput(value: unknown): { ok: true; value: unknown } {
  return { ok: true, value };
}
"""

MODEL_SETTINGS_STORE_STUB = """\
export class ModelSettingsStore {
  constructor(_path?: string, _codec?: unknown) {}
  plain(): Record<string, string> { return {}; }
  view(): Record<string, unknown> { return {}; }
  save(_value: unknown): { ok: true } { return { ok: true }; }
}
"""

SECURITY_STUB = """\
export function isTrustedRendererUrl(): boolean { return true; }
export function sessionExportFileName(): string { return "session.md"; }
export function validateHarnessRequest(payload: unknown): any { return payload; }
export function validateLoginContext(payload: unknown): any { return payload; }
export function validateSessionExportRequest(payload: unknown): any { return payload; }
export function validateThreadExportResponse(value: unknown): any { return value; }
"""

SHARED_STUB = """\
export function chooseProviderOverride(value: unknown): unknown { return value; }
export function choosePythonInterpreter(): string { return "/usr/bin/python3"; }
"""

WINDOW_STUB = """\
import { BrowserWindow, windowProbe } from "./electronStub.ts";
export function createMainWindow(_state: unknown): BrowserWindow {
  windowProbe.created += 1;
  return new BrowserWindow();
}
"""

PROFILE_STUB = """\
export const USER_DATA_DIR_ENV = "BOSS_HARNESS_USER_DATA_DIR";
export function resolveUserDataProfile(): { kind: "default" } { return { kind: "default" }; }
export function adoptLegacyUserData(_current: string, _legacy: string): void {}
"""

WINDOW_STATE_STUB = """\
export const stateProbe = { reads: 0 };
export function readWindowState(): null {
  stateProbe.reads += 1;
  return null;
}
export function restoreWindowState(): { x: number; y: number; width: number; height: number; maximized: boolean } {
  return { x: 0, y: 0, width: 1024, height: 768, maximized: false };
}
export function trackWindowState(): void {}
"""

REENTRY_STUBS = (
    ("electronStub.ts", ELECTRON_STUB),
    ("appClientStub.ts", APP_CLIENT_STUB),
    ("quitConfirmationStub.ts", QUIT_CONFIRMATION_STUB),
    ("approvalNotificationStub.ts", APPROVAL_NOTIFICATION_STUB),
    ("turnNotificationStub.ts", TURN_NOTIFICATION_STUB),
    ("notificationRegistryStub.ts", NOTIFICATION_REGISTRY_STUB),
    ("notificationBadgeStub.ts", 'export function normalizeBadgeCount(value: unknown): number | null { return typeof value === "number" ? value : null; }\n'),
    ("trustedIpcStub.ts", 'export function setTrustedIpcWindows(): void {}\nexport function trustedSender(): void {}\n'),
    ("platformLoginStub.ts", PLATFORM_LOGIN_STUB),
    ("rpcErrorsStub.ts", "export function preservesRpcError(): boolean { return false; }\n"),
    ("pythonFileStub.ts", "export function isExecutableFile(): boolean { return false; }\n"),
    ("exportErrorsStub.ts", "export function sessionExportWriteError(error: unknown): string { return String(error); }\n"),
    ("sessionExportWriteStub.ts", "export async function writeSessionExport() { return { permissionError: null, permissionsUnchanged: true }; }\n"),
    ("startupCheckStub.ts", STARTUP_CHECK_STUB),
    ("mainFramePushStub.ts", MAIN_FRAME_PUSH_STUB),
    ("sessionExportConfirmationStub.ts", SESSION_EXPORT_CONFIRMATION_STUB),
    ("modelSettingsStub.ts", MODEL_SETTINGS_STUB),
    ("modelSettingsStoreStub.ts", MODEL_SETTINGS_STORE_STUB),
    ("securityStub.ts", SECURITY_STUB),
    ("sharedStub.ts", SHARED_STUB),
    ("protocolStub.ts", "export {};\n"),
    ("windowStub.ts", WINDOW_STUB),
    ("profileStub.ts", PROFILE_STUB),
    ("windowStateStub.ts", WINDOW_STATE_STUB),
)

HARNESS_IMPORT_REWRITES = (
    ('from "electron"', 'from "./electronStub.ts"'),
    ('from "@boss-harness/app-client"', 'from "./appClientStub.ts"'),
    ('from "@boss-harness/protocol"', 'from "./protocolStub.ts"'),
    ('from "@boss-harness/shared"', 'from "./sharedStub.ts"'),
    ('from "./security"', 'from "./securityStub.ts"'),
    ('from "./platformLogin"', 'from "./platformLoginStub.ts"'),
    ('from "./rpcErrors"', 'from "./rpcErrorsStub.ts"'),
    ('from "./pythonFile"', 'from "./pythonFileStub.ts"'),
    ('from "./exportErrors"', 'from "./exportErrorsStub.ts"'),
    ('from "./sessionExportWrite"', 'from "./sessionExportWriteStub.ts"'),
    ('from "./approvalNotification"', 'from "./approvalNotificationStub.ts"'),
    ('from "./turnNotification"', 'from "./turnNotificationStub.ts"'),
    ('from "./quitConfirmation"', 'from "./quitConfirmationStub.ts"'),
    ('from "./notificationBadge"', 'from "./notificationBadgeStub.ts"'),
    ('from "./notificationRegistry"', 'from "./notificationRegistryStub.ts"'),
    ('from "./trustedIpc"', 'from "./trustedIpcStub.ts"'),
    ('from "./startupCheck"', 'from "./startupCheckStub.ts"'),
    ('from "./mainFramePush"', 'from "./mainFramePushStub.ts"'),
    ('from "./sessionExportConfirmation"', 'from "./sessionExportConfirmationStub.ts"'),
    ('from "./modelSettings"', 'from "./modelSettingsStub.ts"'),
    ('from "./modelSettingsStore"', 'from "./modelSettingsStoreStub.ts"'),
)

INDEX_IMPORT_REWRITES = (
    ('from "electron"', 'from "./electronStub.ts"'),
    ('from "./window"', 'from "./windowStub.ts"'),
    ('from "./harness"', 'from "./harness.ts"'),
    ('from "./profile"', 'from "./profileStub.ts"'),
    ('from "./windowState"', 'from "./windowStateStub.ts"'),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _check_structure() -> int:
    host = _read(CLIENT_HOST)
    main = _read(MAIN)
    index = _read(INDEX)
    checked = 0
    for fragment in ("close(): Promise<void> {",
                     "#closing = false;",
                     "#closingPromise: Promise<void> | null = null;",
                     'if (this.#closing) throw new Error("harness host manager is closing");',
                     "if (this.#closingPromise) return this.#closingPromise;",
                     "this.#closingPromise = closing;",
                     "await Promise.all(hosts.map((host) => host.waitForClose()));"):
        if fragment not in host:
            raise ValueError(f"{CLIENT_HOST} 缺少宿主关闭与重入片段：{fragment}")
        checked += 1
    add_at = host.index("add(options: HarnessHostOptions): HarnessHostConnection {")
    closing_check = host.index('if (this.#closing) throw new Error("harness host manager is closing");', add_at)
    duplicate_check = host.index("if (this.#hosts.has(options.hostId))", add_at)
    if not closing_check < duplicate_check:
        raise ValueError(f"{CLIENT_HOST} 的 add() 必须先拒绝关闭中的登记")
    checked += 1
    # 必须先进入不可逆关闭态并登记重入 Promise，再让每个宿主发起关闭、最后等待收尾。
    close_at = host.index("close(): Promise<void> {")
    reentrant_at = host.index("if (this.#closingPromise) return this.#closingPromise;", close_at)
    closing_at = host.index("this.#closing = true;", close_at)
    promise_at = host.index("this.#closingPromise = closing;", close_at)
    dispose_at = host.index("host.dispose()", close_at)
    wait_at = host.index("host.waitForClose()", close_at)
    if not reentrant_at < closing_at < promise_at < dispose_at < wait_at:
        raise ValueError(f"{CLIENT_HOST} 的 close() 必须先登记关闭态与重入 Promise，再关闭并等待宿主")
    checked += 1
    if "manager.close()" not in main:
        raise ValueError(f"{MAIN} 的退出路径没有调用 manager.close()")
    if "manager.dispose();" in main:
        raise ValueError(f"{MAIN} 的退出路径仍在直接调用 manager.dispose()")
    checked += 2
    quit_at = main.index('app.on("before-quit"')
    quit_end = main.index("});", main.index("quitReady = true; app.quit();", quit_at))
    quit_body = main[quit_at:quit_end + 3]
    prevent_at = quit_body.index("event.preventDefault()")
    close_call_at = quit_body.index("manager.close()")
    if not prevent_at < close_call_at:
        raise ValueError(f"{MAIN} 必须先拦住本次退出、再开始关闭宿主")
    checked += 1
    confirm_at = quit_body.index("confirmQuit(event)")
    quitting_at = quit_body.index("quitting = true;")
    if not confirm_at < quitting_at < close_call_at:
        raise ValueError(f"{MAIN} 必须在确认退出后才置位退出中状态并开始关闭宿主")
    checked += 1
    early_quit_at = quit_body.index("if (quitting) { event.preventDefault(); return; }")
    if not early_quit_at < confirm_at:
        raise ValueError(f"{MAIN} 的重复退出必须在再次询问确认前被拦截")
    checked += 1
    if "if (quitReady) return;" not in quit_body or "quitReady = true; app.quit();" not in quit_body:
        raise ValueError(f"{MAIN} 缺少关闭完成后的退出放行标记")
    checked += 1
    for fragment in ("let quitting = false;",
                     "export function isQuitting(): boolean {\n  return quitting;\n}",
                     "if (quitting) { event.preventDefault(); return; }",
                     "quitting = true;"):
        if fragment not in main:
            raise ValueError(f"{MAIN} 缺少退出中状态片段：{fragment}")
        checked += 1
    reveal_start = main.index("function revealWindow(): BrowserWindow | null {")
    reveal_end = main.index("function sendWhenLoaded(", reveal_start)
    reveal_body = main[reveal_start:reveal_end]
    reveal_guard = reveal_body.find("if (isQuitting()) return null;")
    if reveal_guard < 0 or reveal_guard > reveal_body.find("windowFactory?.()"):
        raise ValueError(f"{MAIN} 的 revealWindow() 必须在窗口工厂前拒绝退出中的重建")
    checked += 1
    attach_start = main.index("export function attachHarness(window: BrowserWindow): void {")
    attach_body = main[attach_start:]
    attach_guard = attach_body.find("if (isQuitting()) return;")
    if attach_guard < 0 or attach_guard > attach_body.find("if (windows.has(window)) return;"):
        raise ValueError(f"{MAIN} 的 attachHarness() 必须最先拒绝退出中的附加")
    if attach_guard > attach_body.find("host ??= createHost();"):
        raise ValueError(f"{MAIN} 的 attachHarness() 必须在创建宿主前拒绝退出中的附加")
    checked += 1
    if 'import { attachHarness, isQuitting, setHarnessWindowFactory } from "./harness";' not in index:
        raise ValueError(f"{INDEX} 必须从 harness 导入退出中状态")
    checked += 1
    show_start = index.index("function showMainWindow(): BrowserWindow | null {")
    show_end = index.index("\nif (!profileReady)", show_start)
    show_body = index[show_start:show_end]
    show_guard = show_body.find("if (isQuitting()) return null;")
    if show_guard < 0 or show_guard > show_body.find("const existing ="):
        raise ValueError(f"{INDEX} 的 showMainWindow() 必须在复用或重建窗口前拒绝退出中的请求")
    if show_guard > show_body.find("readWindowState(statePath)") or show_guard > show_body.find("createMainWindow(restored)"):
        raise ValueError(f"{INDEX} 的 showMainWindow() 不得在退出中读取窗口状态或创建窗口")
    checked += 1
    # 关窗确认后的退出：两处 quitAfterClose 分支必须先置 quitConfirmed=true 再排 app.quit()，
    # 避免 before-quit 再走 confirmQuit 生成第二次确认框。
    quit_after_close_count = attach_body.count("if (quitAfterClose) {")
    if quit_after_close_count != 2:
        raise ValueError(f"{MAIN} 的 close 处理器应有 2 处 quitAfterClose 分支，实际 {quit_after_close_count}")
    checked += 1
    branch_positions: list[int] = []
    cursor = 0
    while True:
        found = attach_body.find("if (quitAfterClose) {", cursor)
        if found < 0:
            break
        branch_positions.append(found)
        cursor = found + 1
    if len(branch_positions) != 2:
        raise ValueError(f"{MAIN} 未找到 2 处 quitAfterClose 分支")
    for pos in branch_positions:
        block = attach_body[pos:pos + 400]
        flag_at = block.find("quitConfirmed = true;")
        quit_at = block.find("setImmediate(() => app.quit());")
        if flag_at < 0 or quit_at < 0 or flag_at > quit_at:
            raise ValueError(f"{MAIN} 的 quitAfterClose 分支必须先置 quitConfirmed=true 再排 app.quit()")
        checked += 2
    return checked


def _prepare(folder: Path, scenario: str) -> tuple[Path, Path]:
    for name in ("home", "workspace"):
        (folder / name).mkdir(parents=True, exist_ok=True)
    # 只驱动宿主：去掉 index.ts 对 host.ts 的再导出，其余源码原样使用。
    index = _read(CLIENT_INDEX)
    for line in ('export { HarnessHostConnection, HarnessHostManager } from "./host";\n',
                 'export type { HarnessConnectionState, HarnessConnectionStatus, HarnessHostOptions } from "./host";\n'):
        index = index.replace(line, "")
    (folder / "index.ts").write_text(index, encoding="utf-8")
    # Node 的类型剥离不支持 node_modules：把协议源码复制到本地，只改导入路径。
    host = _read(CLIENT_HOST)
    host = host.replace('from "@boss-harness/protocol";', 'from "./protocol.ts";')
    host = host.replace('from "./approvalDeadline";', 'from "./approvalDeadline.ts";')
    host = host.replace('from "./index";', 'from "./index.ts";')
    (folder / "host.ts").write_text(host, encoding="utf-8")
    approval_deadline = _read(CLIENT_APPROVAL_EXPIRY).replace(
        'from "@boss-harness/shared";', 'from "./shared.ts";'
    )
    (folder / "approvalDeadline.ts").write_text(approval_deadline, encoding="utf-8")
    (folder / "shared.ts").write_text(_read(CLIENT_SHARED), encoding="utf-8")
    (folder / "protocol.ts").write_text(_read(PROTOCOL), encoding="utf-8")
    (folder / "driver.ts").write_text(NODE_DRIVER, encoding="utf-8")
    kernel = folder / "kernel.py"
    kernel.write_text(KERNEL_SCRIPT, encoding="utf-8")
    marker = folder / f"{scenario}.marker"
    return kernel, marker


def _run_scenario(folder: Path, scenario: str) -> dict:
    kernel, marker = _prepare(folder, scenario)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(folder / "home"),
        "TMPDIR": str(folder),
        "MARKER": str(marker),
        "MODE": scenario,
        "KERNEL": sys.executable,
        "KERNEL_ARGS": json.dumps([str(kernel)]),
    }
    try:
        result = subprocess.run(["node", str(folder / "driver.ts")], capture_output=True, text=True,
                                timeout=30, env=env, cwd=str(folder))
    except subprocess.TimeoutExpired:
        raise ValueError(f"退出关闭驱动超时（{scenario}）") from None
    if result.returncode != 0:
        raise ValueError(f"退出关闭驱动失败（{scenario}）：{(result.stderr or result.stdout).strip()[:400]}")
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if not lines:
        raise ValueError(f"退出关闭驱动没有输出结果（{scenario}）：{result.stdout.strip()[:200]}")
    return json.loads(lines[-1])


def _check_behaviors() -> int:
    checked = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        base = Path(directory)
        normal = _run_scenario(base / "normal", "normal")
        if normal.get("error"):
            raise ValueError(f"正常内核的宿主关闭失败：{normal['error']}")
        close = normal.get("closeMs")
        second = normal.get("secondCloseMs")
        if normal.get("serverName") != "quit-probe" or normal.get("state") != "ready":
            raise ValueError(f"正常内核没有完成握手：{normal}")
        checked += 1
        if not isinstance(close, int) or close > NORMAL_UPPER_MS:
            raise ValueError(f"正常内核的关闭没有在 1 秒内完成：{close!r} 毫秒")
        checked += 1
        if normal.get("kernelAlive") is not False:
            raise ValueError(f"正常内核在 close() 之后仍在运行：{normal.get('kernelAlive')!r}")
        checked += 1
        if normal.get("hostsWhileClosing") != 0 or normal.get("hostsAfterClose") != 0 or not isinstance(second, int) or second > SECOND_UPPER_MS:
            raise ValueError(f"宿主关闭后没有清空或重复关闭开销异常：{normal.get('hostsWhileClosing')!r}、{normal.get('hostsAfterClose')!r}、{second!r}")
        checked += 1
        if normal.get("reentrantSame") is not True:
            raise ValueError(f"并发 close() 没有复用同一关闭 Promise：{normal.get('reentrantSame')!r}")
        checked += 1
        if normal.get("addRejectedWhileClosing") is not True or normal.get("addError") != "harness host manager is closing":
            raise ValueError(f"close() 开始后仍接受新宿主或错误不符：{normal.get('addRejectedWhileClosing')!r}、{normal.get('addError')!r}")
        checked += 1
        if normal.get("addRejectedAfterClose") is not True:
            raise ValueError(f"close() 完成后仍接受新宿主：{normal.get('addRejectedAfterClose')!r}")
        checked += 1
        if normal.get("startedKernels") != 1:
            raise ValueError(f"关闭期间出现了额外的内核进程：{normal.get('startedKernels')!r}")
        checked += 1

        stubborn = _run_scenario(base / "stubborn", "stubborn")
        if stubborn.get("error"):
            raise ValueError(f"卡住内核的宿主关闭失败：{stubborn['error']}")
        close = stubborn.get("closeMs")
        if not isinstance(close, int) or not (GRACEFUL_SECONDS + FORCE_SECONDS - 0.2) * 1000 <= close <= CLOSE_UPPER_MS:
            raise ValueError(f"卡住的内核没有按两级期限收尾：{close!r} 毫秒")
        checked += 1
        if stubborn.get("kernelAlive") is not False:
            raise ValueError(f"卡住的内核在 close() 之后仍在运行：{stubborn.get('kernelAlive')!r}")
        checked += 1
        if stubborn.get("hostsAfterClose") != 0:
            raise ValueError(f"卡住内核关闭后宿主列表没有清空：{stubborn.get('hostsAfterClose')!r}")
        checked += 1
        if stubborn.get("reentrantSame") is not True:
            raise ValueError(f"卡住内核关闭时并发 close() 没有复用同一 Promise：{stubborn.get('reentrantSame')!r}")
        checked += 1
        if stubborn.get("addRejectedWhileClosing") is not True or stubborn.get("addRejectedAfterClose") is not True or stubborn.get("startedKernels") != 1:
            raise ValueError(f"卡住内核关闭期间登记状态或进程数异常：{stubborn}")
        checked += 1

        reentry = _run_reentry(base / "reentry")
        if reentry.get("passed") != EXPECTED_REENTRY_BEHAVIORS:
            raise ValueError(f"退出重入行为数量不符：{reentry!r}")
        checked += EXPECTED_REENTRY_BEHAVIORS
    return checked


def _prepare_reentry(folder: Path) -> None:
    (folder / "home").mkdir(parents=True, exist_ok=True)
    for name, content in REENTRY_STUBS:
        (folder / name).write_text(content, encoding="utf-8")
    harness = _read(MAIN)
    for old, new in HARNESS_IMPORT_REWRITES:
        if old not in harness:
            raise ValueError(f"{MAIN} 缺少重入检查预期的导入形式：{old}")
        harness = harness.replace(old, new)
    (folder / "harness.ts").write_text(harness, encoding="utf-8")
    index = _read(INDEX)
    for old, new in INDEX_IMPORT_REWRITES:
        if old not in index:
            raise ValueError(f"{INDEX} 缺少重入检查预期的导入形式：{old}")
        index = index.replace(old, new)
    (folder / "index.ts").write_text(index, encoding="utf-8")
    (folder / "driver.ts").write_text(REENTRY_DRIVER, encoding="utf-8")


def _run_reentry(folder: Path) -> dict:
    _prepare_reentry(folder)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(folder / "home"),
        "TMPDIR": str(folder),
    }
    try:
        result = subprocess.run(["node", str(folder / "driver.ts")], capture_output=True, text=True,
                                timeout=30, env=env, cwd=str(folder))
    except subprocess.TimeoutExpired:
        raise ValueError("退出重入驱动超时") from None
    if result.returncode != 0:
        raise ValueError(f"退出重入驱动失败：{(result.stderr or result.stdout).strip()[:400]}")
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if not lines:
        raise ValueError(f"退出重入驱动没有输出结果：{result.stdout.strip()[:200]}")
    return json.loads(lines[-1])


def _check_documentation() -> int:
    docs = _read(DOCS)
    checked = 0
    for fragment in ("`check_quit_close.py`", "退出应用", "`waitForClose()`"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 缺少退出关闭的说明：{fragment}")
        checked += 1
    return checked


def check_quit_close() -> tuple[int, int, int]:
    return _check_structure(), _check_behaviors(), _check_documentation()


def main() -> int:
    try:
        structure, behaviors, documents = check_quit_close()
    except ValueError as error:
        print(f"退出关闭核对失败，{error}", file=sys.stderr)
        return 2
    print(f"退出关闭一致：{structure} 项结构、{behaviors} 项行为结果、{documents} 处文档口径")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
