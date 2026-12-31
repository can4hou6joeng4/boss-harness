#!/usr/bin/env python3
"""运行时核对登录面板状态机：广播、回执、锁与按会话可见性。

`usePlatformLogin.ts` 把主进程广播、初始状态读取、`open` / `cancel` 回执与
界面可见性编排在一起。这里把真实模块复制到临时目录，`react` 替换为可重复
渲染的最小 hook 运行时桩，`./harnessBridge` 替换为桩，`window.boss`、
`requestAnimationFrame` 与 `document` 用可控桩，由 Node 直接加载真实模块，
核对迟到回执丢弃、卸载退订、`open` / `cancel` 的锁与失败回落，以及
`show` / `visibleIn` 的分支。结构侧另核对主进程截止与取消回执的终态优先：
超时、保存失败、连接中断与回执无法识别都允许内核终态收敛界面；
登录入口在归属会话已删除时先取消旧 attempt；内置浏览器面板的错误与遮挡
状态必须绑定到当前会话、浏览器实例、登录状态与可用性，不能跨尝试残留。
主进程行为侧把真实
`platformLogin.ts` 复制到临时目录，替换 Electron、协议、安全与登录依赖为桩，
由 Node 加载真实类，覆盖截止警告、成功 / 失败 / 风控终态、未完成回执不覆盖本地失败与启动失败分界，
以及迟到 `start` 回执与重开竞态、延迟取消、主框架加载失败 / 视图崩溃清理、旧代际取消
成功回执隔离、旧父窗口事件与监听器清理、旧代际取消失败隔离与正常取消去重。文档侧核对技术参考的计数，
以及桌面指南的平台登录入口、安全验证、五分钟等待、保存终态与隔离边界。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
GUIDE = "docs/DESKTOP_GUIDE.md"
SOURCE = "apps/desktop/src/renderer/src/data/usePlatformLogin.ts"
STATE = "apps/desktop/src/renderer/src/data/platformLoginState.ts"
MAIN = "apps/desktop/src/main/platformLogin.ts"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PANEL = "apps/desktop/src/renderer/src/shell/LoginBrowserPanel.tsx"

EXPECTED = 48
MAIN_EXPECTED = 52

#: 桌面指南必须保留的稳定事实：用户入口、安全验证、等待上限、保存终态与隔离边界。
GUIDE_FRAGMENTS = (
    "## 平台登录",
    "passport 安全验证页时，应用暂停连接",
    "等待仍从开始起最多保留五分钟",
    "只有内核回执成功才显示「BOSS 直聘已连接」",
    "只允许 HTTPS 的官方 `zhipin.com` 与子域名",
    "候选人功能需要招聘者身份",
    "登录取消、失败或风控阻断后不再保留此前观察到的页面身份",
    "旧提示与遮挡状态自动清除",
)

#: 主进程截止：保存阶段超时保留警告。
DEADLINE_ORDER = (
    'const saving = this.status.state === "saving";',
    "this.cancel();",
    "summary: saving",
    '"等待已超过五分钟，保存已停止，登录态可能已更新，请手动检查后再重新登录"',
)
#: 主进程取消：取消回执的终态优先，不把已保存的登录显示成未知或已取消；
#: 平台风控（blocked）同样是终态，不能停留在「保存结果未知」。
CANCEL_ORDER = (
    "const generation = this.generation;",
    "if (generation !== this.generation) return;",
    'const settled = this.status.state === "cancelled"',
    "if (!settled) return;",
    'if (result.state === "succeeded" || result.state === "failed" || result.state === "blocked") this.update(result);',
)
#: 主进程尝试归属：在途启动、延迟取消、按代际去重与父窗口回调保护。
MAIN_OWNERSHIP_FRAGMENTS = (
    "private pendingStart = 0;",
    "private deferredCancels = new Map<string, number>();",
    "private cancelClaimed = new Map<string, number>();",
    'const hide = (): void => { if (generation === this.generation && this.view) this.view.setVisible(false); };',
    'const cancel = (): void => { if (generation === this.generation) this.cancel(); };',
    "this.pendingStart = generation;",
    'if (id && (!attempt || ["opening", "waiting", "saving"].includes(attempt.state)))',
    "private claimCancel(attempt: string, generation: number): Promise<unknown> | null {",
    "if (this.attempt === attempt) return null;",
    "if (claimed !== undefined && claimed >= generation) return null;",
    "if (this.pendingStart !== 0) {",
    "private flushDeferredCancels(): void {",
    "private logFailure(message: string, error: unknown): void {",
    'if (generation === this.generation && this.status.state === "cancelled" && this.status.summary === base) {',
    'this.logFailure("platform login cancel request failed", error);',
)
#: 主框架加载失败先写入失败态，再释放内核 attempt 与本地视图。
FAILED_LOAD_ORDER = (
    'this.update({ state: "failed", code: "LOGIN_PAGE_UNAVAILABLE", summary: "官方登录页未能加载，请检查网络后重新打开" });',
    "this.cancel();",
)
#: 取消先清空当前归属，再按 generation 发送，避免重复取消与旧代际覆盖。
CANCEL_ATTEMPT_ORDER = (
    'if (previous !== "succeeded") this.attempt = "";',
    "const generation = this.generation;",
    "this.claimCancel(attempt, generation)",
)
#: 这些保存未知结果的失败码都允许取消回执带回内核终态。
TERMINAL_CODES = (
    "LOGIN_TIMEOUT", "LOGIN_SAVE_FAILED", "LOGIN_CONNECTION_LOST", "LOGIN_READBACK_INVALID",
)
#: 登录入口：归属会话已删除时先取消旧 attempt，再选择目标会话。
SHELL_ORDER = (
    'const activeLogin = ["opening", "waiting", "saving"].includes(login.status.state);',
    "if (activeLogin && !owner && props.sessionsLoaded === true && login.status.threadId) {",
    "await login.cancel(login.status.threadId);",
    "const target = owner ?? (!props.isHomeView ? props.activeSession : null)",
)
#: 内置浏览器面板：错误与遮挡状态只在当前会话、浏览器实例与登录状态内生效。
PANEL_FRAGMENTS = (
    'import { loginPanelScope } from "../data/platformLoginState";',
    "const controlAttempt = useRef(0);",
    "const [controlError, setControlError] = useState<{ scope: string; message: string } | null>(null);",
    "const scope = loginPanelScope(threadId, status);",
    "setCovered(false);",
    'setLayoutError("");',
    "const request = ++controlAttempt.current;",
    "const actionScope = loginPanelScope(threadId, status);",
    "setControlError(null);",
    "if (controlAttempt.current !== request) return;",
    'setControlError({ scope: actionScope, message: `浏览器操作未完成：${harnessErrorText(cause)}。请检查连接后重试。` });',
    'const controlMessage = controlError?.scope === scope ? controlError.message : "";',
    "const coveredNow = covered && available;",
    '{controlMessage && <p className="login-browser-control-error" role="alert">{controlMessage}</p>}',
    '{(!available || failed || coveredNow) && <div className="login-browser-placeholder">',
    '<h3>{coveredNow ? "浏览器已暂时隐藏" : connected ? "账号已连接" : failed ? "登录还未完成" : cancelled ? "本次登录已取消" : "正在打开官方页面"}</h3>',
    '<p>{coveredNow ? "关闭当前菜单或弹窗后，官方页面会在这里恢复。" : connected ? "登录态已保存。返回会话后，可按账号身份继续使用工具。" : failed || cancelled ? status?.summary : "登录页面在隔离的浏览器中打开。"}</p>',
)
PANEL_RESET_ORDER = (
    "useLayoutEffect(() => {",
    "setCovered(false);",
    'setLayoutError("");',
    "if (!window.boss || !browserId || !available) return;",
)
PANEL_CONTROL_ORDER = (
    "const request = ++controlAttempt.current;",
    "const actionScope = loginPanelScope(threadId, status);",
    "window.boss.platformLogin(action, { threadId, browserId })",
    "if (controlAttempt.current !== request) return;",
)

REACT_STUB = """\
export interface Slot {
  value: unknown;
}

