/**
 * 摘要模型仍激活时的回读轮询节奏（Issue #4764）。
 *
 * 回合完成通知先于工作线程与中止退休；摘要结束后受限档位的回执可能迟到，
 * `useSessionReasoning` 需要反复回读直到保留的摘要模型不再限制会话选择。
 * 此前只用一次 `setTimeout(..., 1000)`：临时读取失败后旧数据不变、effect 不再
 * 重新调度，轮询就此停止，用户长时间停留在受限档位。这里把节奏收敛为纯函数：
 * 成功恢复 1 秒，失败按 2 / 4 / 8 / 10 秒退避并停在 10 秒，供 hook 串行调度。
 */

/** 摘要轮询的退避节奏：索引 0 为成功后恢复的 1 秒，其后为失败退避档位。 */
export const SUMMARY_POLL_DELAYS_MS: readonly number[] = [1000, 2000, 4000, 8000, 10000];

const FIRST_DELAY_MS = SUMMARY_POLL_DELAYS_MS[0] ?? 1000;
const LAST_DELAY_MS = SUMMARY_POLL_DELAYS_MS[SUMMARY_POLL_DELAYS_MS.length - 1] ?? 10000;

/** 摘要轮询延迟：成功回到首档 1 秒，失败按序退避并停在末档 10 秒。 */
export function summaryPollDelayMs(failedAttempts: number, succeeded: boolean): number {
  const delays = SUMMARY_POLL_DELAYS_MS;
  if (succeeded) return FIRST_DELAY_MS;
  const index = failedAttempts + 1;
  return index < delays.length ? (delays[index] ?? LAST_DELAY_MS) : LAST_DELAY_MS;
}
