import type { JSX } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { PROTOCOL_VERSION, type ConnectionCheck, type ConnectionReport, type ConnectionTarget, type ModelDescriptor, type ModelEffortChoice, type ModelProviderChoice, type ModelSettingsInput, type ModelSettingsView, type PlatformLoginStatus, type StartupDiagnosis } from "@boss-harness/protocol";
import { harnessErrorText, connectionReport, configuredModels, harnessStatus, reconnectHarness } from "../data/harnessBridge";
import { attemptCurrent, createAttemptToken, invalidateAttempts, startAttempt } from "../data/attemptToken";
import { shouldFocusConnectionAction, type ConnectionAction } from "../data/connectionActionFocus";
import { shouldFocusModelAction } from "../data/modelActionFocus";
import { modelDraftDirty } from "../data/modelDraftGuard";
import { modelRestartConfirmLabel, modelRestartNeedsConfirm, modelRestartRunningCount } from "../data/modelRestartGuard";
import { modelRecoveryPendingRestart } from "../data/modelRecoveryNotice";
import { modelRouteCheck } from "../data/modelRouteCheck";
import { MODEL_TEST_PENDING_RESTART_NOTE, modelTestNotice } from "../data/modelTestNotice";
import { connectionNoticeParts, connectionViewOf, mergeConnectionView, startupCheckRows, startupConclusion,
  startupDiagnostics, startupDiagnosisOf, startupProtocolMismatch, startupReportMeta, startupUnavailableText,
  type ConnectionView } from "../data/connectionNotice";
import { modelServiceDescription } from "../data/connectionReport";
import { useClipboardCopy } from "../data/clipboardCopy";
import { loginActive, loginSettled, platformLoginStatusOf } from "../data/platformLoginState";
import { formatIsoClock, formatLocalClock } from "../data/timeFormat";
import "../styles/connection.css";

/** 应用内模型配置的线路选项；inherit 表示沿用启动环境。 */
const MODEL_PROVIDERS: ReadonlyArray<{ value: ModelProviderChoice; label: string }> = [
  { value: "inherit", label: "继承启动环境" },
  { value: "openai", label: "OpenAI（Responses）" },
  { value: "anthropic", label: "Anthropic" },
  { value: "none", label: "禁用模型（none）" },
];
const MODEL_EFFORTS: ReadonlyArray<{ value: ModelEffortChoice; label: string }> = [
  { value: "", label: "由模型服务决定" },
  { value: "none", label: "none（不支持推理）" },
  { value: "minimal", label: "minimal" },
  { value: "low", label: "low" },
  { value: "medium", label: "medium" },
  { value: "high", label: "high" },
  { value: "xhigh", label: "xhigh" },
  { value: "max", label: "max" },
];

type ModelDraft = {
  provider: ModelProviderChoice;
  openai: { baseUrl: string; model: string };
  anthropic: { baseUrl: string; model: string };
  effort: ModelEffortChoice;
};

function modelDraftOf(view: ModelSettingsView): ModelDraft {
  return {
    provider: view.provider,
    openai: { baseUrl: view.openai.baseUrl, model: view.openai.model },
    anthropic: { baseUrl: view.anthropic.baseUrl, model: view.anthropic.model },
    effort: view.effort,
  };
}

// `disabled` 表示这一项未启用（默认模型线路为 none，或工具组合未启用平台能力），不是离线：
// 未启用模型时招聘 CLI 仍可运行并可能访问平台。
const LABELS: Record<ConnectionCheck["state"], string> = {
  unchecked: "尚未检测", checking: "检测中", ready: "检查通过", failed: "检查失败", blocked: "需要处理", disabled: "未启用",
};
const AUTH_LABELS: Record<string, string> = { complete: "完整", partial: "不完整", broken: "不可用", missing: "缺失", unknown: "未检测" };
const BROWSER_SOURCE_LABELS: Record<NonNullable<ConnectionCheck["browserSourcePolicy"]>, string> = {
  inherit: "继承上游 CLI 配置",
  auto: "auto（允许上游自动选择）",
  "existing-browser": "existing-browser（复用已有浏览器）",
  "stored-cookie": "stored-cookie（仅使用本地凭据和指定 CDP）",
  "httpx-only": "httpx-only（不打开浏览器，只读走 httpx）",
};

