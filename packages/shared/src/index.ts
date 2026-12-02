/**
 * 跨包共享的小工具。对应 Codex 的 shared-node。
 */

const pad2 = (part: number) => String(part).padStart(2, "0");

/**
 * 选择桌面启动内核所用的 Python 解释器。
 *
 * 显式变量去除首尾空白后非空时使用它；空值或只有空白（脚本与 .env 占位行常见）
 * 按未设置处理，回退仓库 `.venv/bin/python`，不可用则回退 PATH 上的 `python3`。
 * 「可用」由调用方按普通文件和执行权限判断。显式选择仍优先，不做自动回退；
 * 内核与自检共用这一个选择。
 */
export function choosePythonInterpreter(
  configured: string | undefined, venvPython: string, venvUsable: boolean,
): string {
  const trimmed = (configured ?? "").trim();
  return trimmed || (venvUsable ? venvPython : "python3");
}

/**
 * 选择桌面传给内核的模型线路。
 *
 * 显式变量去除首尾空白后非空时使用它，空值或只有空白按未设置处理，回退桌面默认
 * `openai`；内核侧对空白取值的规则相同，这里先归一化，避免桌面默认线路被占位行
 * 静默改成自动回退 `none`。
 */
export function chooseProviderOverride(configured: string | undefined): string {
  const trimmed = (configured ?? "").trim();
  return trimmed || "openai";
}

// 内核输出形如 `2026-11-05T08:00:00.123456+00:00`；演示与导出数据也用 `Z`。
const ISO_DATE_TIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|([+-])(\d{2}):(\d{2}))$/;
const MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31] as const;

function isLeapYear(year: number): boolean {
  return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
}

/**
 * ISO 字段的日历校验。
 *
 * `Date` 会把 `2026-02-30`、`2026-04-31` 或 `24:00:00` 静默归一化成另一个日期；
 * 严格解析必须先按年月日、时分秒与偏移范围拒绝，不能只看正则外形。
 */
function validIsoDateTime(parts: RegExpExecArray): boolean {
  const year = Number(parts[1]);
  const month = Number(parts[2]);
  const day = Number(parts[3]);
  const hour = Number(parts[4]);
  const minute = Number(parts[5]);
  const second = Number(parts[6]);
  const offsetHour = parts[8] === undefined ? 0 : Number(parts[8]);
  const offsetMinute = parts[9] === undefined ? 0 : Number(parts[9]);
  if (![year, month, day, hour, minute, second, offsetHour, offsetMinute].every(Number.isInteger)) return false;
  if (month < 1 || month > 12 || day < 1 || hour > 23 || minute > 59 || second > 59) return false;
  if (offsetHour > 23 || offsetMinute > 59) return false;
  const monthDays = month === 2 && isLeapYear(year) ? 29 : MONTH_DAYS[month - 1];
  return monthDays !== undefined && day <= monthDays;
}

/**
 * 严格解析内核与持久记录中的 ISO 日期时间。
 *
 * `Date.parse` 会把 `"1"`、`"2026"`、只有日期的字符串或带空格的本地时间都猜成具体
 * 时刻；这里只接受带秒与时区的完整 ISO 时间，并在交给 `Date` 前校验日历字段，
 * 缺失、空白、无效日期或无法解析时返回 null。桌面时间工具、回合耗时、用量行、
 * 会话排序与相对时间共用这一判定。
 */
export function parseIsoDateTime(value: unknown): Date | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  const parts = ISO_DATE_TIME.exec(trimmed);
  if (!parts || !validIsoDateTime(parts)) return null;
  const at = new Date(trimmed);
  return Number.isNaN(at.getTime()) ? null : at;
}

/**
 * 本机时区的补零日期 `YYYY-MM-DD`。与桌面 `timeFormat` 的日期时间同一约定，
 * 不依赖 ICU 区域数据，避免英文或其他区域给出 `10/9/2026` 一类格式。
 * 非法 Date 返回空字符串，避免界面出现 `NaN-NaN-NaN`。
 */
export function formatLocalDate(at: Date): string {
  if (Number.isNaN(at.getTime())) return "";
  return `${at.getFullYear()}-${pad2(at.getMonth() + 1)}-${pad2(at.getDate())}`;
}

/**
 * 相对时间：不足 1 分钟为「刚刚」，其后按分钟 / 小时 / 天取整；满 30 天回退本机日期
 * `YYYY-MM-DD`。`now` 让调用方与离线验证固定参考时刻，缺省取当前时间。
 * 只接受完整 ISO 时间；坏值返回空字符串，不显示虚构的相对时间。
 */
