/**
 * 通知弹窗后台刷新失败时的提示文本。
 *
 * 已有列表时保留旧数据，同时说明列表可能已过期；原因已由调用方归一化为可展示
 * 文本，这里只处理首尾空白与结尾标点，避免与固定句式拼接出重复标点。
 */
export function staleRefreshNotice(reason: string): string {
  const detail = reason.trim().replace(/[。.!！?？]+$/, "");
  return detail
    ? `刷新失败：${detail}。列表可能已过期，请重试。`
    : "刷新失败。列表可能已过期，请重试。";
}
