import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { PROTOCOL_VERSION, type ConnectionCheck, type ConnectionReport, type ConnectionTarget, type PlatformLoginStatus, type StartupDiagnosis } from "@boss-harness/protocol";
import { harnessErrorText, connectionReport, harnessStatus, reconnectHarness } from "../data/harnessBridge";
import { shouldFocusConnectionAction, type ConnectionAction } from "../data/connectionActionFocus";
import { connectionNoticeParts, connectionViewOf, mergeConnectionView, startupCheckRows, startupConclusion,
  startupDiagnostics, startupDiagnosisOf, startupProtocolMismatch, startupReportMeta, startupUnavailableText,
  type ConnectionView } from "../data/connectionNotice";
import { modelServiceDescription } from "../data/connectionReport";
import { useClipboardCopy } from "../data/clipboardCopy";
import { loginActive, loginSettled, platformLoginStatusOf } from "../data/platformLoginState";
import { formatIsoClock, formatLocalClock } from "../data/timeFormat";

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
};

export function ConnectionSettings({ harnessUp, onLogin }: { harnessUp: boolean; onLogin?: () => void }): JSX.Element {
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
    actionFocus.current = { trigger: "reconnect", phase: "wait" };
    setReconnecting(true); setReconnectError("");
    void reconnectHarness().then(status => {
      if (!mounted.current) return;
      // 重连成功后「重新连接」会随连接状态消失：结算时只把焦点交给动作区其它按钮。
      if (status.running && actionFocus.current?.trigger === "reconnect") {
        actionFocus.current = { trigger: "reconnect", phase: actionFocus.current.phase, fallbackOnly: true };
      }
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
  return <>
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
      {canReconnect && <button type="button" className="settings-button" data-connection-action="reconnect" ref={actionRef("reconnect")} disabled={reconnecting} onClick={reconnect}>{reconnecting ? "正在重新连接" : "重新连接"}</button>}
    </div> : badge}</div>
    {rows.map(row => <div className="settings-row connection-check-row" key={row.target}>
      <div className="settings-row-copy"><div className="settings-row-title">{row.title}</div><p className="settings-row-description">{row.description}</p>
        {row.target === "local" && row.check?.browserSourcePolicy && <p className="settings-row-description">招聘 CLI 浏览器来源：{BROWSER_SOURCE_LABELS[row.check.browserSourcePolicy]}</p>}
        <p className="settings-row-description" role="status">{row.check?.summary ?? "尚未检测"}{row.check?.code ? `（${row.check.code}）` : ""}</p>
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
    <div className="settings-note"><div><h3>连接检查</h3><p>“测试模型”会向当前供应商发送一条小请求，可能产生费用。“验证账号”只读取登录账号信息，不发送消息。</p><p>检查结果仅代表标注时间的响应。新建会话默认只读，重启与分支继续保留此限制。</p><p>更改模型配置后重新启动应用。配置方式见 <code>docs/USER_GUIDE.md</code> 的「模型配置来源」。</p></div></div>
  </>;
}