export function formatRelativeTime(iso: string, now: number = Date.now()): string {
  const at = parseIsoDateTime(iso);
  if (!at) return "";
  const then = at.getTime();
  const reference = Number.isFinite(now) ? now : Date.now();
  const seconds = Math.max(0, Math.floor((reference - then) / 1000));
  if (seconds < 60) return "刚刚";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} 天前`;
  return formatLocalDate(new Date(then));
}

/**
 * 计数与字节数的统一展示：固定 `zh-CN` 千分位，与界面其余中文文案一致，
 * 不跟随系统区域。非有限数（`NaN`、`Infinity`）与非数字返回空串，避免界面出现
 * `NaN` 或 `Infinity`；调用方在需要单位时自行拼接。
 */
export function formatCount(value: number): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return value.toLocaleString("zh-CN");
}

/**
 * 时长的中文文案，渲染层回合 / 工具耗时、桌面结束通知、运行状态与会话导出共用同一口径：
 * 「不足 1 秒」、秒、分（带剩余秒）、小时（带剩余分）。内核 `session_export._duration_text`
 * 按同一规则实现，修改时须同步。非数字、非有限数与负数返回空串：坏字段不能显示成
 * `NaN 小时`，调用方需要「未知」等兜底时自行处理。
 */
export function formatDurationMs(ms: number): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) return "";
  const seconds = Math.round(ms / 1000);
  if (seconds < 1) return "不足 1 秒";
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.floor(seconds / 60), rest = seconds % 60;
  if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  const hours = Math.floor(minutes / 60), tail = minutes % 60;
  return tail ? `${hours} 小时 ${tail} 分` : `${hours} 小时`;
}

/**
 * 按 UTF-16 偏移截断，但不切开代理对：边界落在补充平面字符中间时少取一个码元。
 * 长度预算仍按 `String.length` 计算，调用方无需改用码点计数。
 */
export function safeSlice(text: string, end: number): string {
  const limit = Math.min(Math.floor(end), text.length);
  if (!Number.isFinite(limit) || limit <= 0) return "";
  const last = text.charCodeAt(limit - 1);
  return text.slice(0, last >= 0xd800 && last <= 0xdbff ? limit - 1 : limit);
}

/**
 * 按 Unicode 码点计数，与 Python `str` 的 `len()` 及内核参数上限的口径一致。
 * `String.length` 按 UTF-16 码元计数，emoji 等补充平面字符会被算成 2；
 * 面向用户文本的上下限判断应使用本函数，而不是直接比较 `String.length`。
 */
export function codePointLength(text: string): number {
  let length = 0;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    if (code >= 0xd800 && code <= 0xdbff && index + 1 < text.length) {
      const next = text.charCodeAt(index + 1);
      if (next >= 0xdc00 && next <= 0xdfff) index += 1;
    }
    length += 1;
  }
  return length;
}

export function truncate(text: string, max: number): string {
  if (max <= 0) return "";
  return text.length <= max ? text : `${safeSlice(text, max - 1)}…`;
}

/**
 * 去掉 Electron `ipcRenderer.invoke` 拼接的错误包装，只留下真实原因。
 *
 * 主进程抛出的错误跨 IPC 后只剩 `Error invoking remote method '<channel>': <String(error)>`；
 * `String(error)` 带错误名：普通错误为 `Error: `，本项目的内核 RPC 错误为 `HarnessRpcError: `。
 */
export function stripIpcErrorWrapper(message: string): string {
  return message.replace(/^Error invoking remote method '[^']+': (?:Error|HarnessRpcError): /, "");
}

export interface FocusRelay<T> {
  /** 收到新的定位载荷：有订阅者时立即转发并作废待回放值；没有时留待下一次订阅。 */
  receive(target: T): void;
  /** 注册订阅者；存在待回放载荷时在微任务里交付。返回取消订阅函数。 */
  subscribe(listener: (target: T) => void): () => void;
}

/**
 * 通知定位载荷的单槽缓存 + 转发。
 *
 * 主进程可能在渲染层尚未挂载时发送定位载荷（窗口重建、渲染层重载），渲染层也可能在
 * 同一个 tick 内注册后立即卸载（开发模式下 React StrictMode 会双次调用副作用）。
 * 因此载荷只在**真正交付成功后**清除：订阅者已卸载时不消费，留给后续订阅者；新载荷
 * 到达时取代尚未回放的旧载荷，避免旧定位在新定位之后生效。
 */
export function createFocusRelay<T>(): FocusRelay<T> {
  const listeners = new Set<(target: T) => void>();
  let pending: { target: T } | null = null;
  return {
    receive(target) {
      if (!listeners.size) {
        pending = { target };
        return;
      }
      pending = null;
      for (const listener of listeners) listener(target);
    },
    subscribe(listener) {
      listeners.add(listener);
      const scheduled = pending;
      if (scheduled) {
        queueMicrotask(() => {
          // 已被更新的载荷取代，或所有订阅者又都卸载：保留待回放状态。
          if (pending !== scheduled || !listeners.size) return;
          pending = null;
          for (const current of listeners) current(scheduled.target);
        });
      }
      return () => { listeners.delete(listener); };
    },
  };
}
