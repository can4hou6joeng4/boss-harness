#!/usr/bin/env python3
"""核对自动压缩覆盖从取出、消耗、明确拒绝恢复到读取竞态与迟到回执的完整语义。

覆盖只作用于本会话下一条发送：`take` 在请求发出前移除并复位表单。发送被内核明确
拒绝时回合没有启动，覆盖必须写回；回执未知或成功则保持已消耗。恢复只对取出时的
同一份覆盖、同一单调戳生效；期间重新应用、清除、再次取用或会话删除都递增戳，使
迟到的旧回执失效。读取默认值的回执按读取起点的编辑版本与手动改动标记判定，不覆盖
读取期间的用户编辑，也不跨会话泄漏。

结构侧固定源码字面量与首次出现顺序；行为侧把真实 `useAutoCompaction.ts` 与
`compactionDraft.ts` 复制到临时目录、把 `react` / 协议 / 内核桥替换为桩，由 Node
直接加载真实模块并驱动：读取竞态（编辑中收到旧快照、关闭作废在途回执）、迟到回执
（覆盖对象不匹配、戳不匹配、重复恢复被拒）、apply/clear/take/删除的戳单调性、按会话
隔离与正常接受路径。脚本内置变异探针：临时把守卫改坏（去掉编辑版本比较、去掉戳比较、
去掉改动标记判定、去掉读取取消、去掉取出后复位表单、去掉恢复的覆盖对象比较），
运行时用例必须转红——探针全部失败才认为守卫有效。变异抵抗内建于本脚本，不留测试
夹具进入仓库。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "apps/desktop/src/renderer/src/data/useAutoCompaction.ts"
DRAFT = "apps/desktop/src/renderer/src/data/compactionDraft.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

EXPECTED_BEHAVIOR = 43

MODULE_FRAGMENTS = (
    "const consumed = useRef(new Map<string, { policy: TurnAutoCompactionOverride; stamp: number }>());",
    "const stamps = useRef(new Map<string, number>());",
    "const stampOf = (id: string) => {",
    "consumed.current.set(id, { policy: pending, stamp: stampOf(id) });",
    "consumed.current.delete(threadId);",
    "consumed.current.delete(id);",
    "stamps.current.delete(id);",
    "const restore = useCallback((id: string, policy: TurnAutoCompactionOverride | undefined) => {",
    "if (!policy) return;",
    "const record = consumed.current.get(id);",
    "if (!record || record.policy !== policy || record.stamp !== stamps.current.get(id)) return;",
    "const next = { ...overridesRef.current, [id]: policy };",
    "const restored = draftFrom(policy);",
    "setEnabled, setTriggerPercent, setKeepRecentTokens, apply, clear, take, restore,",
)

APP_FRAGMENTS = (
    "const override = autoCompaction.take(id);",
    "const accepted = await sendTurn(id, text, clientId, model, skillIds, override);",
    "autoCompaction.restore(id, override);",
    "const policy = autoCompaction.take(session.id);",
    "if (isHarnessRpcRejection(cause)) autoCompaction.restore(session.id, policy);",
    "throw cause;",
)

# 读取默认值的回执必须按读取起点的编辑版本与手动改动标记判定，两者缺一不可。
READ_GUARD = "if (editVersion.current === versionAtStart && !dirtyThreads.current.has(threadId)) {"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _slice(text: str, start_marker: str, end_marker: str, label: str) -> str:
    start = text.find(start_marker)
    if start < 0:
        raise ValueError(f"{label} 缺少：{start_marker}")
    end = text.find(end_marker, start)
    if end < 0:
        raise ValueError(f"{label} 缺少收尾标记：{end_marker}")
    return text[start:end]


def _check_structure() -> int:
    module = _read(MODULE)
    app = _read(APP)
    checked = _expect(MODULE_FRAGMENTS, module, MODULE)
    checked += _expect(APP_FRAGMENTS, app, APP)

    restore = _slice(module, "const restore = useCallback(", "\n  }, []);", MODULE)
    if "dirtyThreads.current" in restore or "sessionDrafts.current" in restore:
        raise ValueError(f"{MODULE} 的恢复不得重建草稿或改动标记")
    if "take(" in restore:
        raise ValueError(f"{MODULE} 的恢复不得重新取用覆盖")
    if "setError(" in restore:
        raise ValueError(f"{MODULE} 的恢复不得改写失败提示")
    checked += 1

    take = _slice(module, "const take = useCallback(", "\n  }, [defaults]);", MODULE)
    registered = take.find("consumed.current.set(id,")
    removed = take.find("overridesRef.current = rest;")
    if registered < 0 or removed < 0 or registered < removed:
        raise ValueError(f"{MODULE} 的取用必须登记本次消耗后再移除覆盖")
    checked += 1

    send = _slice(app, "const send = useCallback", "const handleStartSessionWithPrompt", APP)
    take_index = send.find("const override = autoCompaction.take(id);")
    request_index = send.find("await sendTurn(")
    reject_index = send.find("rejected = isHarnessRpcRejection(cause);")
    restore_index = send.find("autoCompaction.restore(id, override);")
    if min(take_index, request_index, reject_index, restore_index) < 0 or not (
        take_index < request_index < reject_index < restore_index
    ):
        raise ValueError(f"{APP} 的直接发送必须按「取出 → 发送 → 判定拒绝 → 恢复」处理覆盖")
    checked += 1
    rejected_block = _slice(send, "if (rejected) {", "}", APP)
    if "autoCompaction.restore(id, override);" not in rejected_block:
        raise ValueError(f"{APP} 的覆盖恢复必须在明确拒绝分支内")
    if send.count("autoCompaction.restore(") != 1:
        raise ValueError(f"{APP} 的直接发送只应在明确拒绝时恢复一次覆盖")
    checked += 1

    queue = _slice(app, "const handleQueueMessage = useCallback", "const handleCheckQueueSubmission", APP)
    if queue.count("autoCompaction.restore(session.id, policy);") != 1:
        raise ValueError(f"{APP} 的排队发送只应恢复一次覆盖")
    if "if (isHarnessRpcRejection(cause))" not in queue:
        raise ValueError(f"{APP} 的排队发送只有在明确拒绝时恢复覆盖")
    if "throw cause;" not in queue:
        raise ValueError(f"{APP} 的排队发送恢复后必须继续抛出原错误")
    if queue.count("queueFollowUp(") != 1:
        raise ValueError(f"{APP} 的排队发送回执未确认时不得自动重发")
    if queue.count("queueReads.current.issue(session.id)") != 1 or queue.count("listQueue(session.id)") != 1:
        raise ValueError(f"{APP} 的排队发送非拒绝异常必须按读取守卫重读一次队列")
    if "read.commit(() => applyQueuePage(page, session.id))" not in queue:
        raise ValueError(f"{APP} 的排队发送重读回执必须经读取守卫提交")
    if "catch { /* 重读失败不掩盖原提交错误" not in queue:
        raise ValueError(f"{APP} 的排队发送重读失败不得掩盖原提交错误")
    checked += 2

    # 读取默认值的回执判定必须同时含编辑版本比较与改动标记判定，缺一不可。
    if module.count(READ_GUARD) != 1:
        raise ValueError(f"{MODULE} 的读取回执判定必须唯一且同时含编辑版本与改动标记")
    read_effect = _slice(
        module, "const versionAtStart = editVersion.current;", ".finally(", MODULE)
    if "let cancelled = false;" not in read_effect and "cancelled" not in read_effect:
        raise ValueError(f"{MODULE} 的读取回执必须在关闭或切换时作废在途结果")
    if "if (cancelled) return;" not in read_effect:
        raise ValueError(f"{MODULE} 的读取回执被作废后不得改写默认值、错误或读取态")
    checked += 2
    return checked


# --- 行为侧：把真实模块复制到临时目录，替换 react / 协议 / 内核桥为桩，Node 直接加载 ---

REACT_STUB = r"""
// 最小 React hook 运行时：槽位式身份、依赖门控 effect、可重渲染。
// 只实现 useAutoCompaction 用到的四个 hook，语义与 React 一致（同一次渲染里
// useState 返回同一槽位、useEffect 仅在依赖变化后于渲染提交后运行）。
let currentFiber = null;
let slotIndex = 0;
const pendingEffects = [];
let renderScheduled = false;

