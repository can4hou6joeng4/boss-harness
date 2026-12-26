#!/usr/bin/env python3
"""核对通知弹窗的后台刷新提示与键盘焦点。

通知弹窗首次读取成功后，定时器、窗口聚焦、页面重新可见与审批事件会静默重读列表。读取失败时不能
用错误页替换已有列表，但也不能完全静默：这里固定保留列表、提示可能过期、刷新成功
清除提示的状态与顺序，并用 Node 直接加载真实 `notificationRefresh.ts` 核对文案归一化。

列表重建时被聚焦的审批项可能消失：固定首次就绪的默认聚焦、刷新前的位置记录与
移除后的恢复顺序，并用 Node 加载 `notificationListFocus.ts` 覆盖保留、移除与回退用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/notificationRefresh.ts"
FOCUS = "apps/desktop/src/renderer/src/data/notificationListFocus.ts"
ANNOUNCE = "apps/desktop/src/renderer/src/data/notificationAnnouncement.ts"
SHARED = "packages/shared/src/index.ts"
DIALOG = "apps/desktop/src/renderer/src/components/NotificationsDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/notifications-dialog.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

TARGET_FRAGMENTS = (
    "export function staleRefreshNotice(reason: string): string {",
    'const detail = reason.trim().replace(/[。.!！?？]+$/, "");',
    "? `刷新失败：${detail}。列表可能已过期，请重试。`",
    ': "刷新失败。列表可能已过期，请重试。";',
)

ANNOUNCE_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "export function pendingAnnouncement(count: number, total?: number, truncated = false): string {",
    "const pending = Math.max(count, total ?? 0);",
    'if (pending <= 0) return "目前没有新通知";',
    'return `${formatCount(pending)} 项等待你确认${truncated ? "（仍有其他项未显示）" : ""}`;',
)

FOCUS_FRAGMENTS = (
    "export function notificationFocusAfterRefresh(",
    "previous: readonly string[],",
    "current: readonly string[],",
    "focused: string | undefined,",
    "if (focused && current.includes(focused)) return focused;",
    "for (let i = index + 1; i < previous.length; i += 1) {",
    "for (let i = index - 1; i >= 0; i -= 1) {",
    "return current[0];",
)

DIALOG_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'import { staleRefreshNotice } from "../data/notificationRefresh";',
    'import { formatLocalClock } from "../data/timeFormat";',
    '{formatCount(state.total ?? state.approvals.length)} 项等待你确认{state.truncated ? "（仍有其他项未显示）" : ""} · ↑ ↓ 选择 · {formatLocalClock(new Date(state.updatedAt))} 更新',
    'const [refreshNotice, setRefreshNotice] = useState("");',
    "const readyNow = useRef(false);",
    "updatedAt: number }",
    "const now = Date.now();",
    "{formatLocalClock(new Date(state.updatedAt))} 更新",
    '<button className="secondary-button" onClick={retry}>刷新</button>',
    'readyNow.current = false;\n    setRefreshNotice("");\n    setState({ status: "loading" });',
    'readyNow.current = true;\n        setRefreshNotice("");',
    "const message = harnessErrorText(cause);",
    "if (readyNow.current) setRefreshNotice(staleRefreshNotice(message));",
    'else setState({ status: "error", message });',
    '{!preview && state.status === "ready" && refreshNotice && <div className="notification-refresh-stale">',
    '<span role="status">{refreshNotice}</span>',
    '<button className="secondary-button" onClick={retry}>重试</button>',
    'import { notificationFocusAfterRefresh } from "../data/notificationListFocus";',
    "const listRef = useRef<HTMLDivElement>(null);",
    "const rowIds = useRef<string[]>([]);",
    "const focusedBeforeRefresh = useRef<string | undefined>(undefined);",
    "const initialFocusDone = useRef(false);",
    "focusedBeforeRefresh.current = active instanceof HTMLElement",
    'rowIds.current = [...(listRef.current?.querySelectorAll<HTMLButtonElement>(".notification-row:not(:disabled)") ?? [])]',
    "if (active === document.body || active === dialog || activeHeading) {",
    "if (focused === undefined) { rowIds.current = ids; return; }",
    "const target = notificationFocusAfterRefresh(rowIds.current, ids, focused);",
    "if (target) rows.find(row => row.dataset.approvalId === target)?.focus();",
    "else dialog?.focus();",
    "<div ref={listRef} onKeyDown={onListKeyDown}>",
    "data-approval-id={approval.approvalId}",
    'import { pendingAnnouncement } from "../data/notificationAnnouncement";',
    '{!preview && <span className="visually-hidden" role="status">',
    '{state.status === "ready" ? pendingAnnouncement(state.approvals.length, state.total, state.truncated) : ""}',
    "const restoreAfterReload = useRef(false);",
    "restoreAfterReload.current = true;",
    "if (!restoreAfterReload.current) return;",
    "const focusAfterReload = () => {",
    "if (restoreAfterReload.current) { rowIds.current = ids; focusAfterReload(); return; }",
    'querySelector<HTMLButtonElement>(".notification-empty button")?.focus();',
    "if (rows.length) rows[0]?.focus();",
    "restoreAfterReload.current = false;",
    'import { shouldRefreshOnVisibility } from "../data/visibilityRefresh";',
    "const refreshIfVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) refreshView(); };",
    "const timer = window.setInterval(refreshIfVisible, 15_000);",
    'document.addEventListener("visibilitychange", refreshIfVisible);',
    'document.removeEventListener("visibilitychange", refreshIfVisible);',
)

STYLE_FRAGMENTS = (
    ".notifications-surface .notification-refresh-stale {",
    "color: var(--cpui-warning);",
)

DIALOG_ORDER = (
    # 进入加载态前先清掉旧提示并标记当前没有可保留的列表。
    'readyNow.current = false;\n    setRefreshNotice("");\n    setState({ status: "loading" });',
    # 成功读取先记录键盘位置与可点击条目顺序，再恢复列表标记、清除提示并写入新列表。
    'const now = Date.now();\n        readyNow.current = true;\n        setRefreshNotice("");\n        // 刷新会重建列表：先记录当前键盘位置与可点击条目顺序，焦点丢失时按原位置恢复。\n        const active = document.activeElement;\n        focusedBeforeRefresh.current = active instanceof HTMLElement\n'
    '          ? active.closest<HTMLElement>(".notification-row")?.dataset.approvalId\n'
    "          : undefined;\n"
    '        rowIds.current = [...(listRef.current?.querySelectorAll<HTMLButtonElement>(".notification-row:not(:disabled)") ?? [])]\n'
    '          .map(row => row.dataset.approvalId ?? "")\n'
    "          .filter(Boolean);\n"
    "        // `now` 还负责到期倒计时，会随每次刷新推进；`updatedAt` 只在成功读取时更新。\n"
    '        setState({ status: "ready", approvals: result.approvals, truncated: result.truncated, total: result.total, now, updatedAt: now });',
    # 失败时已有列表走提示，只有首次读取失败才进入完整错误态。
    "const message = harnessErrorText(cause);\n"
    "        // 后台刷新失败保留已有列表并提示可能过期；首次读取失败才展示完整错误与重试。\n"
    "        if (readyNow.current) setRefreshNotice(staleRefreshNotice(message));\n"
    '        else setState({ status: "error", message });',
    # 原条目被移除时先试算目标，再按结果聚焦对应条目；列表为空回到弹窗根。
    "const target = notificationFocusAfterRefresh(rowIds.current, ids, focused);\n"
    "    rowIds.current = ids;\n"
    "    if (target) rows.find(row => row.dataset.approvalId === target)?.focus();\n"
    "    else dialog?.focus();",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { staleRefreshNotice } = await import(pathToFileURL(process.argv[1]).href);
const { notificationFocusAfterRefresh } = await import(pathToFileURL(process.argv[2]).href);
const { pendingAnnouncement } = await import(pathToFileURL(process.argv[3]).href);
process.stdout.write(JSON.stringify({
  refresh: [
    staleRefreshNotice("无法读取本地内核响应"),
    staleRefreshNotice("  连接中断  "),
    staleRefreshNotice("连接中断。"),
    staleRefreshNotice("读取失败！  "),
    staleRefreshNotice("超时？?"),
    staleRefreshNotice(""),
    staleRefreshNotice("   "),
  ],
  focus: [
    notificationFocusAfterRefresh(["a", "b", "c"], ["a", "b", "c"], "b"),
    notificationFocusAfterRefresh(["a", "b", "c"], ["a", "c"], "b"),
    notificationFocusAfterRefresh(["a", "b", "c"], ["a", "b"], "c"),
    notificationFocusAfterRefresh(["a", "b", "c"], ["b", "c"], "a"),
    notificationFocusAfterRefresh(["a", "b", "c"], ["x", "y"], "b"),
    notificationFocusAfterRefresh(["a", "b", "c"], ["c"], "a"),
    notificationFocusAfterRefresh(["a", "b"], [], "a"),
    notificationFocusAfterRefresh([], ["a", "b"], undefined),
    notificationFocusAfterRefresh([], [], undefined),
    notificationFocusAfterRefresh(["a", "b"], ["a", "b", "c"], "b"),
  ],
  announce: [
    pendingAnnouncement(0),
    pendingAnnouncement(0, 3, true),
    pendingAnnouncement(3),
    pendingAnnouncement(2, 5, true),
    pendingAnnouncement(100, 120, true),
    pendingAnnouncement(100, 1234, true),
    pendingAnnouncement(1, 1, false),
    pendingAnnouncement(0, 0, false),
    pendingAnnouncement(-1),
  ],
}));
"""

