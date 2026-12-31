#!/usr/bin/env python3
"""核对会话用量弹窗按固定目标与当前视图隔离数据、错误与加载态（Issue #4764）。

用量弹窗的读取目标在打开时固定：通知切换活动会话不能改换读取对象；关闭、切换
视图、断连与迟到回执都不得恢复旧状态。`useThreadUsage.ts` 用 `targetId` 固定目标、
`version` 作废在途读取，并把数据的 `threadId` / `view` 与目标绑定。这里把真实 hook
复制到临时目录、以 `react` 桩与可控 promise 加载，由 Node 驱动目标固定、视图切换、
断连、迟到回执丢弃与数据归属校验。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HOOK = "apps/desktop/src/renderer/src/data/useThreadUsage.ts"
DATA_DIR = "apps/desktop/src/renderer/src/data"

EXPECTED = 9

REACT_STUB = r"""export type EffectCallback = () => (void | (() => void)) | void;
export const env: {
  renders: number;
  effects: EffectCallback[];
  refs: unknown[];
  refIndex: number;
  stateCalls: number;
  stateBoxes: Array<{ value: unknown }>;
  dirty: boolean;
} = { renders: 0, effects: [], refs: [], refIndex: 0, stateCalls: 0, stateBoxes: [], dirty: false };
export function useState<S>(init: S | (() => S)): [S, (next: S | ((previous: S) => S)) => void] {
  const index = env.stateCalls++;
  if (env.stateBoxes.length <= index) env.stateBoxes[index] = { value: typeof init === "function" ? (init as () => S)() : init };
  const box = env.stateBoxes[index] as { value: S };
  return [
    box.value,
    (next: S | ((previous: S) => S)) => {
      box.value = typeof next === "function" ? (next as (previous: S) => S)(box.value) : next;
      env.dirty = true;
    },
  ];
}
export function useRef<T>(init: T): { current: T } {
  const index = env.refIndex++;
  if (env.refs.length <= index) env.refs[index] = { current: init };
  return env.refs[index] as { current: T };
}
export function useCallback<T>(fn: T, _deps: readonly unknown[]): T { return fn; }
export function useEffect(effect: EffectCallback, _deps: readonly unknown[]): void { env.effects.push(effect); }
export function runEffects(): void { for (const effect of env.effects) effect(); env.effects = []; }
"""

USAGE_STUB = r"""export const usage: {
  read: (threadId: string, view: string, cursor: string | null) => Promise<unknown>;
} = {
  read: async () => { throw new Error("未配置用量读取"); },
};
export function harnessErrorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
export function readThreadUsage(threadId: string, view: string, cursor: string | null): Promise<never> {
  return usage.read(threadId, view, cursor) as Promise<never>;
}
// 单页驱动：把 readThreadUsage 的一页投影成 readPagedItems 需要的 { items, nextCursor }。
// 只核对目标 / 视图 / 加载态 / 迟到回执隔离，不核对逐页归并细节。
export async function readPagedItems<T>(_label: string, read: (cursor: string | null) => Promise<{ items: T[]; nextCursor: string | null }>, _maxPages: number): Promise<{ items: T[]; truncated: boolean }> {
  const page = await read(null);
  return { items: page.items, truncated: page.nextCursor !== null };
}
export function branchPageLeafOf(_branch: unknown, _threadId: string): { leafTurnId: string } | "invalid" | "missing" { return "missing"; }
export function sameLeafAcrossPages(): boolean { return true; }
export function bucketOf(_value: unknown): { tokens: number } { return { tokens: 0 }; }
export function cacheWasteOf(_value: unknown): { hitTokens: number } | null { return { hitTokens: 0 }; }
export function isCount(): boolean { return true; }
export function summaryJobsOf(_page: unknown): { summaryJobs: unknown[]; summaryJobCount: number; summaryJobsTruncated: boolean } { return { summaryJobs: [], summaryJobCount: 0, summaryJobsTruncated: false }; }
export function turnOf(item: unknown): unknown { return item; }
export function verifyUsageTurns(): void { /* 未使用 */ }
"""

NODE_SCRIPT = r"""
import { useThreadUsage } from "./useThreadUsage.ts";
import { env, runEffects } from "./reactStub.ts";
import { usage } from "./usageStub.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) { console.error(`FAIL ${label}`); process.exit(1); }
  passed += 1;
}
interface UsageState { loading: boolean; error: string; view: string; data?: { threadId: string; view: string }; }
let supported = true;
let branchViews = true;
let connected = true;
let threadId: string | null = "t-1";
let control: ReturnType<typeof useThreadUsage> | null = null;
function render(): void {
  env.renders += 1;
  env.refIndex = 0;
  env.stateCalls = 0;
  env.effects = [];
  control = useThreadUsage(threadId, connected, supported, branchViews, new Set<string>());
}
async function flush(): Promise<void> {
  render();
  runEffects();
  await new Promise<void>(resolve => setImmediate(resolve));
  if (env.dirty) { env.dirty = false; render(); runEffects(); await new Promise<void>(resolve => setImmediate(resolve)); }
}
const state = (): UsageState => (control as unknown as { state: UsageState }).state;
// open / close / setView 经 setState 触发重渲染；断言读取最新一次渲染的返回值。
const current = (): ReturnType<typeof useThreadUsage> => control as ReturnType<typeof useThreadUsage>;
const page = (threadIdValue: string, view: string) => ({ threadId: threadIdValue, view, turnCount: 0, turns: [], truncated: false, summaryTasks: {}, totals: {}, nextCursor: null, source: "provider-usage" });
let resolveRead: ((value: unknown) => void) | null = null;

