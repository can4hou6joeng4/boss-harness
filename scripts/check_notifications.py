#!/usr/bin/env python3
"""核对桌面通知的内容、去重、保留与点击定位边界。

系统通知会在锁屏与通知中心留下副本，所以正文只能来自受限字段：审批通知给出
「待批准：工具名」与按 Unicode 码点截断的摘要，回合通知只给状态与时长，不携带
会话标题或正文。同一审批只提醒一次，
通知对象保留上限内并在关闭或失败后释放；同一 key 换成新对象时关闭旧卡片，
审批结算或内核断开时按 key 主动关闭，不留下无法定位的待批准卡片。徽标只接受 0–999 的整数。点击通知聚焦窗口，审批还要同时
具备会话与条目 id 才定位，避免打开错误位置。
"""

from __future__ import annotations

from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APPROVAL = "apps/desktop/src/main/approvalNotification.ts"
TURN = "apps/desktop/src/main/turnNotification.ts"
REGISTRY = "apps/desktop/src/main/notificationRegistry.ts"
BADGE = "apps/desktop/src/main/notificationBadge.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
SHARED = "packages/shared/src/index.ts"

APPROVAL_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const ID_LIMIT = 200;",
    "const TOOL_NAME_LIMIT = 120;",
    "const TITLE_LIMIT = 80;",
    "const BODY_LIMIT = 240;",
    "const SEEN_LIMIT = 200;",
    'const FALLBACK_BODY = "有操作等待你的批准，打开工作台查看。";',
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    'if (!notification || notification.method !== "approval/requested") return null;',
    "const trimmed = value.trim();",
    "return trimmed && codePointLength(trimmed) <= limit ? trimmed : null;",
    'const collapsed = value.replace(/\\s+/g, " ").trim();',
    "if (codePointLength(collapsed) <= limit) return collapsed;",
    "return `${sliceCodePoints(collapsed, limit - 1).trimEnd()}…`;",
    "const approvalId = exactText(record.approvalId, ID_LIMIT);",
    "const toolName = exactText(record.toolName, TOOL_NAME_LIMIT);",
    "if (!approvalId || !toolName) return null;",
    'const summary = typeof record.summary === "string" ? compact(record.summary, BODY_LIMIT) : "";',
    "const threadId = exactText(record.threadId, ID_LIMIT);",
    "const itemId = exactText(record.itemId, ID_LIMIT);",
    "title: compact(`待批准：${toolName}`, TITLE_LIMIT),",
    "body: summary || FALLBACK_BODY,",
    "...(threadId && itemId ? { threadId, itemId } : {}),",
    "if (seen.has(approvalId)) return false;",
    "seen.add(approvalId);",
    "while (seen.size > limit) {",
    "const oldest = seen.values().next().value;",
    "seen.delete(oldest);",
    "return true;",
)
TURN_FRAGMENTS = (
    "const ID_LIMIT = 200;",
    "const START_LIMIT = 200;",
    "export const TURN_NOTIFY_MIN_MS = 20_000;",
    'if (method !== "turn/started" && method !== "turn/completed") return null;',
    'const status = typeof record.status === "string" ? record.status.trim().slice(0, 32) : "";',
    'return { kind: method === "turn/started" ? "started" : "completed", threadId, turnId, ...(status ? { status } : {}) };',
    "starts.set(turnId, startedAt);",
    "const oldest = starts.keys().next().value;",
    "starts.delete(oldest);",
    'if (typeof startedAt !== "number" || typeof finishedAt !== "number") return null;',
    "if (!Number.isFinite(startedAt) || !Number.isFinite(finishedAt)) return null;",
    "return duration >= 0 ? duration : null;",
    'case "completed": return "回合已完成";',
    'case "interrupted": return "回合已中断";',
    'case "blocked": return "回合已暂停";',
    'case "error": return "回合出错";',
    'default: return "回合已结束";',
    "export const formatTurnDuration = formatDurationMs;",
    'if (!event || event.kind !== "completed") return null;',
    "if (duration === null || duration < TURN_NOTIFY_MIN_MS) return null;",
    "body: `运行 ${formatTurnDuration(duration)}，点击打开该会话查看详情。`,",
)
REGISTRY_FRAGMENTS = (
    "export const NOTIFICATION_RETENTION_LIMIT = 32;",
    'if (!Number.isSafeInteger(limit) || limit < 1) throw new Error("通知保留上限必须是正整数");',
    "private readonly byKey = new Map<string, RetainableNotification>();",
    "show(notification: RetainableNotification, key?: string): void {",
    "dismiss(key: string): boolean {",
    "dismissPrefix(prefix: string): number {",
    "notification.close?.();",
    "try { previous.close?.(); } catch {}",
    "this.#forget(previous);",
    "if (key && this.byKey.get(key) === notification) this.byKey.delete(key);",
    "this.retained.delete(notification);",
    "this.retained.add(notification);",
    "while (this.retained.size > this.limit) {",
    'notification.once("close", release);',
    'notification.once("failed", release);\n    try {\n      notification.show();\n    } catch (error) {',
    "release();\n      throw error;",
)
BADGE_FRAGMENTS = (
    "/** 应用图标徽标只接受 0–999 的整数；其它输入返回 null，调用方保持现有徽标不变。 */",
    "export const BADGE_COUNT_LIMIT = 999;",
    'if (typeof value !== "number" || !Number.isInteger(value)) return null;',
    "return value >= 0 && value <= BADGE_COUNT_LIMIT ? value : null;",
)
HARNESS_FRAGMENTS = (
    "if (startedAt === undefined || BrowserWindow.getFocusedWindow()) return;",
    "const content = turnNotificationContent(notification, startedAt);",
    "if (!content || !Notification.isSupported()) return;",
    "const native = new Notification({ title: content.title, body: content.body });",
    'native.on("click", () => {',
    "const target = revealWindow();",
    "if (target) sendThreadFocus(target, { threadId: event.threadId });",
    "notifications.show(native);",
    "if (BrowserWindow.getFocusedWindow()) return;",
    "const content = approvalNotificationContent(notification);",
    "if (!content || !rememberApproval(notifiedApprovals, content.approvalId)) return;",
    "if (!target || !content.threadId || !content.itemId) return;",
    "sendApprovalFocus(target, { threadId: content.threadId, itemId: content.itemId });",
    "const count = normalizeBadgeCount(value);",
    "if (count === null) return { applied: false };",
    "try { return { applied: app.setBadgeCount(count) }; } catch { return { applied: false }; }",
    "if (!Notification.isSupported()) return { sent: false, supported: false };",
    'const native = new Notification({ title: "Boss Harness", body: "系统通知可用：审批请求与较久回合结束会通过这里提醒。" });',
    "return { sent: true, supported: true };",
    "return { sent: false, supported: true };",
)