export const slots: Slot[] = [];
export let effectCleanup: (() => void) | undefined;
let renderIndex = 0;
let mounted = false;

export function beginRender(): void {
  renderIndex = 0;
}

export function reset(): void {
  slots.length = 0;
  renderIndex = 0;
  mounted = false;
  effectCleanup = undefined;
}

export function useState<T>(init: T | (() => T)): [T, (next: T | ((prev: T) => T)) => void] {
  const index = renderIndex++;
  if (!slots[index]) {
    slots[index] = { value: typeof init === "function" ? (init as () => T)() : init };
  }
  const slot = slots[index];
  const set = (next: T | ((prev: T) => T)) => {
    slot.value = typeof next === "function" ? (next as (prev: T) => T)(slot.value) : next;
  };
  return [slot.value as T, set];
}

export function useRef<T>(initial: T): { current: T } {
  const index = renderIndex++;
  if (!slots[index]) {
    slots[index] = { value: { current: initial } };
  }
  return slots[index].value as { current: T };
}

export function useEffect(run: () => void | (() => void)): void {
  if (mounted) return;
  mounted = true;
  const cleanup = run();
  effectCleanup = typeof cleanup === "function" ? cleanup : undefined;
}
"""

BRIDGE_STUB = """\
export function harnessErrorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
"""

NODE_SCRIPT = """\
import { usePlatformLogin } from "./usePlatformLogin.ts";
import { loginPanelScope } from "./platformLoginState.ts";
import { beginRender, effectCleanup, reset } from "./reactStub.ts";

interface StatusLike {
  state: string;
  summary: string;
  threadId?: string;
  browserId?: string;
}
interface View {
  status: StatusLike;
  panelThreadId: string | null;
  choiceThreadId: string | null;
  busy: boolean;
  error: { threadId: string; message: string } | null;
  expanded: boolean;
  open: (threadId: string) => Promise<void>;
  cancel: (threadId: string) => Promise<void>;
  show: (threadId: string) => void;
  dismiss: (threadId: string) => void;
  toggleExpanded: () => void;
  hideForLater: () => void;
  closePanel: () => void;
  visibleIn: (threadId: string) => boolean;
}
interface Deferred {
  promise: Promise<unknown>;
  resolve: (value: unknown) => void;
  reject: (reason?: unknown) => void;
}
interface BossHandles {
  calls: Array<{ method: string; payload?: unknown }>;
  pending: Deferred[];
  emit: (raw: unknown) => void;
  unsubscribeCount: () => number;
}

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

