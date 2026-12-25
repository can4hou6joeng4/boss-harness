import { useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { IconClose } from "./Icons";
import { pickFocusTarget, modalReturnTarget, modalTriggerUsable, modalTriggerSource, shouldRepairModalFocus } from "../data/modalFocus";
import { isTopModal, popModal, pushModal } from "../data/modalStack";
import "../styles/modal-surface.css";
export function ModalSurface({ title, onClose, children, className = "", closeDisabled = false, returnFocus }: { title: string; onClose: () => void; children: ReactNode; className?: string; closeDisabled?: boolean; /** 原触发元素已随菜单或列表项卸载时的回退焦点目标。 */ returnFocus?: () => HTMLElement | null }) {
  const ref = useRef<HTMLDivElement>(null);
  const backdropRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const modalId = useRef(Symbol("modal-surface"));
  const close = useRef(onClose); close.current = onClose;
  const closable = useRef(!closeDisabled); closable.current = !closeDisabled;
  const returnFocusRef = useRef(returnFocus); returnFocusRef.current = returnFocus;
  useLayoutEffect(() => {
    // 在 layout effect 里捕获触发元素，而不是在渲染期：弹窗由另一个弹窗里的按钮打开时，
    // 旧弹窗的清理先于新弹窗的 effect 执行，会把焦点交还给它自己的回退目标；此时读到的
    // 就是这个仍然有效的目标，而不是即将随旧弹窗卸载的按钮。
    triggerRef.current = modalTriggerSource(document.activeElement instanceof HTMLElement ? document.activeElement : null);
    const trigger = triggerRef.current;
    // 浮层可能因异步回调与另一个浮层并存（队列读取返回、通知切换会话）。登记到共享栈，
    // 背景 inert 与键盘处理由栈统一裁决，关闭顺序不再影响主界面的可交互状态。
    if (backdropRef.current) pushModal(modalId.current, backdropRef.current);
    const focusable = () => [...(ref.current?.querySelectorAll<HTMLElement>("input,button,textarea,select,a[href],[tabindex]") ?? [])].filter(el => el.tabIndex >= 0 && !el.matches(":disabled,[aria-disabled='true']") && !el.closest("[inert]") && el.getClientRects().length > 0);
    // 只有首次聚焦调整光标；焦点从弹窗外部被拉回时不再改写用户已有的选区。
    let initialFocus = true;
    const focusFirst = () => {
      const target = pickFocusTarget(focusable()) ?? ref.current;
      if (!target) return;
      target.focus();
      if (initialFocus && target instanceof HTMLTextAreaElement && !target.disabled && !target.readOnly) {
        const end = target.value.length;
        try { target.setSelectionRange(end, end); } catch { /* 个别平台不支持选区，保持默认光标位置。 */ }
      }
      initialFocus = false;
    };
    focusFirst();
    const handle = (event: KeyboardEvent) => {
      // 另一个浮层后挂载时由它接管键盘；较低层直接放行，不能关闭自己或吞掉按键。
      if (!isTopModal(modalId.current)) return;
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); if (closable.current) close.current(); }
      if (event.key === "Tab") {
        const items = focusable(), first = items[0], last = items[items.length - 1];
        if (!first) { event.preventDefault(); ref.current?.focus(); }
        else if (event.shiftKey && (document.activeElement === first || !ref.current?.contains(document.activeElement))) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && (document.activeElement === last || !ref.current?.contains(document.activeElement))) { event.preventDefault(); first.focus(); }
      }
    };
    const focus = (event: FocusEvent) => {
      if (!isTopModal(modalId.current)) return;
      if (event.target instanceof Node && !ref.current?.contains(event.target)) focusFirst();
    };
    document.addEventListener("keydown", handle, true); document.addEventListener("focusin", focus);
    const fallbackTarget = () => {
      const fallback = returnFocusRef.current?.() ?? null;
      return fallback !== null && fallback.isConnected && !fallback.closest("[inert]") ? fallback : null;
    };
    return () => {
      document.removeEventListener("keydown", handle, true); document.removeEventListener("focusin", focus);
      // 先按新栈重算 inert 再判断可用性：顺序反过来会把仍在 inert 的回退目标误判为不可用，
      // 或把已经恢复可用的触发元素误判为不可用。
      popModal(modalId.current);
      const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest("[inert]") !== null, trigger === document.body);
      const fallback = triggerUsable ? null : fallbackTarget();
      const target = modalReturnTarget(triggerUsable, fallback !== null);
      if (target === "trigger") trigger?.focus({ preventScroll: true }); else if (target === "fallback") fallback?.focus({ preventScroll: true });
      // 触发元素与弹窗同批卸载时（确认移除本地分组、删除聊天成功），此处它仍连接，
      // 聚焦后随列表行一起删除，焦点落到页面根部。点击遮罩关闭时同理：清理在
      // mousedown 处理器里同步执行，浏览器随后的默认行为又抢走焦点。下一帧确认焦点
      // 确实丢失才修复，用户已移到别处时不抢占；重新判定触发元素可用性，这样未传
      // returnFocus 的弹窗也能回到触发按钮，而不是只有少数调用方能兜底。
      requestAnimationFrame(() => {
        const active = document.activeElement;
        if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;
        const again = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest("[inert]") !== null, trigger === document.body);
        const fallback = again ? null : fallbackTarget();
        const retry = modalReturnTarget(again, fallback !== null);
        if (retry === "trigger") trigger?.focus({ preventScroll: true }); else if (retry === "fallback") fallback?.focus({ preventScroll: true });
      });
    };
  }, []);
  return createPortal(<div className="surface-backdrop modal-surface-backdrop" ref={backdropRef} onMouseDown={e => { if (e.target === e.currentTarget && !closeDisabled) onClose(); }}>
    <div className={`surface-dialog ${className}`} ref={ref} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
      <div className="surface-heading"><h2>{title}</h2><button className="titlebar-btn" onClick={onClose} disabled={closeDisabled} aria-label="关闭"><IconClose size={18} /></button></div>
      {children}
    </div>
  </div>, document.body);
}
