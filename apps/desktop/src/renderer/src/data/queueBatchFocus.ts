/**
 * 批量队列操作结束后的键盘焦点落点。
 *
 * 批量重新排队或撤回结束时，批量入口按钮可能随批量区一起消失。优先留在入口按钮；
 * 否则交给首个仍有撤回按钮的条目，其次刷新按钮；没有任何可用目标时返回 undefined，
 * 由面板保持现状（例如队列已空并卸载）。
 */
export type QueueBatchFocusTarget =
  | { kind: "batch" }
  | { kind: "item"; id: string }
  | { kind: "refresh" };

export function queueBatchFocusTarget(
  batchButton: boolean,
  current: readonly string[],
  refresh: boolean,
): QueueBatchFocusTarget | undefined {
  if (batchButton) return { kind: "batch" };
  const first = current[0];
  if (first !== undefined) return { kind: "item", id: first };
  if (refresh) return { kind: "refresh" };
  return undefined;
}
