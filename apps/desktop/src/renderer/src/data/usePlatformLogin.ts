import { useEffect, useRef, useState } from "react";
import type { PlatformLoginStatus } from "@boss-harness/protocol";
import { harnessErrorText } from "./harnessBridge";
import { fallbackLoginStatus, loginActive, platformLoginStatusOf } from "./platformLoginState";

const focusComposer = () => requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>(".thread-composer-inner textarea")?.focus());

/** Login is a desktop interaction attached to a thread, not a model turn. */
export function usePlatformLogin() {
  const [status, setStatus] = useState<PlatformLoginStatus>({ state: "idle", summary: "尚未开始登录" });
  const [panelThreadId, setPanelThreadId] = useState<string | null>(null);
  const [choiceThreadId, setChoiceThreadId] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState<{ threadId: string; message: string } | null>(null);
  const [statusError, setStatusError] = useState("");
  const flight = useRef(false), revision = useRef(0);
  useEffect(() => {
    if (!window.boss) return;
    let alive = true;
    const initial = revision.current;
    const unsubscribe = window.boss.onPlatformLogin(raw => {
      revision.current += 1;
      if (!alive) return;
      // 广播同样来自进程边界：未知状态或非法字段整体拒绝，界面保留上一次有效状态。
      const next = platformLoginStatusOf(raw);
      if (!next) {
        setStatusError("登录状态更新无法识别，已保留上一次有效状态；请重新打开官方页面，或重新连接后再试。");
        return;
      }
      setStatusError(""); setStatus(next);
    });
    void window.boss.platformLogin("status").then(raw => {
      if (!alive || initial !== revision.current) return;
      const next = platformLoginStatusOf(raw);
      if (!next) { setStatusError("无法读取上一次登录状态：回执无法识别"); return; }
      setStatus(next);
    })
      .catch(cause => {
        // 读不到上一次登录状态时，面板会当成「尚未开始」；记下原因，等用户准备登录时提示，避免撞上仍在进行的登录。
        if (alive && initial === revision.current) setStatusError(`无法读取上一次登录状态：${harnessErrorText(cause)}`);
      });
    return () => { alive = false; unsubscribe(); };
  }, []);
  const show = (threadId: string) => {
    setDismissed(previous => previous.filter(id => id !== threadId));
    // 原因在决定是否登录的这一刻最有价值：此时正要发起新登录，可能与此前未读到的登录冲突。
    setError(statusError ? { threadId, message: `${statusError}。若此前已发起过登录，请先在下方取消，再重新打开官方页面。` } : null);
    if (status.threadId === threadId && status.state !== "idle" && status.state !== "cancelled") setPanelThreadId(threadId);
    else setChoiceThreadId(threadId);
  };
  const open = async (threadId: string) => {
    if (!window.boss || flight.current) return;
    setDismissed(previous => previous.filter(id => id !== threadId)); setChoiceThreadId(null); setPanelThreadId(threadId); setError(null);
    if (status.threadId === threadId && loginActive(status)) return;
    setExpanded(false);
    flight.current = true; setBusy(true);
    const before = revision.current;
    try {
      const raw = await window.boss.platformLogin("open", { threadId });
      if (before !== revision.current) return;
      // 回执是界面状态的唯一来源：无法识别的形状按失败处理，不能用可疑值覆盖当前状态。
      const next = platformLoginStatusOf(raw);
      if (!next) throw new Error("登录状态回执无法识别");
      setStatus(next);
    } catch (cause) {
      const detail = harnessErrorText(cause);
      // 另一个仍在的会话持有登录时，问题不在本机连接：指向该会话的完成或取消入口。
      const hint = detail.includes("another thread owns this login")
        ? "已有另一个会话在等待登录；请先回到该会话完成或取消，再试。"
        : "请检查本机连接后重试；已有账号登录态仍保留。";
      setError({ threadId, message: `无法启动登录：${detail}。${hint}` });
      // 分栏是本次打开时乐观设置的：即使期间收到其他状态广播，失败后也只收起本次会话，
      // 不覆盖仍属于其他会话的登录状态与取消入口。
      setPanelThreadId(previous => previous === threadId ? null : previous);
      if (before === revision.current) {
        // 主进程可能仍持有其他会话的登录（另一会话等待扫码、宿主断开等）：不能把它的
        // threadId / browserId 覆盖成本会话的失败态，否则那边会失去可见性与取消入口。
        setStatus(previous => fallbackLoginStatus(previous, threadId));
      }
    } finally { flight.current = false; setBusy(false); }
  };
  const cancel = async (threadId: string) => {
    if (!window.boss || !status.browserId || status.threadId !== threadId || flight.current) return;
    flight.current = true; setBusy(true); setError(null);
    const before = revision.current;
    try {
      const raw = await window.boss.platformLogin("cancel", { threadId, browserId: status.browserId });
      if (before === revision.current) {
        // 取消未确认时保留浏览器分栏与取消入口，不把无法识别的回执当成已取消。
        const next = platformLoginStatusOf(raw);
        if (!next) throw new Error("取消回执无法识别");
        setStatus(next);
      }
      setPanelThreadId(null);
      focusComposer();
    } catch (cause) { setError({ threadId, message: `取消结果未确认：${harnessErrorText(cause)}。请检查连接后重试。` }); }
    finally { flight.current = false; setBusy(false); }
  };
  const dismiss = (threadId: string) => {
    setChoiceThreadId(null); setPanelThreadId(null); setDismissed(previous => [...previous, threadId]); setError(null);
    focusComposer();
  };
  return { status, panelThreadId, choiceThreadId, busy, error, open, cancel, show, dismiss, expanded,
    toggleExpanded: () => setExpanded(previous => !previous),
    hideForLater: () => { setPanelThreadId(null); focusComposer(); },
    closePanel: () => { setPanelThreadId(null); requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('[aria-label="打开会话浏览器"]')?.focus()); },
    visibleIn: (threadId: string) => choiceThreadId === threadId || error?.threadId === threadId || (!dismissed.includes(threadId) && status.threadId === threadId && status.state !== "idle"),
  };
}
