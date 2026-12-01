/** 侧栏隐藏 / 移动聊天后的键盘焦点交接。 */
export type SidebarSessionFocusTarget = "row" | "main-heading";

/** 菜单动作前记录的回执：隐藏目标是布尔状态，移动目标是项目 id。 */
export interface SidebarSessionFocusReceipt {
  id: string;
  /** 隐藏 / 取消隐藏的目标状态；移动回执不设置。 */
  hidden?: boolean;
  /** 移动的目标项目；隐藏回执不设置。 */
  folderId?: string;
}

/** 行仍在列表时交给该行，否则交给始终存在的会话主分组标题。 */
export function sidebarSessionFocusTarget(rowVisible: boolean): SidebarSessionFocusTarget {
  return rowVisible ? "row" : "main-heading";
}

/** 列表是否已反映隐藏状态或新项目归属；缺少目标字段时不结算。 */
export function sidebarSessionFocusSettled(
  receipt: SidebarSessionFocusReceipt,
  hidden: ReadonlySet<string>,
  currentFolderId: string | undefined,
): boolean {
  if (receipt.hidden !== undefined) return hidden.has(receipt.id) === receipt.hidden;
  return receipt.folderId !== undefined && currentFolderId === receipt.folderId;
}