export function __beginRender(fiber) { currentFiber = fiber; slotIndex = 0; effectFiber = fiber; }
export function __endRender() {
  currentFiber = null;
}
// 渲染提交后执行依赖变化的 effect：先运行槽位里登记的上一轮清理，再运行新一轮
// 并登记其清理返回值；effect 内再触发的 setState 由驱动重渲染。
let effectFiber = null;
export function __flushEffects() {
  const effects = pendingEffects.slice();
  pendingEffects.length = 0;
  const fiber = effectFiber;
  for (const effect of effects) {
    const slot = fiber.slots[effect.index];
    if (slot && typeof slot.cleanup === "function") {
      const cleanup = slot.cleanup;
      slot.cleanup = null;
      cleanup();
    }
    const cleanup = effect.run();
    if (slot) slot.cleanup = typeof cleanup === "function" ? cleanup : null;
  }
  return effects.length;
}
export function __scheduleRender() { renderScheduled = true; }
export function __drainScheduled() { const value = renderScheduled; renderScheduled = false; return value; }

export function useState(initial) {
  const fiber = currentFiber;
  const index = slotIndex++;
  if (!(index in fiber.slots)) {
    fiber.slots[index] = { value: typeof initial === "function" ? initial() : initial };
  }
  const slot = fiber.slots[index];
  const setValue = (next) => {
    const value = typeof next === "function" ? next(slot.value) : next;
    if (Object.is(value, slot.value)) return;
    slot.value = value;
    __scheduleRender();
  };
  return [slot.value, setValue];
}

