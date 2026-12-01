#!/usr/bin/env python3
"""核对连接动作结束后的键盘焦点。

设置弹窗「连接」分区的「重新连接」「检查本机」「测试模型」「验证账号」
「刷新结果」与「运行自检」在请求期间禁用并显示进行中的文案；期间焦点从按钮
退回设置弹窗根部，进入终态（成功、失败）后也不会回来。`ConnectionSettings.tsx`
在动作触发时记录回执，等请求真正进入忙碌态、再回到终态后结算：本次触发的按钮
恢复可用时交回该按钮，因状态变化不再保留（如重连成功后按钮消失）时优先交给
持续可用的自检按钮，否则交给动作区第一个其它可用按钮；焦点仍在弹窗根部或某个连接动作按钮时才接管，用户已移到别处时
不抢占。`connectionActionFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用
Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/connectionActionFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 连接动作（重新连接、检查本机 / 模型 / 账号、刷新结果、运行自检）结束后是否把",
    'export type ConnectionAction = "local" | "model" | "platform" | "reconnect" | "refresh" | "manual";',
    "export function shouldFocusConnectionAction(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusConnectionAction, type ConnectionAction } from "../data/connectionActionFocus";',
    "  // 结算连接动作回执：等按钮真正进入禁用态，再在终态恢复后把焦点交回本次触发的",
    'const actionFocus = useRef<{ trigger: ConnectionAction; phase: "wait" | "loading"; fallbackOnly?: boolean } | null>(null);',
    "const actionButtons = useRef(new Map<ConnectionAction, HTMLButtonElement>());",
    "const actionBusy = requesting || reconnecting || manualChecking;",
    "const pending = actionFocus.current;",
    'if (actionBusy) { actionFocus.current = { ...pending, phase: "loading" }; return; }',
    'if (pending.phase !== "loading") return;',
    "actionFocus.current = null;",
    "const active = document.activeElement;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.connectionAction !== undefined;",
    'const order: ConnectionAction[] = ["local", "model", "platform", "reconnect", "refresh", "manual"];',
    "const trigger = actionButtons.current.get(pending.trigger) ?? null;",
    "const manual = actionButtons.current.get(\"manual\") ?? null;",
    "const fallback = (pending.fallbackOnly && manual !== null && !manual.disabled ? manual : null)",
    "      ?? buttons.find(button => button !== trigger && !button.disabled) ?? null;",
    "const target = trigger !== null && !trigger.disabled && !pending.fallbackOnly ? trigger : fallback;",
    "if (!shouldFocusConnectionAction(target !== null, active === null || active === document.body, onTrigger)) return;",
    "target?.focus();",
    "}, [actionBusy]);",
    'data-connection-action="reconnect"',
    'data-connection-action={row.target}',
    'data-connection-action="refresh"',
    'data-connection-action="manual"',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusConnectionAction } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusConnectionAction(present, idle, onTrigger))));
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
        'actionFocus.current = { trigger: "reconnect", phase: "wait" };',
        "setReconnecting(true);",
        "重新连接时必须先记录回执，再进入连接态",
    )
    count += _expect_order(
        component,
        'actionFocus.current = { trigger: row.target, phase: "wait" };',
        "void fetchReport(row.target);",
        "单项检查时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'actionFocus.current = { trigger: "refresh", phase: "wait" };',
        "void fetchReport();",
        "刷新结果时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'actionFocus.current = { trigger: "manual", phase: "wait" };',
        "setManualChecking(true);",
        "运行自检时必须先记录回执，再进入自检态",
    )
    count += _expect_order(
        component,
        'if (pending.phase !== "loading") return;',
        "actionFocus.current = null;",
        "请求尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-connection-action") != 4,
        "连接动作标记应只出现在四个动作按钮组上（重连、单项检查、刷新、自检）",
    )
    _reject(
        component.count("shouldFocusConnectionAction(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("actionFocus.current = null;") != 1,
        "回执只应在结算一处清除",
    )
    _reject(
        'if (pending.phase !== "loading") return;' not in component,
        "必须见过请求进入忙碌态，才能在回到终态时结算",
    )
    _reject(
        "const target = trigger !== null && !trigger.disabled && !pending.fallbackOnly ? trigger : fallback;" not in component,
        "触发按钮不可用时不能把焦点交给它，必须回退到可用按钮",
    )
    _reject(
        "const fallback = (pending.fallbackOnly && manual !== null && !manual.disabled ? manual : null)\n      ?? buttons.find(button => button !== trigger && !button.disabled) ?? null;" not in component,
        "触发按钮不可用或不再保留时，必须先考虑持续可用的自检按钮，再找其它可用按钮",
    )
    _reject(
        "void fetchReport(row.target);" not in component or "actionFocus.current = { trigger: row.target" not in component,
        "单项检查必须记录回执并保留原始请求",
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
        raise ValueError("Node 连接动作焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 连接动作焦点试算失败，请核对 Node.js 24+ 与 connectionActionFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的连接动作焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回连接动作焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"连接动作焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"连接动作焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_connection_action_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_connection_action_focus.py")
    if "(#check_connection_action_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_connection_action_focus.py 链接")
    if "共 36 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_connection_action_focus.py 检查 33 项结构、6 项行为")


def check_connection_action_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_connection_action_focus()
    except (OSError, ValueError) as error:
        print(f"连接动作焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"连接动作焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
