import { resolve } from "node:path";
import type { BrowserWindow, IpcMainEvent, IpcMainInvokeEvent } from "electron";
import { isTrustedRendererUrl } from "./security";

let trustedWindows: ReadonlySet<BrowserWindow> = new Set();

export function setTrustedIpcWindows(windows: ReadonlySet<BrowserWindow>): void {
  trustedWindows = windows;
}

/** A window, its current main frame and its entry URL must all match. */
export function trustedSender(event: IpcMainEvent | IpcMainInvokeEvent): void {
  const window = [...trustedWindows].find((candidate) => !candidate.isDestroyed() && candidate.webContents === event.sender);
  if (!window || !event.senderFrame || event.senderFrame !== event.sender.mainFrame) {
    throw new Error("untrusted harness IPC sender");
  }
  if (!isTrustedRendererUrl(event.senderFrame.url, resolve(__dirname, "../renderer/index.html"), process.env.ELECTRON_RENDERER_URL)) {
    throw new Error("untrusted harness IPC origin");
  }
}
