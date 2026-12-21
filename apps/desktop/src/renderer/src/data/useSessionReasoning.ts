import { useCallback, useEffect, useRef, useState } from "react";
import type { ThreadReasoningReadResponse } from "@boss-harness/protocol";
import { harnessErrorText, readThreadReasoning, setThreadReasoning } from "./harnessBridge";
import { reasoningReadOf, reasoningTarget } from "./reasoningControl";
import { summaryPollDelayMs } from "./summaryPolling";
import { withoutThread } from "./deletedThreadState";

export interface SessionReasoningControl {
  data: ThreadReasoningReadResponse | null;
  pending: boolean;
  error: string;
  refresh: () => Promise<void>;
  select: (effort: string | null) => Promise<void>;
}

interface ReasoningState {
  data: ThreadReasoningReadResponse | null;
  pending: boolean;
  /** 自动读取失败或断连 / 无会话时的读取提示；成功读取只清除这一槽。 */
  readError: string;
  /** 保存后档位未能确认或结果待核对；读取失败不覆盖它，只有确认目标档位或成功读取才结算。 */
  writeError: string;
}

const initial = (): ReasoningState => ({ data: null, pending: false, readError: "", writeError: "" });

/**
 * 会话推理档位的读取结果、保存在途锁与失败原因按会话保留在应用生命周期内。
 *
 * 输入区与模型菜单会随通知切换会话卸载；如果保存在途锁只存在单例 hook 中，
 * 切换会把它连同错误一起重置：原 `thread/reasoning/set` 仍在途却可再次提交，
 * 后台失败的原因也不可见。异步回执由发起时的会话持有，切换只改变展示的会话，
 * 不取消写入或遗忘回执；迟到结果不能清除另一个会话的状态。
 */