EXPECTED_REFRESH = (
    "刷新失败：无法读取本地内核响应。列表可能已过期，请重试。",
    "刷新失败：连接中断。列表可能已过期，请重试。",
    "刷新失败：连接中断。列表可能已过期，请重试。",
    "刷新失败：读取失败。列表可能已过期，请重试。",
    "刷新失败：超时。列表可能已过期，请重试。",
    "刷新失败。列表可能已过期，请重试。",
    "刷新失败。列表可能已过期，请重试。",
)

# `undefined` 经 JSON 序列化为 null；恢复目标为空表示列表已清空。
EXPECTED_FOCUS = (
    "b",   # 原条目仍在：保持位置。
    "c",   # 移除中间项：取原顺序的下一个。
    "b",   # 移除末位：回退前一个。
    "b",   # 移除首位：取原顺序的下一个。
    "x",   # 原位置周围都已消失：回退首个条目。
    "c",   # 整组消失：沿原顺序取仅存的下一组条目。
    None,  # 列表清空：不设焦点目标。
    "a",   # 首次就绪：默认聚焦首个条目。
    None,  # 空列表：不设焦点目标。
    "b",   # 列表增加条目：原位置保持。
)

EXPECTED_ANNOUNCE = (
    "目前没有新通知",                          # 空列表。
    "3 项等待你确认（仍有其他项未显示）",        # 列表为空但内核仍有持久待审批。
    "3 项等待你确认",                          # 没有持久总数时使用可见条数。
    "5 项等待你确认（仍有其他项未显示）",        # 持久总数优先于可见条数。
    "120 项等待你确认（仍有其他项未显示）",      # 超过列表上限。
    "1,234 项等待你确认（仍有其他项未显示）",    # 持久总数超过 999 使用千分位。
    "1 项等待你确认",                          # 单条待审批。
    "目前没有新通知",                          # 总数为 0。
    "目前没有新通知",                          # 非正数按空列表处理。
)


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


