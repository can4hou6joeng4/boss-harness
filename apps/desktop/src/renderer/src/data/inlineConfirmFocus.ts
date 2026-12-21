/**
 * 内联确认条关闭后的焦点回退。
 *
 * 确认条本身没有焦点陷阱。取消或关闭使其卸载时，原本聚焦的按钮会随 DOM 消失，
 * Chromium 把焦点退到 `body`。此时优先交还打开确认条的控件；该控件已随页面导航
 * 卸载时，交给调用方指定的上下文落点。用户已把焦点移到其它有效控件时不抢占。
 */

export type InlineConfirmFocusTarget = "trigger" | "fallback" | "none";

export function inlineConfirmTrigger(active: HTMLElement | null): HTMLElement | null {
  return active === null || active === document.body ? null : active;
}

export function inlineConfirmFocusTarget(
  focusLost: boolean,
  triggerUsable: boolean,
  fallbackUsable: boolean,
): InlineConfirmFocusTarget {
  if (!focusLost) return "none";
  if (triggerUsable) return "trigger";
  if (fallbackUsable) return "fallback";
  return "none";
}
