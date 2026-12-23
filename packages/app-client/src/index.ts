/** A process transport. Host lifecycle and reconnection live in host.ts. */
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import type {
  JsonRpcError, JsonRpcId, JsonRpcMessage, JsonRpcNotification, JsonRpcRequest,
  JsonRpcResponse, ServerNotification,
} from "@boss-harness/protocol";

export interface HarnessClientOptions {
  command: string;
  args: string[];
  cwd?: string;
  env?: NodeJS.ProcessEnv;
  requestTimeoutMs?: number;
  /** Byte limits cover incoming and outgoing LF-delimited frames. */
  maxFrameBytes?: number;
  maxQueuedBytes?: number;
  onDiagnostic?: (message: string) => void;
}

type Pending = {
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
  timer: ReturnType<typeof setTimeout>;
};
type Outgoing = { frame: string; bytes: number; id?: JsonRpcId };

// Leave room for the kernel's shared two-second close budget and pipe scheduling.
const GRACEFUL_CLOSE_TIMEOUT_MS = 2_500;
const FORCE_KILL_TIMEOUT_MS = 1_000;

export class HarnessRpcError extends Error {
  readonly code: number;
  readonly data: unknown;

  constructor(error: JsonRpcError) {
    super(error.message);
    this.name = "HarnessRpcError";
    this.code = error.code;
    this.data = error.data;
  }
}

function validId(value: unknown): value is JsonRpcId {
  return typeof value === "string" || (typeof value === "number" && Number.isSafeInteger(value));
}

/** 进程启动失败的诊断文本：保留 errno（如 ENOENT、EACCES），而不是把所有原因都写成同一句。 */
function spawnErrorDetail(error: unknown): string {
  const value = error && typeof error === "object" ? error as { code?: unknown; message?: unknown } : null;
  const code = typeof value?.code === "string" ? value.code : "";
  const message = typeof value?.message === "string" ? value.message.trim() : "";
  if (code && message && !message.includes(code)) return `${code}: ${message}`;
  return code || message || "unknown error";
}

export class HarnessClient {
  #child: ChildProcessWithoutNullStreams | null = null;
  #pending = new Map<JsonRpcId, Pending>();
  #incoming = new Set<JsonRpcId>();
  #listeners = new Set<(n: JsonRpcNotification) => void>();
  #requestListeners = new Set<(request: JsonRpcRequest) => void>();
  #nextId = 1;
  #failure: Error | null = null;
  #buffer: Buffer = Buffer.alloc(0);
  #outgoing: Outgoing[] = [];
  #queuedBytes = 0;
  #waitingForDrain = false;
  #killTimer: ReturnType<typeof setTimeout> | null = null;
  #resolveClosed: (() => void) | null = null;
  #closed = new Promise<void>((resolveClosed) => { this.#resolveClosed = resolveClosed; });

  private readonly options: HarnessClientOptions;

  constructor(options: HarnessClientOptions) { this.options = options; }

