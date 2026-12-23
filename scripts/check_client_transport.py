#!/usr/bin/env python3
"""核对 Node 侧进程传输客户端的帧、队列与关闭边界。

`packages/app-client/src/index.ts` 启动内核子进程并按 LF 分帧读写 JSON-RPC。
这里固定：禁止 shell、stdout / stderr / stdin 三条管道、8 MiB 单帧与 16 MiB
输入队列上限、UTF-8 严格解码、回包必须恰有 result 或 error、服务器请求
256 条待答上限、关闭先 stdin.end → SIGTERM → SIGKILL，以及诊断信息不带
帧内容。自动拒答失败时必须释放待答槽位，而公共回包局部入队失败仍须保留
id 供调用方重试。任一放宽都会让外壳对坏帧、超限或崩溃的处理失真。

静态核对之外，脚本把真实 `HarnessClient` 复制到临时目录并用 Node 24 类型
剥离运行，与假内核进程核对小 maxFrameBytes 下 257 条未知请求、maxQueuedBytes
入队失败、公共 `respond()` 局部失败后的重试语义、错误 id、取消、超时后
迟到响应、重复注销、256 个持槽请求耗尽的生命周期，以及 error 帧 `code`
必须为安全整数（`1e999` 解析出的 Infinity、小数与超出安全整数范围的值都
被拒并按 `-32603` 结算，合法整数 code 原样进入 `HarnessRpcError`；NaN 与
Infinity 字面量本身会被 JSON.parse 拒绝，不在此列）。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLIENT = "packages/app-client/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
EXPECTED_BEHAVIORS = 50

SPAWN_FRAGMENTS = (
    "const GRACEFUL_CLOSE_TIMEOUT_MS = 2_500;",
    "const FORCE_KILL_TIMEOUT_MS = 1_000;",
    'return typeof value === "string" || (typeof value === "number" && Number.isSafeInteger(value));',
    'const code = typeof value?.code === "string" ? value.code : "";',
    'if (code && message && !message.includes(code)) return `${code}: ${message}`;',
    'return code || message || "unknown error";',
    'if (this.#child || this.#failure) throw new Error("harness client cannot be started twice");',
    "shell: false,",
    'stdio: ["pipe", "pipe", "pipe"],',
    'child.stdout.on("data", (chunk: Buffer) => this.#read(chunk));',
    'child.stderr.on("data", () => this.#diagnostic("backend diagnostic received"));',
    "check Python and dependencies",
    'child.stdin.on("drain", () => { this.#waitingForDrain = false; this.#flush(); });',
    'child.on("close", (code, signal) => {',
    "this.#resolveClosed?.(); this.#resolveClosed = null;",
)
REQUEST_FRAGMENTS = (
    "}, this.options.requestTimeoutMs ?? 30_000);",
    "timer.unref();",
    "this.#removeQueued(id);",
    "; outcome unknown, do not retry automatically`",
    'reject(error instanceof Error ? error : new Error("could not serialize harness request"));',
    'if (!this.#incoming.has(response.id)) throw new Error("server request is no longer pending");',
    "this.#enqueue(response);\n    this.#incoming.delete(response.id);",
    "this.#incoming.delete(id);",
)
REJECT_FRAGMENTS = (
    'try { this.respondError(id, error); }\n'
    '    catch {\n'
    '      this.forgetServerRequest(id);\n'
    '      this.#diagnostic("failed to answer server request");\n'
    '    }',
)
FRAME_FRAGMENTS = (
    "const frame = `${JSON.stringify(payload)}\\n`;",
    "const bytes = Buffer.byteLength(frame);",
    'if (bytes > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) throw new Error("harness frame exceeds byte limit");',
    "if (this.#queuedBytes + bytes > (this.options.maxQueuedBytes ?? 16 * 1024 * 1024)) {",
    'throw new Error("harness input queue exceeds byte limit");',
    "this.#outgoing.push({ frame, bytes, id });",
    "this.#queuedBytes += bytes;",
    'if (!child.stdin.write(record.frame)) { this.#waitingForDrain = true; return; }',
    "harness input pipe closed (${spawnErrorDetail(error)})",
    "while ((end = this.#buffer.indexOf(10)) >= 0) {",
    "if (end > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) { this.#oversized(); return; }",
    'decoded = new TextDecoder("utf-8", { fatal: true }).decode(line);',
    'catch { this.#diagnostic("invalid UTF-8 protocol frame"); continue; }',
    "if (this.#buffer.length > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) this.#oversized();",
    'this.#fail(new Error("harness output frame exceeds byte limit"));\n    this.dispose();',
)
FAIL_FRAGMENTS = (
    "if (this.#failure) return;",
    "for (const pending of this.#pending.values()) { clearTimeout(pending.timer); pending.reject(reason); }",
    "this.#pending.clear(); this.#incoming.clear(); this.#outgoing = []; this.#queuedBytes = 0;",
    "this.#buffer = Buffer.alloc(0);",
    'this.#emit({ jsonrpc: "2.0", method: "harness/disconnected", params: { message: reason.message } });',
    'else process.stderr.write(`[harness] ${message}\\n`);',
    "child.stdin.end();",
    'child.kill("SIGTERM");',
    "if (child.exitCode === null && child.signalCode === null) {",
    'this.#diagnostic("harness did not stop after SIGTERM; sent SIGKILL");',
    '            child.kill("SIGKILL");',
)
LINE_FRAGMENTS = (
    'if (message.jsonrpc !== "2.0") return;',
    'if ("id" in message && validId(message.id) && !("method" in message)) {',
    'if (("result" in message) === ("error" in message)) {',
    'pending.reject(new HarnessRpcError({ code: -32603, message: "invalid harness response frame" }));',
    '!Number.isSafeInteger((message.error as JsonRpcError).code)',
    'pending.reject(new HarnessRpcError({ code: -32603, message: "invalid harness error frame" }));',
    "if (message.error) pending.reject(new HarnessRpcError(message.error as JsonRpcError));",
    "else pending.resolve(message.result);",
    'if (!("id" in message)) { this.#emit(value as JsonRpcNotification); return; }',
    "if (!validId(message.id) || this.#incoming.has(message.id)) return;",
    'if (this.#incoming.size >= 256) { this.#fail(new Error("too many pending server requests")); this.dispose(); return; }',
    'this.#rejectServerRequest(request.id, { code: -32601, message: "Method not found" }); return;',
    'this.#rejectServerRequest(request.id, { code: -32603, message: "Client request handler failed" });',
)

NODE_SCRIPT = """\
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { HarnessClient, HarnessRpcError, type HarnessClientOptions } from "./index.ts";

