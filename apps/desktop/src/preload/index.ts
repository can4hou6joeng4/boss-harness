import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";
import type { ApprovalFocusTarget, BadgeCountResult, JsonRpcNotification, NotificationTestResult,
  ModelSettingsInput, ModelSettingsSaveResult, ModelSettingsView,
  PlatformLoginStatus, PlatformLoginAction, PlatformLoginContext, SessionExportSaveRequest,
  SessionExportSaveResult, StartupDiagnosis, ThreadFocusTarget } from "@boss-harness/protocol";
import { createFocusRelay } from "@boss-harness/shared";
import type { BossBridge, DesktopHarnessStatus } from "./bridge";
/**
 * 窗口重建时主进程在页面加载完成后才发送定位载荷；渲染层尚未挂载时先缓存，监听注册后回放。
 * 载荷只在真正交付成功后清除：订阅者在同一个 tick 内卸载（StrictMode 开发期双调用）时不丢失。
 */
const approvalFocus = createFocusRelay<ApprovalFocusTarget>();
ipcRenderer.on("harness:focus-approval", (_event: IpcRendererEvent, target: ApprovalFocusTarget) => {
  approvalFocus.receive(target);
});

/** 回合结束通知的会话定位同样可能在渲染层挂载前到达，缓存规则与审批定位一致。 */
const threadFocus = createFocusRelay<ThreadFocusTarget>();
ipcRenderer.on("harness:focus-thread", (_event: IpcRendererEvent, target: ThreadFocusTarget) => {
  threadFocus.receive(target);
});

/**
 * 渲染层只可请求允许清单里的内核方法，订阅通知、查询连接和显式重连。
 * 不暴露 ipcRenderer 本体，也不暴露 Node 能力。
 */
const api: BossBridge = {
  request<T>(method: string, params?: unknown): Promise<T> {
    return ipcRenderer.invoke("harness:request", { method, params }) as Promise<T>;
  },
  status(): Promise<DesktopHarnessStatus> {
    return ipcRenderer.invoke("harness:status") as Promise<DesktopHarnessStatus>;
  },
  reconnect(): Promise<DesktopHarnessStatus> {
    return ipcRenderer.invoke("harness:reconnect") as Promise<DesktopHarnessStatus>;
  },
  /** 手动运行本地配置自检：解释器与环境由主进程按启动配置选定，渲染层不传任何参数。 */
  runStartupCheck(): Promise<StartupDiagnosis> {
    return ipcRenderer.invoke("harness:startup-check") as Promise<StartupDiagnosis>;
  },
  /** 读取模型配置的脱敏视图；明文凭据不经过 IPC 回执。 */
  modelSettings(): Promise<ModelSettingsView> {
    return ipcRenderer.invoke("model-settings:read") as Promise<ModelSettingsView>;
  },
  /** 保存模型配置：主进程校验并写盘，成功后才更新运行配置。 */
  saveModelSettings(input: ModelSettingsInput): Promise<ModelSettingsSaveResult> {
    return ipcRenderer.invoke("model-settings:save", input) as Promise<ModelSettingsSaveResult>;
  },
  /** 显式重置模型配置为默认 v1；不含旧凭据，主进程拒绝覆盖已修复文件。 */
  resetModelSettings(): Promise<ModelSettingsSaveResult> {
    return ipcRenderer.invoke("model-settings:reset") as Promise<ModelSettingsSaveResult>;
  },
  /** 设置页未保存状态上报：只传布尔值，关窗与退出前据此确认。 */
  reportUnsavedDraft(dirty: boolean): Promise<void> {
    return ipcRenderer.invoke("app:unsaved-draft", dirty) as Promise<void>;
  },
  /** 导出会话：主进程向内核取脱敏文本并经保存对话框写盘；返回文件名与统计，不返回正文或路径。 */
  exportSession(request: SessionExportSaveRequest): Promise<SessionExportSaveResult> {
    return ipcRenderer.invoke("session-export:save", request) as Promise<SessionExportSaveResult>;
  },
  /** 揭示最近一次导出的文件：只传布尔结果，路径留在主进程。 */
  revealExported(): Promise<boolean> {
    return ipcRenderer.invoke("session-export:reveal") as Promise<boolean>;
  },
  platformLogin(action: PlatformLoginAction, context?: PlatformLoginContext): Promise<PlatformLoginStatus> {
    return ipcRenderer.invoke("platform-login:action", action, context) as Promise<PlatformLoginStatus>;
  },
  onPlatformLogin(listener: (status: PlatformLoginStatus) => void): () => void {
    const handler = (_event: IpcRendererEvent, status: PlatformLoginStatus): void => listener(status);
    ipcRenderer.on("platform-login:status", handler);
    return () => ipcRenderer.removeListener("platform-login:status", handler);
  },
  onNotification(listener: (notification: JsonRpcNotification) => void): () => void {
    const handler = (_event: IpcRendererEvent, notification: JsonRpcNotification): void =>
      listener(notification);
    ipcRenderer.on("harness:notification", handler);
    return () => ipcRenderer.removeListener("harness:notification", handler);
  },
  /** 把待审批数量同步到应用图标徽标；平台不支持时主进程返回 applied=false。 */
  setBadgeCount(count: number): Promise<BadgeCountResult> {
    return ipcRenderer.invoke("notification:badge", count) as Promise<BadgeCountResult>;
  },
  /** 请主进程发送一条测试系统通知，用于确认当前系统的通知权限。 */
  testNotification(): Promise<NotificationTestResult> {
    return ipcRenderer.invoke("notification:test") as Promise<NotificationTestResult>;
  },
  /** 点击审批系统通知后要定位的会话与条目；载荷由渲染层再次校验后才使用。 */
  onApprovalFocus(listener: (target: ApprovalFocusTarget) => void): () => void {
    return approvalFocus.subscribe(listener);
  },
  /** 点击回合结束系统通知后要打开的会话；载荷由渲染层再次校验后才使用。 */
  onThreadFocus(listener: (target: ThreadFocusTarget) => void): () => void {
    return threadFocus.subscribe(listener);
  },
  /** 关于页展示的运行版本；来自 preload 进程，渲染层只读。 */
  versions: {
    electron: process.versions.electron ?? "",
    chrome: process.versions.chrome ?? "",
    node: process.versions.node ?? "",
    platform: process.platform,
  },
};

contextBridge.exposeInMainWorld("boss", api);
