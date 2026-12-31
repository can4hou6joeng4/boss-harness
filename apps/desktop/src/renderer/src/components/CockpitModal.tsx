import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { PendingApproval, RuntimeResourceOwner, RuntimeResourcesReadResponse } from "@boss-harness/protocol";
import { ModalSurface } from "./ModalSurface";
import { configuredModels, harnessErrorText, listPendingApprovals, listQueue, listTools, readConfig, readRuntimeResources, readTaskStatus } from "../data/harnessBridge";
import { parseTaskRead, taskCheckErrorText, taskCheckLines, taskLocatorForOwner, taskPhaseLabel, taskPhaseStatusLabel, type TaskCheckState } from "../data/taskCheck";
import { approvalRemainingText, approvalUrgency } from "../data/pendingApprovals";
import { compactionSourceLabel } from "../data/compactionSettings";
import { cockpitTabId, cockpitTabIndexForKey, cockpitTabPanelId, type CockpitTab } from "../data/cockpitTabs";
import { readCockpitTab, rememberCockpitTab } from "../data/cockpitTabPreference";
import { formatLocalClock } from "../data/timeFormat";
import { formatCount } from "@boss-harness/shared";
import { toolAnnotationHints } from "../data/toolCatalog";
import { useLocalNow } from "../data/useLocalNow";
import { shouldFocusCockpitRefresh } from "../data/cockpitRefreshFocus";
import { shouldFocusTaskCheck } from "../data/cockpitTaskCheckFocus";
import {
  approvalPolicyLabel,
  capabilitySourceLabel,
  compactionSummary,
  durationText,
  modelCallsLabel,
  ownerKindLabel,
  ownerStateLabel,
  queueSummaryText,
  readCockpitConfig,
  readCockpitModels,
  readCockpitQueue,
  readCockpitResources,
  readCockpitTools,
  shortId,
  shouldRefreshCockpit,
  steeringModeLabel,
  type CockpitConfig,
  type CockpitModel,
  type CockpitQueue,
  type CockpitTool,
} from "../data/cockpitData";
import "../styles/cockpit.css";

export interface CockpitModalProps {
  isOpen: boolean;
  onClose: () => void;
  harnessUp: boolean;
  /** 当前会话；首页、预览或无活动会话时为 null。 */
  threadId: string | null;
  /** 当前会话标题；与 threadId 一起标明队列等会话级事实的归属。 */
  threadTitle?: string;
}

const TABS: { key: CockpitTab; label: string }[] = [
  { key: "overview", label: "概览" },
  { key: "turns", label: "回合" },
  { key: "approvals", label: "审批" },
  { key: "catalog", label: "工具与模型" },
];

const APPROVAL_LIMIT = 100;
const REFRESH_DEBOUNCE_MS = 350;
interface CockpitSnapshot {
  config?: CockpitConfig;
  resources?: RuntimeResourcesReadResponse;
  approvals?: PendingApproval[];
  /** 内核是否还有待审批未返回；旧内核缺省。 */
  approvalsTruncated?: boolean;
  /** 内核按全部待审批统计的总数；旧内核缺省。 */
  approvalsTotal?: number;
  tools?: CockpitTool[];
  models?: CockpitModel[];
  queue?: CockpitQueue;
}

type CockpitErrors = Partial<Record<keyof CockpitSnapshot, string>>;

/** 计数与用量、技能字节数共用 `formatCount`；非有限数按未提供处理，不把 `NaN` 或 `Infinity` 画进面板。 */
function numberText(value: number | undefined, suffix = ""): string {
  if (value === undefined) return "未提供";
  const text = formatCount(value);
  return text ? `${text}${suffix}` : "未提供";
}

/** 必有的计数字段；非有限数不回退成「未提供」，只留空，避免把 `NaN` 画进标题。 */
function countText(value: number): string {
  return formatCount(value);
}

function toolAccessLabel(tool: CockpitTool): string {
  if (tool.name === "boss_hr_resume") return "敏感查看";
  if (tool.requiresApproval) return "需审批操作";
  return tool.readOnly ? "只读" : "写操作";
}

