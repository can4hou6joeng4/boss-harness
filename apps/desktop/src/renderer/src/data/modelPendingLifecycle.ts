/**
 * 待重启提示的生命周期判定。
 *
 * 保存应用内模型配置时内核仍用旧配置运行，保存回执记下当时内核连接的
 * generation。此后内核被重建（手动重启、重新连接或崩溃后的自动恢复）时，
 * 主进程的模型环境 getter 会让新进程以保存的配置启动，提示不再成立。
 * 判定放在纯函数里直接覆盖边界：内核尚未就绪（断开、重连进行中或重连失败）、
 * 保存时未拿到 generation、状态读取失败或值不可信时一律保持提示，宁可多提醒
 * 一次也不误报配置已生效。
 */

/**
 * pendingGeneration 为保存时内核连接的 generation，current 为当前内核状态
 * （只取 generation 与 running）。只有新内核已就绪且 generation 增大才判定重建。
 */
export function modelPendingStillApplies(
  pendingGeneration: number | null,
  current: { generation?: unknown; running?: unknown } | null,
): boolean {
  if (pendingGeneration === null) return true;
  if (current === null || current.running !== true) return true;
  const generation = current.generation;
  if (typeof generation !== "number" || !Number.isSafeInteger(generation) || generation < 0) return true;
  return generation <= pendingGeneration;
}
