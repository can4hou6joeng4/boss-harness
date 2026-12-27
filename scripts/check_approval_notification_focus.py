#!/usr/bin/env python3
"""核对从审批通知打开会话后的键盘焦点。

通知面板和系统通知都会让 `AppShell.tsx` 记录带 `focusApproval` 的消息定位意图，
`ConversationArea.tsx` 滚动到目标消息后把焦点交给其中的 `.approval-card`；
卡片不可聚焦时补 `tabIndex={-1}`，并用 `:focus-visible` 描边。
`approvalNotificationFocus.ts` 决定是否接管：卡片不存在或用户已进入输入框时返回 false，
其余情况返回 true。这里静态核对模块、各层接线与反向断言，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/approvalNotificationFocus.ts"
PANEL = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/approval-card.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 从审批通知定位到目标消息后，是否把键盘焦点交给审批卡。",
    "export function shouldFocusApprovalCard(",
    "if (!hasCard) return false;",
    "if (!active) return true;",
    'return active.tagName !== "INPUT" && active.tagName !== "TEXTAREA" && active.isContentEditable !== true;',
)

PANEL_FRAGMENTS = (
    'import { shouldFocusApprovalCard } from "../data/approvalNotificationFocus";',
    "/** 审批通知定位：滚动到目标消息后把键盘焦点放到其中的审批卡，便于直接继续处理。 */",
    "focusMessageId, focusRevealTool = false, focusOffBranch = false, focusApproval = false, onFocusMessage,",
    "if (focusApproval) {",
    'const card = target.querySelector<HTMLElement>(".approval-card");',
    "const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;",
    "if (shouldFocusApprovalCard(card !== null, active) && card) card.focus({ preventScroll: true });",
    "}, [focusMessageId, focusRevealTool, focusOffBranch, focusApproval, messages, loadingHistory, onFocusMessage]);",
    '<div className="approval-card approval-card-surface" tabIndex={-1}>',
)

SHELL_FRAGMENTS = (
    "focusApproval?: boolean",
    'const openMessage = (session: SessionItem, itemId: string, revealToolBlock = false, query = "", offBranch = false, focusApproval = false) => {',
    "setMessageFocus({ threadId: session.id, itemId, revealToolBlock, offBranch, focusApproval });",
    "setMessageFocus({ threadId: approvalFocus.threadId, itemId: approvalFocus.itemId, focusApproval: true });",
    "focusApproval={messageFocus !== null && messageFocus.threadId === props.activeSession?.id && messageFocus.focusApproval === true}",
    'onOpenMessage={(session, itemId) => openMessage(session, itemId, false, "", false, true)}',
)

STYLE_FRAGMENTS = (
    ".approval-card-surface:focus-visible {",
    "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusApprovalCard } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [false, null],
  [true, null],
  [true, { tagName: "BUTTON" }],
  [true, { tagName: "TEXTAREA" }],
  [true, { tagName: "INPUT" }],
  [true, { tagName: "DIV", isContentEditable: true }],
  [true, { tagName: "DIV", isContentEditable: false }],
];
process.stdout.write(JSON.stringify(cases.map(([hasCard, active]) => shouldFocusApprovalCard(hasCard, active))));
"""

EXPECTED = (False, True, True, False, False, False, True)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_order(text: str, first: str, second: str, label: str) -> int:
    start = text.find(first)
    if start < 0:
        raise ValueError(f"{label} 缺少：{first}")
    end = text.find(second, start)
    if end < 0:
        raise ValueError(f"{label} 缺少后续：{second}")
    return 1


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ValueError(message)


def _check_structure() -> int:
    panel = _read(PANEL)
    shell = _read(SHELL)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _expect(SHELL_FRAGMENTS, shell, SHELL)
    count += _expect(STYLE_FRAGMENTS, _read(STYLE), STYLE)

    count += _expect_order(
        _read(TARGET),
        "if (!hasCard) return false;",
        "return active.tagName",
        "审批卡不存在时必须先返回，避免把焦点交给空处",
    )
    count += _expect_order(
        panel,
        "target.scrollIntoView(",
        "if (focusApproval) {",
        "必须先滚动到目标消息，再把焦点交给审批卡",
    )
    count += _expect_order(
        panel,
        "if (focusApproval) {",
        "onFocusMessage?.();",
        "焦点接管完成后才清除定位意图",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    shell = _read(SHELL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(panel.count("if (focusApproval)") != 1, "审批通知分支只应有一处，避免重复抢占焦点")
    _reject(
        panel.count("tabIndex={-1}") != 2
        or '<div ref={archivedNoticeRef} tabIndex={-1} className="composer-notice archived-notice">' not in panel
        or '<span role="status">{archivedCopy.text}</span>' not in panel,
        "程序化聚焦只允许审批卡与归档提示，不为其它容器增加 Tab 入口",
    )
    _reject(
        shell.count("onOpenMessage={openMessage}") != 1,
        "搜索命中保持原定位行为，只有审批通知传入 focusApproval",
    )
    _reject(
        "focusApproval: true" not in shell or "approvalFocus.threadId" not in shell,
        "系统通知的审批定位同样必须请求焦点接管",
    )
    style_rule = _read(STYLE).split(".approval-card-surface:focus-visible {", 1)
    _reject(len(style_rule) != 2 or "outline" not in style_rule[1][:120], "审批卡缺少键盘焦点描边")


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 审批通知焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 审批通知焦点试算失败，请核对 Node.js 24+ 与 approvalNotificationFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的审批通知焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回审批通知焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"审批通知焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"审批通知焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_approval_notification_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_approval_notification_focus.py")
    if "(#check_approval_notification_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_approval_notification_focus.py 链接")
    if "共 25 项结构、7 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_approval_notification_focus.py 检查 25 项结构、7 项行为")


def check_approval_notification_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_approval_notification_focus()
    except (OSError, ValueError) as error:
        print(f"审批通知焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批通知焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
