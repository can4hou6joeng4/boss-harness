import { randomUUID } from "node:crypto";
import { BrowserWindow, WebContentsView, session, type Session } from "electron";
import type { PlatformLoginStatus, PlatformLoginContext } from "@boss-harness/protocol";
import { ClientMethods } from "@boss-harness/protocol";
import { isLoginVerificationUrl, isOfficialLoginUrl, loginCaptureReadiness, loginViewBounds } from "./security";
import { loginFailureDetail, loginFailureReason, loginViewGoneSummary } from "./loginFailure";
import { selectLoginCookies } from "./loginCookies";

import { attemptIdOf, loginAttemptOf } from "./loginAttempt";

type Request = <T>(method: string, params?: unknown) => Promise<T>;

/** 这些本地失败都表示保存结果未知：取消回执若带回终态，以内核为准。 */
const TERMINAL_CANCEL_CODES: ReadonlySet<string> = new Set([
  "LOGIN_TIMEOUT", "LOGIN_SAVE_FAILED", "LOGIN_CONNECTION_LOST", "LOGIN_READBACK_INVALID",
]);

/** The official page never receives a preload, Node, IPC or the app session. */
export class PlatformLogin {
  private view: WebContentsView | null = null;
  private browserSession: Session | null = null;
  private parent: BrowserWindow | null = null;
  private attempt = "";
  private generation = 0;
  /** 当前 generation 正在等待 `platform/login/start` 回执的编号；0 表示无在途启动。 */
  private pendingStart = 0;
  /** 旧 start 回执带回的进行中 attempt，等当前 start 决定接管或放弃后再取消。 */
  private deferredCancels = new Map<string, number>();
  /** attempt id 已按哪个 generation 发过取消，阻止迟到回执重发，同时允许新 generation 显式取消。 */
  private cancelClaimed = new Map<string, number>();
  private captureTimer: ReturnType<typeof setTimeout> | undefined;
  private pollTimer: ReturnType<typeof setTimeout> | undefined;
  private deadlineTimer: ReturnType<typeof setTimeout> | undefined;
  private detachParent: (() => void) | undefined;
  private status: PlatformLoginStatus = { state: "idle", summary: "尚未开始扫码登录" };

  constructor(private request: Request, private publish: (status: PlatformLoginStatus) => void) {}

  read(): PlatformLoginStatus {
    const contents = this.view?.webContents;
    const available = Boolean(contents && !contents.isDestroyed());
    return { ...this.status, browser: { available, loading: available && contents!.isLoading(),
      canGoBack: available && contents!.canGoBack(), canGoForward: available && contents!.canGoForward() } };
  }

  private update(status: PlatformLoginStatus): void {
    // 阶段与页面身份只属于进行中或成功的登录；取消、失败、风控与停用不能沿用旧观察。
    const keep = ["opening", "waiting", "saving", "succeeded"].includes(status.state);
    this.status = { ...this.status, state: status.state, summary: status.summary, code: status.code,
      phase: status.phase ?? (keep ? this.status.phase : undefined),
      identity: status.identity ?? (keep ? this.status.identity : undefined) };
    this.publish(this.read());
  }

