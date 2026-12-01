#!/usr/bin/env python3
"""核对会话分支「确认切换」结束后的键盘焦点。

「会话分支」弹窗里点击「确认切换」后，切换期间「取消」与「确认切换」禁用并
显示「正在切换…」，焦点从按钮退回弹窗根部。切换成功会关闭弹窗；切换失败时
弹窗保留、错误提示出现，但焦点不会回到动作区。`BranchDialog.tsx` 在点击时记录
回执，等切换真正进入忙碌态、再回到终态后结算：触发按钮恢复可用时交回该按钮，
不可用时交给可用的「取消」；焦点仍在弹窗根部或切换动作按钮时才接管，用户已
移到别处时不抢占；成功关闭弹窗时在关闭前清除回执。`branchSwitchFocus.ts` 只
表达判定本身；这里静态核对模块与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/branchSwitchFocus.ts"
DIALOG = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 会话分支的「确认切换」在切换结束后是否把键盘焦点交回动作区。",
    "export function shouldFocusBranchSwitch(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

DIALOG_FRAGMENTS = (
    'import { shouldFocusBranchSwitch } from "../data/branchSwitchFocus";',
    "/** 确认切换回执：切换期间动作按钮禁用，失败后弹窗保留时把焦点交回动作区。 */",
    'const switchFocus = useRef<"wait" | "loading" | null>(null);',
    "const pending = switchFocus.current;",
    "if (!isOpen) { switchFocus.current = null; return; }",
    'if (state.switching) { switchFocus.current = "loading"; return; }',
    """    if (pending !== "loading") return;
    switchFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.branchSwitch !== undefined;""",
    'const buttons = [...(rootRef.current?.querySelectorAll<HTMLButtonElement>("[data-branch-switch]") ?? [])];',
    'const trigger = buttons.find(button => button.dataset.branchSwitch === "confirm") ?? null;',
    "const fallback = buttons.find(button => !button.disabled) ?? null;",
    "const targetButton = trigger !== null && !trigger.disabled ? trigger : fallback;",
    "if (!shouldFocusBranchSwitch(targetButton !== null, active === null || active === document.body, onTrigger)) return;",
    "targetButton?.focus();",
    "}, [isOpen, state.switching]);",
    'data-branch-switch="cancel"',
    'data-branch-switch="confirm"',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusBranchSwitch } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusBranchSwitch(present, idle, onTrigger))));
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
    dialog = _read(DIALOG)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)

    count += _expect_order(
        dialog,
        'switchFocus.current = "wait";',
        "void confirm();",
        "确认切换时必须先记录回执，再发起切换",
    )
    count += _expect_order(
        dialog,
        'if (state.switching) { switchFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    switchFocus.current = null;',
        "切换尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        dialog,
        "switchFocus.current = null;\n    const active = document.activeElement;",
        "targetButton?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    dialog = _read(DIALOG)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        dialog.count('data-branch-switch="') != 2,
        "切换动作标记应只出现在「取消」与「确认切换」两个按钮上",
    )
    _reject(
        "[data-branch-switch]" not in dialog,
        "结算时必须从弹窗范围读取切换动作按钮",
    )
    _reject(
        dialog.count("shouldFocusBranchSwitch(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        dialog.count('switchFocus.current = "loading";') != 1,
        "切换忙碌态只应记录一处",
    )
    _reject(
        dialog.count("switchFocus.current = null;") != 3,
        "回执只应在关闭弹窗、结算与成功关闭三处清除",
    )
    _reject(
        "const targetButton = trigger !== null && !trigger.disabled ? trigger : fallback;" not in dialog,
        "触发按钮不可用时不能把焦点交给它，必须回退到可用按钮",
    )
    _reject(
        "if (ok) { switchFocus.current = null; onClose(); }" not in dialog,
        "切换成功关闭弹窗前必须清除回执，避免与弹窗的焦点交还冲突",
    )
    _reject(
        'switchFocus.current = "wait"; void confirm();' not in dialog,
        "确认按钮必须在发起切换前记录回执",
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
        raise ValueError("Node 分支切换焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 分支切换焦点试算失败，请核对 Node.js 24+ 与 branchSwitchFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的分支切换焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回分支切换焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"分支切换焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"分支切换焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_branch_switch_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_branch_switch_focus.py")
    if "(#check_branch_switch_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_branch_switch_focus.py 链接")
    if "共 25 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_branch_switch_focus.py 检查 26 项结构、6 项行为")


def check_branch_switch_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_branch_switch_focus()
    except (OSError, ValueError) as error:
        print(f"分支切换焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"分支切换焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
