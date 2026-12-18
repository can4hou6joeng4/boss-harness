import { parseIsoDateTime } from "@boss-harness/shared";

export const MAX_TIMER_DELAY_MS = 2_147_483_647;

type TimerHandle = ReturnType<typeof setTimeout>;

export interface ApprovalExpiryHandle {
  cancel(): void;
}

export interface ApprovalExpiryDeps {
  now?: () => number;
  setTimer?: (callback: () => void, delayMs: number) => TimerHandle;
  clearTimer?: (handle: TimerHandle) => void;
}

/**
 * 解析审批请求的显式截止时间（毫秒）。
 *
 * 字符串只接受带秒与时区的完整 ISO 时间，避免 `Date.parse` 把仅年份、仅日期或
 * 非法日历日期猜成真实时刻；数值沿用既有口径：大于 1e12 按 Unix 毫秒，否则按
 * Unix 秒。有限数值的换算结果溢出时饱和到有限边界：极大负值仍是已过期候选，
 * 极大正毫秒值保持为有限未来值。无法解析或原本非有限时返回 undefined，由宿主
 * 回退初始化回执的默认期限。
 */
export function parseApprovalDeadline(value: unknown): number | undefined {
  if (typeof value === "string") return parseIsoDateTime(value)?.getTime();
  if (typeof value === "number" && Number.isFinite(value)) {
    const milliseconds = value > 1e12 ? value : value * 1_000;
    return Number.isFinite(milliseconds) ? milliseconds : value < 0 ? -Number.MAX_VALUE : undefined;
  }
  return undefined;
}

/**
 * 按真实截止时间排定审批过期回调。单次计时器上限约 24.85 天，更远的期限需要
 * 分段续排；每次触发都以注入时钟重新核对剩余时间，避免把单次唤醒当成已经
 * 到期，也能吸收平台计时器提前触发或时钟回拨。回调始终异步触发，调用方可以
 * 先完成路由登记。
 */
export function scheduleApprovalExpiry(
  deadline: number,
  onExpire: () => void,
  deps: ApprovalExpiryDeps = {},
): ApprovalExpiryHandle {
  const now = deps.now ?? Date.now;
  const setTimer = deps.setTimer ?? ((callback, delayMs) => setTimeout(callback, delayMs));
  const clearTimer = deps.clearTimer ?? ((handle) => clearTimeout(handle));
  let finished = false;
  let timer: TimerHandle | null = null;

  const arm = (remaining: number): void => {
    if (finished) return;
    const delay = remaining > 0 ? Math.min(remaining, MAX_TIMER_DELAY_MS) : 0;
    timer = setTimer(() => {
      timer = null;
      if (finished) return;
      const rest = deadline - now();
      if (rest > 0) {
        arm(rest);
        return;
      }
      finished = true;
      onExpire();
    }, delay);
  };

  arm(deadline - now());
  return {
    cancel(): void {
      if (finished) return;
      finished = true;
      if (timer !== null) {
        clearTimer(timer);
        timer = null;
      }
    },
  };
}