const here = dirname(fileURLToPath(import.meta.url));
const kernel = join(here, "kernel.mjs");
const UNKNOWN_REQUESTS = 257;
let passed = 0;

function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitFor(predicate: () => boolean, timeoutMs = 4_000): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (predicate()) return true;
    await sleep(5);
  }
  return predicate();
}

type Frame = {
  id?: unknown;
  method?: unknown;
  result?: unknown;
  error?: { code?: unknown; message?: unknown };
};

function readFrames(path: string): Frame[] {
  let text = "";
  try { text = readFileSync(path, "utf8"); } catch { return []; }
  return text.split("\\n").filter(Boolean).map((line) => JSON.parse(line) as Frame);
}

async function close(client: HarnessClient): Promise<void> {
  client.dispose();
  await client.waitForClose();
}

async function runRejectScenario(
  name: string,
  limits: Pick<HarnessClientOptions, "maxFrameBytes" | "maxQueuedBytes">,
  expectedLimitError: string,
  throwingListener = false,
): Promise<void> {
  const transcript = join(here, `${name}.jsonl`);
  const diagnostics: string[] = [];
  const disconnected: string[] = [];
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "reject", transcript, String(UNKNOWN_REQUESTS)],
    cwd: here,
    ...limits,
    onDiagnostic: (message) => { diagnostics.push(message); },
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  if (throwingListener) client.onRequest(() => { throw new Error("probe listener failure"); });
  try {
    client.start();
    let limitError = "";
    try { client.notify("q", "x".repeat(80)); }
    catch (error) { limitError = String((error as Error)?.message ?? error); }
    await waitFor(() => diagnostics.length >= UNKNOWN_REQUESTS || client.exited);
    let ping = "";
    let pingError = "";
    try { ping = await client.request<string>("ping"); }
    catch (error) { pingError = String((error as Error)?.message ?? error); }
    const frames = readFrames(transcript);

    expect(`${name}：探针命中预期入队上限`, limitError === expectedLimitError);
    expect(`${name}：257 次自动拒答失败均只记录固定诊断`,
      diagnostics.length === UNKNOWN_REQUESTS &&
      diagnostics.every((message) => message === "failed to answer server request"));
    expect(`${name}：257 次自动拒答失败后连接仍存活`, !client.exited && disconnected.length === 0);
    expect(`${name}：后续正常 RPC 成功`, ping === "pong" && pingError === "");
    expect(`${name}：失败的自动拒答没有写出响应帧`,
      frames.every((frame) => typeof frame.method === "string"));
    expect(`${name}：后续正常 RPC 请求已到达内核`,
      frames.some((frame) => frame.method === "ping"));
  } finally {
    await close(client);
  }
}

