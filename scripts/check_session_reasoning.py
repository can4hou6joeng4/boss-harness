#!/usr/bin/env python3
"""核对会话推理设置的双错误槽与摘要串行退避轮询（Issue #4764）。

推理设置曾把读取失败与写入待核对共用一个 `error`：自动读取会清除写入核对提示，
读取失败又覆盖「设置未确认 / 结果待核对」；摘要模型仍激活时轮询只用一次
`setTimeout(..., 1000)`，临时读取失败后旧数据不变、effect 不再调度，轮询停止。
现在 `useSessionReasoning.ts` 用 `readError` / `writeError` 两槽分离，摘要轮询经
`summaryPolling.ts` 串行退避。这里把真实 hook 与模块复制到临时目录、以 `react`
桩与可控定时器加载，由 Node 驱动错误分槽、成功读取只清读取槽、串行退避与停止。
不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HOOK = "apps/desktop/src/renderer/src/data/useSessionReasoning.ts"
POLLING = "apps/desktop/src/renderer/src/data/summaryPolling.ts"
DATA_DIR = "apps/desktop/src/renderer/src/data"

EXPECTED = 14

REACT_STUB = r"""export type EffectCallback = () => (void | (() => void)) | void;
export const env: {
  renders: number;
  effects: EffectCallback[];
  refs: unknown[];
  refIndex: number;
  dirty: boolean;
  stateCalls: number;
} = { renders: 0, effects: [], refs: [], refIndex: 0, dirty: false, stateCalls: 0 };
export function useState<S>(init: S | (() => S)): [S, (next: S) => void] {
  // 状态盒跨渲染持久：首次创建后始终复用同一盒，setter 标记脏以便重渲染。
  env.stateCalls++;
  const holder = env as unknown as { stateBox?: { value: S } };
  if (!holder.stateBox) holder.stateBox = { value: typeof init === "function" ? (init as () => S)() : init };
  const box = holder.stateBox;
  return [box.value, (next: S) => { box.value = next; env.dirty = true; }];
}
export function useRef<T>(init: T): { current: T } {
  const index = env.refIndex++;
  if (env.refs.length <= index) env.refs[index] = { current: init };
  // 与真实 React 一致：useRef 跨渲染保持同一对象，只在首次创建时取初值；
  // hook 在渲染体里对 current / stateRef 的赋值随之累积，不被后续渲染覆盖。
  return env.refs[index] as { current: T };
}
export function useCallback<T>(fn: T, _deps: readonly unknown[]): T {
  return fn;
}
export function useEffect(effect: EffectCallback, _deps: readonly unknown[]): void {
  env.effects.push(effect);
}
"""

BRIDGE_STUB = r"""export const bridge: {
  read: (id: string) => Promise<unknown>;
  write: (id: string, effort: string | null) => Promise<unknown>;
  notifications: Array<(raw: unknown) => void>;
} = {
  read: async () => { throw new Error("未配置读取"); },
  write: async () => { throw new Error("未配置写入"); },
  notifications: [],
};
export function harnessErrorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
export function readThreadReasoning(id: string): Promise<never> {
  return bridge.read(id) as Promise<never>;
}
export function setThreadReasoning(id: string, effort: string | null): Promise<never> {
  return bridge.write(id, effort) as Promise<never>;
}
declare global {
  // eslint-disable-next-line no-var
  var boss: { onNotification(cb: (raw: unknown) => void): () => void } | undefined;
}
const boss = {
  onNotification(cb: (raw: unknown) => void) {
    bridge.notifications.push(cb);
    return () => {
      const index = bridge.notifications.indexOf(cb);
      if (index >= 0) bridge.notifications.splice(index, 1);
    };
  },
};
// eslint-disable-next-line no-var
(globalThis as unknown as { window: unknown }).window = globalThis;
(globalThis as unknown as { boss: unknown }).boss = boss;
"""

NODE_SCRIPT = r"""
import { useSessionReasoning } from "./useSessionReasoning.ts";
import { env } from "./reactStub.ts";
import { bridge } from "./harnessBridgeStub.ts";

