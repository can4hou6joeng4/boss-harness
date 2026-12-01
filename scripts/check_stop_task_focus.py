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

AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "stopFocus"
AST_CALLS = "shouldFocusStopTaskTarget,onInterrupt"
AST_BODY = """const pending = stopFocus.current;
if (!pending) return;
if (stopping) { stopFocus.current = "loading"; return; }
if (pending !== "loading") return;
stopFocus.current = null;
const active = document.activeElement;
const idle = active === null || active === document.body;
const onTrigger = active === stopButton.current || (active instanceof HTMLElement && active.dataset.composerStop !== undefined);
if (isRunning) {
const button = stopButton.current;
if (!shouldFocusStopTaskTarget(button !== null, idle, onTrigger)) return;
button?.focus();
return;
}
const input = inputRef.current;
if (!shouldFocusStopTaskTarget(input !== null, idle, onTrigger)) return;
input?.focus();"""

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


def _run_ast() -> dict:
    try:
        result = subprocess.run(
            ["node", str(ROOT / AST_SCRIPT), str(ROOT / COMPONENT), "Composer", AST_REFS, AST_CALLS],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 停止任务焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 停止任务焦点 AST 分析失败，请核对 Node.js 24+ 与 scripts/queue_focus_ast.mjs"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的停止任务焦点 AST 报告") from None
    if not isinstance(report, dict):
        raise ValueError("Node 返回的停止任务焦点 AST 报告不是对象")
    if "error" in report:
        raise ValueError(f"停止任务焦点 AST 分析失败：{report['error']}")
    return report


def _check_ast() -> int:
    report = _run_ast()
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", [])
              if any(item.get("ref") == "stopFocus" for item in hook.get("firstBindings", []))]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 stopFocus 的结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            "结算 useLayoutEffect 之前不得有顶层 return")
    _reject(any(any(item.get("ref") == "stopFocus" for item in nested.get("firstBindings", []))
                for nested in report.get("nestedHooks", [])),
            "结算 useLayoutEffect 不能嵌在函数或条件里")
    if hook.get("body") != AST_BODY:
        raise ValueError("停止结算的语句序列与既有实现不一致")
    assignments = [item for item in report.get("refAssignments", []) if item.get("ref") == "stopFocus"]
    if len(assignments) != 3:
        raise ValueError(f"stopFocus.current 必须恰有三处赋值，实际 {len(assignments)}")
    wait = [item for item in assignments if item.get("rhs") == '"wait"'
            and item.get("container") is None and item.get("hookLine") is None]
    loading = [item for item in assignments if item.get("rhs") == '"loading"'
               and item.get("ifCondition") == "stopping" and item.get("hookLine") == hook.get("line")]
    reset = [item for item in assignments if item.get("rhs") == "null"
             and item.get("ifCondition") is None and item.get("hookLine") == hook.get("line")]
    if len(wait) != 1 or len(loading) != 1 or len(reset) != 1:
        raise ValueError("停止回执的点击、等待与结算必须各有一处")
    calls = [item for item in report.get("calls", []) if item.get("name") == "shouldFocusStopTaskTarget"]
    if len(calls) != 2 or [call.get("args") for call in calls] != [
            ["button !== null", "idle", "onTrigger"], ["input !== null", "idle", "onTrigger"]] \
            or any(call.get("hookLine") != hook.get("line") for call in calls):
        raise ValueError("失败与成功两个终态都必须在结算 useLayoutEffect 内经纯函数试算")
    interrupts = [item for item in report.get("calls", []) if item.get("name") == "onInterrupt"]
    # 点击处理是单行内联语句：行号相同，先后顺序由上面的文本顺序断言固定。
    if len(interrupts) != 1:
        raise ValueError("停止按钮的点击处理必须恰有一次 onInterrupt 调用")
    return 9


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


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    heading = "### `check_stop_task_focus.py`"
    start = docs.find(heading)
    if start < 0:
        raise ValueError(f"{DOCS} 缺少 check_stop_task_focus.py")
    end = docs.find("\n### ", start + len(heading))
    section = docs[start:end if end >= 0 else len(docs)]
    if "(#check_stop_task_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_stop_task_focus.py 链接")
    if f"共 {structure} 项结构、{behavior} 项行为" not in section:
        raise ValueError(f"{DOCS} 的停止任务焦点小节需说明检查 {structure} 项结构、{behavior} 项行为")


def check_stop_task_focus() -> tuple[int, int]:
    structure = _check_structure()
    structure += _check_ast()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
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
