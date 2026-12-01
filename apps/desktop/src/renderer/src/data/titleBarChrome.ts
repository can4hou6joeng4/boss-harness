import type { CommandPlatform } from "./shortcuts";

/**
 * 自绘标题栏的平台差异。
 *
 * 渲染层不能 import 主进程代码（构建目标与进程边界都不同），所以这里独立判断，
 * 与 `main/windowChrome.ts` 的 `windowChrome` 保持同一条规则：macOS 用
 * `hiddenInset` 把系统红绿灯嵌进自绘标题栏，其余平台用系统默认标题栏。
 *
 * 判据必须与主进程一致，否则会出现「有装饰圆点但没有系统按钮」或反过来的组合。
 * 平台归一复用 `data/shortcuts.ts` 的 `CommandPlatform`：那里已经处理了 preload
 * 不可用时回退 `navigator.platform`（浏览器预览）与读取失败的兜底，组件不必各自再读。
 */

/** 三个装饰圆点只在 macOS 显示：其他平台已有系统标题栏按钮。 */
export function showsTrafficLightDots(platform: CommandPlatform): boolean {
  return platform === "mac";
}
