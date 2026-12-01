/**
 * 主窗口的装饰选项按平台选择。
 *
 * `titleBarStyle: "hiddenInset"`、`trafficLightPosition`、`vibrancy` 与透明背景
 * 都是 macOS 语义：`hiddenInset` 让系统红绿灯嵌进自绘标题栏。Windows 与 Linux
 * 没有红绿灯，`hiddenInset` 在那里既不画系统标题栏，也不提供最小化 / 最大化 /
 * 关闭按钮，窗口会变成无法用鼠标关闭的无边框窗口。非 macOS 因此改用系统默认
 * 标题栏，并给一个不透明背景——透明 `#00000000` 在没有 `transparent: true` 的
 * 平台上会渲染成黑底。
 */

export type WindowChrome = {
  titleBarStyle: "hiddenInset" | "default";
  backgroundColor: string;
  trafficLightPosition?: { x: number; y: number };
  vibrancy?: "menu";
  visualEffectState?: "active";
};

/** 非 macOS 的兜底底色：与暗色主题的 `--bg-app` 一致，避免启动瞬间黑屏。 */
export const OPAQUE_WINDOW_BACKGROUND = "#141a17";

export function windowChrome(platform: string): WindowChrome {
  if (platform === "darwin") {
    return {
      titleBarStyle: "hiddenInset",
      backgroundColor: "#00000000",
      trafficLightPosition: { x: 10, y: 14 },
      vibrancy: "menu",
      visualEffectState: "active",
    };
  }
  return { titleBarStyle: "default", backgroundColor: OPAQUE_WINDOW_BACKGROUND };
}

/** 自绘标题栏里那三个装饰圆点只在 macOS 有意义：别处已有系统标题栏按钮。 */
export function showsTrafficLightDots(platform: string): boolean {
  return platform === "darwin";
}
