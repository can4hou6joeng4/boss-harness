#!/usr/bin/env python3
"""运行时核对本机时间 hook：只在激活期间按可配置间隔重绘，页面重新可见时立即重绘，卸载即停。

`useLocalNow.ts` 用 `useReducer` 制造重绘并把 `Date.now()` 直接返回给调用方，
并复用 `shouldRefreshOnVisibility` 判定页面可见。默认间隔为 15 秒；驾驶舱的
运行时长按秒展示，传入 1 秒间隔。这里把真实模块复制到临时目录，把 `react`
替换为记录 effect 与 dispatch 的桩，模拟 `window.setInterval` /
`clearInterval` 与 `document` 的可见性监听，由 Node 直接加载真实模块，核对
默认定时器周期、自定义间隔、首次渲染不刷新、回调触发 dispatch、页面可见/隐藏
时的刷新、注册与移除监听、清理停止定时器、`active=false` 不注册定时器与监听，
以及每次渲染重新取当前时刻。结构侧另核对审批倒计时、驾驶舱时钟、搜索面板、
最近聊天页、工具耗时卡与模型重试状态条都复用该 hook，不再各自维护定时器或
本地时钟状态。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
SOURCE = "apps/desktop/src/renderer/src/data/useLocalNow.ts"
VISIBILITY = "apps/desktop/src/renderer/src/data/visibilityRefresh.ts"
DEADLINE = "apps/desktop/src/renderer/src/components/ApprovalDeadline.tsx"
COCKPIT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
SEARCH = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"
RECENTS = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
RECENTS_ROW = "apps/desktop/src/renderer/src/components/WorkspacePrimitives.tsx"
TOOL_TIMING = "apps/desktop/src/renderer/src/components/ToolTiming.tsx"
RETRY_NOTICE = "apps/desktop/src/renderer/src/components/ModelRetryNotice.tsx"

EXPECTED = 22

REACT_STUB = """\
export interface TimerRecord {
  callback: () => void;
  delay: number;
  cleared: boolean;
}

export const timers: TimerRecord[] = [];
export const hookLog = { effects: [] as Array<{ cleanup?: () => void }>, dispatches: 0 };
export const visibilityListeners: Array<() => void> = [];

export const fakeDocument = {
  visibilityState: "visible" as string,
  addEventListener(type: string, listener: () => void): void {
    if (type === "visibilitychange") visibilityListeners.push(listener);
  },
  removeEventListener(type: string, listener: () => void): void {
    if (type !== "visibilitychange") return;
    const index = visibilityListeners.indexOf(listener);
    if (index >= 0) visibilityListeners.splice(index, 1);
  },
};

(globalThis as { window?: unknown }).window = {
  setInterval(callback: () => void, delay: number): number {
    timers.push({ callback, delay, cleared: false });
    return timers.length;
  },
  clearInterval(handle: number): void {
    timers[handle - 1].cleared = true;
  },
};

(globalThis as { document?: unknown }).document = fakeDocument;

export function useEffect(run: () => void | (() => void)): void {
  const cleanup = run();
  hookLog.effects.push({ cleanup: typeof cleanup === "function" ? cleanup : undefined });
}

export function useReducer(
  _reducer: (tick: number) => number,
  initial: number,
): [number, () => void] {
  return [initial, () => { hookLog.dispatches += 1; }];
}
"""

NODE_SCRIPT = """\
import { fakeDocument, hookLog, timers, visibilityListeners } from "./reactStub.ts";
import { useLocalNow } from "./useLocalNow.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const realNow = Date.now;
let stamps = [111, 222, 333];
Date.now = () => stamps.shift() ?? 999;

