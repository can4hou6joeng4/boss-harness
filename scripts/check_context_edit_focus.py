#!/usr/bin/env python3
"""核对上下文编辑提交与重新读取结束后的键盘焦点。

「编辑模型上下文」弹窗里提交「恢复原文 / 排除消息 / 使用替换文本」时，按钮在
写入与回读期间禁用并显示「正在核对…」，焦点从按钮退回页面根部，写入进入终态、
按钮恢复后焦点也不会回来；「重新读取状态」失败后的重试按钮同样在读取期间禁用，
结束后焦点停在页面根部。`ContextEditDialog.tsx` 在提交或点击重新读取时记录
回执，等写入 / 读取真正进入加载态、再回到终态后结算：同一次触发的按钮恢复
可用时交回该按钮，否则交给动作区第一个可用按钮（含「重新读取状态」）；焦点
仍在页面根部或动作区按钮时才接管，用户已移到别处时不抢占。
`contextEditFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node 加载
真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/contextEditFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/ContextEditDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 上下文编辑提交或重新读取结束后是否把键盘焦点交回动作区。",
    "export function shouldFocusContextEditAction(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusContextEditAction } from "../data/contextEditFocus";',
    'type ContextEditTrigger = "restore" | "exclude" | "replace" | "reload";',
    "/** 提交 / 重新读取回执：按钮在写入或读取期间禁用，结束后（含失败）恢复时把焦点交回动作区。 */",
    'const actionFocus = useRef<{ trigger: ContextEditTrigger; phase: "wait" | "loading" } | null>(null);',
    "const pending = actionFocus.current;",
    "if (saving || loading) {",
    'actionFocus.current = { trigger: pending.trigger, phase: "loading" };',
    'if (pending.phase !== "loading") return;',
    "actionFocus.current = null;",
    "const active = document.activeElement;",
    "const onTrigger = active instanceof HTMLElement",
    "&& (active.dataset.contextEditAction !== undefined || active.dataset.contextEditReload !== undefined);",
    'const buttons = [...root.querySelectorAll<HTMLButtonElement>("[data-context-edit-action], [data-context-edit-reload]")];',
    'const trigger = buttons.find(button => pending.trigger === "reload"',
    "? button.dataset.contextEditReload !== undefined",
    ": button.dataset.contextEditAction === pending.trigger) ?? null;",
    "const fallback = buttons.find(button => !button.disabled) ?? null;",
    "const target = trigger !== null && !trigger.disabled ? trigger : fallback;",
    "if (!shouldFocusContextEditAction(target !== null, active === null || active === document.body, onTrigger)) return;",
    "target?.focus();",
    "}, [loading, saving]);",
    "<div className=\"context-edit-body\" ref={bodyRef}>",
    'data-context-edit-action="restore" onClick={() => void apply(record.originalText, "restore")}',
    'data-context-edit-action="exclude" onClick={() => void apply(null, "exclude")}',
    'data-context-edit-action="replace" onClick={() => void apply(draft, "replace")}',
    'data-context-edit-reload onClick={() => { actionFocus.current = { trigger: "reload", phase: "wait" }; void refresh(); }}',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusContextEditAction } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusContextEditAction(present, idle, onTrigger))));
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
        "actionFocus.current = { trigger, phase: \"wait\" };",
        "setSaving(true);",
        "提交时必须先记录回执，再进入保存态",
    )
    count += _expect_order(
        component,
        'actionFocus.current = { trigger: "reload", phase: "wait" };',
        "void refresh();",
        "重新读取时必须先记录回执，再发起读取",
    )
    count += _expect_order(
        component,
        'if (pending.phase !== "loading") return;',
        "actionFocus.current = null;",
        "写入 / 读取尚未真正进入加载态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "const fallback = buttons.find(button => !button.disabled) ?? null;",
        "target?.focus();",
        "结算时必须先选出可用目标，再交接焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count('data-context-edit-action') != 4,
        "动作标记应只出现在三个动作按钮与动作区选择器上",
    )
    _reject(
        component.count('data-context-edit-reload') != 2,
        "重新读取标记应只出现在该按钮与动作区选择器上",
    )
    _reject(
        component.count("shouldFocusContextEditAction(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("actionFocus.current = null;") != 1,
        "回执只应在结算一处清除",
    )
    _reject(
        'if (pending.phase !== "loading") return;' not in component,
        "必须见过写入 / 读取进入加载态，才能在回到终态时结算",
    )
    _reject(
        "const target = trigger !== null && !trigger.disabled ? trigger : fallback;" not in component,
        "触发按钮不可用时不能把焦点交给它，必须回退到可用按钮",
    )
    _reject(
        "buttons.find(button => !button.disabled) ?? null;" not in component,
        "触发按钮不可用时必须先找动作区第一个可用按钮",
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
        raise ValueError("Node 上下文编辑动作焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 上下文编辑动作焦点试算失败，请核对 Node.js 24+ 与 contextEditFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的上下文编辑动作焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回上下文编辑动作焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"上下文编辑动作焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"上下文编辑动作焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_context_edit_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_context_edit_focus.py")
    if "(#check_context_edit_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_context_edit_focus.py 链接")
    if "共 36 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_context_edit_focus.py 检查 31 项结构、6 项行为")


def check_context_edit_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_context_edit_focus()
    except (OSError, ValueError) as error:
        print(f"上下文编辑动作焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"上下文编辑动作焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