REGISTRY_DRIVER = """\
import { NotificationRegistry } from "./registry.ts";

class FakeNotification {
  shown = 0;
  closed = 0;
  failOnShow = false;
  private readonly handlers: Record<string, Array<() => void>> = {};
  show(): void {
    this.shown += 1;
    if (this.failOnShow) throw new Error("show failed");
  }
  close(): void {
    this.closed += 1;
    for (const listener of this.handlers.close ?? []) listener();
  }
  once(event: "close" | "failed", listener: () => void): void {
    (this.handlers[event] ??= []).push(listener);
  }
  emit(event: "close" | "failed"): void {
    for (const listener of this.handlers[event] ?? []) listener();
  }
}

const registry = new NotificationRegistry(8);
const first = new FakeNotification();
const second = new FakeNotification();
const turn = new FakeNotification();
registry.show(first, "approval:a");
registry.show(second, "approval:b");
registry.show(turn, "turn:t");
const out: Record<string, unknown> = { sizeBefore: registry.size };
out.dismissFirst = registry.dismiss("approval:a");
out.dismissAgain = registry.dismiss("approval:a");
out.closedAfterDismiss = [first.closed, second.closed, turn.closed];
out.dismissPrefix = registry.dismissPrefix("approval:");
out.closedAfterPrefix = [second.closed, turn.closed];
const third = new FakeNotification();
registry.show(third, "approval:c");
third.emit("close");
out.dismissAfterClose = registry.dismiss("approval:c");
out.sizeAfter = registry.size;
const oldCard = new FakeNotification();
const newCard = new FakeNotification();
registry.show(oldCard, "approval:replace");
registry.show(newCard, "approval:replace");
out.oldCardClosed = oldCard.closed;
out.newCardClosed = newCard.closed;
registry.show(newCard, "approval:replace");
out.sameCardClosed = newCard.closed;
out.replacedDismiss = registry.dismiss("approval:replace");

const bounded = new NotificationRegistry(2);
const evictedApproval = new FakeNotification();
const evictedTurn = new FakeNotification();
const remainingApproval = new FakeNotification();
const remainingTurn = new FakeNotification();
// Electron 的主动关闭可能没有 close 事件。
evictedApproval.close = () => { evictedApproval.closed += 1; };
bounded.show(evictedApproval, "approval:evicted");
bounded.show(evictedTurn);
bounded.show(remainingApproval, "approval:remaining");
bounded.show(remainingTurn);
out.evictionCloses = [evictedApproval.closed, evictedTurn.closed];
out.boundedSize = bounded.size;
out.dismissEvicted = bounded.dismiss("approval:evicted");
out.dismissRemaining = bounded.dismissPrefix("approval:");
out.closesAfterEviction = [evictedApproval.closed, remainingApproval.closed, remainingTurn.closed];

const failedRegistry = new NotificationRegistry(2);
const failedApproval = new FakeNotification();
failedApproval.failOnShow = true;
let failedApprovalThrew = false;
try { failedRegistry.show(failedApproval, "approval:failed"); } catch { failedApprovalThrew = true; }
out.failedApproval = {
  threw: failedApprovalThrew,
  size: failedRegistry.size,
  dismiss: failedRegistry.dismiss("approval:failed"),
  closed: failedApproval.closed,
};
const failedTurn = new FakeNotification();
failedTurn.failOnShow = true;
let failedTurnThrew = false;
try { failedRegistry.show(failedTurn); } catch { failedTurnThrew = true; }
out.failedTurn = { threw: failedTurnThrew, size: failedRegistry.size, closed: failedTurn.closed };
const recovered = new FakeNotification();
failedRegistry.show(recovered, "approval:failed");
out.recoveredSize = failedRegistry.size;
out.recoveredDismiss = failedRegistry.dismiss("approval:failed");
out.recoveredClosed = recovered.closed;
process.stdout.write(JSON.stringify(out) + "\\n", () => process.exit(0));
"""

