import {
  PROTOCOL_VERSION,
  PROTOCOL_VERSION_MISMATCH_CODE,
  SUPPORTED_PROTOCOL_VERSIONS,
  type InitializeResponse,
  type JsonRpcId,
  type JsonRpcNotification,
  type JsonRpcRequest,
} from "@boss-harness/protocol";
import { parseApprovalDeadline, scheduleApprovalExpiry, type ApprovalExpiryHandle } from "./approvalDeadline";
import { HarnessClient, HarnessRpcError, type HarnessClientOptions } from "./index";

export type HarnessConnectionState = "cold" | "starting" | "initializing" | "ready" | "disconnected" | "stopped";

export interface HarnessConnectionStatus {
  hostId: string;
  state: HarnessConnectionState;
  generation: number;
  running: boolean;
  reconnectAttempt: number;
  /** The latest connection ended before its handshake completed. Cleared on ready and explicit reconnect. */
  startupFailed: boolean;
  /** This host completed at least one handshake, so a disconnect may leave unconfirmed outcomes. */
  wasReady: boolean;
  /** Disconnected while the automatic recovery budget is not exhausted. */
  willRetry: boolean;
  retryAt?: number;
  error?: string;
  modelBridge?: InitializeResponse["modelBridge"];
  capabilities?: InitializeResponse["capabilities"];
  /** 最近一次握手回执的内核版本；断开后保留，供关于页与诊断展示。 */
  serverVersion?: InitializeResponse["serverVersion"];
  /** 最近一次握手回执的协议版本；与桌面协议常量分开展示，便于发现两端不一致。 */
  protocolVersion?: InitializeResponse["protocolVersion"];
}

export interface HarnessHostOptions {
  hostId: string;
  client: HarnessClientOptions;
  clientInfo: { name: string; version: string };
  protocolVersion?: string;
  /** Transport capability. Reconnection creates a fresh transport, never replays requests. */
  supportsReconnect?: boolean;
  autoReconnect?: { maxAttempts: number; initialDelayMs?: number; maxDelayMs?: number };
}

type ApprovalRoute = {
  requestId: JsonRpcId;
  generation: number;
  threadId: string;
  itemId: string;
  expiry: ApprovalExpiryHandle;
};

