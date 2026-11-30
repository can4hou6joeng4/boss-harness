/**
 * 队列项转为 steering 成功后要接管的键盘位置。
 *
 * 转换通常只改变条目类型：条目与撤回按钮仍在原位，但「转为当前回合」按钮消失。
 * 返回仍可撤回的原条目 id；条目已离开或不再可撤回时返回 undefined，
 * 由调用方沿转换前顺序回退相邻条目。
 */
export function queueFocusAfterSteer(
  current: readonly string[],
  steered: string,
): string | undefined {
  return current.includes(steered) ? steered : undefined;
}
