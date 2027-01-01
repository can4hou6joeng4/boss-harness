#!/usr/bin/env python3
"""核对 Node 宿主的连接代际、重连预算与审批路由边界。

`packages/app-client/src/host.ts` 管理每个 host 的进程代际：初始化握手、断开后
的有限自动重连、显式重连的新恢复预算，以及审批服务器请求的截止与撤销。
`packages/app-client/src/approvalDeadline.ts` 按真实截止时间调度审批过期：
单次计时器上限约 24.85 天，更远期限分段续排，每次触发重新核对剩余时间。
这里固定：代际归属判定、断开只由失败传输触发、初始化回执的形状校验、
审批裁决的类型与代际检查、持久审批释放客户端待答槽位、到期与失效回包失败时
释放待答槽位、期限默认值、超大有限期限的饱和换算与损坏值的严格 ISO 解析、
重连次数与退避上限、关闭后不再重连；行为侧以可控时钟与假计时器驱动真实调度
模块，覆盖上限内、跨上限分段、提前唤醒、时钟回拨、单次触发与取消，并把真实
宿主与假内核组成进程对，核对畸形或过去期限分别回退审批、拒绝，超大有限配置
期限不会溢出为立即过期，以及合法未来时间可以正常展示与批准；到期与失效路径
连续 256 次回包失败后，第 257 个服务器请求仍能正常处理。旧协议审批在回包
局部失败后保留 route 供重试，成功后重复提交拒绝；256 次失败可由失效通知
显式清理全部槽位，再恢复自动拒答容量。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HOST = "packages/app-client/src/host.ts"
APPROVAL_DEADLINE = "packages/app-client/src/approvalDeadline.ts"
CLIENT_INDEX = "packages/app-client/src/index.ts"
CLIENT_PACKAGE = "packages/app-client/package.json"
LOCKFILE = "package-lock.json"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"

EXPECTED_BEHAVIORS = 141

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
VERSION_FRAGMENTS = (
    "PROTOCOL_VERSION_MISMATCH_CODE,",
    "SUPPORTED_PROTOCOL_VERSIONS,",
    'import { HarnessClient, HarnessRpcError, type HarnessClientOptions } from "./index";',
    "function protocolMismatch(claimed: string, server: string): HarnessRpcError | null {",
    "if (SUPPORTED_PROTOCOL_VERSIONS.includes(claimed) && SUPPORTED_PROTOCOL_VERSIONS.includes(server)) return null;",
    "code: PROTOCOL_VERSION_MISMATCH_CODE,",
    "message: `harness protocol version mismatch (client ${claimed}, server ${server})`,",
    "data: { claimedProtocolVersion: claimed, serverProtocolVersion: server,",
    "supported: [...SUPPORTED_PROTOCOL_VERSIONS] },",
    "const claimedVersion = this.options.protocolVersion ?? PROTOCOL_VERSION;",
    "protocolVersion: claimedVersion,",
    "const mismatch = protocolMismatch(claimedVersion, response.protocolVersion);",
    "if (mismatch) throw mismatch;",
)
REQUEST_FRAGMENTS = (
    "const generation = this.#generation;",
    "const started = this.#client;",
    "const established = this.#wasReady || started !== null || this.#state === \"ready\";",
    "await this.ensureReady();",
    "if (!client || this.#state !== \"ready\" ||\n        (established && (client !== started || this.#generation !== generation))) {",
    "throw new Error(\"harness connection changed before request\");",
    "}",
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
    "const timeoutMilliseconds = Math.min(timeoutSeconds * 1_000, Number.MAX_VALUE);",
    "let deadline = Date.now() + timeoutMilliseconds;",
    "const requestedDeadline = parseApprovalDeadline(params.deadline);",
    "if (requestedDeadline !== undefined) deadline = requestedDeadline;",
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
EXPIRY_FAILURE_CATCH = (
    'try { client.respondError(request.id, { code: -32001, message: "Approval expired" }); }\n'
    '        catch { client.forgetServerRequest(request.id); }'
)
INACTIVE_FAILURE_CATCH = (
    'try { client.respondError(route.requestId, { code: -32001, message: "Approval no longer active" }); }\n'
    '      catch { client.forgetServerRequest(route.requestId); }'
)
EXPIRY_WIRING_FRAGMENTS = (
    'import { parseApprovalDeadline, scheduleApprovalExpiry, type ApprovalExpiryHandle } from "./approvalDeadline";',
    "expiry: ApprovalExpiryHandle;",
    "route.expiry.cancel();",
    "for (const route of this.#approvals.values()) route.expiry.cancel();",
)
DEADLINE_FRAGMENTS = (
    'import { parseIsoDateTime } from "@boss-harness/shared";',
    "export const MAX_TIMER_DELAY_MS = 2_147_483_647;",
    "export function parseApprovalDeadline(value: unknown): number | undefined {",
    'if (typeof value === "string") return parseIsoDateTime(value)?.getTime();',
    'if (typeof value === "number" && Number.isFinite(value)) {',
    "const milliseconds = value > 1e12 ? value : value * 1_000;",
    "return Number.isFinite(milliseconds) ? milliseconds : value < 0 ? -Number.MAX_VALUE : undefined;",
    "return undefined;",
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
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { MAX_TIMER_DELAY_MS, parseApprovalDeadline, scheduleApprovalExpiry } from "./approvalDeadline.ts";
import { HarnessHostConnection } from "./host.ts";
import { HarnessClient, HarnessRpcError } from "./index.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const originalRespondError = HarnessClient.prototype.respondError;
const originalRespond = HarnessClient.prototype.respond;
let forcedError: { code: number; message: string } | null = null;
let forcedFailures = 0;
let forcedRespondFailures = 0;
let forcedRespondAttempts = 0;
HarnessClient.prototype.respondError = function (id, error) {
  if (forcedError && error.code === forcedError.code && error.message === forcedError.message) {
    forcedFailures += 1;
    throw new Error("forced approval response failure");
  }
  originalRespondError.call(this, id, error);
};
HarnessClient.prototype.respond = function (id, result) {
  forcedRespondAttempts += 1;
  if (forcedRespondFailures > 0) {
    forcedRespondFailures -= 1;
    throw new Error("forced legacy approval respond failure");
  }
  return originalRespond.call(this, id, result);
};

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

for (const invalid of [
  "1",
  "2026",
  "2026-11-05",
  "2026-02-30T00:00:00Z",
  "2026-04-31T00:00:00Z",
  "2026-12-18 04:00:00",
  "not-a-date",
  "",
  "   ",
  "2025-02-29T00:00:00Z",
]) {
  expect(`畸形日期 ${JSON.stringify(invalid)} 回退缺失`, parseApprovalDeadline(invalid) === undefined);
}
expect("null 回退缺失", parseApprovalDeadline(null) === undefined);
expect("undefined 回退缺失", parseApprovalDeadline(undefined) === undefined);
expect("布尔回退缺失", parseApprovalDeadline(true) === undefined);
expect("对象回退缺失", parseApprovalDeadline({}) === undefined);
expect("数组回退缺失", parseApprovalDeadline([]) === undefined);
expect("NaN 回退缺失", parseApprovalDeadline(Number.NaN) === undefined);
expect("Infinity 回退缺失", parseApprovalDeadline(Number.POSITIVE_INFINITY) === undefined);
expect("-Infinity 回退缺失", parseApprovalDeadline(Number.NEGATIVE_INFINITY) === undefined);
expect("完整 UTC ISO", parseApprovalDeadline("2026-12-18T04:00:00Z") === 1_797_566_400_000);
expect("带毫秒 ISO", parseApprovalDeadline("2026-12-18T04:00:00.250Z") === 1_797_566_400_250);
expect("带偏移 ISO", parseApprovalDeadline("2026-12-18T12:00:00+08:00") === 1_797_566_400_000);
expect("ISO 首尾空白", parseApprovalDeadline(" 2026-12-18T04:00:00Z ") === 1_797_566_400_000);
expect("闰日 ISO", parseApprovalDeadline("2024-02-29T00:00:00Z") === 1_709_164_800_000);
expect("过去 ISO 仍解析", parseApprovalDeadline("2000-01-01T00:00:00Z") === 946_684_800_000);
expect("Unix 秒换算毫秒", parseApprovalDeadline(1_797_566_400) === 1_797_566_400_000);
expect("Unix 毫秒原样保留", parseApprovalDeadline(1_700_000_000_000) === 1_700_000_000_000);
expect("1e12 边界按秒", parseApprovalDeadline(1e12) === 1e15);
expect("1e12+1 按毫秒", parseApprovalDeadline(1e12 + 1) === 1_000_000_000_001);
expect("极大正毫秒期限保留为有限未来值", parseApprovalDeadline(Number.MAX_VALUE) === Number.MAX_VALUE);
expect("极大负秒期限饱和为有限过去值", parseApprovalDeadline(-Number.MAX_VALUE) === -Number.MAX_VALUE);
expect("零值保留为已过期候选", parseApprovalDeadline(0) === 0);
expect("负值保留为已过期候选", parseApprovalDeadline(-1) === -1_000);

const here = dirname(fileURLToPath(import.meta.url));
const kernelPath = join(here, "approval-kernel.mjs");
const failureKernelPath = join(here, "approval-failure-kernel.mjs");
const legacyKernelPath = join(here, "approval-legacy-kernel.mjs");
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
async function waitFor(predicate: () => boolean, timeoutMs = 4_000): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (predicate()) return true;
    await sleep(10);
  }
  return predicate();
}

function readFrames(path: string): Array<Record<string, unknown>> {
  let text = "";
  try { text = readFileSync(path, "utf8"); } catch { return []; }
  return text.split("\\n").filter(Boolean).map((line) => JSON.parse(line) as Record<string, unknown>);
}

type ScenarioReport = {
  state?: string;
  emitted: number;
  deadline?: unknown;
  accepted?: { accepted?: unknown } | null;
  response?: { result?: { approved?: unknown }; error?: { code?: unknown; message?: unknown } } | null;
  error?: string;
  closed?: boolean;
};

async function runApprovalScenario(name: string, config: Record<string, unknown>): Promise<ScenarioReport> {
  const resultPath = join(here, `${name}.result.json`);
  const host = new HarnessHostConnection({
    hostId: `probe-${name}`,
    client: {
      command: process.execPath,
      args: [kernelPath],
      env: { APPROVAL_PROBE: JSON.stringify(config), APPROVAL_RESULT: resultPath },
      onDiagnostic: () => {},
    },
    clientInfo: { name: "approval-probe", version: "1.0" },
    supportsReconnect: false,
  });
  const approvals: Array<Record<string, unknown>> = [];
  host.onNotification((notification) => {
    if (notification.method === "approval/requested" && notification.params &&
      typeof notification.params === "object" && !Array.isArray(notification.params)) {
      approvals.push(notification.params as Record<string, unknown>);
    }
  });
  const report: ScenarioReport = { emitted: 0 };
  try {
    await host.ensureReady();
    report.state = host.status().state;
    await waitFor(() => approvals.length > 0 || existsSync(resultPath));
    report.emitted = approvals.length;
    if (approvals.length > 0) report.deadline = approvals[0].deadline;
    if (approvals.length > 0) {
      report.accepted = await host.request<{ accepted?: unknown }>("approval/respond", {
        approvalId: "a".repeat(32),
        approved: true,
      });
    }
    await waitFor(() => existsSync(resultPath));
    if (existsSync(resultPath)) report.response = JSON.parse(readFileSync(resultPath, "utf8"));
  } catch (error) {
    report.error = String((error as Error)?.message ?? error);
  } finally {
    host.dispose();
    await Promise.race([host.waitForClose(), sleep(3_000)]);
    report.closed = host.status().state === "stopped";
  }
  return report;
}

type ResponseFailureReport = {
  state?: string;
  failures: number;
  probe: string;
  probeError: string;
  response?: { id?: unknown; error?: { code?: unknown; message?: unknown } };
  closed?: boolean;
};

async function runApprovalResponseFailureScenario(
  mode: "expire" | "invalidate",
): Promise<ResponseFailureReport> {
  const transcript = join(here, `approval-${mode}-failure.jsonl`);
  forcedError = mode === "expire"
    ? { code: -32001, message: "Approval expired" }
    : { code: -32001, message: "Approval no longer active" };
  forcedFailures = 0;
  const host = new HarnessHostConnection({
    hostId: `failure-${mode}`,
    client: {
      command: process.execPath,
      args: [failureKernelPath, mode, transcript],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "approval-failure-probe", version: "1.0" },
    supportsReconnect: false,
  });
  const report: ResponseFailureReport = { failures: 0, probe: "", probeError: "" };
  try {
    await host.ensureReady();
    await waitFor(() => forcedFailures >= 256 || host.status().state !== "ready", 8_000);
    report.failures = forcedFailures;
    try { report.probe = await host.request<string>("probe/next"); }
    catch (error) { report.probeError = String((error as Error)?.message ?? error); }
    await waitFor(() => readFrames(transcript).some((frame) =>
      frame.id === "after-limit" && !("method" in frame)));
    report.state = host.status().state;
    const response = readFrames(transcript).find((frame) =>
      frame.id === "after-limit" && !("method" in frame));
    if (response) report.response = response;
  } catch (error) {
    report.probeError = String((error as Error)?.message ?? error);
  } finally {
    forcedError = null;
    host.dispose();
    await Promise.race([host.waitForClose(), sleep(3_000)]);
    report.closed = host.status().state === "stopped";
  }
  return report;
}

type LegacyApprovalReport = {
  respondAttempts: number;
  rejections: string[];
  accepted?: { accepted?: unknown } | null;
  duplicateError: string;
  stateAfterRejections?: string;
  probe: string;
  probeError: string;
  response?: Record<string, unknown>;
  responseFailures: number;
  cleanup: string;
  cleanupError: string;
  state?: string;
  responses: Array<Record<string, unknown>>;
  closed?: boolean;
  error: string;
};

async function runLegacyApprovalRetryScenario(): Promise<LegacyApprovalReport> {
  const transcript = join(here, "legacy-approval-retry.jsonl");
  forcedRespondFailures = 3;
  forcedRespondAttempts = 0;
  forcedFailures = 0;
  forcedError = null;
  const host = new HarnessHostConnection({
    hostId: "legacy-approval-retry",
    client: {
      command: process.execPath,
      args: [legacyKernelPath, "retry", transcript, "1"],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "legacy-approval-retry", version: "1.0" },
    supportsReconnect: false,
  });
  const approvals: Array<Record<string, unknown>> = [];
  host.onNotification((notification) => {
    if (notification.method === "approval/requested" && notification.params &&
      typeof notification.params === "object" && !Array.isArray(notification.params)) {
      approvals.push(notification.params as Record<string, unknown>);
    }
  });
  const report: LegacyApprovalReport = {
    respondAttempts: 0, rejections: [], accepted: null, duplicateError: "",
    probe: "", probeError: "", responseFailures: 0, cleanup: "", cleanupError: "",
    responses: [], error: "",
  };
  try {
    await host.ensureReady();
    await waitFor(() => approvals.length === 1 || host.status().state !== "ready");
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        await host.request("approval/respond", { approvalId: "approval-0", approved: true });
      } catch (error) {
        report.rejections.push(String((error as Error)?.message ?? error));
      }
    }
    report.stateAfterRejections = host.status().state;
    report.accepted = await host.request<{ accepted?: unknown }>("approval/respond", {
      approvalId: "approval-0", approved: true,
    });
    try {
      await host.request("approval/respond", { approvalId: "approval-0", approved: true });
    } catch (error) {
      report.duplicateError = String((error as Error)?.message ?? error);
    }
    try { report.probe = await host.request<string>("probe/next"); }
    catch (error) { report.probeError = String((error as Error)?.message ?? error); }
    await waitFor(() => readFrames(transcript).some((frame) =>
      frame.id === "after-limit" && !("method" in frame)));
    report.respondAttempts = forcedRespondAttempts;
    report.responseFailures = forcedFailures;
    report.responses = readFrames(transcript).filter((frame) => !("method" in frame));
    const extra = report.responses.find((frame) => frame.id === "after-limit");
    if (extra) report.response = extra;
    report.state = host.status().state;
  } catch (error) {
    report.error = String((error as Error)?.message ?? error);
  } finally {
    forcedRespondFailures = 0;
    forcedError = null;
    host.dispose();
    await Promise.race([host.waitForClose(), sleep(3_000)]);
    report.closed = host.status().state === "stopped";
  }
  return report;
}

async function runLegacyApprovalCleanupScenario(): Promise<LegacyApprovalReport> {
  const transcript = join(here, "legacy-approval-cleanup.jsonl");
  const batch = 256;
  forcedRespondFailures = batch;
  forcedRespondAttempts = 0;
  forcedError = { code: -32001, message: "Approval no longer active" };
  forcedFailures = 0;
  const host = new HarnessHostConnection({
    hostId: "legacy-approval-cleanup",
    client: {
      command: process.execPath,
      args: [legacyKernelPath, "cleanup", transcript, String(batch)],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "legacy-approval-cleanup", version: "1.0" },
    supportsReconnect: false,
  });
  const approvals: Array<Record<string, unknown>> = [];
  host.onNotification((notification) => {
    if (notification.method === "approval/requested" && notification.params &&
      typeof notification.params === "object" && !Array.isArray(notification.params)) {
      approvals.push(notification.params as Record<string, unknown>);
    }
  });
  const report: LegacyApprovalReport = {
    respondAttempts: 0, rejections: [], accepted: null, duplicateError: "",
    probe: "", probeError: "", responseFailures: 0, cleanup: "", cleanupError: "",
    responses: [], error: "",
  };
  try {
    await host.ensureReady();
    await waitFor(() => approvals.length === batch || host.status().state !== "ready", 8_000);
    for (const approval of approvals) {
      try {
        await host.request("approval/respond", {
          approvalId: String(approval.approvalId), approved: true,
        });
      } catch (error) {
        report.rejections.push(String((error as Error)?.message ?? error));
      }
    }
    report.stateAfterRejections = host.status().state;
    try { report.cleanup = await host.request<string>("cleanup/approvals"); }
    catch (error) { report.cleanupError = String((error as Error)?.message ?? error); }
    await waitFor(() => forcedFailures >= batch, 8_000);
    try { report.probe = await host.request<string>("probe/next"); }
    catch (error) { report.probeError = String((error as Error)?.message ?? error); }
    await waitFor(() => readFrames(transcript).some((frame) =>
      frame.id === "after-limit" && !("method" in frame)));
    report.respondAttempts = forcedRespondAttempts;
    report.responseFailures = forcedFailures;
    report.responses = readFrames(transcript).filter((frame) => !("method" in frame));
    const extra = report.responses.find((frame) => frame.id === "after-limit");
    if (extra) report.response = extra;
    report.state = host.status().state;
  } catch (error) {
    report.error = String((error as Error)?.message ?? error);
  } finally {
    forcedRespondFailures = 0;
    forcedError = null;
    host.dispose();
    await Promise.race([host.waitForClose(), sleep(3_000)]);
    report.closed = host.status().state === "stopped";
  }
  return report;
}

const approvalScenarios: Array<{ name: string; label: string; config: Record<string, unknown> }> = [
  { name: "bad-year", label: "仅年份", config: { deadline: "1" } },
  { name: "bad-calendar", label: "非法日历日期", config: { deadline: "2026-02-30T00:00:00Z" } },
  { name: "bad-space", label: "本地空格时间", config: { deadline: "2026-12-18 04:00:00" } },
  { name: "future-iso", label: "合法未来 ISO", config: { deadline: "2999-01-01T00:00:00Z" } },
  { name: "future-seconds", label: "合法未来 Unix 秒", config: { deadline: 4_102_444_800 } },
  { name: "missing", label: "缺失期限", config: {} },
  { name: "huge-timeout", label: "超大有限配置期限", config: { timeoutSeconds: 1e306 } },
];
const hostReports: ScenarioReport[] = [];
for (const scenario of approvalScenarios) {
  const expectedDeadline = scenario.config.deadline;
  const report = await runApprovalScenario(scenario.name, scenario.config);
  hostReports.push(report);
  expect(`${scenario.label}握手成功且无错误`, report.state === "ready" && !report.error);
  expect(`${scenario.label}仍发出审批请求`, report.emitted === 1);
  expect(`${scenario.label}保留原始截止值`, report.deadline === expectedDeadline);
  expect(`${scenario.label}批准回执送达内核`,
    report.accepted?.accepted === true && report.response?.result?.approved === true);
}
const expired = await runApprovalScenario("past-iso", { deadline: "2000-01-01T00:00:00Z" });
hostReports.push(expired);
expect("合法过去时间握手成功且无意外错误", expired.state === "ready" && !expired.error);
expect("合法过去时间不发出审批", expired.emitted === 0);
expect("合法过去时间回 -32001",
  expired.response?.error?.code === -32001 && expired.response?.error?.message === "Approval expired");
expect("所有探针宿主均已关闭", hostReports.every((report) => report.closed === true));

const versionKernelPath = join(here, "version-kernel.mjs");

type VersionScenarioReport = {
  state: string;
  error: string;
  code: number;
  data: Record<string, unknown>;
  statusError: string;
  statusProtocolVersion?: string;
  startupFailed: boolean;
  wasReady: boolean;
  initialized: boolean;
  closed: boolean;
};

async function runVersionScenario(name: string, config: Record<string, unknown>): Promise<VersionScenarioReport> {
  const host = new HarnessHostConnection({
    hostId: `version-${name}`,
    client: {
      command: process.execPath,
      args: [versionKernelPath],
      env: { VERSION_PROBE: JSON.stringify(config), VERSION_RESULT: join(here, `version-${name}.result.json`) },
      onDiagnostic: () => {},
    },
    clientInfo: { name: "version-probe", version: "1.0" },
    supportsReconnect: false,
  });
  const report: VersionScenarioReport = {
    state: "", error: "", code: 0, data: {}, statusError: "", startupFailed: false,
    wasReady: false, initialized: false, closed: false,
  };
  host.onStatus((notification) => {
    const params = notification.params;
    if (params && typeof params === "object" && !Array.isArray(params)) {
      const record = params as Record<string, unknown>;
      if (typeof record.error === "string") report.statusError = record.error;
      if (typeof record.protocolVersion === "string") report.statusProtocolVersion = record.protocolVersion;
    }
  });
  try {
    const initialized = await host.ensureReady();
    report.initialized = Boolean(initialized);
  } catch (error) {
    report.error = String((error as Error)?.message ?? error);
    if (error instanceof HarnessRpcError) {
      report.code = error.code;
      if (error.data && typeof error.data === "object" && !Array.isArray(error.data)) {
        report.data = error.data as Record<string, unknown>;
      }
    }
  }
  const status = host.status();
  report.state = status.state;
  report.startupFailed = status.startupFailed;
  report.wasReady = status.wasReady;
  host.dispose();
  await Promise.race([host.waitForClose(), sleep(3_000)]);
  report.closed = host.status().state === "stopped";
  return report;
}

const mismatchServer = await runVersionScenario("mismatch-server", {
  protocolVersion: "9.9.9", initializedNotified: false,
});
expect("服务端版本不在兼容集合时握手失败", mismatchServer.error !== "" && !mismatchServer.initialized);
expect("服务端版本不匹配用结构化错误码 -32020", mismatchServer.code === -32020);
expect("服务端版本不匹配错误保留两端版本号",
  mismatchServer.data.claimedProtocolVersion === "0.2.0" &&
  mismatchServer.data.serverProtocolVersion === "9.9.9");
expect("服务端版本不匹配错误携带兼容集合",
  Array.isArray(mismatchServer.data.supported) &&
  (mismatchServer.data.supported as unknown[]).join(",") === "0.1.0,0.2.0");
expect("服务端版本不匹配不进入 ready", mismatchServer.state === "disconnected" && !mismatchServer.wasReady);
expect("服务端版本不匹配标记启动失败", mismatchServer.startupFailed === true);
expect("服务端版本不匹配状态保留错误文本",
  mismatchServer.statusError.includes("harness protocol version mismatch") &&
  mismatchServer.statusError.includes("client 0.2.0") &&
  mismatchServer.statusError.includes("server 9.9.9"));
expect("服务端版本不匹配不置 ready 展示版本", mismatchServer.statusProtocolVersion === undefined);
expect("服务端版本不匹配场景正常关闭", mismatchServer.closed === true);

const mismatchClient = new HarnessHostConnection({
  hostId: "version-mismatch-client",
  client: {
    command: process.execPath,
    args: [versionKernelPath],
    env: { VERSION_PROBE: JSON.stringify({ protocolVersion: "0.2.0" }) },
    onDiagnostic: () => {},
  },
  clientInfo: { name: "version-probe", version: "1.0" },
  protocolVersion: "0.9.9",
  supportsReconnect: false,
});
const mismatchClientReport: VersionScenarioReport = {
  state: "", error: "", code: 0, data: {}, statusError: "", startupFailed: false,
  wasReady: false, initialized: false, closed: false,
};
try {
  const initialized = await mismatchClient.ensureReady();
  mismatchClientReport.initialized = Boolean(initialized);
} catch (error) {
  mismatchClientReport.error = String((error as Error)?.message ?? error);
  if (error instanceof HarnessRpcError) {
    mismatchClientReport.code = error.code;
    if (error.data && typeof error.data === "object" && !Array.isArray(error.data)) {
      mismatchClientReport.data = error.data as Record<string, unknown>;
    }
  }
}
{
  const status = mismatchClient.status();
  mismatchClientReport.state = status.state;
  mismatchClientReport.startupFailed = status.startupFailed;
  mismatchClientReport.wasReady = status.wasReady;
  mismatchClientReport.statusError = status.error ?? "";
}
expect("客户端显式声明不兼容版本时握手失败",
  mismatchClientReport.error !== "" && !mismatchClientReport.initialized);
expect("客户端版本不匹配同样用 -32020", mismatchClientReport.code === -32020);
expect("客户端版本不匹配错误保留两端版本号",
  mismatchClientReport.data.claimedProtocolVersion === "0.9.9" &&
  mismatchClientReport.data.serverProtocolVersion === "0.2.0");
expect("客户端版本不匹配不进入 ready",
  mismatchClientReport.state === "disconnected" && mismatchClientReport.startupFailed === true &&
  !mismatchClientReport.wasReady);
mismatchClient.dispose();
await Promise.race([mismatchClient.waitForClose(), sleep(3_000)]);
mismatchClientReport.closed = mismatchClient.status().state === "stopped";
expect("客户端版本不匹配场景正常关闭", mismatchClientReport.closed === true);

const legacyKernel = await runVersionScenario("legacy-server", {
  protocolVersion: "0.1.0",
});
expect("服务端回 0.1.0 属兼容集合握手成功",
  legacyKernel.state === "ready" && legacyKernel.error === "" && legacyKernel.initialized === true);
expect("兼容握手保留服务端协议版本展示",
  legacyKernel.statusProtocolVersion === "0.1.0" && legacyKernel.statusError === "");
expect("兼容握手场景正常关闭", legacyKernel.closed === true);

for (const scenario of [
  { label: "审批到期", mode: "expire" as const },
  { label: "审批失效", mode: "invalidate" as const },
]) {
  const report = await runApprovalResponseFailureScenario(scenario.mode);
  expect(`${scenario.label}回包连续失败 256 次`, report.failures === 256);
  expect(`${scenario.label}回包失败后宿主仍 ready`, report.state === "ready" && report.probeError === "");
  expect(`${scenario.label}回包失败后第 257 个服务器请求收到 -32601`,
    report.probe === "ok" && report.response?.id === "after-limit" &&
    report.response?.error?.code === -32601 &&
    report.response?.error?.message === "Method not found" &&
    !("result" in (report.response ?? {})));
  expect(`${scenario.label}失败场景宿主正常关闭`, report.closed === true);
}

const legacyRetry = await runLegacyApprovalRetryScenario();
expect("旧协议审批连续三次入队失败均按错误返回",
  legacyRetry.rejections.length === 3 &&
  legacyRetry.rejections.every((message) => message === "forced legacy approval respond failure"));
expect("旧协议审批入队失败后宿主保持 ready", legacyRetry.stateAfterRejections === "ready");
expect("旧协议审批失败后重试成功",
  legacyRetry.respondAttempts === 4 && legacyRetry.accepted?.accepted === true);
expect("旧协议审批成功后重复提交被拒绝",
  legacyRetry.duplicateError === "approval is no longer pending");
expect("旧协议审批成功只写出一条响应",
  legacyRetry.responses.filter((frame) => frame.id === "request-0").length === 1);
expect("旧协议审批重复提交后仍可处理第 257 个请求",
  legacyRetry.probe === "ok" && legacyRetry.response?.id === "after-limit" &&
  (legacyRetry.response?.error as { code?: unknown; message?: unknown } | undefined)?.code === -32601 &&
  (legacyRetry.response?.error as { code?: unknown; message?: unknown } | undefined)?.message === "Method not found");
expect("旧协议审批重试场景正常关闭", legacyRetry.closed === true && legacyRetry.error === "");

const legacyCleanup = await runLegacyApprovalCleanupScenario();
expect("旧协议审批连续 256 次入队失败均保留可诊断错误",
  legacyCleanup.respondAttempts === 256 && legacyCleanup.rejections.length === 256 &&
  legacyCleanup.rejections.every((message) => message === "forced legacy approval respond failure"));
expect("旧协议审批 256 次失败后宿主仍 ready", legacyCleanup.stateAfterRejections === "ready");
expect("旧协议审批失效通知显式清理 256 个槽位",
  legacyCleanup.cleanup === "cleaned" && legacyCleanup.cleanupError === "" &&
  legacyCleanup.responseFailures === 256);
expect("旧协议审批显式清理后第 257 个请求正常处理",
  legacyCleanup.probe === "ok" && legacyCleanup.response?.id === "after-limit" &&
  (legacyCleanup.response?.error as { code?: unknown; message?: unknown } | undefined)?.code === -32601 &&
  (legacyCleanup.response?.error as { code?: unknown; message?: unknown } | undefined)?.message === "Method not found");
expect("旧协议审批失败响应不会误报成功", legacyCleanup.accepted === null);
expect("旧协议审批失败与清理未写出响应帧",
  legacyCleanup.responses.every((frame) => !String(frame.id ?? "").startsWith("request-")));
expect("旧协议审批清理场景正常关闭", legacyCleanup.closed === true && legacyCleanup.error === "");

HarnessClient.prototype.respondError = originalRespondError;
HarnessClient.prototype.respond = originalRespond;

{
  // 竞态回归：断开 + 重连窗口内并发 request 不得静默发往新代际。
  // race 假内核握手后保持沉默（probe/race 永不回包），race 探针只记录
  // 每一代真实创建的客户端，用于核对错误路径没有向任何连接写帧。
  const raceKernelPath = join(here, "race-kernel.mjs");
  const raceStarts: HarnessClient[] = [];
  const realRaceStart = HarnessClient.prototype.start;
  HarnessClient.prototype.start = function (this: HarnessClient): this {
    const args = (this as unknown as { options: { args: string[] } }).options.args;
    if (args[0] === raceKernelPath) raceStarts.push(this);
    return realRaceStart.call(this);
  };
  // 冷启动：首次 request 在 host 尚未建立 client/generation 时应复用首次握手。
  const coldHost = new HarnessHostConnection({
    hostId: "cold-probe",
    client: {
      command: process.execPath, args: [raceKernelPath],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "cold-probe", version: "1.0" },
    supportsReconnect: false,
  });
  const coldResult = await coldHost.request<string>("probe/cold");
  expect("冷启动首个 request 复用首次握手", coldResult === "probe/cold" && coldHost.status().state === "ready");
  coldHost.dispose();
  await Promise.race([coldHost.waitForClose(), sleep(3_000)]);

  // 首次握手中的并发 request 共享同一 flight，均应在 ready client 上发送。
  const connectingHost = new HarnessHostConnection({
    hostId: "connecting-probe",
    client: {
      command: process.execPath, args: [raceKernelPath],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "connecting-probe", version: "1.0" },
    supportsReconnect: false,
  });
  const connectingResults = await Promise.all([
    connectingHost.request<string>("probe/connecting"),
    connectingHost.request<string>("probe/connecting"),
  ]);
  expect("握手期间并发 request 共享首次连接", connectingResults.every((value) => value === "probe/connecting"));
  connectingHost.dispose();
  await Promise.race([connectingHost.waitForClose(), sleep(3_000)]);

  raceStarts.length = 0;
  const host = new HarnessHostConnection({
    hostId: "race-probe",
    client: {
      command: process.execPath, args: [raceKernelPath],
      onDiagnostic: () => {},
    },
    clientInfo: { name: "race-probe", version: "1.0" },
    supportsReconnect: false,
  });
  await host.ensureReady();
  expect("竞态探针：初始握手成功", host.status().state === "ready" && host.status().generation === 1);
  expect("竞态探针：初始握手只建一代客户端", raceStarts.length === 1);
  const firstClient = raceStarts[0];

  // 场景 1：重连窗口内并发 request。request() 捕获发起时代际后在
  // await ensureReady() 处挂起（共享同一初始化 flight），reconnect()
  // 同步段递增代际、替换 #client 并开启第二代 flight；await 续体复校
  // 发起时代际失败，请求明确抛错，不向任何连接发送。
  const flight = host.ensureReady();
  const raced = host.request<string>("probe/race").then(
    (value) => ({ error: "", value }),
    (error: unknown) => ({ error: String((error as Error)?.message ?? error), value: "" }),
  );
  void host.reconnect().catch(() => {});
  await flight.catch(() => {});
  const race1 = await raced;
  expect("重连窗口内并发 request 明确失败而非静默改道",
    race1.error === "harness connection changed before request" && race1.value === "");

  // 恢复：重连 flight 结束后宿主回到 ready，新请求在当前代际上正常结算。
  await waitFor(() => host.status().state === "ready");
  const generationAfterReconnect = host.status().generation;
  expect("重连窗口结束后恢复 ready", host.status().state === "ready");
  expect("重连推进了连接代际", generationAfterReconnect > 1);
  const healthy = await host.request<string>("probe/ping");
  expect("重连后正常请求正常结算", healthy === "pong");
  expect("被拒请求不占用当前连接的待答槽位",
    raceStarts[raceStarts.length - 1].pendingRequestCount === 0);

  // 场景 2：断开竞态。request() 挂起期间连接被 dispose 退役，续体读到
  // 已清空的客户端，同样明确失败，不得悬挂到超时。
  const racing = host.request<string>("probe/race");
  host.dispose();
  const race2 = await racing.then(
    (value) => ({ error: "", value }),
    (error: unknown) => ({ error: String((error as Error)?.message ?? error), value: "" }),
  );
  expect("断开窗口内并发 request 明确失败",
    race2.error === "harness connection changed before request" && race2.value === "");
  expect("dispose 之后 request 继续明确拒绝",
    (await host.request("probe/after-dispose").then(
      () => "", (error: unknown) => String((error as Error)?.message ?? error),
    )) === "harness host has stopped");

  await Promise.race([host.waitForClose(), sleep(3_000)]);
  expect("竞态探针宿主正常关闭", host.status().state === "stopped");
}

console.log(`PASS ${passed}`);
"""

