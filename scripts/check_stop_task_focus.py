#!/usr/bin/env python3
"""核对「停止任务」结束后的键盘焦点。

输入区的「停止任务」在请求在途时禁用，焦点从按钮退回页面根部。停止
失败时按钮恢复可点击，但焦点不会回来；停止成功后回合结束、按钮消失，
焦点也停在页面根部，要继续输入得重新点击输入框。`Composer.tsx` 在
点击时记录回执，等 `stopping` 真正进入忙碌态、再回到终态后结算：失败
且停止按钮仍在时把焦点交回「停止任务」；成功导致按钮消失时把焦点交回
输入框；用户已移到别处时不抢占。`stopTaskFocus.ts` 只表达判定本身；
这里静态核对模块与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/stopTaskFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/Composer.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 「停止任务」结束后的键盘焦点。",
    "export function shouldFocusStopTaskTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusStopTaskTarget } from "../data/stopTaskFocus";',
    "/** 停止回执：请求在途时按钮禁用，结束后把焦点交回按钮或输入框。 */",
    'const stopFocus = useRef<"wait" | "loading" | null>(null);',
    'if (stopping) { stopFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "stopFocus.current = null;",
    "const onTrigger = active === stopButton.current || (active instanceof HTMLElement && active.dataset.composerStop !== undefined);",
    "if (!shouldFocusStopTaskTarget(button !== null, idle, onTrigger)) return;",
    "button?.focus();",
    "if (!shouldFocusStopTaskTarget(input !== null, idle, onTrigger)) return;",
    "input?.focus();",
    "}, [stopping, isRunning]);",
    'stopFocus.current = "wait";',
    "data-composer-stop",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusStopTaskTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusStopTaskTarget(present, idle, onTrigger))));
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
        'stopFocus.current = "wait";',
        "onInterrupt();",
        "点击停止时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'if (stopping) { stopFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    stopFocus.current = null;',
        "停止尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "stopFocus.current = null;\n    const active = document.activeElement;",
        "input?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-composer-stop") != 1,
        "停止标记应只出现在停止按钮上",
    )
    _reject(
        component.count("shouldFocusStopTaskTarget(") != 2,
        "停止失败与成功两个终态都必须经由纯函数判定",
    )
    _reject(
        component.count("stopFocus.current = null;") != 1,
        "回执只能在结算一处清除",
    )
    _reject(
        "button !== null" not in component,
        "按钮不存在时不能把焦点交给它",
    )
    _reject(
        "input !== null" not in component,
        "输入框不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.composerStop" not in component,
        "判定必须识别停止按钮上的标记",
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
        raise ValueError("Node 停止任务焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 停止任务焦点试算失败，请核对 Node.js 24+ 与 stopTaskFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的停止任务焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回停止任务焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"停止任务焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"停止任务焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_stop_task_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_stop_task_focus.py")
    if "(#check_stop_task_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_stop_task_focus.py 链接")
    if "共 23 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_stop_task_focus.py 检查 23 项结构、6 项行为")


def check_stop_task_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_stop_task_focus()
    except (OSError, ValueError) as error:
        print(f"停止任务焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"停止任务焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
