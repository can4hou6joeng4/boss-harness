import type { JSX } from "react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PROTOCOL_VERSION, type AutoCompactionSource } from "@boss-harness/protocol";
import { formatCount } from "@boss-harness/shared";
import { modalReturnTarget, modalTriggerSource, modalTriggerUsable, shouldRepairModalFocus } from "../data/modalFocus";
import { isTopModal, popModal, pushModal } from "../data/modalStack";
import appIcon from "../../../../resources/icon.png";
import {
  IconCheck,
  IconChevronRight,
  IconClose,
  IconFolder,
  IconHelp,
  IconMonitor,
  IconMoon,
  IconNotification,
  IconSettings,
  IconSun,
  IconTerminal,
} from "./Icons";
import { UI_STORAGE_PREFIX } from "../data/uiStorage";
import { primeApprovalChime } from "../data/approvalChime";
import { notificationTestStatus, readNotificationTestResult } from "../data/notificationTest";
import { aboutDiagnostics, aboutFields, aboutProtocolNote } from "../data/aboutInfo";
import { useClipboardCopy } from "../data/clipboardCopy";
import {
  PREFERENCE_FILE_MAX_BYTES,
  PREFERENCE_FONT_SIZES,
  buildPreferencesFile,
  parsePreferencesFile,
  type Density,
  type Motion,
  type PreferencesFileValues,
} from "../data/preferencesFile";
import { compactionDraft, compactionFields, compactionSourceLabel, keepTargetReachesLimit, sameCompactionDraft, type CompactionSettingDraft } from "../data/compactionSettings";
import { readSessionIndexHealth, sessionIndexHealthLabel, type SessionIndexHealth } from "../data/sessionIndexHealth";
import {
  MAX_REQUEST_SNAPSHOT_CANDIDATES, formatStorageBytes, readRequestSnapshotDelete, readRequestSnapshotScan,
  requestSnapshotDeleteParams, snapshotCandidateLabel, snapshotSkipReasonLabel, snapshotUsageLabel,
  snapshotUsageStateLabel, type RequestSnapshotDeleteView, type RequestSnapshotScanView,
} from "../data/requestSnapshotStorage";
import { harnessRpcErrorCode } from "../data/harnessRpcErrors";
import { currentCommandPlatform } from "../data/shortcuts";
import { shortcutKeyLabel } from "../data/shortcutLabels";
import type { ThemePreference } from "../data/themePreference";
import { harnessErrorText, harnessStatus, readConfig, readRequestSnapshots, deleteRequestSnapshots, setAutoCompactionSettings } from "../data/harnessBridge";
import { shouldFocusCompactionSave } from "../data/settingsCompactionSaveFocus";
import { shouldFocusNotificationTest } from "../data/settingsNotificationTestFocus";
import "../styles/settings.css";
import "../styles/settings-surface.css";
import "../styles/settings-about.css";
import "../styles/settings-appearance.css";
import "../styles/settings-general.css";
import "../styles/settings-notifications.css";
import "../styles/settings-context.css";
import "../styles/settings-data.css";
import "../styles/settings-keyboard.css";
import { ConnectionSettings } from "./ConnectionSettings";
import { SettingRow, SettingsSwitch } from "./SettingsPrimitives";

export interface SettingsDialogProps {
  isOpen: boolean;
  onClose: () => void;
  theme: ThemePreference;
  /** 主题偏好写入本机存储失败；为真时不再宣称外观设置已保存在当前设备。 */
  themeSaveFailed?: boolean;
  onThemeChange: (next: ThemePreference) => void;
  onOpenShortcuts: () => void;
  harnessUp: boolean;
  /** 任意会话中正在运行的回合数；模型配置重启内核前据此要求确认。 */
  runningThreadCount?: number;
  /** 应用内模型配置已保存但内核尚未重启：测试结果仍来自运行中的旧配置。 */
  modelPendingRestart?: boolean;
  onModelPendingRestartChange?: (next: boolean, generation?: number) => void;
  /** 设置页未保存状态：常驻外壳上报主进程，关窗与退出前据此确认。 */
  onUnsavedDraftChange?: (dirty: boolean) => void;
  /** 内核声明 autoCompactionConfig 后，才允许在设置页保存默认策略。 */
  autoCompactionConfig?: boolean;
  initialSection?: SettingsSection;
  onLogin?: () => void;
}

export type SettingsSection = "general" | "appearance" | "context" | "notifications" | "connections" | "data" | "keyboard" | "about";

interface UIPreferences {
  fontSize: number;
  density: Density;
  motion: Motion;
  approvalSound: boolean;
}

const STORAGE_PREFIX = UI_STORAGE_PREFIX;
const FOCUSABLE = "button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex='-1'])";

function KeyboardIcon(): JSX.Element {
  return (
    <svg width="17" height="17" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="1.75" y="4" width="14.5" height="10" rx="2" />
      <path d="M4.5 7h.1M7.5 7h.1M10.5 7h.1M13.5 7h.1M4.5 10h.1M7.5 10h.1M10.5 10h3M5.5 12h7" />
    </svg>
  );
}

function ContextIcon(): JSX.Element {
  return (
    <svg width="17" height="17" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2.5 5.5h13M2.5 9h13M2.5 12.5h13" />
      <circle cx="6.5" cy="5.5" r="1.6" fill="var(--bg-window)" />
      <circle cx="11.5" cy="9" r="1.6" fill="var(--bg-window)" />
      <circle cx="7.5" cy="12.5" r="1.6" fill="var(--bg-window)" />
    </svg>
  );
}

const SECTIONS: Array<{ id: SettingsSection; title: string; icon: ReactNode }> = [
  { id: "general", title: "常规", icon: <IconSettings size={17} /> },
  { id: "appearance", title: "外观", icon: <IconSun size={17} /> },
  { id: "context", title: "上下文", icon: <ContextIcon /> },
  { id: "notifications", title: "通知", icon: <IconNotification size={17} /> },
  { id: "connections", title: "模型与连接", icon: <IconTerminal size={17} /> },
  { id: "data", title: "数据管理", icon: <IconFolder size={17} /> },
  { id: "keyboard", title: "键盘快捷键", icon: <KeyboardIcon /> },
  { id: "about", title: "关于", icon: <IconHelp size={17} /> },
];

function readPreferences(): UIPreferences {
  const defaults: UIPreferences = {
    fontSize: 13,
    density: "comfortable",
    motion: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "reduced" : "full",
    approvalSound: false,
  };
  try {
    const fontSize = Number(localStorage.getItem(`${STORAGE_PREFIX}fontSize`));
    return {
      fontSize: PREFERENCE_FONT_SIZES.some((size) => size === fontSize) ? fontSize : defaults.fontSize,
      density: localStorage.getItem(`${STORAGE_PREFIX}density`) === "compact" ? "compact" : "comfortable",
      motion: localStorage.getItem(`${STORAGE_PREFIX}motion`) === "reduced"
        ? "reduced"
        : localStorage.getItem(`${STORAGE_PREFIX}motion`) === "full" ? "full" : defaults.motion,
      approvalSound: localStorage.getItem(`${STORAGE_PREFIX}approvalSound`) === "true",
    };
  } catch {
    return defaults;
  }
}

