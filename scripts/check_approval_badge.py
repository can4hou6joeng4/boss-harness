#!/usr/bin/env python3
"""核对待审批列表校验、徽标计数、到期文案与分组。

`pendingApprovals.ts` 校验 `approval/list`：外层不可读或截断标记类型错误时抛错，
单条缺关键字段、到期时间不可读或 approvalId 重复时丢弃；持久计数任一项非法时
整体丢弃，未截断时计数与可见条目必须一致，偏大按「至少」处理。到期时间低于
`1e12` 按 Unix 秒换算为毫秒；倒计时区分已过期、即将过期、分钟与小时；徽标超过
9 条显示 `9+`，截断文案使用「至少」；键盘索引在条目间循环；通知点击目标与按
会话分组只接受可定位的字段。字段与计数键在去掉首尾空白后按 Unicode 码点限长，
与内核 Python `len()` 一致。这里在临时目录改写共享包导入，用 Node 直接加载
真实模块逐项核对。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PENDING = "apps/desktop/src/renderer/src/data/pendingApprovals.ts"
SHARED = "packages/shared/src/index.ts"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

PENDING_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const FIELD_LIMIT = 200;",
    "const SUMMARY_LIMIT = 400;",
    "const DIGEST_LIMIT = 128;",
    'if (typeof value !== "string") return null;',
    "return trimmed && codePointLength(trimmed) <= limit ? trimmed : null;",
    "function optionalText(value: unknown, limit: number): string | undefined {",
    "if (!approvalId || !threadId || !itemId || !toolName) return null;",
    "if (deadline === undefined) return null;",
    'summary: summary ?? "",',
    'paramsDigest: paramsDigest ?? "",',
    "count: list.total ?? list.approvals.length,",
    "truncated: list.truncated && list.total === undefined,",
    "counts: list.threadCounts ?? countPendingApprovalsByThread(list.approvals),",
    "function threadCountsOf(value: unknown, approvals: readonly PendingApproval[], truncated: boolean): ThreadCountsRead {",
    "const visible: Record<string, number> = Object.create(null) as Record<string, number>;",
    'if (!Number.isSafeInteger(total + count)) return "invalid";',
    'if (total < approvals.length) return "invalid";',
    'if (!Object.prototype.hasOwnProperty.call(counts, threadId)) return "invalid";',
    'if (recorded === undefined || recorded < count) return "invalid";',
    'if (!truncated && recorded !== count) return "incomplete";',
    'if (!truncated) return total === approvals.length ? { counts, total } : "incomplete";',
    "export function mapPendingApprovals(value: unknown, limit = 100): PendingApprovalList {",
    'throw new Error("内核审批列表无法识别");',
    'if (truncated !== undefined && typeof truncated !== "boolean") {',
    "if (!approval || seen.has(approval.approvalId)) continue;",
    "if (approvals.length >= limit) break;",
    "const result: PendingApprovalList = { approvals, truncated: truncated === true };",
    "result.truncated = true;",
    "result.threadCounts = threadCounts.counts;",
    "const APPROVAL_DEADLINE_MS_THRESHOLD = 1e12;",
    "return value > 0 && value < APPROVAL_DEADLINE_MS_THRESHOLD ? value * MILLISECONDS_PER_SECOND : value;",
    'export function approvalUrgency(deadline: number, now = Date.now()): "expired" | "soon" | "normal" | "unknown" {',
    'if (remaining <= 0) return "expired";',
    'return remaining < APPROVAL_SOON_MS ? "soon" : "normal";',
    'if (remaining < MINUTE) return "即将过期";',
    "if (remaining < HOUR) return `${Math.ceil(remaining / MINUTE)} 分钟后过期`;",
    'return count > 9 ? "9+" : String(Math.floor(count));',
    "return truncated ? `至少 ${visible} 项待审批` : `${visible} 项待审批`;",
    "export function approvalBellLabel(count: number, truncated = false, stale = false): string {",
    'if (stale) return badge ? `通知 · ${badge}（刷新失败，数量可能已过期）` : "通知 · 刷新失败，数量可能已过期";',
    'return badge ? `通知 · ${badge}` : "通知";',
    'return method === "approval/requested" || method === "approval/decided";',
    "return (current + delta + count) % count;",
    "export function groupPendingApprovals(approvals: PendingApproval[]): PendingApprovalGroup[] {",
)

SIDEBAR_FRAGMENTS = (
    'import { approvalBadgeLabel, approvalBadgeText, approvalBellLabel } from "../data/pendingApprovals";',
    "/** 最近一次待审批读取失败；铃铛标题据此说明数量可能过期。 */ approvalReadFailed?: boolean;",
    "const approvalTitle = approvalBellLabel(props.pendingApprovals ?? 0, props.pendingApprovalsTruncated === true, props.approvalReadFailed === true);",
    "aria-label={approvalTitle} title={approvalTitle}",
)

SHELL_FRAGMENTS = (
    "const [approvalReadFailed, setApprovalReadFailed] = useState(false);",
    "setApprovalCounts({}); setApprovalReadFailed(false);",
    "setApprovalCounts(badge.counts);\n        setApprovalReadFailed(false);",
    "if (!disposed) setApprovalReadFailed(true);",
    "approvalReadFailed={approvalReadFailed}",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const {
  mapPendingApprovals, approvalBadgeState, approvalDeadlineMs, approvalUrgency,
  approvalRemainingText, approvalBadgeText, approvalBadgeLabel, approvalBellLabel, isApprovalCountEvent,
  nextApprovalIndex, readApprovalFocus, countPendingApprovalsByThread, groupPendingApprovals,
  APPROVAL_SOON_MS,
} = await import(pathToFileURL(process.argv[1]).href);
const approval = (over = {}) => ({ approvalId: "a1", threadId: "t1", itemId: "i1", toolName: "boss_hr_greet", deadline: 1700000000, ...over });
const thrown = (fn) => { try { fn(); return "no-throw"; } catch (error) { return error.message; } };
const now = 1_000_000;
const cp = (value) => [...value].length;
const styles = (length) => ({
  ascii: "a".repeat(length),
  emoji: "😀".repeat(length),
  mixed: "😀".repeat(Math.floor(length / 2)) + "a".repeat(length - Math.floor(length / 2)),
});
const results = {
  map: [
    [
      thrown(() => mapPendingApprovals(null)),
      thrown(() => mapPendingApprovals({})),
      thrown(() => mapPendingApprovals({ approvals: {} })),
      thrown(() => mapPendingApprovals([])),
    ],
    [
      thrown(() => mapPendingApprovals({ approvals: [], truncated: "yes" })),
      thrown(() => mapPendingApprovals({ approvals: [], truncated: 1 })),
    ],
    (() => {
      const mapped = mapPendingApprovals({ approvals: [{
        approvalId: " a1 ", threadId: " t1 ", itemId: " i1 ", toolName: " boss_hr_greet ",
        deadline: 1700000000, summary: " s ", paramsDigest: " d ", turnId: " u ",
      }] });
      return [mapped.approvals[0], mapped.truncated, mapped.total === undefined, mapped.threadCounts === undefined];
    })(),
    (() => {
      const mapped = mapPendingApprovals({ approvals: [
        approval(),
        approval({ approvalId: "" }),
        approval({ toolName: " " }),
        null,
        "x",
        42,
        approval({ deadline: "soon" }),
        approval({ summary: "x".repeat(401), paramsDigest: "d".repeat(129), turnId: "u".repeat(201) }),
      ] });
      return [mapped.approvals.length, mapped.approvals[0].summary, mapped.approvals[0].paramsDigest, "turnId" in mapped.approvals[0]];
    })(),
    mapPendingApprovals({ approvals: [approval(), approval(), approval({ approvalId: "a2" })] }).approvals.map(item => item.approvalId),
    (() => {
      const mapped = mapPendingApprovals({ approvals: [
        approval(), approval({ approvalId: "a2" }), approval({ approvalId: "a3" }),
        approval({ approvalId: "a4" }), approval({ approvalId: "a5" }),
      ] }, 3);
      return [mapped.approvals.map(item => item.approvalId), mapped.truncated];
    })(),
    (() => {
      const list = mapPendingApprovals({ approvals: [approval(), approval({ approvalId: "a2", threadId: "t2" })], threadCounts: { t1: 1, t2: 1 } });
      return [list.truncated, list.total, list.threadCounts];
    })(),
    (() => {
      const list = mapPendingApprovals({ approvals: [approval(), approval({ approvalId: "a2" })], threadCounts: { t1: 1 } });
      return [list.threadCounts === undefined, list.total === undefined, list.truncated];
    })(),
    (() => {
      const list = mapPendingApprovals({ approvals: [approval()], threadCounts: { t1: 2 } });
      return [list.truncated, list.threadCounts === undefined, list.total === undefined];
    })(),
    (() => {
      const list = mapPendingApprovals({ approvals: [approval()], truncated: true, threadCounts: { t1: 5 } });
      return [list.truncated, list.total, list.threadCounts, list.approvals.length];
    })(),
    [
      mapPendingApprovals({ approvals: [], threadCounts: { "": 1 } }),
      mapPendingApprovals({ approvals: [], threadCounts: { t1: 1.5 } }),
      mapPendingApprovals({ approvals: [], threadCounts: { t1: -1 } }),
      mapPendingApprovals({ approvals: [], threadCounts: [] }),
    ].map(list => [list.threadCounts === undefined, list.total === undefined]),
    (() => {
      const list = mapPendingApprovals({ approvals: [approval()] });
      return [list.threadCounts === undefined, approvalBadgeState(list)];
    })(),
  ],
  badge: [
    approvalBadgeState({ approvals: [approval(), approval({ approvalId: "a2" })], truncated: true, total: 7, threadCounts: { t1: 2 } }),
    approvalBadgeState({ approvals: [approval(), approval({ approvalId: "a2" })], truncated: true }),
    approvalBadgeState({ approvals: [approval(), approval({ approvalId: "a2" })], truncated: false }),
  ],
  deadline: [
    approvalDeadlineMs(1700000000),
    approvalDeadlineMs(1700000000000),
    approvalDeadlineMs(0),
    approvalDeadlineMs(-5),
    approvalDeadlineMs(1e12),
    approvalDeadlineMs("1"),
    approvalDeadlineMs(Number.NaN),
    approvalDeadlineMs(Number.POSITIVE_INFINITY),
  ],
  urgency: [
    approvalUrgency(now - 1, now),
    approvalUrgency(now, now),
    approvalUrgency(now + 1, now),
    approvalUrgency(now + APPROVAL_SOON_MS - 1, now),
    approvalUrgency(now + APPROVAL_SOON_MS, now),
    approvalUrgency(Number.NaN, now),
    approvalUrgency(now, Number.NaN),
    approvalUrgency(Number.POSITIVE_INFINITY, now),
  ],
  remaining: [
    approvalRemainingText(now - 1, now),
    approvalRemainingText(now, now),
    approvalRemainingText(now + 1, now),
    approvalRemainingText(now + 59_999, now),
    approvalRemainingText(now + 60_000, now),
    approvalRemainingText(now + 3_600_000, now),
    approvalRemainingText(now + 3_600_001, now),
    approvalRemainingText(Number.NaN, now),
    approvalRemainingText(now, Number.NaN),
  ],
  text: [
    [0, 1.9, 9, 10, Number.POSITIVE_INFINITY, "3"].map(approvalBadgeText),
    [approvalBadgeLabel(1, false), approvalBadgeLabel(1, true), approvalBadgeLabel(2.7, false), approvalBadgeLabel(0, false), approvalBadgeLabel(-1, true)],
    ["approval/requested", "approval/decided", "approval/list", "turn/started", null].map(isApprovalCountEvent),
    [
      approvalBellLabel(0, false, false),
      approvalBellLabel(3, false, false),
      approvalBellLabel(3, true, false),
      approvalBellLabel(0, false, true),
      approvalBellLabel(3, true, true),
      approvalBellLabel(2.7, false, true),
      approvalBellLabel(-1, true, true),
    ],
  ],
  index: [
    nextApprovalIndex(0, 0, 1),
    nextApprovalIndex(-1, 5, 1),
    nextApprovalIndex(-1, 5, -1),
    nextApprovalIndex(5, 5, 1),
    nextApprovalIndex(5, 5, -1),
    nextApprovalIndex(2, 5, 1),
    nextApprovalIndex(0, 5, -1),
    nextApprovalIndex(4, 5, 1),
    nextApprovalIndex(3, 4, -5),
    nextApprovalIndex(0, 5, 7),
  ],
  focus: [
    [null, {}, { threadId: " " }, { threadId: "t", itemId: "" }].map(readApprovalFocus),
    readApprovalFocus({ threadId: " t1 ", itemId: " i1 " }),
    readApprovalFocus({ threadId: "x".repeat(201), itemId: "i1" }),
  ],
  counts: (() => {
    const counts = countPendingApprovalsByThread([approval(), approval({ approvalId: "a2" }), approval({ approvalId: "a3", threadId: "t2" })]);
    const special = countPendingApprovalsByThread([approval({ threadId: "__proto__" })]);
    return [counts, Object.getPrototypeOf(counts), Object.keys(special), special["__proto__"], ({}).polluted === undefined];
  })(),
  group: (() => {
    const groups = groupPendingApprovals([
      approval({ approvalId: "b1", threadId: "t2" }),
      approval({ approvalId: "a1", threadId: "t1" }),
      approval({ approvalId: "b2", threadId: "t2" }),
    ]);
    return groups.map(item => [item.threadId, item.approvals.map(entry => entry.approvalId)]);
  })(),
  unicode: [
    (() => {
      const emoji128 = styles(128).emoji;
      const mapped = mapPendingApprovals({
        approvals: [approval({
          approvalId: emoji128, threadId: emoji128, itemId: emoji128, toolName: emoji128,
          turnId: emoji128, summary: emoji128, paramsDigest: emoji128,
        })],
        threadCounts: { [emoji128]: 1 },
        truncated: false,
      });
      const focus = readApprovalFocus({ threadId: emoji128, itemId: emoji128 });
      const item = mapped.approvals[0];
      return [
        mapped.approvals.length, mapped.truncated, mapped.total, mapped.threadCounts?.[emoji128],
        item?.approvalId === emoji128, item?.threadId === emoji128, item?.itemId === emoji128,
        item?.toolName === emoji128, item?.turnId === emoji128, item?.summary === emoji128,
        item?.paramsDigest === emoji128, cp(item?.itemId ?? ""), item?.itemId.length,
        focus?.threadId === emoji128, focus?.itemId === emoji128,
      ];
    })(),
    (() => {
      const failures = [];
      for (const field of ["approvalId", "threadId", "itemId", "toolName"]) {
        for (const [kind, make] of Object.entries(styles)) {
          for (const length of [128, 200]) {
            const value = make(length);
            const mapped = mapPendingApprovals({ approvals: [approval({ [field]: ` ${value} ` })] });
            const item = mapped.approvals[0];
            if (mapped.approvals.length !== 1 || item[field] !== value || cp(item[field]) !== length) {
              failures.push(`${field}:${kind}:${length}`);
            }
          }
          const over = mapPendingApprovals({ approvals: [approval({ [field]: make(201) })] });
          if (over.approvals.length !== 0) failures.push(`${field}:${kind}:201`);
        }
      }
      return [failures, styles(128).emoji.length, styles(200).emoji.length, styles(200).mixed.length];
    })(),
    (() => {
      const read = (field, value) => {
        const mapped = mapPendingApprovals({ approvals: [approval({ [field]: value })] });
        return mapped.approvals[0]?.[field];
      };
      const failures = [];
      for (const [kind, make] of Object.entries(styles)) {
        const turn = make(200);
        if (read("turnId", ` ${turn} `) !== turn) failures.push(`turnId:${kind}:200`);
        if (read("turnId", make(201)) !== undefined) failures.push(`turnId:${kind}:201`);
        const summary = make(400);
        if (read("summary", ` ${summary} `) !== summary) failures.push(`summary:${kind}:400`);
        if (read("summary", make(401)) !== "") failures.push(`summary:${kind}:401`);
        const digest = make(128);
        if (read("paramsDigest", ` ${digest} `) !== digest) failures.push(`paramsDigest:${kind}:128`);
        if (read("paramsDigest", make(129)) !== "") failures.push(`paramsDigest:${kind}:129`);
      }
      return failures;
    })(),
    (() => {
      const failures = [];
      for (const [kind, make] of Object.entries(styles)) {
        for (const length of [128, 200]) {
          const key = make(length);
          const mapped = mapPendingApprovals({ approvals: [], truncated: true, threadCounts: { [key]: 1 } });
          if (mapped.total !== 1 || mapped.threadCounts?.[key] !== 1) failures.push(`${kind}:${length}`);
        }
        const over = make(201);
        const mapped = mapPendingApprovals({ approvals: [], truncated: true, threadCounts: { [over]: 1 } });
        if (mapped.threadCounts !== undefined || mapped.total !== undefined) failures.push(`${kind}:201`);
      }
      return failures;
    })(),
    (() => {
      const failures = [];
      for (const [kind, make] of Object.entries(styles)) {
        for (const length of [128, 200]) {
          const value = make(length);
          const focus = readApprovalFocus({ threadId: value, itemId: ` ${value} ` });
          if (!focus || focus.threadId !== value || focus.itemId !== value) failures.push(`${kind}:${length}`);
        }
        if (readApprovalFocus({ threadId: make(201), itemId: "i1" }) !== null) failures.push(`${kind}:201`);
      }
      return failures;
    })(),
  ],
};
process.stdout.write(JSON.stringify(results));
"""