export function useRef(initial) {
  const fiber = currentFiber;
  const index = slotIndex++;
  if (fiber.slots[index] === undefined) fiber.slots[index] = { current: initial };
  return fiber.slots[index];
}

export function useCallback(fn, deps) {
  const fiber = currentFiber;
  const index = slotIndex++;
  const previous = fiber.slots[index];
  if (!previous || !__sameDeps(previous.deps, deps)) {
    fiber.slots[index] = { deps, fn };
  }
  return fiber.slots[index].fn;
}

export function useEffect(run, deps) {
  const fiber = currentFiber;
  const index = slotIndex++;
  const previous = fiber.slots[index];
  if (!previous || !__sameDeps(previous.deps, deps)) {
    // 清理函数登记在槽位上，跨渲染保留：提交时先执行上一轮清理再运行新一轮。
    fiber.slots[index] = { deps, cleanup: previous ? previous.cleanup ?? null : null };
    pendingEffects.push({ index, run });
  } else {
    fiber.slots[index] = { deps, cleanup: previous.cleanup ?? null };
  }
}

function __sameDeps(a, b) {
  if (a === undefined || b === undefined) return a === b;
  if (a.length !== b.length) return false;
  for (let index = 0; index < a.length; index += 1) if (!Object.is(a[index], b[index])) return false;
  return true;
}
"""

PROTOCOL_STUB = r"""
export {};
"""

BRIDGE_STUB = r"""
export const bridge = {
  configReads: [],
};
export function harnessErrorText(error) {
  return error instanceof Error ? error.message : String(error);
}
export function readConfig() {
  let resolveRead;
  let rejectRead;
  const promise = new Promise((resolve, reject) => { resolveRead = resolve; rejectRead = reject; });
  bridge.configReads.push({ resolve: resolveRead, reject: rejectRead, promise });
  return promise;
}
"""

SHARED_STUB = r"""
export function codePointLength(value) {
  let length = 0;
  for (const _ of String(value)) length += 1;
  return length;
}
"""

HARNESS = r"""
import { __beginRender, __endRender, __flushEffects, __drainScheduled } from "./react.ts";
import { useAutoCompaction } from "./useAutoCompaction.ts";
import { bridge } from "./harnessBridge.ts";