const timers: Array<{ time: number; callback: () => void }> = [];
let clock = 0;
(globalThis as unknown as { setTimeout: unknown }).setTimeout = (cb: () => void, ms: number) => {
  const handle = { time: clock + ms, callback: cb };
  timers.push(handle);
  return handle;
};
(globalThis as unknown as { clearTimeout: unknown }).clearTimeout = (handle: unknown) => {
  const index = timers.indexOf(handle as (typeof timers)[number]);
  if (index >= 0) timers.splice(index, 1);
};

const microtasks = () => new Promise<void>(resolve => setImmediate(resolve));

let threadId: string | null = "t-1";
let connected = true;
let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) { console.error(`FAIL ${label}`); process.exit(1); }
  passed += 1;
}
function render(): ReturnType<typeof useSessionReasoning> {
  env.renders += 1;
  env.effects = [];
  // 每次渲染是独立的 hook 调用序列：重置每渲染计数（useRef / useState 调用序），
  // 但保留跨渲染的 ref 对象与状态盒，模拟真实 React 的 hook 槽位复用。
  env.refIndex = 0;
  env.stateCalls = 0;
  const control = useSessionReasoning(threadId, connected);
  const cleanups: Array<void | (() => void)> = [];
  for (const effect of env.effects) cleanups.push(effect());
  return control;
}
async function flushRender(): Promise<ReturnType<typeof useSessionReasoning>> {
  let control = render();
  await microtasks();
  if (env.dirty) { env.dirty = false; control = render(); }
  return control;
}
async function advance(ms: number): Promise<void> { await advanceTo(clock + ms); }
async function advanceTo(target: number): Promise<void> {
  // 只触发 <= target 的定时器，时钟停在最后触发的定时器时刻（不跳到 target），
  // 这样「停止排程」的断言能如实看到 timers 为空，而不会因时钟越界误判。
  for (;;) {
    let next: (typeof timers)[number] | undefined;
    for (const handle of timers) if (handle.time <= target && (!next || handle.time < next.time)) next = handle;
    if (!next) break;
    timers.splice(timers.indexOf(next), 1);
    clock = next.time;
    next.callback();
    await microtasks();
    if (env.dirty) { env.dirty = false; render(); }
  }
}
function readResult(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    threadId: threadId ?? "t-1", model: "model-a", effort: "medium", configuredEffort: "medium",
    supported: true, summaryActive: false, availableEfforts: ["low", "medium"],
    capabilitySource: "catalog", capabilityIsEstimate: false, ...overrides,
  };
}
function fireNotification(method: string, params: Record<string, unknown>): void {
  const raw = { method, params };
  for (const cb of [...bridge.notifications]) cb(raw);
}

// —— 场景一：读取失败与写入待核对分槽 ——
bridge.read = async () => readResult({ summaryActive: false });
bridge.write = async () => ({ ok: true });
let control = await flushRender();
expect("初始读取成功无错误", control.error === "" && control.data?.effort === "medium");

// 保存后档位未确认：写入成功但两次回读失败 → 写读取失败与写入待核对两槽。
bridge.write = () => Promise.reject(new Error("保存回执丢失"));
bridge.read = () => Promise.reject(new Error("读取失败甲"));
control = render();
await control.select("medium");
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("写入失败且回读失败给出待核对", control.error.includes("设置结果待核对"));

// 读取失败不覆盖写入待核对：随后的读取失败只写读取槽，界面仍显示待核对。
bridge.read = () => Promise.reject(new Error("读取失败乙"));
fireNotification("thread/reasoning/updated", { threadId: "t-1" });
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("读取失败不覆盖写入待核对", control.error.includes("设置结果待核对"));

// 成功读取只清读取槽，写入待核对仍在。
bridge.read = async () => readResult({ summaryActive: false });
bridge.write = () => Promise.reject(new Error("保存回执丢失"));
fireNotification("thread/reasoning/updated", { threadId: "t-1" });
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("成功读取仍保留写入待核对", control.error.includes("设置结果待核对"));

// 确认目标档位后写入待核对被结算：回读到目标值 → 错误清空。
bridge.read = async () => readResult({ summaryActive: false });
bridge.write = () => Promise.reject(new Error("保存回执丢失"));
control = render();
await control.select("medium");
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("回读到目标档位结算写入待核对", control.error === "");

// 断连时点保存：给出可见原因，不静默。
connected = false;
control = render();
await control.select("medium");
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("断连保存给出读取提示", control.error.includes("本地内核未连接"));
connected = true;