export function ConnectionSettings({ harnessUp, onLogin, runningThreadCount = 0, modelPendingRestart = false, onModelPendingRestartChange, onModelDraftDirtyChange }: { harnessUp: boolean; onLogin?: () => void; runningThreadCount?: number; modelPendingRestart?: boolean; onModelPendingRestartChange?: (next: boolean, generation?: number) => void; onModelDraftDirtyChange?: (dirty: boolean) => void }): JSX.Element {
  const [report, setReport] = useState<ConnectionReport | null>(null);
  const [error, setError] = useState("");
  const [requesting, setRequesting] = useState(false);
  const [login, setLogin] = useState<PlatformLoginStatus | null>(null);
  const [loginError, setLoginError] = useState("");
  const [connection, setConnection] = useState<ConnectionView | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [reconnectError, setReconnectError] = useState("");
  const [manualDiagnosis, setManualDiagnosis] = useState<StartupDiagnosis | undefined>(undefined);
  const [manualCheckedAt, setManualCheckedAt] = useState<Date | undefined>(undefined);
  const [manualChecking, setManualChecking] = useState(false);
  // 应用内模型配置：视图脱敏，明文凭据只停留在受控输入里，提交后即清空。
  const [modelView, setModelView] = useState<ModelSettingsView | null>(null);
  const [modelDraft, setModelDraft] = useState<ModelDraft | null>(null);
  const [modelKeys, setModelKeys] = useState({ openai: "", anthropic: "" });
  const [modelClear, setModelClear] = useState({ openai: false, anthropic: false });
  const [modelSaving, setModelSaving] = useState(false);
  const [modelRestarting, setModelRestarting] = useState(false);
  // 有进行中的回合时，第一次点击「重启内核」只进入确认态；确认态的按钮再次点击才重启。
  const [modelRestartArmed, setModelRestartArmed] = useState(false);
  const [modelNotice, setModelNotice] = useState("");
  // 重启后的线路核对结论不是普通成功提示：不可用、未报告与读取失败需要警示样式。
  const [modelNoticeWarn, setModelNoticeWarn] = useState(false);
  const [modelError, setModelError] = useState("");
  // 本次会话最近一次已知的读取状态：从无效 / 读不到恢复为有效时据此判定待重启提示。
  const [modelLoadState, setModelLoadState] = useState<ModelSettingsView["loadState"] | null>(null);
  const [modelRecoveryPending, setModelRecoveryPending] = useState(false);
  // 重置需要二次确认：第一次点击只进入确认态，确认按钮再次点击才写盘。
  const [modelResetArmed, setModelResetArmed] = useState(false);
  const [modelResetting, setModelResetting] = useState(false);
  // 读取在途：表单建立前给出读取状态，重试入口据此禁用并显示忙碌文案。
  const [modelLoading, setModelLoading] = useState(false);
  // 未保存的模型修改：设置页关闭或切换分区前据此确认，避免草稿与刚输入的凭据静默丢失。
  const modelDirty = modelDraftDirty({ draft: modelDraft, view: modelView, keys: modelKeys, clear: modelClear });
  useEffect(() => { onModelDraftDirtyChange?.(modelDirty); }, [modelDirty, onModelDraftDirtyChange]);
  // 组件卸载（关闭设置或切换分区）后草稿随之丢弃：父层的未保存状态必须复位。
  useEffect(() => () => { onModelDraftDirtyChange?.(false); }, [onModelDraftDirtyChange]);
  const modelSaveButton = useRef<HTMLButtonElement>(null);
  const modelRestartButton = useRef<HTMLButtonElement>(null);
  const modelProviderSelect = useRef<HTMLSelectElement>(null);
  const modelReloadButton = useRef<HTMLButtonElement>(null);
  const modelResetButton = useRef<HTMLButtonElement>(null);
  // 用户触发的重新读取：读取期间按钮禁用，结算后按结果交还焦点。
  const modelReloadFocus = useRef<{ phase: "wait" | "loading" } | null>(null);
  const modelFocus = useRef<{ trigger: "save" | "restart"; phase: "wait" | "loading" } | null>(null);
  // 线路核对是异步读取：连续重启或保存后，只有最新一次核对可以改写提示。
  const routeAttempt = useRef(createAttemptToken());
  const clipboard = useClipboardCopy();
  // 动作回执：连接动作按钮在请求期间禁用，进入终态后把焦点交回动作区。
  const actionFocus = useRef<{ trigger: ConnectionAction; phase: "wait" | "loading"; fallbackOnly?: boolean } | null>(null);
  const actionButtons = useRef(new Map<ConnectionAction, HTMLButtonElement>());
  const actionRef = (action: ConnectionAction) => (element: HTMLButtonElement | null): void => {
    if (element) actionButtons.current.set(action, element);
    else actionButtons.current.delete(action);
  };
  const mounted = useRef(true);
  const version = useRef(0);
  const manualRun = useRef(0);
  useEffect(() => {
    mounted.current = true;
    if (!window.boss) return () => { mounted.current = false; };
    let updated = false;
    const unsubscribe = window.boss.onNotification(notification => {
      if (notification.method !== "harness/connectionStatus") return;
      updated = true;
      setConnection(previous => mergeConnectionView(previous, connectionViewOf(notification.params)));
    });
    // 打开设置时内核可能早已停止重试，不会再有状态通知：先读一次当前状态。
    void harnessStatus().then(status => {
      if (mounted.current && !updated) setConnection(previous => mergeConnectionView(previous, connectionViewOf(status)));
    });
    return () => { mounted.current = false; unsubscribe(); };
  }, []);
  const reconnect = (): void => {
    // 保存或重启在途时不重连：新内核可能在配置落盘前启动，重连成功又会清除待重启提示。
    if (reconnecting || modelSaving || modelRestarting) return;
    actionFocus.current = { trigger: "reconnect", phase: "wait" };
    // 重新连接会重建内核子进程：作废在途线路核对，旧内核的结论不能落到新连接或失败提示旁。
    invalidateAttempts(routeAttempt.current);
    setReconnecting(true); setReconnectError("");
    void reconnectHarness().then(status => {
      if (!mounted.current) return;
      // 重连成功后「重新连接」会随连接状态消失：结算时只把焦点交给动作区其它按钮。
      if (status.running && actionFocus.current?.trigger === "reconnect") {
        actionFocus.current = { trigger: "reconnect", phase: actionFocus.current.phase, fallbackOnly: true };
      }
      // 重新连接同样重建内核子进程：应用内保存的模型配置随之生效。
      if (status.running) onModelPendingRestartChange?.(false);
      // 与「重启内核」同样核对新内核的线路：旧结论（含重启失败文案）不能留在这里。
      if (status.running) void verifyKernelRoute();
      setReconnecting(false);
      setConnection(previous => mergeConnectionView(previous, connectionViewOf(status)));
      // 只有请求本身失败（没有连接状态）才单独提示；启动失败的原因由连接状态与自检结论给出。
      if (!status.running && status.state === undefined) setReconnectError(`重新连接失败：${status.error || "本地内核仍未运行"}。`);
    });
  };
  const fetchReport = async (target?: ConnectionTarget): Promise<void> => {
    const current = ++version.current;
    setRequesting(true);
    try {
      const next = await connectionReport(target);
      if (current === version.current) { setReport(next); setError(""); }
    } catch (cause) {
      // 连接检查本身就是诊断入口：内核拒绝、超时与响应非法要给出各自原因，不能都写成「连不上」。
      if (current === version.current) setError(`无法读取连接检查结果：${harnessErrorText(cause)}。请确认 Harness 连接后重试。`);
    } finally {
      if (current === version.current) setRequesting(false);
    }
  };
  useEffect(() => {
    setReport(null);
    if (harnessUp) void fetchReport();
    return () => { version.current += 1; };
  }, [harnessUp]);
  useEffect(() => {
    if (!window.boss?.platformLogin) return;
    let alive = true, updated = false;
    const unsubscribe = window.boss.onPlatformLogin(raw => {
      updated = true;
      if (!alive) return;
      // 与会话内登录引导共用同一形状校验：未知状态或非法字段不写入设置页。
      const next = platformLoginStatusOf(raw);
      if (!next) {
        setLoginError("登录状态更新无法识别，已保留上一次有效状态。请在会话中核对当前登录。");
        return;
      }
      setLogin(next); setLoginError("");
      if (loginSettled(next) && harnessUp) void fetchReport();
    });
    // 读不到登录状态时不能当成「尚未开始」：账号行会显示成可重新登录，而实际可能仍在等待扫码。
    void window.boss.platformLogin("status").then(raw => {
      if (!alive || updated) return;
      const next = platformLoginStatusOf(raw);
      if (!next) { setLoginError("无法读取登录状态：回执无法识别。请在会话中核对当前登录。"); return; }
      setLogin(next);
    })
      .catch(cause => {
        if (alive && !updated) setLoginError(`无法读取登录状态：${harnessErrorText(cause)}。请在会话中核对当前登录。`);
      });
    return () => { alive = false; unsubscribe(); };
  }, [harnessUp]);
  const checking = report && Object.values(report).some(check => check.state === "checking");
  useEffect(() => {
    if (!harnessUp || !checking || error) return;
    const timer = setTimeout(() => { void fetchReport(); }, 700);
    return () => clearTimeout(timer);
  }, [harnessUp, checking, report, error]);

  // 模型配置直接读主进程，不依赖内核连接：设置页打开即可查看与修改。
  // 读取失败时表单无法建立，页面提供重新读取入口；递增版本号只接受最新一次结果。
  const modelLoadVersion = useRef(0);
  const loadModelSettings = (): void => {
    if (!window.boss?.modelSettings) return;
    const current = ++modelLoadVersion.current;
    setModelLoading(true);
    void window.boss.modelSettings()
      .then(view => {
        if (!mounted.current || current !== modelLoadVersion.current) return;
        // 从无效 / 读不到恢复为有效且内核在运行：内核仍用旧环境，提示待重启 / 重连；
        // 首次启动即有效（previous 为 null / valid / missing）不误报。
        if (modelRecoveryPendingRestart(modelLoadState, view.loadState, harnessUp)) {
          setModelRecoveryPending(true);
          setModelNotice("已恢复读取到有效的模型配置；内核仍以旧配置运行，重启内核或重新连接后新配置才生效。");
          setModelNoticeWarn(false);
        }
        setModelLoadState(view.loadState);
        setModelView(view);
        setModelDraft(modelDraftOf(view));
        setModelError("");
      })
      .catch(cause => {
        if (!mounted.current || current !== modelLoadVersion.current) return;
        setModelError(`无法读取模型配置：${harnessErrorText(cause)}。`);
      })
      .finally(() => {
        if (mounted.current && current === modelLoadVersion.current) setModelLoading(false);
      });
  };
  const reloadModelSettings = (): void => {
    modelReloadFocus.current = { phase: "wait" };
    loadModelSettings();
  };
  // 重置模型配置：第一次点击只进入确认态；确认按钮再次点击才调用主进程写入
  // 不含旧凭据的默认 v1。主进程在磁盘已被外部修复时拒绝覆盖。
  const resetModelSettings = (): void => {
    if (!window.boss?.resetModelSettings || modelResetting || modelSaving || modelRestarting || reconnecting) return;
    if (!modelResetArmed) {
      setModelResetArmed(true); setModelNotice(""); setModelNoticeWarn(false);
      return;
    }
    setModelResetArmed(false);
    setModelResetting(true); setModelNotice(""); setModelNoticeWarn(false);
    invalidateAttempts(routeAttempt.current);
    void window.boss.resetModelSettings()
      .then(result => {
        if (!mounted.current) return;
        setModelResetting(false);
        if (!result.ok) {
          setModelNoticeWarn(true);
          setModelNotice(result.message);
          return;
        }
        // 重置成功同样进入待重启：内核仍以旧配置运行。
        if (harnessUp) setModelRecoveryPending(true);
        setModelLoadState(result.view.loadState);
        setModelView(result.view);
        setModelDraft(modelDraftOf(result.view));
        setModelKeys({ openai: "", anthropic: "" });
        setModelClear({ openai: false, anthropic: false });
        setModelRestartArmed(false);
        setModelNotice("模型配置已重置为默认值（不含旧凭据）；重启内核或重新连接后生效。");
      })
      .catch(cause => {
        if (!mounted.current) return;
        setModelResetting(false);
        setModelNoticeWarn(true);
        setModelNotice(`重置模型配置失败：${harnessErrorText(cause)}。`);
      });
  };
  const cancelModelReset = (): void => {
    setModelResetArmed(false);
    // 取消按钮随确认态卸载；焦点直接回到同一个「重置模型配置」按钮。
    modelResetButton.current?.focus();
  };
  useEffect(() => {
    loadModelSettings();
    return () => { modelLoadVersion.current += 1; };
  }, []);
  // 重新读取结算：读取期间按钮禁用，焦点会退回弹窗根部；成功后表单已建立，交给线路选择，
  // 失败时错误行与按钮仍在，交回按钮。用户已把焦点移到别处时不抢占。
  useLayoutEffect(() => {
    const pending = modelReloadFocus.current;
    if (!pending) return;
    if (modelLoading) { modelReloadFocus.current = { phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    modelReloadFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.modelAction !== undefined;
    const target = modelDraft !== null ? modelProviderSelect.current : modelReloadButton.current;
    if (!shouldFocusModelAction(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [modelLoading, modelDraft]);
  const updateModelDraft = (patch: Partial<ModelDraft>): void => {
    setModelDraft(previous => previous === null ? previous : { ...previous, ...patch });
  };
  const updateModelRoute = (route: "openai" | "anthropic", patch: Partial<ModelDraft["openai"]>): void => {
    setModelDraft(previous => previous === null ? previous : { ...previous, [route]: { ...previous[route], ...patch } });
  };
  const saveModel = (): void => {
    // 保存与重启互斥：两个操作交错会让新内核在配置落盘前启动，待重启提示与实际生效状态相反。
    if (!modelDraft || modelSaving || modelRestarting || reconnecting || !window.boss?.saveModelSettings) return;
    // 留空表示保留已保存的凭据，勾选清除或输入新值时按对应语义提交。
    const apiKeyOf = (route: "openai" | "anthropic"): string | undefined => {
      if (modelClear[route]) return "";
      const value = modelKeys[route].trim();
      return value === "" ? undefined : value;
    };
    const input: ModelSettingsInput = {
      provider: modelDraft.provider,
      effort: modelDraft.effort,
      openai: { baseUrl: modelDraft.openai.baseUrl, model: modelDraft.openai.model, apiKey: apiKeyOf("openai") },
      anthropic: { baseUrl: modelDraft.anthropic.baseUrl, model: modelDraft.anthropic.model, apiKey: apiKeyOf("anthropic") },
    };
    modelFocus.current = { trigger: "save", phase: "wait" };
    setModelSaving(true); setModelNotice(""); setModelNoticeWarn(false);
    void window.boss.saveModelSettings(input)
      .then(result => {
        // 保存回执属于常驻外壳的待重启状态：设置页在回执返回前关闭时也要记录，
        // 重开设置后提示才不会丢失。generation 用于识别此后的内核重建（含崩溃后的自动恢复）。
        if (result.ok) onModelPendingRestartChange?.(true, result.generation);
        if (!mounted.current) return;
        setModelSaving(false);
        if (!result.ok) {
          // 保存被内核拒绝：在途核对不能覆盖拒绝说明，失败提示使用警示样式。
          invalidateAttempts(routeAttempt.current);
          setModelNoticeWarn(true);
          setModelNotice(result.message);
          return;
        }
        // 读取在途 / 尚未读取过时无本地状态可依：重读磁盘刷新状态行与重置入口，
        // 让「读取失败，请稍后重试」「更高版本写入」等说明与磁盘现状一致。
        if (modelLoadState === null) loadModelSettings();
        // 保存成功即恢复为有效配置：清除旧的无效提示与恢复待重启横幅。
        setModelLoadState(result.view.loadState);
        setModelRecoveryPending(false);
        setModelView(result.view);
        setModelDraft(modelDraftOf(result.view));
        setModelKeys({ openai: "", anthropic: "" });
        setModelClear({ openai: false, anthropic: false });
        // 保存成功即离开重启确认态：之后再重启需要重新确认。
        setModelRestartArmed(false);
        // 保存后配置尚未生效：在途的线路核对来自旧配置，不能覆盖保存回执。
        invalidateAttempts(routeAttempt.current);
        // 两种结果都要说明生效方式：端点与模型同样要等内核以新配置重启。
        setModelNotice(result.view.encryptionAvailable
          ? "模型配置已保存；重启内核后生效。"
          : "端点与模型已保存；系统加密不可用，凭据未保存；重启内核后生效。");
      })
      .catch(cause => {
        if (!mounted.current) return;
        setModelSaving(false);
        // 保存请求失败：在途核对不能覆盖失败提示，失败提示使用警示样式。
        invalidateAttempts(routeAttempt.current);
        setModelNoticeWarn(true);
        setModelNotice(`保存模型配置失败：${harnessErrorText(cause)}。`);
      });
  };
  const restartModelKernel = (): void => {
    // 保存在途时不重启：新内核可能在配置落盘前启动，后续回执与实际生效状态脱节。
    // 重新连接同样会重建内核：在途时也不能再发起重启。
    if (modelRestarting || modelSaving || reconnecting) return;
    // 有进行中的回合时第一次点击只进入确认态：重启会终止并重建内核子进程，
    // 正在生成的回合与等待审批的工具调用都会中断。
    if (modelRestartNeedsConfirm(runningThreadCount) && !modelRestartArmed) {
      setModelRestartArmed(true); setModelNotice("");
      return;
    }
    setModelRestartArmed(false);
    modelFocus.current = { trigger: "restart", phase: "wait" };
    // 新一次重启：作废上一次重启后仍在途的线路核对。
    invalidateAttempts(routeAttempt.current);
    setModelRestarting(true); setModelNotice(""); setModelNoticeWarn(false);
    void reconnectHarness()
      .then(status => {
        if (!mounted.current) return;
        setModelRestarting(false);
        setConnection(previous => mergeConnectionView(previous, connectionViewOf(status)));
        if (!status.running) {
          // 重启失败：在途核对（来自上一次重启）不能覆盖失败文案，失败提示使用警示样式。
          invalidateAttempts(routeAttempt.current);
          setModelNoticeWarn(true);
          setModelNotice(`内核重启失败：${status.error || "本地内核仍未运行"}。`);
          return;
        }
        // 内核已用保存的配置重新启动：模型服务测试从此反映新配置。
        onModelPendingRestartChange?.(false);
        void verifyKernelRoute();
      })
      .catch(cause => {
        if (!mounted.current) return;
        setModelRestarting(false);
        // 重启请求异常：在途核对不能覆盖失败文案，失败提示使用警示样式。
        invalidateAttempts(routeAttempt.current);
        setModelNoticeWarn(true);
        setModelNotice(`内核重启失败：${harnessErrorText(cause)}。`);
      });
  };
  // 重启只保证内核重新启动：读取模型目录，按保存的线路核对是否真正生效。
  const verifyKernelRoute = async (): Promise<void> => {
    // 只接受最新一次核对：旧结论不能覆盖新提示、重启失败文案或保存回执。
    const mine = startAttempt(routeAttempt.current);
    let models: ModelDescriptor[] | null = null;
    try { models = await configuredModels(); }
    catch { models = null; }
    if (!mounted.current || !attemptCurrent(routeAttempt.current, mine)) return;
    const check = modelRouteCheck({ provider: modelView?.provider ?? "inherit", models });
    setModelNotice(check.text);
    setModelNoticeWarn(check.kind === "unavailable" || check.kind === "missing" || check.kind === "unreadable");
  };
  const cancelModelRestart = (): void => {
    setModelRestartArmed(false);
    // 取消按钮随确认态卸载；焦点直接回到同一个「重启内核」按钮。
    modelRestartButton.current?.focus();
  };
  // 内核重建（重启、重连或自动恢复）后恢复提示不再成立：待重启横幅随之消失。
  useEffect(() => {
    if (modelPendingRestart) setModelRecoveryPending(false);
  }, [modelPendingRestart]);
  // 回合全部结束后确认态彻底清除：之后开始的新回合需要重新确认，不复用旧回执。
  useLayoutEffect(() => {
    if (!modelRestartNeedsConfirm(runningThreadCount)) setModelRestartArmed(false);
  }, [runningThreadCount]);
  // 保存与重启按钮的忙碌结算：恢复后把焦点交回本次触发的按钮，用户已移到别处时不抢占。
  useLayoutEffect(() => {
    const pending = modelFocus.current;
    if (!pending) return;
    if (modelSaving || modelRestarting) { modelFocus.current = { ...pending, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    modelFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.modelAction !== undefined;
    const trigger = pending.trigger === "save" ? modelSaveButton.current : modelRestartButton.current;
    const target = trigger !== null && !trigger.disabled ? trigger : null;
    if (!shouldFocusModelAction(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [modelSaving, modelRestarting]);

  const actionBusy = requesting || reconnecting || manualChecking;
  // 结算连接动作回执：等按钮真正进入禁用态，再在终态恢复后把焦点交回本次触发的
  // 按钮；该按钮因状态变化不再保留（如重连成功后按钮消失）时优先交给持续可用的
  // 自检按钮，否则交给动作区第一个其它可用按钮，用户已移到别处时不抢占。
  useLayoutEffect(() => {
    const pending = actionFocus.current;
    if (!pending) return;
    if (actionBusy) { actionFocus.current = { ...pending, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    actionFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.connectionAction !== undefined;
    const order: ConnectionAction[] = ["local", "model", "platform", "reconnect", "refresh", "manual"];
    const buttons = order.map(action => actionButtons.current.get(action))
      .filter((button): button is HTMLButtonElement => button !== undefined);
    const trigger = actionButtons.current.get(pending.trigger) ?? null;
    // 重连成功后自动重读连接检查会短暂禁用各检查按钮：优先落到持续可用的自检按钮。
    const manual = actionButtons.current.get("manual") ?? null;
    const fallback = (pending.fallbackOnly && manual !== null && !manual.disabled ? manual : null)
      ?? buttons.find(button => button !== trigger && !button.disabled) ?? null;
    const target = trigger !== null && !trigger.disabled && !pending.fallbackOnly ? trigger : fallback;
    if (!shouldFocusConnectionAction(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [actionBusy]);

  const loginBusy = Boolean(login && loginActive(login));
  const cliBusy = report?.cli.state === "checking" || report?.platform.state === "checking" || loginBusy;
  const modelCallsDisabled = connection?.modelBridge?.modelCallsDisabled === true;
  const rows: Array<{ target: ConnectionTarget; title: string; description: string; check: ConnectionCheck | undefined; action: string }> = [
    { target: "local", title: "本机 CLI", description: "检查可执行文件、协议与本地登录态，不访问平台", check: report?.cli, action: "检查本机" },
    { target: "model", title: "模型服务", description: modelServiceDescription({ modelCallsDisabled, check: report?.model }),
      check: report?.model, action: "测试模型" },
    { target: "platform", title: "BOSS 直聘账号", description: `本地认证信息：${AUTH_LABELS[report?.platform.authState ?? "unknown"] ?? "未检测"}；账号验证结果以标注时间为准`, check: report?.platform, action: "验证账号" },
  ];
  // 未连接的原因与本地自检明细；已连接或仍在首次启动时不显示。
  const notice = harnessUp ? null : connectionNoticeParts(connection);
  const startupDiagnosis = notice ? connection?.startupDiagnosis : undefined;
  const startupChecks = notice ? startupCheckRows(startupDiagnosis) : [];
  const reportMeta = startupReportMeta(startupDiagnosis);
  const protocolMismatch = startupProtocolMismatch(startupDiagnosis, PROTOCOL_VERSION);
  // 新的自检结论作废旧回执：迟到的写入结果不能显示在当前报告旁边。
  useEffect(() => { clipboard.reset(); }, [startupDiagnosis, notice?.headline, clipboard.reset]);
  const copyStartup = (): void => {
    if (!notice) return;
    void clipboard.copy(startupDiagnostics(notice, startupDiagnosis, reportMeta, protocolMismatch), "startup-diagnostics");
  };
  const hasCheckError = startupChecks.some(check => check.status === "error");
  const runManualCheck = (): void => {
    if (!window.boss?.runStartupCheck || manualChecking) return;
    actionFocus.current = { trigger: "manual", phase: "wait" };
    const run = ++manualRun.current;
    setManualChecking(true);
    // 结果到达时才记录本机时刻；失败与不可用同样算一次运行，旧时间不冒充新结果。
    const settle = (diagnosis: StartupDiagnosis): void => {
      if (!mounted.current || run !== manualRun.current) return;
      setManualDiagnosis(diagnosis);
      setManualCheckedAt(new Date());
    };
    void window.boss.runStartupCheck()
      .then(value => {
        // 主进程已按固定字段校验；渲染层再确认形状，畸形回执按无法识别处理。
        settle(startupDiagnosisOf(value) ?? { kind: "unavailable", reason: "invalid" });
      })
      .catch(() => { settle({ kind: "unavailable", reason: "spawn" }); })
      .finally(() => {
        if (mounted.current && run === manualRun.current) setManualChecking(false);
      });
  };
  const manualChecks = startupCheckRows(manualDiagnosis);
  const manualMeta = startupReportMeta(manualDiagnosis);
  const manualMismatch = startupProtocolMismatch(manualDiagnosis, PROTOCOL_VERSION);
  const manualUnavailable = startupUnavailableText(manualDiagnosis);
  const manualConclusion = startupConclusion(manualDiagnosis);
  const manualClock = manualCheckedAt ? formatLocalClock(manualCheckedAt) : "";
  useEffect(() => { clipboard.reset(); }, [manualDiagnosis, manualCheckedAt, clipboard.reset]);
  const copyManual = (): void => {
    if (!manualDiagnosis) return;
    const when = manualClock ? `（${manualClock}）` : "";
    const verdict = manualConclusion ? `：${manualConclusion}` : "";
    void clipboard.copy(startupDiagnostics(
      { headline: `手动运行的本地配置自检${when}${verdict}。`, diagnosis: manualUnavailable, recovery: "" },
      manualDiagnosis, manualMeta, manualMismatch,
    ), "manual-startup-diagnostics");
  };
  const canReconnect = !harnessUp && Boolean(window.boss) && connection?.state === "disconnected";
  const badge = <span className={`settings-badge${harnessUp ? " is-connected" : ""}`}><span className="settings-status-dot" />{harnessUp ? "运行中" : "未连接"}</span>;
  return <div className="connection-surface">
    <div className={`settings-row${notice ? " connection-check-row" : ""}`}><div className="settings-row-copy"><div className="settings-row-title">招聘 Harness</div><p className="settings-row-description">当前桌面进程提供的本机运行状态</p>
      {notice && <div className="connection-startup" role="status">
        <p className="connection-startup-headline">{notice.headline}</p>
        {reportMeta && <p className="settings-row-description">自检报告：{reportMeta}</p>}
        {protocolMismatch && <p className="settings-row-description connection-startup-warning" role="alert">{protocolMismatch}</p>}
        {notice.diagnosis && !hasCheckError && <p className="settings-row-description">{notice.diagnosis}</p>}
        {startupChecks.length > 0 && <ul className="connection-startup-checks" aria-label="本地配置自检结果">{startupChecks.map(check => <li key={check.key} className={`is-${check.status}`}>
          <span className="connection-startup-check-title">{check.title}</span><span className="connection-startup-check-status">{check.label}</span>
          <span>{check.text}<code>{check.code}</code></span>
        </li>)}</ul>}
        {notice.recovery && <p className="settings-row-description">{notice.recovery}</p>}
        <div className="connection-startup-actions">
          <button type="button" className="settings-button" onClick={copyStartup}>复制自检结果</button>
          {clipboard.feedback?.key === "startup-diagnostics" && <span className={`settings-about-copy${clipboard.feedback.ok ? "" : " is-error"}`} role="status">{clipboard.feedback.ok ? "自检结果已复制" : `复制失败：${clipboard.feedback.reason ?? "剪贴板不可用"}`}</span>}
        </div>
      </div>}
      {reconnectError && <p className="connection-login-status" role="alert">{reconnectError}</p>}
    </div>{notice ? <div className="connection-check-controls">{badge}
      {canReconnect && <button type="button" className="settings-button" data-connection-action="reconnect" ref={actionRef("reconnect")} disabled={reconnecting || modelSaving || modelRestarting} onClick={reconnect}>{reconnecting ? "正在重新连接" : "重新连接"}</button>}
    </div> : badge}</div>
    {rows.map(row => <div className="settings-row connection-check-row" key={row.target}>
      <div className="settings-row-copy"><div className="settings-row-title">{row.title}</div><p className="settings-row-description">{row.description}</p>
        {row.target === "local" && row.check?.browserSourcePolicy && <p className="settings-row-description">招聘 CLI 浏览器来源：{BROWSER_SOURCE_LABELS[row.check.browserSourcePolicy]}</p>}
        <p className="settings-row-description" role="status">{row.check?.summary ?? "尚未检测"}{row.check?.code ? `（${row.check.code}）` : ""}</p>
        {row.target === "model" && modelTestNotice({ stored: modelView?.stored === true, pendingRestart: modelPendingRestart, hasResult: row.check !== undefined }) && <p className="settings-row-description connection-startup-warning" role="status" data-model-test-pending>{MODEL_TEST_PENDING_RESTART_NOTE}</p>}
        {formatIsoClock(row.check?.checkedAt) && <p className="connection-check-time">检查于 {formatIsoClock(row.check?.checkedAt)}</p>}
        {row.target === "platform" && <>
          <div className="connection-account-notice" role="note"><strong>按你已有的账号身份登录</strong><p>求职者账号可使用职位检索；查看候选人需要招聘者身份。账号验证通过不代表具备招聘权限。</p>
            {login?.identity && login.identity !== "unknown" && <p>官方页面身份：{login.identity === "jobSeeker" ? "求职者" : "招聘者"}；功能权限以实际工具结果为准。</p>}
          </div>
          {login && login.state !== "idle" && login.summary !== row.check?.summary && <p className="connection-login-status" role="status">{login.summary}{login.code ? `（${login.code}）` : ""}</p>}
          {loginError && <p className="connection-login-status" role="alert">{loginError}</p>}
        </>}
      </div>
      <div className="connection-check-controls"><span className={`settings-badge${row.check?.state === "ready" ? " is-connected" : ""}`}>{row.target === "platform" && row.check?.state === "ready" ? "账号已验证" : row.check ? LABELS[row.check.state] : "尚未检测"}</span>
        <button type="button" className="settings-button" data-connection-action={row.target} ref={actionRef(row.target)} disabled={!harnessUp || requesting || row.check?.state === "disabled" || (row.target === "model" ? row.check?.state === "checking" : cliBusy)} onClick={() => { actionFocus.current = { trigger: row.target, phase: "wait" }; void fetchReport(row.target); }}>{row.action}</button>
        {row.target === "platform" && <button type="button" className="settings-button is-primary" disabled={!harnessUp || !onLogin || !window.boss?.platformLogin || (!loginBusy && cliBusy)} onClick={onLogin}>{loginBusy ? "返回会话继续登录" : "在会话中扫码登录"}</button>}
      </div>
    </div>)}
    <div className="settings-row connection-check-row">
      <div className="settings-row-copy">
        <div className="settings-row-title">模型配置</div>
        <p className="settings-row-description">在应用内选择线路并保存端点、模型与凭据。已保存的字段覆盖启动环境中的同名变量；保存后点「重启内核」生效，重启会中断进行中的回合。</p>
        {modelView && modelView.loadState === "valid" && <p className="settings-row-description" role="status">
          {modelView.stored ? (modelPendingRestart ? "应用内已保存模型配置，等待重启生效。" : "当前使用应用内已保存配置。") : "当前使用启动环境中的模型配置。"}
          {!modelView.encryptionAvailable && " 系统凭据加密不可用，无法保存凭据。"}
          {modelView.keyState === "unreadable" && " 已保存的凭据无法解密，请重新输入。"}
        </p>}
        {/* 读取失败不显示启动环境 / 凭据状态，也不提供会静默覆盖的保存表单：只说明现状与出路。 */}
        {modelView?.loadState === "unreadable" && <p className="settings-row-description connection-startup-warning" role="status" data-model-load-unreadable>模型配置读取失败，磁盘状态未知；已暂停使用与保存，不会覆盖原文件。请稍后重试或重新读取。</p>}
        {modelView?.loadState === "malformed" && <p className="settings-row-description connection-startup-warning" role="status" data-model-load-malformed>已保存的模型配置无效或包含不安全的端点，已拒绝使用且普通保存不会覆盖原文件；请重新输入端点与凭据后保存，或重置为默认配置。</p>}
        {modelView?.loadState === "future-version" && <p className="settings-row-description connection-startup-warning" role="status" data-model-load-future>模型配置由更高版本的应用写入，已拒绝使用且不会被普通保存覆盖；请升级应用，或重置为默认配置（会丢弃该文件，不含旧凭据）。</p>}
        {modelRecoveryPending && modelView?.loadState === "valid" && <p className="settings-row-description connection-startup-warning" role="status" data-model-recovery-pending>已恢复读取到有效的模型配置；内核仍以旧配置运行，重启内核或重新连接后新配置才生效。</p>}
        {modelLoading && !modelDraft && <p className="settings-row-description" role="status" data-model-loading>正在读取模型配置…</p>}
        {modelError && <p className="connection-check-error" role="alert">{modelError}<button type="button" className="settings-button" data-model-action="reload" ref={modelReloadButton} disabled={modelLoading} onClick={reloadModelSettings}>{modelLoading ? "正在读取" : "重新读取"}</button></p>}
        {modelNotice && <p className={`settings-policy-status${modelNoticeWarn ? " is-error" : ""}`} role="status">{modelNotice}</p>}
        {modelPendingRestart && <p className="settings-row-description connection-startup-warning" role="status" data-model-pending-restart>已保存的模型配置尚未生效；重启内核或重新连接后生效。</p>}
        {modelDirty && <p className="settings-policy-status" role="status" data-model-draft-dirty>有未保存的模型配置；关闭、切换分区、打开快捷键、登录、退出应用或关闭窗口前会先确认。</p>}
        {modelRestartArmed && modelRestartNeedsConfirm(runningThreadCount) && <p className="settings-row-description connection-startup-warning" role="status" data-model-restart-guard>有 {modelRestartRunningCount(runningThreadCount)} 个回合正在进行；确认重启会立即中断这些回合。</p>}
      </div>
      <div className="connection-check-controls">
        {(modelView?.loadState === "malformed" || modelView?.loadState === "future-version") && <button type="button" className={`settings-button${modelResetArmed ? " is-armed" : ""}`} data-model-action="reset" ref={modelResetButton} disabled={modelSaving || modelResetting || modelRestarting || reconnecting} onClick={resetModelSettings}>{modelResetting ? "正在重置" : modelResetArmed ? "确认重置模型配置？" : "重置模型配置"}</button>}
        {modelResetArmed && <button type="button" className="settings-button" data-model-reset-cancel onClick={cancelModelReset}>取消</button>}
        <button type="button" className={`settings-button${modelRestartArmed && modelRestartNeedsConfirm(runningThreadCount) ? " is-armed" : ""}`} data-model-action="restart" ref={modelRestartButton} disabled={modelRestarting || modelSaving || reconnecting || !window.boss?.saveModelSettings} onClick={restartModelKernel}>{modelRestarting ? "正在重启内核" : modelRestartArmed && modelRestartNeedsConfirm(runningThreadCount) ? modelRestartConfirmLabel(runningThreadCount) : "重启内核"}</button>
        {modelRestartArmed && modelRestartNeedsConfirm(runningThreadCount) && <button type="button" className="settings-button" data-model-restart-cancel onClick={cancelModelRestart}>取消</button>}
      </div>
    </div>
    {modelDraft && <div className="settings-model-form" role="group" aria-label="模型配置">
      <label className="settings-model-field"><span>线路</span>
        <select className="settings-select" ref={modelProviderSelect} value={modelDraft.provider} disabled={modelSaving} onChange={event => updateModelDraft({ provider: event.target.value as ModelProviderChoice })}>
          {MODEL_PROVIDERS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </label>
      {modelDraft.provider === "openai" && <>
        <label className="settings-model-field"><span>端点（可选）</span>
          <input className="settings-model-input" value={modelDraft.openai.baseUrl} disabled={modelSaving} placeholder="留空使用默认真实端点" onChange={event => updateModelRoute("openai", { baseUrl: event.target.value })} />
        </label>
        <label className="settings-model-field"><span>模型</span>
          <input className="settings-model-input" value={modelDraft.openai.model} disabled={modelSaving} placeholder="留空使用默认模型" onChange={event => updateModelRoute("openai", { model: event.target.value })} />
        </label>
        <label className="settings-model-field"><span>凭据</span>
          <input className="settings-model-input" type="password" autoComplete="off" value={modelKeys.openai} disabled={modelSaving} placeholder={modelView?.openai.apiKeySet ? "已保存，留空保持不变" : "未设置"} onChange={event => setModelKeys(previous => ({ ...previous, openai: event.target.value }))} />
        </label>
        {modelView?.openai.apiKeySet && <label className="settings-model-check"><input type="checkbox" checked={modelClear.openai} disabled={modelSaving} onChange={event => setModelClear(previous => ({ ...previous, openai: event.target.checked }))} />清除已保存的 OpenAI 凭据</label>}
      </>}
      {modelDraft.provider === "anthropic" && <>
        <label className="settings-model-field"><span>端点（可选）</span>
          <input className="settings-model-input" value={modelDraft.anthropic.baseUrl} disabled={modelSaving} placeholder="留空使用官方端点" onChange={event => updateModelRoute("anthropic", { baseUrl: event.target.value })} />
        </label>
        <label className="settings-model-field"><span>模型</span>
          <input className="settings-model-input" value={modelDraft.anthropic.model} disabled={modelSaving} placeholder="留空使用默认模型" onChange={event => updateModelRoute("anthropic", { model: event.target.value })} />
        </label>
        <label className="settings-model-field"><span>凭据</span>
          <input className="settings-model-input" type="password" autoComplete="off" value={modelKeys.anthropic} disabled={modelSaving} placeholder={modelView?.anthropic.apiKeySet ? "已保存，留空保持不变" : "未设置"} onChange={event => setModelKeys(previous => ({ ...previous, anthropic: event.target.value }))} />
        </label>
        {modelView?.anthropic.apiKeySet && <label className="settings-model-check"><input type="checkbox" checked={modelClear.anthropic} disabled={modelSaving} onChange={event => setModelClear(previous => ({ ...previous, anthropic: event.target.checked }))} />清除已保存的 Anthropic 凭据</label>}
      </>}
      {modelDraft.provider !== "none" && <label className="settings-model-field"><span>推理强度（可选）</span>
        <select className="settings-select" value={modelDraft.effort} disabled={modelSaving} onChange={event => updateModelDraft({ effort: event.target.value as ModelEffortChoice })}>
          {MODEL_EFFORTS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </label>}
      {modelDraft.provider === "inherit" && <p className="settings-model-note">线路按启动环境的默认线路解析；保存过的同线路端点、模型与凭据仍会覆盖环境中的同名配置，推理强度也以这里保存的值为准。如需让环境变量完全生效，请切到对应线路清空已保存字段或勾选清除凭据。</p>}
      {modelDraft.provider === "none" && <p className="settings-model-note">禁用后内核不发起模型请求，招聘 CLI 与只读工具仍可使用；旧会话需要具体线路才能继续回合。</p>}
      <div className="settings-model-actions">
        <button type="button" className="settings-button" data-model-action="save" ref={modelSaveButton} disabled={modelSaving || modelRestarting || reconnecting} onClick={saveModel}>{modelSaving ? "正在保存" : "保存模型配置"}</button>
      </div>
    </div>}
    {error && <p className="connection-check-error" role="alert">{error}<button type="button" className="settings-button" data-connection-action="refresh" ref={actionRef("refresh")} disabled={!harnessUp || requesting} onClick={() => { actionFocus.current = { trigger: "refresh", phase: "wait" }; void fetchReport(); }}>刷新结果</button></p>}
    <div className="settings-row connection-check-row">
      <div className="settings-row-copy">
        <div className="settings-row-title">本地配置自检</div>
        <p className="settings-row-description">随时核对模型配置、业务 CLI、浏览器来源、状态目录与运行参数；只读取本地配置，不调用模型、不运行招聘 CLI、不访问招聘平台。与启动失败时的自检使用同一解释器、工作目录与环境。</p>
        {(manualConclusion || manualClock) && <p className="settings-row-description" role="status">
          {[manualConclusion ? `自检结论：${manualConclusion}` : "", manualClock ? `运行于 ${manualClock}` : ""].filter(Boolean).join("；")}
        </p>}
        {manualMeta && <p className="settings-row-description">自检报告：{manualMeta}</p>}
        {manualMismatch && <p className="settings-row-description connection-startup-warning" role="alert">{manualMismatch}</p>}
        {manualUnavailable && <p className="settings-row-description" role="status">{manualUnavailable}</p>}
        {manualChecks.length > 0 && <ul className="connection-startup-checks" aria-label="手动运行的本地配置自检结果">{manualChecks.map(check => <li key={`manual-${check.key}`} className={`is-${check.status}`}>
          <span className="connection-startup-check-title">{check.title}</span><span className="connection-startup-check-status">{check.label}</span>
          <span>{check.text}<code>{check.code}</code></span>
        </li>)}</ul>}
        {clipboard.feedback?.key === "manual-startup-diagnostics" && <span className={`settings-about-copy${clipboard.feedback.ok ? "" : " is-error"}`} role="status">{clipboard.feedback.ok ? "自检结果已复制" : `复制失败：${clipboard.feedback.reason ?? "剪贴板不可用"}`}</span>}
      </div>
      <div className="connection-check-controls">
        <button type="button" className="settings-button" data-connection-action="manual" ref={actionRef("manual")} disabled={manualChecking || !window.boss?.runStartupCheck} onClick={runManualCheck}>{manualChecking ? "正在运行自检" : "运行自检"}</button>
        {manualDiagnosis && <button type="button" className="settings-button" disabled={manualChecking} onClick={copyManual}>复制结果</button>}
      </div>
    </div>
    <div className="settings-note"><div><h3>连接检查</h3><p>“测试模型”会向当前供应商发送一条小请求，可能产生费用。“验证账号”只读取登录账号信息，不发送消息。</p><p>检查结果仅代表标注时间的响应。新建会话默认只读，重启与分支继续保留此限制。</p><p>更改模型配置并保存后，点「重启内核」生效。配置方式见 <code>docs/USER_GUIDE.md</code> 的「模型配置来源」。</p></div></div>
  </div>;
}