async function runAutoRejectScenario(
  name: string,
  expectedCode: number,
  expectedMessage: string,
  throwingListener: boolean,
): Promise<void> {
  const transcript = join(here, `${name}.jsonl`);
  const diagnostics: string[] = [];
  const disconnected: string[] = [];
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "auto", transcript],
    cwd: here,
    onDiagnostic: (message) => { diagnostics.push(message); },
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  if (throwingListener) client.onRequest(() => { throw new Error("probe listener failure"); });
  try {
    client.start();
    await waitFor(() => readFrames(transcript).some((frame) => frame.id === "auto" && !("method" in frame)));
    let ping = "";
    let pingError = "";
    try { ping = await client.request<string>("ping"); }
    catch (error) { pingError = String((error as Error)?.message ?? error); }
    const response = readFrames(transcript).find((frame) => frame.id === "auto" && !("method" in frame));
    expect(`${name}：自动拒答回 -${Math.abs(expectedCode)}`,
      response?.error?.code === expectedCode && response?.error?.message === expectedMessage &&
      !("result" in (response ?? {})));
    expect(`${name}：自动拒答后连接仍存活且无诊断`,
      !client.exited && disconnected.length === 0 && diagnostics.length === 0);
    expect(`${name}：自动拒答后后续正常 RPC 成功`, ping === "pong" && pingError === "");
  } finally {
    await close(client);
  }
}

async function runRespondRetry(): Promise<void> {
  const transcript = join(here, "respond.jsonl");
  const diagnostics: string[] = [];
  const disconnected: string[] = [];
  let firstFailure = "";
  let retrySucceeded = false;
  let retryFailure = "";
  let duplicateRejected = false;
  let duplicateFailure = "";
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "request", transcript],
    cwd: here,
    maxFrameBytes: 128,
    onDiagnostic: (message) => { diagnostics.push(message); },
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  client.onRequest((request) => {
    if (request.method !== "ask") return;
    try {
      client.respond(request.id, "x".repeat(200));
      firstFailure = "没有抛错";
    } catch (error) {
      firstFailure = String((error as Error)?.message ?? error);
    }
    try {
      client.respond(request.id, "ok");
      retrySucceeded = true;
    } catch (error) {
      retryFailure = String((error as Error)?.message ?? error);
    }
    try {
      client.respond(request.id, "again");
      duplicateRejected = false;
    } catch (error) {
      duplicateRejected = true;
      duplicateFailure = String((error as Error)?.message ?? error);
    }
  });
  try {
    client.start();
    await waitFor(() => retrySucceeded || retryFailure !== "" || client.exited);
    let ping = "";
    let pingError = "";
    try { ping = await client.request<string>("ping"); }
    catch (error) { pingError = String((error as Error)?.message ?? error); }
    const frames = readFrames(transcript);
    const responses = frames.filter((frame) => !("method" in frame));

    expect("respond：连接保持存活", !client.exited && disconnected.length === 0);
    expect("respond：超限结果按局部入队失败抛给调用方",
      firstFailure === "harness frame exceeds byte limit");
    expect("respond：局部失败后同一 id 仍可成功重试", retrySucceeded && retryFailure === "");
    expect("respond：重试成功后同一 id 不可再次应答",
      duplicateRejected && duplicateFailure === "server request is no longer pending");
    expect("respond：局部失败与重试不产生自动拒答诊断", diagnostics.length === 0);
    expect("respond：后续正常 RPC 成功", ping === "pong" && pingError === "");
    expect("respond：内核只收到成功重试的响应帧",
      responses.length === 1 && responses[0]?.id === "retry" && responses[0]?.result === "ok" &&
      !("error" in (responses[0] ?? {})));
  } finally {
    await close(client);
  }
}