function deferred(): Deferred {
  let resolve!: (value: unknown) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<unknown>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

let focused = 0;
(globalThis as { requestAnimationFrame?: unknown }).requestAnimationFrame =
  (callback: () => void) => { callback(); };
(globalThis as { document?: unknown }).document = {
  querySelector: () => ({ focus: () => { focused += 1; } }),
};

function installBoss(): BossHandles {
  const calls: Array<{ method: string; payload?: unknown }> = [];
  const pending: Deferred[] = [];
  let handler: ((raw: unknown) => void) | undefined;
  let unsubscribed = 0;
  (globalThis as { window?: unknown }).window = {
    boss: {
      onPlatformLogin(callback: (raw: unknown) => void) {
        handler = callback;
        return () => { unsubscribed += 1; };
      },
      platformLogin(method: string, payload?: unknown) {
        calls.push({ method, payload });
        const next = deferred();
        pending.push(next);
        return next.promise;
      },
    },
  };
  return {
    calls,
    pending,
    emit: (raw: unknown) => { handler?.(raw); },
    unsubscribeCount: () => unsubscribed,
  };
}

const flush = () => new Promise<void>(resolve => setTimeout(resolve, 0));
const render = (): View => { beginRender(); return usePlatformLogin() as unknown as View; };
const unmount = (): void => { effectCleanup?.(); };

async function run(): Promise<void> {
  reset();
  (globalThis as { window?: unknown }).window = {};
  let view = render();
  expect("无 boss 时保持初始空闲", view.status.state === "idle" && view.status.summary === "尚未开始登录");
  expect("无 boss 时面板与选择为空", view.panelThreadId === null && view.choiceThreadId === null);
  expect("无 boss 时默认字段", view.busy === false && view.error === null && view.expanded === false);

  reset();
  let boss = installBoss();
  view = render();
  expect("挂载后订阅并读取一次状态", boss.calls.length === 1 && boss.calls[0].method === "status");
  boss.pending[0].resolve({ state: "idle", summary: "读取成功" });
  await flush();
  view = render();
  expect("初始回执更新状态", view.status.summary === "读取成功");

  reset();
  boss = installBoss();
  view = render();
  boss.pending[0].resolve({ state: "未知状态" });
  await flush();
  view = render();
  view.show("t1");
  view = render();
  expect(
    "非法初始回执经展示提示",
    view.error !== null && view.error.message.includes("无法读取上一次登录状态：回执无法识别") && view.error.message.includes("若此前已发起过登录"),
  );

  reset();
  boss = installBoss();
  view = render();
  boss.pending[0].reject(new Error("boom"));
  await flush();
  view = render();
  view.show("t1");
  view = render();
  expect(
    "初始读取失败经展示提示",
    view.error !== null && view.error.message.includes("无法读取上一次登录状态：boom"),
  );

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  view = render();
  expect("合法广播更新状态", view.status.threadId === "t1" && view.status.summary === "等待扫码");
  boss.emit({ state: "无此状态" });
  view = render();
  expect("非法广播保留上一次状态", view.status.threadId === "t1" && view.status.summary === "等待扫码");
  view.show("t1");
  view = render();
  expect("非法广播经展示提示", view.error !== null && view.error.message.includes("登录状态更新无法识别"));

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1" });
  boss.pending[0].resolve({ state: "idle", summary: "旧回执" });
  await flush();
  view = render();
  expect("迟到的初始回执被丢弃", view.status.summary === "等待扫码");

  reset();
  boss = installBoss();
  view = render();
  unmount();
  expect("卸载时退订", boss.unsubscribeCount() === 1);
  boss.emit({ state: "waiting", summary: "卸载后", threadId: "t1" });
  view = render();
  expect("卸载后广播不再更新状态", view.status.state === "idle");

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1" });
  view = render();
  view.show("t1");
  view = render();
  expect("show 对活跃会话打开面板", view.panelThreadId === "t1" && view.choiceThreadId === null);
  view.show("t2");
  view = render();
  expect("show 对其他会话进入选择", view.choiceThreadId === "t2" && view.panelThreadId === "t1");

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1" });
  view = render();
  view.show("t1");
  view = render();
  view.dismiss("t1");
  view = render();
  expect("dismiss 后不再可见", view.visibleIn("t1") === false && view.panelThreadId === null);
  view.show("t1");
  view = render();
  expect("show 清除该会话的隐藏记录", view.visibleIn("t1") === true);

  reset();
  boss = installBoss();
  view = render();
  const opening = view.open("t1");
  view = render();
  expect("open 立即持锁并打开面板", view.busy === true && view.panelThreadId === "t1" && boss.calls.length === 2);
  const duplicate = view.open("t1");
  expect("open 期间重复调用被忽略", boss.calls.length === 2);
  boss.pending[1].resolve({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  await opening;
  await duplicate;
  view = render();
  expect("open 成功更新状态并解锁", view.status.summary === "等待扫码" && view.busy === false);

  reset();
  boss = installBoss();
  view = render();
  const rejected = view.open("t1");
  boss.pending[1].resolve({ state: "无此状态" });
  await rejected;
  view = render();
  expect(
    "open 非法回执回落失败态",
    view.status.state === "failed" && view.panelThreadId === null && view.error !== null
      && view.error.message.includes("无法启动登录：登录状态回执无法识别"),
  );

  reset();
  boss = installBoss();
  view = render();
  const failing = view.open("t1");
  boss.pending[1].reject(new Error("boom"));
  await failing;
  view = render();
  expect(
    "open 失败保留可读原因",
    view.status.state === "failed" && view.error !== null && view.error.message.includes("无法启动登录：boom"),
  );

  reset();
  boss = installBoss();
  view = render();
  const ownedElsewhere = view.open("t2");
  boss.pending[1].reject(new Error("another thread owns this login"));
  await ownedElsewhere;
  view = render();
  expect(
    "另一会话占用登录时指向该会话",
    view.error !== null && view.error.message.includes("已有另一个会话在等待登录")
      && !view.error.message.includes("请检查本机连接后重试"),
  );

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "t1 等待", threadId: "t1", browserId: "b1" });
  view = render();
  const contended = view.open("t2");
  view = render();
  boss.emit({ state: "waiting", summary: "t1 页面变化", threadId: "t1", browserId: "b1" });
  view = render();
  boss.pending[1].reject(new Error("another thread owns this login"));
  await contended;
  view = render();
  expect(
    "广播竞争后失败仍保留另一会话状态",
    view.status.state === "waiting" && view.status.threadId === "t1"
      && view.status.summary === "t1 页面变化",
  );
  expect(
    "广播竞争后失败收起本次空白分栏并保留错误",
    view.panelThreadId === null && view.error?.threadId === "t2"
      && view.error.message.includes("已有另一个会话在等待登录")
      && view.visibleIn("t2") === true && view.visibleIn("t1") === true,
  );

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  view = render();
  const active = view.open("t1");
  await active;
  view = render();
  expect("已活跃会话不重复发起登录", boss.calls.length === 1 && view.panelThreadId === "t1");

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1" });
  view = render();
  await view.cancel("t1");
  expect("缺少 browserId 时不取消", boss.calls.length === 1);

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  view = render();
  view.show("t1");
  view = render();
  const beforeCancelFocus = focused;
  const cancelling = view.cancel("t1");
  view = render();
  expect("cancel 立即持锁", view.busy === true);
  boss.pending[1].resolve({ state: "cancelled", summary: "已取消" });
  await cancelling;
  view = render();
  expect("cancel 成功更新并清面板", view.status.state === "cancelled" && view.panelThreadId === null && view.busy === false);
  expect("cancel 成功回到输入框", focused === beforeCancelFocus + 1);

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  view = render();
  const badCancel = view.cancel("t1");
  boss.pending[1].resolve({ state: "无此状态" });
  await badCancel;
  view = render();
  expect(
    "cancel 非法回执提示未确认",
    view.error !== null && view.error.message.includes("取消结果未确认：取消回执无法识别"),
  );

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1" });
  view = render();
  const failedCancel = view.cancel("t1");
  boss.pending[1].reject(new Error("boom"));
  await failedCancel;
  view = render();
  expect(
    "cancel 失败保留可读原因",
    view.error !== null && view.error.message.includes("取消结果未确认：boom"),
  );

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "idle", summary: "空闲" });
  view = render();
  expect("空闲状态不可见", view.visibleIn("t1") === false);
  view.show("t1");
  view = render();
  expect("选择中的会话可见", view.visibleIn("t1") === true);

  reset();
  boss = installBoss();
  view = render();
  boss.pending[0].resolve({ state: "无此状态" });
  await flush();
  view = render();
  view.show("t2");
  view = render();
  expect("有错误的会话可见", view.visibleIn("t2") === true && view.visibleIn("t1") === false);

  reset();
  boss = installBoss();
  view = render();
  expect("展开默认关闭", view.expanded === false);
  view.toggleExpanded();
  view = render();
  expect("展开可切换", view.expanded === true);
  view.toggleExpanded();
  view = render();
  expect("展开可关闭", view.expanded === false);

  reset();
  boss = installBoss();
  view = render();
  boss.emit({ state: "waiting", summary: "等待扫码", threadId: "t1" });
  view = render();
  view.show("t1");
  view = render();
  view.hideForLater();
  view = render();
  expect("稍后处理关闭面板", view.panelThreadId === null);
  view.show("t1");
  view = render();
  const beforeClose = focused;
  view.closePanel();
  view = render();
  expect("关闭面板并聚焦", view.panelThreadId === null && focused === beforeClose + 1);

  const scopeStatus = {
    state: "waiting", summary: "等待扫码", threadId: "t1", browserId: "b1",
    browser: { available: true, loading: false, canGoBack: false, canGoForward: false },
  };
  const scope = loginPanelScope("t1", scopeStatus);
  expect("面板作用域对同一尝试保持稳定", loginPanelScope("t1", { ...scopeStatus, summary: "页面加载中" }) === scope);
  expect("面板作用域随登录状态变化", loginPanelScope("t1", { ...scopeStatus, state: "succeeded" }) !== scope);
  expect("面板作用域随浏览器实例变化", loginPanelScope("t1", { ...scopeStatus, browserId: "b2" }) !== scope);
  expect("面板作用域随浏览器可用性变化", loginPanelScope("t1", {
    ...scopeStatus, browser: { ...scopeStatus.browser, available: false },
  }) !== scope);
  expect("面板作用域随会话参数变化", loginPanelScope("t2", scopeStatus) !== scope);
  expect("面板作用域随状态归属会话变化", loginPanelScope("t1", { ...scopeStatus, threadId: "t2" }) !== scope);
  expect("空闲与缺少状态共享稳定作用域", loginPanelScope("t1") !== scope
    && loginPanelScope("t1") === loginPanelScope("t1", { state: "idle", summary: "" }));
  expect("面板作用域不随页面阶段字段漂移", loginPanelScope("t1", {
    ...scopeStatus, phase: "confirm", identity: "jobSeeker",
  }) === scope);

  console.log(`PASS ${passed}`);
}

await run();
"""

ELECTRON_STUB = """\
type Handler = (...args: any[]) => void;

class Emitter {
  private listeners = new Map<string, Handler[]>();

  on(event: string, handler: Handler) {
    const items = this.listeners.get(event) ?? [];
    items.push(handler);
    this.listeners.set(event, items);
    return this;
  }

  once(event: string, handler: Handler) {
    const wrapped = Object.assign((...args: any[]) => {
      this.removeListener(event, wrapped);
      handler(...args);
    }, { listener: handler });
    return this.on(event, wrapped);
  }

