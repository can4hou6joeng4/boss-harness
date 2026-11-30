/**
 * 从审批通知定位到目标消息后，是否把键盘焦点交给审批卡。
 *
 * 卡片不存在（目标不是审批或尚未渲染）时不动焦点；用户已进入输入框说明在定位完成前
 * 开始处理别处，不抢占；其余情况交给卡片，让下一次 Tab 直接进入审批操作。
 */
export function shouldFocusApprovalCard(
  hasCard: boolean,
  active: { tagName: string; isContentEditable?: boolean } | null,
): boolean {
  if (!hasCard) return false;
  if (!active) return true;
  return active.tagName !== "INPUT" && active.tagName !== "TEXTAREA" && active.isContentEditable !== true;
}
