#!/usr/bin/env python3
"""核对分支读取期间的位置变化不会被拼成一条列表。

分支端点与当前分支回合始终分多次读取，内核每次请求都按当下的 leaf 计算回合集合，
并在同一响应里报告该位置。两次请求之间位置变化时，各页分属不同位置，且不会出现
重复回合可供查重；界面必须逐页比较响应报告的位置（含单页读取与切走又切回），
不一致就放弃这一遍结果。旧内核的回合页不带位置时，翻页才回退到端点复核。

位置变化多是一次性的：发现不一致后只重读一遍，一致就照常展示；仍不一致才提示并放弃，
不得循环重读。读取失败时弹窗继续显示上次成功读取的列表，必须同时说明它是旧结果。

位置变化之后要有重读：内核在回合开始时先写入运行中的回合、再发出 `turn/started`，此时当前
位置已是新回合。分支读取必须把它列入触发重读的通知，否则弹窗在整个回合运行期间停在旧位置。

位置变化还使「会话上下文」面板已生成的整理计划失效：同一分支上回退时截止回合与来源摘要
不变，内核仍会接受旧计划，但保留范围与估算已经不同。面板必须在 `thread/leafChanged` 时
清除计划并作废在途的计划请求。

逐页比较依赖内核响应自身一致：分支视图回合页的 `turns` 与 `branch` 必须出自同一次
加锁读取的同一份条目，处理器不得在释放锁后另行读取位置。`thread/read` 的非快照
分支视图同理：条目、末回合、回合页与位置都从处理器读到的同一份条目快照算出。

「会话用量」的当前分支视图同样逐页比较位置：合计取自第一页、回合逐页拼接，两条分支
有用量的回合数相同时，重复与总数校验都发现不了混用。「全部记录」不随位置变化，不读取。

分支分页字段的 200 / 4096 字符串上限按 Unicode 码点校验，与内核 Python `len()` 一致：
端点时间、预览、分叉与叶标识以及当前分支回合的 `updatedAt` 不得按 UTF-16 码元计数，
否则补充平面字符翻倍后会把内核原样返回的合法值误判为无法识别。结构侧固定共享工具
导入与上限判断并反向禁止退回 `.length`；行为侧由 Node 24 加载真实 `branchPages.ts`，
覆盖 4096 / 4097 码点时间戳与预览、200 / 201 码点标识及可选字段口径。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PAGED = "apps/desktop/src/renderer/src/data/pagedRead.ts"
BRANCHES = "apps/desktop/src/renderer/src/data/useSessionBranches.ts"
PAGES = "apps/desktop/src/renderer/src/data/branchPages.ts"
SHARED = "packages/shared/src/index.ts"
SESSION = "harness/src/boss_harness/session.py"
APPLICATION = "harness/src/boss_harness/application.py"
USAGE = "apps/desktop/src/renderer/src/data/useThreadUsage.ts"
DIALOG = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
CONTEXT_PANEL = "apps/desktop/src/renderer/src/data/useContextPanel.ts"
EXPECTED_FIELD_BEHAVIORS = 16

PLAN_INVALIDATION = (
    'const PLAN_INVALIDATING_EVENTS: readonly string[] = ["turn/started", "turn/completed", "thread/updated", '
    '"context/compacted", "thread/leafChanged"];',
    "if (PLAN_INVALIDATING_EVENTS.includes(event.method)) {\n"
    "        revisions.current.set(id, (revisions.current.get(id) ?? 0) + 1);\n"
    "        update(id, state => ({ ...state, plan: undefined, planning: false,",
    'turnActive: event.method === "turn/started" ? true : ["turn/completed", "thread/updated"].includes(event.method) '
    "? false : state.turnActive }));\n"
    "        if (current.current.isOpen && current.current.threadId === id) void refresh(id);",
    "const valid = () => alive.current && epoch.current === connectionEpoch && planVersions.current.get(id) === version "
    "&& (revisions.current.get(id) ?? 0) === revision;",
)

REFRESH_EVENTS = (
    'const BRANCH_REFRESH_EVENTS: readonly string[] = ["thread/leafChanged", "turn/started", "turn/completed", '
    '"thread/updated", "context/compacted"];',
    "if (BRANCH_REFRESH_EVENTS.includes(event.method) && id === current.current.threadId) {\n        void refresh(id);",
)

STALE_NOTICE = (
    '{state.error && state.loaded && <p className="branch-block" role="status" data-branch-stale>'
    "下方仍是上次成功读取的列表：当前位置标记与可切换目标可能已变化，刷新成功后再据此操作。</p>}"
)

USAGE_FRAGMENTS = (
    'import { branchPageLeafOf, sameLeafAcrossPages } from "./branchPages";',
    'const USAGE_LEAF_DRIFT = "当前分支在读取用量期间发生变化（切换了分支或开始了新回合），'
    '本次结果可能混用两个位置的用量，已放弃；请刷新后重试。";',
    "const leaves: (string | null)[] = [];",
    'if (view === "branch") {',
    "const leaf = branchPageLeafOf(page.branch, threadId);",
    'if (leaf === "invalid") throw new Error("内核返回的用量位置信息不属于当前会话或无法识别");',
    'if (leaf !== "missing") leaves.push(leaf.leafTurnId);',
    "if (!sameLeafAcrossPages(leaves)) throw new Error(USAGE_LEAF_DRIFT);",
)

USAGE_KERNEL = (
    "leaf = self._leaf_state(thread_id, entries) if branch else None",
    'out["branch"] = leaf',
)

KERNEL_SESSION = (
    "active_turns = self._turns(self._active_entries(entries), thread_id)",
    'active_ids = {turn["turnId"] for turn in active_turns}',
    "leaf = self._leaf_state(thread_id, entries, turns=active_turns)",
    '"branch": leaf}',
    "def _leaf_state(self, thread_id: str, entries: list[dict], active: list[dict] | None = None, *,",
    "turns: list[dict] | None = None) -> dict:",
)

KERNEL_PINNED = (
    "def list_branch_turns(self, thread_id: str, *, cursor: str | None = None, limit: int = 50,",
    "entries: list[dict] | None = None) -> dict:",
    "pinned = entries",
    "entries = self.read_entries(thread_id) if pinned is None else pinned",
    "def branch_last_turn(self, thread_id: str, *, entries: list[dict] | None = None) -> dict | None:",
    "def read_leaf(self, thread_id: str, *, entries: list[dict] | None = None) -> dict:",
)

THREAD_READ = (
    "entries = self.sessions.read_entries_snapshot(thread_id)",
    "pinned = entries",
    "entries = self.sessions._active_entries(pinned)",
    "thread = self._branch_view_thread(",
    "thread, self.sessions.branch_last_turn(thread_id, entries=pinned))",
    "self.sessions.list_branch_turns(thread_id, entries=pinned) if branch",
    'result["branch"] = self.sessions.read_leaf(thread_id, entries=pinned)',
)

KERNEL_HANDLER = (
    'return {"turns": result["turns"], "nextCursor": result["nextCursor"],',
    '"view": "branch", "branch": result["branch"]}',
)

DRIFT_CHECK = (
    'const LEAF_DRIFT = "分支在读取期间持续变化：已重读一次，当前位置仍在改变（正在切换分支或有回合开始），'
    '本次列表可能混用两个位置的结果，已放弃；请稍后刷新。";',
    "const readLists = async () => {",
    "const first: { page: Awaited<ReturnType<typeof listThreadBranches>> | null } = { page: null };",
    "first.page ??= page;",
    "const pageLeaves: { seen: (string | null)[]; missing: boolean } = { seen: [], missing: false };",
    "pageLeaves.seen.push(page.leafTurnId);",
    "const leaf = branchPageLeafOf(page.branch, id);",
    'if (leaf === "invalid") throw new Error("当前分支回合响应的位置信息不属于当前会话或无法识别");',
    'if (leaf === "missing") pageLeaves.missing = true;',
    "else pageLeaves.seen.push(leaf.leafTurnId);",
    'if (!sameLeafAcrossPages(pageLeaves.seen)) return "drift" as const;',
    "if (pageLeaves.missing && (endpointPage.pages > 1 || turnPage.pages > 1)) {",
    "const check = await listThreadBranches(id);",
    "if (check.threadId !== id || !Array.isArray(check.endpoints)) {",
    'if ((check.leafTurnId ?? null) !== (pageLeaves.seen[0] ?? null)) return "drift" as const;',
    "return { head: first.page, endpointPage, turnPage };",
    "let lists = await readLists();",
    'if (lists === "drift") lists = await readLists();',
    "if (lists === null) return;",
    "const { head, endpointPage, turnPage } = lists;",
)

PAGE_LEAF_FRAGMENTS = (
    'export function branchPageLeafOf(branch: unknown, threadId: string): '
    '{ leafTurnId: string | null } | "missing" | "invalid" {',
    'if (branch === undefined) return "missing";',
    'if (!branch || typeof branch !== "object" || Array.isArray(branch)) return "invalid";',
    'if (raw.threadId !== threadId) return "invalid";',
    "if (leaf === null) return { leafTurnId: null };",
    'return text(leaf, TURN_ID_LIMIT) ? { leafTurnId: leaf } : "invalid";',
    "export function sameLeafAcrossPages(leaves: readonly (string | null)[]): boolean {",
    "return leaves.every(leaf => leaf === leaves[0]);",
)

PAGED_FRAGMENTS = (
    "/** 实际请求的页数；多于 1 页说明结果由多次读取拼成，不是同一时刻的快照。 */",
    "pages: number;",
    "if (next === null) return { items, truncated: false, pages: pages + 1 };",
    "return { items, truncated: true, pages: maxPages };",
)

PAGE_FIELD_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const TURN_ID_LIMIT = 200;",
    "const TEXT_LIMIT = 4096;",
    "function text(value: unknown, limit: number): value is string {",
    "const length = codePointLength(value);",
    "return length > 0 && length <= limit;",
    'return typeof value === "string" && codePointLength(value) <= limit ? value : undefined;',
    "if (raw.updatedAt !== undefined",
    '&& (typeof raw.updatedAt !== "string" || codePointLength(raw.updatedAt) > TEXT_LIMIT)) return null;',
)

BRANCHES_FIELD_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "|| codePointLength(page.leafTurnId) === 0 || codePointLength(page.leafTurnId) > 200))) {",
)

NODE_SCRIPT = r"""
import { branchEndpointOf, branchPageLeafOf, branchTurnOf } from "./branchPages.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const endpoint = (overrides: Record<string, unknown> = {}): any => ({
  turnId: "turn-1",
  status: "completed",
  startedAt: "2026-12-18T00:00:00Z",
  updatedAt: "2026-12-18T00:00:01Z",
  completedAt: "2026-12-18T00:00:02Z",
  depth: 2,
  forkTurnId: null,
  branchTurnId: "turn-1",
  branchInputPreview: "分支输入",
  inputPreview: "当前输入",
  containsLeaf: true,
  isLeaf: true,
  selectable: true,
  ...overrides,
});
const turn = (overrides: Record<string, unknown> = {}): any => ({
  turnId: "turn-1",
  threadId: "thread-1",
  status: "completed",
  startedAt: "2026-12-18T00:00:00Z",
  updatedAt: "2026-12-18T00:00:01Z",
  ...overrides,
});

