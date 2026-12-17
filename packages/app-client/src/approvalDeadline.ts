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
