/**
 * 队列撤回成功后要接管的键盘位置。
 *
 * 单项撤回会让条目连同触发按钮一起移除；确认框关闭时焦点无法还给已消失的按钮。
 * 沿撤回前顺序优先找下一个仍有撤回按钮的条目，其次前一个；原顺序缺失时回退
 * 当前首个条目，列表已空或只剩被移除项时返回 undefined。
 */
export function queueFocusAfterRemoval(
  previous: readonly string[],
  current: readonly string[],
  removed: string,
): string | undefined {
  const candidates = current.filter(id => id !== removed);
  if (!candidates.length) return undefined;
  const index = previous.indexOf(removed);
  if (index >= 0) {
    for (let i = index + 1; i < previous.length; i += 1) {
      const id = previous[i];
      if (id !== undefined && candidates.includes(id)) return id;
    }
    for (let i = index - 1; i >= 0; i -= 1) {
      const id = previous[i];
      if (id !== undefined && candidates.includes(id)) return id;
    }
  }
  return candidates[0];
}
