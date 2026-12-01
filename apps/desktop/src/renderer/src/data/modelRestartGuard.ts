/**
 * 重启内核前的回合保护。
 *
 * 模型配置保存后需要重启内核才生效，而重启会终止并重建内核子进程：正在生成的
 * 回合、等待审批的工具调用都会中断。存在进行中的回合时，第一次点击「重启内核」
 * 只进入确认态并说明将中断的回合数，再次点击确认才真正重启；没有回合时保持一次
 * 点击直接重启。判定与文案保持纯函数，便于在 Node 里直接加载核对。
 */

/** 回合数归一化：只接受正的安全整数，其余（0、负数、小数、非有限值）按 0 处理。 */
function runningCount(runningTurns: number): number {
  return Number.isSafeInteger(runningTurns) && runningTurns > 0 ? runningTurns : 0;
}

/** 是否需要先确认：只有存在进行中的回合时才拦截第一次点击。 */
export function modelRestartNeedsConfirm(runningTurns: number): boolean {
  return runningCount(runningTurns) > 0;
}

/** 归一化后的进行中回合数；确认提示与判定、文案使用同一口径。 */
export function modelRestartRunningCount(runningTurns: number): number {
  return runningCount(runningTurns);
}

/** 确认按钮文案；调用方只在需要确认且已进入确认态时展示。 */
export function modelRestartConfirmLabel(runningTurns: number): string {
  return `确认重启（将中断 ${runningCount(runningTurns)} 个进行中的回合）`;
}