  async open(parent: BrowserWindow, threadId: string): Promise<PlatformLoginStatus> {
    if (["opening", "waiting", "saving"].includes(this.status.state)) {
      // 只有仍由窗口托管的进行中登录才占用；父窗口已释放说明上次异常退出留下了
      // 残留状态，不应把同一线程的再次打开挡成「另一个窗口占用」。
      if (this.parent && (this.parent !== parent || this.status.threadId !== threadId))
        throw new Error("another thread owns this login");
      if (this.parent) return this.read();
    }
    this.closeBrowser();
    this.status = { state: "idle", summary: "", threadId, browserId: randomUUID() };
    const generation = ++this.generation;
    this.parent = parent;
    const hide = (): void => { if (generation === this.generation && this.view) this.view.setVisible(false); };
    const cancel = (): void => { if (generation === this.generation) this.cancel(); };
    parent.on("resize", hide);
    parent.on("hide", hide);
    parent.once("closed", cancel);
    parent.webContents.on("did-start-loading", hide);
    parent.webContents.on("render-process-gone", cancel);
    this.detachParent = () => {
      // 窗口关闭时 `closed` 监听器会走到这里：此时 BrowserWindow 已销毁，
      // 读取 `parent.webContents` 会抛 "Object has been destroyed"。清理监听失败
      // 不能阻断 closeBrowser 后续的状态重置与视图/会话释放。
      try {
        if (parent.isDestroyed()) return;
        parent.removeListener("resize", hide);
        parent.removeListener("hide", hide);
        parent.removeListener("closed", cancel);
        const contents = parent.webContents;
        if (!contents.isDestroyed()) {
          contents.removeListener("did-start-loading", hide);
          contents.removeListener("render-process-gone", cancel);
        }
      } catch {
        // 窗口在清理过程中被销毁：没有可移除的监听器。
      }
    };
    this.attempt = "";
    this.pendingStart = generation;
    this.update({ state: "opening", phase: "scan", identity: "unknown", summary: "正在准备官方页面，请稍候…" });
    try {
      const raw = await this.request<unknown>(ClientMethods.platformLoginStart);
      const attempt = loginAttemptOf(raw);
      const id = attemptIdOf(raw);
      if (generation !== this.generation) {
        if (id && (!attempt || ["opening", "waiting", "saving"].includes(attempt.state)))
          this.deferOrCancelAttempt(id, generation);
        return this.read();
      }
      if (!attempt) {
        // 无法识别的回执不能写入状态机；内核可能已创建 attempt，按合法 id 补发取消。
        if (id) this.deferOrCancelAttempt(id, generation);
        this.update({ state: "failed", code: "LOGIN_OPEN_FAILED",
          summary: "官方登录页回执无法识别，请检查本机连接与内核版本后重试" });
        this.closeBrowser();
        return this.read();
      }
      if (attempt.id) this.deferredCancels.delete(attempt.id);
      if (attempt.state === "saving" && attempt.id) {
        // 内核在已有保存任务时直接返回该 attempt。接管它并继续轮询，
        // 否则「正在验证」永不收敛；保留父窗口让取消动作仍然可达。
        this.attempt = attempt.id;
        this.update(attempt);
        this.startDeadline(generation);
        this.poll(generation);
        return this.read();
      }
      if (attempt.state !== "waiting" || !attempt.id) {
        if (["opening", "waiting", "saving"].includes(attempt.state)) {
          // 回执照样是进行中的登录，但缺少推进所需的 attempt id：写入状态机会
          // 把界面锁在等待/保存，浏览器却已关闭，之后 open() 只会被占用判定拒绝，
          // control(cancel) 也因父窗口为空被忽略。按失败结束本次尝试。
          this.update({ state: "failed", code: "LOGIN_OPEN_FAILED",
            summary: "官方登录页回执缺少登录尝试编号，请检查本机连接与内核版本后重试" });
          this.closeBrowser();
          return this.read();
        }
        this.update(attempt); this.closeBrowser(); return this.read();
      }
      this.attempt = attempt.id;
      this.update(attempt);
      this.createBrowser(parent, generation);
    } catch (error) {
      if (generation === this.generation) {
        const attempt = this.attempt;
        this.attempt = "";
        if (attempt) this.deferOrCancelAttempt(attempt, generation);
        const failure = loginFailureDetail(error);
        this.logFailure("platform login start request failed", error);
        this.update({ state: "failed", code: failure.code ?? "LOGIN_OPEN_FAILED",
          summary: `无法打开官方页面：${loginFailureReason(error)}` });
        this.closeBrowser();
      } else {
        this.logFailure("platform login start request failed after cancellation", error);
      }
    } finally {
      if (this.pendingStart === generation) {
        this.pendingStart = 0;
        this.flushDeferredCancels();
      }
    }
    return this.read();
  }

