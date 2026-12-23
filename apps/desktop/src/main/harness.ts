import { existsSync, readFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";
import { app, dialog, ipcMain, Notification, BrowserWindow, safeStorage, shell, type IpcMainEvent, type IpcMainInvokeEvent, type MessageBoxReturnValue } from "electron";
import { HarnessHostManager, HarnessRpcError, type HarnessConnectionStatus, type HarnessHostConnection } from "@boss-harness/app-client";
import type { ApprovalFocusTarget, BadgeCountResult, JsonRpcNotification, NotificationTestResult,
  ModelSettingsSaveResult, ModelSettingsView, SessionExportSaveResult, StartupDiagnosis, ThreadFocusTarget } from "@boss-harness/protocol";
import { isTrustedRendererUrl, sessionExportFileName, validateHarnessRequest, validateLoginContext,
  validateSessionExportRequest, validateThreadExportResponse } from "./security";
import { PlatformLogin } from "./platformLogin";
import { preservesRpcError } from "./rpcErrors";
import { chooseProviderOverride, choosePythonInterpreter } from "@boss-harness/shared";
import { isExecutableFile } from "./pythonFile";
import { sessionExportWriteError } from "./exportErrors";
import { writeSessionExport } from "./sessionExportWrite";
import { approvalNotificationContent, rememberApproval } from "./approvalNotification";
import { readTurnEvent, recordTurnStart, turnNotificationContent } from "./turnNotification";
import { quitConfirmationContent } from "./quitConfirmation";
import { normalizeBadgeCount } from "./notificationBadge";
import { NotificationRegistry } from "./notificationRegistry";
import { sendToTrustedMainFrame, sendToTrustedMainFrameWhenLoaded } from "./mainFramePush";
import { setTrustedIpcWindows, trustedSender } from "./trustedIpc";
import { ManualStartupCheck, StartupDiagnostics, closeStartupChecks, runStartupCheck, type StartupCheckTarget } from "./startupCheck";
import { MODEL_ENV_KEYS, modelEnv, validateSettingsInput } from "./modelSettings";
import { ModelSettingsStore } from "./modelSettingsStore";
import { sessionExportPlaintextConfirmationContent } from "./sessionExportConfirmation";

function findRepoRoot(start: string): string {
  let current = resolve(start);
  for (let depth = 0; depth < 6; depth += 1) {
    const manifest = resolve(current, "package.json");
    if (existsSync(manifest) && existsSync(resolve(current, "package-lock.json"))) {
      try {
        const pkg = JSON.parse(readFileSync(manifest, "utf8")) as {
          name?: unknown; workspaces?: unknown;
        };
        if (pkg.name === "boss-harness" && Array.isArray(pkg.workspaces)) return current;
      } catch {
        // 清单损坏时继续向上查找，而不是按可疑的目录名猜根目录。
      }
    }
    const parent = resolve(current, "..");
    if (parent === current) break;
    current = parent;
  }
  return resolve(start, "..", "..");
}

const manager = new HarnessHostManager();
const windows = new Set<BrowserWindow>();
setTrustedIpcWindows(windows);
// 渲染层上报的设置页未保存状态：关窗与退出前先确认，刚输入的凭据不能随窗口关闭丢失。
const unsavedDraftWindows = new WeakMap<BrowserWindow, boolean>();
let host: HarnessHostConnection | null = null;
let diagnostics: StartupDiagnostics | null = null;
// 手动自检与启动失败自检共用这份目标：解释器、工作目录与环境在应用启动时确定。
let startupCheckTarget: StartupCheckTarget | null = null;
let repoRoot = "";
let ipcRegistered = false;
// 应用内模型配置：凭据经 safeStorage 加密存盘，明文只存在主进程内存与子进程环境。
let modelStore: ModelSettingsStore | null = null;
// 当前生效的模型环境变量。重连会重新展开 clientEnv，模型键用 getter 读取这里，
// 保存设置后下一次重连即生效；未设置的键回退启动环境中的同名变量。
const modelEnvTarget: Record<string, string> = {};

function modelSettingsStore(): ModelSettingsStore {
  modelStore ??= new ModelSettingsStore(join(app.getPath("userData"), "model-settings.json"), {
    available: () => safeStorage.isEncryptionAvailable(),
    encrypt: (value) => safeStorage.encryptString(value).toString("base64"),
    decrypt: (value) => safeStorage.decryptString(Buffer.from(value, "base64")),
  });
  return modelStore;
}

/** 重新计算模型环境变量；保存设置或启动时调用，写入失败不会走到这里。 */
function refreshModelEnv(): void {
  for (const key of Object.keys(modelEnvTarget)) delete modelEnvTarget[key];
  Object.assign(modelEnvTarget, modelEnv(modelSettingsStore().plain(), chooseProviderOverride(process.env.BOSS_HARNESS_PROVIDER)));
}

/** 开发运行时使用独立状态根，避免 npm run dev 的会话混入正式数据；显式状态目录优先。 */
function devStateDirEnv(): Record<string, string> {
  if (app.isPackaged) return {};
  if ((process.env.BOSS_HARNESS_DIR || "").trim() || (process.env.BOSS_CLI_HARNESS_DIR || "").trim()) return {};
  const explicit = (process.env.BOSS_HARNESS_DEV_DIR || "").trim();
  return { BOSS_HARNESS_DIR: explicit || join(app.getPath("userData"), "harness-dev") };
}

/** 自检与正式内核使用同一份环境；两处都固定 UTF-8 标准流，模型配置变化后同步刷新。 */
function startupEnv(): NodeJS.ProcessEnv {
  return {
    ...process.env,
    ...devStateDirEnv(),
    PYTHONPATH: resolve(repoRoot, "harness", "src"), PYTHONUNBUFFERED: "1",
    ...modelEnvTarget, PYTHONIOENCODING: "utf-8",
  };
}

function refreshStartupCheckEnv(): void {
  if (startupCheckTarget !== null) startupCheckTarget = { ...startupCheckTarget, env: startupEnv() };
}
const platformLogin = new PlatformLogin((method, params) => {
  if (!host) return Promise.reject(new Error("harness host is not attached"));
  return host.request(method, params);
}, status => {
  for (const window of windows) {
    sendChannel(window, "platform-login:status", status);
  }
});

/** 所有主窗口推送在发送前重新核对当前 main frame，避免导航或重定向后仍送达旧订阅者。 */
function sendChannel(window: BrowserWindow, channel: string, payload: unknown): void {
  sendToTrustedMainFrame(
    window,
    channel,
    payload,
    resolve(__dirname, "../renderer/index.html"),
    process.env.ELECTRON_RENDERER_URL,
  );
}

function send(window: BrowserWindow, notification: JsonRpcNotification): void {
  sendChannel(window, "harness:notification", notification);
}

const notifiedApprovals = new Set<string>();
const notifications = new NotificationRegistry();

/** 全部窗口已关闭时（macOS 关闭主窗口），点击通知需要重新创建主窗口；由主进程入口注入。 */
let windowFactory: (() => BrowserWindow | null) | null = null;
export function setHarnessWindowFactory(factory: () => BrowserWindow | null): void {
  windowFactory = factory;
}

/** 点击系统通知后回到工作台：恢复最小化窗口并聚焦；没有窗口时创建新窗口，返回目标窗口。 */
function revealWindow(): BrowserWindow | null {
  if (isQuitting()) return null;
  const existing = [...windows].find((window) => !window.isDestroyed());
  if (!existing) return windowFactory?.() ?? null;
  if (existing.isMinimized()) existing.restore();
  existing.show();
  existing.focus();
  return existing;
}

/** 新窗口加载完成前发送会丢失；等主 frame 加载后再发，preload 会缓存到渲染层挂载时回放。 */
function sendWhenLoaded(target: BrowserWindow, channel: string, payload: unknown): void {
  sendToTrustedMainFrameWhenLoaded(
    target,
    channel,
    payload,
    resolve(__dirname, "../renderer/index.html"),
    process.env.ELECTRON_RENDERER_URL,
  );
}

function sendApprovalFocus(target: BrowserWindow, focus: ApprovalFocusTarget): void {
  sendWhenLoaded(target, "harness:focus-approval", focus);
}

function sendThreadFocus(target: BrowserWindow, focus: ThreadFocusTarget): void {
  sendWhenLoaded(target, "harness:focus-thread", focus);
}

const turnStartedAt = new Map<string, number>();

/**
 * 连接断开或重连时清空运行中回合与已提醒审批：上一代内核进程的回合无法继续，
 * 也不应让退出确认基于残留状态反复拦截；断连时通知卡片路由已被撤销（`harness/disconnected`
 * 批量关闭 `approval:` 卡片），去重集合若继续保留，重发同一 `approvalId` 时系统通知
 * 被抑制，审批可能长期无人处理。清空后重连周期内首次出现的审批重新提醒一次，
 * 同一连接周期内的去重语义不变。
 */
function forgetTurnsOnDisconnect(notification: JsonRpcNotification): void {
  if (notification.method !== "harness/connectionStatus") return;
  const params = notification.params as { state?: unknown } | undefined;
  if (params?.state !== "ready") {
    turnStartedAt.clear();
    notifiedApprovals.clear();
  }
}

/**
 * 窗口不在前台时，用系统通知提示运行较久（≥ 20 秒）的回合已结束。
 * 开始时间来自 `turn/started`；缺少配对开始时间时不猜测时长，也不提醒。
 */
function notifyTurn(notification: JsonRpcNotification): void {
  const event = readTurnEvent(notification);
  if (!event) return;
  if (event.kind === "started") {
    recordTurnStart(turnStartedAt, event.turnId, Date.now());
    return;
  }
  const startedAt = turnStartedAt.get(event.turnId);
  turnStartedAt.delete(event.turnId);
  if (startedAt === undefined || BrowserWindow.getFocusedWindow()) return;
  const content = turnNotificationContent(notification, startedAt);
  if (!content || !Notification.isSupported()) return;
  try {
    const native = new Notification({ title: content.title, body: content.body });
    // 点击后回到该回合所属会话；会话已删除或列表尚未加载时由渲染层保持当前视图。
    native.on("click", () => {
      const target = revealWindow();
      if (target) sendThreadFocus(target, { threadId: event.threadId });
    });
    notifications.show(native);
  } catch {}
}

/**
 * 窗口不在前台时用系统通知提示新的审批请求；同一 approvalId 只提醒一次。
 * 点击后聚焦工作台，定位字段齐全时再让渲染层打开会话并滚动到该审批卡。
 * 通知失败（系统不支持、权限或平台限制）只影响提醒，不影响窗口内通知转发。
 */
function notifyApproval(notification: JsonRpcNotification): void {
  if (BrowserWindow.getFocusedWindow()) return;
  const content = approvalNotificationContent(notification);
  if (!content || !rememberApproval(notifiedApprovals, content.approvalId)) return;
  if (!Notification.isSupported()) return;
  try {
    const native = new Notification({ title: content.title, body: content.body });
    native.on("click", () => {
      const target = revealWindow();
      if (!target || !content.threadId || !content.itemId) return;
      sendApprovalFocus(target, { threadId: content.threadId, itemId: content.itemId });
    });
    notifications.show(native, `approval:${content.approvalId}`);
  } catch {}
}

type DesktopConnectionStatus = HarnessConnectionStatus & { startupDiagnosis?: StartupDiagnosis };

/** 审批已经裁决时关闭对应系统通知：通知中心不再留下无法定位的待批准卡片。 */
function dismissApprovalNotification(notification: JsonRpcNotification): void {
  if (notification.method !== "approval/decided") return;
  const params = notification.params;
  if (!params || typeof params !== "object") return;
  const approval = (params as Record<string, unknown>).approval;
  if (!approval || typeof approval !== "object") return;
  const approvalId = (approval as Record<string, unknown>).approvalId;
  if (typeof approvalId !== "string" || !approvalId) return;
  notifications.dismiss(`approval:${approvalId}`);
}

/** 连接状态附带当前失败周期的本地自检结论；结论只在握手前失败后产生。 */
function connectionStatus(connection: HarnessHostConnection): DesktopConnectionStatus {
  const diagnosis = diagnostics?.result;
  return { ...connection.status(), ...(diagnosis ? { startupDiagnosis: diagnosis } : {}) };
}

/**
 * 握手前失败时安排一次本地自检，连接恢复后丢弃结论；转发给窗口的连接状态附带现有结论。
 * 自动重试期间的重复失败共用同一份结论，不重复启动自检进程。
 */
function withStartupDiagnosis(notification: JsonRpcNotification): JsonRpcNotification {
  if (notification.method !== "harness/connectionStatus") return notification;
  const status = notification.params as Partial<HarnessConnectionStatus> | undefined;
  if (status?.state === "ready") diagnostics?.reset();
  else if (status?.state === "disconnected" && status.startupFailed === true) diagnostics?.request();
  const diagnosis = diagnostics?.result;
  return diagnosis ? { ...notification, params: { ...status, startupDiagnosis: diagnosis } } : notification;
}

function createHost(): HarnessHostConnection {
  repoRoot = findRepoRoot(app.getAppPath());
  const venvPython = resolve(repoRoot, ".venv", "bin", "python");
  const python = choosePythonInterpreter(process.env.BOSS_HARNESS_PYTHON, venvPython, isExecutableFile(venvPython));
  refreshModelEnv();
  // 重连会重新 spawn 并展开这份 env；模型键用 getter 读取当前配置，保存设置后下一次
  // 重连即生效，不需要重建宿主。未设置的键回退启动环境中的同名变量；与启动自检一样
  // 固定 PYTHONIOENCODING，父进程的 cp936 不会覆盖内核的标准流编码。
  const env: NodeJS.ProcessEnv = {
    ...devStateDirEnv(), PYTHONPATH: resolve(repoRoot, "harness", "src"),
    PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8",
  };
  for (const key of MODEL_ENV_KEYS) {
    Object.defineProperty(env, key, { enumerable: true, configurable: true, get: () => modelEnvTarget[key] ?? process.env[key] });
  }
  const connection = manager.add({
    hostId: "local",
    clientInfo: { name: "boss-harness-desktop", version: app.getVersion() },
    supportsReconnect: true,
    // Explicit user recovery is also exposed; this small retry budget covers process crashes.
    autoReconnect: { maxAttempts: 3, initialDelayMs: 500, maxDelayMs: 5_000 },
    client: { command: python, args: ["-m", "boss_harness", "--listen", "stdio://"], cwd: repoRoot, env },
  });
  // 自检与内核共用解释器、工作目录和环境，结论才对应同一份启动配置；两处都固定 UTF-8。
  const checkTarget: StartupCheckTarget = {
    command: python, args: ["-m", "boss_harness", "--check"], cwd: repoRoot,
    env: startupEnv(),
  };
  startupCheckTarget = checkTarget;
  diagnostics = new StartupDiagnostics(
    // 调用时再读模块变量：保存模型配置会替换 startupCheckTarget 的环境，
    // 闭包若一直用创建宿主时的 checkTarget，自动自检与手动自检的结论会矛盾。
    (signal) => runStartupCheck(startupCheckTarget ?? checkTarget, signal),
    // 自检晚于断开通知结束：补发一次连接状态，窗口不需要轮询。
    () => {
      const status: JsonRpcNotification = {
        jsonrpc: "2.0", method: "harness/connectionStatus", params: connectionStatus(connection),
      };
      for (const window of windows) send(window, status);
    },
  );
  // 连接状态只从宿主的状态通道接收：内核（Python 侧从不发送这个通知）或注入的
  // 同名帧不能让主进程清空运行中回合、触发启动自检或让界面显示已断开。
  connection.onStatus((notification) => {
    forgetTurnsOnDisconnect(notification);
    const outgoing = withStartupDiagnosis(notification);
    for (const window of windows) send(window, outgoing);
  });
  connection.onNotification((notification) => {
    // 状态帧只走宿主通道；内核通知流里的同名帧丢弃，不转发也不影响回合跟踪。
    if (notification.method === "harness/connectionStatus") return;
    for (const window of windows) send(window, notification);
    // 内核断开时宿主撤销全部审批路由，通知中心里的待批准卡片同样失效。
    if (notification.method === "harness/disconnected") notifications.dismissPrefix("approval:");
    notifyApproval(notification);
    notifyTurn(notification);
    dismissApprovalNotification(notification);
  });
  return connection;
}

let quitConfirmed = false;
let quitPromptOpen = false;
let quitPendingAfterClose = false;
let quitClosing = false;
let quitReady = false;
let quitting = false;

export function isQuitting(): boolean {
  return quitting;
}

function unsavedDraftCount(): number {
  let count = 0;
  for (const window of windows) if (unsavedDraftWindows.get(window) === true) count += 1;
  return count;
}

/**
 * 存在运行中回合或未保存的设置修改时拦截退出并显示原生确认框。
 * 返回 true 表示可以继续退出；选择「继续」会取消本次退出并恢复主窗口。
 * 关窗确认打开期间的退出请求先记录，关闭后继续退出，不能被静默吞掉。
 */
function confirmQuit(event: { preventDefault(): void }): boolean {
  if (quitConfirmed) return true;
  const content = quitConfirmationContent(turnStartedAt.size, unsavedDraftCount());
  if (!content) return true;
  event.preventDefault();
  if (quitPromptOpen) {
    // 这里的确认框可能是关窗确认；由关窗结算决定继续退出还是随「继续编辑」丢弃。
    quitPendingAfterClose = true;
    return false;
  }
  quitPromptOpen = true;
  const parent = [...windows].find((window) => !window.isDestroyed());
  let prompt: Promise<MessageBoxReturnValue>;
  try {
    prompt = parent ? dialog.showMessageBox(parent, content) : dialog.showMessageBox(content);
  } catch {
    prompt = Promise.reject(new Error("quit confirmation could not open"));
  }
  void prompt.then(({ response }) => {
    quitPromptOpen = false;
    quitPendingAfterClose = false;
    if (response !== 1) { revealWindow(); return; }
    quitConfirmed = true;
    app.quit();
  }, () => {
    // 确认框无法显示或完成时按用户明确的退出意图继续退出，避免应用无法关闭。
    quitPromptOpen = false;
    quitPendingAfterClose = false;
    quitConfirmed = true;
    app.quit();
  });
  return false;
}

function registerIPC(): void {
  if (ipcRegistered) return;
  ipcRegistered = true;
  ipcMain.handle("platform-login:action", async (event, action: unknown, payload: unknown) => {
    trustedSender(event);
    if (action === "status") return platformLogin.read();
    const context = validateLoginContext(payload);
    const parent = BrowserWindow.fromWebContents(event.sender);
    if (!parent || parent.isDestroyed()) throw new Error("login parent was closed");
    if (action === "open") {
      if (!host) throw new Error("harness host is not attached");
      // 只确认会话存在：读取全部条目与回合会让长会话撞上内核 1 MiB 响应预算，
      // 而登录本身不需要会话内容。
      await host.request("thread/read", { threadId: context.threadId, excludeTurns: true });
      if (parent.isDestroyed()) throw new Error("login parent was closed");
      return platformLogin.open(parent, context.threadId);
    }
    if (["layout", "back", "forward", "reload", "cancel"].includes(action as string)) {
      return platformLogin.control(parent, action as "layout" | "back" | "forward" | "reload" | "cancel", context);
    }
    throw new Error("invalid platform login action");
  });
  ipcMain.handle("harness:request", async (event, payload: unknown) => {
    trustedSender(event);
    const request = validateHarnessRequest(payload);
    if (!host) throw new Error("harness host is not attached");
    try { return await host.request(request.method, request.params); }
    catch (error) {
      if (preservesRpcError(request.method) && error instanceof HarnessRpcError && error.code !== -32603) {
        return { __harnessRpcError: { code: error.code, message: error.message, data: error.data } };
      }
      throw error;
    }
  });
  // Session export: the kernel renders redacted text, the main process asks where to save and writes it.
  // The renderer only receives the chosen file's base name and counts, never the exported content or path.
  let exportInFlight = false;
  // 最近一次成功写入的完整路径只留给主进程；渲染层只能请求「揭示」，不能传入路径。
  let lastExportPath: string | null = null;
  ipcMain.handle("session-export:save", async (event, payload: unknown): Promise<SessionExportSaveResult | { __harnessRpcError: unknown }> => {
    trustedSender(event);
    const request = validateSessionExportRequest(payload);
    if (!host) throw new Error("harness host is not attached");
    if (exportInFlight) throw new Error("another session export is in progress");
    exportInFlight = true;
    try {
      const parent = BrowserWindow.fromWebContents(event.sender);
      if (!parent || parent.isDestroyed()) throw new Error("export parent was closed");
      // 包含工具结果明文必须由主进程独立确认：renderer 自报的 acknowledgePlaintext 只是界面状态，
      // 不能替代这里的原生风险确认。默认按钮与 Esc 都取消；取消时不请求内核导出，也不进入保存流程。
      if (request.includeToolResults) {
        const prompt = await dialog.showMessageBox(parent, sessionExportPlaintextConfirmationContent());
        if (prompt.response !== 1) return { saved: false, canceled: true };
        if (!host) throw new Error("harness host is not attached");
        if (parent.isDestroyed()) throw new Error("export parent was closed");
      }
      let response: unknown;
      try {
        response = await host.request("thread/export", { threadId: request.threadId, view: request.view,
          format: request.format, includeToolResults: request.includeToolResults });
      } catch (error) {
        if (error instanceof HarnessRpcError && error.code !== -32603) {
          return { __harnessRpcError: { code: error.code, message: error.message, data: error.data } };
        }
        throw error;
      }
      const exported = validateThreadExportResponse(response, request);
      const filter = request.format === "markdown" ? { name: "Markdown", extensions: ["md"] }
        : request.format === "html" ? { name: "HTML", extensions: ["html"] } : { name: "JSON", extensions: ["json"] };
      const choice = await dialog.showSaveDialog(parent, {
        title: "导出会话", defaultPath: join(app.getPath("downloads"), sessionExportFileName(request)),
        filters: [filter],
        properties: ["createDirectory", "showOverwriteConfirmation"],
      });
      if (choice.canceled || !choice.filePath) return { saved: false, canceled: true };
      // Never follow a symlink picked (or pre-planted) at the save path, and do not report OS paths back.
      const written = await writeSessionExport(choice.filePath, exported.content).catch((error: unknown) => {
        // 提示只带 errno，不带系统路径；日志同样避免写入选中路径。
        const message = sessionExportWriteError(error);
        console.error("session export write failed", message);
        throw new Error(message);
      });
      if (written.permissionError) {
        // 内容已经写入；权限收紧失败只记录 errno，不影响保存结果。
        console.error("session export permission update failed", sessionExportWriteError(written.permissionError));
      }
      lastExportPath = choice.filePath;
      return { saved: true, fileName: basename(choice.filePath), bytes: Buffer.byteLength(exported.content, "utf8"),
        truncated: exported.truncated, turnCount: exported.turnCount, exportedTurnCount: exported.exportedTurnCount,
        toolResults: exported.toolResults, redactions: { ...exported.redactions },
        ...(written.permissionsUnchanged ? { permissionsUnchanged: true } : {}) };
    } finally {
      exportInFlight = false;
    }
  });
  // 揭示最近一次导出：不接收参数，只操作主进程自己记录的保存结果。
  ipcMain.handle("session-export:reveal", (event): boolean => {
    trustedSender(event);
    if (!lastExportPath) return false;
    // 导出文件可能已被移动或删除；先核对仍存在于保存路径，再交给文件管理器，
    // 否则 showItemInFolder 无目标可选中，渲染层却会显示「已显示」。
    if (!existsSync(lastExportPath)) return false;
    shell.showItemInFolder(lastExportPath);
    return true;
  });
  ipcMain.handle("harness:status", (event) => {
    trustedSender(event);
    return { ...connectionStatus(manager.get()), repoRoot };
  });
  ipcMain.handle("harness:reconnect", async (event) => {
    trustedSender(event);
    const connection = manager.get();
    // 显式重连开启新的失败周期：旧结论对应的可能已经不是当前配置。
    diagnostics?.reset();
    // 启动失败不作为 IPC 异常抛出：原因由返回的连接状态与自检结论表达。
    try { await connection.reconnect(); } catch { /* 见返回的连接状态。 */ }
    await diagnostics?.settled();
    return { ...connectionStatus(connection), repoRoot };
  });
  const manualStartupCheck = new ManualStartupCheck();
  ipcMain.handle("harness:startup-check", (event): Promise<StartupDiagnosis> => {
    trustedSender(event);
    const target = startupCheckTarget;
    // 应用正在退出或尚未创建连接：沿用启动失败自检的固定原因，不抛出异常。
    if (!target) return Promise.resolve({ kind: "unavailable", reason: "spawn" });
    // 连点共用同一份在途结论；启动失败自检未结束时先等它退出，同一时刻只保留一个自检进程。
    return manualStartupCheck.request(async (signal) => {
      await diagnostics?.settled();
      return runStartupCheck(target, signal);
    });
  });
  // 模型配置：读取只返回脱敏视图；保存先校验，写盘成功后才刷新环境变量，
  // 下一次显式重连生效。凭据不经过回执，也不写入日志。
  ipcMain.handle("model-settings:read", (event): ModelSettingsView => {
    trustedSender(event);
    return modelSettingsStore().view();
  });
  ipcMain.handle("model-settings:save", (event, payload: unknown): ModelSettingsSaveResult => {
    trustedSender(event);
    const validated = validateSettingsInput(payload);
    if (!validated.ok) return { ok: false, code: "invalid-input", message: validated.message };
    const result = modelSettingsStore().save(validated.value);
    if (result.ok) {
      refreshModelEnv();
      refreshStartupCheckEnv();
      // 回执带保存时内核连接的 generation：此后内核重建（手动重启、重新连接或
      // 自动恢复）会用保存的配置启动，渲染层据此清除待重启提示。
      const generation = host?.status().generation;
      return typeof generation === "number" ? { ...result, generation } : result;
    }
    return result;
  });
  // 显式重置模型配置：只写不含旧凭据的默认 v1（0600 原子写）；成功同样刷新
  // 模型环境与自检环境，下次显式重连生效。渲染层先在界面里二次确认再调用。
  ipcMain.handle("model-settings:reset", (event): ModelSettingsSaveResult => {
    trustedSender(event);
    const result = modelSettingsStore().reset();
    if (result.ok) {
      refreshModelEnv();
      refreshStartupCheckEnv();
    }
    return result;
  });
  // 设置页有未保存修改：关窗与退出前先确认，避免刚输入的凭据随窗口关闭丢失。
  ipcMain.handle("app:unsaved-draft", (event, value: unknown): void => {
    trustedSender(event);
    const window = BrowserWindow.fromWebContents(event.sender);
    if (!window) return;
    unsavedDraftWindows.set(window, value === true);
  });
  ipcMain.handle("notification:badge", (event, value: unknown): BadgeCountResult => {
    trustedSender(event);
    const count = normalizeBadgeCount(value);
    // 非法数量忽略，保持现有徽标；平台不支持时返回 false，不影响侧栏与通知面板。
    if (count === null) return { applied: false };
    try { return { applied: app.setBadgeCount(count) }; } catch { return { applied: false }; }
  });
  ipcMain.handle("notification:test", (event): NotificationTestResult => {
    trustedSender(event);
    if (!Notification.isSupported()) return { sent: false, supported: false };
    try {
      const native = new Notification({ title: "Boss Harness", body: "系统通知可用：审批请求与较久回合结束会通过这里提醒。" });
      notifications.show(native);
      return { sent: true, supported: true };
    } catch {
      return { sent: false, supported: true };
    }
  });
  app.on("before-quit", (event) => {
    // 关闭完成后的最后一次退出：直接放行。
    if (quitReady) return;
    if (quitting) { event.preventDefault(); return; }
    if (!confirmQuit(event)) return;
    // 主进程退出后子进程不会再收到信号，关闭升级的计时器也随事件循环消失：先拦住
    // 这次退出，等宿主把内核关完（卡住时按 2.5 秒 + 1 秒升级到 SIGKILL）再退出。
    event.preventDefault();
    if (quitClosing) return;
    quitClosing = true;
    quitting = true;
    platformLogin.cancel(); diagnostics?.reset(); diagnostics = null; startupCheckTarget = null;
    // 超时计时器随主进程结束：退出前结束在途的手动自检，不留下无人回收的进程。
    manualStartupCheck.cancel();
    const checksClosed = closeStartupChecks();
    const closing = manager.close();
    host = null; windows.clear();
    void closing.catch(() => { /* 关闭失败也要退出；进程已不可回收时由操作系统回收。 */ })
      .then(() => checksClosed)
      .finally(() => { quitReady = true; app.quit(); });
  });
}

/** Windows subscribe to the host registry; closing one window cannot stop the backend. */
export function attachHarness(window: BrowserWindow): void {
  if (isQuitting()) return;
  if (windows.has(window)) return;
  windows.add(window);
  window.once("closed", () => { windows.delete(window); if (!windows.size) platformLogin.cancel(); });
  host ??= createHost();
  registerIPC();
  // 窗口关闭同样要确认未保存的设置修改；应用退出流程与已确认的关闭不重复询问。
  let closeApproved = false;
  window.on("close", (event) => {
    if (quitReady || quitConfirmed || closeApproved) return;
    // 非 macOS 关闭最后一个主窗口即退出；先合并确认，取消时保留原窗口与设置草稿。
    if (process.platform !== "darwin" && windows.size === 1) {
      if (!confirmQuit(event)) return;
      app.quit();
      return;
    }
    if (unsavedDraftWindows.get(window) !== true) return;
    const content = quitConfirmationContent(0, 1);
    if (!content) return;
    content.title = "关闭 BOSS Harness 窗口";
    content.detail = "关闭窗口会丢弃未保存的模型配置或自动压缩默认值，包括刚输入的凭据；输入区草稿已保存到本机，不受影响。应用仍会驻留，正在运行的回合继续执行。";
    content.buttons = ["继续编辑", "放弃并关闭"];
    event.preventDefault();
    if (quitPromptOpen) return;
    quitPromptOpen = true;
    let prompt: Promise<MessageBoxReturnValue>;
    try {
      prompt = dialog.showMessageBox(window, content);
    } catch {
      prompt = Promise.reject(new Error("close confirmation could not open"));
    }
    void prompt.then(({ response }) => {
      quitPromptOpen = false;
      // 关窗确认期间的退出请求只在放弃关闭后继续；选择「继续编辑」按用户决定丢弃。
      const quitAfterClose = quitPendingAfterClose;
      quitPendingAfterClose = false;
      if (response !== 1) { window.show(); window.focus(); return; }
      closeApproved = true;
      unsavedDraftWindows.set(window, false);
      window.close();
      // 关窗确认已经承载了用户放弃意图，紧随其后的退出不再重复弹窗；
      // 保留 before-quit 的宿主清理路径。
      if (quitAfterClose) {
        quitConfirmed = true;
        setImmediate(() => app.quit());
      }
    }, () => {
      // 确认框无法显示时按用户明确的关闭意图继续，避免窗口无法关闭。
      quitPromptOpen = false;
      const quitAfterClose = quitPendingAfterClose;
      quitPendingAfterClose = false;
      closeApproved = true;
      unsavedDraftWindows.set(window, false);
      window.close();
      if (quitAfterClose) {
        quitConfirmed = true;
        setImmediate(() => app.quit());
      }
    });
  });
  window.webContents.on("did-finish-load", () => {
    // 重新加载后的脏状态由渲染层重新上报，旧窗口的残留不能触发确认。
    unsavedDraftWindows.delete(window);
    if (host) send(window, { jsonrpc: "2.0", method: "harness/connectionStatus", params: connectionStatus(host) });
  });
  void host.ensureReady().catch(() => { /* Host status conveys initialization and reconnect failures. */ });
}