const first = useLocalNow();
expect("默认读取当前时间", first === 111);
expect("默认注册一个定时器", timers.length === 1);
expect("定时器周期为 15 秒", timers[0].delay === 15_000);
expect("首次渲染不触发刷新", hookLog.dispatches === 0);
expect("注册可见性监听", visibilityListeners.length === 1);
timers[0].callback();
expect("定时器回调触发刷新", hookLog.dispatches === 1);
fakeDocument.visibilityState = "visible";
visibilityListeners[0]();
expect("页面可见时立即刷新", hookLog.dispatches === 2);
fakeDocument.visibilityState = "hidden";
visibilityListeners[0]();
expect("页面隐藏时不刷新", hookLog.dispatches === 2);
const cleanup = hookLog.effects[0].cleanup;
expect("effect 返回清理函数", typeof cleanup === "function");
cleanup!();
expect("清理停止定时器", timers[0].cleared === true);
expect("清理移除可见性监听", visibilityListeners.length === 0);

const before = timers.length;
const second = useLocalNow(false);
expect("inactive 不注册定时器", timers.length === before);
expect("inactive 不注册可见性监听", visibilityListeners.length === 0);
expect("inactive 仍读取当前时间", second === 222);
expect("inactive 的 effect 无清理", hookLog.effects[1].cleanup === undefined);

const third = useLocalNow();
expect("每次渲染重新取时间", third === 333);

const timerBefore = timers.length;
const listenerBefore = visibilityListeners.length;
const custom = useLocalNow(true, 1_000);
expect("自定义间隔读取当前时间", custom === 999);
expect(
  "按自定义间隔注册定时器",
  timers.length === timerBefore + 1 && timers[timers.length - 1].delay === 1_000,
);
expect("自定义间隔注册可见性监听", visibilityListeners.length === listenerBefore + 1);
const customEffect = hookLog.effects[hookLog.effects.length - 1];
expect("自定义间隔的 effect 返回清理函数", typeof customEffect.cleanup === "function");
customEffect.cleanup!();
expect("自定义间隔清理停止定时器", timers[timers.length - 1].cleared === true);
expect("自定义间隔清理移除可见性监听", visibilityListeners.length === listenerBefore);

