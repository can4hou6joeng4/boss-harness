/**
 * 主窗口的装饰选项按平台选择。
 *
 * `titleBarStyle: "hiddenInset"`、`trafficLightPosition`、`vibrancy` 与透明背景
 * 都是 macOS 语义：`hiddenInset` 让系统红绿灯嵌进自绘标题栏。Windows 与 Linux
 * 没有红绿灯，`hiddenInset` 在那里既不画系统标题栏，也不提供最小化 / 最大化 /
 * 关闭按钮，窗口会变成无法用鼠标关闭的无边框窗口。非 macOS 因此改用系统默认
 * 标题栏，并给一个不透明背景——透明 `#00000000` 在没有 `transparent: true` 的
 * 平台上会渲染成黑底。
 *
 * 不透明底色跟随系统明暗主题。`show: false` 之后窗口在 `ready-to-show` 才显示，
 * 但缩放与重绘时底色仍会露出；固定暗色会让亮色主题用户看到一闪而过的深色边。
 * 两个值与 `styles/tokens.css` 的 `--bg-app` 对应，由 `check_window_chrome.py`
 * 盯住，避免主题改了而这里没跟上。
 */

export type WindowChrome = {
  titleBarStyle: "hiddenInset" | "default";
  backgroundColor: string;
  trafficLightPosition?: { x: number; y: number };
  vibrancy?: "menu";
  visualEffectState?: "active";
};

/** 非 macOS 的兜底底色：与两种主题的 `--bg-app` 一致，避免启动瞬间黑屏或闪色。 */
export const OPAQUE_WINDOW_BACKGROUNDS = { dark: "#141a17", light: "#ebe7e4" } as const;

export function windowChrome(platform: string, dark: boolean): WindowChrome {
  if (platform === "darwin") {
    return {
      titleBarStyle: "hiddenInset",
      backgroundColor: "#00000000",
      trafficLightPosition: { x: 10, y: 14 },
      vibrancy: "menu",
      visualEffectState: "active",
    };
  }
  return {
    titleBarStyle: "default",
    backgroundColor: dark ? OPAQUE_WINDOW_BACKGROUNDS.dark : OPAQUE_WINDOW_BACKGROUNDS.light,
  };
}

/** 自绘标题栏里那三个装饰圆点只在 macOS 有意义：别处已有系统标题栏按钮。 */
export function showsTrafficLightDots(platform: string): boolean {
  return platform === "darwin";
}