APPROVAL_DRIVER = r"""
import { approvalNotificationContent, rememberApproval } from "./approvalNotification.ts";

const emoji = "😀";
const request = params => ({ method: "approval/requested", params });
const content = params => approvalNotificationContent(request(params));
const base = (over = {}) => ({
  approvalId: "approval-1", toolName: "boss_job", summary: "查看职位",
  threadId: "thread-1", itemId: "item-1", ...over,
});
const projected = value => value === null ? null : ({
  approvalId: value.approvalId,
  title: value.title,
  body: value.body,
  ...(value.threadId !== undefined ? { threadId: value.threadId } : {}),
  ...(value.itemId !== undefined ? { itemId: value.itemId } : {}),
});
const tool = value => projected(content(base({ toolName: value })));
const summary = value => projected(content(base({ summary: value }))).body;
const id = value => {
  const observed = content(base({ approvalId: value }));
  return observed ? observed.approvalId : null;
};
const boundary = value => {
  const observed = projected(content(base({ threadId: value, itemId: value })));
  return [observed?.threadId ?? null, observed?.itemId ?? null];
};
const seen = new Set();
const remembers = [
  rememberApproval(seen, "a"),
  rememberApproval(seen, "a"),
  rememberApproval(seen, "b"),
  rememberApproval(seen, "c"),
  [...seen],
];
const small = new Set();
rememberApproval(small, "a", 2);
rememberApproval(small, "b", 2);
rememberApproval(small, "c", 2);
const eviction = [...small];
const readded = [rememberApproval(small, "a", 2), [...small]];
const result = {
  rejects: [
    approvalNotificationContent(null),
    approvalNotificationContent({ method: "approval/decided", params: base() }),
    approvalNotificationContent(request(null)),
    approvalNotificationContent(request([])),
    content(base({ approvalId: "" })),
    content(base({ approvalId: "   " })),
    content(base({ approvalId: 42 })),
    content(base({ toolName: "" })),
    content(base({ toolName: "\t\n" })),
    content(base({ toolName: null })),
    content(base({ approvalId: "a".repeat(201) })),
    content(base({ approvalId: emoji.repeat(201) })),
    content(base({ toolName: "t".repeat(121) })),
    content(base({ toolName: emoji.repeat(121) })),
  ],
  basic: [
    projected(content(base())),
    projected(content(base({ summary: "" }))),
    projected(content(base({ summary: " \n\t " }))),
    projected(content(base({ summary: "  查看\n\t职位  详情 " }))),
    projected(content(base({ threadId: undefined, itemId: undefined }))),
    projected(content(base({ threadId: undefined }))),
    projected(content(base({ itemId: undefined }))),
    projected(content(base({ threadId: "   ", itemId: "item-1" }))),
    projected(content(base({ approvalId: "  approval-2  ", toolName: "  boss_job  " }))),
  ],
  titles: [
    tool("t".repeat(76)),
    tool("t".repeat(77)),
    tool(emoji.repeat(60)),
    tool(emoji.repeat(61)),
    tool(emoji.repeat(76)),
    tool(emoji.repeat(77)),
    tool(emoji.repeat(120)),
    tool("ab" + emoji.repeat(59)),
    tool("ab" + emoji.repeat(118)),
  ],
  bodies: [
    summary("s".repeat(240)),
    summary("s".repeat(241)),
    summary(emoji.repeat(120)),
    summary(emoji.repeat(240)),
    summary(emoji.repeat(241)),
    summary("ab" + emoji.repeat(239)),
    summary(emoji.repeat(239) + "ab"),
    summary("a".repeat(238) + " " + "b"),
    summary("a".repeat(239) + " b"),
    summary("a".repeat(238) + " b" + "c"),
  ],
  ids: [
    id(emoji.repeat(200)),
    id(emoji.repeat(201)),
    id("a" + emoji.repeat(199)),
    id("a" + emoji.repeat(200)),
    boundary(emoji.repeat(200)),
    boundary(emoji.repeat(201)),
  ],
  remembers,
  eviction,
  readded,
};
process.stdout.write(JSON.stringify(result));
"""

