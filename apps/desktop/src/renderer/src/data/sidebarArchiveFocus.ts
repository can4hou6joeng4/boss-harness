/** 侧栏归档 / 恢复后的焦点落点：优先移动后的会话行，其次当前分组标题。 */
export type SidebarArchiveFocusTarget = "row" | "archived-heading" | "main-heading";

/**
 * 归档或恢复后，菜单触发按钮随会话行卸载。会话在新分组仍可见时直接聚焦该行；
 * 归档且「已归档」分组可见时聚焦分组标题；其余情况（分组关闭、会话被隐藏、
 * 恢复后主列表不可见）聚焦始终存在的主分组标题。
 */
export function sidebarArchiveFocusTarget(archived: boolean, rowVisible: boolean, archivedHeadingVisible: boolean): SidebarArchiveFocusTarget {
  if (rowVisible) return "row";
  return archived && archivedHeadingVisible ? "archived-heading" : "main-heading";
}