const ascii4096 = "a".repeat(4096);
const emoji4096 = "😀".repeat(4096);
const mixed4096 = "a😀".repeat(2048);
const ascii4097 = "a".repeat(4097);
const emoji4097 = "😀".repeat(4097);
const mixed4097 = "a😀".repeat(2048) + "a";
const emoji200 = "😀".repeat(200);
const mixed200 = "a😀".repeat(100);
const emoji201 = "😀".repeat(201);
const mixed201 = "a😀".repeat(100) + "a";

expect(
  "UTF-16 观测覆盖补充平面字符",
  Array.from(emoji4096).length === 4096 && emoji4096.length === 8192
    && Array.from(mixed4096).length === 4096 && mixed4096.length === 6144
    && Array.from(emoji200).length === 200 && emoji200.length === 400
    && Array.from(mixed200).length === 200 && mixed200.length === 300,
);
const baseline = branchEndpointOf(endpoint());
expect(
  "合法端点完整保留",
  baseline !== null
    && baseline.turnId === "turn-1"
    && baseline.branchTurnId === "turn-1"
    && baseline.startedAt === "2026-12-18T00:00:00Z"
    && baseline.updatedAt === "2026-12-18T00:00:01Z"
    && baseline.completedAt === "2026-12-18T00:00:02Z"
    && baseline.forkTurnId === null
    && baseline.branchInputPreview === "分支输入"
    && baseline.inputPreview === "当前输入"
    && baseline.depth === 2
    && baseline.isLeaf === true,
);
const stampFields = ["startedAt", "updatedAt", "completedAt"] as const;
const stamp4096 = [ascii4096, emoji4096, mixed4096];
const stamp4097 = [ascii4097, emoji4097, mixed4097];
expect(
  "端点时间戳 4096 码点通过",
  stampFields.every(field => stamp4096.every(value => {
    const parsed = branchEndpointOf(endpoint({ [field]: value }));
    return parsed !== null && parsed[field] === value;
  })),
);
expect(
  "端点时间戳 4097 码点拒绝",
  stampFields.every(field => stamp4097.every(value => branchEndpointOf(endpoint({ [field]: value })) === null)),
);
const previewFields = ["branchInputPreview", "inputPreview"] as const;
expect(
  "端点预览 4096 码点通过",
  previewFields.every(field => stamp4096.every(value => {
    const parsed = branchEndpointOf(endpoint({ [field]: value }));
    return parsed !== null && parsed[field] === value;
  })),
);
expect(
  "端点预览 4097 码点拒绝",
  previewFields.every(field => stamp4097.every(value => branchEndpointOf(endpoint({ [field]: value })) === null)),
);
const optional = branchEndpointOf(endpoint({
  startedAt: undefined,
  updatedAt: null,
  completedAt: "",
  forkTurnId: undefined,
  branchInputPreview: null,
  inputPreview: "",
}));
expect(
  "端点可选字段缺省、null 与空串口径不变",
  optional !== null
    && optional.startedAt === null
    && optional.updatedAt === null
    && optional.completedAt === ""
    && optional.forkTurnId === null
    && optional.branchInputPreview === null
    && optional.inputPreview === "",
);
expect(
  "端点标识 200 码点通过",
  (["turnId", "branchTurnId", "forkTurnId"] as const).every(field =>
    [emoji200, mixed200].every(value => {
      const parsed = branchEndpointOf(endpoint({ [field]: value }));
      return parsed !== null && parsed[field] === value;
    })),
);
expect(
  "端点标识 201 码点与空串拒绝",
  (["turnId", "branchTurnId", "forkTurnId"] as const).every(field =>
    [emoji201, mixed201].every(value => branchEndpointOf(endpoint({ [field]: value })) === null))
    && branchEndpointOf(endpoint({ turnId: "" })) === null
    && branchEndpointOf(endpoint({ branchTurnId: "" })) === null,
);
expect(
  "端点既有形状校验不变",
  branchEndpointOf(null) === null
    && branchEndpointOf(endpoint({ status: "unknown" })) === null
    && branchEndpointOf(endpoint({ depth: -1 })) === null
    && branchEndpointOf(endpoint({ depth: 1_000_001 })) === null
    && branchEndpointOf(endpoint({ isLeaf: "true" })) === null,
);
expect(
  "分支位置标识 200 码点通过",
  [emoji200, mixed200].every(value => {
    const parsed = branchPageLeafOf({ threadId: "thread-1", leafTurnId: value }, "thread-1");
    return parsed !== "missing" && parsed !== "invalid" && parsed.leafTurnId === value;
  }),
);
expect(
  "分支位置 201 码点与空串拒绝",
  [emoji201, mixed201, "", 7].every(value =>
    branchPageLeafOf({ threadId: "thread-1", leafTurnId: value }, "thread-1") === "invalid"),
);
const emptyLeaf = branchPageLeafOf({ threadId: "thread-1", leafTurnId: null }, "thread-1");
expect(
  "分支位置缺省、空位置与归属不变",
  branchPageLeafOf(undefined, "thread-1") === "missing"
    && emptyLeaf !== "missing" && emptyLeaf !== "invalid" && emptyLeaf.leafTurnId === null
    && branchPageLeafOf({ threadId: "thread-2", leafTurnId: "turn-1" }, "thread-1") === "invalid",
);
expect(
  "回合时间戳 4096 码点通过",
  stamp4096.every(value => {
    const parsed = branchTurnOf(turn({ updatedAt: value }), "thread-1");
    return parsed !== null && parsed.updatedAt === value && parsed.turnId === "turn-1";
  }),
);
expect(
  "回合时间戳 4097 码点拒绝",
  stamp4097.every(value => branchTurnOf(turn({ updatedAt: value }), "thread-1") === null),
);
const omittedUpdatedAt = turn();
delete omittedUpdatedAt.updatedAt;
expect(
  "回合时间戳缺省兼容且非法值拒绝",
  branchTurnOf(omittedUpdatedAt, "thread-1") !== null
    && branchTurnOf(turn({ updatedAt: undefined }), "thread-1") !== null
    && branchTurnOf(turn({ updatedAt: null }), "thread-1") === null
    && branchTurnOf(turn({ updatedAt: 7 }), "thread-1") === null
    && branchTurnOf(turn({ threadId: "thread-2" }), "thread-1") === null,
);