FALLBACK_BODY = "有操作等待你的批准，打开工作台查看。"
EMOJI = "😀"


def _approval_content(
    *,
    approval_id: str = "approval-1",
    title: str = "待批准：boss_job",
    body: str = "查看职位",
    thread_id: str | None = "thread-1",
    item_id: str | None = "item-1",
) -> dict:
    content = {"approvalId": approval_id, "title": title, "body": body}
    if thread_id is not None:
        content["threadId"] = thread_id
    if item_id is not None:
        content["itemId"] = item_id
    return content


EXPECTED_APPROVAL = {
    "rejects": [None] * 14,
    "basic": [
        _approval_content(),
        _approval_content(body=FALLBACK_BODY),
        _approval_content(body=FALLBACK_BODY),
        _approval_content(body="查看 职位 详情"),
        _approval_content(thread_id=None, item_id=None),
        _approval_content(thread_id=None, item_id=None),
        _approval_content(thread_id=None, item_id=None),
        _approval_content(thread_id=None, item_id=None),
        _approval_content(approval_id="approval-2"),
    ],
    "titles": [
        _approval_content(title="待批准：" + "t" * 76),
        _approval_content(title="待批准：" + "t" * 75 + "…"),
        _approval_content(title="待批准：" + EMOJI * 60),
        _approval_content(title="待批准：" + EMOJI * 61),
        _approval_content(title="待批准：" + EMOJI * 76),
        _approval_content(title="待批准：" + EMOJI * 75 + "…"),
        _approval_content(title="待批准：" + EMOJI * 75 + "…"),
        _approval_content(title="待批准：ab" + EMOJI * 59),
        _approval_content(title="待批准：ab" + EMOJI * 73 + "…"),
    ],
    "bodies": [
        "s" * 240,
        "s" * 239 + "…",
        EMOJI * 120,
        EMOJI * 240,
        EMOJI * 239 + "…",
        "ab" + EMOJI * 237 + "…",
        EMOJI * 239 + "…",
        "a" * 238 + " b",
        "a" * 239 + "…",
        "a" * 238 + "…",
    ],
    "ids": [
        EMOJI * 200,
        None,
        "a" + EMOJI * 199,
        None,
        [EMOJI * 200, EMOJI * 200],
        [None, None],
    ],
    "remembers": [True, False, True, True, ["a", "b", "c"]],
    "eviction": ["b", "c"],
    "readded": [True, ["c", "a"]],
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _check_approval_behavior() -> int:
    """用 Node 24 核对审批通知字段、标题、正文与去重边界。"""
    source = _read(APPROVAL)
    import_clause = 'from "@boss-harness/shared"'
    if import_clause not in source:
        raise ValueError(f"{APPROVAL} 缺少共享工具导入")
    with tempfile.TemporaryDirectory(prefix="boss-approval-") as folder:
        base = Path(folder)
        (base / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        (base / "approvalNotification.ts").write_text(
            source.replace(import_clause, 'from "./shared.ts"', 1), encoding="utf-8"
        )
        (base / "driver.ts").write_text(APPROVAL_DRIVER, encoding="utf-8")
        completed = subprocess.run(
            ["node", "driver.ts"], cwd=base, capture_output=True, text=True, timeout=30, check=False
        )
    if completed.returncode != 0:
        raise ValueError(f"审批通知行为探针失败：{completed.stderr.strip()}")
    try:
        actual = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"审批通知行为探针输出不是 JSON：{completed.stdout!r}") from error
    if not isinstance(actual, dict):
        raise ValueError("审批通知行为探针未返回对象")
    total = 0
    for key, expected in EXPECTED_APPROVAL.items():
        got = actual.get(key)
        if got != expected:
            raise ValueError(
                f"审批通知 {key} 不符：期望 {_brief(expected)}，实际 {_brief(got)}"
            )
        total += len(expected) if isinstance(expected, list) else 1
    return total


def _check_behavior() -> int:
    """用 Node 24 核对通知关闭、替换和满额淘汰。"""
    with tempfile.TemporaryDirectory(prefix="boss-notify-") as folder:
        base = Path(folder)
        (base / "registry.ts").write_text(_read(REGISTRY), encoding="utf-8")
        (base / "driver.ts").write_text(REGISTRY_DRIVER, encoding="utf-8")
        completed = subprocess.run(
            ["node", "driver.ts"], cwd=base, capture_output=True, text=True, timeout=30, check=False
        )
    if completed.returncode != 0:
        raise ValueError(f"通知保留器行为探针失败：{completed.stderr.strip()}")
    try:
        actual = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"通知保留器行为探针输出不是 JSON：{completed.stdout!r}") from error
    expected = {
        "sizeBefore": 3,
        "dismissFirst": True,
        "dismissAgain": False,
        "closedAfterDismiss": [1, 0, 0],
        "dismissPrefix": 1,
        "closedAfterPrefix": [1, 0],
        "dismissAfterClose": False,
        "sizeAfter": 1,
        "oldCardClosed": 1,
        "newCardClosed": 0,
        "sameCardClosed": 0,
        "replacedDismiss": True,
        "evictionCloses": [1, 0],
        "boundedSize": 2,
        "dismissEvicted": False,
        "dismissRemaining": 1,
        "closesAfterEviction": [1, 1, 0],
        "failedApproval": {"threw": True, "size": 0, "dismiss": False, "closed": 0},
        "failedTurn": {"threw": True, "size": 0, "closed": 0},
        "recoveredSize": 1,
        "recoveredDismiss": True,
        "recoveredClosed": 1,
    }
    failures = [f"{key} 期望 {expected[key]!r}，实际 {actual.get(key)!r}"
                for key in expected if actual.get(key) != expected[key]]
    if failures:
        raise ValueError("通知保留器行为不符：" + "；".join(failures))
    return 11