KERNEL_SCRIPT = """\
import { writeFileSync } from "node:fs";
import { createInterface } from "node:readline";

const config = JSON.parse(process.env.APPROVAL_PROBE ?? "{}");
const resultPath = process.env.APPROVAL_RESULT ?? "";
const approvalId = "a".repeat(32);
const requestId = "approval-probe";
const params = {
  approvalId,
  threadId: "thread-probe",
  itemId: "item-probe",
  toolName: "boss_hr_greet",
  summary: "审批截止时间探针",
  consequential: true,
  ...(Object.prototype.hasOwnProperty.call(config, "deadline") ? { deadline: config.deadline } : {}),
};
let requested = false;
function send(frame) {
  process.stdout.write(`${JSON.stringify(frame)}\\n`);
}
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (frame.method === "initialize" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: {
      serverName: "approval-probe",
      protocolVersion: "0.2.0",
      approval: { timeoutSeconds: Object.prototype.hasOwnProperty.call(config, "timeoutSeconds") ?
        config.timeoutSeconds : 300 },
    } });
    return;
  }
  if (frame.method === "initialized" && !requested) {
    requested = true;
    send({ jsonrpc: "2.0", id: requestId, method: "item/tool/requestApproval", params });
    return;
  }
  if (frame.id === requestId && !("method" in frame)) {
    writeFileSync(resultPath, JSON.stringify(frame));
  }
});
"""