async function runRequestLifecycle(): Promise<void> {
  const transcript = join(here, "lifecycle.jsonl");
  const diagnostics: string[] = [];
  const disconnected: string[] = [];
  const seen: Array<{ id: string; method: string }> = [];
  let wrongIdError = "";
  let cancelledResponseError = "";
  let duplicateResponseError = "";
  let respondSucceeded = false;
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "lifecycle", transcript],
    cwd: here,
    onDiagnostic: (message) => { diagnostics.push(message); },
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  client.onRequest((request) => {
    seen.push({ id: String(request.id), method: request.method });
  });
  try {
    client.start();
    await waitFor(() => seen.length >= 2 || client.exited);
    try { client.respond("wrong", "bad"); }
    catch (error) { wrongIdError = String((error as Error)?.message ?? error); }
    client.forgetServerRequest("a");
    client.forgetServerRequest("a");
    try { client.respond("a", "late"); }
    catch (error) { cancelledResponseError = String((error as Error)?.message ?? error); }
    try {
      client.respond("b", "ok");
      respondSucceeded = true;
    } catch (error) { duplicateResponseError = String((error as Error)?.message ?? error); }
    try { client.respond("b", "again"); }
    catch (error) { duplicateResponseError = String((error as Error)?.message ?? error); }
    client.forgetServerRequest("b");
    let ping = "";
    let pingError = "";
    try { ping = await client.request<string>("ping"); }
    catch (error) { pingError = String((error as Error)?.message ?? error); }
    await waitFor(() => readFrames(transcript).some((frame) => frame.id === "b" && !("method" in frame)));
    const responses = readFrames(transcript).filter((frame) => !("method" in frame));

    expect("lifecycle：错误 request id 不结算其它待答请求",
      seen.length === 2 && wrongIdError === "server request is no longer pending");
    expect("lifecycle：取消后的迟到响应被拒绝且重复取消幂等",
      cancelledResponseError === "server request is no longer pending");
    expect("lifecycle：有效响应成功且重复响应被拒绝",
      respondSucceeded && duplicateResponseError === "server request is no longer pending");
    expect("lifecycle：取消与注销后连接和正常 RPC 不受影响",
      !client.exited && disconnected.length === 0 && ping === "pong" && pingError === "");
    expect("lifecycle：内核只收到有效响应且无诊断",
      responses.length === 1 && responses[0]?.id === "b" && responses[0]?.result === "ok" &&
      diagnostics.length === 0 && client.pendingRequestCount === 0);
  } finally {
    await close(client);
  }
}

async function runRequestTimeoutLateResponse(): Promise<void> {
  const transcript = join(here, "timeout-late.jsonl");
  const disconnected: string[] = [];
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "timeout", transcript],
    cwd: here,
    requestTimeoutMs: 80,
    onDiagnostic: () => {},
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  try {
    client.start();
    let timeoutError = "";
    try { await client.request("slow"); }
    catch (error) { timeoutError = String((error as Error)?.message ?? error); }
    const pendingAfterTimeout = client.pendingRequestCount;
    const next = await client.request<string>("next");
    expect("timeout：超时错误说明结果未知且不自动重试",
      timeoutError.includes("harness request timed out: slow") &&
      timeoutError.includes("outcome unknown, do not retry automatically"));
    expect("timeout：超时只移除对应待答请求", pendingAfterTimeout === 0);
    expect("timeout：迟到响应不会结算后续请求", next === "next-ok");
    expect("timeout：迟到响应处理后仍可正常使用",
      !client.exited && disconnected.length === 0 && client.pendingRequestCount === 0);
  } finally {
    await close(client);
  }
}