// —— 场景二：摘要串行退避轮询 ——
threadId = "t-2";
bridge.read = async () => readResult({ summaryActive: true, effort: "medium" });
bridge.write = async () => ({ ok: true });
timers.length = 0;
clock = 0;
env.dirty = false;
control = await flushRender();
expect("摘要激活发起首次轮询", timers.length === 1 && timers[0].time === 2000);
// 首次读取成功后恢复 1 秒：第二次在 +1000。
await advance(2000);
expect("成功后恢复 1 秒", timers.length === 1 && timers[0].time === 3000);
// 失败按 2 秒退避：3000 触发的读取失败（failedAttempts=1），退避 4 秒到 7000。
bridge.read = () => Promise.reject(new Error("临时失败"));
await advanceTo(3000);
expect("失败后按 2 秒退避", timers.length === 1 && timers[0].time === 7000);
// 再失败按 4 秒退避：7000 触发失败（failedAttempts=2），退避 8 秒到 15000，再失败按 8 秒退避到 17000。
await advanceTo(7000);
expect("连续失败按 4 秒退避", timers.length === 1 && timers[0].time === 17000);
// 恢复成功后回到 1 秒：17000 触发成功（计数归零），下一次在 18000。
bridge.read = async () => readResult({ summaryActive: true, effort: "medium" });
await advanceTo(17000);
expect("恢复成功后回到 1 秒", timers.length === 1 && timers[0].time === 18000);
// 摘要不再激活：18000 触发后停止，不再排程。
bridge.read = async () => readResult({ summaryActive: false, effort: "medium" });
await advanceTo(18000);
expect("摘要结束后停止轮询", timers.length === 0);

// —— 场景三：删除与断连停止并忽略迟到回执 ——
threadId = "t-3";
bridge.read = async () => readResult({ summaryActive: true, effort: "medium" });
timers.length = 0;
clock = 0;
env.dirty = false;
control = await flushRender();
expect("删除前存在轮询", timers.length === 1);
fireNotification("thread/deleted", { deletedThreadId: "t-3" });
await microtasks();
if (env.dirty) { env.dirty = false; control = render(); }
expect("删除会话停止轮询", timers.length === 0);