def _run_node(announce: Path) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(ROOT / TARGET), str(ROOT / FOCUS), str(announce)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 通知刷新提示与焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 通知刷新提示与焦点试算失败，请核对 Node.js 24+、notificationRefresh.ts 与 notificationListFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None


def _behaviors() -> int:
    # 播报模块引用共享包的 formatCount；在临时目录改写成本地副本，CI 未安装依赖时也能直接加载。
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        announce = folder / "notificationAnnouncement.ts"
        rewritten = _read(ANNOUNCE).replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        if 'from "./shared.ts"' not in rewritten:
            raise ValueError(f"{ANNOUNCE} 的共享导入已变化，需要更新改写")
        announce.write_text(rewritten, encoding="utf-8")
        completed = _run_node(announce)
    try:
        actual = json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的通知刷新提示与焦点结果") from None
    if not isinstance(actual, dict) or set(actual) != {"refresh", "focus", "announce"}:
        raise ValueError("Node 通知刷新提示、焦点与播报结果结构不符")
    for key, expected, label in (
        ("refresh", EXPECTED_REFRESH, "通知刷新提示"),
        ("focus", EXPECTED_FOCUS, "通知焦点恢复"),
        ("announce", EXPECTED_ANNOUNCE, "通知数量播报"),
    ):
        results = actual[key]
        if not isinstance(results, list):
            raise ValueError(f"Node 未返回有效的{label}结果")
        if len(results) != len(expected):
            raise ValueError(f"{label}用例数量变化：期望 {len(expected)}，实际 {len(results)}")
        for index, (got, want) in enumerate(zip(results, expected)):
            if got != want:
                raise ValueError(f"{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED_REFRESH) + len(EXPECTED_FOCUS) + len(EXPECTED_ANNOUNCE)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_notifications_dialog.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_notifications_dialog.py")
    if "共 86 项结构、26 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_notifications_dialog.py 检查 86 项结构、26 项行为")


