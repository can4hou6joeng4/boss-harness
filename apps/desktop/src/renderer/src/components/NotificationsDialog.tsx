import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { PendingApproval } from "@boss-harness/protocol";
import { formatCount } from "@boss-harness/shared";
import type { PendingApprovalList } from "../data/pendingApprovals";
import { ModalSurface } from "./ModalSurface";
import { IconNotification, IconCheck, IconClock } from "./Icons";
import { approvalRemainingText, groupPendingApprovals, nextApprovalIndex } from "../data/pendingApprovals";
import { notificationGroupLabel } from "../data/notificationLabels";
import { pendingAnnouncement } from "../data/notificationAnnouncement";
import { notificationFocusAfterRefresh } from "../data/notificationListFocus";
import { staleRefreshNotice } from "../data/notificationRefresh";
import { harnessErrorText, listPendingApprovals } from "../data/harnessBridge";
import { formatLocalClock } from "../data/timeFormat";
import { shouldRefreshOnVisibility } from "../data/visibilityRefresh";
import { sessionRows } from "../data/sessionRows";
import { createSingleFlightReload } from "../data/singleFlightReload";
import type { ProjectFolder, SessionItem } from "../data/mockData";
import "../styles/notifications-dialog.css";

type PendingState =
  | { status: "loading" }
  | { status: "ready"; approvals: PendingApproval[]; truncated: boolean; total?: number; now: number; /** 最近一次成功读取的时间；后台失败不更新。 */ updatedAt: number }
  | { status: "error"; message: string };