let passed = 0;
function expect(label, condition) {
  if (!condition) { console.error(`FAIL ${label}`); process.exit(1); }
  passed += 1;
}

// 通知桩：记录订阅者，供驱动 thread/deleted 通知。
const notificationSubscribers = [];
globalThis.window = {
  boss: {
    onNotification(callback) {
      notificationSubscribers.push(callback);
      return () => {
        const index = notificationSubscribers.indexOf(callback);
        if (index >= 0) notificationSubscribers.splice(index, 1);
      };
    },
  },
};
function notifyDeleted(threadId) {
  for (const callback of notificationSubscribers.slice()) {
    callback({ method: "thread/deleted", params: { deletedThreadId: threadId } });
  }
  settleSync();
}

// 单一 fiber 承载整个驱动：渲染循环按 React 语义重放 hook，effect 仅在依赖变化后运行。
// 渲染分两个阶段：先完整跑一遍 hook 收集本次 effect，再统一执行（React 的 commit 语义）。
const fiber = { slots: [] };
let threadId = "t1";
let open = true;
let connected = true;
let controller = null;

function render() {
  __beginRender(fiber);
  controller = useAutoCompaction(threadId, open, connected);
  __endRender();
}
// 一轮 = 一次 hook 重放 + 提交后执行依赖变化的 effect；effect 内再触发的
// setState 由同一循环收敛。
function renderOnce() {
  __beginRender(fiber);
  controller = useAutoCompaction(threadId, open, connected);
  __endRender();
  __flushEffects();
}
function settleSync() {
  renderOnce();
  let guard = 0;
  while (__drainScheduled() && guard < 100) { renderOnce(); guard += 1; }
  if (guard >= 100) { console.error("FAIL 渲染循环未收敛"); process.exit(1); }
}
// 内核桥的回执经微任务送达：settle 先清空微任务队列，再收敛回执触发的重渲染。
async function settle() {
  await Promise.resolve();
  await Promise.resolve();
  settleSync();
}
// 动作执行在最新 controller 上并返回其结果；settle 先重渲染一次再收敛排队的
// setState 与 effect，驱动随后观察的都是最新一轮渲染的 controller。
function act(action) {
  const result = action(controller);
  settleSync();
  return result;
}

await settle();

const policy = (enabled, trigger, keep) => ({ enabled, triggerPercent: trigger, keepRecentTokens: keep });

// —— 场景 1：正常接受路径（apply → take → restore 明确拒绝 → 再次 take 生效）——
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("55"));
act(() => controller.setKeepRecentTokens("9000"));
act(() => controller.apply());
expect("apply 后表单同步为已应用值",
  controller.draft.enabled === false && controller.draft.triggerPercent === "55" && controller.draft.keepRecentTokens === "9000");
const firstPolicy = act(() => controller.take("t1"));
expect("take 返回本次覆盖", firstPolicy && firstPolicy.enabled === false && firstPolicy.triggerPercent === 55);
expect("take 后表单复位到内核默认占位",
  controller.draft.enabled === true && controller.draft.triggerPercent === "80" && controller.draft.keepRecentTokens === "20000");
expect("take 后覆盖不再挂起", controller.active === undefined);
act(() => controller.restore("t1", firstPolicy));
expect("明确拒绝后覆盖写回", controller.active === firstPolicy);
expect("写回后表单恢复覆盖值",
  controller.draft.enabled === false && controller.draft.triggerPercent === "55");
const secondPolicy = act(() => controller.take("t1"));
expect("写回后可再次取用", secondPolicy === firstPolicy);
expect("再次取用后覆盖清空", controller.active === undefined);