def check_notifications() -> int:
    approval = _read(APPROVAL)
    turn = _read(TURN)
    registry = _read(REGISTRY)
    badge = _read(BADGE)
    harness = _read(HARNESS)
    checked = 0
    checked += _expect(APPROVAL_FRAGMENTS, approval, APPROVAL)
    checked += _expect(TURN_FRAGMENTS, turn, TURN)
    checked += _expect(REGISTRY_FRAGMENTS, registry, REGISTRY)
    checked += _expect(BADGE_FRAGMENTS, badge, BADGE)
    checked += _expect(HARNESS_FRAGMENTS, harness, HARNESS)
    # 审批提醒：只接受审批请求，字段裁剪与回退顺序固定。
    checked += _ordered(
        (
            'if (!notification || notification.method !== "approval/requested") return null;',
            "const approvalId = exactText(record.approvalId, ID_LIMIT);",
            "const toolName = exactText(record.toolName, TOOL_NAME_LIMIT);",
            "if (!approvalId || !toolName) return null;",
            'const summary = typeof record.summary === "string" ? compact(record.summary, BODY_LIMIT) : "";',
            "title: compact(`待批准：${toolName}`, TITLE_LIMIT),",
            "body: summary || FALLBACK_BODY,",
        ),
        approval,
        APPROVAL,
    )
    # 回合提醒：先记录开始时间，结束只提醒运行足够久且窗口不在前台的回合。
    checked += _ordered(
        (
            "const startedAt = turnStartedAt.get(event.turnId);",
            "turnStartedAt.delete(event.turnId);",
            "if (startedAt === undefined || BrowserWindow.getFocusedWindow()) return;",
            "const content = turnNotificationContent(notification, startedAt);",
            "if (!content || !Notification.isSupported()) return;",
            'native.on("click", () => {\n      const target = revealWindow();\n      if (target) sendThreadFocus(target, { threadId: event.threadId });',
            "notifications.show(native);",
        ),
        harness,
        HARNESS,
    )
    # 审批提醒：前台不打扰、同一审批只提醒一次、两个定位 id 齐全才跳转。
    checked += _ordered(
        (
            "function notifyApproval(notification: JsonRpcNotification): void {",
            "if (BrowserWindow.getFocusedWindow()) return;",
            "const content = approvalNotificationContent(notification);",
            "if (!content || !rememberApproval(notifiedApprovals, content.approvalId)) return;",
            "if (!Notification.isSupported()) return;",
            'native.on("click", () => {\n      const target = revealWindow();\n      if (!target || !content.threadId || !content.itemId) return;',
            "sendApprovalFocus(target, { threadId: content.threadId, itemId: content.itemId });\n    });\n    notifications.show(native, `approval:${content.approvalId}`);",
            "function dismissApprovalNotification(notification: JsonRpcNotification): void {",
            'notifications.dismiss(`approval:${approvalId}`);',
            'if (notification.method === "harness/disconnected") notifications.dismissPrefix("approval:");',
        ),
        harness,
        HARNESS,
    )
    # 审批通知按 approvalId 登记，裁决后关闭；断开时批量撤销全部审批通知。
    checked += _ordered(
        (
            "function dismissApprovalNotification(notification: JsonRpcNotification): void {",
            'if (notification.method !== "approval/decided") return;',
            "const approvalId = (approval as Record<string, unknown>).approvalId;",
            'notifications.dismiss(`approval:${approvalId}`);',
        ),
        harness,
        HARNESS,
    )
    checked += _ordered(
        (
            "for (const window of windows) send(window, notification);",
            'if (notification.method === "harness/disconnected") notifications.dismissPrefix("approval:");',
            "notifyApproval(notification);",
            "notifyTurn(notification);",
            "dismissApprovalNotification(notification);",
        ),
        harness,
        HARNESS,
    )
    # 保留队列：重复显示重新排到最新，先注册释放监听再显示。
    checked += _ordered(
        (
            "this.retained.delete(notification);",
            "this.retained.add(notification);",
            "while (this.retained.size > this.limit) {",
            'notification.once("close", release);',
            'notification.once("failed", release);',
            "notification.show();",
        ),
        registry,
        REGISTRY,
    )
    # 同一 key 换对象时先清掉旧引用与旧 key、关闭旧卡片，再登记新卡片。
    checked += _ordered(
        (
            "const previous = this.byKey.get(key);",
            "if (previous && previous !== notification) {",
            "this.retained.delete(previous);",
            "this.#forget(previous);",
            "try { previous.close?.(); } catch {}",
            "this.byKey.set(key, notification);",
        ),
        registry,
        REGISTRY,
    )
    # 反向断言：通知正文不得拼接会话标题、正文或记录参数。
    for label, text in ((APPROVAL, approval), (TURN, turn)):
        for forbidden in ("threadTitle", "record.title", "record.preview", "record.summary &&"):
            if forbidden in text:
                raise ValueError(f"{label} 的通知内容不得携带 {forbidden}")
    for forbidden in ("safeSlice", ".length"):
        if forbidden in approval:
            raise ValueError(f"{APPROVAL} 不得用 {forbidden} 按 UTF-16 码元判断上限或截断")
    if "content.threadId" in turn:
        raise ValueError(f"{TURN} 的通知内容不得携带会话定位字段")
    return checked + _check_approval_behavior() + _check_behavior() + 1


def main() -> int:
    try:
        checked = check_notifications()
    except ValueError as error:
        print(f"桌面通知边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"桌面通知边界一致：{checked} 项内容、去重与点击防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
