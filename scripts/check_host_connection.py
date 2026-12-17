#!/usr/bin/env python3
"""核对 Node 宿主的连接代际、重连预算与审批路由边界。

`packages/app-client/src/host.ts` 管理每个 host 的进程代际：初始化握手、断开后
的有限自动重连、显式重连的新恢复预算，以及审批服务器请求的截止与撤销。
`packages/app-client/src/approvalDeadline.ts` 按真实截止时间调度审批过期：
单次计时器上限约 24.85 天，更远期限分段续排，每次触发重新核对剩余时间。
这里固定：代际归属判定、断开只由失败传输触发、初始化回执的形状校验、
审批裁决的类型与代际检查、持久审批释放客户端待答槽位、期限默认值与
损坏值的处理、重连次数与退避上限、关闭后不再重连；行为侧以可控时钟与
假计时器驱动真实调度模块，覆盖上限内、跨上限分段、提前唤醒、时钟回拨、
单次触发与取消。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HOST = "packages/app-client/src/host.ts"
APPROVAL_DEADLINE = "packages/app-client/src/approvalDeadline.ts"

EXPECTED_BEHAVIORS = 26

STATE_FRAGMENTS = (
    'export type HarnessConnectionState = "cold" | "starting" | "initializing" | "ready" | "disconnected" | "stopped";',
    "willRetry: this.#state === \"disconnected\" && this.options.supportsReconnect === true &&",
    "retry !== undefined && this.#reconnectAttempt < retry.maxAttempts,",
    "running: this.#state === \"ready\", reconnectAttempt: this.#reconnectAttempt,",
    "startupFailed: this.#startupFailed, wasReady: this.#wasReady,",
    'serverVersion?: InitializeResponse["serverVersion"];',
    '...(this.#initialized?.serverVersion ? { serverVersion: this.#initialized.serverVersion } : {}),',
    'protocolVersion?: InitializeResponse["protocolVersion"];',
    '...(this.#initialized?.protocolVersion ? { protocolVersion: this.#initialized.protocolVersion } : {}),',
)
READY_FRAGMENTS = (
    'if (this.#state === "stopped") return Promise.reject(new Error("harness host has stopped"));',
    'if (this.#state === "ready" && this.#initialized) return Promise.resolve(this.#initialized);',
    "if (this.#connecting) return this.#connecting;",
    "this.#clearRetry();",
    "if (this.#retiring) await this.#retiring;",
    'if (this.#connecting !== flight || this.#state === "stopped") throw new Error("harness connection superseded");',
    "generation = ++this.#generation;",
    "if (!this.#isCurrent(connection, generation)) return;",
    'if (notification.method === "harness/disconnected") {',
    "if (!connection.exited) return;",
    "this.#disconnected(connection, generation,",
    "this.#expireFinishedApprovals(notification, connection);",
    'this.#setState("starting");',
    'this.#setState("initializing");',
    'const response = await connection.request<InitializeResponse>("initialize", {',
    'capabilities: { experimentalApi: false, bidirectionalRequests: true },',
    'if (!object(response) || typeof response.serverName !== "string" || typeof response.protocolVersion !== "string") {',
    'throw new Error("invalid harness initialize response");',
    'connection.notify("initialized");',
    "this.#startupFailed = false;",
    "this.#wasReady = true;",
    'this.#setState("ready");',
    '"harness initialization failed"',
    "if (this.#state === \"disconnected\") this.#scheduleReconnect();",
)
REQUEST_FRAGMENTS = (
    "if (!client || this.#state !== \"ready\") throw new Error(\"harness connection changed before request\");",
    'if (method === "approval/respond" && object(params) && typeof params.approvalId === "string") {',
    'if (typeof params.approved !== "boolean") throw new Error("approval decision must be a boolean");',
    'if (route.generation !== this.#generation) throw new Error("approval belongs to a previous connection");',
    "if (this.#initialized?.capabilities?.durableApprovals !== true) {",
    "client.respond(route.requestId, { approved: params.approved });",
    "const result = await client.request<T>(method, params);",
    "client.forgetServerRequest(route.requestId);",
    'if (this.#initialized?.capabilities?.durableApprovals !== true &&\n          this.#initialized?.protocolVersion !== "0.1.0") throw new Error("approval is no longer pending");',
)
LIFECYCLE_FRAGMENTS = (
    "if (this.#restarting) return this.#restarting;",
    "this.#generation += 1;",
    "this.#clearApprovals();",
    "this.#reconnectAttempt = 0;",
    "this.#startupFailed = false;",
    'this.#setState("disconnected");',
    "if (this.#state === \"stopped\") return;",
    'this.#setState("stopped");',
    "return this.#client === client && this.#generation === generation && this.#state !== \"stopped\";",
    "this.#startupFailed = this.#initialized === undefined;",
    'outcome: "unknown", automaticReplay: false,',
    "if (!this.#connecting) this.#scheduleReconnect();",
    "client.dispose();",
    "return this.#retiring ?? Promise.resolve();",
)
RECONNECT_FRAGMENTS = (
    "if (!this.options.supportsReconnect || !retry || this.#state !== \"disconnected\" || this.#retryTimer ||\n      this.#reconnectAttempt >= retry.maxAttempts) return;",
    "Math.min((retry.initialDelayMs ?? 500) * 2 ** this.#reconnectAttempt, retry.maxDelayMs ?? 10_000)",
    "this.#reconnectAttempt += 1;",
    "this.#retryTimer.unref();",
    "this.#broadcastStatus();",
)
APPROVAL_FRAGMENTS = (
    'if (request.method !== "item/tool/requestApproval") {',
    'client.respondError(request.id, { code: -32601, message: "Method not found" }); return;',
    'typeof params.consequential !== "boolean" || this.#approvals.has(params.approvalId)) {',
    'client.respondError(request.id, { code: -32602, message: "Invalid approval request" }); return;',
    "const configuredTimeout = this.#initialized?.approval?.timeoutSeconds;",
    "configuredTimeout > 0 ? configuredTimeout : 300;",
    "let deadline = Date.now() + timeoutSeconds * 1_000;",
    "if (typeof params.deadline === \"string\") {",
    "if (Number.isFinite(parsed)) deadline = parsed;",
    "deadline = params.deadline > 1e12 ? params.deadline : params.deadline * 1_000;",
    'client.respondError(request.id, { code: -32001, message: "Approval expired" }); return;',
    "const expiry = scheduleApprovalExpiry(deadline, () => {",
    "setTimer: (callback, delayMs) => {",
    "const timer = setTimeout(callback, delayMs);",
    "timer.unref();",
    "this.#approvals.set(approvalId, { requestId: request.id, generation, threadId: params.threadId, itemId: params.itemId, expiry });",
    'this.#emit({ jsonrpc: "2.0", method: "approval/requested", params });',
    'const finishedTurn = typeof params.status === "string" &&',
    '["completed", "interrupted", "blocked", "error"].includes(params.status);',
    'const completedTurn = notification.method === "thread/updated" && params.threadId === route.threadId &&',
    "(params.threadId === undefined || params.threadId === route.threadId)",
    'const completedToolCall = notification.method === "toolCall/completed" &&',
    'const decidedApproval = notification.method === "approval/decided" &&',
    'client.respondError(route.requestId, { code: -32001, message: "Approval no longer active" });',
)
EXPIRY_WIRING_FRAGMENTS = (
    'import { scheduleApprovalExpiry, type ApprovalExpiryHandle } from "./approvalDeadline";',
    "expiry: ApprovalExpiryHandle;",
    "route.expiry.cancel();",
    "for (const route of this.#approvals.values()) route.expiry.cancel();",
)
DEADLINE_FRAGMENTS = (
    "export const MAX_TIMER_DELAY_MS = 2_147_483_647;",
    "export interface ApprovalExpiryHandle {",
    "cancel(): void;",
    "export interface ApprovalExpiryDeps {",
    "now?: () => number;",
    "setTimer?: (callback: () => void, delayMs: number) => TimerHandle;",
    "clearTimer?: (handle: TimerHandle) => void;",
    "export function scheduleApprovalExpiry(",
    "const now = deps.now ?? Date.now;",
    "const setTimer = deps.setTimer ?? ((callback, delayMs) => setTimeout(callback, delayMs));",
    "const clearTimer = deps.clearTimer ?? ((handle) => clearTimeout(handle));",
    "let finished = false;",
    "let timer: TimerHandle | null = null;",
    "const delay = remaining > 0 ? Math.min(remaining, MAX_TIMER_DELAY_MS) : 0;",
    "const rest = deadline - now();",
    "if (rest > 0) {",
    "arm(rest);",
    "finished = true;",
    "onExpire();",
    "if (timer !== null) {",
    "clearTimer(timer);",
    "timer = null;",
    "arm(deadline - now());",
)
MANAGER_FRAGMENTS = (
    "if (this.#hosts.has(options.hostId)) throw new Error(\"harness host already registered\");",
    'if (!host) throw new Error("unknown harness host");',
    "list(): HarnessConnectionStatus[] { return [...this.#hosts.values()].map((host) => host.status()); }",
)

NODE_SCRIPT = """\
import { MAX_TIMER_DELAY_MS, scheduleApprovalExpiry } from "./approvalDeadline.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