FAILURE_KERNEL_SCRIPT = """\
import { appendFileSync } from "node:fs";
import { createInterface } from "node:readline";

const [mode, transcript] = process.argv.slice(2);
const BATCH = 256;
const THREAD_ID = "thread-capacity";
const send = (frame) => process.stdout.write(`${JSON.stringify(frame)}\\n`);
let sent = false;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (transcript) appendFileSync(transcript, `${JSON.stringify(frame)}\\n`);
  if (frame.method === "initialize" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: {
      serverName: "capacity-probe",
      protocolVersion: "0.2.0",
      approval: { timeoutSeconds: 3_600 },
    } });
    return;
  }
  if (frame.method === "initialized" && !sent) {
    sent = true;
    const approvals = Array.from({ length: BATCH }, (_, index) => ({
      approvalId: `approval-${index}`,
      itemId: `item-${index}`,
      ...(mode === "expire" ? { deadline: Date.now() + 500 } : {}),
    }));
    for (const approval of approvals) {
      send({
        jsonrpc: "2.0",
        id: `request-${approval.approvalId}`,
        method: "item/tool/requestApproval",
        params: {
          approvalId: approval.approvalId,
          threadId: THREAD_ID,
          itemId: approval.itemId,
          toolName: "boss_hr_greet",
          summary: "审批待答槽位回归探针",
          consequential: true,
          ...("deadline" in approval ? { deadline: approval.deadline } : {}),
        },
      });
    }
    if (mode === "invalidate") {
      for (const approval of approvals) {
        send({
          jsonrpc: "2.0",
          method: "approval/decided",
          params: {
            threadId: THREAD_ID,
            itemId: approval.itemId,
            approval: { approvalId: approval.approvalId, approved: true },
          },
        });
      }
    }
    return;
  }
  if (frame.method === "probe/next" && "id" in frame) {
    send({ jsonrpc: "2.0", id: "after-limit", method: "unexpected" });
    send({ jsonrpc: "2.0", id: frame.id, result: "ok" });
  }
});
"""

