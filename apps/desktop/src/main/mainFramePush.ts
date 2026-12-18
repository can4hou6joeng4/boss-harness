import type { BrowserWindow } from "electron";
import { isTrustedRendererUrl } from "./security";

/** 所有主窗口推送共用的发送前来源核对，避免导航或重定向后仍送达旧订阅者。 */
export function sendToTrustedMainFrame(
  window: BrowserWindow,
  channel: string,
  payload: unknown,
  entryFile: string,
  devUrl?: string,
): void {
  if (window.isDestroyed() || window.webContents.isDestroyed()) return;
  if (!isTrustedRendererUrl(window.webContents.mainFrame.url, entryFile, devUrl)) return;
  try { window.webContents.send(channel, payload); } catch {}
}
