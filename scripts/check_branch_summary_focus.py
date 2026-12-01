#!/usr/bin/env python3
"""核对被放弃分支摘要提示取消 / 关闭后的键盘焦点。

`BranchSummaryJobNotice` 在摘要任务运行期间提供「取消摘要」，取消后任务进入
终态并把按钮替换为「关闭摘要提示」，或任务随内核回执消失；关闭提示后提示条
整块移除。两种路径都会让焦点随按钮退回页面根部或脱离文档。`ConversationArea.tsx`
在取消 / 关闭时按当前会话记录回执，等忙碌态出现、再回到终态后结算：任务终态
时交给「关闭摘要提示」，取消失败且按钮恢复时交回「取消摘要」，提示消失时回到
消息输入框；切换会话、用户已移到别处或控件不可用时不接管。`branchSummaryFocus.ts`
只表达判定本身；这里静态核对模块、组件与提示条接线，并用 Node 加载真实纯函数试算。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/branchSummaryFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
NOTICE = "apps/desktop/src/renderer/src/components/BranchSummaryNotice.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 被放弃分支摘要提示取消或关闭后的键盘焦点。",
    "export function shouldFocusBranchSummaryTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  return present && idle;",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusBranchSummaryTarget } from "../data/branchSummaryFocus";',
    "/** 分支摘要提示取消 / 关闭回执：提示变化后把焦点交给下一个可用控件；按会话记录。 */",
    'const branchSummaryFocus = useRef<{ threadId: string; phase: "cancel" | "cancel-loading" | "dismiss" } | null>(null);',
    'if (pending.threadId !== (threadId ?? "")) { branchSummaryFocus.current = null; return; }',
    'if (job && job.status === "running" && cancelInFlight) {',
    'branchSummaryFocus.current = { threadId: pending.threadId, phase: "cancel-loading" };',
    "if (button === null || button.disabled) return;",
    "if (job) { focusIdle(branchSummaryDismissButton.current); return; }",
    "focusIdle(textareaRef.current);",
    'branchSummaryFocus.current = { threadId: threadId ?? "", phase: "cancel" };',
    'branchSummaryFocus.current = { threadId: threadId ?? "", phase: "dismiss" };',
    "}, [sessionBranches?.job, sessionBranches?.cancelInFlight, threadId]);",
)

NOTICE_FRAGMENTS = (
    'import type { Ref } from "react";',
    "cancelButtonRef?: Ref<HTMLButtonElement>; dismissButtonRef?: Ref<HTMLButtonElement>;",
    "data-branch-summary-cancel ref={cancelButtonRef}",
    "data-branch-summary-dismiss ref={dismissButtonRef}",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusBranchSummaryTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true],
  [true, false],
  [false, true],
  [false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle]) => shouldFocusBranchSummaryTarget(present, idle))));
"""

EXPECTED = (True, False, False, False)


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
    component = _read(COMPONENT)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    count += _expect(NOTICE_FRAGMENTS, _read(NOTICE), NOTICE)

    count += _expect_order(
        component,
        'branchSummaryFocus.current = { threadId: threadId ?? "", phase: "cancel" };',
        "sessionBranches.onCancelSummary();",
        "取消时必须先记录回执，再请求取消",
    )
    count += _expect_order(
        component,
        'branchSummaryFocus.current = { threadId: threadId ?? "", phase: "dismiss" };',
        "sessionBranches.onDismissSummary();",
        "关闭时必须先记录回执，再请求移除提示",
    )
    count += _expect_order(
        component,
        'if (pending.threadId !== (threadId ?? "")) { branchSummaryFocus.current = null; return; }',
        'if (job && job.status === "running" && cancelInFlight) {',
        "切换会话后必须先作废回执，不能接管新会话",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    notice = _read(NOTICE)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("shouldFocusBranchSummaryTarget(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("branchSummaryFocus.current = null;") != 4,
        "回执只能在切换会话、关闭结算、取消失败与终态结算时清除",
    )
    _reject(
        component.count('branchSummaryFocus.current = { threadId: threadId ?? "", phase: "cancel" };') != 1,
        "取消回执只能记录一次当前会话",
    )
    _reject(
        component.count('branchSummaryFocus.current = { threadId: threadId ?? "", phase: "dismiss" };') != 1,
        "关闭回执只能记录一次当前会话",
    )
    _reject(
        component.count('phase: "cancel-loading" };') != 1,
        "取消在途只能进入一次忙碌等待",
    )
    _reject(
        "!active.isConnected" not in component,
        "按钮禁用或移除后必须识别页面根部或已脱离文档的焦点",
    )
    _reject(
        notice.count("data-branch-summary-cancel") != 1,
        "取消摘要标记应只出现在取消按钮上",
    )
    _reject(
        notice.count("data-branch-summary-dismiss") != 1,
        "关闭摘要标记应只出现在关闭按钮上",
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
        raise ValueError("Node 分支摘要焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 分支摘要焦点试算失败，请核对 Node.js 24+ 与 branchSummaryFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的分支摘要焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回分支摘要焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"分支摘要焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"分支摘要焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_branch_summary_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_branch_summary_focus.py")
    if "(#check_branch_summary_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_branch_summary_focus.py 链接")
    if "共 24 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_branch_summary_focus.py 检查 24 项结构、4 项行为")


def check_branch_summary_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_branch_summary_focus()
    except (OSError, ValueError) as error:
        print(f"分支摘要提示焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"分支摘要提示焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
