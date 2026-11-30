/**
 * 队列编辑框关闭后要接管的键盘位置。
 *
 * 编辑框一般由 ModalSurface 把焦点还给触发按钮；但截断正文要先异步读取全文，
 * 读取期间「编辑」按钮被禁用会让触发记录退化为页面根部，保存期间按钮同样被禁用，
 * 条目也可能在编辑期间被投递或撤回。
 * 优先回到仍在列表中的原条目编辑入口，其次沿打开编辑前的顺序回退相邻可编辑条目；
 * 没有可编辑条目时返回 undefined，由调用方回退列表内其它按钮。
 */
export function queueFocusAfterEdit(
  previous: readonly string[],
  current: readonly string[],
  edited: string,
): string | undefined {
  if (current.includes(edited)) return edited;
  // 与撤回后的相邻回退保持一致：优先下一个仍有编辑入口的条目，其次前一个。
  const candidates = current.filter(id => id !== edited);
  if (!candidates.length) return undefined;
  const index = previous.indexOf(edited);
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