  removeListener(event: string, handler: Handler) {
    const items = this.listeners.get(event);
    if (!items) return this;
    const index = items.findIndex(item => item === handler
      || (item as Handler & { listener?: Handler }).listener === handler);
    if (index >= 0) items.splice(index, 1);
    return this;
  }

  removeAllListeners(event?: string) {
    if (event === undefined) this.listeners.clear();
    else this.listeners.delete(event);
    return this;
  }

  emit(event: string, ...args: any[]) {
    for (const handler of [...(this.listeners.get(event) ?? [])]) handler(...args);
  }

  listenersFor(event: string) {
    return [...(this.listeners.get(event) ?? [])];
  }
}

export class FakeWebContents extends Emitter {
  destroyed = false;
  isDestroyed() { return this.destroyed; }
  isLoading() { return false; }
  canGoBack() { return false; }
  canGoForward() { return false; }
  setWindowOpenHandler(_handler: unknown) {}
  getURL() { return "https://www.zhipin.com/web/user/"; }
  loadURL(_url: string) { return Promise.resolve(); }
  stop() {}
  close(_options?: unknown) { this.destroyed = true; }
  getUserAgent() { return "check-ua"; }
  enableDeviceEmulation(_options: unknown) {}
  goBack() {}
  goForward() {}
  reload() {}
}

export class BrowserWindow extends Emitter {
  destroyed = false;
  webContents = new FakeWebContents();
  contentView = {
    addChildView: (_view: unknown) => {},
    removeChildView: (_view: unknown) => {},
  };
  isDestroyed() { return this.destroyed; }
  isVisible() { return true; }
  getContentBounds() { return { x: 0, y: 0, width: 1200, height: 800 }; }
  close() {
    if (this.destroyed) return;
    this.destroyed = true;
    this.emit("closed");
  }
}

export const createdViews: WebContentsView[] = [];
export class WebContentsView {
  webContents = new FakeWebContents();
  visible = false;
  constructor(_options: unknown) { createdViews.push(this); }
  setVisible(value: boolean) { this.visible = value; }
  setBounds(_bounds: unknown) {}
}

class FakeSession extends Emitter {
  cookies = Object.assign(new Emitter(), { get: async () => [] as unknown[] });
  setPermissionRequestHandler(_handler: unknown) {}
  setPermissionCheckHandler(_handler: unknown) {}
  async clearStorageData() {}
  async closeAllConnections() {}
}

export const session = {
  fromPartition: (_partition: string) => new FakeSession(),
};
export type Session = FakeSession;
"""

PROTOCOL_STUB = """\
export type PlatformLoginStatus = any;
export type PlatformLoginContext = any;
export const ClientMethods = {
  platformLoginStart: "platform/login/start",
  platformLoginCancel: "platform/login/cancel",
  platformLoginComplete: "platform/login/complete",
  platformLoginRead: "platform/login/read",
};
"""

SECURITY_STUB = """\
export const isLoginVerificationUrl = () => false;
export const isOfficialLoginUrl = () => true;
export const loginCaptureReadiness = () => ({ ready: false, phase: "scan", summary: "", identity: "unknown" });
export const loginViewBounds = () => null;
"""

LOGIN_FAILURE_STUB = """\
function stripWrapper(text: string) {
  return text.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, "");
}
export const loginFailureDetail = (error: any) => {
  const code = error?.data?.code;
  const raw = typeof error?.message === "string" ? stripWrapper(error.message).trim() : "";
  const message = raw ? Array.from(raw).slice(0, 200).join("") : "";
  return { ...(code ? { code } : {}), ...(message ? { message } : {}) };
};
export const loginFailureReason = (error: any) => {
  const code = error?.data?.code;
  if (!code) return "未能连接本机内核或请求超时，请确认本机连接后重试";
  if (code === "CHECK_BUSY") return "内核正在执行平台检查，请稍后重试";
  return "登录失败，请检查本机连接与内核状态后重试";
};
export const loginViewGoneSummary = () => "官方登录页已退出";
"""

LOGIN_COOKIES_STUB = """\
export const selectLoginCookies = () => ({ cookies: {}, superseded: 0 });
"""

LOGIN_ATTEMPT_STUB = """\
const STATES = new Set(["idle", "opening", "waiting", "saving", "succeeded", "failed", "blocked", "cancelled", "disabled"]);
export function attemptIdOf(value: any) {
  const id = value && typeof value === "object" && !Array.isArray(value) ? value.id : undefined;
  return typeof id === "string" && id.length > 0 && id.length <= 200 ? id : undefined;
}
export function loginAttemptOf(value: any) {
  if (!value || typeof value !== "object" || Array.isArray(value)
    || !STATES.has(value.state) || typeof value.summary !== "string") return null;
  if (value.id !== undefined && (typeof value.id !== "string" || !value.id || value.id.length > 200)) return null;
  return { id: value.id, state: value.state, summary: value.summary, code: value.code, phase: value.phase, identity: value.identity };
}
"""

MAIN_NODE_SCRIPT = """\
import { BrowserWindow, WebContentsView, createdViews } from "./electronStub.ts";
import { PlatformLogin } from "./platformLogin.ts";

const timers: Array<() => void> = [];
(globalThis as { setTimeout?: unknown }).setTimeout = (callback: () => void) => { timers.push(callback); return timers.length; };
(globalThis as { clearTimeout?: unknown }).clearTimeout = () => {};
const warnings: string[] = [];
console.warn = (...args: unknown[]) => { warnings.push(args.map(String).join(" ")); };

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

function instance(state: string, code: string | undefined, extra: Record<string, unknown> = {}) {
  const pending: Array<{ resolve: (value: unknown) => void; reject: (error: unknown) => void }> = [];
  const request = () => new Promise((resolve, reject) => { pending.push({ resolve, reject }); });
  const login: any = new PlatformLogin(request, () => {});
  login.status = { state, code, summary: "保存结果未知，请检查本机登录态", threadId: "t1", browserId: "b1", ...extra };
  login.attempt = "attempt-1";
  login.generation = 10;
  return { login, pending };
}

async function cancelWith(state: string, code: string | undefined, reply: unknown) {
  const { login, pending } = instance(state, code);
  login.cancel();
  const sent = pending.length;
  if (sent > 0) pending[0]!.resolve(reply);
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
  return { login, sent };
}

const flush = async (): Promise<void> => {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
};

type KernelAttempt = { id?: string; state: string; summary: string; code?: string };
type LoginCall = { method: string; params?: any };
type PendingRequest = {
  method: string;
  params?: any;
  reply: KernelAttempt;
  resolve: (value: unknown) => void;
  reject: (error: unknown) => void;
};

function createKernel() {
  let current: KernelAttempt = { state: "idle", summary: "尚未开始扫码登录" };
  let sequence = 0;
  return {
    get state() { return { ...current }; },
    begin() {
      if (current.state === "waiting" || current.state === "saving") return { ...current };
      sequence += 1;
      current = { id: `attempt-${sequence}`, state: "waiting", summary: "等待扫码" };
      return { ...current };
    },
    cancel(id: string) {
      if (current.id === id && (current.state === "waiting" || current.state === "saving")) {
        current = { ...current, state: "cancelled", summary: "已取消扫码登录" };
      }
      return { ...current };
    },
    complete(id: string) {
      if (current.id !== id || current.state !== "waiting") throw new Error("扫码登录已结束，请重新打开官方登录窗口");
      current = { ...current, state: "saving", summary: "保存中" };
      return { ...current };
    },
  };
}

