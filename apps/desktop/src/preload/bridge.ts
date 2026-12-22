import type { HarnessConnectionStatus } from "@boss-harness/app-client";
import type { ApprovalFocusTarget, BadgeCountResult, JsonRpcNotification, NotificationTestResult,
  ModelSettingsInput, ModelSettingsSaveResult, ModelSettingsView,
  PlatformLoginAction, PlatformLoginContext, PlatformLoginStatus, SessionExportSaveRequest,
  SessionExportSaveResult, StartupDiagnosis, ThreadFocusTarget } from "@boss-harness/protocol";

/**
 * 运行状态：宿主连接状态加上桌面主进程补充的字段。
 * preload 的返回类型与渲染层声明共用这一份定义，避免两侧手工同步。
 */
export interface DesktopHarnessStatus extends HarnessConnectionStatus {
  repoRoot: string;
  /** 握手前失败后的本地自检结论；连接恢复或显式重连后不再返回。 */
  startupDiagnosis?: StartupDiagnosis;
}

export interface BossVersions {
  electron: string;
  chrome: string;
  node: string;
  platform: string;
}

/**
 * 渲染层可见的桥接面：preload 实现与 env.d.ts 声明共用此类型。
 * 新增成员只需修改这里，两侧会同时接受类型检查。
 */
export interface BossBridge {
  request<T>(method: string, params?: unknown): Promise<T>;
  status(): Promise<DesktopHarnessStatus>;
  reconnect(): Promise<DesktopHarnessStatus>;
  /** 随时运行本地配置自检；与启动失败自检共用主进程里的命令、解释器、工作目录与环境。 */
  runStartupCheck(): Promise<StartupDiagnosis>;
  /** 读取应用内模型配置的脱敏视图；凭据只报告是否已设置。 */
  modelSettings(): Promise<ModelSettingsView>;
  /** 保存模型配置；成功写盘后才在主进程生效，重启内核后内核才读取新环境。 */
  saveModelSettings(input: ModelSettingsInput): Promise<ModelSettingsSaveResult>;
  /** 显式重置模型配置为不含旧凭据的默认值；渲染层先二次确认，主进程拒绝覆盖已修复文件。 */
  resetModelSettings(): Promise<ModelSettingsSaveResult>;
  /** 设置页未保存状态上报：关窗与退出前据此确认，只传布尔值，不携带设置内容。 */
  reportUnsavedDraft(dirty: boolean): Promise<void>;
  exportSession(request: SessionExportSaveRequest): Promise<SessionExportSaveResult>;
  /** 在文件管理器中显示最近一次成功导出的文件；路径由主进程记录，渲染层不传也不接收路径。 */
  revealExported(): Promise<boolean>;
  platformLogin(action: PlatformLoginAction, context?: PlatformLoginContext): Promise<PlatformLoginStatus>;
  onPlatformLogin(listener: (status: PlatformLoginStatus) => void): () => void;
  onNotification(listener: (notification: JsonRpcNotification) => void): () => void;
  onApprovalFocus(listener: (target: ApprovalFocusTarget) => void): () => void;
  onThreadFocus(listener: (target: ThreadFocusTarget) => void): () => void;
  testNotification(): Promise<NotificationTestResult>;
  setBadgeCount(count: number): Promise<BadgeCountResult>;
  versions: BossVersions;
}