async function runHeldSlotExhaustion(): Promise<void> {
  const transcript = join(here, "held-exhaustion.jsonl");
  const disconnected: string[] = [];
  const seen: Array<{ id: string; method: string }> = [];
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "held", transcript],
    cwd: here,
    onDiagnostic: () => {},
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  client.onRequest((request) => {
    seen.push({ id: String(request.id), method: request.method });
  });
  try {
    client.start();
    await waitFor(() => client.exited, 4_000);
    let lateResponseError = "";
    try { client.respond(0, "late"); }
    catch (error) { lateResponseError = String((error as Error)?.message ?? error); }
    let forgetError = "";
    try { client.forgetServerRequest(0); }
    catch (error) { forgetError = String((error as Error)?.message ?? error); }
    expect("held：第 257 个待答请求触发固定容量错误",
      client.exited && disconnected.length === 1 &&
      disconnected[0] === "too many pending server requests");
    expect("held：耗尽前恰好保留 256 个服务器请求", seen.length === 256);
    expect("held：失败清空待答槽位且迟到响应被拒绝",
      lateResponseError === "server request is no longer pending" &&
      client.pendingRequestCount === 0);
    expect("held：显式注销已清理请求保持幂等", forgetError === "");
  } finally {
    await close(client);
  }
}

async function runErrorCodeValidation(): Promise<void> {
  const transcript = join(here, "error-code.jsonl");
  const diagnostics: string[] = [];
  const disconnected: string[] = [];
  const client = new HarnessClient({
    command: process.execPath,
    args: [kernel, "errorcode", transcript],
    cwd: here,
    onDiagnostic: (message) => { diagnostics.push(message); },
  });
  client.on("harness/disconnected", (params) => {
    const message = (params as { message?: unknown } | null)?.message;
    disconnected.push(typeof message === "string" ? message : "");
  });
  try {
    client.start();
    await waitFor(() => readFrames(transcript).some((frame) => frame.method === "ready"));
    // 坏帧不得透传帧内非安全整数 code（含 1e999 解析出的 Infinity 与 NaN），
    // 必须按协议错误结算；默认 30 秒超时兜底「误放行则退化为等超时」。
    const settle = (method: string): Promise<unknown> =>
      client.request(method).then(
        (value) => ({ ok: true, value }),
        (error: Error) => ({ ok: false, error }),
      );
    const [overflow, fractional, maxSafePlusOne] = await Promise.all([
      settle("overflow"), settle("fractional"), settle("max-safe-plus-one"),
    ]);
    const isProtocolError = (item: unknown) => {
      const settled = item as { ok: boolean; error?: Error };
      return settled.ok === false && settled.error instanceof HarnessRpcError &&
        settled.error.code === -32603 && settled.error.message === "invalid harness error frame";
    };

    expect("errorcode：1e999（解析为 Infinity）code 帧按协议错误结算", isProtocolError(overflow));
    expect("errorcode：小数 code 帧按协议错误结算", isProtocolError(fractional));
    expect("errorcode：超出安全整数范围的 code 帧按协议错误结算", isProtocolError(maxSafePlusOne));
    expect("errorcode：坏帧处理后连接保持存活且无诊断",
      !client.exited && disconnected.length === 0 && diagnostics.length === 0 &&
      client.pendingRequestCount === 0);

    const integer = await client.request("integer").then(
      (value) => ({ ok: true, value }),
      (error: Error) => ({ ok: false, error }),
    );
    const negativeInteger = await client.request("negative-integer").then(
      (value) => ({ ok: true, value }),
      (error: Error) => ({ ok: false, error }),
    );
    expect("errorcode：合法整数 code 原样进入 HarnessRpcError",
      integer.ok === false && integer.error.name === "HarnessRpcError" &&
      (integer as { error: HarnessRpcError }).error.code === -32001 &&
      (integer as { error: HarnessRpcError }).error.message === "denied" &&
      negativeInteger.ok === false && negativeInteger.error.name === "HarnessRpcError" &&
      (negativeInteger as { error: HarnessRpcError }).error.code === -32011 &&
      (negativeInteger as { error: HarnessRpcError }).error.message === "paused");
    expect("errorcode：全程无断连与额外诊断",
      !client.exited && disconnected.length === 0 && diagnostics.length === 0 &&
      client.pendingRequestCount === 0);
  } finally {
    await close(client);
  }
}