function createHarness(manualCancel = false) {
  const kernel = createKernel();
  const calls: LoginCall[] = [];
  const pending: PendingRequest[] = [];
  const request = (method: string, params?: any): Promise<unknown> => {
    calls.push({ method, params });
    if (method === "platform/login/start") {
      const reply = kernel.begin();
      return new Promise((resolve, reject) => { pending.push({ method, params, reply, resolve, reject }); });
    }
    if (method === "platform/login/cancel") {
      const reply = kernel.cancel(String(params?.id ?? ""));
      if (manualCancel) {
        return new Promise((resolve, reject) => { pending.push({ method, params, reply, resolve, reject }); });
      }
      return Promise.resolve(reply);
    }
    if (method === "platform/login/complete") {
      try { return Promise.resolve(kernel.complete(String(params?.id ?? ""))); }
      catch (error) { return Promise.reject(error); }
    }
    if (method === "platform/login/read") return Promise.resolve(kernel.state);
    return Promise.reject(new Error(`unexpected method: ${method}`));
  };
  const login: any = new PlatformLogin(request, () => {});
  return { login, kernel, calls, pending };
}

type Harness = ReturnType<typeof createHarness>;

function requestCalls(harness: Harness, method: string): LoginCall[] {
  return harness.calls.filter(call => call.method === method);
}

function pendingRequest(harness: Harness, method: string, index = 0): PendingRequest {
  const item = harness.pending.filter(entry => entry.method === method)[index];
  if (!item) throw new Error(`missing ${method} request ${index}`);
  return item;
}

const cancelCalls = (harness: Harness): LoginCall[] => requestCalls(harness, "platform/login/cancel");

const deadlineCase = instance("saving", undefined);
deadlineCase.login.generation = 1;
deadlineCase.login.startDeadline(1);
const deadline = timers.pop();
if (!deadline) throw new Error("deadline timer missing");
deadline();
expect("保存阶段截止保留失败态", deadlineCase.login.status.state === "failed" && deadlineCase.login.status.code === "LOGIN_TIMEOUT");
expect("保存阶段截止保留保存警告", String(deadlineCase.login.status.summary).includes("保存已停止")
  && String(deadlineCase.login.status.summary).includes("等待已超过五分钟"));

const waitingObserved = instance("waiting", undefined, { phase: "credentials", identity: "jobSeeker" });
waitingObserved.login.cancel();
expect("取消等待清空页面阶段与身份", waitingObserved.login.status.state === "cancelled"
  && waitingObserved.login.status.phase === undefined && waitingObserved.login.status.identity === undefined);

const waitingDeadline = instance("waiting", undefined, { phase: "credentials", identity: "recruiter" });
waitingDeadline.login.generation = 1;
waitingDeadline.login.startDeadline(1);
const waitingTimer = timers.pop();
if (!waitingTimer) throw new Error("deadline timer missing");
waitingTimer();
expect("等待阶段截止清空页面阶段与身份", waitingDeadline.login.status.state === "failed"
  && waitingDeadline.login.status.code === "LOGIN_TIMEOUT"
  && waitingDeadline.login.status.phase === undefined && waitingDeadline.login.status.identity === undefined);

const savingObserved = instance("saving", undefined, { phase: "verify", identity: "jobSeeker" });
savingObserved.login.cancel();
expect("保存阶段取消清空页面阶段与身份", savingObserved.login.status.state === "cancelled"
  && savingObserved.login.status.phase === undefined && savingObserved.login.status.identity === undefined);
savingObserved.pending[0]!.resolve({ id: "attempt-1", state: "succeeded", summary: "官方账号验证通过，登录态已保存" });
await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
expect("取消后迟到的成功回执不恢复旧身份", savingObserved.login.status.state === "succeeded"
  && savingObserved.login.status.phase === undefined && savingObserved.login.status.identity === undefined);

const succeeded = instance("saving", undefined, { phase: "verify", identity: "jobSeeker" });
succeeded.login.update({ id: "attempt-1", state: "succeeded", summary: "官方账号验证通过，登录态已保存" });
expect("确认成功保留已观察的页面身份", succeeded.login.status.state === "succeeded"
  && succeeded.login.status.identity === "jobSeeker");

const blockedObserved = instance("waiting", undefined, { phase: "verify", identity: "jobSeeker" });
blockedObserved.login.cancel();
blockedObserved.pending[0]!.resolve({ id: "attempt-1", state: "blocked", code: "ENVIRONMENT_RISK_LOCKED", summary: "平台要求恢复登录或处理验证" });
await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
expect("取消后风控回执不保留旧身份", blockedObserved.login.status.state === "blocked"
  && blockedObserved.login.status.code === "ENVIRONMENT_RISK_LOCKED"
  && blockedObserved.login.status.phase === undefined && blockedObserved.login.status.identity === undefined);

for (const code of ["LOGIN_CONNECTION_LOST", "LOGIN_SAVE_FAILED", "LOGIN_READBACK_INVALID", "LOGIN_TIMEOUT"]) {
  const result = await cancelWith("failed", code, { id: "attempt-1", state: "succeeded", summary: "官方账号验证通过，登录态已保存" });
  expect(`${code} 收到成功回执后转为成功`, result.sent === 1 && result.login.status.state === "succeeded");
}

for (const code of ["LOGIN_CONNECTION_LOST", "LOGIN_SAVE_FAILED", "LOGIN_READBACK_INVALID", "LOGIN_TIMEOUT"]) {
  const result = await cancelWith("failed", code, { id: "attempt-1", state: "blocked", code: "ENVIRONMENT_RISK_LOCKED", summary: "平台要求恢复登录或处理验证" });
  expect(`${code} 收到风控回执后转为风控终态`, result.sent === 1 && result.login.status.state === "blocked"
    && result.login.status.code === "ENVIRONMENT_RISK_LOCKED" && result.login.status.summary === "平台要求恢复登录或处理验证");
}

const cancelledReply = await cancelWith("failed", "LOGIN_CONNECTION_LOST", { id: "attempt-1", state: "cancelled", summary: "已取消扫码登录" });
expect("取消回执不覆盖本地失败", cancelledReply.login.status.state === "failed"
  && cancelledReply.login.status.code === "LOGIN_CONNECTION_LOST");

const pendingReply = await cancelWith("failed", "LOGIN_TIMEOUT", { id: "attempt-1", state: "waiting", summary: "请在官方页面选择已有账号身份" });
expect("未完成回执不覆盖本地失败", pendingReply.login.status.state === "failed"
  && pendingReply.login.status.code === "LOGIN_TIMEOUT");

const openFailed = await cancelWith("failed", "LOGIN_OPEN_FAILED", { id: "attempt-1", state: "succeeded", summary: "不应采用" });
expect("启动失败不因取消回执改变", openFailed.sent === 1 && openFailed.login.status.state === "failed"
  && openFailed.login.status.code === "LOGIN_OPEN_FAILED");

const cancelled = await cancelWith("cancelled", undefined, { id: "attempt-1", state: "failed", code: "LOGIN_SAVE_FAILED", summary: "保存失败" });
expect("已取消收到失败回执后转为失败", cancelled.login.status.state === "failed" && cancelled.login.status.code === "LOGIN_SAVE_FAILED");

const mismatch = await cancelWith("failed", "LOGIN_CONNECTION_LOST", { id: "other", state: "succeeded", summary: "不应采用" });
expect("请求编号不匹配时保持原状态", mismatch.login.status.state === "failed" && mismatch.login.status.code === "LOGIN_CONNECTION_LOST");

