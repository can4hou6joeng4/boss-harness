import { join } from "node:path";
import { BrowserWindow, dialog, nativeTheme, session, shell } from "electron";
import { isAllowedExternalUrl, isTrustedRendererUrl } from "./security";
import { allowsMainWindowPermission } from "./permissionPolicy";
import { RENDERER_MANUAL_RELOAD_HASH, rendererCrashPage, rendererFailurePage } from "./rendererFailure";
import { shouldReportLoadFailure } from "./rendererLoadFailure";
import { decideRendererRecovery, rendererGoneSummary } from "./rendererRecovery";
import type { WindowRestore } from "./windowState";
import { windowChrome } from "./windowChrome";

/**
 * 主窗口配置：最小尺寸 240/160。窗口装饰由 {@link windowChrome} 按平台选择——
 * macOS 照搬 Codex 实测值（hiddenInset、红绿灯 {x:10}、vibrancy=menu、透明背景），
 * 其他平台用系统标题栏，否则窗口没有可用的最小化 / 关闭按钮。
 */
export function createMainWindow(restored?: WindowRestore): BrowserWindow {
  const position = restored ? {
    width: restored.bounds.width, height: restored.bounds.height,
    ...(restored.bounds.x !== undefined ? { x: restored.bounds.x } : {}),
    ...(restored.bounds.y !== undefined ? { y: restored.bounds.y } : {}),
  } : { width: 1440, height: 900 };
  const window = new BrowserWindow({
    title: "BOSS Harness",
    icon: join(__dirname, "../../resources/icon.png"),
    ...position,
    minWidth: 240,
    minHeight: 160,
    show: false,
    ...windowChrome(process.platform, nativeTheme.shouldUseDarkColors),
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInSubFrames: false,
      webviewTag: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
    },
  });

  // 最大化要在窗口显示时恢复：先按还原后的位置创建，再最大化，取消最大化后回到保存的位置。
  window.once("ready-to-show", () => {
    if (restored?.maximized && !window.isDestroyed()) window.maximize();
    window.show();
  });

  // 系统没有可用处理程序或地址无法打开时不能静默：把完整地址交给用户手动复制。
  const openExternal = (url: string): void => {
    if (!isAllowedExternalUrl(url)) return;
    void shell.openExternal(url).catch((error: unknown) => {
      const detail = error instanceof Error ? error.message : String(error);
      const options = { type: "warning" as const, message: "无法打开链接", detail: `${url}\n\n${detail}`, buttons: ["好"] };
      void (window.isDestroyed() ? dialog.showMessageBox(options) : dialog.showMessageBox(window, options));
    });
  };

  window.webContents.setWindowOpenHandler(({ url }) => {
    openExternal(url);
    return { action: "deny" };
  });

  const devUrl = process.env.ELECTRON_RENDERER_URL;
  const entryFile = join(__dirname, "../renderer/index.html");
  // Electron 默认批准所有权限请求；主窗口只需要写入剪贴板。后续新增浏览器能力时，
  // 必须同时扩展白名单，而不是移除这两个处理器。
  session.defaultSession.setPermissionRequestHandler((_contents, permission, callback, details) => {
    callback(allowsMainWindowPermission(permission, details.requestingUrl, entryFile, devUrl));
  });
  session.defaultSession.setPermissionCheckHandler((_contents, permission, _origin, details) => {
    return allowsMainWindowPermission(permission, details.requestingUrl, entryFile, devUrl);
  });
  window.webContents.on("will-navigate", (event, url) => {
    if (!isTrustedRendererUrl(url, entryFile, devUrl)) event.preventDefault();
  });
  window.webContents.on("will-frame-navigate", (event) => {
    if (!event.isMainFrame || !isTrustedRendererUrl(event.url, entryFile, devUrl)) event.preventDefault();
  });
  window.webContents.on("will-redirect", (event, url, _isInPlace, isMainFrame) => {
    if (isMainFrame && !isTrustedRendererUrl(url, entryFile, devUrl)) event.preventDefault();
  });
  window.webContents.on("will-attach-webview", (event) => event.preventDefault());
  // 加载失败时 ready-to-show 不会触发，窗口会一直隐藏；这里显式显示窗口并留下原因。
  let failureReported = false;
  let crashPageActive = false;
  const reportFailure = (cause: string): void => {
    if (failureReported || window.isDestroyed() || window.webContents.isDestroyed()) return;
    failureReported = true;
    crashPageActive = false;
    console.error("renderer load failed", cause);
    void window.loadURL(rendererFailurePage(cause)).catch(() => { /* 兜底页也失败时至少保留可见窗口。 */ });
    if (!window.isVisible()) window.show();
  };
  window.webContents.on("did-fail-load", (_event, errorCode, description, validatedUrl, mainFrame) => {
    // -3 是 ABORTED：多来自被替换的上一次导航（如开发模式首次重载），不算界面加载失败。
    if (!mainFrame || errorCode === -3) return;
    reportFailure(`${description || `error ${errorCode}`}${validatedUrl ? `（${validatedUrl}）` : ""}`);
  });
  const reason = (error: unknown): string => error instanceof Error ? error.message : String(error);
  // 记录当前导航：被后续加载取代的旧 Promise 会以 ABORTED 失败，不能当成界面加载失败。
  let activeLoad: Promise<void> | null = null;
  const loadRenderer = (): Promise<void> => {
    crashPageActive = false;
    const load = devUrl ? window.loadURL(devUrl) : window.loadFile(entryFile);
    activeLoad = load;
    return load;
  };
  const showCrashPage = (cause: string): void => {
    if (window.isDestroyed() || window.webContents.isDestroyed()) return;
    activeLoad = null;
    crashPageActive = true;
    void window.loadURL(rendererCrashPage(cause)).catch(() => { /* 兜底页也失败时至少保留可见窗口。 */ });
    if (!window.isVisible()) window.show();
  };
  // 渲染进程崩溃后 webContents 仍可继续加载；有限次自动恢复，超出预算时留下无脚本的诊断页。
  let crashReloads: number[] = [];
  window.webContents.on("render-process-gone", (_event, details) => {
    const decision = decideRendererRecovery(details, crashReloads, Date.now());
    crashReloads = decision.reloads;
    if (decision.action === "ignore" || window.isDestroyed() || window.webContents.isDestroyed()) return;
    if (decision.action === "reload") {
      console.error("renderer process gone; reloading", details.reason, details.exitCode);
      const load = loadRenderer();
      void load.catch((error: unknown) => {
        if (!shouldReportLoadFailure(error, activeLoad === load)) return;
        showCrashPage(`界面进程异常退出：${rendererGoneSummary(details)}；自动重载失败：${reason(error)}`);
      });
      return;
    }
    const cause = decision.message ?? `界面进程异常退出：${rendererGoneSummary(details)}。`;
    console.error("renderer process gone; recovery exhausted", cause);
    showCrashPage(cause);
  });
  // 崩溃页的唯一同页锚点触发手动重载：只在崩溃诊断页生效，重置自动重载预算后可反复重试。
  window.webContents.on("did-navigate-in-page", (_event, url, isMainFrame) => {
    if (!isMainFrame || !crashPageActive || window.isDestroyed() || window.webContents.isDestroyed()) return;
    if (!url.startsWith("data:text/html;charset=utf-8,") || !url.endsWith(RENDERER_MANUAL_RELOAD_HASH)) return;
    crashReloads = [];
    const load = loadRenderer();
    void load.catch((error: unknown) => {
      if (!shouldReportLoadFailure(error, activeLoad === load)) return;
      showCrashPage(`界面进程异常退出：手动重新加载失败：${reason(error)}`);
    });
  });
  const initialLoad = loadRenderer();
  void initialLoad.catch((error: unknown) => {
    if (!shouldReportLoadFailure(error, activeLoad === initialLoad)) return;
    reportFailure(`${devUrl ?? entryFile}：${reason(error)}`);
  });

  return window;
}