await runRejectScenario(
  "frame",
  { maxFrameBytes: 64 },
  "harness frame exceeds byte limit",
);
await runRejectScenario(
  "queue",
  { maxFrameBytes: 128, maxQueuedBytes: 64 },
  "harness input queue exceeds byte limit",
);
await runRejectScenario(
  "handler",
  { maxFrameBytes: 64 },
  "harness frame exceeds byte limit",
  true,
);
await runAutoRejectScenario(
  "no-listener",
  -32601,
  "Method not found",
  false,
);
await runAutoRejectScenario(
  "handler-error",
  -32603,
  "Client request handler failed",
  true,
);
await runRespondRetry();
await runRequestLifecycle();
await runRequestTimeoutLateResponse();
await runHeldSlotExhaustion();
await runErrorCodeValidation();
console.log(`PASS ${passed}`);
"""

KERNEL_SCRIPT = """\
import { appendFileSync } from "node:fs";
import { createInterface } from "node:readline";

const [mode, transcript, countText] = process.argv.slice(2);
const send = (frame) => process.stdout.write(`${JSON.stringify(frame)}\\n`);
if (mode === "reject") {
  for (let id = 0; id < Number(countText ?? "0"); id += 1) {
    send({ jsonrpc: "2.0", id, method: "x" });
  }
} else if (mode === "request") {
  send({ jsonrpc: "2.0", id: "retry", method: "ask" });
} else if (mode === "auto") {
  send({ jsonrpc: "2.0", id: "auto", method: "ask" });
} else if (mode === "lifecycle") {
  send({ jsonrpc: "2.0", id: "a", method: "ask" });
  send({ jsonrpc: "2.0", id: "b", method: "ask" });
} else if (mode === "held") {
  for (let id = 0; id < 257; id += 1) {
    send({ jsonrpc: "2.0", id, method: "held" });
  }
} else if (mode === "errorcode") {
  process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", method: "ready" })}\n`);
}