  private createBrowser(parent: BrowserWindow, generation: number): void {
    // `inMemory:` 前缀让 Electron 只在内存中持有该分区，认证 cookie（`wt2`、`__zp_stoken__`）
    // 不落盘，进程退出即清；保留唯一后缀是为了每次登录互不共享存储。
    const isolated = session.fromPartition(`inMemory:boss-platform-login:${randomUUID()}`);
    this.browserSession = isolated;
    isolated.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
    isolated.setPermissionCheckHandler(() => false);
    isolated.on("will-download", event => event.preventDefault());
    const view = new WebContentsView({ webPreferences: {
      session: isolated, contextIsolation: true, sandbox: true, nodeIntegration: false,
      nodeIntegrationInSubFrames: false, webviewTag: false, devTools: false, webSecurity: true,
      allowRunningInsecureContent: false, safeDialogs: true, navigateOnDragDrop: false,
    } });
    this.view = view;
    view.setVisible(false);
    parent.contentView.addChildView(view);
    view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    view.webContents.on("will-navigate", (event, url) => { if (!isOfficialLoginUrl(url)) event.preventDefault(); });
    view.webContents.on("will-frame-navigate", event => {
      if (event.isMainFrame && !isOfficialLoginUrl(event.url)) event.preventDefault();
    });
    view.webContents.on("will-redirect", (event, url, _inPlace, mainFrame) => {
      if (mainFrame && !isOfficialLoginUrl(url)) event.preventDefault();
    });
    view.webContents.on("will-attach-webview", event => event.preventDefault());
    view.webContents.on("will-prevent-unload", event => event.preventDefault());
    view.webContents.on("did-navigate", () => this.scheduleCapture(generation));
    view.webContents.on("did-navigate-in-page", (_event, _url, mainFrame) => { if (mainFrame) this.scheduleCapture(generation); });
    view.webContents.on("did-finish-load", () => this.scheduleCapture(generation));
    const navigationChanged = (): void => { if (generation === this.generation) this.publish(this.read()); };
    view.webContents.on("did-start-loading", navigationChanged);
    view.webContents.on("did-stop-loading", navigationChanged);
    view.webContents.on("did-navigate", navigationChanged);
    view.webContents.on("did-navigate-in-page", navigationChanged);
    view.webContents.on("did-fail-load", (_event, errorCode, _description, _url, mainFrame) => {
      if (mainFrame && errorCode !== -3 && generation === this.generation && this.status.state === "waiting") {
        this.update({ state: "failed", code: "LOGIN_PAGE_UNAVAILABLE", summary: "官方登录页未能加载，请检查网络后重新打开" });
        // 与崩溃路径一致：失败状态先落定，再释放内核 attempt 与本地视图。
        this.cancel();
      }
    });
    view.webContents.on("render-process-gone", (_event, details) => {
      if (generation !== this.generation || this.status.state !== "waiting") return;
      this.update({ state: "failed", code: "LOGIN_VIEW_CRASHED", summary: loginViewGoneSummary(details) });
      // cancel 会释放内核 attempt、作废 generation 并关闭视图；状态已是 failed，不会再被改成已取消。
      this.cancel();
    });
    isolated.cookies.on("changed", (_event, cookie, _cause, removed) => {
      if (!removed && ["wt2", "__zp_stoken__"].includes(cookie.name)) this.scheduleCapture(generation);
    });
    this.publish(this.read());
    void view.webContents.loadURL("https://www.zhipin.com/web/user/").catch(() => { /* did-fail-load supplies a fixed message. */ });
    this.startDeadline(generation);
  }

  /** 等待与保存共用同一截止时间；触发后取消与状态写入沿用既有路径。 */
  private startDeadline(generation: number): void {
    if (this.deadlineTimer) clearTimeout(this.deadlineTimer);
    this.deadlineTimer = setTimeout(() => {
      if (generation !== this.generation) return;
      const saving = this.status.state === "saving";
      this.cancel();
      this.update({ state: "failed", code: "LOGIN_TIMEOUT", summary: saving
        ? "等待已超过五分钟，保存已停止，登录态可能已更新，请手动检查后再重新登录"
        : "等待已超过五分钟。请重新打开官方页面，选择已有身份并完成页面提示" });
    }, 5 * 60_000);
  }

  /** Only the owning window and the current browser generation may place/control the view. */
  control(parent: BrowserWindow, action: "layout" | "back" | "forward" | "reload" | "cancel", context: PlatformLoginContext): PlatformLoginStatus {
    if (parent !== this.parent || context.threadId !== this.status.threadId || context.browserId !== this.status.browserId) return this.read();
    if (action === "cancel") return this.cancel();
    const view = this.view;
    if (!view || view.webContents.isDestroyed()) return this.read();
    if (action === "layout") {
      const bounds = loginViewBounds(context.bounds, parent.getContentBounds());
      if (!context.visible || !bounds || parent.isDestroyed() || !parent.isVisible()) { view.setVisible(false); return this.read(); }
      view.setBounds(bounds);
      // Give the official page a desktop viewport, fitted within the native pane.
      // Browser zoom alone leaves the site's narrow-window form without a QR switch.
      const pageWidth = Math.max(1040, bounds.width);
      const scale = bounds.width / pageWidth;
      view.webContents.enableDeviceEmulation({ screenPosition: "desktop", screenSize: { width: 0, height: 0 },
        viewPosition: { x: 0, y: 0 }, deviceScaleFactor: 0,
        viewSize: { width: pageWidth, height: Math.round(bounds.height / scale) }, scale });
      view.setVisible(true);
    } else if (this.status.state === "waiting") {
      if (action === "back" && view.webContents.canGoBack()) view.webContents.goBack();
      if (action === "forward" && view.webContents.canGoForward()) view.webContents.goForward();
      if (action === "reload") view.webContents.reload();
    }
    return this.read();
  }

