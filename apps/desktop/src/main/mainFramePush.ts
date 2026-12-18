import type { BrowserWindow } from "electron";
import { isTrustedRendererUrl } from "./security";

/** 主窗口推送发送前核对当前主 frame；延迟推送在真正交付时再核对一次。 */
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

/** 新窗口加载完成前发送会丢失；先忽略已销毁窗口，等主 frame 加载后再发并重新核对来源。 */
export function sendToTrustedMainFrameWhenLoaded(
  window: BrowserWindow,
  channel: string,
  payload: unknown,
  entryFile: string,
  devUrl?: string,
): void {
  if (window.isDestroyed()) return;
  let webContents: BrowserWindow["webContents"];
  try {
    webContents = window.webContents;
  } catch {
    return;
  }
  if (webContents.isDestroyed()) return;
  const deliver = (): void => {
    if (webContents.isDestroyed()) return;
    sendToTrustedMainFrame(window, channel, payload, entryFile, devUrl);
  };
  if (webContents.isLoadingMainFrame()) webContents.once("did-finish-load", deliver);
  else deliver();
}
