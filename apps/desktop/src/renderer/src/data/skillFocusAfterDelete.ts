/**
 * 技能删除成功且目录刷新移除该技能后要接管的键盘位置。
 *
 * 删除确认框关闭时 ModalSurface 会把焦点还给详情区的「删除技能」按钮；随后目录
 * 刷新移除该技能，选中项与详情区一起卸载，焦点退回页面根部。
 * 沿删除前顺序优先选下一个仍有技能行的条目，其次前一个；删除前顺序缺失时回退
 * 当前首个技能，列表已空或只剩被删除项时返回 undefined，由调用方回退工具栏。
 */
export function skillFocusAfterDelete(
  previous: readonly string[],
  current: readonly string[],
  deleted: string,
): string | undefined {
  const candidates = current.filter(id => id !== deleted);
  if (!candidates.length) return undefined;
  const index = previous.indexOf(deleted);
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