  private scheduleCapture(generation: number): void {
    if (generation !== this.generation || this.status.state !== "waiting" || this.captureTimer) return;
    this.captureTimer = setTimeout(() => { this.captureTimer = undefined; void this.capture(generation); }, 1500);
  }

  private async capture(generation: number): Promise<void> {
    const view = this.view, isolated = this.browserSession;
    if (generation !== this.generation || this.status.state !== "waiting" || !view || view.webContents.isDestroyed() || !isolated) return;
    const url = view.webContents.getURL();
    if (!isOfficialLoginUrl(url)) return;
    if (isLoginVerificationUrl(url)) {
      this.update({ state: "waiting", phase: "confirm", summary: "官方页面需要安全验证，应用已暂停连接。请在浏览器的官方页面完成验证后继续" });
      return;
    }
    try {
      const values = await isolated.cookies.get({ url });
      if (generation !== this.generation || this.status.state !== "waiting") return;
      if (view.webContents.isDestroyed()) return;
      if (view.webContents.getURL() !== url) { this.scheduleCapture(generation); return; }
      const selection = selectLoginCookies(values);
      if (selection.superseded) {
        // 只记录条数；同名 cookie 的域与路径虽不含凭据，也无需写进日志。
        console.warn("platform login ignored same-name cookies", selection.superseded);
      }
      const cookies = selection.cookies;
      // QR confirmation can set wt2 before navigation and token generation
      // finish. Both job-seeker and recruiter accounts can connect; the page
      // identity is a hint, never proof of access to recruiter tools.
      const readiness = loginCaptureReadiness(view.webContents.getURL(), cookies);
      if (!readiness.ready) {
        if (readiness.summary !== this.status.summary || readiness.identity !== this.status.identity) {
          this.update({ state: "waiting", summary: readiness.summary, phase: readiness.phase, identity: readiness.identity });
        }
        return;
      }
      this.update({ state: "saving", summary: readiness.summary, phase: readiness.phase, identity: readiness.identity });
      const result = await this.request<unknown>(ClientMethods.platformLoginComplete, {
        id: this.attempt, cookies, userAgent: view.webContents.getUserAgent(),
      });
      if (generation !== this.generation) return;
      const attempt = loginAttemptOf(result);
      if (!attempt) {
        // 保存回执无法识别：保存结果未知，不能写入状态机；经 cancel 取消 attempt，
        // 若内核此时已保存，回执里的终态仍能收敛界面。
        this.update({ state: "failed", code: "LOGIN_SAVE_FAILED",
          summary: "登录保存回执无法识别，保存结果未知，请检查本机登录态" });
        this.cancel();
        return;
      }
      this.update(attempt);
      this.poll(generation);
    } catch (error) {
      if (generation === this.generation) {
        this.logFailure("platform login save request failed", error);
        this.update({ state: "failed", code: "LOGIN_SAVE_FAILED",
          summary: `未能完成登录保存：${loginFailureReason(error)}` });
        this.cancel();
      }
    }
  }

  private poll(generation: number): void {
    if (generation !== this.generation) return;
    if (this.status.state !== "saving") {
      if (this.deadlineTimer) clearTimeout(this.deadlineTimer);
      this.closeBrowser();
      return;
    }
    this.pollTimer = setTimeout(() => {
      this.pollTimer = undefined;
      void this.request<unknown>(ClientMethods.platformLoginRead).then(raw => {
        if (generation !== this.generation) return;
        const result = loginAttemptOf(raw);
        if (!result) {
          // 回执无法识别不是连接中断：用独立错误码结束本次登录，避免把未识别说成已断线。
          this.cancel();
          this.update({ state: "failed", code: "LOGIN_READBACK_INVALID",
            summary: "登录状态回执无法识别，保存结果未知，请检查本机登录态" });
          return;
        }
        if (result.id !== this.attempt) throw new Error("login attempt changed");
        this.update(result); this.poll(generation);
      }).catch(() => {
        if (generation === this.generation) {
          this.cancel();
          this.update({ state: "failed", code: "LOGIN_CONNECTION_LOST", summary: "登录连接中断，保存结果未知，请检查本机登录态" });
        }
      });
    }, 500);
  }

