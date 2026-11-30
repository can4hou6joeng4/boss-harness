/**
 * 队列项重新排队成功后要接管的键盘位置。
 *
 * 重新排队会撤回旧项并在列表末尾创建新项：旧项的「重新排队」按钮随条目移除，
 * 焦点无法交还原处。返回当前列表里撤回前顺序中不存在的新项 id；列表尚未刷新、
 * 旧项仍在或没有可识别新项时返回 undefined，由调用方等待列表更新或回退相邻条目。
 */
export function queueFocusAfterRetry(
  previous: readonly string[],
  current: readonly string[],
  retired: string,
): string | undefined {
  const seen = new Set(previous);
  for (const id of current) {
    if (id !== retired && !seen.has(id)) return id;
  }
  return undefined;
}