def check_notifications_dialog() -> tuple[int, int]:
    target = _read(TARGET)
    focus = _read(FOCUS)
    announce = _read(ANNOUNCE)
    dialog = _read(DIALOG)
    style = _read(STYLE)
    structure = _expect(TARGET_FRAGMENTS, target, TARGET)
    structure += _expect(ANNOUNCE_FRAGMENTS, announce, ANNOUNCE)
    structure += _expect(FOCUS_FRAGMENTS, focus, FOCUS)
    structure += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    structure += _expect(STYLE_FRAGMENTS, style, STYLE)
    structure += _ordered(DIALOG_ORDER, dialog, DIALOG)
    # 反向断言：后台失败不得静默保留旧列表，也不得用错误页替换已有列表。
    if "setState(previous => previous.status === \"ready\" ? previous : { status: \"error\", message: harnessErrorText(cause) });" in dialog:
        raise ValueError(f"{DIALOG} 的后台刷新失败必须显式提示列表可能过期，不能静默保留")
    if re.search(r"cause => \{\s*if \(cancelled\) return;\s*setState\(\{ status: \"error\"", dialog):
        raise ValueError(f"{DIALOG} 的刷新失败必须先判断是否已有列表")
    # 计时推进只改 now，最近成功时间必须保持不变。
    if "{ ...previous, now: Date.now(), updatedAt" in dialog:
        raise ValueError(f"{DIALOG} 的到期计时推进不得改写最近成功刷新时间")
    if dialog.count("updatedAt: now") != 1:
        raise ValueError(f"{DIALOG} 的最近成功刷新时间只能在成功读取时写入一次")
    # 可见性补齐：不得退回隐式比较 hidden；监听必须添加与移除各一次。
    if 'document.visibilityState !== "hidden"' in dialog:
        raise ValueError(f"{DIALOG} 的轮询不得把非 hidden 当作可见")
    if dialog.count('document.addEventListener("visibilitychange", refreshIfVisible);') != 1 or dialog.count('document.removeEventListener("visibilitychange", refreshIfVisible);') != 1:
        raise ValueError(f"{DIALOG} 的可见性监听必须添加与移除各一次")
    # 首次聚焦只能发生一次，刷新恢复入口也只能有一处；焦点不得在写入列表前移动。
    if dialog.count("initialFocusDone.current = true") != 1:
        raise ValueError(f"{DIALOG} 的首次聚焦标记必须且只能设置一次")
    if dialog.count("notificationFocusAfterRefresh(") != 1:
        raise ValueError(f"{DIALOG} 的焦点恢复只能经由 notificationFocusAfterRefresh 试算一次")
    if dialog.count("rows[0]?.focus()") != 2:
        raise ValueError(f"{DIALOG} 的首次聚焦与重载落点各只能出现一次")
    capture = dialog.find("focusedBeforeRefresh.current = active instanceof HTMLElement")
    ready = dialog.find('setState({ status: "ready", approvals: result.approvals')
    if capture < 0 or ready < 0 or capture > ready:
        raise ValueError(f"{DIALOG} 必须先记录键盘位置再写入新列表")
    if ".focus(" in dialog[capture:ready]:
        raise ValueError(f"{DIALOG} 写入新列表前不得直接移动焦点")
    # 主动重载：触发时置位，按错误页 / 列表 / 空态三类落点消费，不能留下未消费的标记。
    if dialog.count("restoreAfterReload.current = true") != 1:
        raise ValueError(f"{DIALOG} 的重载标记只能在触发刷新时设置一次")
    if dialog.count("const focusAfterReload = () => {") != 1:
        raise ValueError(f"{DIALOG} 的重载落点只能有一处")
    if "if (active === document.body || active === dialog || activeHeading) rows[0]?.focus();" in dialog:
        raise ValueError(f"{DIALOG} 首次就绪在空列表时也必须把焦点交给空态刷新")
    if dialog.count("restoreAfterReload.current = false") != 3:
        raise ValueError(f"{DIALOG} 的重载标记必须在错误页、首次就绪与列表 / 空态落点三处消费")
    retry_at = dialog.find("const retry = useCallback(() => {")
    flag_at = dialog.find("restoreAfterReload.current = true;")
    reload_at = dialog.find("setReload(previous => previous + 1);")
    if retry_at < 0 or flag_at < 0 or reload_at < 0 or not retry_at < flag_at < reload_at:
        raise ValueError(f"{DIALOG} 必须先标记重载意图再触发重载")
    # 数量播报只随数量与截断状态变化，刷新时刻不得进入隐藏状态区。
    if dialog.count("pendingAnnouncement(") != 1:
        raise ValueError(f"{DIALOG} 的数量播报只能写入隐藏状态区一次")
    if any(token in announce for token in ("updatedAt", "Date.now", "formatLocalClock")):
        raise ValueError(f"{ANNOUNCE} 的数量播报不得包含刷新时刻或倒计时")
    structure += 15
    _check_documentation()
    return structure, _behaviors()


def main() -> int:
    try:
        structure, behavior = check_notifications_dialog()
    except (OSError, ValueError) as error:
        print(f"通知弹窗刷新提示核对失败，{error}", file=sys.stderr)
        return 2
    print(f"通知弹窗刷新提示一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
