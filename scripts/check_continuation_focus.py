#!/usr/bin/env python3
"""核对继续中断回合结束后的键盘焦点。

会话区「此回合已中断」面板的「继续中断回合」在提交期间禁用并显示「正在
提交续接…」，焦点从按钮退回页面根部；续接成功会关闭面板并开始新的回合，
内核拒绝会重新核对检查点后恢复按钮，检查点不可续接或续接结果不确定时
按钮消失或保持禁用，焦点都不会回来。`ConversationArea.tsx` 在点击时记录
回执，等 `submitting` / `loading` 真正进入忙碌态、再回到终态后结算：按钮
存在且可用时把焦点交回「继续中断回合」，否则把焦点交回消息输入框；用户
已移到别处时不抢占。`continuationFocus.ts` 只表达判定本身；这里静态核对
模块与接线，并用 Node 加载真实纯函数试算。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/continuationFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 继续中断回合结束后的键盘焦点。",
    "export function shouldFocusContinuationTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusContinuationTarget } from "../data/continuationFocus";',
    "/** 续接回执：提交期间按钮禁用，结束后把焦点交回按钮或输入框。 */",
    'const continuationFocus = useRef<"wait" | "loading" | null>(null);',
    "const continuationButton = useRef<HTMLButtonElement>(null);",
    'if (currentContinuationCheck?.submitting || currentContinuationCheck?.loading) { continuationFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "continuationFocus.current = null;",
    "const onTrigger = active === continuationButton.current || (active instanceof HTMLElement && active.dataset.continuationAction !== undefined);",
    "if (!shouldFocusContinuationTarget(true, idle, onTrigger)) return;",
    "button.focus();",
    "if (!shouldFocusContinuationTarget(input !== null, idle, onTrigger)) return;",
    "input?.focus();",
    "}, [currentContinuationCheck, running, taskBlocked]);",
    'continuationFocus.current = "wait";',
    'data-continuation-action="continue"',
    "void onContinueInterruptedTurn?.();",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusContinuationTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusContinuationTarget(present, idle, onTrigger))));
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
        'continuationFocus.current = "wait";',
        "void onContinueInterruptedTurn?.();",
        "提交时必须先记录回执，再调用续接处理器",
    )
    count += _expect_order(
        component,
        'if (currentContinuationCheck?.submitting || currentContinuationCheck?.loading) { continuationFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    continuationFocus.current = null;',
        "续接尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "continuationFocus.current = null;\n    const active = document.activeElement;",
        "if (!shouldFocusContinuationTarget(true, idle, onTrigger)) return;",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-continuation-action") != 1,
        "续接标记应只出现在「继续中断回合」按钮上",
    )
    _reject(
        component.count("shouldFocusContinuationTarget(") != 2,
        "按钮与输入框两条路径各只能经由纯函数试算一次",
    )
    _reject(
        component.count("continuationFocus.current = null;") != 1,
        "回执只能在终态结算时清除",
    )
    _reject(
        "!button.disabled" not in component,
        "按钮被禁用时不能把焦点交给它",
    )
    _reject(
        "dataset.continuationAction" not in component,
        "判定必须识别续接按钮上的标记",
    )
    _reject(
        "textareaRef.current" not in component,
        "按钮不可用或面板消失时必须回退到消息输入框",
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
        raise ValueError("Node 续接焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 续接焦点试算失败，请核对 Node.js 24+ 与 continuationFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的续接焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回续接焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"续接焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"续接焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_continuation_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_continuation_focus.py")
    if "(#check_continuation_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_continuation_focus.py 链接")
    if "共 25 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_continuation_focus.py 检查 25 项结构、6 项行为")


def check_continuation_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_continuation_focus()
    except (OSError, ValueError) as error:
        print(f"续接焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"续接焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