// 打开目标固定：通知切换活动会话不改换读取对象。
usage.read = async (id, view) => page(id, view);
await flush();
current().open("t-1");
await flush();
expect("打开后读取目标会话用量", state().data?.threadId === "t-1" && current().targetId === "t-1");
threadId = "t-2";
await flush();
expect("切换活动会话不改换固定目标", current().targetId === "t-1" && state().data?.threadId === "t-1");

// 关闭作废在途读取：对全新目标打开后在读取完成前关闭，关闭后的迟到回执不得恢复数据。
usage.read = () => new Promise(resolve => { resolveRead = resolve as (value: unknown) => void; });
current().open("t-9");
await flush();
expect("重新打开进入加载态", state().loading === true);
current().close();
await flush();
expect("关闭后不在打开态", current().isOpen === false);
expect("关闭后不展示数据", state().data === undefined);
// 关闭触发的重渲染作废在途读取（targetId 为空 → version 自增）；此后迟到回执被版本守卫丢弃。
resolveRead!(page("t-9", "log"));
await flush();
expect("关闭后迟到回执不恢复数据", state().data === undefined);

// 切换视图清空数据并按新视图读取。
usage.read = async (id, view) => page(id, view);
current().open("t-1");
await flush();
current().setView("branch");
await flush();
expect("切换视图后按新视图读取", state().data?.view === "branch");

// 断连时不读取，加载态收起。
connected = false;
current().open("t-1");
await flush();
expect("断连时不读取数据", state().data === undefined && state().loading === false);

// 能力消失时收起目标。
supported = false;
connected = true;
await flush();
expect("能力消失收起弹窗", current().isOpen === false);

console.log(`PASS ${passed}`);
"""

HOOK_FRAGMENTS = (
    'import { useCallback, useEffect, useRef, useState } from "react";',
    "const [targetId, setTargetId] = useState<string | null>(null);",
    "const version = useRef(0);",
    "// 目标在打开时固定：通知切换活动会话不能改换读取对象。",
    "const mine = ++version.current;",
    "if (!id || !up || !ok) { setState(previous => ({ ...previous, loading: false, data: undefined })); return; }",
    "data: previous.data?.threadId === id && previous.data.view === view ? previous.data : undefined",
    "if (version.current === mine) setState(previous => ({ ...previous, loading: false, error: \"\", data }));",
    "if (version.current === mine) setState(previous => ({ ...previous, loading: false, error: harnessErrorText(error), data: undefined }));",
    "if (targetId === null) { version.current += 1; return; }",
    "useEffect(() => { if (!supported) setTargetId(null); }, [supported]);",
    'isOpen: targetId !== null && supported, targetId,',
    "open: useCallback((id?: string) => { const next = id ?? latestThread.current; if (next) setTargetId(next); }, []),",
    "close: useCallback(() => setTargetId(null), []),",
    'setView: useCallback((view: UsageView) => setState(previous => previous.view === view ? previous : { ...previous, view, data: undefined }), []),',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _rewrite(source: str) -> str:
    rewritten = source
    rewritten = rewritten.replace('import { useCallback, useEffect, useRef, useState } from "react";',
                                  'import { useCallback, useEffect, useRef, useState } from "./reactStub.ts";')
    rewritten = rewritten.replace('import type { ThreadUsageBucket, ThreadUsageCacheCompaction, ThreadUsageCacheWaste, ThreadUsageReadResponse, ThreadUsageSummaryJob, ThreadUsageTurn } from "@boss-harness/protocol";\n', "")
    rewritten = rewritten.replace('import type { UsageView } from "./usageTypes";\n', "")
    rewritten = rewritten.replace('import { harnessErrorText, readThreadUsage } from "./harnessBridge";',
                                  'import { harnessErrorText, readThreadUsage } from "./usageStub.ts";')
    for module in ("./pagedRead", "./branchPages", "./usageMapping"):
        rewritten = rewritten.replace(f'from "{module}";', f'from "{module}Stub.ts";')
    rewritten = rewritten.replace('export type UsageView = "log" | "branch";\n', "")
    if 'from "./reactStub.ts"' not in rewritten or 'from "./usageStub.ts"' not in rewritten:
        raise ValueError(f"{HOOK} 的导入结构已变化，需要更新桩")
    return rewritten


def _check_structure() -> int:
    return _expect(HOOK_FRAGMENTS, _read(HOOK), HOOK)


def _check_behaviors() -> int:
    folder = Path(tempfile.TemporaryDirectory().name)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "reactStub.ts").write_text(REACT_STUB, encoding="utf-8")
    (folder / "usageStub.ts").write_text(USAGE_STUB, encoding="utf-8")
    rewritten = _rewrite(_read(HOOK))
    for module, stub in (("./pagedRead", "./pagedReadStub.ts"), ("./branchPages", "./branchPagesStub.ts"), ("./usageMapping", "./usageMappingStub.ts")):
        rewritten = rewritten.replace(f'from "{stub}";', 'from "./usageStub.ts";')
    (folder / "useThreadUsage.ts").write_text(rewritten, encoding="utf-8")
    shutil.copyfile(ROOT / DATA_DIR / "usageTypes.ts", folder / "usageTypes.ts") if (ROOT / DATA_DIR / "usageTypes.ts").is_file() else None
    harness = folder / "harness.ts"
    harness.write_text(NODE_SCRIPT, encoding="utf-8")
    result = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("用量弹窗行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"用量弹窗行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_thread_usage.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_thread_usage.py")
    if "共 15 项结构、9 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_thread_usage.py 检查 15 项结构、13 项行为")
    return 2


def check_thread_usage() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_thread_usage()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"用量弹窗核对失败，{error}", file=sys.stderr)
        return 2
    print(f"用量弹窗一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