// —— 场景 2：迟到回执——恢复的覆盖对象不是取出时那一份，拒绝 ——
act(() => controller.apply());
const taken2 = act(() => controller.take("t1"));
act(() => controller.restore("t1", policy(true, 1, 1)));
expect("覆盖对象不匹配的迟到回执被拒", controller.active === undefined);

// —— 场景 3：恢复守卫的覆盖对象比较——陈旧回执不得顶替已应用的新覆盖 ——
act(() => controller.setEnabled(true));
act(() => controller.setTriggerPercent("61"));
act(() => controller.apply());
const policy3 = controller.active;
const taken3 = act(() => controller.take("t1"));
act(() => controller.restore("t1", taken3));
expect("首次恢复生效", controller.active === taken3);
// 恢复写回后再次应用新覆盖；此时旧回执若绕过覆盖对象比较，会顶替新覆盖。
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("62"));
act(() => controller.apply());
const fresh3 = controller.active;
act(() => controller.restore("t1", taken3));
expect("陈旧回执不得顶替已应用的新覆盖", controller.active === fresh3 && controller.active !== taken3);

// —— 场景 4：取出后重新应用（戳递增）→ 旧回执被拒，新覆盖保持 ——
act(() => controller.apply());
const taken4 = act(() => controller.take("t1"));
act(() => controller.setEnabled(true));
act(() => controller.setTriggerPercent("70"));
act(() => controller.apply());
const fresh4 = controller.active;
expect("重新应用产生新的覆盖对象", fresh4 !== undefined && fresh4 !== taken4);
act(() => controller.restore("t1", taken4));
expect("重新应用后旧回执被拒", controller.active === fresh4);
// 同值重新应用：覆盖对象与旧回执相同，只有单调戳比较能识别这是新一轮应用。
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("62"));
act(() => controller.apply());
const taken4b = act(() => controller.take("t1"));
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("62"));
act(() => controller.apply());
const fresh4b = controller.active;
expect("同值重新应用产生新的覆盖对象", fresh4b !== undefined && fresh4b !== taken4b);
act(() => controller.restore("t1", taken4b));
expect("同值重新应用后旧回执被戳比较拒绝", controller.active === fresh4b);

// —— 场景 5：取出后清除（戳递增）→ 旧回执不得复活覆盖 ——
act(() => controller.apply());
const taken5 = act(() => controller.take("t1"));
act(() => controller.clear());
expect("clear 后覆盖清空", controller.active === undefined);
act(() => controller.restore("t1", taken5));
expect("clear 后旧回执被拒", controller.active === undefined);
// 清除后重新应用同值覆盖：覆盖对象与旧回执相同，只有戳比较能拒绝旧回执。
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("63"));
act(() => controller.apply());
const taken5b = act(() => controller.take("t1"));
act(() => controller.clear());
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("63"));
act(() => controller.apply());
const fresh5 = controller.active;
expect("清除后重新应用产生新的覆盖对象", fresh5 !== undefined && fresh5 !== taken5b);
act(() => controller.restore("t1", taken5b));
expect("清除后旧回执被戳比较拒绝", controller.active === fresh5);

// —— 场景 6：取出后再次取用——无覆盖可取时不产生新的消耗记录，旧回执不受影响 ——
act(() => controller.apply());
const taken6 = act(() => controller.take("t1"));
act(() => controller.take("t1"));
act(() => controller.restore("t1", taken6));
expect("空取用不影响原回执的恢复", controller.active === taken6);
// 隔离场景前清掉 t1 的残留覆盖，避免前序场景的覆盖泄漏进按会话隔离判定。
act(() => controller.clear());
expect("隔离场景前 t1 无残留覆盖", controller.active === undefined);

