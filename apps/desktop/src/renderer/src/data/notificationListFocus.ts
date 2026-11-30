/**
 * 通知面板刷新后的键盘焦点目标。
 *
 * 面板打开期间会静默重读列表：被聚焦的审批项若已处理、过期或被其他窗口裁决，
 * 对应按钮会从 DOM 移除，浏览器把焦点退回页面根部，方向键随之失效。
 * 原条目仍在列表时保持原位置；被移除时沿原顺序找下一个仍可点击的条目，
 * 其次前一个；首次读取或原位置已无从判断时回退首个条目。
 */
export function notificationFocusAfterRefresh(
  previous: readonly string[],
  current: readonly string[],
  focused: string | undefined,
): string | undefined {
  if (!current.length) return undefined;
  if (focused && current.includes(focused)) return focused;
  const index = focused ? previous.indexOf(focused) : -1;
  if (index >= 0) {
    for (let i = index + 1; i < previous.length; i += 1) {
      const candidate = previous[i];
      if (candidate !== undefined && current.includes(candidate)) return candidate;
    }
    for (let i = index - 1; i >= 0; i -= 1) {
      const candidate = previous[i];
      if (candidate !== undefined && current.includes(candidate)) return candidate;
    }
  }
  return current[0];
}