function object(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

/**
 * 握手版本比对：客户端本次声明的版本与服务端回执都必须落在显式兼容集合内。
 * 内核 `on_initialize` 已按同一集合回绝其它版本，这里守住回执被伪造或内核
 * 行为漂移的情况；集合比对而非 semver 区间，避免把「大致相近」误当兼容。
 */
function protocolMismatch(claimed: string, server: string): HarnessRpcError | null {
  if (SUPPORTED_PROTOCOL_VERSIONS.includes(claimed) && SUPPORTED_PROTOCOL_VERSIONS.includes(server)) return null;
  return new HarnessRpcError({
    code: PROTOCOL_VERSION_MISMATCH_CODE,
    message: `harness protocol version mismatch (client ${claimed}, server ${server})`,
    data: { claimedProtocolVersion: claimed, serverProtocolVersion: server,
      supported: [...SUPPORTED_PROTOCOL_VERSIONS] },
  });
}

/**
 * One host owns one process generation and one initialization flight. The design
 * follows the observed host/transport split; the recruitment kernel remains a
 * separate process. Pending mutation outcomes are never retried after disconnect.
 */
export class HarnessHostConnection {
  readonly hostId: string;
  private readonly options: HarnessHostOptions;
  #state: HarnessConnectionState = "cold";
  #generation = 0;
  #client: HarnessClient | null = null;
  #connecting: Promise<InitializeResponse> | null = null;
  #restarting: Promise<InitializeResponse> | null = null;
  #retiring: Promise<void> | null = null;
  #initialized: InitializeResponse | undefined;
  #error: string | undefined;
  #listeners = new Set<(notification: JsonRpcNotification) => void>();
  #statusListeners = new Set<(notification: JsonRpcNotification) => void>();
  #approvals = new Map<string, ApprovalRoute>();
  #retryTimer: ReturnType<typeof setTimeout> | null = null;
  #retryAt: number | undefined;
  #reconnectAttempt = 0;
  #startupFailed = false;
  #wasReady = false;

  constructor(options: HarnessHostOptions) {
    this.options = options;
    this.hostId = options.hostId;
  }

  status(): HarnessConnectionStatus {
    const retry = this.options.autoReconnect;
    return {
      hostId: this.hostId, state: this.#state, generation: this.#generation,
      running: this.#state === "ready", reconnectAttempt: this.#reconnectAttempt,
      startupFailed: this.#startupFailed, wasReady: this.#wasReady,
      // Mirrors #scheduleReconnect: observers can tell a pending retry from an exhausted budget.
      willRetry: this.#state === "disconnected" && this.options.supportsReconnect === true &&
        retry !== undefined && this.#reconnectAttempt < retry.maxAttempts,
      ...(this.#retryAt !== undefined ? { retryAt: this.#retryAt } : {}),
      ...(this.#error ? { error: this.#error } : {}),
      ...(this.#initialized ? { modelBridge: this.#initialized.modelBridge } : {}),
      ...(this.#initialized?.capabilities ? { capabilities: this.#initialized.capabilities } : {}),
      ...(this.#initialized?.serverVersion ? { serverVersion: this.#initialized.serverVersion } : {}),
      ...(this.#initialized?.protocolVersion ? { protocolVersion: this.#initialized.protocolVersion } : {}),
    };
  }

  onNotification(listener: (notification: JsonRpcNotification) => void): () => void {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  }

  /** 宿主自身的连接状态事件；内核通知不会进入这条通道，消费者无需信任帧内容。 */
  onStatus(listener: (notification: JsonRpcNotification) => void): () => void {
    this.#statusListeners.add(listener);
    return () => this.#statusListeners.delete(listener);
  }

  /** All callers share the same initialize -> initialized handshake. */
  ensureReady(): Promise<InitializeResponse> {
    if (this.#state === "stopped") return Promise.reject(new Error("harness host has stopped"));
    if (this.#state === "ready" && this.#initialized) return Promise.resolve(this.#initialized);
    if (this.#connecting) return this.#connecting;
    this.#clearRetry();
    let client: HarnessClient | null = null;
    let generation = 0;
    // Retire the previous writer before a new process opens the same session store.
    // Set the shared promise first; state observers may call ensureReady again.
    const work = Promise.resolve().then(async () => {
      if (this.#retiring) await this.#retiring;
      if (this.#connecting !== flight || this.#state === "stopped") throw new Error("harness connection superseded");
      generation = ++this.#generation;
      const connection = new HarnessClient(this.options.client);
      client = connection;
      this.#client = connection;
      this.#error = undefined;
      this.#initialized = undefined;
      connection.onNotification((notification) => {
        if (!this.#isCurrent(connection, generation)) return;
        if (notification.method === "harness/disconnected") {
          // 该名称是宿主保留的连接事件：真实断开只由已失败的传输层合成（exit、
          // 输入输出管道关闭、帧超限与 dispose 都会先置失败再发这一帧）。内核从不
          // 发送它；把内核或外部注入的同名通知当成断开会让宿主杀掉健康进程、撤销
          // 审批并发起重连，丢掉正在运行的回合。
          if (!connection.exited) return;
          const params = object(notification.params) ? notification.params : {};
          this.#disconnected(connection, generation, typeof params.message === "string" ? params.message : "harness disconnected");
          return;
        }
        this.#expireFinishedApprovals(notification, connection);
        this.#emit(notification);
      });
      connection.onRequest((request) => {
        if (this.#isCurrent(connection, generation)) this.#serverRequest(request, connection, generation);
      });
      this.#setState("starting");
      connection.start();
      this.#setState("initializing");
      const claimedVersion = this.options.protocolVersion ?? PROTOCOL_VERSION;
      const response = await connection.request<InitializeResponse>("initialize", {
        protocolVersion: claimedVersion,
        clientInfo: this.options.clientInfo,
        capabilities: { experimentalApi: false, bidirectionalRequests: true },
      });
      if (!this.#isCurrent(connection, generation)) throw new Error("harness connection superseded");
      if (!object(response) || typeof response.serverName !== "string" || typeof response.protocolVersion !== "string") {
        throw new Error("invalid harness initialize response");
      }
      // 版本不匹配必须在进入 ready 之前失败：放行会让不匹配推迟到首个具体
      // 请求才以模糊错误暴露。错误走 #disconnected 路径，状态保留两端版本号。
      const mismatch = protocolMismatch(claimedVersion, response.protocolVersion);
      if (mismatch) throw mismatch;
      connection.notify("initialized");
      this.#initialized = response;
      this.#error = undefined;
      this.#startupFailed = false;
      this.#wasReady = true;
      // A process that briefly becomes ready and crashes again must not reset
      // the retry budget. Explicit reconnect starts a new recovery budget.
      this.#setState("ready");
      return response;
    });
    const flight = work.catch((error: unknown) => {
      if (client && this.#isCurrent(client, generation)) this.#disconnected(client, generation,
        error instanceof Error ? error.message : "harness initialization failed");
      throw error;
    }).finally(() => {
      if (this.#connecting === flight) {
        this.#connecting = null;
        if (this.#state === "disconnected") this.#scheduleReconnect();
      }
    });
    this.#connecting = flight;
    return flight;
  }

  async request<T>(method: string, params?: unknown): Promise<T> {
    const generation = this.#generation;
    const started = this.#client;
    // 冷启动或首次握手中的调用应复用同一 flight；只有已经完成过握手的
    // 请求才需要把起始代际与客户端固定下来，避免正常的首次建连被误判为重连。
    const established = this.#wasReady || started !== null || this.#state === "ready";
    await this.ensureReady();
    const client = this.#client;
    if (!client || this.#state !== "ready" ||
        (established && (client !== started || this.#generation !== generation))) {
      throw new Error("harness connection changed before request");
    }
    if (method === "approval/respond" && object(params) && typeof params.approvalId === "string") {
      if (typeof params.approved !== "boolean") throw new Error("approval decision must be a boolean");
      const route = this.#approvals.get(params.approvalId);
      if (route) {
        if (route.generation !== this.#generation) throw new Error("approval belongs to a previous connection");
        if (this.#initialized?.capabilities?.durableApprovals !== true) {
          // 本机接受回包后才撤销路由与期限；帧或队列入队失败时保留同一
          // approvalId 的服务器请求槽位，供调用方显式重试。
          client.respond(route.requestId, { approved: params.approved });
          route.expiry.cancel();
          this.#approvals.delete(params.approvalId);
          return { accepted: true } as T;
        }
        // 持久审批走普通 RPC：内核接受裁决后会静默取消对应的服务器请求
        // （不向客户端发帧，application.py 的 cancel_request）。成功后必须由
        // 宿主主动释放路由、截止计时器与客户端待答槽位，否则它们要等到回合终态
        // 才清理；同一回合大量审批会把 server-... id 累计到客户端的 256 条上限，
        // 触发断连并丢掉正在运行的回合。
        const result = await client.request<T>(method, params);
        if (this.#client === client) {
          route.expiry.cancel();
          this.#approvals.delete(params.approvalId);
          client.forgetServerRequest(route.requestId);
        }
        return result;
      }
      if (this.#initialized?.capabilities?.durableApprovals !== true &&
          this.#initialized?.protocolVersion !== "0.1.0") throw new Error("approval is no longer pending");
      // v0.1 kernels can still issue approval notifications and accept the legacy method.
    }
    return client.request<T>(method, params);
  }

  /** Explicit recovery starts a fresh generation and invalidates old approvals. */
  reconnect(): Promise<InitializeResponse> {
    if (this.#state === "stopped") return Promise.reject(new Error("harness host has stopped"));
    if (this.#restarting) return this.#restarting;
    this.#clearRetry();
    const old = this.#client;
    this.#client = null;
    this.#generation += 1;
    this.#connecting = null;
    this.#initialized = undefined;
    this.#clearApprovals();
    if (old) this.#retire(old);
    this.#reconnectAttempt = 0;
    this.#startupFailed = false;
    const restart = this.ensureReady().finally(() => { if (this.#restarting === restart) this.#restarting = null; });
    this.#restarting = restart;
    this.#setState("disconnected");
    return restart;
  }

  dispose(): void {
    if (this.#state === "stopped") return;
    this.#clearRetry();
    this.#generation += 1;
    const client = this.#client;
    this.#client = null; this.#connecting = null; this.#initialized = undefined;
    this.#clearApprovals();
    if (client) this.#retire(client);
    this.#setState("stopped");
  }

  #isCurrent(client: HarnessClient, generation: number): boolean {
    return this.#client === client && this.#generation === generation && this.#state !== "stopped";
  }

  #disconnected(client: HarnessClient, generation: number, message: string): void {
    if (!this.#isCurrent(client, generation)) return;
    // A connection that never completed its handshake failed to start; a ready one dropped.
    this.#startupFailed = this.#initialized === undefined;
    this.#client = null; this.#initialized = undefined; this.#error = message;
    this.#clearApprovals();
    this.#retire(client);
    this.#setState("disconnected");
    this.#emit({ jsonrpc: "2.0", method: "harness/disconnected", params: {
      hostId: this.hostId, generation, message, outcome: "unknown", automaticReplay: false,
    } });
    if (!this.#connecting) this.#scheduleReconnect();
  }

  #retire(client: HarnessClient): void {
    client.dispose();
    const closed = client.waitForClose();
    const retiring = this.#retiring ? Promise.all([this.#retiring, closed]).then(() => {}) : closed;
    this.#retiring = retiring;
    void retiring.finally(() => { if (this.#retiring === retiring) this.#retiring = null; });
  }

  /** The synchronous dispose API remains compatible; hosts can also await teardown. */
  waitForClose(): Promise<void> { return this.#retiring ?? Promise.resolve(); }

  #scheduleReconnect(): void {
    const retry = this.options.autoReconnect;
    if (!this.options.supportsReconnect || !retry || this.#state !== "disconnected" || this.#retryTimer ||
      this.#reconnectAttempt >= retry.maxAttempts) return;
    const delay = Math.min((retry.initialDelayMs ?? 500) * 2 ** this.#reconnectAttempt, retry.maxDelayMs ?? 10_000);
    this.#retryAt = Date.now() + delay;
    this.#retryTimer = setTimeout(() => {
      this.#retryTimer = null; this.#retryAt = undefined;
      this.#reconnectAttempt += 1;
      void this.ensureReady().catch(() => { /* State and bounded retry policy report this failure. */ });
    }, delay);
    this.#retryTimer.unref();
    this.#broadcastStatus();
  }

  #clearRetry(): void {
    if (this.#retryTimer) clearTimeout(this.#retryTimer);
    this.#retryTimer = null; this.#retryAt = undefined;
  }

  #serverRequest(request: JsonRpcRequest, client: HarnessClient, generation: number): void {
    if (request.method !== "item/tool/requestApproval") {
      client.respondError(request.id, { code: -32601, message: "Method not found" }); return;
    }
    const params = request.params;
    if (!object(params) || typeof params.approvalId !== "string" || !params.approvalId ||
      typeof params.threadId !== "string" || typeof params.itemId !== "string" ||
      typeof params.toolName !== "string" || typeof params.summary !== "string" ||
      typeof params.consequential !== "boolean" || this.#approvals.has(params.approvalId)) {
      client.respondError(request.id, { code: -32602, message: "Invalid approval request" }); return;
    }
    const approvalId = params.approvalId;
    // 初始化回执来自外部进程：畸形 timeoutSeconds（字符串、NaN、负数）会让
    // 截止时间变成 NaN 或过去时间，宿主把审批静默回成 -32001，内核把工具记为
    // 未执行。非正有限数一律按默认 300 秒处理；正的超大值在换算为毫秒时
    // 饱和到 Number.MAX_VALUE，避免乘法溢出为 Infinity 后被误判成已过期。
    const configuredTimeout = this.#initialized?.approval?.timeoutSeconds;
    const timeoutSeconds = typeof configuredTimeout === "number" && Number.isFinite(configuredTimeout) &&
      configuredTimeout > 0 ? configuredTimeout : 300;
    const timeoutMilliseconds = Math.min(timeoutSeconds * 1_000, Number.MAX_VALUE);
    let deadline = Date.now() + timeoutMilliseconds;
    // 回执里的 deadline 同样来自外部进程：无法严格解析的时间串或非有限数字按缺失
    // 处理，退回初始化回执的默认期限。把损坏值当成「已过期」会让审批被静默
    // 拒绝；明确的过去时间仍按过期处理。
    const requestedDeadline = parseApprovalDeadline(params.deadline);
    if (requestedDeadline !== undefined) deadline = requestedDeadline;
    if (!Number.isFinite(deadline) || deadline <= Date.now()) {
      client.respondError(request.id, { code: -32001, message: "Approval expired" }); return;
    }
    // 单次计时器最长约 24.85 天；期限更远时由调度器按真实 deadline 分段续排，
    // 每次唤醒重新核对剩余时间，避免把一次超时触发误判为审批到期。
    const expiry = scheduleApprovalExpiry(deadline, () => {
      const route = this.#approvals.get(approvalId);
      if (route?.generation !== generation) return;
      this.#approvals.delete(approvalId);
      if (this.#isCurrent(client, generation)) {
        try { client.respondError(request.id, { code: -32001, message: "Approval expired" }); }
        catch { client.forgetServerRequest(request.id); }
      }
    }, {
      setTimer: (callback, delayMs) => {
        const timer = setTimeout(callback, delayMs);
        timer.unref();
        return timer;
      },
    });
    this.#approvals.set(approvalId, { requestId: request.id, generation, threadId: params.threadId, itemId: params.itemId, expiry });
    this.#emit({ jsonrpc: "2.0", method: "approval/requested", params });
  }

  #expireFinishedApprovals(notification: JsonRpcNotification, client: HarnessClient): void {
    if (!object(notification.params)) return;
    const params = notification.params;
    // 回合终态必须是字符串本身：String() 会把 ["completed"] 这类畸形状态
    // 转成合法值，提前撤销仍在等待的审批。
    const finishedTurn = typeof params.status === "string" &&
      ["completed", "interrupted", "blocked", "error"].includes(params.status);
    for (const [approvalId, route] of this.#approvals) {
      const completedTurn = notification.method === "thread/updated" && params.threadId === route.threadId &&
        finishedTurn;
      const completedItem = notification.method === "item/completed" &&
        // 条目与回合一样按会话作用域撤销：只比较 itemId 会让另一个会话的同名
        // 条目撤销本会话仍在等待的审批。旧内核不带 threadId 时保持原匹配。
        (params.threadId === undefined || params.threadId === route.threadId) &&
        (params.itemId === route.itemId || (object(params.item) && params.item.id === route.itemId));
      // 内核的 item/completed 只用于消息条目；工具调用的终态是 toolCall/completed，
      // 审批裁决另有 approval/decided。两者都携带 threadId 与 itemId（审批还带
      // approval id），对应 server request 已被内核静默取消，路由与计时器应在此
      // 释放，而不是等到回合终态。
      const completedToolCall = notification.method === "toolCall/completed" &&
        (params.threadId === undefined || params.threadId === route.threadId) &&
        params.itemId === route.itemId;
      const decidedApproval = notification.method === "approval/decided" &&
        (params.threadId === undefined || params.threadId === route.threadId) &&
        ((object(params.approval) && params.approval.approvalId === approvalId) ||
          params.itemId === route.itemId);
      if (!completedTurn && !completedItem && !completedToolCall && !decidedApproval) continue;
      route.expiry.cancel(); this.#approvals.delete(approvalId);
      try { client.respondError(route.requestId, { code: -32001, message: "Approval no longer active" }); }
      catch { client.forgetServerRequest(route.requestId); }
    }
  }

  #clearApprovals(): void {
    for (const route of this.#approvals.values()) route.expiry.cancel();
    this.#approvals.clear();
  }

  #setState(state: HarnessConnectionState): void { this.#state = state; this.#broadcastStatus(); }
  #broadcastStatus(): void {
    const notification: JsonRpcNotification = {
      jsonrpc: "2.0", method: "harness/connectionStatus", params: this.status(),
    };
    this.#emit(notification);
    for (const listener of this.#statusListeners) {
      try { listener(notification); } catch { /* A detached window cannot break the host. */ }
    }
  }
  #emit(notification: JsonRpcNotification): void {
    for (const listener of this.#listeners) {
      try { listener(notification); } catch { /* A detached window cannot break the host. */ }
    }
  }
}

/** Registry keeps host ownership out of individual windows. */
export class HarnessHostManager {
  #hosts = new Map<string, HarnessHostConnection>();
  #closing = false;
  #closingPromise: Promise<void> | null = null;

  add(options: HarnessHostOptions): HarnessHostConnection {
    if (this.#closing) throw new Error("harness host manager is closing");
    if (this.#hosts.has(options.hostId)) throw new Error("harness host already registered");
    const host = new HarnessHostConnection(options);
    this.#hosts.set(options.hostId, host);
    return host;
  }

  get(hostId = "local"): HarnessHostConnection {
    const host = this.#hosts.get(hostId);
    if (!host) throw new Error("unknown harness host");
    return host;
  }

  list(): HarnessConnectionStatus[] { return [...this.#hosts.values()].map((host) => host.status()); }
  dispose(): void { for (const host of this.#hosts.values()) host.dispose(); this.#hosts.clear(); }

  /**
   * 先关闭所有宿主，再等待它们的进程与标准输入输出句柄全部关闭。
   *
   * 主进程退出前必须用这个入口而不是只调用 `dispose()`：关闭升级的计时器挂在
   * 事件循环上，主进程一退出就不再运行，卡住的内核会成为孤儿进程。
   * 关闭开始后不再接受新宿主，并发的重复调用共用同一轮关闭。
   */
  close(): Promise<void> {
    if (this.#closingPromise) return this.#closingPromise;
    this.#closing = true;
    const hosts = [...this.#hosts.values()];
    this.#hosts.clear();
    let resolve!: () => void;
    let reject!: (reason: unknown) => void;
    const closing = new Promise<void>((done, fail) => {
      resolve = done;
      reject = fail;
    });
    this.#closingPromise = closing;
    void (async () => {
      try {
        for (const host of hosts) host.dispose();
        await Promise.all(hosts.map((host) => host.waitForClose()));
        resolve();
      } catch (error) {
        reject(error);
      }
    })();
    return closing;
  }
}