async function scenarioLateStartWhileReopenPending() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  firstStart.resolve(firstStart.reply);
  await flush();
  expect("旧 start 迟到且新打开在途时不取消新 attempt", cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting" && harness.kernel.state.id === "attempt-1");
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  expect("重开后可安全接管同一 waiting attempt", harness.login.status.state === "waiting"
    && harness.login.attempt === "attempt-1" && cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting");
  await firstOpen;
}

async function scenarioLateStartAfterAdopted() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  firstStart.resolve(firstStart.reply);
  await flush();
  await firstOpen;
  expect("新代际接管后迟到旧 start 不取消它", cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting" && harness.login.status.state === "waiting");
}

async function scenarioOrphanWhenReopenFails() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  firstStart.resolve(firstStart.reply);
  await flush();
  expect("重开失败前暂存旧 waiting attempt 的取消", cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting");
  secondStart.reject(new Error("host disconnected"));
  await secondOpen;
  await flush();
  await firstOpen;
  expect("重开失败后补取消旧 waiting attempt", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1"
    && harness.kernel.state.state === "cancelled"
    && harness.login.status.state === "failed" && harness.login.status.code === "LOGIN_OPEN_FAILED"
    && harness.login.status.summary === "无法打开官方页面：未能连接本机内核或请求超时，请确认本机连接后重试");
}

async function scenarioLateStartAfterReopenFailed() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.reject(new Error("host disconnected"));
  await secondOpen;
  await flush();
  firstStart.resolve(firstStart.reply);
  await flush();
  await firstOpen;
  expect("重开先失败后迟到旧 start 仍取消其 attempt", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1"
    && harness.kernel.state.state === "cancelled");
}

async function scenarioDistinctAttempts() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  first.close();
  harness.kernel.cancel("attempt-1");
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  firstStart.resolve(firstStart.reply);
  await flush();
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  await firstOpen;
  const cancels = cancelCalls(harness);
  expect("新代际接管不同 attempt 时只取消旧 attempt", cancels.length === 1
    && cancels[0]?.params?.id === "attempt-1");
  expect("旧 attempt 的取消不影响新 attempt 等待态", harness.kernel.state.state === "waiting"
    && harness.kernel.state.id === "attempt-2" && harness.login.status.state === "waiting"
    && harness.login.attempt === "attempt-2");
}

async function scenarioClosedWithoutReopen() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  first.close();
  firstStart.resolve(firstStart.reply);
  await firstOpen;
  await flush();
  expect("父窗口关闭且无重开时迟到 start 取消自己的 attempt", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1"
    && harness.kernel.state.state === "cancelled" && harness.login.status.state === "cancelled");
}

async function scenarioMainFrameFailure() {
  createdViews.length = 0;
  warnings.length = 0;
  const harness = createHarness();
  const parent = new BrowserWindow();
  const opening = harness.login.open(parent, "t1");
  const start = pendingRequest(harness, "platform/login/start", 0);
  start.resolve(start.reply);
  await opening;
  const view = createdViews.at(-1) as WebContentsView | undefined;
  if (!view) throw new Error("login view missing");
  const browserId = harness.login.status.browserId;
  view.webContents.emit("did-fail-load", {}, -6, "ERR", "https://www.zhipin.com/", true);
  await flush();
  expect("主框架加载失败会取消内核 waiting attempt", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1"
    && harness.kernel.state.state === "cancelled");
  expect("主框架加载失败保留固定失败态", harness.login.status.state === "failed"
    && harness.login.status.code === "LOGIN_PAGE_UNAVAILABLE");
  harness.login.control(parent, "cancel", { threadId: "t1", browserId });
  harness.login.cancel();
  await flush();
  expect("主框架失败后的父窗口取消不重发", cancelCalls(harness).length === 1);
}

async function scenarioMainFrameCancelFailure() {
  createdViews.length = 0;
  warnings.length = 0;
  const harness = createHarness(true);
  const parent = new BrowserWindow();
  const opening = harness.login.open(parent, "t1");
  const start = pendingRequest(harness, "platform/login/start", 0);
  start.resolve(start.reply);
  await opening;
  const view = createdViews.at(-1) as WebContentsView | undefined;
  if (!view) throw new Error("login view missing");
  view.webContents.emit("did-fail-load", {}, -6, "ERR", "https://www.zhipin.com/", true);
  await flush();
  const cancelling = pendingRequest(harness, "platform/login/cancel", 0);
  cancelling.reject(new Error("Error invoking remote method 'harness:request': Error: page cancel failed"));
  await flush();
  expect("主框架失败时取消失败保留失败态", harness.login.status.state === "failed"
    && harness.login.status.code === "LOGIN_PAGE_UNAVAILABLE");
  expect("主框架失败时取消失败输出脱敏诊断", warnings.length === 1
    && warnings[0]!.includes("page cancel failed")
    && !warnings[0]!.includes("Error invoking remote method"));
}

async function scenarioViewCrash() {
  createdViews.length = 0;
  warnings.length = 0;
  const harness = createHarness();
  const parent = new BrowserWindow();
  const opening = harness.login.open(parent, "t1");
  const start = pendingRequest(harness, "platform/login/start", 0);
  start.resolve(start.reply);
  await opening;
  const view = createdViews.at(-1) as WebContentsView | undefined;
  if (!view) throw new Error("login view missing");
  view.webContents.emit("render-process-gone", {}, { reason: "crashed", exitCode: 1 });
  await flush();
  expect("视图崩溃仍会取消内核 waiting attempt", cancelCalls(harness).length === 1
    && harness.kernel.state.state === "cancelled");
  expect("视图崩溃保留崩溃失败态", harness.login.status.state === "failed"
    && harness.login.status.code === "LOGIN_VIEW_CRASHED");
}

async function scenarioOldCancelFailure() {
  warnings.length = 0;
  const harness = createHarness(true);
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  firstStart.resolve(firstStart.reply);
  await firstOpen;
  harness.login.cancel();
  const oldCancel = pendingRequest(harness, "platform/login/cancel", 0);
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  harness.login.cancel();
  const newCancel = pendingRequest(harness, "platform/login/cancel", 1);
  const beforeOldFailure = harness.login.status.summary;
  oldCancel.reject(new Error("Error invoking remote method 'harness:request': Error: old cancel failed"));
  await flush();
  expect("旧代际 cancel 失败不覆盖新代际同文案状态", harness.login.status.state === "cancelled"
    && harness.login.status.summary === beforeOldFailure);
  expect("旧代际 cancel 失败保留脱敏诊断", warnings.length === 1
    && warnings[0]!.includes("old cancel failed")
    && !warnings[0]!.includes("Error invoking remote method"));
  newCancel.reject(new Error("Error invoking remote method 'harness:request': Error: new cancel failed"));
  await flush();
  expect("当前代际 cancel 失败只显示固定原因，原文仅进日志",
    harness.login.status.summary === "已取消扫码登录，但取消请求未能送达本机内核：未能连接本机内核或请求超时，请确认本机连接后重试"
    && !harness.login.status.summary.includes("new cancel failed")
    && warnings.length === 2 && warnings[1]!.includes("new cancel failed")
    && !warnings[1]!.includes("Error invoking remote method"));
  harness.login.cancel();
  await flush();
  expect("cancel 失败后不自动重发", cancelCalls(harness).length === 2);
}

