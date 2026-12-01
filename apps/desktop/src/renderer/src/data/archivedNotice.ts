/** 归档会话输入区的恢复提示：侧栏「已归档」分组默认关闭，关闭时不能只把用户指向不存在的分组。 */
export interface ArchivedNoticeAction {
  /** 入口按钮文案。 */
  label: string;
  /** 需要开启的侧栏显示偏好：分组本身或组内的隐藏条目。 */
  reveal: "archived" | "hidden";
}

export interface ArchivedNotice {
  /** 说明会话只读状态与恢复位置。 */
  text: string;
  /** 当前缺少的显示入口；不需要额外操作时为 null。 */
  action: ArchivedNoticeAction | null;
}

/**
 * 按「已归档」分组是否显示、当前会话是否被侧栏隐藏、能否就地恢复选择提示文案。
 * 能直接恢复时不再把用户引向侧栏；否则分组关闭时先说明分组不可见并提供开启入口，
 * 分组已显示但会话被隐藏时说明隐藏状态并提供「显示已隐藏的聊天」入口。
 */
export function archivedNoticeCopy(sidebarVisible: boolean, sessionHidden = false, canRestore = false): ArchivedNotice {
  if (canRestore) {
    return { text: "此聊天已归档，可查看历史；恢复后可继续对话。", action: null };
  }
  if (sessionHidden) {
    return sidebarVisible
      ? { text: "此聊天已归档，可查看历史；它已在侧栏中被隐藏，开启「显示已隐藏的聊天」后可在「已归档」中恢复。", action: { label: "显示已隐藏的聊天", reveal: "hidden" } }
      : { text: "此聊天已归档，可查看历史；侧栏「已归档」分组当前未显示，且此聊天在其中被隐藏，开启分组和「显示已隐藏的聊天」后才能恢复。", action: { label: "在侧栏显示已归档", reveal: "archived" } };
  }
  return sidebarVisible
    ? { text: "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。", action: null }
    : { text: "此聊天已归档，可查看历史；侧栏「已归档」分组当前未显示，开启后可在其中恢复。", action: { label: "在侧栏显示已归档", reveal: "archived" } };
}

/**
 * 恢复成功后的读屏播报：空串表示没有可播报内容。
 * 再次恢复前先写入空串，确保相同文案能重复播报。
 */
export function archivedRestoreAnnouncement(restored: boolean): string {
  return restored ? "聊天已恢复，可以继续对话。" : "";
}
