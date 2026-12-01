#!/usr/bin/env python3
"""核对会话上下文面板动作结束后的键盘焦点。

会话上下文面板的「刷新预算」「核对摘要状态」「生成整理计划」「开始压缩」
「取消压缩」在动作期间禁用或整块替换，焦点从按钮退回页面；动作结束、控件
恢复或替换后焦点也不会回来。`ContextPanel.tsx` 在点击时记录回执，等对应的
忙碌态（`reading` / `planning` / `starting` / `cancelInFlight`）真正出现、
再回到终态后结算：原按钮恢复可用时交回该按钮；「开始压缩」后计划区被任务区
替换、「取消压缩」后任务结束导致按钮消失时，回退到仍可用的读取动作；焦点
仍在页面根部或相关动作按钮时才接管，用户已移到别处时不抢占。
`contextPanelFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node
加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/contextPanelFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/ContextPanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 会话上下文面板动作结束后的键盘焦点。",
    'export type ContextPanelAction = "refresh" | "recheck" | "plan" | "start" | "cancel";',
    "export function shouldFocusContextPanelAction(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusContextPanelAction } from "../data/contextPanelFocus";',
    'import type { ContextPanelAction } from "../data/contextPanelFocus";',
    "/** 面板动作回执：动作期间按钮禁用或整块替换，结束后把焦点交回相关按钮。 */",
    'const actionFocus = useRef<{ trigger: ContextPanelAction; phase: "wait" | "loading" } | null>(null);',
    "const actionButtons = useRef(new Map<ContextPanelAction, HTMLButtonElement>());",
    "const actionBusy = props.state.reading || props.state.planning || props.state.starting || props.state.cancelInFlight;",
    'if (actionBusy) { actionFocus.current = { ...pending, phase: "loading" }; return; }',
    'if (pending.phase !== "loading") return;',
    "actionFocus.current = null;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.contextPanelAction !== undefined;",
    'const fallbackOrder: ContextPanelAction[] = ["recheck", "refresh", "plan", "start", "cancel"];',
    "const trigger = actionButtons.current.get(pending.trigger) ?? null;",
    "const target = trigger !== null && !trigger.disabled ? trigger : fallback;",
    "if (!shouldFocusContextPanelAction(target !== null, active === null || active === document.body, onTrigger)) return;",
    "target?.focus();",
    "}, [actionBusy, props.isOpen]);",
    'data-context-panel-action="refresh"',
    'data-context-panel-action="recheck"',
    'data-context-panel-action="plan"',
    'data-context-panel-action="start"',
    'data-context-panel-action="cancel"',
    'actionFocus.current = { trigger: "refresh", phase: "wait" };',
    'actionFocus.current = { trigger: "recheck", phase: "wait" };',
    'actionFocus.current = { trigger: "plan", phase: "wait" };',
    'actionFocus.current = { trigger: "start", phase: "wait" };',
    'actionFocus.current = { trigger: "cancel", phase: "wait" };',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusContextPanelAction } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusContextPanelAction(present, idle, onTrigger))));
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
        'actionFocus.current = { trigger: "start", phase: "wait" };',
        "props.onStart();",
        "开始压缩时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'if (actionBusy) { actionFocus.current = { ...pending, phase: "loading" }; return; }',
        'if (pending.phase !== "loading") return;\n    actionFocus.current = null;',
        "动作尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "actionFocus.current = null;\n    const active = document.activeElement;",
        "target?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    count += _expect_order(
        component,
        "const trigger = actionButtons.current.get(pending.trigger) ?? null;",
        "const target = trigger !== null && !trigger.disabled ? trigger : fallback;",
        "回退目标必须避开原按钮并核对可用性",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count('data-context-panel-action="') != 5,
        "面板动作标记应只出现在五个动作按钮上",
    )
    _reject(
        component.count("shouldFocusContextPanelAction(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("actionFocus.current = null;") != 2,
        "回执只能在关闭面板与结算两处清除",
    )
    _reject(
        component.count('ref={actionRef("') != 5,
        "五个动作按钮都必须保留引用，结算时才能核对可用性并交还焦点",
    )
    _reject(
        "trigger !== null && !trigger.disabled" not in component,
        "原按钮不存在或不可用时不能把焦点交给它",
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
        raise ValueError("Node 上下文面板焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 上下文面板焦点试算失败，请核对 Node.js 24+ 与 contextPanelFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的上下文面板焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回上下文面板焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"上下文面板焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"上下文面板焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_context_panel_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_context_panel_focus.py")
    if "(#check_context_panel_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_context_panel_focus.py 链接")
    if "共 37 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_context_panel_focus.py 检查 37 项结构、6 项行为")


def check_context_panel_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_context_panel_focus()
    except (OSError, ValueError) as error:
        print(f"上下文面板焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"上下文面板焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
