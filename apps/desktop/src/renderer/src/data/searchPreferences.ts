import { formatCount } from "@boss-harness/shared";
import { UI_STORAGE_PREFIX } from "./uiStorage";

/** 「含已归档」的本地偏好键；只在渲染层使用，不参与协议。 */
export const SEARCH_ARCHIVED_KEY = UI_STORAGE_PREFIX + "searchIncludeArchived";

/** 只把精确的 "1" 视为勾选；损坏、空值与旧格式一律回退未勾选。 */
export function parseIncludeArchived(raw: string | null): boolean {
  return raw === "1";
}

export function readIncludeArchived(): boolean {
  try {
    return parseIncludeArchived(localStorage.getItem(SEARCH_ARCHIVED_KEY));
  } catch {
    // 隐私模式或存储被禁用：搜索照常可用，只是不记忆勾选。
    return false;
  }
}

/** 记录勾选状态；存储不可用时静默跳过，本次搜索不受影响。 */
export function rememberIncludeArchived(include: boolean): void {
  try {
    localStorage.setItem(SEARCH_ARCHIVED_KEY, include ? "1" : "0");
  } catch {
    // 存储不可用不影响本次切换。
  }
}

/**
 * 内核未声明归档搜索能力时，本地记录的勾选不生效：开关不显示，也不能让隐藏范围
 * 改变搜索结果；记录本身保留，能力恢复后仍按原勾选恢复。
 */
export function effectiveIncludeArchived(searchArchived: boolean, remembered: boolean): boolean {
  return searchArchived && remembered;
}

/**
 * 开关关闭时说明有多少归档命中被排除，避免把「范围没覆盖」误读成「记录不存在」。
 * `count` 必须是正整数才提示；其它取值不显示提示。
 */
export function hiddenArchivedHint(count: number): string | null {
  if (!Number.isInteger(count) || count <= 0) return null;
  return `另有 ${formatCount(count)} 个已归档聊天未包含；可在底部勾选「含已归档」。`;
}