// —— 场景 7：按会话隔离——t2 的编辑与恢复不影响 t1 ——
threadId = "t2"; open = true; connected = true;
await settle();
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("33"));
act(() => controller.apply());
const t2Policy = controller.active;
expect("t2 覆盖只挂在 t2", controller.active === t2Policy);
threadId = "t1";
await settle();
expect("切回 t1 看不到 t2 的覆盖", controller.active === undefined);
act(() => controller.restore("t2", t2Policy));
expect("对 t2 的恢复不影响 t1", controller.active === undefined);
threadId = "t2";
await settle();
expect("t2 的覆盖仍在", controller.active === t2Policy);
threadId = "t1";
await settle();

// 读取默认值只在面板打开、已连接且选中会话时发起；关闭再打开触发新一轮读取。
async function reopenPanel() {
  open = false; await settle();
  open = true; await settle();
  return bridge.configReads[bridge.configReads.length - 1];
}

// —— 场景 8：读取竞态——读取在途时用户继续编辑，旧快照不得覆盖新编辑 ——
// 打开面板发起读取；回执送达前手动编辑（不应用，改动标记置位、编辑版本前进）；
// 回执携带的内核默认值只更新展示值，不得改写编辑中的草稿。
threadId = "t9";
await settle();
act(() => controller.clear());
const inFlight = await reopenPanel();
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("42"));
inFlight.resolve({ autoCompaction: policy(true, 80, 20000) });
await settle();
expect("读取期间的新编辑不被旧快照覆盖",
  controller.draft.enabled === false && controller.draft.triggerPercent === "42");
expect("回执仍更新内核默认值供展示", controller.defaults !== undefined && controller.defaults.triggerPercent === 80);

// —— 场景 8b：读取竞态——会话切换作废旧读取——旧会话回执不得改写新会话状态 ——
// 在 t16 打开面板发起读取；回执未送达即断连（cancelled 置位），连回后 t16 发起
// 新一轮读取并送达；此时旧回执再送达，编辑版本恰好未前进、t16 也不在改动标记里，
// cancelled 判定是唯一防线：旧会话的默认值与草稿都不得被改写。
threadId = "t16";
await settle();
act(() => controller.clear());
const inFlight8b = await reopenPanel();
connected = false;
await settle();
connected = true;
await settle();
const inFlight8fresh = bridge.configReads[bridge.configReads.length - 1];
inFlight8fresh.resolve({ autoCompaction: policy(false, 66, 6600) });
await settle();
inFlight8b.resolve({ autoCompaction: policy(true, 87, 7000) });
await settle();
expect("切换会话后旧读取回执不更新默认值",
  controller.defaults !== undefined && controller.defaults.triggerPercent === 66);
expect("切换会话后旧读取回执不改写新会话草稿",
  controller.draft.enabled === false && controller.draft.triggerPercent === "66" && controller.draft.keepRecentTokens === "6600");

// —— 场景 8c：读取竞态——断连复位后的在途回执仍被改动标记挡住 ——
// 打开面板发起读取；回执送达前编辑草稿并断连再连回（断连分支不复位编辑版本，
// 重连也不发起新读取）；迟到的回执既不得改写编辑中的草稿，也不得更新默认值。
threadId = "t15";
await settle();
act(() => controller.clear());
const inFlight8c = await reopenPanel();
act(() => controller.setEnabled(false));
act(() => controller.setTriggerPercent("44"));
connected = false;
await settle();
connected = true;
await settle();
inFlight8c.resolve({ autoCompaction: policy(true, 88, 8000) });
await settle();
expect("断连重连后的在途回执不改写编辑中的草稿",
  controller.draft.enabled === false && controller.draft.triggerPercent === "44");
expect("断连重连后的在途回执不更新默认值",
  controller.defaults === undefined || controller.defaults.triggerPercent !== 88);

// —— 场景 9：读取竞态——没有编辑时回执按语义同步草稿 ——
// 全新会话从未编辑：干净读取的回执必须把草稿同步为内核默认值。
threadId = "t14";
await settle();
const inFlight2 = await reopenPanel();
inFlight2.resolve({ autoCompaction: policy(false, 64, 12345) });
await settle();
expect("未编辑时回执同步草稿",
  controller.draft.enabled === false && controller.draft.triggerPercent === "64" && controller.draft.keepRecentTokens === "12345");

