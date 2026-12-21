import { useLayoutEffect, useRef } from "react";
import { inlineConfirmFocusTarget, inlineConfirmTrigger } from "./inlineConfirmFocus";

function focusable(target: HTMLElement | null): target is HTMLElement {
  return target !== null
    && target !== document.body
    && target.isConnected
    && target.getClientRects().length > 0
    && !target.matches(":disabled,[aria-disabled='true']")
    && target.closest("[inert]") === null;
}

/**
 * 在确认条打开时记录当前触发控件，关闭且焦点确实丢失时恢复。
 *
 * 打开后的 layout effect 晚于触发按钮的点击处理，但仍早于用户后续移动焦点，
 * 因而无需让每个入口重复传事件对象。`triggerAllowed` 用于排除不属于当前区域的
 * 候选（例如弹窗打开时刚被自动聚焦的弹窗外按钮）。
 */
export function useInlineConfirmFocus(
  confirm: string | null,
  fallback: () => HTMLElement | null,
  triggerAllowed: (trigger: HTMLElement) => boolean = () => true,
): void {
  const triggerRef = useRef<HTMLElement | null>(null);
  const wasOpen = useRef<string | null>(null);
  const fallbackRef = useRef(fallback); fallbackRef.current = fallback;
  const triggerAllowedRef = useRef(triggerAllowed); triggerAllowedRef.current = triggerAllowed;
  useLayoutEffect(() => {
    if (confirm !== null) {
      if (wasOpen.current === confirm) return;
      wasOpen.current = confirm;
      const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      const candidate = inlineConfirmTrigger(active);
      triggerRef.current = candidate !== null && triggerAllowedRef.current(candidate) ? candidate : null;
      return;
    }
    if (wasOpen.current === null) return;
    wasOpen.current = null;
    const active = document.activeElement;
    const trigger = triggerRef.current;
    triggerRef.current = null;
    const focusLost = active === null || active === document.body || !active.isConnected;
    const triggerUsable = focusable(trigger);
    const fallbackTarget = focusLost && !triggerUsable ? fallbackRef.current() : null;
    const target = inlineConfirmFocusTarget(focusLost, triggerUsable, focusable(fallbackTarget));
    if (target === "trigger") trigger?.focus({ preventScroll: true });
    else if (target === "fallback") fallbackTarget?.focus({ preventScroll: true });
  }, [confirm]);
}