function applyPreferences(preferences: UIPreferences): void {
  const root = document.documentElement;
  root.dataset.density = preferences.density;
  root.dataset.motion = preferences.motion;
  root.style.setProperty("--ui-font-size", `${preferences.fontSize}px`);
}

/** Keep mounted with isOpen=false so saved interface preferences apply at startup. */
export function SettingsDialog({ isOpen, onClose, theme, themeSaveFailed = false, onThemeChange, onOpenShortcuts, harnessUp, runningThreadCount = 0, modelPendingRestart = false, onModelPendingRestartChange, onUnsavedDraftChange, autoCompactionConfig = false, initialSection, onLogin }: SettingsDialogProps): JSX.Element | null {
  const [section, setSection] = useState<SettingsSection>("general");
  const [preferences, setPreferences] = useState<UIPreferences>(readPreferences);
  const [status, setStatus] = useState("");
  const [testBusy, setTestBusy] = useState(false);
  const [compaction, setCompaction] = useState<CompactionSettingDraft | null>(null);
  const [compactionSource, setCompactionSource] = useState<AutoCompactionSource | undefined>();
  const [compactionReading, setCompactionReading] = useState(false);
  // 读取取消不能解除保存锁；两种在途请求分别维护忙碌状态。
  const [compactionSaving, setCompactionSaving] = useState(false);
  const compactionBusy = compactionReading || compactionSaving;
  const [compactionCurrent, setCompactionCurrent] = useState(false);
  const [compactionReload, setCompactionReload] = useState(0);
  const [compactionError, setCompactionError] = useState("");
  const [compactionNotice, setCompactionNotice] = useState("");
  const [compactionSaved, setCompactionSaved] = useState(false);
  /** 当前模型的上下文窗口；缺失或无效时不做保留目标提示。 */
  const [compactionWindow, setCompactionWindow] = useState<number | null>(null);
  // 最后一次成功读取 / 保存的内核值；重连和读取失败不会消除未保存状态。
  const [compactionBaseline, setCompactionBaseline] = useState<CompactionSettingDraft | null>(null);
  const compactionDirty = !sameCompactionDraft(compaction, compactionBaseline);
  const compactionSnapshot = useRef({ draft: compaction, baseline: compactionBaseline });
  compactionSnapshot.current = { draft: compaction, baseline: compactionBaseline };
  /** 保存 / 重新读取回执：策略按钮在写入或读取期间禁用，进入终态后把焦点交回动作区。 */
  const compactionFocus = useRef<{ trigger: "save" | "reload"; phase: "wait" | "loading" } | null>(null);
  /** 通知测试回执：发送期间按钮禁用，结束后把焦点交回该按钮。 */
  const notificationTestFocus = useRef<"wait" | "loading" | null>(null);
  // 连接或设置分区变化后，旧读取 / 保存回执不能改写新一轮草稿和基线。
  const compactionGeneration = useRef(0);
  // 未保存时关闭、切换分区、打开快捷键或登录要先确认：记录被拦下的动作，再次触发才执行。
  const [draftGuard, setDraftGuard] = useState<
    { kind: "close" } | { kind: "shortcuts" } | { kind: "login" } | { kind: "section"; next: SettingsSection } | null
  >(null);
  // 模型配置表单的未保存状态由 ConnectionSettings 上报；与压缩草稿共用同一守卫。
  const [modelDraftDirty, setModelDraftDirty] = useState(false);
  const unsavedDraft = compactionDirty || modelDraftDirty;
  // 上报主进程：关窗与应用退出不在设置页内部，不能只靠关闭弹窗时的守卫。
  useEffect(() => { onUnsavedDraftChange?.(unsavedDraft); }, [unsavedDraft, onUnsavedDraftChange]);
  useEffect(() => () => { onUnsavedDraftChange?.(false); }, [onUnsavedDraftChange]);
  const [indexHealth, setIndexHealth] = useState<SessionIndexHealth | null>(null);
  const [indexHealthLoaded, setIndexHealthLoaded] = useState(false);
  const [indexHealthError, setIndexHealthError] = useState("");
  const [snapshotScan, setSnapshotScan] = useState<RequestSnapshotScanView | null>(null);
  const [snapshotScanLoaded, setSnapshotScanLoaded] = useState(false);
  const [snapshotScanError, setSnapshotScanError] = useState("");
  const [snapshotScanStale, setSnapshotScanStale] = useState(false);
  const [snapshotReload, setSnapshotReload] = useState(0);
  const [snapshotSelected, setSnapshotSelected] = useState<string[]>([]);
  const [snapshotConfirmed, setSnapshotConfirmed] = useState<string[]>([]);
  const [snapshotDeleting, setSnapshotDeleting] = useState(false);
  const [snapshotDeleteError, setSnapshotDeleteError] = useState("");
  const [snapshotDeleteResult, setSnapshotDeleteResult] = useState<RequestSnapshotDeleteView | null>(null);
  const snapshotGeneration = useRef(0);
  // 内核握手信息（版本与协议）随连接状态刷新；未连接时两项一起回退「未知」。
  const [kernelInfo, setKernelInfo] = useState<{ version: string | null; protocol: string | null }>({ version: null, protocol: null });
  const backdropRef = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const modalId = useRef(Symbol("settings-dialog"));
  const closeRef = useRef(onClose);
  const titleId = useId();
  const aboutClipboard = useClipboardCopy();
  // 键盘页与快捷键面板共用同一条平台规则，说明才能与真实接线一致。
  const shortcutPlatform = currentCommandPlatform();
  const preferencesFileRef = useRef<HTMLInputElement>(null);

  // 关于页只展示构建与运行环境的真实值；浏览器预览或旧构建缺失时由 aboutInfo 统一显示「未知」。
  const aboutEnvironment = {
    appVersion: typeof __APP_VERSION__ === "string" ? __APP_VERSION__ : null,
    protocolVersion: PROTOCOL_VERSION,
    kernelVersion: kernelInfo.version,
    kernelProtocol: kernelInfo.protocol,
    electron: window.boss?.versions?.electron,
    chrome: window.boss?.versions?.chrome,
    node: window.boss?.versions?.node,
    platform: window.boss?.versions?.platform,
    kernelConnected: harnessUp,
  };
  const aboutRows = aboutFields(aboutEnvironment);
  // 两端协议不一致时在条目下方给出核对结论；连接仍按兼容规则工作，不阻断设置页。
  const aboutProtocolNotice = aboutProtocolNote(aboutEnvironment);
  const aboutCopy = aboutClipboard.feedback?.key === "about-diagnostics" ? aboutClipboard.feedback : null;

  useLayoutEffect(() => {
    if (isOpen) {
      if (initialSection) setSection(initialSection);
      // 重新打开是一轮新的设置操作：上一轮的保存、导出与复制回执不再适用。
      setStatus("");
      setDraftGuard(null);
      aboutClipboard.reset();
    }
    if (!isOpen) {
      // 关闭即视为已确认或没有修改：清掉设置页草稿，重新打开时从内核值重新读取。
      setDraftGuard(null);
      setCompaction(null);
      setCompactionBaseline(null);
      setCompactionReading(false);
      setCompactionCurrent(false);
      setCompactionError("");
      setCompactionNotice("");
      setCompactionSaved(false);
    }
  }, [isOpen, initialSection, aboutClipboard.reset]);

  useEffect(() => {
    applyPreferences(preferences);
  }, [preferences]);

  useEffect(() => {
    const onStorage = (event: StorageEvent): void => {
      if (event.key?.startsWith(STORAGE_PREFIX)) setPreferences(readPreferences());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  // 关于页的内核握手信息随连接状态刷新：打开期间订阅握手通知，重连或断开后重新读取；
  // 未连接、读取失败或旧内核缺字段时显示「未知」，不沿用上一次连接的值。
  useEffect(() => {
    if (!isOpen || section !== "about") { setKernelInfo({ version: null, protocol: null }); return; }
    let cancelled = false;
    const read = (): void => {
      void harnessStatus().then(status => {
        if (!cancelled) setKernelInfo(status?.running
          ? { version: status.serverVersion ?? null, protocol: status.protocolVersion ?? null }
          : { version: null, protocol: null });
      });
    };
    read();
    const unsubscribe = window.boss?.onNotification(notification => {
      if (notification.method === "harness/connectionStatus") read();
    });
    return () => { cancelled = true; unsubscribe?.(); };
  }, [isOpen, section]);

  // 进入分区和重连时刷新权威值；仅没有未保存修改时才同步替换表单。
  useEffect(() => {
    const generation = ++compactionGeneration.current;
    setCompactionCurrent(false);
    setCompactionSaved(false);
    // 窗口随每轮读取重新确认：断连、读取失败或读取期间不拿上一次的窗口当「当前模型」。
    setCompactionWindow(null);
    if (!isOpen || section !== "context" || !harnessUp) return;
    const snapshot = compactionSnapshot.current;
    const keepDraft = !sameCompactionDraft(snapshot.draft, snapshot.baseline);
    setCompactionReading(true);
    setCompactionError("");
    setCompactionNotice("");
    setDraftGuard(null);
    readConfig().then(config => {
      if (compactionGeneration.current !== generation) return;
      const draft = compactionDraft(config.autoCompaction);
      if (!draft) throw new Error("当前内核未返回可用的自动压缩默认值");
      setCompactionBaseline(draft);
      if (keepDraft) setCompactionNotice("已重新读取内核默认值；你的未保存修改已保留，请核对后再保存。");
      else setCompaction(draft);
      setCompactionSource(config.autoCompactionSource);
      const window = config.modelCapabilities?.contextWindow;
      setCompactionWindow(typeof window === "number" && Number.isSafeInteger(window) && window > 0 ? window : null);
      setCompactionCurrent(true);
    }).catch(cause => {
      if (compactionGeneration.current !== generation) return;
      // 保留草稿与最后一次有效基线；读取失败不能让未保存状态和关闭提示消失。
      setCompactionError(`读取自动压缩默认值失败：${harnessErrorText(cause)}。请重新读取后再保存。`);
    }).finally(() => {
      if (compactionGeneration.current === generation) setCompactionReading(false);
    });
    return () => { compactionGeneration.current += 1; setCompactionReading(false); };
  }, [isOpen, section, harnessUp, compactionReload]);

  // 每次进入「数据管理」分区都重读内核索引健康度；损坏文件可能在本进程运行期间才出现。
  useEffect(() => {
    if (!isOpen || section !== "data" || !harnessUp) {
      setIndexHealth(null);
      setIndexHealthLoaded(false);
      setIndexHealthError("");
      return;
    }
    let cancelled = false;
    setIndexHealthLoaded(false);
    setIndexHealthError("");
    readConfig().then(config => {
      if (cancelled) return;
      setIndexHealth(readSessionIndexHealth(config));
      setIndexHealthLoaded(true);
    }).catch(cause => {
      if (cancelled) return;
      setIndexHealth(null);
      setIndexHealthLoaded(true);
      setIndexHealthError(`读取会话索引状态失败：${harnessErrorText(cause)}。`);
    });
    return () => { cancelled = true; };
  }, [isOpen, section, harnessUp]);

  // 每次进入「数据管理」只做只读扫描并展示容量与候选；扫描凭据过期或目录变化
  // 必须重新扫描，清理只由用户勾选并点击确认触发，绝不自动执行。
  useEffect(() => {
    snapshotGeneration.current += 1;
    const generation = snapshotGeneration.current;
    if (!isOpen || section !== "data" || !harnessUp) {
      setSnapshotScan(null);
      setSnapshotScanLoaded(false);
      setSnapshotScanError("");
      setSnapshotScanStale(false);
      setSnapshotSelected([]);
      setSnapshotConfirmed([]);
      setSnapshotDeleteError("");
      setSnapshotDeleteResult(null);
      return;
    }
    let cancelled = false;
    setSnapshotScan(null);
    setSnapshotScanLoaded(false);
    setSnapshotScanError("");
    setSnapshotScanStale(false);
    setSnapshotSelected([]);
    setSnapshotConfirmed([]);
    readRequestSnapshots().then(raw => {
      if (cancelled || snapshotGeneration.current !== generation) return;
      const parsed = readRequestSnapshotScan(raw);
      if (!parsed) {
        setSnapshotScan(null);
        setSnapshotScanError("内核返回的请求快照扫描结果无法识别。");
      } else {
        setSnapshotScan(parsed);
      }
      setSnapshotScanLoaded(true);
    }).catch(cause => {
      if (cancelled || snapshotGeneration.current !== generation) return;
      setSnapshotScan(null);
      setSnapshotScanLoaded(true);
      setSnapshotScanError(`读取请求快照容量失败：${harnessErrorText(cause)}。`);
    });
    return () => { cancelled = true; };
  }, [isOpen, section, harnessUp, snapshotReload]);

  const toggleSnapshotSelected = (id: string): void => {
    setSnapshotSelected(current => current.includes(id) ? current.filter(value => value !== id) : [...current, id]);
  };

  const toggleSnapshotConfirmed = (id: string): void => {
    setSnapshotConfirmed(current => current.includes(id) ? current.filter(value => value !== id) : [...current, id]);
    setSnapshotSelected(current => current.filter(value => value !== id));
  };

  const confirmSnapshotDelete = (): void => {
    if (!snapshotScan || snapshotDeleting) return;
    const params = requestSnapshotDeleteParams(snapshotScan, snapshotSelected, snapshotConfirmed);
    if (!params) return;
    const generation = snapshotGeneration.current;
    setSnapshotDeleting(true);
    setSnapshotDeleteError("");
    deleteRequestSnapshots(params).then(raw => {
      if (snapshotGeneration.current !== generation) return;
      const parsed = readRequestSnapshotDelete(raw);
      setSnapshotSelected([]);
      setSnapshotConfirmed([]);
      if (!parsed) {
        setSnapshotDeleteError("内核返回的清理结果无法识别。");
        return;
      }
      setSnapshotDeleteResult(parsed);
      setSnapshotReload(value => value + 1);
    }).catch(cause => {
      if (snapshotGeneration.current !== generation) return;
      if (harnessRpcErrorCode(cause) === "REQUEST_SNAPSHOT_SCAN_STALE") {
        setSnapshotScan(null);
        setSnapshotScanStale(true);
        setSnapshotScanError("扫描结果已失效，请重新扫描后再清理。");
      } else {
        setSnapshotDeleteError(`清理请求快照失败：${harnessErrorText(cause)}。`);
      }
    }).finally(() => {
      setSnapshotDeleting(false);
    });
  };

  useLayoutEffect(() => {
    if (!isOpen) return;
    const dialog = dialogRef.current;
    const backdrop = backdropRef.current;
    if (!dialog || !backdrop) return;
    // 菜单项打开设置时它会随菜单卸载；浮层内的焦点沿锚点解析到持久按钮，
    // 读到页面根部时记 null，交给下一帧修复判定。
    const previousFocus = modalTriggerSource(document.activeElement instanceof HTMLElement ? document.activeElement : null);
    // 设置可能与队列浮层等异步挂载的浮层并存；统一登记到共享栈，键盘归属、
    // 背景 inert 与滚动锁定都由栈裁决，不再各自保存/恢复快照。
    pushModal(modalId.current, backdrop, true);

    const focusables = (): HTMLElement[] => Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE))
      .filter((element) => element.getClientRects().length > 0 && !element.closest("[inert]"));
    const focusFirst = (): void => {
      (dialog.querySelector<HTMLElement>(`[data-settings-section='${initialSection ?? section}']`) ?? dialog.querySelector<HTMLElement>("[aria-current='page']") ?? focusables()[0] ?? dialog).focus({ preventScroll: true });
    };
    const handleKeyDown = (event: KeyboardEvent): void => {
      // 另一个浮层后挂载时由它接管键盘；较低层直接放行，不能吞掉按键或关闭自己。
      if (!isTopModal(modalId.current)) return;
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        closeRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      // Stop the app's global Shift+Tab mode shortcut while navigating this dialog.
      event.stopImmediatePropagation();
      const elements = focusables();
      const first = elements[0];
      const last = elements[elements.length - 1];
      if (!first || !last) {
        event.preventDefault();
        dialog.focus();
      } else if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
        event.preventDefault();
        first.focus();
      }
    };
    const handleFocus = (event: FocusEvent): void => {
      if (!isTopModal(modalId.current)) return;
      if (event.target instanceof Node && !dialog.contains(event.target)) focusFirst();
    };
    document.addEventListener("keydown", handleKeyDown, true);
    document.addEventListener("focusin", handleFocus);
    focusFirst();
    return () => {
      document.removeEventListener("keydown", handleKeyDown, true);
      document.removeEventListener("focusin", handleFocus);
      // 先按新栈重算 inert 并释放滚动锁定，再判断焦点回退目标是否可用。
      popModal(modalId.current);
      // 遮罩关闭走 mousedown，清理里同步聚焦会被浏览器随后的默认行为抢走；下一帧确认
      // 焦点确实丢失才重试。触发按钮随菜单卸载时两者都不可用，不强行移动焦点。
      const previousUsable = modalTriggerUsable(previousFocus !== null, previousFocus !== null && previousFocus.isConnected, previousFocus !== null && previousFocus.closest("[inert]") !== null, previousFocus === document.body);
      if (modalReturnTarget(previousUsable, false) === "trigger") previousFocus?.focus({ preventScroll: true });
      requestAnimationFrame(() => {
        const active = document.activeElement;
        if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;
        if (previousFocus !== null && previousFocus.isConnected && previousFocus.closest("[inert]") === null) previousFocus.focus({ preventScroll: true });
      });
    };
  }, [isOpen]);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    // A link inside a page can replace that page and remove the focused element.
    if (isOpen && dialog && !dialog.contains(document.activeElement)) {
      dialog.querySelector<HTMLElement>("[aria-current='page']")?.focus({ preventScroll: true });
    }
  }, [isOpen, section]);

  // 结算策略保存 / 重新读取回执：等按钮真正进入禁用态，再在终态恢复后把焦点
  // 交回本次触发的按钮；该按钮不可用时交给另一个可用按钮，用户已移到别处时不抢占。
  useLayoutEffect(() => {
    const pending = compactionFocus.current;
    if (!pending) return;
    if (compactionBusy) { compactionFocus.current = { trigger: pending.trigger, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    compactionFocus.current = null;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement
      && (active.dataset.settingsCompactionSave !== undefined || active.dataset.settingsCompactionReload !== undefined);
    const buttons = [...dialog.querySelectorAll<HTMLButtonElement>("[data-settings-compaction-save], [data-settings-compaction-reload]")];
    const trigger = buttons.find(button => pending.trigger === "save"
      ? button.dataset.settingsCompactionSave !== undefined
      : button.dataset.settingsCompactionReload !== undefined) ?? null;
    const fallback = buttons.find(button => !button.disabled) ?? null;
    const target = trigger !== null && !trigger.disabled ? trigger : fallback;
    if (!shouldFocusCompactionSave(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [compactionBusy]);

  // 结算通知测试回执：发送期间按钮禁用，结束后把焦点交回该按钮；用户已移开时
  // 不抢占，切换到其它分区后按钮不存在时也不强行聚焦。
  useLayoutEffect(() => {
    const pending = notificationTestFocus.current;
    if (!pending) return;
    if (testBusy) { notificationTestFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    notificationTestFocus.current = null;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.settingsNotificationTest !== undefined;
    const button = dialog.querySelector<HTMLButtonElement>("[data-settings-notification-test]");
    if (!shouldFocusNotificationTest(button !== null, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [testBusy]);

  const updatePreference = <K extends keyof UIPreferences>(key: K, value: UIPreferences[K]): void => {
    setPreferences((previous) => ({ ...previous, [key]: value }));
    try {
      localStorage.setItem(`${STORAGE_PREFIX}${key}`, String(value));
      setStatus("界面偏好已保存");
    } catch {
      setStatus("已应用到当前窗口，但此环境无法保存偏好。");
    }
  };

  const sendTestNotification = async (): Promise<void> => {
    const api = window.boss;
    if (!api?.testNotification) { setStatus("当前环境未连接本机内核，无法测试系统通知。"); return; }
    if (testBusy) return;
    notificationTestFocus.current = "wait";
    setTestBusy(true);
    try {
      const outcome = readNotificationTestResult(await api.testNotification());
      setStatus(notificationTestStatus(outcome));
    } catch {
      setStatus("发送测试通知失败，请检查系统通知权限。");
    } finally {
      setTestBusy(false);
    }
  };

  const editCompaction = (patch: Partial<CompactionSettingDraft>): void => {
    setCompactionSaved(false);
    // 继续编辑说明用户仍在处理这份草稿，之前的丢弃确认失效。
    setDraftGuard(null);
    setCompaction(current => current ? { ...current, ...patch } : current);
  };

  const saveCompaction = async (): Promise<void> => {
    if (!compaction || compactionBusy || !harnessUp || !compactionCurrent || !autoCompactionConfig
        || compactionSource === "environment" || compactionSource === "explicit") return;
    const fields = compactionFields(compaction);
    if (!fields) {
      setCompactionError("触发阈值必须是 1 到 100 的整数百分比，近期保留目标必须是 1 到 1000000 的整数 token。");
      return;
    }
    const generation = compactionGeneration.current;
    compactionFocus.current = { trigger: "save", phase: "wait" };
    setCompactionSaving(true);
    setCompactionError("");
    setCompactionNotice("");
    setCompactionSaved(false);
    setDraftGuard(null);
    try {
      const response = await setAutoCompactionSettings(fields);
      if (compactionGeneration.current !== generation) return;
      const saved = compactionDraft(response.autoCompaction);
      if (!saved) {
        setCompactionCurrent(false);
        throw new Error("内核返回的保存结果无法识别，请重新读取当前默认值");
      }
      setCompaction(saved);
      setCompactionBaseline(saved);
      setCompactionSource(response.autoCompactionSource);
      setCompactionSaved(true);
    } catch (cause) {
      if (compactionGeneration.current !== generation) return;
      // 环境变量托管、配置文件不可写或断连时保留草稿，由用户决定是否重试。
      setCompactionError(`保存失败：${harnessErrorText(cause)}。设置未确认，草稿仍保留。`);
    } finally {
      setCompactionSaving(false);
    }
  };

  const applyImportedPreferences = (values: PreferencesFileValues, fields: number): void => {
    setPreferences((previous) => ({
      fontSize: values.fontSize ?? previous.fontSize,
      density: values.density ?? previous.density,
      motion: values.motion ?? previous.motion,
      approvalSound: values.approvalSound ?? previous.approvalSound,
    }));
    if (values.theme) onThemeChange(values.theme);
    const writes: Array<[string, string]> = [];
    if (values.fontSize !== undefined) writes.push([`${STORAGE_PREFIX}fontSize`, String(values.fontSize)]);
    if (values.density !== undefined) writes.push([`${STORAGE_PREFIX}density`, values.density]);
    if (values.motion !== undefined) writes.push([`${STORAGE_PREFIX}motion`, values.motion]);
    if (values.approvalSound !== undefined) writes.push([`${STORAGE_PREFIX}approvalSound`, String(values.approvalSound)]);
    if (values.theme !== undefined) writes.push([`${STORAGE_PREFIX}theme`, values.theme]);
    let stored = true;
    for (const [key, value] of writes) {
      try {
        localStorage.setItem(key, value);
      } catch {
        stored = false;
      }
    }
    setStatus(stored ? `已导入 ${fields} 项界面偏好` : `已应用到当前窗口，但此环境无法保存偏好（${fields} 项）`);
  };

  const importPreferences = async (file: File): Promise<void> => {
    if (file.size > PREFERENCE_FILE_MAX_BYTES) { setStatus("导入失败：文件超过 64 KiB，未改动现有偏好。"); return; }
    if (typeof file.text !== "function") { setStatus("导入失败：当前环境无法读取文件内容，未改动现有偏好。"); return; }
    let text: string;
    try {
      text = await file.text();
    } catch {
      setStatus("导入失败：无法读取所选文件，未改动现有偏好。");
      return;
    }
    const parsed = parsePreferencesFile(text);
    if (!parsed.ok) { setStatus(`导入失败：${parsed.reason}。未改动现有偏好。`); return; }
    applyImportedPreferences(parsed.values, parsed.fields);
  };

  const exportPreferences = (): void => {
    try {
      const data = buildPreferencesFile(preferences, theme);
      const url = URL.createObjectURL(new Blob([data], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "boss-harness-ui-preferences.json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus("已生成界面偏好导出文件");
    } catch {
      setStatus("无法导出界面偏好，请确认当前环境允许本地文件下载。");
    }
  };

  // 未保存修改时关闭与切换分区共用同一守卫：第一次拦下并提示，再次触发才丢弃。
  // 保存期间两种动作都不可用，避免在途回执与当前界面脱节。
  const requestClose = (): void => {
    if (compactionSaving) return;
    if (unsavedDraft && draftGuard?.kind !== "close") { setDraftGuard({ kind: "close" }); return; }
    setDraftGuard(null);
    onClose();
  };
  const selectSection = (next: SettingsSection): void => {
    if (next === section) return;
    if (compactionSaving) return;
    if (unsavedDraft && !(draftGuard?.kind === "section" && draftGuard.next === next)) {
      setDraftGuard({ kind: "section", next });
      return;
    }
    setDraftGuard(null);
    // 用户已确认丢弃：清掉草稿，换分区后不会再把这份旧值与新分区一起展示。
    setCompaction(null);
    setCompactionBaseline(null);
    setCompactionError("");
    setCompactionSaved(false);
    setSection(next);
    setStatus("");
  };
  // Esc 与关闭按钮、遮罩走同一守卫；必须在渲染时同步到 ref，keydown 监听器读取的始终是本次渲染的版本。
  closeRef.current = requestClose;
  const openShortcuts = (): void => {
    if (compactionSaving) return;
    // 打开快捷键会关闭设置页：与关闭、切换分区共用未保存草稿守卫，模型草稿同样适用。
    if (unsavedDraft && draftGuard?.kind !== "shortcuts") { setDraftGuard({ kind: "shortcuts" }); return; }
    setDraftGuard(null);
    onClose();
    onOpenShortcuts();
  };
  const requestLogin = (): void => {
    if (compactionSaving) return;
    if (!onLogin) return;
    // 「在会话中扫码登录」同样会收起设置并离开当前分区：确认后才放行登录。
    // 放行后仍由登录入口在真正进入流程时收起设置，入口失败时设置保持打开。
    if (unsavedDraft && draftGuard?.kind !== "login") { setDraftGuard({ kind: "login" }); return; }
    setDraftGuard(null);
    onLogin();
  };

  if (!isOpen) return null;
  const currentSection = SECTIONS.find((item) => item.id === section)!;
  const compactionEditable = autoCompactionConfig && compactionSource !== "environment" && compactionSource !== "explicit";
  // 能力在断连时会暂时清空；仍展示未保存输入，禁用提交并等待重新确认来源。
  const showCompactionInputs = compactionEditable || compactionDirty;
  const compactionFieldsDisabled = compactionBusy || !harnessUp || !compactionEditable;

  return createPortal(
    <div className="settings-backdrop" ref={backdropRef} onMouseDown={(event) => { if (event.target === event.currentTarget) requestClose(); }}>
      <div className="settings-dialog settings-surface" ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <aside className="settings-sidebar">
          <div className="settings-sidebar-heading">设置</div>
          <nav className="settings-navigation" aria-label="设置分类">
            {SECTIONS.map((item) => (
              <button key={item.id} data-settings-section={item.id} type="button" className={`settings-navigation-item${section === item.id ? " is-active" : ""}`} aria-current={section === item.id ? "page" : undefined} onClick={() => selectSection(item.id)} disabled={compactionSaving}>
                <span aria-hidden="true">{item.icon}</span>
                <span>{item.title}</span>
              </button>
            ))}
          </nav>
          <div className="settings-sidebar-footer"><img className="settings-brand-mark" src={appIcon} alt="" /><span>BOSS Harness<span className="settings-sidebar-version">本机前端</span></span></div>
        </aside>

        <section className="settings-main">
          <header className="settings-header"><h2 id={titleId}>{currentSection.title}</h2></header>
          <button type="button" className="settings-close" aria-label="关闭设置" disabled={compactionSaving} onClick={requestClose}><IconClose size={17} /></button>
          <div className="settings-content" key={section}>
            {section === "general" && (
              <div className="settings-general-surface">
                <SettingRow title="语言" description="菜单和界面使用的语言"><span className="settings-static-value">简体中文</span></SettingRow>
                <SettingRow title="启动页面" description="打开工作台时显示的页面"><span className="settings-static-value">新聊天</span></SettingRow>
                <SettingRow title="界面偏好" description={themeSaveFailed ? "主题未能保存在当前设备，只在本次运行生效" : "外观、字体和显示密度保存在当前设备"}><button type="button" className="settings-text-button" onClick={() => selectSection("appearance")}>调整外观<IconChevronRight size={13} /></button></SettingRow>
                <SettingRow title="键盘快捷键" description="查看工作区与输入操作"><button type="button" className="settings-button" onClick={openShortcuts}>查看快捷键</button></SettingRow>
              </div>
            )}

            {section === "appearance" && (
              <div className="settings-appearance-surface">
                <SettingRow title="主题" description="选择工作台的显示外观" className="settings-row-theme">
                  <div className="settings-theme-picker" role="group" aria-label="主题">
                    <button type="button" className={`settings-theme-option${theme === "system" ? " is-selected" : ""}`} aria-pressed={theme === "system"} onClick={() => onThemeChange("system")}><span className="settings-theme-preview is-system"><IconMonitor size={19} /></span><span>跟随系统</span>{theme === "system" && <IconCheck className="settings-theme-check" size={12} />}</button>
                    <button type="button" className={`settings-theme-option${theme === "light" ? " is-selected" : ""}`} aria-pressed={theme === "light"} onClick={() => onThemeChange("light")}><span className="settings-theme-preview is-light"><IconSun size={19} /></span><span>浅色</span>{theme === "light" && <IconCheck className="settings-theme-check" size={12} />}</button>
                    <button type="button" className={`settings-theme-option${theme === "dark" ? " is-selected" : ""}`} aria-pressed={theme === "dark"} onClick={() => onThemeChange("dark")}><span className="settings-theme-preview is-dark"><IconMoon size={19} /></span><span>深色</span>{theme === "dark" && <IconCheck className="settings-theme-check" size={12} />}</button>
                  </div>
                </SettingRow>
                {themeSaveFailed && <p className="settings-policy-status is-error" role="alert">本机存储不可用，主题选择只在本次运行中生效。</p>}
                <SettingRow title="字体大小" description="调整会话和界面的文字大小"><select className="settings-select" aria-label="字体大小" value={preferences.fontSize} onChange={(event) => updatePreference("fontSize", Number(event.target.value))}>{PREFERENCE_FONT_SIZES.map((size) => <option key={size} value={size}>{size} px{size === 13 ? "（默认）" : ""}</option>)}</select></SettingRow>
                <SettingRow title="紧凑会话" description="缩小消息与侧栏条目的间距"><SettingsSwitch label="紧凑会话" checked={preferences.density === "compact"} onChange={() => updatePreference("density", preferences.density === "compact" ? "comfortable" : "compact")} /></SettingRow>
                <SettingRow title="减少动态效果" description="减少过渡动画与平滑滚动"><SettingsSwitch label="减少动态效果" checked={preferences.motion === "reduced"} onChange={() => updatePreference("motion", preferences.motion === "reduced" ? "full" : "reduced")} /></SettingRow>
                <div className="settings-preview"><span className="settings-preview-label">文字预览</span><p>让每一次招聘任务，都有清晰的下一步。</p><span>基于事实、保留判断依据，在你的参与下推进。</span></div>
              </div>
            )}

            {section === "context" && (
              <div className="settings-context-surface">
                <p className="settings-intro">设置自动压缩的内核默认值。单个回合仍可在会话上下文面板临时覆盖，发送后恢复这里的默认值。</p>
                {!harnessUp && <div className="settings-note"><IconTerminal size={17} /><div><h3>本机内核未连接</h3><p>连接后可以读取并保存自动压缩默认策略；未保存的修改仍保留在下方。</p></div></div>}
                {!compaction ? (
                  compactionReading ? <p className="settings-intro">正在读取自动压缩默认值…</p>
                    : harnessUp && <p className="settings-intro">当前内核未返回可用的自动压缩默认值。</p>
                ) : (
                  <>
                    {/* 读取和保存期间锁住表单；断连时仍展示尚未保存的输入。 */}
                    <SettingRow title="自动压缩" description="接近上下文预算上限时自动生成摘要；关闭后只保留手动压缩">
                      {showCompactionInputs
                        ? <SettingsSwitch label="自动压缩" checked={compaction.enabled} disabled={compactionFieldsDisabled} onChange={() => editCompaction({ enabled: !compaction.enabled })} />
                        : <span className="settings-static-value">{compaction.enabled ? "已启用" : "已关闭"}</span>}
                    </SettingRow>
                    <SettingRow title="触发阈值" description="输入预算使用达到该百分比时开始自动压缩">
                      {showCompactionInputs
                        ? <><input className="settings-number-input" type="number" min={1} max={100} step={1} aria-label="自动压缩触发阈值" disabled={compactionFieldsDisabled}
                          value={compaction.triggerPercent} onChange={event => editCompaction({ triggerPercent: event.target.value })} /><span className="settings-number-suffix">%</span></>
                        : <span className="settings-static-value">{compaction.triggerPercent}%</span>}
                    </SettingRow>
                    <SettingRow title="近期保留目标" description="压缩时尽量保留的近期 token 数">
                      {showCompactionInputs
                        ? <><input className="settings-number-input" type="number" min={1} max={1000000} step={1000} aria-label="自动压缩近期保留 token" disabled={compactionFieldsDisabled}
                          value={compaction.keepRecentTokens} onChange={event => editCompaction({ keepRecentTokens: event.target.value })} /><span className="settings-number-suffix">token</span></>
                        : <span className="settings-static-value">{formatCount(Number(compaction.keepRecentTokens))} token</span>}
                    </SettingRow>
                    <SettingRow title="策略来源" description="环境变量显式设置时优先生效，界面不会覆盖它"><span className="settings-static-value">{compactionSourceLabel(compactionSource)}</span></SettingRow>
                    {compactionWindow !== null && keepTargetReachesLimit(Number(compaction.keepRecentTokens), compactionWindow)
                      && <p className="settings-policy-status" role="status">近期保留目标不低于当前模型的上下文窗口（{formatCount(compactionWindow)} token）：自动压缩通常没有更早的可压缩内容，压缩后也可能仍超出窗口。请调低保留目标。</p>}
                    {showCompactionInputs && <div className="settings-policy-actions"><button type="button" className="settings-button" data-settings-compaction-save disabled={compactionFieldsDisabled || !compactionCurrent}
                      onClick={() => { void saveCompaction(); }}>{compactionSaving ? "保存中…" : "保存默认策略"}</button></div>}
                    {harnessUp && !compactionEditable && <p className="settings-policy-status">{compactionSource === "environment"
                      ? "该策略由环境变量管理；修改 BOSS_HARNESS_COMPACTION 并重启内核后才能在此编辑。"
                      : compactionSource === "explicit"
                        ? "该策略由当前内核调用方显式指定，不能写入配置文件。"
                        : "当前内核不支持在界面保存默认策略；可继续使用单回合覆盖。"}</p>}
                    {!compactionCurrent && <p className="settings-policy-status" role="status">当前默认值尚未确认；表单内容已保留，重新读取成功后才能保存。</p>}
                  </>
                )}
                {compactionReading && compaction && <p className="settings-policy-status" role="status">正在重新读取内核默认值，表单内容已保留。</p>}
                {compactionError && <p className="settings-policy-status is-error" role="alert">{compactionError}</p>}
                {compactionNotice && <p className="settings-policy-status" role="status">{compactionNotice}</p>}
                {harnessUp && !compactionCurrent && <div className="settings-policy-actions"><button type="button" className="settings-button" data-settings-compaction-reload disabled={compactionBusy}
                  onClick={() => { compactionFocus.current = { trigger: "reload", phase: "wait" }; setCompactionReload(previous => previous + 1); }}>重新读取默认值</button></div>}
                {compactionSaved && compactionCurrent && <p className="settings-policy-status is-saved" role="status">已保存到本机内核配置，立即生效。</p>}
                {compactionDirty && <p className="settings-policy-status" role="status" data-settings-draft-dirty>有未保存的自动压缩默认值；关闭、切换分区、打开快捷键、登录、退出应用或关闭窗口前会先确认。</p>}
                {draftGuard && compactionDirty && <p className="settings-policy-status is-error" role="alert" data-settings-draft-guard>
                  {draftGuard.kind === "close" ? "有未保存的自动压缩默认值；再次关闭将丢弃。"
                    : draftGuard.kind === "shortcuts" ? "有未保存的自动压缩默认值；再次点击将丢弃修改并打开快捷键。"
                    : draftGuard.kind === "login" ? "有未保存的自动压缩默认值；再次点击将丢弃修改并进入登录。"
                    : `有未保存的自动压缩默认值；再次点击将丢弃修改并切换到「${SECTIONS.find(item => item.id === draftGuard.next)?.title ?? draftGuard.next}」。`}
                </p>}
              </div>
            )}

            {section === "notifications" && (
              <div className="settings-notifications-surface">
                <p className="settings-intro">管理任务结束或需要你参与时的提醒方式。</p>
                <SettingRow title="桌面通知" description="窗口不在前台时，审批请求与运行超过 20 秒的回合结束会弹出系统通知，点击回到工作台"><span className="settings-static-value">自动</span></SettingRow>
                <SettingRow title="应用图标徽标" description="待审批数量显示在应用图标上（系统支持时）"><span className="settings-static-value">自动</span></SettingRow>
                <SettingRow title="审批提示音" description="新的审批请求到达时播放两声短提示音；默认关闭"><SettingsSwitch label="审批提示音" checked={preferences.approvalSound} onChange={() => { const next = !preferences.approvalSound; if (next) primeApprovalChime(); updatePreference("approvalSound", next); }} /></SettingRow>
                <SettingRow title="通知权限" description="系统通知由操作系统授权并展示，工作台不单独申请"><span className="settings-static-value">跟随系统</span></SettingRow>
                <SettingRow title="测试通知" description="发送一条测试系统通知，确认当前系统允许工作台提醒"><button type="button" className="settings-button" data-settings-notification-test onClick={() => void sendTestNotification()} disabled={testBusy}>{testBusy ? "正在发送…" : "发送测试通知"}</button></SettingRow>
              </div>
            )}

            {section === "connections" && (
              <ConnectionSettings harnessUp={harnessUp} runningThreadCount={runningThreadCount} modelPendingRestart={modelPendingRestart} onModelPendingRestartChange={onModelPendingRestartChange} onLogin={onLogin ? requestLogin : undefined} onModelDraftDirtyChange={setModelDraftDirty} />
            )}
            {section === "connections" && draftGuard && modelDraftDirty && <p className="settings-policy-status is-error" role="alert" data-model-draft-guard>
              {draftGuard.kind === "close" ? "有未保存的模型配置；再次关闭将丢弃。"
                : draftGuard.kind === "shortcuts" ? "有未保存的模型配置；再次点击将丢弃修改并打开快捷键。"
                : draftGuard.kind === "login" ? "有未保存的模型配置；再次点击将丢弃修改并进入登录。"
                : `有未保存的模型配置；再次点击将丢弃修改并切换到「${SECTIONS.find(item => item.id === draftGuard.next)?.title ?? draftGuard.next}」。`}
            </p>}

            {section === "data" && (
              <div className="settings-data-surface">
                <p className="settings-intro">管理这台设备上保存的界面偏好。</p>
                <SettingRow title="导入界面偏好" description="从本应用导出的 JSON 文件恢复字体大小、紧凑会话、动态效果、审批提示音与主题">
                  <input ref={preferencesFileRef} type="file" accept="application/json,.json" hidden onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) void importPreferences(file);
                  }} />
                  <button type="button" className="settings-button" onClick={() => preferencesFileRef.current?.click()}>选择 JSON 文件</button>
                </SettingRow>
                <SettingRow title="导出界面偏好" description="将当前设备的显示偏好下载为 JSON 文件"><button type="button" className="settings-button" onClick={exportPreferences}>导出 JSON</button></SettingRow>
                <SettingRow title="会话索引" description="检查本机无法解析、已跳过索引的会话文件；原始日志不会被修改">
                  <span className="settings-static-value">
                    {!harnessUp ? "未连接" : indexHealthError ? "读取失败" : !indexHealthLoaded ? "读取中…" : sessionIndexHealthLabel(indexHealth)}
                  </span>
                </SettingRow>
                {indexHealthError && (
                  <div className="settings-note"><IconFolder size={17} /><div><h3>无法读取会话索引状态</h3><p>{indexHealthError}</p></div></div>
                )}
                {harnessUp && indexHealthLoaded && !indexHealthError && !indexHealth && (
                  <div className="settings-note"><IconFolder size={17} /><div><h3>内核未报告会话索引状态</h3><p>当前内核没有返回这项检查结果，无法确认是否存在无法解析的会话文件；升级内核后可在这里查看。</p></div></div>
                )}
                {indexHealth && indexHealth.count > 0 && (
                  <div className="settings-note"><IconFolder size={17} /><div>
                    <h3>有会话文件无法建立索引</h3>
                    <p>这些会话文件无法解析，已被跳过索引；原始日志没有被修改或删除，其余会话不受影响。</p>
                    {indexHealth.ids.length > 0 && (
                      <p>会话 id：<code>{indexHealth.ids.slice(0, 5).join("、")}</code>{indexHealth.count > 5 ? `（共 ${formatCount(indexHealth.count)} 个）` : ""}</p>
                    )}
                    <p>退出应用后可运行 <code>boss-harness --repair-state</code>，在备份索引后从原始日志重建；修复不会改写日志内容。</p>
                  </div></div>
                )}
                <SettingRow title="请求快照" description="模型请求正文快照的目录容量与可清理候选；扫描只读，清理只针对你显式勾选并确认的快照">
                  <span className="settings-static-value">
                    {!harnessUp ? "未连接" : snapshotScanError ? (snapshotScanStale ? "需重新扫描" : "读取失败") : !snapshotScanLoaded ? "读取中…" : snapshotScan ? `${snapshotUsageLabel(snapshotScan.usage)}（${snapshotUsageStateLabel(snapshotScan.usage)}）` : "未报告"}
                  </span>
                </SettingRow>
                {snapshotScanError && (
                  <div className="settings-note"><IconFolder size={17} /><div>
                    <h3>{snapshotScanStale ? "请求快照扫描已失效" : "无法读取请求快照"}</h3>
                    <p>{snapshotScanError}</p>
                    <p><button type="button" className="settings-button" disabled={snapshotDeleting} onClick={() => { setSnapshotReload(value => value + 1); }}>重新扫描</button></p>
                  </div></div>
                )}
                {snapshotDeleteError && (
                  <div className="settings-note"><IconFolder size={17} /><div><h3>清理未完成</h3><p>{snapshotDeleteError}</p></div></div>
                )}
                {snapshotDeleteResult && (
                  <div className="settings-note"><IconFolder size={17} /><div>
                    <h3>清理结果</h3>
                    <p>已清理 {formatCount(snapshotDeleteResult.deletedIds.length)} 个快照，释放 {formatStorageBytes(snapshotDeleteResult.freedBytes)}；当前容量 {snapshotUsageLabel(snapshotDeleteResult.usage)}。</p>
                    {snapshotDeleteResult.skipped.length > 0 && (
                      <p>跳过 {formatCount(snapshotDeleteResult.skipped.length)} 个：{snapshotDeleteResult.skipped.slice(0, 10).map(item => `${item.id.slice(0, 12)}…（${snapshotSkipReasonLabel(item.reason)}）`).join("、")}{snapshotDeleteResult.skipped.length > 10 ? ` 等共 ${formatCount(snapshotDeleteResult.skipped.length)} 个` : ""}</p>
                    )}
                  </div></div>
                )}
                {harnessUp && snapshotScan && (
                  <div className="settings-note"><IconFolder size={17} /><div>
                    <h3>请求快照容量与清理</h3>
                    <p>扫描只读，不会自动清理任何文件；清理只针对你勾选并点击确认的快照，受引用快照默认不勾选，须逐项确认。扫描凭据约 {formatCount(Math.max(1, Math.round(snapshotScan.expiresInSeconds / 60)))} 分钟内有效，过期或目录变化后须重新扫描。</p>
                    {snapshotScan.referenceScanIncomplete && <p>存在无法读取的会话日志，引用扫描不完整；全部候选按受保护处理，须逐项确认。</p>}
                    {snapshotScan.candidateCount === 0 ? <p>当前没有可清理的快照候选。</p> : (
                      <>
                        <p>共 {formatCount(snapshotScan.candidateCount)} 个快照候选{snapshotScan.candidatesTruncated ? `，仅列出 ${formatCount(snapshotScan.candidates.length)} 个（一次最多处理 ${formatCount(MAX_REQUEST_SNAPSHOT_CANDIDATES)} 个）` : ""}。</p>
                        <div role="group" aria-label="请求快照候选">
                          {snapshotScan.candidates.map(candidate => (
                            <div key={candidate.id}>
                              {candidate.protected && (
                                <label>
                                  <input type="checkbox" checked={snapshotConfirmed.includes(candidate.id)} onChange={() => toggleSnapshotConfirmed(candidate.id)} />
                                  <span>确认清理受引用快照</span>
                                </label>
                              )}
                              <label>
                                <input type="checkbox" disabled={candidate.protected && !snapshotConfirmed.includes(candidate.id)} checked={snapshotSelected.includes(candidate.id)} onChange={() => toggleSnapshotSelected(candidate.id)} />
                                <span><code>{candidate.id.slice(0, 12)}…</code> {snapshotCandidateLabel(candidate)}</span>
                              </label>
                            </div>
                          ))}
                        </div>
                        <p><button type="button" className="settings-button" disabled={snapshotDeleting || snapshotSelected.length === 0} onClick={confirmSnapshotDelete}>{snapshotDeleting ? "正在清理…" : `清理所选快照（${formatCount(snapshotSelected.length)}）`}</button></p>
                      </>
                    )}
                    <p><button type="button" className="settings-button" disabled={snapshotDeleting} onClick={() => { setSnapshotReload(value => value + 1); }}>重新扫描</button></p>
                  </div></div>
                )}
                <div className="settings-note"><IconFolder size={17} /><div><h3>导出与导入范围</h3><p>仅包含 <code>boss-harness.ui.*</code> 界面偏好，不包含聊天内容、候选人资料或模型凭据。</p><p>导入只接受本应用导出的版本与白名单键，非法值整体拒绝、未知键忽略，文件上限 64 KiB；导入前不会改动现有偏好。</p><p>会话与真实业务数据由 Harness 管理。</p></div></div>
              </div>
            )}

            {section === "keyboard" && (
              <div className="settings-keyboard-surface">
                <p className="settings-intro">使用键盘在工作区中更快地移动。</p>
                {[{ title: "新聊天", keys: ["⌘", "N"] }, { title: "切换侧栏", keys: ["⌘", "B"] }, { title: "发送消息", keys: ["Enter"] }, { title: "输入框换行", keys: ["Shift", "Enter"] }, { title: "关闭对话框", keys: ["Esc"] }].map((shortcut) => <SettingRow key={shortcut.title} title={shortcut.title}><span className="settings-shortcut">{shortcut.keys.map((key) => <kbd key={key}>{shortcutKeyLabel(key, shortcutPlatform)}</kbd>)}</span></SettingRow>)}
                <div className="settings-keyboard-footer"><button type="button" className="settings-button" onClick={openShortcuts}>查看全部快捷键<IconChevronRight size={13} /></button></div>
              </div>
            )}

            {section === "about" && (
              <div className="settings-about-surface">
                <div className="settings-about-brand"><img className="settings-about-logo" src={appIcon} alt="" /><h3>BOSS Harness</h3><p>面向招聘任务的 Agent Harness 工作台</p></div>
                <dl className="settings-about-fields" aria-label="运行环境">
                  {aboutRows.map((field) => (
                    <div key={field.label} className="settings-about-field">
                      <dt>{field.label}</dt>
                      <dd>{field.value}</dd>
                    </div>
                  ))}
                </dl>
                {aboutProtocolNotice && <p className="settings-about-protocol" role="status">{aboutProtocolNotice}</p>}
                <div className="settings-about-actions">
                  <button type="button" className="settings-button" onClick={() => { void aboutClipboard.copy(aboutDiagnostics(aboutEnvironment), "about-diagnostics"); }}>复制诊断信息</button>
                  {aboutCopy && <span className={`settings-about-copy${aboutCopy.ok ? "" : " is-error"}`} role="status">{aboutCopy.ok ? "诊断信息已复制" : `复制失败：${aboutCopy.reason ?? "剪贴板不可用"}`}</span>}
                </div>
                <p className="settings-about-description">这是 BOSS Harness 的界面实现，参考本机应用的布局与交互。它不提供 OpenAI 服务，模型与招聘能力由本项目的 Harness 接入。</p>
              </div>
            )}
          </div>
          <footer className="settings-footer"><span role="status" aria-live="polite">{status || "界面偏好仅保存在当前设备"}</span></footer>
        </section>
      </div>
    </div>,
    document.body,
  );
}