async function scenarioStaleCancelSuccess() {
  const harness = createHarness(true);
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  firstStart.resolve(firstStart.reply);
  await firstOpen;
  await flush();
  harness.login.cancel();
  const oldCancel = pendingRequest(harness, "platform/login/cancel", 0);
  await flush();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  harness.login.cancel();
  const newCancel = pendingRequest(harness, "platform/login/cancel", 1);
  oldCancel.resolve({ id: "attempt-1", state: "succeeded", summary: "官方账号验证通过，登录态已保存" });
  await flush();
  expect("旧代际取消成功回执不覆盖新代际取消状态",
    harness.login.status.state === "cancelled"
    && harness.login.status.summary === "已取消扫码登录"
    && harness.kernel.state.state === "cancelled");
  newCancel.resolve({ id: "attempt-2", state: "cancelled", summary: "已取消扫码登录" });
  await flush();
}

async function scenarioNormalCancel() {
  warnings.length = 0;
  const harness = createHarness();
  const parent = new BrowserWindow();
  const opening = harness.login.open(parent, "t1");
  const start = pendingRequest(harness, "platform/login/start", 0);
  start.resolve(start.reply);
  await opening;
  const browserId = harness.login.status.browserId;
  harness.login.control(parent, "cancel", { threadId: "t1", browserId });
  harness.login.cancel();
  harness.login.cancel();
  parent.close();
  await flush();
  expect("正常取消只向内核发送一次", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1");
  expect("正常取消内核与界面落定且无错误诊断", harness.kernel.state.state === "cancelled"
    && harness.login.status.state === "cancelled" && warnings.length === 0);
}

async function scenarioLateReplyAfterCancel() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  firstStart.resolve(firstStart.reply);
  await flush();
  second.close();
  await flush();
  secondStart.resolve(secondStart.reply);
  await flush();
  await secondOpen;
  await firstOpen;
  expect("迟到的旧 start 不重复取消已发出的同一 attempt", cancelCalls(harness).length === 1
    && cancelCalls(harness)[0]?.params?.id === "attempt-1"
    && harness.kernel.state.state === "cancelled");
  expect("重复取消后界面保持已取消", harness.login.status.state === "cancelled");
}

async function scenarioStaleParentCallback() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  first.close();
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  first.webContents.emit("render-process-gone", {}, { reason: "crashed", exitCode: 1 });
  await flush();
  expect("旧父窗口迟到事件不取消新父窗口登录", cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting" && harness.login.status.state === "waiting");
  firstStart.resolve(firstStart.reply);
  await flush();
  await firstOpen;
  expect("旧父窗口迟到事件后旧 start 也不取消已接管 attempt", cancelCalls(harness).length === 0
    && harness.kernel.state.state === "waiting" && harness.login.status.state === "waiting");
}

async function scenarioOldParentListeners() {
  const harness = createHarness();
  const first = new BrowserWindow();
  const firstOpen = harness.login.open(first, "t1");
  const firstStart = pendingRequest(harness, "platform/login/start", 0);
  firstStart.resolve(firstStart.reply);
  await firstOpen;
  await flush();
  expect("创建登录视图时注册父窗口事件",
    first.listenersFor("resize").length === 1
    && first.listenersFor("hide").length === 1
    && first.webContents.listenersFor("did-start-loading").length === 1
    && first.webContents.listenersFor("render-process-gone").length === 1);
  const oldResize = first.listenersFor("resize")[0];
  const oldHide = first.listenersFor("hide")[0];
  const oldLoading = first.webContents.listenersFor("did-start-loading")[0];
  const oldGone = first.webContents.listenersFor("render-process-gone")[0];
  if (!oldResize || !oldHide || !oldLoading || !oldGone) throw new Error("parent listeners missing");
  harness.login.cancel();
  await flush();
  expect("取消清理父窗口与页面事件监听器",
    first.listenersFor("resize").length === 0
    && first.listenersFor("hide").length === 0
    && first.listenersFor("closed").length === 0
    && first.webContents.listenersFor("did-start-loading").length === 0
    && first.webContents.listenersFor("render-process-gone").length === 0);
  const second = new BrowserWindow();
  const secondOpen = harness.login.open(second, "t1");
  const secondStart = pendingRequest(harness, "platform/login/start", 1);
  secondStart.resolve(secondStart.reply);
  await secondOpen;
  await flush();
  const secondView = createdViews.at(-1) as WebContentsView | undefined;
  if (!secondView) throw new Error("second login view missing");
  secondView.visible = true;
  first.emit("resize");
  first.emit("hide");
  first.webContents.emit("did-start-loading");
  first.webContents.emit("render-process-gone", {}, { reason: "crashed", exitCode: 1 });
  expect("旧父窗口事件不会影响新代际视图",
    harness.login.status.state === "waiting" && secondView.visible === true
    && cancelCalls(harness).length === 1);
  oldResize();
  oldHide();
  oldLoading();
  oldGone();
  expect("已摘除的旧父窗口回调受代际保护",
    harness.login.status.state === "waiting" && secondView.visible === true
    && cancelCalls(harness).length === 1);
}

await scenarioLateStartWhileReopenPending();
await scenarioLateStartAfterAdopted();
await scenarioOrphanWhenReopenFails();
await scenarioLateStartAfterReopenFailed();
await scenarioDistinctAttempts();
await scenarioClosedWithoutReopen();
await scenarioMainFrameFailure();
await scenarioMainFrameCancelFailure();
await scenarioViewCrash();
await scenarioOldCancelFailure();
await scenarioNormalCancel();
await scenarioLateReplyAfterCancel();
await scenarioStaleParentCallback();
await scenarioStaleCancelSuccess();
await scenarioOldParentListeners();

