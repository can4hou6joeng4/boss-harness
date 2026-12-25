import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import { ModalSurface } from "./ModalSurface";
import "../styles/context-panel-surface.css";
import { WorkspaceInstructionsEditor } from "./WorkspaceInstructionsEditor";
import type { ContextPanelState } from "../data/useContextPanel";
import type { AutoCompactionController } from "../data/useAutoCompaction";
import type { WorkspaceInstructionsState } from "@boss-harness/protocol";
import { contextBreakdown } from "../data/contextBreakdown";
import { keepTargetReachesLimit } from "../data/compactionSettings";
import { capabilitySourceLabel } from "../data/cockpitData";
import { shouldFocusContextPanelAction } from "../data/contextPanelFocus";
import type { ContextPanelAction } from "../data/contextPanelFocus";
import { instructionsReopenTarget, shouldFocusInstructionsEntry } from "../data/instructionsFocus";
import "../styles/context-panel.css";

export interface ContextPanelProps {
  isOpen: boolean;
  onClose: () => void;
  threadId: string | null;
  title: string;
  connected: boolean;
  busy: boolean;
  state: ContextPanelState;
  onKeepRecentChange: (value: string) => void;
  onRefresh: () => void;
  onPlan: () => void;
  onStart: () => void;
  onCancel: () => void;
  autoCompaction: AutoCompactionController;
  /** 内核声明 workspaceInstructionsEdit 时显示查看/保存入口。 */
  workspaceEditor?: boolean;
}
const number = formatCount;
/** 与用量弹窗 `USAGE_JOB_REASONS` 共用同一套触发原因文案，避免同一原因在两处说法不同。 */
const COMPACTION_REASONS: Record<string, string> = {
  threshold: "触达阈值", budget: "预算不足", overflow: "上下文溢出",
};
const usage = (value: Record<string, unknown> | null | undefined) => value ? Object.entries(value)
  .filter(([key, amount]) => typeof amount === "number" && /token|request|cost/i.test(key))
  .map(([key, amount]) => `${key}: ${typeof amount === "number" ? number(amount) : amount}`).join(" · ") || "服务返回了用量记录，未提供可展示的 token 数" : "暂无用量记录";
