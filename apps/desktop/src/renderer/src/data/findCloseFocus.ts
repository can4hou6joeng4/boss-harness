/** 关闭查找栏后的焦点去向：交回打开前元素、交给会话输入框，或保持用户当前位置。 */
export type FindCloseFocusPlan = "return" | "composer" | "keep";

export interface FindCloseFocusInput {
  /** 打开查找栏前捕获到的元素是否仍然挂载且可聚焦。 */
  returnTargetReady: boolean;
  /** 当前焦点是否已经丢失（为空、落在页面根部或已断开的元素）。 */
  activeLost: boolean;
}

/**
 * 关闭查找栏时只在焦点确实丢失时接管：打开前元素仍可用就交回它，
 * 否则回退到会话输入框；用户已把焦点移到别处时不抢占。
 */
export function findCloseFocusPlan(input: FindCloseFocusInput): FindCloseFocusPlan {
  if (!input.activeLost) return "keep";
  return input.returnTargetReady ? "return" : "composer";
}