console.log(`PASS ${passed}`);
"""

MAIN_IMPORT_REWRITES = (
    ('from "electron"', 'from "./electronStub.ts"'),
    ('from "@boss-harness/protocol"', 'from "./protocolStub.ts"'),
    ('from "./security"', 'from "./securityStub.ts"'),
    ('from "./loginFailure"', 'from "./loginFailureStub.ts"'),
    ('from "./loginCookies"', 'from "./loginCookiesStub.ts"'),
    ('from "./loginAttempt"', 'from "./loginAttemptStub.ts"'),
)
MAIN_CONSTRUCTOR = "  constructor(private request: Request, private publish: (status: PlatformLoginStatus) => void) {}"
MAIN_CONSTRUCTOR_REWRITE = """\
  private request: Request;
  private publish: (status: PlatformLoginStatus) => void;

  constructor(request: Request, publish: (status: PlatformLoginStatus) => void) {
    this.request = request;
    this.publish = publish;
  }"""

MAIN_STUBS = (
    ("electronStub.ts", ELECTRON_STUB),
    ("protocolStub.ts", PROTOCOL_STUB),
    ("securityStub.ts", SECURITY_STUB),
    ("loginFailureStub.ts", LOGIN_FAILURE_STUB),
    ("loginCookiesStub.ts", LOGIN_COOKIES_STUB),
    ("loginAttemptStub.ts", LOGIN_ATTEMPT_STUB),
)

FRAGMENTS = (
    'const [status, setStatus] = useState<PlatformLoginStatus>({ state: "idle", summary: "尚未开始登录" });',
    "const flight = useRef(false), revision = useRef(0);",
    "if (!window.boss) return;",
    "const initial = revision.current;",
    "const unsubscribe = window.boss.onPlatformLogin(raw => {",
    "revision.current += 1;",
    "if (!alive) return;",
    "setStatusError(\"登录状态更新无法识别，已保留上一次有效状态；请重新打开官方页面，或重新连接后再试。\");",
    "if (!alive || initial !== revision.current) return;",
    "return () => { alive = false; unsubscribe(); };",
    "const show = (threadId: string) => {",
    "const open = async (threadId: string) => {",
    "if (!window.boss || flight.current) return;",
    "if (status.threadId === threadId && loginActive(status)) return;",
    "setStatus(previous => fallbackLoginStatus(previous, threadId));",
    "setPanelThreadId(previous => previous === threadId ? null : previous);",
    "const cancel = async (threadId: string) => {",
    "if (!window.boss || !status.browserId || status.threadId !== threadId || flight.current) return;",
    "visibleIn: (threadId: string) => choiceThreadId === threadId || error?.threadId === threadId || (!dismissed.includes(threadId) && status.threadId === threadId && status.state !== \"idle\"),",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _rewrite(source: str) -> str:
    rewritten = source.replace('from "react"', 'from "./reactStub.ts"')
    rewritten = rewritten.replace('from "./harnessBridge"', 'from "./harnessBridge.ts"')
    rewritten = rewritten.replace('from "./platformLoginState"', 'from "./platformLoginState.ts"')
    for expected in ("./reactStub.ts", "./harnessBridge.ts", "./platformLoginState.ts"):
        if f'from "{expected}"' not in rewritten:
            raise ValueError(f"{SOURCE} 的导入结构已变化，需要更新桩")
    return rewritten


def _rewrite_main(source: str) -> str:
    rewritten = source
    for old, new in MAIN_IMPORT_REWRITES:
        if old not in rewritten:
            raise ValueError(f"{MAIN} 的导入结构已变化，需要更新桩：{old}")
        rewritten = rewritten.replace(old, new)
    if MAIN_CONSTRUCTOR not in rewritten:
        raise ValueError(f"{MAIN} 的构造器结构已变化，需要更新桩")
    return rewritten.replace(MAIN_CONSTRUCTOR, MAIN_CONSTRUCTOR_REWRITE)


def _check_source(source: str) -> int:
    checked = _expect(FRAGMENTS, source, SOURCE)
    if source.index("revision.current += 1;") > source.index("if (!alive) return;"):
        raise ValueError(f"{SOURCE} 必须先自增 revision 再判断存活")
    if source.index("flight.current = true; setBusy(true);") > source.index(
        'window.boss.platformLogin("open"'
    ):
        raise ValueError(f"{SOURCE} 必须先持锁再发起登录")
    return checked + 2


def _check_order(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _check_panel(panel: str) -> int:
    checked = _expect(PANEL_FRAGMENTS, panel, PANEL)
    checked += _check_order(PANEL_RESET_ORDER, panel, PANEL)
    checked += _check_order(PANEL_CONTROL_ORDER, panel, PANEL)
    if 'setControlError("")' in panel:
        raise ValueError(f"{PANEL} 不得用无作用域空字符串清空控制错误")
    if "{controlError &&" in panel:
        raise ValueError(f"{PANEL} 必须先按当前作用域筛选控制错误再渲染")
    if "{covered ?" in panel:
        raise ValueError(f"{PANEL} 的遮挡文案必须受浏览器可用性约束")
    if panel.count("controlAttempt.current") != 2:
        raise ValueError(f"{PANEL} 的控制请求序号必须恰有发号与迟到回执校验两处")
    if panel.count("loginPanelScope(") != 2:
        raise ValueError(f"{PANEL} 必须在操作发起与渲染时各核对一次作用域")
    return checked + 5


def _check_behaviors() -> int:
    source = _read(SOURCE)
    state = _read(STATE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "usePlatformLogin.ts").write_text(_rewrite(source), encoding="utf-8")
        (folder / "platformLoginState.ts").write_text(state, encoding="utf-8")
        (folder / "reactStub.ts").write_text(REACT_STUB, encoding="utf-8")
        (folder / "harnessBridge.ts").write_text(BRIDGE_STUB, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("登录面板行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"登录面板行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_main_behaviors() -> int:
    source = _read(MAIN)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "platformLogin.ts").write_text(_rewrite_main(source), encoding="utf-8")
        for name, content in MAIN_STUBS:
            (folder / name).write_text(content, encoding="utf-8")
        harness = folder / "mainHarness.ts"
        harness.write_text(MAIN_NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("主进程登录行为用例失败：" + detail[:400])
    if f"PASS {MAIN_EXPECTED}" not in result.stdout:
        raise ValueError(f"主进程登录行为用例数量不符：{result.stdout.strip()}")
    return MAIN_EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_platform_login.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_platform_login.py")
    if "共 85 项结构、48 项面板行为、52 项主进程行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_platform_login.py 检查 85 项结构、48 项面板行为、52 项主进程行为")
    guide = _read(GUIDE)
    missing = [fragment for fragment in GUIDE_FRAGMENTS if fragment not in guide]
    if missing:
        raise ValueError(f"{GUIDE} 缺少平台登录稳定事实：" + "、".join(missing))
    return 2


def _check_terminal_codes(main: str) -> int:
    start = main.find("const TERMINAL_CANCEL_CODES")
    end = main.find("]);", start)
    if start < 0 or end < 0:
        raise ValueError(f"{MAIN} 缺少取消终态失败码集合")
    block = main[start:end]
    missing = [code for code in TERMINAL_CODES if f'"{code}"' not in block]
    if missing:
        raise ValueError(f"{MAIN} 的取消终态失败码缺少：" + "、".join(missing))
    return 1


def _check_main(main: str) -> int:
    deadline = main.find("private startDeadline")
    cancel = main.find("cancel(): PlatformLoginStatus {")
    end = main.find("private closeBrowser", cancel)
    load = main.find('view.webContents.on("did-fail-load"')
    gone = main.find('view.webContents.on("render-process-gone"', load)
    if deadline < 0 or cancel < 0 or end < 0 or load < 0 or gone < 0:
        raise ValueError(f"{MAIN} 缺少截止、取消或收尾方法")
    checked = _check_order(DEADLINE_ORDER, main[deadline:cancel], MAIN)
    checked += _check_order(CANCEL_ORDER, main[cancel:end], MAIN)
    checked += _check_order(CANCEL_ATTEMPT_ORDER, main[cancel:end], MAIN)
    checked += _check_order(FAILED_LOAD_ORDER, main[load:gone], MAIN)
    checked += _check_terminal_codes(main)
    checked += _expect(MAIN_OWNERSHIP_FRAGMENTS, main, MAIN)
    return checked


def check_platform_login() -> tuple[int, int, int]:
    source = _read(SOURCE)
    panel = _read(PANEL)
    main = _read(MAIN)
    shell = _read(SHELL)
    structure = _check_source(source) + _check_panel(panel) + _check_main(main) + _check_order(SHELL_ORDER, shell, SHELL)
    panel_behavior = _check_behaviors()
    main_behavior = _check_main_behaviors()
    _check_documentation()
    return structure, panel_behavior, main_behavior


def main() -> int:
    try:
        structure, panel_behavior, main_behavior = check_platform_login()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"登录面板状态机核对失败，{error}", file=sys.stderr)
        return 2
    print(f"登录面板状态机一致：{structure} 项结构、{panel_behavior} 项面板行为、{main_behavior} 项主进程行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
