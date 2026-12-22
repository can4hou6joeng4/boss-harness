/**
 * 模型配置从无效恢复后的待重启判定。
 *
 * 读取失败期间内核从未按应用内配置启动；从无效 / 未来版本状态恢复读取到有效
 * 配置（重新读取、保存或重置成功）后，若内核正在运行，它使用的仍是旧环境，
 * 需要重启或重新连接才会以恢复的配置启动。首次启动即有效（本次会话从未见过
 * 无效状态）不触发本提示，避免误报。判定保持纯函数，边界直接覆盖。
 */

/**
 * previous 为本次会话最近一次已知的 loadState（null 表示尚无读取结果），
 * next 为最新读取 / 保存 / 重置回执的 loadState，harnessUp 表示内核正在运行。
 * 只有「此前无效或读不到 → 现在有效」且内核在运行时才提示待重启 / 重连。
 */
export function modelRecoveryPendingRestart(
  previous: "missing" | "valid" | "unreadable" | "malformed" | "future-version" | null,
  next: "missing" | "valid" | "unreadable" | "malformed" | "future-version",
  harnessUp: boolean,
): boolean {
  if (!harnessUp) return false;
  if (next !== "valid") return false;
  return previous === "malformed" || previous === "future-version" || previous === "unreadable";
}
