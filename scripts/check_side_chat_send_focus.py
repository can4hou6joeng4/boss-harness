#!/usr/bin/env python3
"""核对「快速提问」提交结束后的键盘焦点。

快速提问浮窗的发送按钮在提交期间禁用，焦点从按钮退回页面；提问失败、或
等待期间继续编辑导致结果改为保留输入时，浮窗保留并展示提示，但焦点不会
回到输入框。`SideChatModal.tsx` 在提交时记录回执，等 `submitting` 真正进入
忙碌态、再回到终态后结算：输入框存在且焦点仍在页面根部或发送按钮 / 输入框
时把焦点交回输入框；浮窗关闭时清除回执，不覆盖既有的关闭焦点恢复；用户已
移到浮窗其它控件时不抢占。`sideChatSendFocus.ts` 只表达判定本身；这里静态
核对模块与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/sideChatSendFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/SideChatModal.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 「快速提问」提交结束后的键盘焦点。",
    "export function shouldFocusSideChatComposer(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusSideChatComposer } from "../data/sideChatSendFocus";',
    "/** 发送回执：提交期间按钮禁用，结束后把焦点交回输入框。 */",
    'const sendFocus = useRef<"wait" | "loading" | null>(null);',
    'if (submitting) { sendFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "sendFocus.current = null;",
    "const onComposer = active === input || (active instanceof HTMLElement && active.dataset.sideChatSend !== undefined);",
    "if (!shouldFocusSideChatComposer(input !== null, active === null || active === document.body, onComposer)) return;",
    "input?.focus();",
    "}, [isOpen, submitting]);",
    'sendFocus.current = "wait";',
    "data-side-chat-send",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusSideChatComposer } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusSideChatComposer(present, idle, onTrigger))));
"""

EXPECTED = (True, True, False, False, True, False)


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

    count += _expect_order(
        component,
        'sendFocus.current = "wait";',
        "setSubmitting(true);",
        "提交时必须先记录回执，再进入忙碌态",
    )
    count += _expect_order(
        component,
        'if (submitting) { sendFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    sendFocus.current = null;',
        "提交尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "sendFocus.current = null;\n    const input = inputRef.current;",
        "input?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    count += _expect_order(
        component,
        "const input = inputRef.current;",
        "input?.focus();",
        "交还焦点前必须确认输入框仍存在",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-side-chat-send") != 1,
        "发送标记应只出现在发送按钮上",
    )
    _reject(
        component.count("shouldFocusSideChatComposer(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("sendFocus.current = null;") != 2,
        "回执只能在关闭浮窗与结算两处清除",
    )
    _reject(
        "input !== null" not in component,
        "输入框不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.sideChatSend" not in component,
        "判定必须识别发送按钮上的标记",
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
        raise ValueError("Node 快速提问焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 快速提问焦点试算失败，请核对 Node.js 24+ 与 sideChatSendFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的快速提问焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回快速提问焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"快速提问焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"快速提问焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_side_chat_send_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_side_chat_send_focus.py")
    if "(#check_side_chat_send_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_side_chat_send_focus.py 链接")
    if "共 22 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_side_chat_send_focus.py 检查 22 项结构、6 项行为")


def check_side_chat_send_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_side_chat_send_focus()
    except (OSError, ValueError) as error:
        print(f"快速提问焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"快速提问焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
