#!/usr/bin/env python3
"""核对平台登录引导动作结束后的键盘焦点。

平台登录引导的「打开浏览器」「取消本次登录」「重新打开」在请求期间禁用，
焦点从按钮退回页面；请求结束、按钮恢复或替换后焦点也不会回来。
`LoginChoice.tsx` 在点击时记录回执，等 `busy` 真正进入忙碌态、再回到终态后
结算：原按钮恢复可用时交回该按钮；取消成功后原按钮消失时回退到仍可用的
登录动作；焦点仍在页面根部或登录动作按钮时才接管，用户已移到别处时不抢占；
打开成功且面板展开导致动作区消失时不强行聚焦。`loginActionFocus.ts` 只表达
判定本身；这里静态核对模块与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/loginActionFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/LoginChoice.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 平台登录引导动作结束后的键盘焦点。",
    'export type LoginAction = "open" | "cancel" | "reopen";',
    "export function shouldFocusLoginAction(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusLoginAction } from "../data/loginActionFocus";',
    'import type { LoginAction } from "../data/loginActionFocus";',
    "/** 登录动作回执：请求期间按钮禁用，结束后把焦点交回相关动作。 */",
    'const actionFocus = useRef<{ trigger: LoginAction; phase: "wait" | "loading" } | null>(null);',
    "const actionButtons = useRef(new Map<LoginAction, HTMLButtonElement>());",
    'if (busy) { actionFocus.current = { ...pendingAction, phase: "loading" }; return; }',
    'if (pendingAction.phase !== "loading") return;',
    "// 取消成功时登录流程会把焦点交回输入框；这里不覆盖。",
    'if (pendingAction.trigger === "cancel" && status?.state === "cancelled") { actionFocus.current = null; return; }',
    "actionFocus.current = null;",
    "const onTrigger = current instanceof HTMLElement && current.dataset.loginAction !== undefined;",
    'const fallbackOrder: LoginAction[] = ["reopen", "open", "cancel"];',
    "const trigger = actionButtons.current.get(pendingAction.trigger) ?? null;",
    "const target = trigger !== null && !trigger.disabled ? trigger : fallback;",
    "if (!shouldFocusLoginAction(target !== null, current === null || current === document.body, onTrigger)) return;",
    "target?.focus();",
    "}, [busy, status?.state]);",
    'data-login-action="cancel"',
    'data-login-action="open"',
    'data-login-action="reopen"',
    'actionFocus.current = { trigger: "cancel", phase: "wait" };',
    'actionFocus.current = { trigger: "open", phase: "wait" };',
    'if (pending) actionFocus.current = { trigger: "open", phase: "wait" };',
    'actionFocus.current = { trigger: "reopen", phase: "wait" };',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusLoginAction } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusLoginAction(present, idle, onTrigger))));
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
        'actionFocus.current = { trigger: "cancel", phase: "wait" };',
        "onCancel();",
        "取消登录时必须先记录回执，再发起请求",
    )
    count += _expect_order(
        component,
        'if (busy) { actionFocus.current = { ...pendingAction, phase: "loading" }; return; }',
        'if (pendingAction.trigger === "cancel" && status?.state === "cancelled") { actionFocus.current = null; return; }',
        "请求尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "actionFocus.current = null;\n    const current = document.activeElement;",
        "target?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    count += _expect_order(
        component,
        "const trigger = actionButtons.current.get(pendingAction.trigger) ?? null;",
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
        component.count('data-login-action="') != 3,
        "登录动作标记应只出现在三个异步动作按钮上",
    )
    _reject(
        component.count("shouldFocusLoginAction(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("actionFocus.current = null;") != 2,
        "回执只能在跳过取消成功与结算两处清除",
    )
    _reject(
        component.count('ref={actionRef("') != 3,
        "三个登录动作按钮都必须保留引用，结算时才能核对可用性并交还焦点",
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
        raise ValueError("Node 登录动作焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 登录动作焦点试算失败，请核对 Node.js 24+ 与 loginActionFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的登录动作焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回登录动作焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"登录动作焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"登录动作焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_login_action_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_login_action_focus.py")
    if "(#check_login_action_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_login_action_focus.py 链接")
    if "共 35 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_login_action_focus.py 检查 35 项结构、6 项行为")


def check_login_action_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_login_action_focus()
    except (OSError, ValueError) as error:
        print(f"登录动作焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"登录动作焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