// —— 场景 10：读取竞态——关闭面板作废在途回执 ——
// 全新会话的读取仍在途时关闭面板：迟到的回执既不得写入默认值，也不得改写草稿。
threadId = "t13";
await settle();
act(() => controller.clear());
const inFlight3 = await reopenPanel();
open = false; await settle();
inFlight3.resolve({ autoCompaction: policy(true, 91, 5000) });
await settle();
expect("关闭后的在途回执不更新默认值", controller.defaults === undefined || controller.defaults.triggerPercent !== 91);
expect("关闭后的在途回执不改写草稿", controller.draft.triggerPercent !== "91");
open = true; await settle();

// —— 场景 11：读取失败——错误如实呈现且不改草稿 ——
threadId = "t12";
await settle();
act(() => controller.clear());
const inFlight4 = await reopenPanel();
act(() => controller.setTriggerPercent("58"));
inFlight4.reject(new Error("boom"));
await settle();
expect("读取失败呈现错误", controller.error.includes("boom"));
expect("读取失败保留用户编辑", controller.draft.triggerPercent === "58");

// —— 场景 12：会话删除——删除通知遗忘当前会话的覆盖、草稿与改动标记 ——
threadId = "t1";
await settle();
act(() => controller.clear());
act(() => controller.apply());
const beforeDelete = controller.active;
expect("删除前确有覆盖", beforeDelete !== undefined);
notifyDeleted("t1");
expect("删除通知清除已应用覆盖", controller.active === undefined);
expect("删除通知复位当前会话表单",
  controller.draft.enabled === true && controller.draft.triggerPercent === "80");
// 删除后迟到的拒绝回执不得复活覆盖：删除时 consumed 与戳一并清除。
act(() => controller.restore("t1", beforeDelete));
expect("删除后旧回执不得复活覆盖", controller.active === undefined);
// 删除未确认时的未应用草稿也一并遗忘：重新编辑属于新状态。
act(() => controller.setTriggerPercent("17"));
expect("删除后重新编辑生效", controller.draft.triggerPercent === "17");

// —— 场景 13：正常消耗语义——take 后不恢复，覆盖保持已消耗 ——
act(() => controller.apply());
act(() => controller.take("t1"));
expect("回执未知 / 成功路径不恢复", controller.active === undefined);
act(() => controller.restore("t1", beforeDelete));
expect("无 consumed 记录时恢复被拒", controller.active === undefined);

