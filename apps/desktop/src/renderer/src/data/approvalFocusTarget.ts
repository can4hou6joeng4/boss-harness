/**
 * 审批提交结束后要接管的键盘位置。
 *
 * 提交期间点击过的审批按钮会被禁用，已批准后仍保留「已提交」状态，待内核事件到达才
 * 随结论移除；拒绝或结果未确认时按钮重新启用。两种结果都会让焦点退回页面根部。
 * 同一消息仍有可点击审批按钮时优先回到它；否则沿消息顺序优先找下一个、其次前一个
 * 仍有可点击审批按钮的消息；都没有时返回 undefined，由调用方交给输入框。
 */
export function approvalFocusTarget(
  messageIds: readonly string[],
  decided: string,
  available: readonly string[],
): string | undefined {
  if (available.includes(decided)) return decided;
  const index = messageIds.indexOf(decided);
  if (index >= 0) {
    for (let i = index + 1; i < messageIds.length; i += 1) {
      const id = messageIds[i];
      if (id !== undefined && available.includes(id)) return id;
    }
    for (let i = index - 1; i >= 0; i -= 1) {
      const id = messageIds[i];
      if (id !== undefined && available.includes(id)) return id;
    }
  }
  return available[0];
}
