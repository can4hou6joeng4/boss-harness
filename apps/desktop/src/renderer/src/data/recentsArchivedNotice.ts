import { formatCount } from "@boss-harness/shared";

/** 最近聊天页归档空态说明的输入。 */
export interface RecentsArchivedNoticeOptions {
  /** 归档会话总数，不受隐藏开关影响。 */
  total: number;
  /** 侧栏「已归档」分组当前实际列出的数量。 */
  visible: number;
  /** 侧栏是否显示「已归档」分组。 */
  sidebarVisible: boolean;
  /** 是否处于搜索筛选后的无匹配状态。 */
  filtered: boolean;
}

/**
 * 生成最近聊天页的归档说明。
 * 分组已显示但归档会话全部被本地隐藏时，不能把用户指向空分组；
 * 分组未显示时仍说明当前状态与可用的显示入口。
 */
export function archivedRecentsNotice(options: RecentsArchivedNoticeOptions): string {
  if (options.total <= 0) return "";
  const prefix = options.filtered ? "没有找到匹配的聊天。" : "";
  const count = `${formatCount(options.total)} 个已归档聊天不在最近聊天中显示`;
  if (options.visible > 0) {
    return prefix + count + (options.sidebarVisible ? "，可在侧栏「已归档」查看。" : "；当前侧栏未显示「已归档」分组。");
  }
  if (options.sidebarVisible) {
    return prefix + count + "，且都在侧栏「已归档」中被隐藏；可在侧栏显示选项中开启「显示已隐藏的聊天」。";
  }
  return prefix + count + (options.filtered ? "；清空筛选后可选择在侧栏显示「已归档」。" : "；当前侧栏未显示「已归档」分组。");
}