LEGACY_APPROVAL_KERNEL_SCRIPT = """\
import { appendFileSync } from "node:fs";
import { createInterface } from "node:readline";

const [mode, transcript, countText] = process.argv.slice(2);
const count = Number(countText ?? "0");
const THREAD_ID = "thread-legacy";
const send = (frame) => process.stdout.write(`${JSON.stringify(frame)}\\n`);
let requested = false;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (transcript) appendFileSync(transcript, `${JSON.stringify(frame)}\\n`);
  if (frame.method === "initialize" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: {
      serverName: "legacy-approval-probe",
      protocolVersion: "0.2.0",
      approval: { timeoutSeconds: 3_600 },
    } });
    return;
  }
  if (frame.method === "initialized" && !requested) {
    requested = true;
    for (let index = 0; index < count; index += 1) {
      send({
        jsonrpc: "2.0",
        id: `request-${index}`,
        method: "item/tool/requestApproval",
        params: {
          approvalId: `approval-${index}`,
          threadId: THREAD_ID,
          itemId: `item-${index}`,
          toolName: "boss_hr_greet",
          summary: "旧协议审批重试探针",
          consequential: true,
        },
      });
    }
    return;
  }
  if (mode === "cleanup" && frame.method === "cleanup/approvals" && "id" in frame) {
    for (let index = 0; index < count; index += 1) {
      send({
        jsonrpc: "2.0",
        method: "approval/decided",
        params: {
          threadId: THREAD_ID,
          itemId: `item-${index}`,
          approval: { approvalId: `approval-${index}`, approved: true },
        },
      });
    }
    send({ jsonrpc: "2.0", id: frame.id, result: "cleaned" });
    return;
  }
  if (frame.method === "probe/next" && "id" in frame) {
    send({ jsonrpc: "2.0", id: "after-limit", method: "unexpected" });
    send({ jsonrpc: "2.0", id: frame.id, result: "ok" });
  }
});
"""