  private claimCancel(attempt: string, generation: number): Promise<unknown> | null {
    if (this.attempt === attempt) return null;
    const claimed = this.cancelClaimed.get(attempt);
    if (claimed !== undefined && claimed >= generation) return null;
    this.cancelClaimed.set(attempt, generation);
    return this.request<unknown>(ClientMethods.platformLoginCancel, { id: attempt });
  }

  /** 旧回执只释放自己对应的 attempt；当前 start 尚在途时先暂存，避免打断新代际接管。 */
  private deferOrCancelAttempt(attempt: string, originGeneration: number): void {
    if (this.pendingStart !== 0) {
      this.deferredCancels.set(attempt, Math.max(this.deferredCancels.get(attempt) ?? 0, originGeneration));
      return;
    }
    void this.claimCancel(attempt, Math.max(originGeneration, this.generation))
      ?.catch(error => this.logFailure("platform login cancel request failed", error));
  }

  private flushDeferredCancels(): void {
    if (this.pendingStart !== 0 || this.deferredCancels.size === 0) return;
    const pending = [...this.deferredCancels];
    this.deferredCancels.clear();
    for (const [attempt, originGeneration] of pending) {
      void this.claimCancel(attempt, Math.max(originGeneration, this.generation))
        ?.catch(error => this.logFailure("platform login cancel request failed", error));
    }
  }

  private logFailure(message: string, error: unknown): void {
    const detail = loginFailureDetail(error);
    const reason = [detail.code, detail.message].filter(Boolean).join("：") || "未知错误";
    console.warn(message, reason);
  }

  cancel(): PlatformLoginStatus {
    const previous = this.status.state;
    const wasSaving = previous === "saving";
    const base = wasSaving ? "保存已停止，登录态可能已更新，请手动检查" : "已取消扫码登录";
    const active = ["opening", "waiting", "saving"].includes(previous);
    if (!active && !this.attempt && this.pendingStart === 0 && this.deferredCancels.size === 0
      && !this.parent && !this.view) return this.read();
    const attempt = this.attempt;
    if (previous !== "succeeded") this.attempt = "";
    ++this.generation;
    const generation = this.generation;
    this.pendingStart = 0;
    if (active) this.update({ state: "cancelled", summary: base });
    if (attempt && previous !== "succeeded") void this.claimCancel(attempt, generation)?.then(raw => {
      // 取消到达内核时保存可能已经结束：终态回执优先，不把已保存的登录显示成未知或已取消。
      if (generation !== this.generation) return;
      const settled = this.status.state === "cancelled"
        || (this.status.state === "failed" && TERMINAL_CANCEL_CODES.has(this.status.code ?? ""));
      if (!settled) return;
      const result = loginAttemptOf(raw);
      if (!result || result.id !== attempt) return;
      // 内核也可能把保存判成平台风控（blocked）：同样是终态，界面上必须显示原因，
      // 不能继续停留在「保存结果未知」。
      if (result.state === "succeeded" || result.state === "failed" || result.state === "blocked") this.update(result);
    }, error => {
      // 取消请求没送达时内核可能仍持有这次登录：界面若只说「已取消」，再次打开会莫名撞上「登录已被占用」。
      if (generation === this.generation && this.status.state === "cancelled" && this.status.summary === base) {
        this.logFailure("platform login cancel request failed", error);
        this.update({ state: "cancelled",
          summary: `${base}，但取消请求未能送达本机内核：${loginFailureReason(error)}` });
        return;
      }
      this.logFailure("platform login cancel request failed", error);
    });
    this.closeBrowser();
    this.flushDeferredCancels();
    return this.read();
  }

  private closeBrowser(): void {
    for (const timer of [this.captureTimer, this.pollTimer, this.deadlineTimer]) if (timer) clearTimeout(timer);
    this.captureTimer = this.pollTimer = this.deadlineTimer = undefined;
    const parent = this.parent, view = this.view, isolated = this.browserSession;
    this.detachParent?.(); this.detachParent = undefined;
    this.parent = null; this.view = null; this.browserSession = null;
    if (parent && !parent.isDestroyed() && view) parent.contentView.removeChildView(view);
    if (view && !view.webContents.isDestroyed()) { view.webContents.stop(); view.webContents.close({ waitForBeforeUnload: false }); }
    if (isolated) {
      isolated.cookies.removeAllListeners("changed");
      // 内存分区本不写盘；仍尽力清空存储并关闭连接作为双保险，
      // allSettled 吸收两者失败，收尾不因此抛出或阻塞。
      void Promise.allSettled([isolated.clearStorageData(), isolated.closeAllConnections()]);
    }
    this.publish(this.read());
  }
}
