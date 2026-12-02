/**
 * 输入区附件芯片的大小文案。
 *
 * 上限提示写的是「每个文件不超过 200 KB」，而 200 KB 按十进制就是 200,000 字节，
 * 与 `MAX_ATTACHMENT_BYTES` 是同一个数。芯片此前把字节数除以 1000 再向上取整：
 * 500 字节显示成「1 KB」，刚好 200,000 字节的文件显示成「201 KB」，看起来像是超过了
 * 自己声明的上限。这里不足 1000 字节按字节显示，达到 1000 字节后按十进制 KB 就近取整，
 * 10 KB 以下保留一位小数；非有限数与负数不显示，避免把坏字段画成「NaN KB」。
 */

const KILOBYTE = 1000;

export function attachmentSizeText(bytes: number): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < KILOBYTE) return `${bytes} B`;
  const kilobytes = bytes / KILOBYTE;
  const rounded = kilobytes < 10 ? Math.round(kilobytes * 10) / 10 : Math.round(kilobytes);
  return `${rounded} KB`;
}