function fakeClock(start: number) {
  let current = start;
  let nextId = 1;
  const pending = new Map<number, { callback: () => void; delayMs: number }>();
  const delays: number[] = [];
  return {
    delays,
    pending,
    now: (): number => current,
    advance(ms: number): void { current += ms; },
    setTimer: (callback: () => void, delayMs: number): number => {
      const id = nextId++;
      delays.push(delayMs);
      pending.set(id, { callback, delayMs });
      return id;
    },
    clearTimer: (id: number): void => { pending.delete(id); },
    runNext(): () => void {
      const next = pending.entries().next();
      if (next.done) throw new Error("没有待触发的计时器");
      pending.delete(next.value[0]);
      const callback = next.value[1].callback;
      callback();
      return callback;
    },
  };
}

type Clock = ReturnType<typeof fakeClock>;
function schedule(clock: Clock, deadline: number, onExpire: () => void) {
  return scheduleApprovalExpiry(deadline, onExpire, {
    now: clock.now,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
  });
}

{
  const clock = fakeClock(1_000_000);
  let expired = 0;
  const handle = schedule(clock, clock.now() + 5_000, () => { expired += 1; });
  expect("上限内按剩余时间排一次", clock.delays.length === 1 && clock.delays[0] === 5_000);
  clock.advance(4_999);
  clock.runNext();
  expect("未到期只按剩余 1 毫秒续排", expired === 0 && clock.delays[1] === 1);
  clock.advance(1);
  const expiredCallback = clock.runNext();
  expect("到达期限触发一次", expired === 1 && clock.pending.size === 0);
  expiredCallback();
  expect("重复触发不再回调", expired === 1 && clock.pending.size === 0);
  handle.cancel();
  expect("到期后取消无副作用", expired === 1 && clock.pending.size === 0);
}
{
  const clock = fakeClock(2_000_000);
  let expired = 0;
  schedule(clock, clock.now() + MAX_TIMER_DELAY_MS * 2 + 1_234, () => { expired += 1; });
  expect("超过单次上限先排满上限", clock.delays[0] === MAX_TIMER_DELAY_MS);
  clock.advance(MAX_TIMER_DELAY_MS);
  clock.runNext();
  expect("第一段结束后未到期继续排满上限", expired === 0 && clock.delays[1] === MAX_TIMER_DELAY_MS);
  clock.advance(MAX_TIMER_DELAY_MS);
  clock.runNext();
  expect("第二段结束后按尾段续排", expired === 0 && clock.delays[2] === 1_234);
  clock.advance(1_234);
  clock.runNext();
  expect("跨上限期限到期才触发一次", expired === 1 && clock.pending.size === 0);
  expect("每段延迟都不超过单次上限", clock.delays.every((delay) => delay <= MAX_TIMER_DELAY_MS));
}
{
  const clock = fakeClock(0);
  let expired = 0;
  schedule(clock, MAX_TIMER_DELAY_MS + 1, () => { expired += 1; });
  expect("超出上限 1 毫秒仍先排满上限", clock.delays[0] === MAX_TIMER_DELAY_MS);
  clock.advance(MAX_TIMER_DELAY_MS);
  clock.runNext();
  expect("超出部分单独续排而不提前过期", expired === 0 && clock.delays[1] === 1);
  clock.advance(1);
  clock.runNext();
  expect("边界期限到达后才触发", expired === 1 && clock.pending.size === 0);
}
{
  const clock = fakeClock(50_000);
  let expired = 0;
  schedule(clock, clock.now() + 10_000, () => { expired += 1; });
  clock.advance(2_000);
  clock.runNext();
  expect("提前唤醒未到期时按剩余 8 秒重排", expired === 0 && clock.delays[1] === 8_000);
  clock.advance(-5_000);
  clock.runNext();
  expect("时钟回拨后按真实剩余 13 秒重排", expired === 0 && clock.delays[2] === 13_000);
  clock.advance(13_000);
  clock.runNext();
  expect("到真实期限只触发一次", expired === 1 && clock.pending.size === 0);
}
{
  const clock = fakeClock(100);
  let expired = 0;
  const handle = schedule(clock, clock.now() + MAX_TIMER_DELAY_MS * 2, () => { expired += 1; });
  handle.cancel();
  expect("取消清除当前计时器", clock.pending.size === 0 && clock.delays.length === 1);
  handle.cancel();
  clock.advance(MAX_TIMER_DELAY_MS * 2);
  expect("取消后不触发也不续排", expired === 0 && clock.pending.size === 0 && clock.delays.length === 1);
}
{
  const clock = fakeClock(100);
  let expired = 0;
  const handle = schedule(clock, clock.now() + MAX_TIMER_DELAY_MS + 500, () => { expired += 1; });
  clock.advance(MAX_TIMER_DELAY_MS);
  clock.runNext();
  expect("跨段续排后取消前尚未到期", expired === 0 && clock.delays.length === 2 && clock.pending.size === 1);
  handle.cancel();
  clock.advance(500);
  expect("续排计时器也被取消且不触发", expired === 0 && clock.pending.size === 0 && clock.delays.length === 2);
  handle.cancel();
  expect("重复取消保持幂等", clock.pending.size === 0 && clock.delays.length === 2);
}
{
  const clock = fakeClock(9_000);
  let expired = 0;
  schedule(clock, 9_000, () => { expired += 1; });
  expect("已到期期限不阻塞在调度栈内同步回调", expired === 0 && clock.delays[0] === 0);
  clock.runNext();
  expect("已到期期限异步触发一次", expired === 1 && clock.pending.size === 0);
}
{
  const clock = fakeClock(0);
  let first = 0;
  let second = 0;
  const firstHandle = schedule(clock, 500, () => { first += 1; });
  schedule(clock, 900, () => { second += 1; });
  expect("两个调度各自持有计时器", clock.pending.size === 2);
  firstHandle.cancel();
  expect("取消一个不影响另一个", clock.pending.size === 1);
  clock.advance(900);
  clock.runNext();
  expect("另一个按自己的期限触发", second === 1 && first === 0 && clock.pending.size === 0);
}

