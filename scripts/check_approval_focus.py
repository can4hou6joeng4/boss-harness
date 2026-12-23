#!/usr/bin/env python3
"""核对审批提交结束后的键盘焦点落点。

`approvalFocusTarget.ts` 优先返回同一消息（拒绝后按钮重新启用），否则沿消息顺序
优先下一个、其次前一个仍有可点击审批按钮的消息，都没有时返回 undefined。
`ConversationArea.tsx` 在提交返回后记录消息 id 与是否已批准；已批准时排除本卡按钮，
避免随后进入「已提交」禁用又把焦点丢回根部；结算时只在焦点位于审批卡内或页面根部
时接管，没有其它审批时回到输入框，用户已把焦点移到别处时不抢占。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

TARGET = "apps/desktop/src/renderer/src/data/approvalFocusTarget.ts"
PANEL = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 审批提交结束后要接管的键盘位置。",
    "export function approvalFocusTarget(",
    "if (available.includes(decided)) return decided;",
    "const index = messageIds.indexOf(decided);",
    "return available[0];",
)

PANEL_FRAGMENTS = (
    'import { approvalFocusTarget } from "../data/approvalFocusTarget";',
    "const [focusAfterApproval, setFocusAfterApproval] = useState<{ id: string; keepSelf: boolean } | null>(null);",
    'const accepted = outcome === "accepted"',
    "setFocusAfterApproval({ id: msgId, keepSelf: !accepted });",
    "setFocusAfterApproval({ id: msgId, keepSelf: false });",
    "const decided = focusAfterApproval;",
    "if (!decided) return;",
    "setFocusAfterApproval(null);",
    'const inCard = active instanceof HTMLElement && active.closest(".approval-card") !== null;',
    "if (active !== null && active !== document.body && active.isConnected && !inCard) return;",
    'querySelectorAll<HTMLButtonElement>("[data-approval-approve]")',
    "decided.keepSelf || button.dataset.approvalApprove !== decided.id",
    "const target = approvalFocusTarget(messages.map(message => message.id), decided.id, available);",
    "buttons.find(button => button.dataset.approvalApprove === target)?.focus();",
    "textareaRef.current?.focus();",
    "data-approval-approve={item.id}",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { approvalFocusTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [["m1", "m2", "m3"], "m1", ["m2", "m3"]],
  [["m1", "m2", "m3"], "m3", ["m1", "m2"]],
  [["m1", "m2", "m3"], "m2", ["m1", "m3"]],
  [["m1", "m2"], "m1", ["m1", "m2"]],
  [["m1"], "m1", []],
  [["m1", "m2"], "x", ["m2"]],
];
process.stdout.write(JSON.stringify(cases.map(([messageIds, decided, available]) => approvalFocusTarget(messageIds, decided, available) ?? null)));
"""

EXPECTED = ("m2", "m2", "m3", "m1", None, "m2")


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
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

    handle = panel.index("const handleApproval = async (msgId: string, decision: \"approve\" | \"deny\") => {")
    question = panel.index("const handleQuestionToggle =", handle)
    count += _expect_order(
        panel[handle:question],
        "const outcome = await onApprovalDecision(",
        "setFocusAfterApproval({ id: msgId, keepSelf: !accepted });",
        "审批提交需在拿到回执后按是否已批准记录焦点接管",
    )
    count += _expect_order(
        panel,
        ".filter(button => !button.disabled && button.getClientRects().length > 0)",
        ".filter(button => decided.keepSelf || button.dataset.approvalApprove !== decided.id)",
        "已批准时必须先排除本卡按钮，再选择其它落点",
    )

    effect = panel.index("useLayoutEffect(() => {\n    const decided = focusAfterApproval;")
    early_return = panel.index("\n  return (", effect - 1) if effect > 0 else -1
    _reject(effect < 0, "缺少审批焦点结算 effect")
    _reject(early_return < 0 or effect > early_return, "审批焦点结算必须先于组件返回，否则不会执行")
    count += 1
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("approvalFocusTarget(") != 1,
        "审批焦点落点只能经由 approvalFocusTarget 试算一次",
    )
    _reject(
        panel.count("setFocusAfterApproval(null)") != 1,
        "待结算标记应在 effect 入口消费一次",
    )
    _reject(
        panel.count("data-approval-approve={item.id}") != 1,
        "批准入口必须带定位属性",
    )
    _reject(
        panel.count("data-approval-approve]") < 1,
        "审批焦点回退必须读取仍可点击的批准按钮",
    )


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 审批焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 审批焦点试算失败，请核对 Node.js 24+ 与 approvalFocusTarget.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的审批焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回审批焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"审批焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"审批焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_approval_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_approval_focus.py")
    if "(#check_approval_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_approval_focus.py 链接")
    require_documented_counts(docs, DOCS, "check_approval_focus.py", structure, behavior)


def check_approval_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_approval_focus()
    except (OSError, ValueError) as error:
        print(f"审批焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