function Fact({ label, value }: { label: string; value: string }) {
  return <div className="cockpit-fact"><span className="cockpit-fact-label">{label}</span><span className="cockpit-fact-value">{value}</span></div>;
}

function SourceError({ label, error }: { label: string; error?: string }) {
  return error ? <p className="cockpit-error" role="status">{label}读取失败：{error}</p> : null;
}

function OwnerRow({ owner, elapsedSeconds, check, onCheck }: {
  owner: RuntimeResourceOwner;
  /** 自本机收到运行资源快照以来的经过秒数；面板打开期间随本地时钟推进。 */
  elapsedSeconds: number;
  check?: TaskCheckState;
  onCheck: () => void;
}) {
  /** 逐任务核对回执：核对期间按钮禁用，结束后把焦点交回该按钮。 */
  const checkFocus = useRef<"wait" | "loading" | null>(null);
  const checkButton = useRef<HTMLButtonElement>(null);
  const checking = check?.loading === true;
  useLayoutEffect(() => {
    const pending = checkFocus.current;
    if (!pending) return;
    if (checking) { checkFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    checkFocus.current = null;
    const active = document.activeElement;
    const button = checkButton.current;
    const onTrigger = active === button;
    if (!shouldFocusTaskCheck(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [checking]);
  const flags = [owner.cancelRequested ? "已请求取消" : "", owner.abortPending ? "中止待完成" : ""].filter(Boolean).join(" · ");
  // 阶段与状态用核对结果同一套中文文案；未知取值原样标注，不吞掉新内核的值。
  const phase = [
    owner.phase ? taskPhaseLabel(owner.phase) : "",
    owner.phaseStatus ? taskPhaseStatusLabel(owner.phaseStatus) : "",
  ].filter(Boolean).join(" · ");
  const key = `${owner.kind}:${owner.id}`;
  const checkable = taskLocatorForOwner(owner) !== null;
  const lines = check?.task ? taskCheckLines(check.task) : [];
  return (
    <div className="cockpit-row">
      <div className="cockpit-row-main">
        <div className="cockpit-row-title">{ownerKindLabel(owner.kind)} · {shortId(owner.id)}</div>
        <div className="cockpit-row-sub">
          会话 {shortId(owner.threadId)} · {ownerStateLabel(owner.state)} · 已运行 {durationText(owner.ageSeconds + elapsedSeconds)}
        </div>
        {flags ? <div className="cockpit-row-sub cockpit-row-alert-text">{flags}</div> : null}
        {checkable ? <div className="cockpit-row-actions">
          <button type="button" className="cockpit-refresh" ref={checkButton} data-cockpit-task-check disabled={checking} onClick={() => { checkFocus.current = "wait"; onCheck(); }}>
            {checking ? "核对中…" : check?.task || check?.error ? "重新核对持久记录" : "核对持久记录"}
          </button>
        </div> : null}
        {lines.map((line, index) => <div className="cockpit-row-sub" key={`${key}:${index}`}>{line}</div>)}
        {check?.error ? <div className="cockpit-row-sub cockpit-row-alert-text" role="status">{check.error}</div> : null}
      </div>
      {phase ? <span className="cockpit-badge">{phase}</span> : null}
    </div>
  );
}

function ApprovalRow({ approval, now }: { approval: PendingApproval; now: number }) {
  const urgency = approvalUrgency(approval.deadline, now);
  const badge = urgency === "expired" ? "已过期" : urgency === "soon" ? "即将到期" : "待处理";
  return (
    <div className={`cockpit-row ${urgency === "expired" || urgency === "soon" ? "cockpit-row-attention" : ""}`}>
      <div className="cockpit-row-main">
        <div className="cockpit-row-title">{approval.toolName}</div>
        {approval.summary ? <div className="cockpit-row-sub">{approval.summary}</div> : null}
        <div className="cockpit-row-sub">会话 {shortId(approval.threadId)} · {approvalRemainingText(approval.deadline, now)}</div>
      </div>
      <span className={`cockpit-badge ${urgency === "expired" || urgency === "soon" ? "cockpit-badge-warn" : ""}`}>{badge}</span>
    </div>
  );
}

export const CockpitModal: React.FC<CockpitModalProps> = ({ isOpen, onClose, harnessUp, threadId, threadTitle }) => {
  const [activeTab, setActiveTab] = useState<CockpitTab>(() => readCockpitTab());
  const [snapshot, setSnapshot] = useState<CockpitSnapshot>({});
  const [errors, setErrors] = useState<CockpitErrors>({});
  const [loading, setLoading] = useState(false);
  const [loadedOnce, setLoadedOnce] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [taskChecks, setTaskChecks] = useState<Record<string, TaskCheckState>>({});
  // 期限与运行时长按本机时间前进：面板只在内核事件与手动刷新时重读快照，不能因此冻结文案。
  // 运行时长按秒展示，打开期间每秒重绘；页面重新可见时由 hook 立即重绘，不触发任何读取。
  const now = useLocalNow(isOpen, 1_000);
  const epoch = useRef(0);
  const checkEpoch = useRef(0);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  /** 手动刷新回执：读取期间按钮被禁用，结束后（含失败）恢复时把焦点交回该按钮。 */
  const refreshFocus = useRef<"wait" | "loading" | null>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);

  /** 切换分区并写入本地记录，键盘与点击共用；下次打开恢复该分区。 */
  const selectTab = (tab: CockpitTab) => {
    setActiveTab(tab);
    rememberCockpitTab(tab);
  };

  /** WAI-ARIA Tabs：方向键先移动焦点，再切换分区；其余按键保留默认行为。 */
  const onTabKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return;
    const currentIndex = TABS.findIndex(tab => tab.key === activeTab);
    const targetIndex = cockpitTabIndexForKey(currentIndex, TABS.length, event.key);
    const target = targetIndex === null ? undefined : TABS[targetIndex];
    if (targetIndex === null || !target) return;
    event.preventDefault();
    selectTab(target.key);
    tabRefs.current[targetIndex]?.focus();
  };

  // owner 核对属于具体任务，与活动会话无关：只在打开或关闭面板时清空，
  // 通知切换背景会话不丢弃用户已经核对的持久记录结果。
  useEffect(() => { checkEpoch.current += 1; setTaskChecks({}); }, [isOpen]);
  const runTaskCheck = useCallback(async (owner: RuntimeResourceOwner) => {
    const params = taskLocatorForOwner(owner);
    if (!params) return;
    const key = `${owner.kind}:${owner.id}`;
    const run = checkEpoch.current;
    setTaskChecks(previous => ({ ...previous, [key]: { loading: true } }));
    try {
      const task = parseTaskRead(await readTaskStatus(params), params);
      if (run === checkEpoch.current) setTaskChecks(previous => ({ ...previous, [key]: { loading: false, task } }));
    } catch (cause) {
      if (run === checkEpoch.current) setTaskChecks(previous => ({ ...previous, [key]: { loading: false, error: `核对失败：${taskCheckErrorText(cause)}` } }));
    }
  }, []);

  const load = useCallback(async (initial: boolean) => {
    const run = ++epoch.current;
    if (!harnessUp) {
      setSnapshot({});
      setErrors({});
      setLoading(false);
      setLoadedOnce(true);
      setUpdatedAt(null);
      return;
    }
    if (initial) {
      setSnapshot({});
      setErrors({});
      setLoadedOnce(false);
      setUpdatedAt(null);
    }
    setLoading(true);
    const results = await Promise.allSettled([
      readConfig().then(readCockpitConfig),
      readRuntimeResources().then(readCockpitResources),
      listPendingApprovals(APPROVAL_LIMIT),
      listTools().then(readCockpitTools),
      configuredModels().then(readCockpitModels),
      threadId ? listQueue(threadId) : Promise.resolve(null),
    ] as const);
    if (run !== epoch.current) return;
    const [configResult, resourcesResult, approvalsResult, toolsResult, modelsResult, queueResult] = results;
    const next: CockpitSnapshot = {};
    const failures: CockpitErrors = {};
    if (configResult.status === "fulfilled") next.config = configResult.value;
    else failures.config = harnessErrorText(configResult.reason);
    if (resourcesResult.status === "fulfilled") next.resources = resourcesResult.value;
    else failures.resources = harnessErrorText(resourcesResult.reason);
    if (approvalsResult.status === "fulfilled") {
      next.approvals = approvalsResult.value.approvals;
      next.approvalsTruncated = approvalsResult.value.truncated;
      next.approvalsTotal = approvalsResult.value.total;
    } else failures.approvals = harnessErrorText(approvalsResult.reason);
    if (toolsResult.status === "fulfilled") next.tools = toolsResult.value;
    else failures.tools = harnessErrorText(toolsResult.reason);
    if (modelsResult.status === "fulfilled") next.models = modelsResult.value;
    else failures.models = harnessErrorText(modelsResult.reason);
    if (queueResult.status === "fulfilled") {
      const queue = readCockpitQueue(queueResult.value);
      if (queue) next.queue = queue;
    } else failures.queue = harnessErrorText(queueResult.reason);
    setSnapshot(next);
    setErrors(failures);
    setLoading(false);
    setLoadedOnce(true);
    setUpdatedAt(Date.now());
  }, [harnessUp, threadId]);

  useEffect(() => {
    if (!isOpen) { epoch.current += 1; return; }
    void load(true);
  }, [isOpen, load]);

  useEffect(() => {
    if (!isOpen || !harnessUp) return;
    const api = window.boss;
    if (!api) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const unsubscribe = api.onNotification(raw => {
      if (!shouldRefreshCockpit(raw?.method)) return;
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(() => { timer = null; void load(false); }, REFRESH_DEBOUNCE_MS);
    });
    return () => {
      if (timer !== null) clearTimeout(timer);
      unsubscribe();
    };
  }, [isOpen, harnessUp, load]);

  useLayoutEffect(() => {
    const pending = refreshFocus.current;
    if (!pending) return;
    // 关闭面板后不再接管焦点；重新打开不会沿用旧回执。
    if (!isOpen) { refreshFocus.current = null; return; }
    // 先见到读取态，再等它结束：按钮在读取期间禁用，不能在禁用时结算。
    if (loading) { refreshFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    refreshFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.cockpitRefresh !== undefined;
    const button = toolbarRef.current?.querySelector<HTMLButtonElement>("[data-cockpit-refresh]") ?? null;
    // 读取结束后焦点退回页面根部或仍在该按钮时接管；用户已移到别处时不抢占。
    if (!shouldFocusCockpitRefresh(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [isOpen, loading, harnessUp]);

  if (!isOpen) return null;

  const { config, resources, approvals, approvalsTruncated: approvalsTruncatedRaw, approvalsTotal, tools, models, queue } = snapshot;
  const configKnown = !errors.config && config !== undefined;
  const approvalsKnown = !errors.approvals && approvals !== undefined;
  // 旧内核不返回截断字段，映射层按未截断处理；不再用条数猜测，恰好达到上限也不会误报。
  const approvalsTruncated = approvalsKnown && approvalsTruncatedRaw === true;
  const toolsKnown = !errors.tools && tools !== undefined;
  const modelsKnown = !errors.models && models !== undefined;
  const queueKnown = !errors.queue && queue !== undefined;
  const approvalRequiredCount = toolsKnown ? tools.filter(tool => tool.requiresApproval).length : undefined;
  const configuredModelCount = modelsKnown ? models.filter(model => model.configured).length : undefined;
  const updatedText = updatedAt === null ? "" : formatLocalClock(new Date(updatedAt));
  // 运行时长与读取时刻一起前进：内核只在读取那一刻算出 ageSeconds / waitingSeconds，
  // 面板停开期间要叠加本机经过时间，否则「已运行 / 已等待」会冻结。快照重读后按新的读取时刻重新起算。
  const elapsedSeconds = updatedAt === null ? 0 : Math.max(0, (now - updatedAt) / 1000);

  return (
    <ModalSurface title="运行状态" onClose={onClose} className="cockpit-dialog cockpit-surface">
      <div className="cockpit-toolbar" ref={toolbarRef}>
        <div className="cockpit-tabs-row" role="tablist" aria-label="运行状态分区" onKeyDown={onTabKeyDown}>
          {TABS.map((tab, index) => (
            <button key={tab.key} className={`cockpit-tab-btn ${activeTab === tab.key ? "active" : ""}`}
              ref={node => { tabRefs.current[index] = node; }}
              id={cockpitTabId(tab.key)} aria-controls={cockpitTabPanelId(tab.key)}
              onClick={() => selectTab(tab.key)} type="button"
              role="tab" aria-selected={activeTab === tab.key} tabIndex={activeTab === tab.key ? 0 : -1}>
              {tab.label}
            </button>
          ))}
        </div>
        <button className="cockpit-refresh" type="button" data-cockpit-refresh disabled={!harnessUp || loading}
          onClick={() => { refreshFocus.current = "wait"; void load(false); }}>{loading && loadedOnce ? "刷新中…" : "刷新"}</button>
      </div>
      <div className="cockpit-body">
        <p className="dialog-note cockpit-notice">
          {harnessUp
            ? `数据来自本地内核只读接口${updatedText ? ` · ${updatedText} 更新` : ""}，回合、审批与队列变化时自动刷新。当前版本不接入 MCP；不展示成本、缓存命中率、沙箱或死循环指标。`
            : "本地内核未连接，无法读取运行状态。重新连接后打开此面板即可刷新。"}
        </p>
        {loading && !loadedOnce ? <p className="cockpit-empty" role="status">正在读取内核状态…</p> : null}

        <div className="cockpit-panel" role="tabpanel" id={cockpitTabPanelId(activeTab)}
          aria-labelledby={cockpitTabId(activeTab)} tabIndex={0}>

        {activeTab === "overview" && (
          <div className="cockpit-grid">
            <section className="cockpit-card">
              <h3>内核线路</h3>
              {errors.config ? <p className="cockpit-error">配置读取失败：{errors.config}</p> : config ? (
                <div className="cockpit-facts">
                  <Fact label="Provider" value={config.provider ?? "未提供"} />
                  <Fact label="模型" value={config.model ?? "未提供"} />
                  <Fact label="模型调用" value={modelCallsLabel(config.modelCallsDisabled)} />
                  <Fact label="协议" value={config.protocolVersion ?? "未提供"} />
                  <Fact label="工具包" value={config.toolBundleId ?? "未提供"} />
                  <Fact label="上下文窗口" value={config.contextWindow === undefined ? "未提供"
                    : `${countText(config.contextWindow)} token${config.capacityIsEstimate ? "（估算）" : ""}`} />
                  <Fact label="最大输出" value={config.modelMaxOutputTokens === undefined ? "未提供"
                    : `${countText(config.modelMaxOutputTokens)} token`} />
                  <Fact label="推理档位" value={config.reasoningEfforts?.length ? config.reasoningEfforts.join(" / ") : "未提供"} />
                  <Fact label="能力来源" value={config.capabilitySource === undefined ? "未提供" : capabilitySourceLabel(config.capabilitySource)} />
                </div>
              ) : <p className="cockpit-empty">尚未读取配置。</p>}
            </section>

            <section className="cockpit-card">
              <h3>运行资源</h3>
              {errors.resources ? <p className="cockpit-error">资源读取失败：{errors.resources}</p> : resources ? (
                <div className="cockpit-facts">
                  <Fact label="并发业务回合" value={`${countText(resources.activeTurnCount)} / ${countText(resources.turnCapacity)}`} />
                  <Fact label="保留回合" value={`${countText(resources.retainedTurnCount)} / ${countText(resources.maxRetainedTurns)}`} />
                  <Fact label="运行中 owner" value={`${countText(resources.ownerCount)}${resources.ownersTruncated ? `（可见 ${countText(resources.owners.length)}）` : ""}`} />
                  <Fact label="容量等待" value={`${countText(resources.waiterCount)}${resources.waitersTruncated ? `（可见 ${countText(resources.waiters.length)}）` : ""}`} />
                </div>
              ) : <p className="cockpit-empty">尚未读取运行资源。</p>}
            </section>

            <section className="cockpit-card">
              <h3>待办与目录</h3>
              <div className="cockpit-facts">
                <Fact label="当前会话" value={threadId === null ? "未选择会话"
                  : threadTitle ? `${threadTitle}（${shortId(threadId)}）` : shortId(threadId)} />
                <Fact label="待审批" value={errors.approvals ? "读取失败" : approvals
                  ? `${countText(approvalsTotal ?? approvals.length)}${approvalsTruncated ? "（仍有其他项未显示）" : ""}`
                  : "未提供"} />
                <Fact label="工具" value={errors.tools ? "读取失败" : tools ? `${countText(tools.length)}（需审批 ${numberText(approvalRequiredCount)}）` : "未提供"} />
                <Fact label="模型线路" value={errors.models ? "读取失败" : models ? `${countText(models.length)}（当前配置 ${numberText(configuredModelCount)}）` : "未提供"} />
                <Fact label="当前会话队列" value={errors.queue ? "读取失败" : threadId === null ? "未选择会话"
                  : queueKnown ? queueSummaryText(queue ?? null) : "未提供"} />
              </div>
            </section>

            <section className="cockpit-card">
              <h3>调度与策略</h3>
              {errors.config ? <p className="cockpit-error">配置读取失败：{errors.config}</p> : config ? (
                <div className="cockpit-facts">
                  <Fact label="审批策略" value={config.approvalPolicy === undefined ? "未提供" : approvalPolicyLabel(config.approvalPolicy)} />
                  <Fact label="审批期限" value={config.approvalTimeoutSeconds === undefined ? "未提供" : `${durationText(config.approvalTimeoutSeconds)}`} />
                  <Fact label="转向投递" value={config.steeringMode === undefined ? "未提供" : steeringModeLabel(config.steeringMode)} />
                  <Fact label="并行线程" value={numberText(config.parallelThreads)} />
                  <Fact label="单回合模型请求上限" value={numberText(config.maxModelRequests)} />
                  <Fact label="自动压缩" value={compactionSummary(config)} />
                  <Fact label="压缩策略来源" value={compactionSourceLabel(config.autoCompactionSource)} />
                </div>
              ) : <p className="cockpit-empty">尚未读取配置。</p>}
            </section>
          </div>
        )}

        {activeTab === "turns" && (
          <div className="cockpit-stack">
            <SourceError label="运行资源" error={errors.resources} />
            {resources ? (
              <>
                <h3 className="cockpit-subheading">运行中或收尾中的 owner（{countText(resources.ownerCount)}）</h3>
                <p className="dialog-note">可逐个 owner 经 task/read 核对持久记录；核对为只读，不恢复、不重放、不取消任务。时长按本机时间推进，内核快照只在刷新时更新。</p>
                {resources.ownersTruncated ? <p className="dialog-note">明细已按内核上限截断，仅显示 {countText(resources.owners.length)} 项。</p> : null}
                {resources.owners.length === 0
                  ? <p className="cockpit-empty">当前没有运行中或收尾中的回合与摘要任务。</p>
                  : <div className="cockpit-list">{resources.owners.map((owner, index) => <OwnerRow key={`${owner.kind}:${owner.id}:${index}`} owner={owner}
                    elapsedSeconds={elapsedSeconds} check={taskChecks[`${owner.kind}:${owner.id}`]} onCheck={() => { void runTaskCheck(owner); }} />)}</div>}
                <h3 className="cockpit-subheading">容量等待（{countText(resources.waiterCount)}）</h3>
                {resources.waitersTruncated ? <p className="dialog-note">等待明细已按内核上限截断，仅显示 {countText(resources.waiters.length)} 项。</p> : null}
                {resources.waiters.length === 0
                  ? <p className="cockpit-empty">当前没有等待业务回合容量的会话。</p>
                  : <div className="cockpit-list">{resources.waiters.map((waiter, index) => (
                    <div className="cockpit-row" key={`${waiter.threadId}:${waiter.position}:${index}`}>
                      <div className="cockpit-row-main">
                        <div className="cockpit-row-title">第 {waiter.position} 位 · 会话 {shortId(waiter.threadId)}</div>
                        <div className="cockpit-row-sub">已等待 {durationText(waiter.waitingSeconds + elapsedSeconds)}</div>
                      </div>
                    </div>
                  ))}</div>}
              </>
            ) : !errors.resources ? <p className="cockpit-empty">尚未读取运行资源。</p> : null}
          </div>
        )}

        {activeTab === "approvals" && (
          <div className="cockpit-stack">
            <SourceError label="待审批列表" error={errors.approvals} />
            {approvals ? (
              approvals.length === 0
                ? <p className="cockpit-empty">当前没有待审批的调用。敏感查看与需审批操作仍会逐次请求批准。</p>
                : <>
                  <div className="cockpit-list">{approvals.map(approval => <ApprovalRow key={approval.approvalId} approval={approval} now={now} />)}</div>
                  {approvalsTruncated
                    ? <p className="cockpit-empty">审批清单最多显示 {APPROVAL_LIMIT} 条，仍有其他待审批未返回；其余请求仍以内核待审批状态为准。</p>
                    : null}
                </>
            ) : !errors.approvals ? <p className="cockpit-empty">尚未读取审批列表。</p> : null}
          </div>
        )}

        {activeTab === "catalog" && (
          <div className="cockpit-stack">
            <h3 className="cockpit-subheading">工具（{toolsKnown ? tools.length : "未读取"}）</h3>
            <SourceError label="工具清单" error={errors.tools} />
            <p className="dialog-note">
              工具来自当前 ToolBundle（{configKnown ? config.toolBundleId ?? "标识未提供" : "配置未读取"}）；只读工具无需批准，敏感查看与需审批操作逐次批准。
              当前版本不接入 MCP，本面板不展示不存在的服务器状态。
            </p>
            {tools && tools.length > 0 ? (
              <div className="cockpit-list">{tools.map(tool => (
                <div className="cockpit-row" key={tool.name}>
                  <div className="cockpit-row-main">
                    <div className="cockpit-row-title">{tool.title && tool.title !== tool.name ? `${tool.name} · ${tool.title}` : tool.name}</div>
                    {tool.description ? <div className="cockpit-row-sub">{tool.description}</div> : null}
                  </div>
                  <div className="cockpit-badges">
                    <span className={`cockpit-badge ${tool.requiresApproval || !tool.readOnly ? "cockpit-badge-warn" : ""}`}>{toolAccessLabel(tool)}</span>
                    {tool.requiresApproval ? <span className="cockpit-badge cockpit-badge-warn">逐次审批</span> : null}
                    {tool.executionMode === "sequential" ? <span className="cockpit-badge">串行</span> : null}
                    {toolAnnotationHints(tool.annotations).map(hint => <span key={hint} className="cockpit-badge">{hint}</span>)}
                  </div>
                </div>
              ))}</div>
            ) : tools && tools.length === 0 ? <p className="cockpit-empty">内核未返回工具条目。</p> : null}

            <h3 className="cockpit-subheading">模型（{modelsKnown ? models.length : "未读取"}）</h3>
            <SourceError label="模型目录" error={errors.models} />
            {models && models.length > 0 ? (
              <div className="cockpit-list">{models.map(model => (
                <div className="cockpit-row" key={`${model.provider}:${model.id}`}>
                  <div className="cockpit-row-main">
                    <div className="cockpit-row-title">{model.id}</div>
                    <div className="cockpit-row-sub">
                      {model.provider}
                      {model.contextWindow === undefined ? "" : ` · ${countText(model.contextWindow)} token 上下文`}
                      {model.maxOutputTokens === undefined ? "" : ` · 最大输出 ${countText(model.maxOutputTokens)}`}
                      {model.reasoningEfforts?.length ? ` · 推理 ${model.reasoningEfforts.join(" / ")}` : ""}
                    </div>
                  </div>
                  <div className="cockpit-badges">
                    {model.configured ? <span className="cockpit-badge">当前配置</span> : null}
                    <span className={`cockpit-badge ${model.available ? "" : "cockpit-badge-warn"}`}>{model.available ? "线路可用" : "线路缺失"}</span>
                    {model.capacityIsEstimate ? <span className="cockpit-badge">容量估算</span> : null}
                  </div>
                </div>
              ))}</div>
            ) : models && models.length === 0 ? <p className="cockpit-empty">内核未返回模型条目。</p> : null}
          </div>
        )}
        </div>
      </div>
    </ModalSurface>
  );
};
