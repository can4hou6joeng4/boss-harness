import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import { ModalSurface } from "./ModalSurface";
import type { MessageItem } from "../data/mockData";
import { isSettledTurn, type BranchSupport, type SessionBranchState } from "../data/useSessionBranches";
import { compactTitle } from "../data/sessionTitle";
import { formatIsoDateTime } from "../data/timeFormat";
import { shouldFocusBranchRefresh } from "../data/branchRefreshFocus";
import { shouldFocusBranchSwitch } from "../data/branchSwitchFocus";
import { useInlineConfirmFocus } from "../data/useInlineConfirmFocus";
import type { ThreadBranchEndpoint } from "@boss-harness/protocol";
import "../styles/branch-dialog.css";

type Target = BranchTarget;

/** 分支端点时间只接受完整 ISO；坏值不显示时间，避免 `new Date` 把 `"1"` 猜成 2001 年。 */
function timeOf(value: string | null | undefined): string {
  return formatIsoDateTime(value);
}
function clip(text: string | null | undefined, fallback: string): string {
  return compactTitle(text, 80, fallback);
}
/** 目标名必须随按钮一起朗读；端点预览与深度都可能重复，补上列表序号保证可区分。 */
function endpointName(endpoint: ThreadBranchEndpoint, index: number): string {
  return `第 ${formatCount(index + 1)} 个分支端点「${clip(endpoint.inputPreview, "无文本输入")}」，第 ${formatCount(endpoint.depth)} 回合`;
}

/**
 * 会话内分支选择器（交互参考 Pi coding-agent 的 /tree：列出分支端点、选位置、可选摘要被放弃的分支）。
 * 切换只移动 leaf 指针；原回合保留可切回；招聘平台上已发生的操作不会撤销。
 */