Date.now = realNow;
console.log(`PASS ${passed}`);
"""

FRAGMENTS = (
    'import { useEffect, useReducer } from "react";',
    'import { shouldRefreshOnVisibility } from "./visibilityRefresh";',
    "export function useLocalNow(active = true, refreshMs = 15_000): number {",
    "const [, refresh] = useReducer((tick: number) => tick + 1, 0);",
    "useEffect(() => {",
    "if (!active) return;",
    "const timer = window.setInterval(() => refresh(), refreshMs);",
    "const onVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) refresh(); };",
    'document.addEventListener("visibilitychange", onVisible);',
    "return () => {",
    "window.clearInterval(timer);",
    'document.removeEventListener("visibilitychange", onVisible);',
    "};",
    "}, [active, refreshMs]);",
    "return Date.now();",
)

DEADLINE_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    "const now = useLocalNow();",
)

COCKPIT_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    "const now = useLocalNow(isOpen, 1_000);",
    "const elapsedSeconds = updatedAt === null ? 0 : Math.max(0, (now - updatedAt) / 1000);",
)

SEARCH_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    "const now = useLocalNow();",
)

RECENTS_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    'const now = useLocalNow(page === "recents");',
    '<RecentSessionRow key={session.id} session={session} project={project} now={now} onSelect={onSelect} />',
)

RECENTS_ROW_FRAGMENTS = (
    "export function RecentSessionRow({ session, project, now, onSelect }: RecentSessionRowProps) {",
    "formatRelativeTime(session.updatedAt, now)",
)

TOOL_TIMING_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    "const now = useLocalNow(running, 1_000);",
)

RETRY_NOTICE_FRAGMENTS = (
    'import { useLocalNow } from "../data/useLocalNow";',
    'const now = useLocalNow(status.phase === "waiting", 250);',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _rewrite(source: str) -> str:
    rewritten = source.replace('from "react"', 'from "./reactStub.ts"')
    rewritten = rewritten.replace('from "./visibilityRefresh"', 'from "./visibilityRefresh.ts"')
    if 'from "./reactStub.ts"' not in rewritten or 'from "./visibilityRefresh.ts"' not in rewritten:
        raise ValueError(f"{SOURCE} 的导入结构已变化，需要更新桩")
    return rewritten


def _check_source(source: str) -> int:
    checked = _expect(FRAGMENTS, source, SOURCE)
    if source.index("if (!active) return;") > source.index("window.setInterval"):
        raise ValueError(f"{SOURCE} 必须在未激活时不注册定时器")
    if source.index('document.addEventListener("visibilitychange", onVisible);') > source.index(
        'document.removeEventListener("visibilitychange", onVisible);'
    ):
        raise ValueError(f"{SOURCE} 必须先注册再移除可见性监听")
    if "Date.now()" not in source.split("return ", 1)[-1]:
        raise ValueError(f"{SOURCE} 必须直接返回当前时刻")
    if "setInterval(() => refresh(), 15_000)" in source:
        raise ValueError(f"{SOURCE} 不得写死 15 秒间隔，必须使用 refreshMs 参数")
    return checked + 4


def _check_behaviors() -> int:
    source = _read(SOURCE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "useLocalNow.ts").write_text(_rewrite(source), encoding="utf-8")
        (folder / "visibilityRefresh.ts").write_text(_read(VISIBILITY), encoding="utf-8")
        (folder / "reactStub.ts").write_text(REACT_STUB, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("本机时间行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"本机时间行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation(structure: int) -> int:
    docs = _read(DOCS)
    if "`check_local_now.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_local_now.py")
    if f"共 {structure} 项结构、22 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_local_now.py 检查 {structure} 项结构、22 项行为")
    return 2


def _check_consumers() -> int:
    deadline = _read(DEADLINE)
    cockpit = _read(COCKPIT)
    search = _read(SEARCH)
    recents = _read(RECENTS)
    recents_row = _read(RECENTS_ROW)
    tool_timing = _read(TOOL_TIMING)
    retry_notice = _read(RETRY_NOTICE)
    checked = _expect(DEADLINE_FRAGMENTS, deadline, DEADLINE)
    checked += _expect(COCKPIT_FRAGMENTS, cockpit, COCKPIT)
    checked += _expect(SEARCH_FRAGMENTS, search, SEARCH)
    checked += _expect(RECENTS_FRAGMENTS, recents, RECENTS)
    checked += _expect(RECENTS_ROW_FRAGMENTS, recents_row, RECENTS_ROW)
    checked += _expect(TOOL_TIMING_FRAGMENTS, tool_timing, TOOL_TIMING)
    checked += _expect(RETRY_NOTICE_FRAGMENTS, retry_notice, RETRY_NOTICE)
    consumers = (
        (DEADLINE, deadline),
        (COCKPIT, cockpit),
        (SEARCH, search),
        (RECENTS, recents),
        (TOOL_TIMING, tool_timing),
        (RETRY_NOTICE, retry_notice),
    )
    for name, text in consumers:
        for banned, reason in (("setInterval", "不得自建定时器"), ("setNow", "不得保留本地时钟状态")):
            if banned in text:
                raise ValueError(f"{name} {reason}，必须复用本机时间 hook")
            checked += 1
    if recents.count("useLocalNow(") != 1:
        raise ValueError(f"{RECENTS} 最近聊天只能保留一个 useLocalNow 调用")
    checked += 1
    for banned, reason in (("useLocalNow", "不得自行调用本机时间 hook"), ("Date.now", "不得自行读取当前时间")):
        if banned in recents_row:
            raise ValueError(f"{RECENTS_ROW} 的最近聊天行{reason}，时间必须由 WorkspacePages 传入")
        checked += 1
    return checked


def check_local_now() -> tuple[int, int]:
    source = _read(SOURCE)
    structure = _check_source(source) + _check_consumers()
    behavior = _check_behaviors()
    _check_documentation(structure)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_local_now()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"本机时间 hook 核对失败，{error}", file=sys.stderr)
        return 2
    print(f"本机时间 hook 一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
