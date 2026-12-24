/**
 * 会话导出写入失败的提示文案。
 *
 * 系统错误消息通常带完整路径，主进程不回显路径；只保留 errno（`ENOSPC`、`EACCES` 等），
 * 足以让用户区分空间不足、权限不足与目标不可写。
 */
/**
 * 允许在提示中插值的 Node fs errno 名。
 *
 * 与内核 `harness/src/boss_harness/rpc.py` 的 `_OS_ERROR_REASONS` 口径对齐，并覆盖
 * Node fs 常见写入 errno；白名单外的 `code` 一律走通用文案，避免上游异常值
 * 直接回显到 UI 与日志。
 */
const EXPORT_ERROR_CODES = new Set([
  "ENOSPC",
  "EDQUOT",
  "EACCES",
  "EPERM",
  "EROFS",
  "EMFILE",
  "ENFILE",
  "ENOTDIR",
  "ENOENT",
]);

export function sessionExportWriteError(error: unknown): string {
  const value = error && typeof error === "object" ? error as { code?: unknown; message?: unknown } : null;
  if (typeof value?.code === "string" && EXPORT_ERROR_CODES.has(value.code)) {
    return `无法写入所选文件（${value.code}），请换一个位置重试`;
  }
  if (value?.message === "symlink") return "所选路径是符号链接，请换一个普通文件位置重试";
  if (value?.message === "targetChanged") return "所选文件在保存期间发生变化，请确认后重试";
  return "无法写入所选文件，请换一个位置重试";
}