export interface BranchTarget { turnId: string | null; label: string; abandons: boolean }
/** 打开弹窗时固定的分支目标会话：系统通知切换活动会话不能改换分支来源。 */
export interface BranchOwner { threadId: string; title: string }
export function BranchDialog({ isOpen, onClose, state, support, owner, messages, block, summaryUnavailable, onSwitch, onRefresh, initialTarget }: {
  isOpen: boolean; onClose: () => void; state: SessionBranchState; support: BranchSupport; owner: BranchOwner; messages: MessageItem[];
  initialTarget?: BranchTarget | null;
  block: string | null; summaryUnavailable: string | null;
  onSwitch: (turnId: string | null, summarize: boolean) => Promise<boolean>; onRefresh: () => void;
}) {
  const [target, setTarget] = useState<Target | null>(null);
  const [summarize, setSummarize] = useState(false);
  /** 手动刷新回执：读取期间按钮被禁用，结束后（含失败）恢复时把焦点交回该按钮。 */
  const refreshFocus = useRef<"wait" | "loading" | null>(null);
  /** 确认切换回执：切换期间动作按钮禁用，失败后弹窗保留时把焦点交回动作区。 */
  const switchFocus = useRef<"wait" | "loading" | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const refreshButtonRef = useRef<HTMLButtonElement>(null);
  useInlineConfirmFocus(target === null ? null : target.turnId ?? "root",
    () => refreshButtonRef.current,
    trigger => rootRef.current?.contains(trigger) === true && trigger.closest(".branch-confirm") === null);
  useEffect(() => { setTarget(isOpen ? initialTarget ?? null : null); setSummarize(false); }, [isOpen, initialTarget]);
  useEffect(() => { setSummarize(false); }, [target?.turnId]);
  useLayoutEffect(() => {
    const pending = refreshFocus.current;
    if (!pending) return;
    // 关闭弹窗后不再接管焦点；重新打开不会沿用旧回执。
    if (!isOpen) { refreshFocus.current = null; return; }
    // 先见到读取态，再等它结束：按钮在读取期间禁用，不能在禁用时结算。
    if (state.loading) { refreshFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    refreshFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.branchRefresh !== undefined;
    const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-branch-refresh]") ?? null;
    // 读取结束后焦点退回页面根部或仍在该按钮时接管；用户已移到别处时不抢占。
    if (!shouldFocusBranchRefresh(button !== null, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [isOpen, state.loading]);
  // 结算确认切换回执：切换失败、弹窗保留时，等动作按钮恢复后把焦点交回触发按钮；
  // 该按钮不可用时交给仍可用的「取消」，用户已移到别处时不抢占。成功关闭弹窗时
  // 回执在关闭前清除，避免与弹窗的焦点交还冲突。
  useLayoutEffect(() => {
    const pending = switchFocus.current;
    if (!pending) return;
    if (!isOpen) { switchFocus.current = null; return; }
    if (state.switching) { switchFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    switchFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.branchSwitch !== undefined;
    const buttons = [...(rootRef.current?.querySelectorAll<HTMLButtonElement>("[data-branch-switch]") ?? [])];
    const trigger = buttons.find(button => button.dataset.branchSwitch === "confirm") ?? null;
    const fallback = buttons.find(button => !button.disabled) ?? null;
    const targetButton = trigger !== null && !trigger.disabled ? trigger : fallback;
    if (!shouldFocusBranchSwitch(targetButton !== null, active === null || active === document.body, onTrigger)) return;
    targetButton?.focus();
  }, [isOpen, state.switching]);
  if (!isOpen) return null;
  const inputOf = (turnId: string) => messages.find(message => message.role === "user" && message.turnId === turnId)?.content;
  const turns = state.turns.filter(turn => isSettledTurn(turn.status));
  const leafHidden = state.turnsTruncated && state.leafTurnId !== null && !state.turns.some(turn => turn.turnId === state.leafTurnId);
  const endpointTarget = (endpoint: ThreadBranchEndpoint, index: number): Target => ({ turnId: endpoint.turnId,
    label: endpointName(endpoint, index), abandons: !endpoint.containsLeaf });
  const summaryBlocked = !support.summary ? "当前内核不支持生成被放弃分支摘要。"
    : summaryUnavailable ?? (target && !target.abandons ? "切换到此处不会放弃任何回合，无需摘要。" : null);
  // 失效摘要只列出前 5 条；总数可能大于内核返回条数，也可能只是返回条数超过展示上限。
  // 省略说明必须按实际渲染行数判断，否则 6–20 条会被静默隐藏，20 条以上还会报出比屏幕更多的条数。
  const shownSummaryIssues = state.summaryIssues.slice(0, 5);
  const summaryIssuesNote = state.summaryIssueCount > shownSummaryIssues.length
    ? shownSummaryIssues.length > 0 ? `仅列出前 ${shownSummaryIssues.length} 条；` : "具体条目未能列出；"
    : "";
  const confirm = async () => {
    if (!target || block) return;
    const ok = await onSwitch(target.turnId, summarize && !summaryBlocked);
    if (ok) { switchFocus.current = null; onClose(); }
  };
  return <ModalSurface title="会话分支" onClose={onClose} className="rewind-dialog branch-dialog branch-dialog-surface" closeDisabled={state.switching}>
    <div className="dialog-form branch-dialog-form" ref={rootRef}>
      <div className="context-panel-owner" data-branch-owner={owner.threadId}><strong>{owner.title || "当前会话"}</strong><code>{owner.threadId}</code></div>
      <p className="context-panel-note">分支目标在打开此窗口时确定；即使其他会话的通知切换了背景会话，这里仍从上面这条会话切换位置或重新开始。</p>
      <p>切换只移动当前位置：原有回合全部保留，可随时切回；之后的输入从所选位置继续，模型只会看到所选分支的历史。已发生的招聘平台操作不会撤销。</p>
      {block && <p className="branch-block" role="status" data-branch-block>{block}</p>}
      {state.switchError && <p className="branch-error" role="alert">{state.switchError}</p>}
      {state.error && <p className="branch-error" role="alert">{state.error}</p>}
      {/* 读取失败只更新提示，上次成功读取的列表仍在下方：必须说明它是旧结果。 */}
      {state.error && state.loaded && <p className="branch-block" role="status" data-branch-stale>下方仍是上次成功读取的列表：当前位置标记与可切换目标可能已变化，刷新成功后再据此操作。</p>}
      {state.summaryError && <p className="branch-block" role="status">{state.summaryError}</p>}
      {state.summaryIssueCount > 0 && <div className="branch-block branch-summary-issues" role="status" data-branch-summary-issues>
        <strong>{formatCount(state.summaryIssueCount)} 条被放弃分支摘要未生效</strong>
        <ul>{shownSummaryIssues.map(issue => <li key={`${issue.entryId}:${issue.reason}`}>
          <code>{issue.entryId || "缺少条目 id"}</code>：{issue.reason}</li>)}</ul>
        <span>{summaryIssuesNote}这些摘要不会进入模型上下文；被放弃分支的原始记录仍保留在本机，但不会注入当前分支。可在分支切换时重新生成摘要。</span>
      </div>}
      {state.summaryPollError && <p className="branch-block" role="status">{state.summaryPollError}</p>}
      <section className="branch-section" aria-label="分支端点">
        <div className="branch-section-heading"><strong>分支端点</strong><span>{state.loading ? "正在读取…" : `${formatCount(state.endpoints.length)} 个${state.endpointsTruncated ? "（仅显示前若干页）" : ""}`}</span>
          <button ref={refreshButtonRef} type="button" className="secondary-button" data-branch-refresh onClick={() => { refreshFocus.current = "wait"; onRefresh(); }} disabled={state.loading}>刷新</button></div>
        <div className="rewind-points" role="list">
          {state.endpoints.map((endpoint, index) => <div className={`branch-row ${endpoint.isLeaf || endpoint.containsLeaf ? "current" : ""} ${target?.turnId === endpoint.turnId ? "selected" : ""}`} key={endpoint.turnId} data-branch-endpoint={endpoint.turnId} role="listitem">
            <span className="branch-row-copy">
              <small>
                {endpoint.isLeaf ? <b className="branch-badge">当前</b> : endpoint.containsLeaf ? <b className="branch-badge">含当前位置</b> : null}
                {!endpoint.selectable && <b className="branch-badge muted">未结束</b>}
                第 {formatCount(endpoint.depth)} 回合{timeOf(endpoint.completedAt ?? endpoint.updatedAt) ? ` · ${timeOf(endpoint.completedAt ?? endpoint.updatedAt)}` : ""}
              </small>
              <strong title={endpoint.inputPreview ?? undefined}>{clip(endpoint.inputPreview, "（无文本输入）")}</strong>
              {endpoint.branchTurnId !== endpoint.turnId && <small title={endpoint.branchInputPreview ?? undefined}>分支首条输入：{clip(endpoint.branchInputPreview, "（无文本输入）")}</small>}
            </span>
            <button type="button" className="secondary-button" aria-label={`${endpoint.isLeaf ? "当前位置" : !endpoint.selectable ? "不可切换" : block ? "切换暂不可用" : "切换到此分支"}：${endpointName(endpoint, index)}`} aria-pressed={target?.turnId === endpoint.turnId} aria-current={endpoint.isLeaf ? "location" : undefined} disabled={endpoint.isLeaf || !endpoint.selectable || Boolean(block)}
              title={endpoint.isLeaf ? "已在此位置" : !endpoint.selectable ? "该回合尚未结束，不能切换" : block ?? undefined}
              onClick={() => setTarget(endpointTarget(endpoint, index))}>{endpoint.isLeaf ? "当前位置" : !endpoint.selectable ? "不可切换" : "切换到此分支"}</button>
          </div>)}
          {!state.loading && !state.endpoints.length && <p>当前会话还没有已结束的回合。</p>}
        </div>
      </section>
      <section className="branch-section" aria-label="当前分支回合">
        <div className="branch-section-heading"><strong>从这里重新开始</strong><span title={state.turnsTruncated ? "当前分支回合过多，界面只读取前面的若干页；更晚的回合未载入。" : undefined}>当前分支 {formatCount(turns.length)} 个已结束回合{state.turnsTruncated ? `（列表仅载入前 ${formatCount(state.turns.length)} 个）` : ""}</span></div>
        {leafHidden && <p className="branch-block" role="status" data-branch-turns-truncated>当前分支的回合过多，界面只载入了最早的前若干页；更晚的回合（含当前位置）未列出。可回到会话开头，或从上方分支端点切换。</p>}
        <div className="rewind-points" role="list">
          <div className={`branch-row ${target && target.turnId === null ? "selected" : ""}`} data-branch-turn="root" role="listitem">
            <span className="branch-row-copy"><small>会话开头</small><strong>回到第一条输入之前</strong></span>
            <button type="button" className="secondary-button" aria-label={state.leafTurnId === null ? "当前位置：会话开头" : block ? "重新开始暂不可用：会话开头" : "从会话开头重新开始"} aria-pressed={target?.turnId === null} aria-current={state.leafTurnId === null ? "location" : undefined} disabled={state.leafTurnId === null || Boolean(block)} title={block ?? undefined}
              onClick={() => setTarget({ turnId: null, label: "会话开头", abandons: true })}>{state.leafTurnId === null ? "当前位置" : "从这里重新开始"}</button>
          </div>
          {turns.map((turn, index) => <div className={`branch-row ${turn.turnId === state.leafTurnId ? "current" : ""} ${target?.turnId === turn.turnId ? "selected" : ""}`} key={turn.turnId} data-branch-turn={turn.turnId} role="listitem">
            <span className="branch-row-copy"><small>第 {formatCount(index + 1)} 回合之后{timeOf(turn.updatedAt) ? ` · ${timeOf(turn.updatedAt)}` : ""}</small>
              <strong title={inputOf(turn.turnId)}>{clip(inputOf(turn.turnId), "（无文本输入）")}</strong></span>
            <button type="button" className="secondary-button" aria-label={`${turn.turnId === state.leafTurnId ? "当前位置" : block ? "重新开始暂不可用" : "从这里重新开始"}：第 ${formatCount(index + 1)} 回合之后「${clip(inputOf(turn.turnId), "（无文本输入）")}」`} aria-pressed={target?.turnId === turn.turnId} aria-current={turn.turnId === state.leafTurnId ? "location" : undefined} disabled={turn.turnId === state.leafTurnId || Boolean(block)} title={block ?? undefined}
              onClick={() => setTarget({ turnId: turn.turnId, label: `第 ${formatCount(index + 1)} 回合之后`, abandons: true })}>{turn.turnId === state.leafTurnId ? "当前位置" : "从这里重新开始"}</button>
          </div>)}
        </div>
      </section>
      {target && <section className="branch-confirm" aria-label="确认切换">
        <p className="branch-confirm-target">将切换到：<b>{target.label}</b></p>
        <label className="branch-summary-option">
          <input type="checkbox" checked={summarize && !summaryBlocked} disabled={Boolean(summaryBlocked)} onChange={event => setSummarize(event.target.checked)} />
          <span>为被放弃的分支生成摘要</span>
        </label>
        <p className="branch-summary-cost">{summaryBlocked ?? "会调用模型并可能产生费用。摘要在后台生成，写入新分支并标注为“被放弃分支摘要”；生成失败或取消不会撤销切换。"}</p>
        <div className="dialog-actions">
          <button type="button" className="secondary-button" data-branch-switch="cancel" disabled={state.switching} onClick={() => setTarget(null)}>取消</button>
          <button type="button" className="solid-button" data-branch-switch="confirm" disabled={Boolean(block) || state.switching} onClick={() => { switchFocus.current = "wait"; void confirm(); }}>{state.switching ? "正在切换…" : "确认切换"}</button>
        </div>
      </section>}
    </div>
  </ModalSurface>;
}
