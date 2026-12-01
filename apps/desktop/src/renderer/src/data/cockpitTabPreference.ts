import { COCKPIT_TAB_KEYS, type CockpitTab } from "./cockpitTabs";
import { UI_STORAGE_PREFIX } from "./uiStorage";

/**
 * 驾驶舱上次查看的分区。打开时恢复该分区；首次打开、记录损坏或存储不可用
 * 时回到总览，不影响本次使用。
 */
export const COCKPIT_TAB_KEY = UI_STORAGE_PREFIX + "cockpitTab";

/** 只接受四个分区标识的精确匹配；其他取值一律回退总览。 */
export function parseCockpitTab(raw: string | null): CockpitTab {
  return (COCKPIT_TAB_KEYS as readonly string[]).includes(raw ?? "") ? (raw as CockpitTab) : "overview";
}

export function readCockpitTab(): CockpitTab {
  try {
    return parseCockpitTab(localStorage.getItem(COCKPIT_TAB_KEY));
  } catch {
    // 隐私模式或存储被禁用：仍从总览开始。
    return "overview";
  }
}

/** 记录当前分区；存储不可用时静默跳过，下次打开回到总览。 */
export function rememberCockpitTab(tab: CockpitTab): void {
  try {
    localStorage.setItem(COCKPIT_TAB_KEY, tab);
  } catch {
    // 存储不可用不影响本次切换。
  }
}