console.log(`PASS ${passed}`);
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, path: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{path} 缺少：" + "、".join(missing))
    return len(fragments)


def _positions(text: str, fragment: str) -> list[int]:
    found, index = [], text.find(fragment)
    while index >= 0:
        found.append(index)
        index = text.find(fragment, index + 1)
    return found


def _check_page_fields(pages: str, branches: str) -> int:
    checked = _expect(PAGE_FIELD_FRAGMENTS, pages, PAGES)
    checked += _expect(BRANCHES_FIELD_FRAGMENTS, branches, BRANCHES)
    # 反向断言：字符串上限只能按 Unicode 码点；唯一允许的 .length 是 uniqueTurnIds 的数组长度。
    utf16_lengths = {
        match.group(1) for match in re.finditer(
            r"([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\.length\b", pages)
        if match.group(1) != "items"
    }
    if utf16_lengths:
        raise ValueError(
            f"{PAGES} 的字符串上限必须按 Unicode 码点，不能按 UTF-16 码元："
            + "、".join(sorted(utf16_lengths)))
    if pages.count("codePointLength(") != 3:
        raise ValueError(f"{PAGES} 必须在必填文本、可选文本与 updatedAt 校验中各调用一次 codePointLength")
    if "page.leafTurnId.length" in branches:
        raise ValueError(f"{BRANCHES} 的顶层 leafTurnId 上限必须按 Unicode 码点，不能按 UTF-16 码元")
    if branches.count("codePointLength(page.leafTurnId)") != 2:
        raise ValueError(f"{BRANCHES} 必须用 codePointLength 分别检查顶层 leafTurnId 的非空与上限")
    return checked + 4