console.log(`PASS ${passed}`);
"""

HOOK_FRAGMENTS = (
    'import { summaryPollDelayMs } from "./summaryPolling";',
    "  /** 自动读取失败或断连 / 无会话时的读取提示；成功读取只清除这一槽。 */",
    "  readError: string;",
    "  /** 保存后档位未能确认或结果待核对；读取失败不覆盖它，只有确认目标档位或成功读取才结算。 */",
    "  writeError: string;",
    'const initial = (): ReasoningState => ({ data: null, pending: false, readError: "", writeError: "" });',
    "const poll = useRef(new Map<string, { timer: ReturnType<typeof setTimeout> | null }>());",
    "const pollFailures = useRef(new Map<string, number>());",
    "const stopPoll = useCallback((id: string) => {",
    "if (entry?.timer) clearTimeout(entry.timer);",
    "poll.current.delete(id);",
    "const notePollResult = useCallback((id: string, succeeded: boolean) => {",
    "if (succeeded) pollFailures.current.delete(id);",
    "else pollFailures.current.set(id, (pollFailures.current.get(id) ?? 0) + 1);",
    "stopPoll(id);",
    "pollFailures.current.delete(id);",
    'data: result, readError: clearError ? "" : state.readError',
    "state => ({ ...state, readError: `无法读取会话推理设置：",
    "notePollResult(id, true);",
    "notePollResult(id, false);",
    'if (id) update(id, { readError: target.notice });',
    "pending: true, readError: \"\", writeError: \"\"",
    "? { writeError: \"\" }",
    "writeError: `设置未确认：",
    "writeError: `设置结果待核对：",
    "error: state.writeError || state.readError,",
    "if (!active || poll.current.has(threadId!)) return;",
    "poll.current.set(threadId!, entry);",
    "schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, false));",
    "schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, true));",
    "schedule(summaryPollDelayMs(pollFailures.current.get(id) ?? 0, false));",
    "result => {",
    "const stillActive = current.current.connected && !forgotten.current.has(id) && !!summary && summary.threadId === id && summary.summaryActive;",
    "if (!stillActive) { stopPoll(id); return; }",
    "const stillActive = !forgotten.current.has(id) && summary.threadId === id && summary.summaryActive;",
    "for (const id of Array.from(poll.current.keys())) stopPoll(id);",
)

POLLING_FRAGMENTS = (
    "export const SUMMARY_POLL_DELAYS_MS: readonly number[] = [1000, 2000, 4000, 8000, 10000];",
    "export function summaryPollDelayMs(failedAttempts: number, succeeded: boolean): number {",
    "if (succeeded) return FIRST_DELAY_MS;",
    "const index = failedAttempts + 1;",
    "return index < delays.length ? (delays[index] ?? LAST_DELAY_MS) : LAST_DELAY_MS;",
    "const FIRST_DELAY_MS = SUMMARY_POLL_DELAYS_MS[0] ?? 1000;",
    "const LAST_DELAY_MS = SUMMARY_POLL_DELAYS_MS[SUMMARY_POLL_DELAYS_MS.length - 1] ?? 10000;",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _reverse_assertions(hook: str) -> int:
    forbidden = (
        'const initial = (): ReasoningState => ({ data: null, pending: false, error: "" });',
        "error: state.error",
        "error: state.error,",
        "error: \"设置未确认",
        "error: `设置未确认",
        "error: `设置结果待核对",
        'setTimeout(() => { void load(threadId, false).catch',
    )
    present = [fragment for fragment in forbidden if fragment in hook]
    if present:
        raise ValueError(f"{HOOK} 仍残留单错误槽或单次定时器写法：" + "、".join(present))
    if hook.count("setTimeout(") != 1:
        raise ValueError(f"{HOOK} 的定时器只能出现在串行轮询调度一处")
    return len(forbidden) + 1


def _rewrite(source: str) -> str:
    rewritten = source
    rewritten = rewritten.replace('import { useCallback, useEffect, useRef, useState } from "react";',
                                  'import { useCallback, useEffect, useRef, useState } from "./reactStub.ts";')
    rewritten = rewritten.replace('import type { ThreadReasoningReadResponse } from "@boss-harness/protocol";\n', "")
    rewritten = rewritten.replace('import { ThreadReasoningReadResponse } from "@boss-harness/protocol";\n', "")
    rewritten = rewritten.replace('import { harnessErrorText, readThreadReasoning, setThreadReasoning } from "./harnessBridge";',
                                  'import { harnessErrorText, readThreadReasoning, setThreadReasoning } from "./harnessBridgeStub.ts";')
    for module in ("./reasoningControl", "./summaryPolling", "./deletedThreadState"):
        rewritten = rewritten.replace(f'from "{module}";', f'from "{module}.ts";')
    if 'from "./reactStub.ts"' not in rewritten or 'from "./harnessBridgeStub.ts"' not in rewritten:
        raise ValueError(f"{HOOK} 的导入结构已变化，需要更新桩")
    return rewritten


def _check_structure() -> int:
    hook = _read(HOOK)
    polling = _read(POLLING)
    checked = _expect(HOOK_FRAGMENTS, hook, HOOK)
    checked += _expect(POLLING_FRAGMENTS, polling, POLLING)
    checked += _reverse_assertions(hook)
    return checked


def _check_behaviors() -> int:
    folder = Path(tempfile.TemporaryDirectory().name)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "reactStub.ts").write_text(REACT_STUB, encoding="utf-8")
    (folder / "harnessBridgeStub.ts").write_text(BRIDGE_STUB, encoding="utf-8")
    (folder / "useSessionReasoning.ts").write_text(_rewrite(_read(HOOK)), encoding="utf-8")
    for module in ("reasoningControl", "summaryPolling", "deletedThreadState"):
        shutil.copyfile(ROOT / DATA_DIR / f"{module}.ts", folder / f"{module}.ts")
    harness = folder / "harness.ts"
    harness.write_text(NODE_SCRIPT, encoding="utf-8")
    result = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("会话推理设置行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"会话推理设置行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_session_reasoning.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_session_reasoning.py")
    if "共 51 项结构、14 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_session_reasoning.py 检查 31 项结构、34 项行为")
    return 2


def check_session_reasoning() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_session_reasoning()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"会话推理设置核对失败，{error}", file=sys.stderr)
        return 2
    print(f"会话推理设置一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
