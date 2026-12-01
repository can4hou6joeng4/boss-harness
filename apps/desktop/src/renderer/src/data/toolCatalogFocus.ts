/**
 * 重新读取工具清单结束后的键盘焦点。
 *
 * 「重新读取」在读取期间随错误 / 空列表提示一起移除，焦点从按钮退回页面
 * 根部；读取成功且内核返回工具时按钮不再出现，仍失败或仍为空时按钮恢复。
 * 结算时按钮可用就交回按钮，否则交回「已连接工具」标题，便于继续浏览
 * 刷新后的列表。用户已移动到别处时不抢占。
 */
export function shouldFocusToolCatalogTarget(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
