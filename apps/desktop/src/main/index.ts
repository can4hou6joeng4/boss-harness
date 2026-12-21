import { join } from "node:path";
import { app, BrowserWindow, screen } from "electron";
import { createMainWindow } from "./window";
import { attachHarness, isQuitting, setHarnessWindowFactory } from "./harness";
import { adoptLegacyUserData, resolveUserDataProfile, USER_DATA_DIR_ENV } from "./profile";
import { readWindowState, restoreWindowState, trackWindowState } from "./windowState";

app.setName("BOSS Harness");
const profile = resolveUserDataProfile(process.env[USER_DATA_DIR_ENV], process.argv);
let profileReady = false;
if (profile.kind === "error") {
  console.error(`BOSS Harness 启动失败：${profile.message}`);
} else if (profile.kind === "isolated") {
  try {
    app.setPath("userData", profile.userData);
    app.setPath("sessionData", profile.sessionData);
    profileReady = true;
  } catch {
    console.error(`BOSS Harness 启动失败：无法应用 ${USER_DATA_DIR_ENV}。`);
  }
} else {
  // 旧产品名的 userData 里还有界面偏好与草稿；在读取任何本地状态之前接管，避免升级后丢数据。
  // 显式隔离时不读取旧目录，也不把日常配置迁移进验证目录。
  adoptLegacyUserData(app.getPath("userData"), join(app.getPath("appData"), "BOSS-CLI"));
  profileReady = true;
}
let mainWindow: BrowserWindow | null = null;

function showMainWindow(): BrowserWindow | null {
  if (isQuitting()) return null;
  const existing = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
  if (existing) {
    if (existing.isMinimized()) existing.restore();
    existing.show();
    existing.focus();
    return existing;
  }
  // 位置、尺寸与最大化状态保存在 userData；恢复前按当前显示器校验，避免窗口落在屏幕外。
  const statePath = join(app.getPath("userData"), "window-state.json");
  const restored = restoreWindowState(readWindowState(statePath), screen.getAllDisplays().map(display => display.workArea));
  mainWindow = createMainWindow(restored);
  trackWindowState(mainWindow, statePath);
  mainWindow.once("closed", () => { mainWindow = null; });
  attachHarness(mainWindow);
  return mainWindow;
}

if (!profileReady) {
  app.exit(1);
} else {
  // 关闭全部窗口后（macOS 不退出），点击系统通知仍可重新打开主窗口。
  setHarnessWindowFactory(showMainWindow);

  // One desktop process owns the local host; later launches activate its window.
  // 单实例锁按已设置的 userData 目录隔离：同目录共享，不同验证目录可并行。
  if (!app.requestSingleInstanceLock()) {
    app.quit();
  } else {
    app.on("second-instance", () => { void app.whenReady().then(showMainWindow); });
    void app.whenReady().then(() => {
      if (process.platform === "darwin") app.dock?.setIcon(join(__dirname, "../../resources/icon.png"));
      showMainWindow();
      app.on("activate", showMainWindow);
    });
  }

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });
}
