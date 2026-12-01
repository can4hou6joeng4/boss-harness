#!/usr/bin/env python3
"""核对运行状态面板逐任务「核对持久记录」结束后的键盘焦点。

运行状态面板的每个运行中任务都有「核对持久记录」按钮；核对期间按钮禁用并显示
「核对中…」，焦点从按钮退回页面，核对结束、按钮恢复后焦点也不会回来。
`CockpitModal.tsx` 的 `OwnerRow` 在点击时记录回执，等 `check.loading` 真正进入
忙碌态、再回到终态（成功或失败）后结算：按钮恢复可用时交回该按钮；焦点仍在
页面根部或该按钮时才接管，用户已移到别处或任务结束导致按钮不存在时不抢占。
`cockpitTaskCheckFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node
加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/cockpitTaskCheckFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 运行状态面板逐任务「核对持久记录」结束后的键盘焦点。",
    "export function shouldFocusTaskCheck(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusTaskCheck } from "../data/cockpitTaskCheckFocus";',
    "/** 逐任务核对回执：核对期间按钮禁用，结束后把焦点交回该按钮。 */",
    'const checkFocus = useRef<"wait" | "loading" | null>(null);',
    "const checkButton = useRef<HTMLButtonElement>(null);",
    "const checking = check?.loading === true;",
    "const pending = checkFocus.current;",
    'if (checking) { checkFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "checkFocus.current = null;",
    "const active = document.activeElement;",
    "const button = checkButton.current;",
    "const onTrigger = active === button;",
    "if (!shouldFocusTaskCheck(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [checking]);",
    "data-cockpit-task-check disabled={checking}",
    'checkFocus.current = "wait"; onCheck();',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusTaskCheck } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusTaskCheck(present, idle, onTrigger))));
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
        'checkFocus.current = "wait";',
        "onCheck();",
        "核对时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'if (checking) { checkFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    checkFocus.current = null;',
        "核对尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "checkFocus.current = null;\n    const active = document.activeElement;",
        "button?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-cockpit-task-check") != 1,
        "逐任务核对标记应只出现在该按钮上",
    )
    _reject(
        component.count("shouldFocusTaskCheck(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("checkFocus.current = null;") != 1,
        "回执只应在结算一处清除",
    )
    _reject(
        "button !== null && !button.disabled" not in component,
        "按钮不存在或不可用时不能把焦点交给它",
    )
    _reject(
        "ref={checkButton}" not in component,
        "按钮必须保留引用，结算时才能核对可用性并交还焦点",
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
        raise ValueError("Node 任务核对焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 任务核对焦点试算失败，请核对 Node.js 24+ 与 cockpitTaskCheckFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的任务核对焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回任务核对焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"任务核对焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"任务核对焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_task_check_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_task_check_focus.py")
    if "(#check_task_check_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_task_check_focus.py 链接")
    if "共 26 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_task_check_focus.py 检查 23 项结构、6 项行为")


def check_task_check_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_task_check_focus()
    except (OSError, ValueError) as error:
        print(f"任务核对焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"任务核对焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