console.log(`PASS ${passed}`);
"""


def _rewrite_module(source: str) -> str:
    rewritten = source
    for original, stub in (
        ('from "react"', 'from "./react.ts"'),
        ('from "@boss-harness/protocol"', 'from "./protocol.ts"'),
        ('from "@boss-harness/shared"', 'from "./shared.ts"'),
        ('from "./harnessBridge"', 'from "./harnessBridge.ts"'),
        ('from "./compactionDraft"', 'from "./compactionDraft.ts"'),
    ):
        if original not in rewritten:
            raise ValueError(f"{MODULE} 的导入结构已变化，需要更新桩：{original}")
        rewritten = rewritten.replace(original, stub)
    return rewritten


# 变异探针：把守卫改坏后运行时用例必须失败。每项为 (名称, 原文, 替换)。
MUTANTS = (
    # 读取回执守卫：去掉编辑版本判定后，在途编辑被旧快照覆盖（场景 8 检出）；
    # 去掉改动标记判定后，会话切换后的陈旧回执改写新会话状态（场景 8b 检出）。
    ("读取回执不比较编辑版本",
     "if (editVersion.current === versionAtStart && !dirtyThreads.current.has(threadId)) {",
     "if (false && !dirtyThreads.current.has(threadId)) {"),
    ("读取回执不检查改动标记",
     "if (editVersion.current === versionAtStart && !dirtyThreads.current.has(threadId)) {",
     "if (editVersion.current === versionAtStart && false) {"),
    # 恢复守卫：去掉覆盖对象比较后，陈旧回执可改写刚应用的新覆盖。
    ("恢复不比较覆盖对象",
     "if (!record || record.policy !== policy || record.stamp !== stamps.current.get(id)) return;",
     "if (!record || record.stamp !== stamps.current.get(id)) return;"),
    # 戳单调性：stampOf 不再登记新戳时，恢复守卫的戳比较永远匹配，必被检出。
    ("戳不登记新值",
     "const next = (stamps.current.get(id) ?? 0) + 1;\n    stamps.current.set(id, next);\n    return next;",
     "return 1;"),
    ("取出不复位表单",
     "if (lastThread.current === id) {\n      const reset = resetAutoCompactionDraft(defaults);\n      draftRef.current = reset;\n      setDraft(reset);\n    }\n    return pending;",
     "return pending;"),
    ("读取不作废在途回执",
     "if (cancelled) return;",
     "if (false) return;"),
)


def _materialize(folder: Path, module_source: str) -> None:
    (folder / "react.ts").write_text(REACT_STUB, encoding="utf-8")
    (folder / "protocol.ts").write_text(PROTOCOL_STUB, encoding="utf-8")
    (folder / "harnessBridge.ts").write_text(BRIDGE_STUB, encoding="utf-8")
    (folder / "shared.ts").write_text(SHARED_STUB, encoding="utf-8")
    (folder / "compactionDraft.ts").write_text(
        _read(DRAFT).replace('from "@boss-harness/protocol"', "from \"./protocol.ts\""),
        encoding="utf-8",
    )
    (folder / "useAutoCompaction.ts").write_text(_rewrite_module(module_source), encoding="utf-8")
    (folder / "harness.mjs").write_text(HARNESS, encoding="utf-8")


def _run_node(folder: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["node", "--no-warnings", "--experimental-strip-types", str(folder / "harness.mjs")],
        capture_output=True, text=True, timeout=120,
    )


def _check_behaviors() -> int:
    module_source = _read(MODULE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        _materialize(folder, module_source)
        completed = _run_node(folder)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("自动压缩覆盖运行时用例失败：" + detail)
    if f"PASS {EXPECTED_BEHAVIOR}" not in completed.stdout:
        raise ValueError(f"自动压缩覆盖运行时用例数量不符：{completed.stdout.strip()}")
    return EXPECTED_BEHAVIOR


def _check_mutations() -> int:
    module_source = _read(MODULE)
    survived = []
    for label, original, replacement in MUTANTS:
        if module_source.count(original) < 1:
            raise ValueError(f"变异目标已变化，无法注入「{label}」")
        mutated = module_source.replace(original, replacement, 1)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            _materialize(folder, mutated)
            completed = _run_node(folder)
        if completed.returncode == 0:
            survived.append(label)
    if survived:
        raise ValueError("守卫被破坏后运行时用例仍通过（变异未被检出）：" + "、".join(survived))
    return len(MUTANTS)


def _check_documentation(structure: int, behavior: int, mutants: int) -> None:
    docs = _read(DOCS)
    if "`check_compaction_override.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_compaction_override.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_compaction_override.py 检查 {summary}")
    if f"{mutants} 项变异探针" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_compaction_override.py 内置 {mutants} 项变异探针")
    for fragment in ("真实", "hook 运行时", "读取竞态", "迟到回执"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_compaction_override.py 小节缺少「{fragment}」说明")


def check_compaction_override() -> tuple[int, int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    mutants = _check_mutations()
    _check_documentation(structure, behavior, mutants)
    return structure, behavior, mutants


def main() -> int:
    try:
        structure, behavior, mutants = check_compaction_override()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"自动压缩覆盖恢复核对失败，{error}", file=sys.stderr)
        return 2
    print(f"自动压缩覆盖恢复一致：{structure} 项结构、{behavior} 项行为、{mutants} 项变异探针")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