export function useSessionReasoning(threadId: string | null, connected: boolean): SessionReasoningControl {
  const [states, setStates] = useState<Record<string, ReasoningState>>({});
  const stateRef = useRef(states);
  stateRef.current = states;
  const current = useRef({ threadId, connected });
  current.current = { threadId, connected };
  // 连接代际：断连或重连后，旧连接上的读取与保存回执不再结算。
  const epoch = useRef(0);
  // 每个会话的读取版本：同一会话的迟到读取不能覆盖更新的一次。
  const readVersions = useRef(new Map<string, number>());
  // 每个会话同一时间只允许一个保存请求。
  const saving = useRef(new Set<string>());
  // 当前连接内已删除的会话：迟到的读取与保存回执都不能重建它的状态。
  const forgotten = useRef(new Set<string>());
  // 摘要轮询串行调度：同一时间只有一个在途读取，成功回到 1 秒、失败按档退避。
  // failedAttempts 按会话保留在 pollFailures，跨重挂载与断连累加，只有成功读取才归零。
  const poll = useRef(new Map<string, { timer: ReturnType<typeof setTimeout> | null }>());
  const pollFailures = useRef(new Map<string, number>());
  const update = useCallback((id: string, change: Partial<ReasoningState> | ((state: ReasoningState) => ReasoningState)) => {
    if (forgotten.current.has(id)) return;
    const previous = stateRef.current[id] ?? initial();
    const next = typeof change === "function" ? change(previous) : { ...previous, ...change };
    stateRef.current = { ...stateRef.current, [id]: next };
    setStates(stateRef.current);
  }, []);

  /** 停掉某会话的摘要轮询定时器；迟到回执由读取版本与遗忘集拦截。 */
  const stopPoll = useCallback((id: string) => {
    const entry = poll.current.get(id);
    if (entry?.timer) clearTimeout(entry.timer);
    poll.current.delete(id);
  }, []);

  /** 摘要轮询退避计数：成功读取归零，失败累加，跨重挂载与断连保留。 */
  const notePollResult = useCallback((id: string, succeeded: boolean) => {
    if (succeeded) pollFailures.current.delete(id);
    else pollFailures.current.set(id, (pollFailures.current.get(id) ?? 0) + 1);
  }, []);

  /** 会话被删除：作废在途读取并移除该会话的推理设置。之后迟到的回执由 `update` 丢弃。 */
  const forget = useCallback((id: string) => {
    if (!id || forgotten.current.has(id)) return;
    // 内联清理该会话的摘要轮询定时器，避免 forget 依赖 stopPoll 而改变其稳定收尾。
    const pending = poll.current.get(id);
    if (pending?.timer) clearTimeout(pending.timer);
    poll.current.delete(id);
    pollFailures.current.delete(id);
    forgotten.current.add(id);
    readVersions.current.set(id, (readVersions.current.get(id) ?? 0) + 1);
    const next = withoutThread(stateRef.current, id);
    if (next === stateRef.current) return;
    stateRef.current = next;
    setStates(next);
  }, []);

  /** 读取并校验一个会话的推理设置；成功时按需清除该会话的失败原因。 */
  const load = useCallback(async (id: string, clearError: boolean): Promise<ThreadReasoningReadResponse> => {
    // 已删除会话不再发起读取；调用方只把失败写进该会话状态，而它已被遗忘。
    if (forgotten.current.has(id)) throw new Error("会话已删除，不再读取推理设置");
    const connectionEpoch = epoch.current;
    const version = (readVersions.current.get(id) ?? 0) + 1;
    readVersions.current.set(id, version);
    const valid = () => !forgotten.current.has(id) && epoch.current === connectionEpoch && readVersions.current.get(id) === version;
    try {
      const result = reasoningReadOf(await readThreadReasoning(id), id);
      if (!result) throw new Error("推理设置响应无效");
      // 成功读取只清除读取错误槽；写入待核对是另一槽，只有确认目标档位或成功保存才结算。
      if (valid()) {
        notePollResult(id, true);
        update(id, state => ({ ...state, data: result, readError: clearError ? "" : state.readError }));
      }
      return result;
    } catch (cause) {
      // 读取失败只写读取错误槽，绝不覆盖写入待核对提示。
      if (valid()) {
        notePollResult(id, false);
        update(id, state => ({ ...state, readError: `无法读取会话推理设置：${harnessErrorText(cause)}。请重新连接或重新加载会话后再试。` }));
      }
      throw cause;
    }
  }, [update, notePollResult]);

  const refresh = useCallback(async () => {
    const { threadId: id, connected: available } = current.current;
    // 断连时不能静默返回：用户点了「重新加载」，必须知道为什么没有变化。
    const target = reasoningTarget("读取", id, available);
    if (!target.ok) { if (id) update(id, { readError: target.notice }); return; }
    try { await load(target.threadId, true); } catch { /* 原因已写入该会话状态 */ }
  }, [load, update]);

  // 通知切换只改变展示的会话；每个会话首次进入时读取自己的设置，不重置其他会话。
  useEffect(() => {
    if (threadId && connected) void load(threadId, false).catch(() => { /* 原因已写入该会话状态 */ });
  }, [threadId, connected, load]);

  useEffect(() => {
    const unsubscribe = window.boss?.onNotification(raw => {
      const event = raw as { method?: string; params?: { threadId?: string; deletedThreadId?: string } };
      if (event.method === "thread/deleted") {
        // 删除通知用 deletedThreadId；先于通用 id 提取，否则遗忘永远不可达。
        const deleted = event.params?.deletedThreadId;
        if (typeof deleted === "string" && current.current.connected) forget(deleted);
        return;
      }
      const id = event.params?.threadId;
      if (!id || !current.current.connected) return;
      if (!["thread/reasoning/updated", "thread/model/updated", "turn/started", "turn/completed", "context/compactionStarted", "context/compactionCompleted", "context/compactionFailed"].includes(event.method ?? "")) return;
      // 当前会话与仍在保存的会话都需要刷新；其他会话切回时会自行读取。
      if (id !== current.current.threadId && !saving.current.has(id)) return;
      void load(id, false).catch(() => { /* 原因已写入该会话状态 */ });
    });
    return () => unsubscribe?.();
  }, [forget, load]);

  // 断连后旧连接上的请求不会再有回执：解除在途锁，避免重连后一直显示保存中。
  useEffect(() => {
    if (connected) return;
    epoch.current += 1;
    saving.current.clear();
    forgotten.current.clear();
    for (const id of Object.keys(stateRef.current)) update(id, state => ({ ...state, pending: false }));
  }, [connected, update]);

  // 断连或卸载时停掉全部摘要轮询：只依赖 stopPoll（稳定引用），重连时本 effect 重挂载但不清轮询，
  // 断连时清掉所有定时器，重连后由摘要激活的 effect 按当前状态重新串行调度。
  useEffect(() => () => {
    for (const id of Array.from(poll.current.keys())) stopPoll(id);
  }, [stopPoll]);

  const currentState = threadId ? states[threadId] : undefined;
  const summaryData = currentState?.data;
  useEffect(() => {
    // 摘要模型仍激活时反复回读，直到保留的摘要模型不再限制会话选择。
    const active = connected && threadId !== null && !!summaryData && summaryData.threadId === threadId && summaryData.summaryActive;
    if (!active || poll.current.has(threadId!)) return;
    // 串行调度：同一时间只有一个在途读取；成功恢复 1 秒，失败按 2 / 4 / 8 / 10 秒退避。
    const entry = { timer: null as ReturnType<typeof setTimeout> | null };
    poll.current.set(threadId!, entry);
    const id = threadId!;
    const schedule = (delay: number) => {
      entry.timer = setTimeout(() => {
        entry.timer = null;
        // 已删除或断连时不再发起读取；重连后由本 effect 重新调度。
        if (!current.current.connected || forgotten.current.has(id)) { stopPoll(id); return; }
        // 退避计数由 load 经 notePollResult 维护：成功归零、失败累加，跨重挂载保留。
        // 摘要是否仍激活在读取结算后判定：读取会更新 data，结算后再看 summaryActive 才能停止。
        load(id, false).then(
          result => {
            const summary = result;
            const stillActive = !forgotten.current.has(id) && summary.threadId === id && summary.summaryActive;
            if (!stillActive) { stopPoll(id); return; }
            schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, true));
          },
          () => {
            const state = stateRef.current[id];
            const summary = state?.data;
            const stillActive = current.current.connected && !forgotten.current.has(id) && !!summary && summary.threadId === id && summary.summaryActive;
            if (!stillActive) { stopPoll(id); return; }
            schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, false));
          },
        );
      }, delay);
    };
    schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, false));
    return () => stopPoll(id);
  }, [summaryData, threadId, connected, load, stopPoll]);

  const select = useCallback(async (effort: string | null) => {
    const { threadId: id, connected: available } = current.current;
    // 档位按钮在 Composer 里没有按连接状态禁用，断连时点击必须给出可见原因。
    const target = reasoningTarget("保存", id, available);
    if (!target.ok) { if (id) update(id, { readError: target.notice }); return; }
    if (saving.current.has(target.threadId)) return;
    const connectionEpoch = epoch.current;
    saving.current.add(target.threadId);
    update(target.threadId, { pending: true, readError: "", writeError: "" });
    try {
      await setThreadReasoning(target.threadId, effort);
      // 会话在保存途中被删除：回执不再触发回读，也不写回任何状态。
      if (epoch.current !== connectionEpoch || forgotten.current.has(target.threadId)) return;
      await load(target.threadId, true);
    } catch (cause) {
      if (epoch.current !== connectionEpoch || forgotten.current.has(target.threadId)) return;
      try {
        const actual = await load(target.threadId, false);
        if (epoch.current === connectionEpoch) {
          // 档位已经是目标值：保存实际成功，只是回执或首次回读失败；清除本轮读取错误。
          update(target.threadId, actual.effort === effort
            ? { writeError: "" }
            : { writeError: `设置未确认：${harnessErrorText(cause)}。请核对当前档位后再选择；没有自动重试。` });
        }
      } catch (verifyError) {
        if (epoch.current === connectionEpoch) {
          update(target.threadId, { writeError: `设置结果待核对：${harnessErrorText(cause)}；读取当前档位也失败（${harnessErrorText(verifyError)}）。重新连接后请核对；没有自动重试。` });
        }
      }
    } finally {
      if (epoch.current === connectionEpoch) {
        saving.current.delete(target.threadId);
        update(target.threadId, { pending: false });
      }
    }
  }, [load, update]);

  const state = threadId ? states[threadId] ?? initial() : initial();
  return {
    data: connected && state.data?.threadId === threadId ? state.data : null,
    pending: state.pending,
    // 写入待核对优先展示，其次是读取错误；两槽合并为界面上的单一提示。
    error: state.writeError || state.readError,
    refresh,
    select,
  };
}