  start(): this {
    if (this.#child || this.#failure) throw new Error("harness client cannot be started twice");
    const child = spawn(this.options.command, this.options.args, {
      cwd: this.options.cwd, env: { ...process.env, ...this.options.env }, stdio: ["pipe", "pipe", "pipe"],
      shell: false,
    });
    this.#child = child;
    // Split bytes only on LF: U+2028 and U+2029 remain valid string content.
    child.stdout.on("data", (chunk: Buffer) => this.#read(chunk));
    child.stderr.on("data", () => this.#diagnostic("backend diagnostic received"));
    // 启动失败常见于可执行文件缺失或不可执行；errno 决定用户该装 Python、修权限还是改路径。
    child.on("error", (error) => this.#fail(new Error(`harness failed to start (${spawnErrorDetail(error)}); check Python and dependencies`)));
    child.stdin.on("error", (error) => this.#fail(new Error(`harness input pipe closed (${spawnErrorDetail(error)})`)));
    child.stdin.on("drain", () => { this.#waitingForDrain = false; this.#flush(); });
    child.on("exit", (code, signal) => this.#fail(new Error(`harness exited (code=${code}, signal=${signal})`)));
    child.on("close", (code, signal) => {
      if (this.#killTimer) clearTimeout(this.#killTimer);
      this.#killTimer = null;
      this.#fail(new Error(`harness exited (code=${code}, signal=${signal})`));
      this.#resolveClosed?.(); this.#resolveClosed = null;
    });
    return this;
  }

  get exited(): boolean { return this.#failure !== null; }
  get pendingRequestCount(): number { return this.#pending.size; }

  request<T>(method: string, params?: unknown): Promise<T> {
    if (this.#failure || !this.#child?.stdin.writable) {
      return Promise.reject(this.#failure ?? new Error("harness is not running"));
    }
    const id = this.#nextId++;
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.#pending.delete(id);
        // If a command was never written, remove it; sent commands are never replayed.
        this.#removeQueued(id);
        reject(new Error(`harness request timed out: ${method}; outcome unknown, do not retry automatically`));
      }, this.options.requestTimeoutMs ?? 30_000);
      timer.unref();
      this.#pending.set(id, { resolve: (value) => resolve(value as T), reject, timer });
      try { this.#enqueue({ jsonrpc: "2.0", id, method, params }, id); }
      catch (error) {
        clearTimeout(timer); this.#pending.delete(id);
        reject(error instanceof Error ? error : new Error("could not serialize harness request"));
      }
    });
  }

  notify(method: string, params?: unknown): void {
    this.#enqueue({ jsonrpc: "2.0", method, params });
  }

  /** Answer a server request once. IDs belong only to this process generation. */
  respond(id: JsonRpcId, result: unknown): void {
    this.#respond({ jsonrpc: "2.0", id, result });
  }

  respondError(id: JsonRpcId, error: JsonRpcError): void {
    this.#respond({ jsonrpc: "2.0", id, error });
  }

  /**
   * 内核静默取消了某个服务器请求（不回帧）时，丢弃本地待答 id 而不写响应。
   *
   * 持久审批经 `approval/respond` 正常 RPC 裁决后，内核只在本进程表中取消
   * server request（rpc.py 的 `cancel_request` 不向客户端发帧）；若宿主继续保留
   * 该 id，它会计入 256 条待答上限，并在回合终态或计时器到期时向已取消的请求
   * 写出无收益的 -32001 帧。`forgetServerRequest` 只释放槽位，不产生任何输出。
   */
  forgetServerRequest(id: JsonRpcId): void {
    this.#incoming.delete(id);
  }

  onRequest(listener: (request: JsonRpcRequest) => void): () => void {
    this.#requestListeners.add(listener);
    return () => this.#requestListeners.delete(listener);
  }

  onNotification(listener: (n: JsonRpcNotification) => void): () => void {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  }

  on(method: ServerNotification, listener: (params: unknown) => void): () => void {
    return this.onNotification((n) => { if (n.method === method) listener(n.params); });
  }

  dispose(): void {
    this.#fail(new Error("harness client disposed"));
    const child = this.#child;
    if (!child) { this.#resolveClosed?.(); this.#resolveClosed = null; return; }
    if (child.exitCode !== null || child.signalCode !== null) return;
    child.stdin.end();
    if (!this.#killTimer) {
      this.#killTimer = setTimeout(() => {
        if (child.exitCode !== null || child.signalCode !== null) return;
        child.kill("SIGTERM");
        this.#killTimer = setTimeout(() => {
          if (child.exitCode === null && child.signalCode === null) {
            // 走到这里说明内核没有在 SIGTERM 之后自行结束：留一行诊断，便于定位卡住的关闭。
            this.#diagnostic("harness did not stop after SIGTERM; sent SIGKILL");
            child.kill("SIGKILL");
          }
        }, FORCE_KILL_TIMEOUT_MS);
        this.#killTimer.unref();
      }, GRACEFUL_CLOSE_TIMEOUT_MS);
      this.#killTimer.unref();
    }
  }

  /** Resolves only once the owned process and its stdio handles have closed. */
  waitForClose(): Promise<void> { return this.#closed; }

  #respond(response: JsonRpcResponse): void {
    if (!this.#incoming.has(response.id)) throw new Error("server request is no longer pending");
    // Enqueue before consuming the ID so a local serialization failure is recoverable.
    this.#enqueue(response);
    this.#incoming.delete(response.id);
  }

  /** 错误回包是尽力而为：内核帧的 id 没有长度上限，带同样 id 的回包可能超限。 */
  #rejectServerRequest(id: JsonRpcId, error: JsonRpcError): void {
    // #enqueue 抛错时不能让异常从 stdout 数据回调逃逸，否则一帧坏请求就能
    // 终止主进程。回包失败只记录诊断并释放槽位；连接状态仍由既有传输故障路径管理。
    try { this.respondError(id, error); }
    catch {
      this.forgetServerRequest(id);
      this.#diagnostic("failed to answer server request");
    }
  }

  #enqueue(payload: JsonRpcMessage, id?: JsonRpcId): void {
    if (this.#failure || !this.#child?.stdin.writable) throw this.#failure ?? new Error("harness is not running");
    const frame = `${JSON.stringify(payload)}\n`;
    const bytes = Buffer.byteLength(frame);
    if (bytes > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) throw new Error("harness frame exceeds byte limit");
    if (this.#queuedBytes + bytes > (this.options.maxQueuedBytes ?? 16 * 1024 * 1024)) {
      throw new Error("harness input queue exceeds byte limit");
    }
    this.#outgoing.push({ frame, bytes, id });
    this.#queuedBytes += bytes;
    this.#flush();
  }

  #flush(): void {
    const child = this.#child;
    if (this.#failure || this.#waitingForDrain || !child) return;
    while (this.#outgoing.length) {
      const record = this.#outgoing.shift()!;
      this.#queuedBytes -= record.bytes;
      try {
        if (!child.stdin.write(record.frame)) { this.#waitingForDrain = true; return; }
      } catch (error) { this.#fail(new Error(`harness input pipe closed (${spawnErrorDetail(error)})`)); return; }
    }
  }

  #removeQueued(id: JsonRpcId): void {
    this.#outgoing = this.#outgoing.filter((record) => {
      if (record.id !== id) return true;
      this.#queuedBytes -= record.bytes;
      return false;
    });
  }

  #read(chunk: Buffer): void {
    if (this.#failure) return;
    this.#buffer = this.#buffer.length ? Buffer.concat([this.#buffer, chunk]) : chunk;
    let end: number;
    while ((end = this.#buffer.indexOf(10)) >= 0) {
      if (end > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) { this.#oversized(); return; }
      const line = this.#buffer.subarray(0, end);
      this.#buffer = this.#buffer.subarray(end + 1);
      let decoded: string;
      try { decoded = new TextDecoder("utf-8", { fatal: true }).decode(line); }
      catch { this.#diagnostic("invalid UTF-8 protocol frame"); continue; }
      this.#onLine(decoded);
      if (this.#failure) return;
    }
    if (this.#buffer.length > (this.options.maxFrameBytes ?? 8 * 1024 * 1024)) this.#oversized();
  }

  #oversized(): void {
    this.#fail(new Error("harness output frame exceeds byte limit"));
    this.dispose();
  }

  #fail(reason: Error): void {
    if (this.#failure) return;
    this.#failure = reason;
    for (const pending of this.#pending.values()) { clearTimeout(pending.timer); pending.reject(reason); }
    this.#pending.clear(); this.#incoming.clear(); this.#outgoing = []; this.#queuedBytes = 0;
    this.#buffer = Buffer.alloc(0);
    this.#emit({ jsonrpc: "2.0", method: "harness/disconnected", params: { message: reason.message } });
  }

  #diagnostic(message: string): void {
    // Protocol frames, stderr and exception objects may contain credentials or private records.
    if (this.options.onDiagnostic) { try { this.options.onDiagnostic(message); } catch {} }
    else process.stderr.write(`[harness] ${message}\n`);
  }

  #emit(notification: JsonRpcNotification): void {
    for (const listener of this.#listeners) {
      try { listener(notification); } catch { this.#diagnostic("notification listener failed"); }
    }
  }

  #onLine(line: string): void {
    if (!line.trim()) return;
    let value: unknown;
    try { value = JSON.parse(line); }
    catch { this.#diagnostic("invalid protocol frame"); return; }
    if (!value || typeof value !== "object" || Array.isArray(value)) return;
    const message = value as Record<string, unknown>;
    if (message.jsonrpc !== "2.0") return;
    if ("id" in message && validId(message.id) && !("method" in message)) {
      const pending = this.#pending.get(message.id);
      if (!pending) return;
      // 回包必须恰好带 result 或 error 之一。两者同时存在、都缺失或 error 形状
      // 非法都是协议错误：丢弃后再等 30 秒超时，调用方只会看到「内核无响应」，
      // 无法区分内核崩溃与坏帧。已存在的请求立即按协议错误结算。
      if (("result" in message) === ("error" in message)) {
        this.#pending.delete(message.id); clearTimeout(pending.timer);
        pending.reject(new HarnessRpcError({ code: -32603, message: "invalid harness response frame" }));
        return;
      }
      if ("error" in message && (!message.error || typeof message.error !== "object" ||
        typeof (message.error as JsonRpcError).message !== "string" ||
        !Number.isSafeInteger((message.error as JsonRpcError).code))) {
        this.#pending.delete(message.id); clearTimeout(pending.timer);
        pending.reject(new HarnessRpcError({ code: -32603, message: "invalid harness error frame" }));
        return;
      }
      this.#pending.delete(message.id); clearTimeout(pending.timer);
      if (message.error) pending.reject(new HarnessRpcError(message.error as JsonRpcError));
      else pending.resolve(message.result);
      return;
    }
    if (typeof message.method !== "string" || !message.method || "result" in message || "error" in message) return;
    if (!("id" in message)) { this.#emit(value as JsonRpcNotification); return; }
    if (!validId(message.id) || this.#incoming.has(message.id)) return;
    if (this.#incoming.size >= 256) { this.#fail(new Error("too many pending server requests")); this.dispose(); return; }
    this.#incoming.add(message.id);
    const request = value as JsonRpcRequest;
    if (!this.#requestListeners.size) {
      this.#rejectServerRequest(request.id, { code: -32601, message: "Method not found" }); return;
    }
    for (const listener of this.#requestListeners) {
      try { listener(request); }
      catch {
        if (this.#incoming.has(request.id)) this.#rejectServerRequest(request.id, { code: -32603, message: "Client request handler failed" });
      }
    }
  }
}

export { HarnessHostConnection, HarnessHostManager } from "./host";
export type { HarnessConnectionState, HarnessConnectionStatus, HarnessHostOptions } from "./host";