RACE_KERNEL_SCRIPT = """\
import { createInterface } from "node:readline";

// 竞态探针专用假内核：完成握手后保持沉默，probe/race 永不回包；
// probe/ping 立即回包，用于核对重连后的新代际可以正常结算。
const send = (frame) => process.stdout.write(`${JSON.stringify(frame)}\\n`);
let initialized = false;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (frame.method === "initialize" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: {
      serverName: "race-probe",
      protocolVersion: "0.2.0",
    } });
    return;
  }
  if (frame.method === "initialized") { initialized = true; return; }
  if (!initialized) return;
  if ((frame.method === "probe/ping" || frame.method === "probe/cold" || frame.method === "probe/connecting") && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: frame.method === "probe/ping" ? "pong" : frame.method });
  }
});
"""


VERSION_KERNEL_SCRIPT = """\
import { createInterface } from "node:readline";

const config = JSON.parse(process.env.VERSION_PROBE ?? "{}");
const send = (frame) => process.stdout.write(`${JSON.stringify(frame)}\n`);
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (frame.method === "initialize" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: {
      serverName: "version-probe",
      protocolVersion: Object.prototype.hasOwnProperty.call(config, "protocolVersion") ?
        config.protocolVersion : "0.2.0",
    } });
    return;
  }
});
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _method_body(source: str, signature: str, next_marker: str) -> str:
    start = source.find(signature)
    if start < 0:
        raise ValueError(f"{HOST} 缺少方法：{signature}")
    end = source.find(next_marker, start + len(signature))
    if end < 0:
        raise ValueError(f"{HOST} 缺少方法边界：{next_marker}")
    section = source[start:end]
    _, _, body = section.partition("{")
    return body.rsplit("}", 1)[0].strip()


def _check_structure() -> int:
    source = _read(HOST)
    deadline_source = _read(APPROVAL_DEADLINE)
    checked = 0
    for fragments in (STATE_FRAGMENTS, READY_FRAGMENTS, REQUEST_FRAGMENTS,
                      VERSION_FRAGMENTS, LIFECYCLE_FRAGMENTS, RECONNECT_FRAGMENTS, APPROVAL_FRAGMENTS,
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
    if "await this.ensureReady();\n    const client = this.#client;" not in source:
        raise ValueError(f"{HOST} 的 request() 必须在 await ensureReady() 之后捕获当前客户端")
    if source.count("client.request<T>(method, params)") != 2:
        raise ValueError(f"{HOST} 的两处发送点都必须经 request() 的代际复校")
    if source.count("route.expiry.cancel();") != 4:
        raise ValueError(f"{HOST} 的四处审批清理都必须取消期限调度")
    server_body = _method_body(
        source,
        "  #serverRequest(request: JsonRpcRequest, client: HarnessClient, generation: number): void {",
        "  #expireFinishedApprovals(",
    )
    invalidate_body = _method_body(
        source,
        "  #expireFinishedApprovals(notification: JsonRpcNotification, client: HarnessClient): void {",
        "  #clearApprovals(): void {",
    )
    if server_body.count("catch") != 1 or server_body.count(EXPIRY_FAILURE_CATCH) != 1:
        raise ValueError(f"{HOST} 的审批到期回包失败必须经 catch 调用 forgetServerRequest(request.id)")
    if invalidate_body.count("catch") != 1 or invalidate_body.count(INACTIVE_FAILURE_CATCH) != 1:
        raise ValueError(f"{HOST} 的审批失效回包失败必须经 catch 调用 forgetServerRequest(route.requestId)")
    if source.count("client.forgetServerRequest(") != 3:
        raise ValueError(f"{HOST} 的持久审批成功、到期回包失败与失效回包失败三处都必须释放待答槽位")
    protocol_source = _read(PROTOCOL)
    checked += _expect((
        'export const SUPPORTED_PROTOCOL_VERSIONS: readonly string[] = ["0.1.0", PROTOCOL_VERSION];',
        "export const PROTOCOL_VERSION_MISMATCH_CODE = -32020;",
    ), protocol_source, PROTOCOL)
    mismatch_position = source.find("const mismatch = protocolMismatch(claimedVersion, response.protocolVersion);")
    notify_position = source.find('connection.notify("initialized");')
    ready_position = source.find('this.#setState("ready");')
    if not (0 <= mismatch_position < notify_position < ready_position):
        raise ValueError(f"{HOST} 的版本比对必须位于类型校验之后、initialized 与 ready 之前")
    if "clearTimeout(route.timer)" in source:
        raise ValueError(f"{HOST} 不得继续直接清理审批计时器")
    if "2_147_483_647" in source or "Math.min(deadline - Date.now()" in source:
        raise ValueError(f"{HOST} 不得自行截断审批期限，续排归 approvalDeadline.ts")
    if "Date.now() + timeoutSeconds * 1_000" in source:
        raise ValueError(f"{HOST} 不得直接相加未饱和的超限毫秒期限")
    if "Date.now()" in deadline_source:
        raise ValueError(f"{APPROVAL_DEADLINE} 必须通过注入时钟核对剩余时间")
    if "Date.parse(" in source or "Date.parse(" in deadline_source:
        raise ValueError(f"{HOST} 与 {APPROVAL_DEADLINE} 不得使用宽松 Date.parse 解析审批截止时间")
    manifest = json.loads(_read(CLIENT_PACKAGE))
    if manifest.get("dependencies", {}).get("@boss-harness/shared") != "*":
        raise ValueError(f"{CLIENT_PACKAGE} 必须声明 @boss-harness/shared 依赖")
    lock = json.loads(_read(LOCKFILE))
    lock_client = lock.get("packages", {}).get("packages/app-client", {})
    if lock_client.get("dependencies", {}).get("@boss-harness/shared") != "*":
        raise ValueError(f"{LOCKFILE} 必须同步 @boss-harness/shared 依赖")
    return checked + 15


def _prepare_client(folder: Path) -> None:
    (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
    deadline_source = _read(APPROVAL_DEADLINE).replace(
        'from "@boss-harness/shared";', 'from "./shared.ts";'
    )
    (folder / "approvalDeadline.ts").write_text(deadline_source, encoding="utf-8")
    (folder / "protocol.ts").write_text(_read(PROTOCOL), encoding="utf-8")
    index_source = _read(CLIENT_INDEX)
    for line in (
        'export { HarnessHostConnection, HarnessHostManager } from "./host";\n',
        'export type { HarnessConnectionState, HarnessConnectionStatus, HarnessHostOptions } from "./host";\n',
    ):
        index_source = index_source.replace(line, "")
    index_source = index_source.replace('from "@boss-harness/protocol";', 'from "./protocol.ts";')
    (folder / "index.ts").write_text(index_source, encoding="utf-8")
    host_source = _read(HOST)
    host_source = host_source.replace('from "@boss-harness/protocol";', 'from "./protocol.ts";')
    host_source = host_source.replace('from "./approvalDeadline";', 'from "./approvalDeadline.ts";')
    host_source = host_source.replace('from "./index";', 'from "./index.ts";')
    (folder / "host.ts").write_text(host_source, encoding="utf-8")


def _check_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        _prepare_client(folder)
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        (folder / "approval-kernel.mjs").write_text(KERNEL_SCRIPT, encoding="utf-8")
        (folder / "approval-failure-kernel.mjs").write_text(FAILURE_KERNEL_SCRIPT, encoding="utf-8")
        (folder / "approval-legacy-kernel.mjs").write_text(LEGACY_APPROVAL_KERNEL_SCRIPT, encoding="utf-8")
        (folder / "race-kernel.mjs").write_text(RACE_KERNEL_SCRIPT, encoding="utf-8")
        (folder / "version-kernel.mjs").write_text(VERSION_KERNEL_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("宿主与审批期限行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"宿主与审批期限行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def _check_documentation(structure: int) -> int:
    docs = _read(DOCS)
    if "`check_host_connection.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_host_connection.py")
    if "`approvalDeadline.ts`" not in docs:
        raise ValueError(f"{DOCS} 缺少 approvalDeadline.ts 的调度说明")
    if "`parseApprovalDeadline()`" not in docs or "Date.parse" not in docs:
        raise ValueError(f"{DOCS} 缺少严格 ISO 审批截止时间解析说明")
    expected = f"共 {structure} 项结构、{EXPECTED_BEHAVIORS} 项行为"
    if expected not in docs:
        raise ValueError(f"{DOCS} 需说明 check_host_connection.py 检查 {expected}")
    return 5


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
    print(f"宿主连接一致：{structure} 项代际、重连与审批防护、{behavior} 项期限与宿主行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