console.log(`PASS ${passed}`);
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure() -> int:
    source = _read(HOST)
    deadline_source = _read(APPROVAL_DEADLINE)
    checked = 0
    for fragments in (STATE_FRAGMENTS, READY_FRAGMENTS, REQUEST_FRAGMENTS,
                      LIFECYCLE_FRAGMENTS, RECONNECT_FRAGMENTS, APPROVAL_FRAGMENTS,
                      EXPIRY_WIRING_FRAGMENTS, MANAGER_FRAGMENTS):
        checked += _expect(fragments, source, HOST)
    checked += _expect(DEADLINE_FRAGMENTS, deadline_source, APPROVAL_DEADLINE)
    # 反向断言：内核同名通知不得被当成断开，状态不得用 String() 宽松归一化。
    if "String(params.status)" in source:
        raise ValueError(f"{HOST} 不得把畸形状态宽松转成合法值")
    if "automaticReplay: true" in source:
        raise ValueError(f"{HOST} 不得自动重放未确认的请求")
    if "this.#approvals.clear();" not in source:
        raise ValueError(f"{HOST} 必须清理审批路由")
    if source.count("route.expiry.cancel();") != 4:
        raise ValueError(f"{HOST} 的四处审批清理都必须取消期限调度")
    if "clearTimeout(route.timer)" in source:
        raise ValueError(f"{HOST} 不得继续直接清理审批计时器")
    if "2_147_483_647" in source or "Math.min(deadline - Date.now()" in source:
        raise ValueError(f"{HOST} 不得自行截断审批期限，续排归 approvalDeadline.ts")
    if "Date.now()" in deadline_source:
        raise ValueError(f"{APPROVAL_DEADLINE} 必须通过注入时钟核对剩余时间")
    return checked + 8


def _check_behaviors() -> int:
    source = _read(APPROVAL_DEADLINE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "approvalDeadline.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("审批期限续排行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"审批期限续排行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def _check_documentation(structure: int) -> int:
    docs = _read(DOCS)
    if "`check_host_connection.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_host_connection.py")
    if "`approvalDeadline.ts`" not in docs:
        raise ValueError(f"{DOCS} 缺少 approvalDeadline.ts 的调度说明")
    expected = f"共 {structure} 项结构、{EXPECTED_BEHAVIORS} 项行为"
    if expected not in docs:
        raise ValueError(f"{DOCS} 需说明 check_host_connection.py 检查 {expected}")
    return 3


def check_host_connection() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_host_connection()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"宿主连接核对失败，{error}", file=sys.stderr)
        return 2
    print(f"宿主连接一致：{structure} 项代际、重连与审批防护、{behavior} 项期限续排行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