export function NotificationsDialog({ folders, preview = false, refreshToken, onSelect, onOpenMessage, onLoaded, onClose }: {
  folders: ProjectFolder[];
  /** 示例模式不连接内核，不发起审批读取。 */
  preview?: boolean;
  /** 打开期间外部审批事件计数；变化时静默重读，不切换加载态。 */
  refreshToken?: number;
  onSelect: (session: SessionItem) => void;
  /** 打开会话并定位到审批项；缺省时只打开会话。 */
  onOpenMessage?: (session: SessionItem, itemId: string) => void;
  /** 成功读取后回报完整列表结果（含持久计数），供侧栏徽标同步；失败不调用。 */
  onLoaded?: (list: PendingApprovalList) => void;
  onClose: () => void;
}) {
  const [state, setState] = useState<PendingState>({ status: "loading" });
  /** 已有列表后的后台刷新失败提示；刷新成功或重新加载时清空。 */
  const [refreshNotice, setRefreshNotice] = useState("");
  const [reload, setReload] = useState(0);
  const loaded = useRef(onLoaded); loaded.current = onLoaded;
  /** 当前展示的是否为成功读取的列表；失败时据此区分为「保留旧列表」还是首次错误页。 */
  const readyNow = useRef(false);
  const silentReload = useRef<() => void>(() => {});
  const previousRefreshToken = useRef(refreshToken);
  /** 列表容器；焦点恢复只在列表内部定位。 */
  const listRef = useRef<HTMLDivElement>(null);
  /** 上一次渲染的可点击条目顺序，供静默刷新移除当前条目时沿原顺序恢复。 */
  const rowIds = useRef<string[]>([]);
  /** 本次读取前仍聚焦的审批项；只有它的节点被移除时才需要恢复焦点。 */
  const focusedBeforeRefresh = useRef<string | undefined>(undefined);
  /** 首次成功读取已把键盘交给列表；后续刷新不再主动接管。 */
  const initialFocusDone = useRef(false);
  /** 本次重载由弹窗内的刷新 / 重试按钮触发；完成后把焦点交回可用位置。 */
  const restoreAfterReload = useRef(false);

  useEffect(() => {
    if (preview) return;
    let cancelled = false;
    readyNow.current = false;
    setRefreshNotice("");
    setState({ status: "loading" });
    // 与侧栏共用单飞和尾随合并：慢读取期间的审批变化不能丢弃，结束后补读最新状态。
    const refresh = createSingleFlightReload(() => listPendingApprovals(100).then(
      result => {
        if (cancelled) return;
        const now = Date.now();
        readyNow.current = true;
        setRefreshNotice("");
        // 刷新会重建列表：先记录当前键盘位置与可点击条目顺序，焦点丢失时按原位置恢复。
        const active = document.activeElement;
        focusedBeforeRefresh.current = active instanceof HTMLElement
          ? active.closest<HTMLElement>(".notification-row")?.dataset.approvalId
          : undefined;
        rowIds.current = [...(listRef.current?.querySelectorAll<HTMLButtonElement>(".notification-row:not(:disabled)") ?? [])]
          .map(row => row.dataset.approvalId ?? "")
          .filter(Boolean);
        // `now` 还负责到期倒计时，会随每次刷新推进；`updatedAt` 只在成功读取时更新。
        setState({ status: "ready", approvals: result.approvals, truncated: result.truncated, total: result.total, now, updatedAt: now });
        loaded.current?.(result);
      },
      cause => {
        if (cancelled) return;
        const message = harnessErrorText(cause);
        // 后台刷新失败保留已有列表并提示可能过期；首次读取失败才展示完整错误与重试。
        if (readyNow.current) setRefreshNotice(staleRefreshNotice(message));
        else setState({ status: "error", message });
      },
    ));
    const refreshView = () => {
      // 到期提示按本机时间前进，不依赖本次列表读取成功；慢读取或失败仍保留正确期限。
      setState(previous => previous.status === "ready" ? { ...previous, now: Date.now() } : previous);
      refresh.run();
    };
    silentReload.current = refreshView;
    refresh.run();
    // 隐藏页面不轮询；重新可见时立即补跑一次，不等下一次触发。
    const refreshIfVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) refreshView(); };
    // 打开期间每 15 秒静默重读，让新审批、已处理项与到期提示保持新鲜。
    const timer = window.setInterval(refreshIfVisible, 15_000);
    const onFocus = refreshView;
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", refreshIfVisible);
    return () => {
      cancelled = true; refresh.cancel(); silentReload.current = () => {};
      window.clearInterval(timer); window.removeEventListener("focus", onFocus); document.removeEventListener("visibilitychange", refreshIfVisible);
    };
  }, [reload, preview]);

  useEffect(() => {
    // 只响应打开后的新事件：挂载时已有的计数不能为首次读取额外排一次补读。
    if (previousRefreshToken.current === refreshToken) return;
    previousRefreshToken.current = refreshToken;
    if (preview || !refreshToken) return;
    silentReload.current();
  }, [refreshToken, preview]);

  useLayoutEffect(() => {
    if (preview) return;
    // 用户主动重载失败：焦点已随重试按钮卸载退回页面根部，交给错误页的重试按钮。
    if (state.status === "error") {
      if (!restoreAfterReload.current) return;
      restoreAfterReload.current = false;
      document.querySelector<HTMLElement>(".surface-dialog[role='dialog']")
        ?.querySelector<HTMLButtonElement>(".notification-empty button")?.focus();
      return;
    }
    if (state.status !== "ready") return;
    const rows = [...(listRef.current?.querySelectorAll<HTMLButtonElement>(".notification-row:not(:disabled)") ?? [])];
    const ids = rows.map(row => row.dataset.approvalId ?? "");
    const active = document.activeElement;
    // 列表清空时列表容器会卸载，回退到当前弹窗根；焦点恢复不能停在页面根部。
    const dialog = listRef.current?.closest<HTMLElement>("[role='dialog']")
      ?? document.querySelector<HTMLElement>(".surface-dialog[role='dialog']");
    /** 重载完成后的落点：有可点击条目时交给首项，空列表交给空态刷新。 */
    const focusAfterReload = () => {
      restoreAfterReload.current = false;
      if (rows.length) rows[0]?.focus();
      else dialog?.querySelector<HTMLButtonElement>(".notification-empty button")?.focus();
    };
    if (!initialFocusDone.current) {
      initialFocusDone.current = true;
      rowIds.current = ids;
      // 加载态唯一的控件是标题栏关闭按钮；焦点仍在弹窗默认位置时把键盘交给列表，
      // 用户若已 Tab 到其他控件则不打断。空列表交给空态刷新。
      const activeHeading = active instanceof HTMLElement && active.closest(".surface-heading") !== null;
      if (active === document.body || active === dialog || activeHeading) {
        if (rows.length) rows[0]?.focus();
        else dialog?.querySelector<HTMLButtonElement>(".notification-empty button")?.focus();
      }
      restoreAfterReload.current = false;
      return;
    }
    const focused = focusedBeforeRefresh.current;
    focusedBeforeRefresh.current = undefined;
    // 用户主动重载优先按落点规则接管：读取很快时旧列表可能尚未卸载，不能沿用旧位置。
    if (restoreAfterReload.current) { rowIds.current = ids; focusAfterReload(); return; }
    if (focused === undefined) { rowIds.current = ids; return; }
    const activeRow = active instanceof HTMLElement ? active.closest<HTMLElement>(".notification-row") : null;
    // 原条目仍在且仍持有焦点：保持用户当前位置。
    if (activeRow?.dataset.approvalId === focused) { rowIds.current = ids; return; }
    // 原条目被移除或列表节点被重建导致焦点退回页面根部：按原顺序恢复。
    const target = notificationFocusAfterRefresh(rowIds.current, ids, focused);
    rowIds.current = ids;
    if (target) rows.find(row => row.dataset.approvalId === target)?.focus();
    else dialog?.focus();
  }, [state, preview]);

  const retry = useCallback(() => {
    // 重载会卸载列表或按钮并让焦点退回页面根部；读取完成后按落点规则重新接管。
    restoreAfterReload.current = true;
    setReload(previous => previous + 1);
  }, []);
  const onListKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.defaultPrevented || event.nativeEvent.isComposing || event.keyCode === 229) return;
    const key = event.key;
    if (key !== "ArrowDown" && key !== "ArrowUp" && key !== "Home" && key !== "End") return;
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const rows = [...event.currentTarget.querySelectorAll<HTMLButtonElement>(".notification-row:not(:disabled)")];
    if (!rows.length) return;
    const current = rows.indexOf(document.activeElement as HTMLButtonElement);
    const next = key === "Home" ? 0 : key === "End" ? rows.length - 1 : nextApprovalIndex(current, rows.length, key === "ArrowDown" ? 1 : -1);
    const target = rows[next];
    if (!target) return;
    event.preventDefault();
    target.focus();
  };
  const rows = state.status === "ready"
    ? new Map(sessionRows(folders, "", { includeArchived: true }).map(row => [row.session.id, row]))
    : new Map<string, { session: SessionItem; project: string }>();

  return (
    <ModalSurface title="通知" onClose={onClose} className="notifications-dialog notifications-surface">
      {!preview && <span className="visually-hidden" role="status">
        {state.status === "ready" ? pendingAnnouncement(state.approvals.length, state.total, state.truncated) : ""}
      </span>}
      {preview && <div className="notification-empty"><IconNotification size={32} /><h3>示例模式</h3><p>连接本机内核后，可在这里查看跨会话待审批。</p></div>}
      {!preview && state.status === "ready" && refreshNotice && <div className="notification-refresh-stale">
        <span role="status">{refreshNotice}</span>
        <button className="secondary-button" onClick={retry}>重试</button>
      </div>}
      {!preview && state.status === "loading" && <div className="notification-empty" role="status">
        <IconNotification size={32} /><h3>正在读取待审批操作…</h3><p>等待本机内核返回当前会话的审批队列。</p>
      </div>}
      {!preview && state.status === "error" && <div className="notification-empty" role="alert">
        <IconNotification size={32} /><h3>无法读取待审批操作</h3>
        <p>{state.message}。这不代表没有待审批，请稍后重试。</p>
        <button className="secondary-button" onClick={retry}>重试</button>
      </div>}
      {!preview && state.status === "ready" && state.approvals.length === 0 && <div className="notification-empty">
        <IconNotification size={32} /><h3>目前没有新通知</h3><p>需要你确认的操作会在聊天中显示。</p>
        <span><IconCheck size={13} />当前工作区 · {formatLocalClock(new Date(state.updatedAt))} 更新</span>
        <button className="secondary-button" onClick={retry}>刷新</button>
      </div>}
      {!preview && state.status === "ready" && state.approvals.length > 0 && <div ref={listRef} onKeyDown={onListKeyDown}>
        <div className="notification-toolbar">
          <span title={state.truncated ? "内核还有待审批项未放入本次列表；处理当前项后刷新查看。" : undefined}>
            {formatCount(state.total ?? state.approvals.length)} 项等待你确认{state.truncated ? "（仍有其他项未显示）" : ""} · ↑ ↓ 选择 · {formatLocalClock(new Date(state.updatedAt))} 更新
          </span>
          <button className="secondary-button" onClick={retry}>刷新</button>
        </div>
        <ul className="notification-list">
          {groupPendingApprovals(state.approvals).map(group => {
            const row = rows.get(group.threadId);
            const session = row?.session;
            const label = notificationGroupLabel({ threadId: group.threadId, session, project: row?.project });
            return <li key={group.threadId} className="notification-group">
              <div className="notification-group-heading">
                <span className="notification-group-thread">{label}</span>
                <span>{group.approvals.length} 项</span>
              </div>
              <ul className="notification-group-list">
                {group.approvals.map(approval => <li key={approval.approvalId}>
                  <button className="notification-row" data-approval-id={approval.approvalId} disabled={!session} title={session ? `打开「${label}」并定位到审批卡` : "该会话不在当前列表中"} onClick={() => { if (!session) return; if (onOpenMessage) onOpenMessage(session, approval.itemId); else onSelect(session); onClose(); }}>
                    <span className="notification-row-heading"><strong>{approval.toolName}</strong><span className="notification-remaining"><IconClock size={12} />{approvalRemainingText(approval.deadline, state.now)}</span></span>
                    {approval.summary && <span className="notification-row-summary">{approval.summary}</span>}
                  </button>
                </li>)}
              </ul>
            </li>;
          })}
        </ul>
      </div>}
    </ModalSurface>
  );
}