SENTINEL = "内核审批列表无法识别"
EXPECTED_MAP = (
    [SENTINEL, SENTINEL, SENTINEL, SENTINEL],
    [SENTINEL, SENTINEL],
    [
        {
            "approvalId": "a1", "threadId": "t1", "itemId": "i1", "toolName": "boss_hr_greet",
            "deadline": 1700000000000, "summary": "s", "paramsDigest": "d", "turnId": "u",
        },
        False,
        True,
        True,
    ],
    [1, "", "", False],
    ["a1", "a2"],
    [["a1", "a2", "a3"], False],
    [False, 2, {"t1": 1, "t2": 1}],
    [True, True, False],
    [True, True, True],
    [True, 5, {"t1": 5}, 1],
    [[True, True], [True, True], [True, True], [True, True]],
    [True, {"count": 1, "truncated": False, "counts": {"t1": 1}}],
)
EXPECTED_BADGE = (
    {"count": 7, "truncated": False, "counts": {"t1": 2}},
    {"count": 2, "truncated": True, "counts": {"t1": 2}},
    {"count": 2, "truncated": False, "counts": {"t1": 2}},
)
EXPECTED_DEADLINE = (1700000000000, 1700000000000, 0, -5, 1e12, None, None, None)
EXPECTED_URGENCY = ("expired", "expired", "soon", "soon", "normal", "unknown", "unknown", "unknown")
EXPECTED_REMAINING = (
    "已过期", "已过期", "即将过期", "即将过期", "1 分钟后过期",
    "1 小时后过期", "2 小时后过期", "到期时间未知", "到期时间未知",
)
EXPECTED_TEXT = (
    [None, "1", "9", "9+", None, None],
    ["1 项待审批", "至少 1 项待审批", "2 项待审批", None, None],
    [True, True, False, False, False],
    [
        "通知",
        "通知 · 3 项待审批",
        "通知 · 至少 3 项待审批",
        "通知 · 刷新失败，数量可能已过期",
        "通知 · 至少 3 项待审批（刷新失败，数量可能已过期）",
        "通知 · 2 项待审批（刷新失败，数量可能已过期）",
        "通知 · 刷新失败，数量可能已过期",
    ],
)
EXPECTED_INDEX = (-1, 0, 4, 0, 4, 3, 4, 0, 2, 2)
EXPECTED_FOCUS = (
    [None, None, None, None],
    {"threadId": "t1", "itemId": "i1"},
    None,
)
EXPECTED_COUNTS = (
    {"t1": 2, "t2": 1},
    None,
    ["__proto__"],
    1,
    True,
)
EXPECTED_GROUP = (["t2", ["b1", "b2"]], ["t1", ["a1"]])
EXPECTED_UNICODE = (
    [1, False, 1, 1, True, True, True, True, True, True, True, 128, 256, True, True],
    [[], 256, 400, 300],
    [],
    [],
    [],
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "pendingApprovals.ts"
        target.write_text(
            _read(PENDING).replace('from "@boss-harness/shared"', f'from "{(ROOT / SHARED).as_uri()}"'),
            encoding="utf-8",
        )
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 待审批试算失败，请核对 Node.js 24+ 与 pendingApprovals.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的待审批结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回待审批矩阵")
    for key in ("map", "badge", "deadline", "urgency", "remaining", "text", "index", "focus", "counts", "group", "unicode"):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"待审批{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"待审批{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _check_behaviors() -> int:
    payload = _node_matrix()
    checked = 0
    checked += _compare(payload["map"], EXPECTED_MAP, "映射")
    checked += _compare(payload["badge"], EXPECTED_BADGE, "徽标")
    checked += _compare(payload["deadline"], EXPECTED_DEADLINE, "到期")
    checked += _compare(payload["urgency"], EXPECTED_URGENCY, "紧急度")
    checked += _compare(payload["remaining"], EXPECTED_REMAINING, "倒计时")
    checked += _compare(payload["text"], EXPECTED_TEXT, "文案")
    checked += _compare(payload["index"], EXPECTED_INDEX, "索引")
    checked += _compare(payload["focus"], EXPECTED_FOCUS, "焦点")
    checked += _compare(payload["counts"], EXPECTED_COUNTS, "计数")
    checked += _compare(payload["group"], EXPECTED_GROUP, "分组")
    checked += _compare(payload["unicode"], EXPECTED_UNICODE, "码点边界")
    return checked


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_approval_badge.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_approval_badge.py")
    if "共 57 项结构、69 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_approval_badge.py 检查 57 项结构、69 项行为")
    return 2


def check_pending_approvals() -> tuple[int, int]:
    pending = _read(PENDING)
    structure = _expect(PENDING_FRAGMENTS, pending, PENDING)
    if "trimmed.length" in pending:
        raise ValueError(f"{PENDING} 的字段上限必须按 Unicode 码点，不能按 UTF-16 码元")
    if pending.count("codePointLength(") != 1:
        raise ValueError(f"{PENDING} 必须在 text() 中恰好调用一次 codePointLength")
    structure += 2
    sidebar = _read(SIDEBAR)
    structure += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    shell = _read(SHELL)
    structure += _expect(SHELL_FRAGMENTS, shell, SHELL)
    # 反向断言：铃铛标题必须统一由 approvalBellLabel 生成，不能回到不说明过期的旧文案。
    if "通知（${approvalLabel}）" in sidebar:
        raise ValueError(f"{SIDEBAR} 的铃铛标题必须说明读取失败时数量可能过期")
    structure += 1
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_pending_approvals()
    except (OSError, ValueError) as error:
        print(f"待审批规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"待审批规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