def _rewrite_pages(source: str) -> str:
    shared = (ROOT / SHARED).as_uri()
    rewritten = source.replace('from "@boss-harness/shared"', f'from "{shared}"')
    if "@boss-harness/shared" in rewritten:
        raise ValueError(f"{PAGES} 的共享包导入未能改写")
    return rewritten


def _check_page_field_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "branchPages.ts").write_text(_rewrite_pages(_read(PAGES)), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", str(harness)], capture_output=True, text=True, timeout=120
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("分支分页字段行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_FIELD_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"分支分页字段行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_FIELD_BEHAVIORS


def check_branch_pagination() -> int:
    paged = _read(PAGED)
    branches = _read(BRANCHES)
    pages = _read(PAGES)
    checked = _expect(PAGED_FRAGMENTS, paged, PAGED)
    checked += _expect(DRIFT_CHECK, branches, BRANCHES)
    checked += _expect(PAGE_LEAF_FRAGMENTS, pages, PAGES)

    # 顺序：两段列表拼完 → 逐页比较 → 旧内核回退复核 → 重读一遍 → 过期退出 → 仍不一致则提示 → 摘要读取。
    # 摘要读取失败不能掩盖放弃本次结果，回退复核也不能先于逐页比较。
    compare = 'if (!sameLeafAcrossPages(pageLeaves.seen)) return "drift" as const;'
    retry = 'if (lists === "drift") lists = await readLists();'
    abort = "update(id, { loading: false, error: LEAF_DRIFT });\n        return;"
    position = -1
    for marker in ("const readLists = async () => {", "if (!uniqueTurnIds(turnPage.items))", compare,
                   "if (pageLeaves.missing && (endpointPage.pages > 1 || turnPage.pages > 1)) {",
                   "return { head: first.page, endpointPage, turnPage };",
                   "let lists = await readLists();", retry, "if (lists === null) return;",
                   'if (lists === "drift") {', abort, "const { head, endpointPage, turnPage } = lists;",
                   "const context = await readContext(id);"):
        index = branches.find(marker)
        if index < 0 or index <= position:
            raise ValueError(f"位置核对步骤缺少或顺序变化：{marker}")
        position = index
        checked += 1

    compare_index = branches.find(compare)
    context_index = branches.find("const context = await readContext(id);")
    aborted = branches[compare_index:context_index]
    # 发现位置变化后必须立即结束：不能让后续摘要读取写入旧 leaf 与端点。
    if "update(id, state => ({ ...state, loading: false, loaded: true" in aborted:
        raise ValueError("位置变化后仍继续写入分支状态")
    # 两处发现变化的位置都只上报 "drift"，由唯一一处决定重读还是提示；提示不清除已载入的旧列表。
    if branches.count('return "drift" as const;') != 2 or aborted.count('return "drift" as const;') != 2:
        raise ValueError("逐页比较与回退复核发现变化后都必须上报，且只有这两处上报")
    if branches.count("LEAF_DRIFT") != 2 or aborted.count(abort) != 1:
        raise ValueError("仍不一致时必须在唯一一处提示并立即返回")
    checked += 2
    # 只重读一次：读取函数恰好调用两次，第二次只在第一次不一致时发生，中间没有循环。
    retry_index = branches.find("let lists = await readLists();")
    attempts = branches[retry_index:context_index]
    if branches.count("readLists()") != 2 or branches.count(retry) != 1:
        raise ValueError("位置不一致时只能重读一次")
    if any(loop in attempts for loop in ("while (", "for (", "do {", "setTimeout(", "refresh(")):
        raise ValueError("位置不一致后的重读不得循环、延时或递归刷新")
    checked += 2
    # 回合页带位置时不再多发端点请求：复核只允许出现在「缺失且翻页」的回退分支里。
    if branches.count("const check = await listThreadBranches(id);") != 1:
        raise ValueError("端点复核只应出现一次")
    fallback_index = branches.find("if (pageLeaves.missing && (endpointPage.pages > 1 || turnPage.pages > 1)) {")
    if not fallback_index < branches.find("const check = await listThreadBranches(id);") < context_index:
        raise ValueError("端点复核必须位于旧内核回退分支内")
    checked += 1

    # 旧形态不再出现：只在翻页时复核、只比较首尾位置，或把缺失的位置当作空位置。
    # 以及发现变化后不重读、直接提示的旧文案与旧写法。
    for stale in ("if (endpointPage.pages > 1 || turnPage.pages > 1) {", "const firstLeaf = leafOfHead();",
                  "当前位置已被切换，本次列表可能混用两条分支", "分支在读取期间发生变化：当前位置已改变",
                  "if (!sameLeafAcrossPages(pageLeaves.seen)) {"):
        if stale in branches:
            raise ValueError(f"仍保留只在翻页时复核的旧实现：{stale}")
        checked += 1
    if "truncated: false }" in paged or "truncated: true }" in paged:
        raise ValueError("分页结果仍缺少页数统计")
    checked += 1

    # 弹窗：读取失败时旧列表仍在下方展示，必须紧跟错误提示说明它是旧结果；从未成功读取时不显示。
    dialog = _read(DIALOG)
    position = -1
    for marker in ('{state.error && <p className="branch-error" role="alert">{state.error}</p>}', STALE_NOTICE,
                   "data-branch-endpoint={endpoint.turnId}"):
        index = dialog.find(marker)
        if index < 0 or index <= position:
            raise ValueError(f"{DIALOG} 缺少旧列表提示或顺序变化：{marker}")
        position = index
        checked += 1
    if dialog.count("data-branch-stale") != 1:
        raise ValueError("旧列表提示只应出现一次")
    checked += 1

    # 重读触发：目标会话的位置变化通知（含回合开始）都要重读；其他会话不触发。
    checked += _expect(REFRESH_EVENTS, branches, BRANCHES)
    if branches.count("BRANCH_REFRESH_EVENTS") != 2:
        raise ValueError("分支重读的通知清单只应定义一次、使用一次")
    if '["thread/leafChanged", "turn/completed", "thread/updated", "context/compacted"].includes(event.method)' in branches:
        raise ValueError("分支重读仍使用缺少回合开始的旧通知清单")
    checked += 2

    # 上下文面板：位置变化清除整理计划、推进修订号（在途计划请求按修订号作废），打开时重读预算；
    # 回合运行标记只随回合通知变化。
    panel = _read(CONTEXT_PANEL)
    checked += _expect(PLAN_INVALIDATION, panel, CONTEXT_PANEL)
    if panel.count("PLAN_INVALIDATING_EVENTS") != 2:
        raise ValueError("整理计划失效的通知清单只应定义一次、使用一次")
    if '["turn/started", "turn/completed", "thread/updated", "context/compacted"].includes(event.method)' in panel:
        raise ValueError("上下文面板仍使用缺少位置变化的旧通知清单")
    checked += 2

    # 内核：回合集合与位置同源。位置必须在持锁读取条目之后、释放锁之前由同一份回合算出。
    session = _read(SESSION)
    application = _read(APPLICATION)
    # 位置切换提交后才发通知：面板与分支读取据此重读。
    if application.count('self._emit_committed("thread/leafChanged", {"threadId": thread_id, "leafTurnId": result["leafTurnId"]})') != 1:
        raise ValueError(f"{APPLICATION} 的位置切换通知缺失或不再唯一")
    checked += 1
    # 回合开始通知必须晚于运行中回合的写入：界面收到通知后重读，读到的才是新位置。
    recorded = _positions(application, 'self.sessions.record_turn(thread_id, job["turnId"], "running"')
    started = _positions(application, 'self.events.emit("turn/started"')
    if len(recorded) != 2 or len(started) != 2 or application.count('"turn/started"') != 2:
        raise ValueError(f"{APPLICATION} 的回合开始通知与运行中回合写入不再一一对应")
    if not recorded[0] < started[0] < recorded[1] < started[1]:
        raise ValueError("回合开始通知必须晚于运行中回合的写入")
    checked += 2
    checked += _expect(KERNEL_SESSION, session, SESSION)
    checked += _expect(KERNEL_HANDLER, application, APPLICATION)
    start = session.find("def list_branch_turns(")
    end = session.find("def branch_last_turn(", start)
    if start < 0 or end < 0:
        raise ValueError(f"{SESSION} 缺少分支回合读取或其收尾标记")
    body = session[start:end]
    position = -1
    for marker in ("with self._lock:", "entries = self.read_entries(thread_id)",
                   "leaf = self._leaf_state(thread_id, entries, turns=active_turns)",
                   "with self._index.connection() as connection:", "selected = []"):
        index = body.find(marker)
        if index < 0 or index <= position:
            raise ValueError(f"分支回合读取步骤缺少或顺序变化：{marker}")
        position = index
        checked += 1
    if body.count("self.read_entries(thread_id)") != 1 or "self.read_leaf(" in body:
        raise ValueError("分支回合读取只能读取一次条目，不得另行读取位置")
    checked += 1
    handler_start = application.find("def on_turn_list(")
    handler_end = application.find("\n    @contextmanager", handler_start)
    if handler_start < 0 or handler_end < 0:
        raise ValueError(f"{APPLICATION} 缺少回合列表处理器或其收尾标记")
    handler = application[handler_start:handler_end]
    if "read_leaf(" in handler or "**result" in handler:
        raise ValueError("回合列表处理器不得另行读取位置，也不得透传未声明的字段")
    checked += 1

    # thread/read 非快照分支视图：四项都从处理器读到的同一份条目快照算出。
    checked += _expect(KERNEL_PINNED, session, SESSION)
    snapshot_start = application.find("            entries = self.sessions.read_entries_snapshot(thread_id)")
    snapshot_end = application.find("self._check_response_budget(result)", snapshot_start)
    if snapshot_start < 0 or snapshot_end < 0:
        raise ValueError(f"{APPLICATION} 缺少会话读取的条目快照或其收尾标记")
    thread_read = application[snapshot_start:snapshot_end]
    position = -1
    for marker in THREAD_READ:
        index = thread_read.find(marker)
        if index < 0 or index <= position:
            raise ValueError(f"会话读取的分支视图缺少同源步骤或顺序变化：{marker}")
        position = index
        checked += 1
    # 旧形态：不带快照的调用会在处理器内重新读取条目，位置变化后与 items 分属两条分支。
    for stale in ("self.sessions.branch_last_turn(thread_id)", "self.sessions.list_branch_turns(thread_id)",
                  "self.sessions.read_leaf(thread_id)\n"):
        if stale in thread_read:
            raise ValueError(f"会话读取的分支视图仍重新读取条目：{stale.strip()}")
        checked += 1
    # 带快照的位置读取不加锁重读；未带快照时保持原有持锁读取。
    for name, end_marker in (("def branch_last_turn(", "self._sync_thread(thread_id)"), ("def read_leaf(", "def branch_snapshot_projection(")):
        start = session.find(name)
        end = session.find(end_marker, start)
        if start < 0 or end < 0:
            raise ValueError(f"{SESSION} 缺少 {name} 或其收尾标记")
        part = session[start:end]
        pinned_index = part.find("if entries is not None:")
        if pinned_index < 0 or part.count("self.read_entries(thread_id)") != 1 \
                or not pinned_index < part.find("self.read_entries(thread_id)"):
            raise ValueError(f"{name} 带快照时不得重新读取条目")
        checked += 1

    # 会话用量：分支视图逐页记录位置，读完先比较位置再做条目校验；全部记录视图不读取位置。
    usage = _read(USAGE)
    checked += _expect(USAGE_FRAGMENTS, usage, USAGE)
    checked += _expect(USAGE_KERNEL, session, SESSION)
    read_start = usage.find("async function readAll(")
    read_end = usage.find("export function useThreadUsage(", read_start)
    if read_start < 0 or read_end < 0:
        raise ValueError(f"{USAGE} 缺少逐页读取函数或其收尾标记")
    read_all = usage[read_start:read_end]
    position = -1
    for marker in ('if (!valid()) throw new Error("回合用量读取已过期");', 'if (view === "branch") {',
                   "head ??= page;", "}, MAX_PAGES);", "if (!sameLeafAcrossPages(leaves)) throw new Error(USAGE_LEAF_DRIFT);",
                   "verifyUsageTurns(reads.items, reads.truncated ? undefined : lastTurnCount);"):
        index = read_all.find(marker)
        if index < 0 or index <= position:
            raise ValueError(f"用量逐页读取步骤缺少或顺序变化：{marker}")
        position = index
        checked += 1
    # 位置只在分支视图读取：全部记录不随位置变化，不能因为响应里的 branch 放弃结果。
    guard = read_all.find('if (view === "branch") {')
    if read_all.count("branchPageLeafOf(") != 1 or not guard < read_all.find("branchPageLeafOf(") < read_all.find("lastTurnCount = page.turnCount;"):
        raise ValueError("用量位置只应在分支视图分支内读取一次")
    checked += 1
    # 用量读取不为核对位置增加请求：只有分页回调里的一次读取。
    if read_all.count("readThreadUsage(") != 1:
        raise ValueError("用量逐页读取不得为核对位置增加请求")
    checked += 1
    # 内核：用量页的位置与其回合出自同一份条目，且在同一次持锁读取内算出。
    usage_start = session.find("def usage_page(")
    usage_end = session.find("result = summarize_usage(", usage_start)
    if usage_start < 0 or usage_end < 0:
        raise ValueError(f"{SESSION} 缺少用量分页或其收尾标记")
    usage_body = session[usage_start:usage_end]
    if not usage_body.find("with self._lock:") < usage_body.find("scope_entries = self._active_entries(entries) if branch else entries") \
            < usage_body.find(USAGE_KERNEL[0]) or usage_body.find("with self._lock:") < 0:
        raise ValueError("用量页的位置必须与回合在同一次持锁读取内由同一份条目算出")
    checked += 1
    checked += _check_page_fields(pages, branches)
    checked += _check_page_field_behaviors()
    return checked


def main() -> int:
    try:
        checked = check_branch_pagination()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"分支分页一致性核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"分支分页一致：{checked} 项页数统计、逐页位置核对、单次重读、重读触发、整理计划失效、"
        "旧列表提示、内核同源读取与分页字段码点校验（含 Node 行为对照）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