const workspaceInstructionsText = (value: WorkspaceInstructionsState) => {
  switch (value.status) {
    case "loaded": return `${value.path} · 已加载${value.bytes === null ? "" : `（${number(value.bytes)} 字节）`}`;
    case "empty": return `${value.path} · 文件为空，未注入`;
    case "too_large": return `${value.path} · 超过 ${number(value.limitBytes)} 字节上限，已忽略`;
    case "unreadable": return `${value.path} · 无法读取（需普通 UTF-8 文件且不是符号链接），已忽略`;
  }
};
export function ContextPanel(props: ContextPanelProps) {
  // Hooks 必须在提前返回之前执行；关闭面板时收起编辑器，避免下次打开直接进入编辑态。
  const [editingInstructions, setEditingInstructions] = useState(false);
  const [instructionsDirty, setInstructionsDirty] = useState(false);
  const [instructionsSaving, setInstructionsSaving] = useState(false);
  const [savingCloseBlocked, setSavingCloseBlocked] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  /** 关闭内联编辑器回执：入口按钮重新出现且可用后把焦点交回该按钮。 */
  const instructionsCloseFocus = useRef(false);
  const instructionsEditButton = useRef<HTMLButtonElement | null>(null);
  const closeEditor = useCallback(() => { instructionsCloseFocus.current = true; setEditingInstructions(false); setInstructionsDirty(false); setInstructionsSaving(false); setSavingCloseBlocked(false); setConfirmClose(false); }, []);
  const reportInstructionsDirty = useCallback((dirty: boolean) => {
    setInstructionsDirty(dirty);
    if (!dirty) setConfirmClose(false);
  }, []);
  const reportInstructionsSaving = useCallback((saving: boolean) => {
    setInstructionsSaving(saving);
    if (!saving) setSavingCloseBlocked(false);
  }, []);
  useEffect(() => { if (!props.isOpen) { setEditingInstructions(false); setInstructionsDirty(false); setInstructionsSaving(false); setSavingCloseBlocked(false); setConfirmClose(false); } }, [props.isOpen]);
  /** 面板动作回执：动作期间按钮禁用或整块替换，结束后把焦点交回相关按钮。 */
  const actionFocus = useRef<{ trigger: ContextPanelAction; phase: "wait" | "loading" } | null>(null);
  const actionButtons = useRef(new Map<ContextPanelAction, HTMLButtonElement>());
  const actionRef = (action: ContextPanelAction) => (button: HTMLButtonElement | null) => {
    if (button) actionButtons.current.set(action, button);
    else actionButtons.current.delete(action);
  };
  const actionBusy = props.state.reading || props.state.planning || props.state.starting || props.state.cancelInFlight;
  useLayoutEffect(() => {
    const pending = actionFocus.current;
    if (!pending) return;
    if (!props.isOpen) { actionFocus.current = null; return; }
    if (actionBusy) { actionFocus.current = { ...pending, phase: "loading" }; return; }
    if (pending.phase !== "loading") return;
    actionFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.contextPanelAction !== undefined;
    // 开始压缩后计划区被任务区替换、取消压缩后任务结束：原按钮不在了，
    // 按安全顺序回退到仍可用的读取动作（核对摘要状态 → 刷新预算 → 计划）。
    const fallbackOrder: ContextPanelAction[] = ["recheck", "refresh", "plan", "start", "cancel"];
    const trigger = actionButtons.current.get(pending.trigger) ?? null;
    const fallback = fallbackOrder.map(action => actionButtons.current.get(action))
      .find(button => button !== undefined && button !== trigger && !button.disabled) ?? null;
    const target = trigger !== null && !trigger.disabled ? trigger : fallback;
    if (!shouldFocusContextPanelAction(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [actionBusy, props.isOpen]);
  useLayoutEffect(() => {
    if (editingInstructions || !instructionsCloseFocus.current) return;
    if (!props.isOpen) { instructionsCloseFocus.current = false; return; }
    instructionsCloseFocus.current = false;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.instructionsEdit !== undefined;
    // 编辑入口重新出现且可用时交回；入口不可用（断连或能力声明消失）时回退到仍可用的「刷新预算」。
    const entry = instructionsEditButton.current;
    const fallback = actionButtons.current.get("refresh") ?? null;
    const plan = instructionsReopenTarget(entry !== null && !entry.disabled, fallback !== null && !fallback.disabled);
    const target = plan === "entry" ? entry : plan === "fallback" ? fallback : null;
    // 关闭后焦点退回页面根部或仍在该入口时接管；用户已移到别处时不抢占。
    if (!shouldFocusInstructionsEntry(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [editingInstructions, props.isOpen]);
  if (!props.isOpen) return null;
  const { state, connected, busy } = props, budget = state.budget, job = state.job, plan = state.plan, auto = props.autoCompaction;
  const activeJob = job?.status === "running" && state.lifecycleActive !== false && !state.lifecycleReleased;
  const blocked = !connected || !props.threadId || busy || state.starting || Boolean(state.unknownStart) || state.lifecycleActive === true || activeJob || budget?.requestSource === "active";
  const noSummaryProvider = budget?.summaryAvailable === undefined
    ? budget?.provider === "none"
    : !budget.summaryAvailable;
  const keep = Number(state.keepRecentTokens), keepValid = Number.isSafeInteger(keep) && keep > 0;
  const autoKeep = Number(auto.draft.keepRecentTokens);
  const status = job ? job.status === "running" && state.lifecycleActive === false ? "内核已不再保留此任务，状态已过期" : { running: state.cancelRequested ? "已请求取消，等待收尾" : "正在压缩", completed: "压缩已完成", failed: "压缩失败", cancelled: "压缩已取消" }[job.status] : "";
  const percentage = budget && budget.inputBudget > 0 ? Math.max(0, Math.min(100, budget.estimatedInputTokens / budget.inputBudget * 100)) : 0;
  const composition = budget ? contextBreakdown(budget.breakdown) : null;
  const requestClose = () => {
    // 保存在途时写入已经发出，关闭面板会让「丢弃」与随后落盘互相矛盾。
    if (editingInstructions && instructionsSaving) { setSavingCloseBlocked(true); return; }
    // 编辑器里的修改还没保存时，第一次关闭只提示，避免整块收起时静默丢稿。
    if (editingInstructions && instructionsDirty && !confirmClose) { setConfirmClose(true); return; }
    props.onClose();
  };
  return <ModalSurface title="会话上下文" onClose={requestClose} className="context-panel context-panel-surface">
    <div className="context-panel-body">
      <div className="context-panel-owner"><strong>{props.title || "当前会话"}</strong><code>{props.threadId ?? "请选择本机内核会话"}</code></div>
      <p className="context-panel-note">预算来自打开此面板时的目标会话；不包含尚未发送的草稿。查看和生成计划不会调用模型或执行工具。</p>
      {!connected && <p className="context-panel-warning" role="status">本地内核未连接。以下预算、工作区说明与任务信息均为上次读取结果，可能已过期；重连后重新读取并核对。</p>}
      <section className="context-panel-section" aria-labelledby="context-budget-heading">
        <div className="context-panel-section-heading"><h3 id="context-budget-heading">当前预算</h3><button type="button" className="secondary-button" ref={actionRef("refresh")} data-context-panel-action="refresh" onClick={() => { actionFocus.current = { trigger: "refresh", phase: "wait" }; props.onRefresh(); }} disabled={!connected || state.reading}>{state.reading ? "正在读取…" : "刷新预算"}</button></div>
        {budget ? <>
          <p className="context-panel-source">{budget.requestSource === "active" ? "运行中已准备请求" : budget.requestSource === "preview" ? "请求预览" : "空闲会话的当前配置"} · {budget.provider} / {budget.model}</p>
          {budget.workspaceInstructions && <p className={"context-panel-note context-panel-instructions" + (budget.workspaceInstructions.status === "loaded" || budget.workspaceInstructions.status === "empty" ? "" : " issue")}>工作区说明：{workspaceInstructionsText(budget.workspaceInstructions)}</p>}
          {props.workspaceEditor && !editingInstructions && <p className="context-panel-note"><button type="button" className="secondary-button" ref={instructionsEditButton} onClick={() => setEditingInstructions(true)} disabled={!connected}>{budget.workspaceInstructions ? "编辑工作区说明…" : "添加工作区说明…"}</button></p>}
          {budget.systemPromptInfo && <p className="context-panel-note">系统提示：{number(budget.systemPromptInfo.bytes)} 字节{budget.systemPromptInfo.sections?.length ? ` · ${budget.systemPromptInfo.sections.map(section => `${section.title} ${number(section.bytes)}`).join(" · ")}` : ""}</p>}
          <div className="context-panel-budget"><strong>{budget.inputBudget > 0 ? <>{number(budget.estimatedInputTokens)}<small> / {number(budget.inputBudget)} 输入 token</small></> : "无可用输入预算"}</strong><span>{budget.withinBudget ? "预算内" : "预算不足"}</span></div>
          <div className="context-panel-meter" role="meter" aria-label="估算输入占预算比例" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percentage} aria-valuetext={budget.inputBudget > 0 ? `${Math.round(percentage)}%` : "没有可用输入预算"}><i style={{ width: `${percentage}%` }} /></div>
          {composition && <div className="context-panel-breakdown" aria-label="输入构成（估算）">
            <div className="context-panel-breakdown-bar" role="img" aria-label={composition.parts.map(part => `${part.label} ${part.share}%`).join("，")}>{composition.parts.map(part => part.tokens > 0 && <i key={part.key} className={"breakdown-" + part.key} style={{ width: `${part.tokens / composition.total * 100}%` }} />)}</div>
            <dl className="context-panel-breakdown-list">{composition.parts.map(part => <div key={part.key}><dt><i className={"breakdown-" + part.key} aria-hidden="true" />{part.label}</dt><dd>{number(part.tokens)}</dd></div>)}</dl>
            <p className="context-panel-note">{composition.calibrated ? "构成来自历史用量校准：基线是 provider 上报的输入 token，已包含系统提示、工具定义与历史消息，无法再拆分。" : ""}各项为估算 token，合计 {number(composition.total)}，不是账单。</p>
          </div>}
          <dl className="context-panel-facts"><div><dt>上下文容量</dt><dd>{number(budget.contextWindow)}</dd></div><div><dt>输出预留</dt><dd>{number(budget.outputReserve)}</dd></div><div><dt>消息数</dt><dd>{number(budget.messageCount)}</dd></div><div><dt>容量来源</dt><dd>{budget.capabilitySource ? capabilitySourceLabel(budget.capabilitySource) : "未提供"}{budget.capacityIsEstimate ? "（估算）" : ""}</dd></div></dl>
          <p className="context-panel-note">输入为估算值，不是账单。估算方式：{budget.estimateMethod}；{budget.usageApplied ? "使用历史用量基线校准" : "未应用历史用量校准"}。</p>
          <details><summary>模型用量与检查点</summary><dl className="context-panel-detail"><dt>最近业务用量</dt><dd>{usage(budget.usage)}</dd><dt>最近摘要用量</dt><dd>{usage(budget.summaryUsage)}</dd><dt>摘要检查点</dt><dd>{budget.checkpoint ? `已保留 · 截止回合 ${String(budget.checkpoint.throughTurnId ?? "未知")}` : typeof budget.checkpointIssue === "string" && budget.checkpointIssue ? `最近摘要已失效：${budget.checkpointIssue}；完整原文已重新进入模型上下文` : "尚无摘要检查点"}</dd>{budget.branchSummaryIssueCount ? <><dt>分支摘要</dt><dd>{number(budget.branchSummaryIssueCount)} 条未生效：{(budget.branchSummaryIssues ?? []).slice(0, 3).map(issue => issue.reason).join("；") || "原因未提供"}；不会进入模型上下文</dd></> : null}{budget.checkpoint?.summaryProvider && <><dt>检查点模型</dt><dd>{String(budget.checkpoint.summaryProvider)} / {String(budget.checkpoint.summaryModel ?? "未知")}</dd><dt>检查点推理档位</dt><dd>{String(budget.checkpoint.summaryEffort ?? "服务默认")}</dd></>}</dl><p className="context-panel-note">历史用量不等于压缩后的精确输入用量。原始历史保留；摘要用于后续模型上下文。</p></details>
        </> : <p className="context-panel-note">{state.reading ? "正在读取当前会话预算…" : "尚未读取预算，可连接内核后刷新。"}</p>}
        {confirmClose && editingInstructions && instructionsDirty && <p className="context-panel-warning" role="alert">有未保存的工作区说明修改；再次关闭将丢弃。</p>}
        {savingCloseBlocked && editingInstructions && instructionsSaving && <p className="context-panel-warning" role="alert">正在保存工作区说明；完成前不能关闭面板。</p>}
        {/* 断连会暂时清空能力声明；编辑器已打开时保持挂载，草稿才不会随重连丢失。 */}
        {(props.workspaceEditor || editingInstructions) && <WorkspaceInstructionsEditor open={editingInstructions} autoFocus connected={connected} onClose={closeEditor} onSaved={props.onRefresh} onDirtyChange={reportInstructionsDirty} onSavingChange={reportInstructionsSaving} />}
      </section>
      <section className="context-panel-section" aria-labelledby="context-auto-heading">
        <h3 id="context-auto-heading">下一回合自动压缩</h3>
        <p className="context-panel-source">内核默认：{auto.defaults ? `${auto.defaults.enabled ? "开启" : "关闭"} · 达到预算 ${auto.defaults.triggerPercent}% 时摘要 · 保留最近 ${number(auto.defaults.keepRecentTokens)} token` : auto.reading ? "正在读取…" : "尚未读取"}</p>
        {auto.defaults && <p className="context-panel-note">摘要线路：{auto.defaults.provider ?? "当前会话线路"} / {auto.defaults.model ?? "当前模型"}；推理档位：{auto.defaults.effort ?? "服务默认"}。覆盖值不改变摘要线路。</p>}
        <div className="context-panel-auto-fields">
          <label className="context-panel-check"><input type="checkbox" checked={auto.draft.enabled} disabled={!connected || !props.threadId} onChange={event => auto.setEnabled(event.target.checked)} /> 启用自动压缩</label>
          <label htmlFor="context-auto-trigger">触发阈值（%）<input id="context-auto-trigger" inputMode="numeric" type="number" min="1" max="100" step="1" value={auto.draft.triggerPercent} disabled={!connected || !props.threadId} onChange={event => auto.setTriggerPercent(event.target.value)} /></label>
          <label htmlFor="context-auto-keep">近期保留目标（估算 token）<input id="context-auto-keep" inputMode="numeric" type="number" min="1" max="1000000" step="1" value={auto.draft.keepRecentTokens} disabled={!connected || !props.threadId} onChange={event => auto.setKeepRecentTokens(event.target.value)} /></label>
        </div>
        {budget && keepTargetReachesLimit(autoKeep, budget.inputBudget) && <p className="context-panel-warning" role="status">近期保留目标不低于当前输入预算（估算 {number(budget.inputBudget)} token）：压缩后仍可能超出预算，达到阈值时通常没有更早的可压缩内容。请调低保留目标。</p>}
        <div className="context-panel-auto-actions">
          <button type="button" className="secondary-button" onClick={auto.apply} disabled={!connected || !props.threadId || !auto.valid || auto.reading}>应用到下一回合</button>
          {auto.active && <button type="button" className="secondary-button" onClick={auto.clear}>清除覆盖</button>}
        </div>
        {auto.active && <p className="context-panel-warning" role="status">已应用：下一条发送（直接发送或排到后续回合）使用{auto.active.enabled ? "开启" : "关闭"}、阈值 {auto.active.triggerPercent}%、保留 {number(auto.active.keepRecentTokens)} token；发送后自动恢复默认。转向与续接消息不使用该覆盖。</p>}
        {auto.error && <p className="context-panel-warning" role="alert">{auto.error}</p>}
        <p className="context-panel-note">覆盖只影响本会话下一次直接发送或后续回合排队消息，不修改会话或启动配置；发送失败或回执未知时也不会自动重发。</p>
      </section>
      <section className="context-panel-section" aria-labelledby="context-plan-heading">
        <h3 id="context-plan-heading">手动压缩</h3>
        {busy && <p className="context-panel-warning" role="status">会话正在运行，只能查看当前预算。请等待回合结束后生成计划。</p>}
        {state.lifecycleActive === true && !job && !state.starting && !state.unknownStart && !state.error && <p className="context-panel-note">该会话有本面板之外发起的摘要任务正在进行（通常是分支摘要）；完成或取消前不能开始手动压缩。可在分支切换面板查看或取消。</p>}
        <div className="context-panel-plan-input"><label htmlFor="context-keep-recent">近期保留目标（估算 token）<input id="context-keep-recent" inputMode="numeric" type="number" min="1" step="1" value={state.keepRecentTokens} disabled={blocked || state.planning} onChange={event => props.onKeepRecentChange(event.target.value)} /></label><button type="button" className="secondary-button" ref={actionRef("plan")} data-context-panel-action="plan" onClick={() => { actionFocus.current = { trigger: "plan", phase: "wait" }; props.onPlan(); }} disabled={blocked || state.planning || !keepValid || !budget}>{state.planning ? "正在规划…" : "生成整理计划"}</button></div>
        {budget && keepValid && keepTargetReachesLimit(keep, budget.inputBudget) && <p className="context-panel-warning" role="status">该保留目标不低于当前输入预算（估算 {number(budget.inputBudget)} token）：生成计划时可能提示没有可压缩内容。</p>}
        <p className="context-panel-note">只整理已完成回合，近期完整回合会保留。目标不是精确裁剪；摘要可能遗漏细节，不保证语义无损。</p>
        {noSummaryProvider && <p className="context-panel-warning" role="status">当前没有可用的摘要模型。仍可查看整理计划，但无法开始压缩。</p>}
        {plan && <div className="context-panel-plan" aria-label="整理计划"><dl className="context-panel-detail"><dt>整理范围</dt><dd>{number(plan.sourceItemCount)} 条历史条目 · 截止回合 <code>{plan.throughTurnId}</code></dd><dt>条目边界</dt><dd><code>{plan.firstItemId}</code> 至 <code>{plan.lastItemId}</code></dd><dt>保留范围</dt><dd>{number(plan.retainedItemCount)} 条 · {number(plan.retainedTurnIds.length)} 个完整回合 · 估算 {number(plan.estimatedRetainedTokens)} token</dd><dt>首个保留条目</dt><dd><code>{plan.firstKeptItemId ?? "无"}</code></dd><dt>来源校验</dt><dd><code>{plan.sourceDigest}</code></dd></dl><p className="context-panel-note">{plan.retentionUsageApplied
          ? `估算已使用 ${number(plan.retentionUsageAnchorCount ?? 0)} 个匹配的历史用量锚点校准；未覆盖消息仍按字符估算。`
          : "估算按字符长度与消息开销计算；没有可用的匹配用量区间。"}</p><p className="context-panel-warning">开始后会新增摘要模型用量，可能分多次请求；不会执行招聘工具。将使用本次计划的固定回合边界和来源校验，来源变化时不会自动重试。</p><button type="button" className="solid-button" ref={actionRef("start")} data-context-panel-action="start" onClick={() => { actionFocus.current = { trigger: "start", phase: "wait" }; props.onStart(); }} disabled={blocked || noSummaryProvider}>开始压缩</button></div>}
        {state.starting && <p role="status" className="context-panel-note">正在请求开始压缩，等待任务回执…</p>}
        {state.unknownStart && !state.starting && <div className="context-panel-warning" role="status"><strong>开始结果待核对</strong><p>尚未找到与本次来源相符的新任务。不会重复开始；若内核已重启或记录已淘汰，本次结果无法恢复。可继续查看原会话或新建会话。</p><code>{state.unknownStart.sourceDigest}</code></div>}
      </section>
      {job && <section className="context-panel-section" aria-labelledby="context-job-heading"><div className="context-panel-section-heading"><h3 id="context-job-heading">{job.reason ? "自动摘要" : "手动摘要"}</h3><span role="status">{status}</span></div><dl className="context-panel-detail"><dt>任务</dt><dd><code>{job.jobId}</code></dd><dt>所属会话</dt><dd><code>{job.threadId}</code></dd>{job.summaryProvider && <><dt>摘要模型</dt><dd>{job.summaryProvider} / {job.summaryModel ?? "未知"}</dd><dt>推理档位</dt><dd>{job.summaryEffort ?? "服务默认"}</dd></>}{job.reason && <><dt>触发原因</dt><dd>{COMPACTION_REASONS[job.reason] ?? job.reason}{job.turnId ? ` · 回合 ${job.turnId}` : ""}</dd></>}<dt>模型请求</dt><dd>{number(job.modelRequestCount ?? 0)} 次</dd>{job.totalCharacters !== undefined && <><dt>来源处理进度</dt><dd>{number(job.processedCharacters ?? 0)} / {number(job.totalCharacters)} 字符（不代表任务完成）</dd></>}</dl>{job.message && <p className={job.status === "failed" ? "context-panel-warning" : "context-panel-note"}>{job.message}{job.code ? `（${job.code}）` : ""}</p>}{state.lifecycleActive === true && job.status !== "running" && <p className="context-panel-note" role="status">已收到终态，仍在等待任务资源收尾。完成后才能再次生成摘要。</p>}{job.status === "running" && !job.reason && state.lifecycleActive !== false && <button type="button" className="secondary-button" ref={actionRef("cancel")} data-context-panel-action="cancel" disabled={!connected || state.cancelInFlight || Boolean(state.unavailableJob)} onClick={() => { actionFocus.current = { trigger: "cancel", phase: "wait" }; props.onCancel(); }}>{state.cancelInFlight ? "正在请求取消…" : state.cancelRequested ? "再次请求取消" : "取消压缩"}</button>}{job.status === "running" && job.reason && <p className="context-panel-note">自动摘要仍在处理，当前面板只跟踪进度，不提供取消。</p>}</section>}
      {(job || state.unknownStart) && <button type="button" className="secondary-button" ref={actionRef("recheck")} data-context-panel-action="recheck" onClick={() => { actionFocus.current = { trigger: "recheck", phase: "wait" }; props.onRefresh(); }} disabled={!connected || state.reading}>核对摘要状态</button>}
      {budget && budget.compactionJob === undefined && <p className="context-panel-note">当前内核未提供摘要任务发现信息。已知任务可以核对；未知开始结果无法自动关联。</p>}
      {state.startRejection && <p className="context-panel-warning" role="alert">{state.startRejection}</p>}
      {state.error && <p className="context-panel-warning" role="alert">{state.error}</p>}
      <p className="context-panel-note">关闭面板不会取消摘要。压缩完成后会刷新预算；若仍不足，请减少后续输入、调整保留目标或新建会话。</p>
    </div>
  </ModalSurface>;
}
