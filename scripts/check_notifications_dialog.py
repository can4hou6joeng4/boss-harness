#!/usr/bin/env python3
"""核对通知弹窗后台刷新失败的提示链路。

通知弹窗首次读取成功后，定时器、窗口聚焦与审批事件会静默重读列表。读取失败时不能
用错误页替换已有列表，但也不能完全静默：这里固定保留列表、提示可能过期、刷新成功
清除提示的状态与顺序，并用 Node 直接加载真实 `notificationRefresh.ts` 核对文案归一化。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/notificationRefresh.ts"
DIALOG = "apps/desktop/src/renderer/src/components/NotificationsDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

TARGET_FRAGMENTS = (
    "export function staleRefreshNotice(reason: string): string {",
    'const detail = reason.trim().replace(/[。.!！?？]+$/, "");',
    "? `刷新失败：${detail}。列表可能已过期，请重试。`",
    ': "刷新失败。列表可能已过期，请重试。";',
)

DIALOG_FRAGMENTS = (
    'import { staleRefreshNotice } from "../data/notificationRefresh";',
    'import { formatLocalClock } from "../data/timeFormat";',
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
)

STYLE_FRAGMENTS = (
    ".notification-refresh-stale {",
    "color: var(--accent-warning, var(--text-main));",
)

DIALOG_ORDER = (
    # 进入加载态前先清掉旧提示并标记当前没有可保留的列表。
    'readyNow.current = false;\n    setRefreshNotice("");\n    setState({ status: "loading" });',
    # 成功读取先记录同一时刻的倒计时与最近刷新时间，再恢复列表标记、清除提示并写入新列表。
    'const now = Date.now();\n        readyNow.current = true;\n        setRefreshNotice("");\n        // `now` 还负责到期倒计时，会随每次刷新推进；`updatedAt` 只在成功读取时更新。\n        setState({ status: "ready", approvals: result.approvals, truncated: result.truncated, total: result.total, now, updatedAt: now });',
    # 失败时已有列表走提示，只有首次读取失败才进入完整错误态。
    "const message = harnessErrorText(cause);\n"
    "        // 后台刷新失败保留已有列表并提示可能过期；首次读取失败才展示完整错误与重试。\n"
    "        if (readyNow.current) setRefreshNotice(staleRefreshNotice(message));\n"
    '        else setState({ status: "error", message });',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { staleRefreshNotice } = await import(pathToFileURL(process.argv[1]).href);
process.stdout.write(JSON.stringify([
  staleRefreshNotice("无法读取本地内核响应"),
  staleRefreshNotice("  连接中断  "),
  staleRefreshNotice("连接中断。"),
  staleRefreshNotice("读取失败！  "),
  staleRefreshNotice("超时？?"),
  staleRefreshNotice(""),
  staleRefreshNotice("   "),
]));
"""

EXPECTED = (
    "刷新失败：无法读取本地内核响应。列表可能已过期，请重试。",
    "刷新失败：连接中断。列表可能已过期，请重试。",
    "刷新失败：连接中断。列表可能已过期，请重试。",
    "刷新失败：读取失败。列表可能已过期，请重试。",
    "刷新失败：超时。列表可能已过期，请重试。",
    "刷新失败。列表可能已过期，请重试。",
    "刷新失败。列表可能已过期，请重试。",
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


def _behaviors() -> int:
    try:
        completed = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(ROOT / TARGET)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 通知刷新提示试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 通知刷新提示试算失败，请核对 Node.js 24+ 与 notificationRefresh.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        actual = json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的通知刷新提示结果") from None
    if len(actual) != len(EXPECTED):
        raise ValueError(f"通知刷新提示用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"通知刷新提示第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_notifications_dialog.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_notifications_dialog.py")
    if "共 28 项结构、7 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_notifications_dialog.py 检查 28 项结构、7 项行为")


def check_notifications_dialog() -> tuple[int, int]:
    target = _read(TARGET)
    dialog = _read(DIALOG)
    style = _read(STYLE)
    structure = _expect(TARGET_FRAGMENTS, target, TARGET)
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
    structure += 3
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
