/** 归档会话输入区的恢复提示：侧栏「已归档」分组默认关闭，关闭时不能只把用户指向不存在的分组。 */
export interface ArchivedNotice {
  /** 说明会话只读状态与恢复位置。 */
  text: string;
  /** 分组关闭时提供的入口文案；分组已显示时为 null。 */
  action: string | null;
}

/**
 * 按侧栏「已归档」分组是否显示选择提示文案。
 * 分组关闭时先说明分组当前不可见，并提供开启入口；已显示时保留原来的恢复指引。
 */
export function archivedNoticeCopy(sidebarVisible: boolean): ArchivedNotice {
  return sidebarVisible
    ? { text: "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。", action: null }
    : { text: "此聊天已归档，可查看历史；侧栏「已归档」分组当前未显示，开启后可在其中恢复。", action: "在侧栏显示已归档" };
}