let slowId = null;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", (line) => {
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (transcript) appendFileSync(transcript, `${JSON.stringify(frame)}\\n`);
  if (frame.method === "ping" && "id" in frame) {
    send({ jsonrpc: "2.0", id: frame.id, result: "pong" });
  }
  if (mode === "errorcode" && "id" in frame) {
    // 直写数字字面量：1e999 被 JSON.parse 解析为 Infinity；NaN / Infinity 字面量
    // 本身会被 JSON.parse 拒绝（走 invalid protocol frame），不在本场景覆盖。
    const errorFrames = {
      overflow: '{"jsonrpc":"2.0","id":ID,"error":{"code":1e999,"message":"bad"}}',
      fractional: '{"jsonrpc":"2.0","id":ID,"error":{"code":1.5,"message":"bad"}}',
      "max-safe-plus-one": '{"jsonrpc":"2.0","id":ID,"error":{"code":9007199254740992,"message":"bad"}}',
      integer: '{"jsonrpc":"2.0","id":ID,"error":{"code":-32001,"message":"denied"}}',
      "negative-integer": '{"jsonrpc":"2.0","id":ID,"error":{"code":-32011,"message":"paused"}}',
    };
    const template = errorFrames[frame.method];
    if (template) process.stdout.write(`${template.replace("ID", JSON.stringify(frame.id))}\\n`);
  }
  if (mode === "timeout" && frame.method === "slow" && "id" in frame) {
    slowId = frame.id;
  }
  if (mode === "timeout" && frame.method === "next" && "id" in frame) {
    if (slowId !== null) send({ jsonrpc: "2.0", id: slowId, result: "late" });
    send({ jsonrpc: "2.0", id: frame.id, result: "next-ok" });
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
        raise ValueError(f"{CLIENT} 缺少方法：{signature}")
    end = source.find(next_marker, start + len(signature))
    if end < 0:
        raise ValueError(f"{CLIENT} 缺少方法边界：{next_marker}")
    section = source[start:end]
    _, _, body = section.partition("{")
    return body.rsplit("}", 1)[0].strip()


def _check_structure() -> int:
    source = _read(CLIENT)
    checked = 0
    for fragments in (SPAWN_FRAGMENTS, REQUEST_FRAGMENTS, FRAME_FRAGMENTS,
                      FAIL_FRAGMENTS, LINE_FRAGMENTS, REJECT_FRAGMENTS):
        checked += _expect(fragments, source, CLIENT)
    respond_body = _method_body(
        source,
        "  #respond(response: JsonRpcResponse): void {",
        "  /** 错误回包是尽力而为",
    )
    reject_body = _method_body(
        source,
        "  #rejectServerRequest(id: JsonRpcId, error: JsonRpcError): void {",
        "  #enqueue(",
    )
    forget_body = _method_body(
        source,
        "  forgetServerRequest(id: JsonRpcId): void {",
        "  onRequest(",
    )
    if "finally" in respond_body or respond_body.count("this.#incoming.delete(response.id);") != 1:
        raise ValueError(f"{CLIENT} 的公共 #respond 局部入队失败时不得删除待答 id")
    if (reject_body.count("this.forgetServerRequest(id);") != 1
            or "this.#incoming.delete(" in reject_body):
        raise ValueError(f"{CLIENT} 的 #rejectServerRequest 失败时必须经 forgetServerRequest(id) 释放槽位")
    if forget_body != "this.#incoming.delete(id);":
        raise ValueError(f"{CLIENT} 的 forgetServerRequest 只能释放待答槽位，不得产生输出")
    if source.count("this.#rejectServerRequest(") != 2 or source.count("this.forgetServerRequest(") != 1:
        raise ValueError(f"{CLIENT} 的两条自动拒答必须统一经 #rejectServerRequest，并由失败分支释放槽位")
    checked += 4
    # 反向断言：不得启用 shell、不得把帧内容写进诊断、不得直接打印未分类消息。
    for forbidden in ("shell: true", 'stdio: ["inherit"', "console.log(", "console.error("):
        if forbidden in source:
            raise ValueError(f"{CLIENT} 不得包含 {forbidden}")
    if 'this.#diagnostic("invalid protocol frame");' not in source:
        raise ValueError(f"{CLIENT} 的坏帧诊断必须是不带内容的固定文本")
    if "harness request timed out" not in source or "do not retry automatically" not in source:
        raise ValueError(f"{CLIENT} 的超时必须提示结果未知且不自动重试")
    if 'typeof (message.error as JsonRpcError).code !== "number"' in source:
        raise ValueError(f"{CLIENT} 的 error 帧 code 必须用 Number.isSafeInteger 收口，不得退回 typeof 检查")
    return checked + 1


def _check_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        source = _read(CLIENT)
        # 只驱动 HarnessClient：去掉对 host.ts 的再导出，其余源码原样使用。
        for line in ('export { HarnessHostConnection, HarnessHostManager } from "./host";\n',
                     'export type { HarnessConnectionState, HarnessConnectionStatus, HarnessHostOptions } from "./host";\n'):
            source = source.replace(line, "")
        (folder / "index.ts").write_text(source, encoding="utf-8")
        (folder / "driver.ts").write_text(NODE_SCRIPT, encoding="utf-8")
        (folder / "kernel.mjs").write_text(KERNEL_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", str(folder / "driver.ts")],
                capture_output=True, text=True, timeout=30, cwd=str(folder),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("进程传输客户端行为驱动超时") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("进程传输客户端行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"进程传输客户端行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def _check_documentation(structure: int) -> int:
    docs = _read(DOCS)
    expected = f"共 {structure} 项结构、{EXPECTED_BEHAVIORS} 项行为"
    required = (
        "`check_client_transport.py`",
        "`forgetServerRequest(id)`",
        "`maxFrameBytes`",
        "`maxQueuedBytes`",
        expected,
    )
    missing = [fragment for fragment in required if fragment not in docs]
    if missing:
        raise ValueError(f"{DOCS} 缺少进程传输客户端说明：" + "、".join(missing))
    return len(required)


def check_client_transport() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_client_transport()
    except ValueError as error:
        print(f"进程传输客户端核对失败，{error}", file=sys.stderr)
        return 2
    print(f"进程传输客户端一致：{structure} 项结构、{behavior} 项真实模块行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
