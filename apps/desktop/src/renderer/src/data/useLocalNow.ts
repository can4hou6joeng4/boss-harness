import { useEffect, useReducer } from "react";
import { shouldRefreshOnVisibility } from "./visibilityRefresh";

/** 只在需要显示时间的界面打开期间重绘；`refreshMs` 为刷新间隔，秒级时长展示可以调小。 */
export function useLocalNow(active = true, refreshMs = 15_000): number {
  const [, refresh] = useReducer((tick: number) => tick + 1, 0);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => refresh(), refreshMs);
    // 窗口隐藏期间浏览器会节流定时器；页面重新可见时立即重绘，不让相对时间停留在后台的最后一拍。
    const onVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [active, refreshMs]);
  // 每次渲染都取当前时刻，页面重新打开或其他状态变化时也不会沿用上次节拍的时间。
  return Date.now();
}
