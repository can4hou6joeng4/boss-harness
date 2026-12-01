#!/usr/bin/env python3
"""核对关闭会话内查找栏后的键盘焦点交接。

查找栏打开时输入框持有焦点，关闭时随 `findOpen` 一起卸载，浏览器把焦点移交
给页面根部；此后继续打字不会进入输入框。`ConversationArea.tsx` 在首次按 ⌘F
打开前记录当前焦点元素，关闭后用 `useLayoutEffect` 结算：打开前元素仍挂载就
交回它，已不存在则回退到会话输入框；焦点已被用户移到别处时不抢占。
`findCloseFocus.ts` 只表达去向判定本身；这里静态核对模块与接线，并用 Node
加载真实纯函数试算四种组合。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/findCloseFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_COMPONENT = "ConversationArea"
AST_REFS = "findReturnFocus"
AST_CALLS = "findCloseFocusPlan,setFindOpen"

AST_BODY = """if (findOpen) { findWasOpen.current = true; return; }
if (!findWasOpen.current) return;
findWasOpen.current = false;
const captured = findReturnFocus.current;
findReturnFocus.current = null;
const active = document.activeElement;
const plan = findCloseFocusPlan({
returnTargetReady: captured !== null && captured.isConnected,
activeLost: active === null || active === document.body || !active.isConnected,
});
if (plan === "keep") return;
if (plan === "return" && captured) {
captured.focus();
if (document.activeElement === captured) return;
}
textareaRef.current?.focus();"""

DATA_FRAGMENTS = (
    "/** 关闭查找栏后的焦点去向：交回打开前元素、交给会话输入框，或保持用户当前位置。 */",
    'export type FindCloseFocusPlan = "return" | "composer" | "keep";',
    "export interface FindCloseFocusInput {",
    "  returnTargetReady: boolean;",
    "  activeLost: boolean;",
    "export function findCloseFocusPlan(input: FindCloseFocusInput): FindCloseFocusPlan {",
    '  if (!input.activeLost) return "keep";',
    '  return input.returnTargetReady ? "return" : "composer";',
)

CAPTURE_BLOCK = """      if (!findOpen) {
        const active = document.activeElement;
        findReturnFocus.current = active instanceof HTMLElement && active !== document.body ? active : null;
      }"""

COMPONENT_FRAGMENTS = (
    'import { findCloseFocusPlan } from "../data/findCloseFocus";',
    "// 记录打开前的焦点元素：关闭时查找输入框随查找栏卸载，据此把键盘焦点交还。",
    CAPTURE_BLOCK,
    "/** 关闭查找栏后的焦点回执：查找输入框随查找栏卸载，据此把焦点交还打开前的元素。 */",
    "const findReturnFocus = useRef<HTMLElement | null>(null);",
    "const findWasOpen = useRef(false);",
    "if (findOpen) { findWasOpen.current = true; return; }",
    "if (!findWasOpen.current) return;",
    "findWasOpen.current = false;",
    "const captured = findReturnFocus.current;",
    "findReturnFocus.current = null;",
    "const plan = findCloseFocusPlan({",
    "returnTargetReady: captured !== null && captured.isConnected,",
    "activeLost: active === null || active === document.body || !active.isConnected,",
    "});",
    'if (plan === "keep") return;',
    'if (plan === "return" && captured) {',
    "captured.focus();",
    "if (document.activeElement === captured) return;",
    "textareaRef.current?.focus();",
    "}, [findOpen]);",
)

ORDERED = (
    # 关闭查找栏时持有焦点的输入框被卸载，浏览器把焦点移交给页面根部；交还打开前的元素，
    (
        "// 关闭查找栏时持有焦点的输入框被卸载，浏览器把焦点移交给页面根部；交还打开前的元素，",
        "useLayoutEffect(() => {",
        "if (findOpen) { findWasOpen.current = true; return; }",
    ),
    # 先记录回执再打开：重复按 ⌘F 不覆盖首次记录的打开前焦点。
    (
        "// 记录打开前的焦点元素：关闭时查找输入框随查找栏卸载，据此把键盘焦点交还。",
        "if (!findOpen) {",
        "findReturnFocus.current = active instanceof HTMLElement && active !== document.body ? active : null;",
        "setFindOpen(true);",
    ),
    # 结算顺序：确认经历过打开 → 取回执并清空 → 判定去向 → 交还 → 失败才回退输入框。
    (
        "if (findOpen) { findWasOpen.current = true; return; }",
        "if (!findWasOpen.current) return;",
        "findWasOpen.current = false;",
        "const captured = findReturnFocus.current;",
        "findReturnFocus.current = null;",
        "const plan = findCloseFocusPlan({",
        'if (plan === "keep") return;',
        'if (plan === "return" && captured) {',
        "captured.focus();",
        "if (document.activeElement === captured) return;",
        "textareaRef.current?.focus();",
    ),
    # 去向判定：只有回执元素仍挂载时才交回它，否则交给输入框。
    (
        "returnTargetReady: captured !== null && captured.isConnected,",
        "activeLost: active === null || active === document.body || !active.isConnected,",
    ),
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { findCloseFocusPlan } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true],
  [true, false],
  [false, true],
  [false, false],
];
process.stdout.write(JSON.stringify(cases.map(([returnTargetReady, activeLost]) => findCloseFocusPlan({ returnTargetReady, activeLost }))));
"""

EXPECTED = ("return", "keep", "composer", "keep")


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ValueError(message)


def _check_structure() -> int:
    component = _read(COMPONENT)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    for group in ORDERED:
        count += _ordered(group, component, COMPONENT)
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "HTMLElement", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或执行聚焦：出现 {banned}")
    _reject(
        component.count("findReturnFocus.current =") != 2,
        "回执只应在打开前记录一次、结算时清空一次",
    )
    _reject(
        component.count("findWasOpen.current = true;") != 1
        or component.count("findWasOpen.current = false;") != 1,
        "打开标记只应在结算钩子的一处置位与一处清空",
    )
    _reject(
        component.count("findCloseFocusPlan(") != 1,
        "去向判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("setFindOpen(false)") != 1,
        "查找栏只应有一个关闭入口",
    )
    start = component.index("const closeFind = () => {")
    end = component.index("};", start)
    close_body = component[start:end]
    _reject(
        ".focus(" in close_body or "findReturnFocus" in close_body or "findCloseFocusPlan" in close_body,
        "关闭函数只改状态，焦点结算必须由 effect 按回执完成",
    )
    _reject(
        "const active = document.activeElement;" not in component,
        "结算时必须读取当前焦点，判断是否已经丢失",
    )
    _reject(
        "if (document.activeElement === captured) return;" not in component,
        "交回失败时必须继续回退到会话输入框，不能停在页面根部",
    )


def _run_ast() -> dict:
    try:
        result = subprocess.run(
            ["node", str(ROOT / AST_SCRIPT), COMPONENT, AST_COMPONENT, AST_REFS, AST_CALLS],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=120,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 查找栏焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 查找栏焦点 AST 分析失败，请核对 Node.js 24+ 与 typescript 依赖"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的查找栏焦点 AST 结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回查找栏焦点 AST 对象")
    if payload.get("error"):
        raise ValueError(f"查找栏焦点 AST 分析失败：{payload['error']}")
    return payload


def _check_ast() -> int:
    facts = _run_ast()
    _reject(facts.get("hookImportSource") != "react", "useLayoutEffect 必须从 react 导入")
    _reject(
        facts.get("hookLocalNames") != ["useLayoutEffect"],
        "useLayoutEffect 的本地名应只有 useLayoutEffect",
    )
    _reject(bool(facts.get("hookShadowDeclarations")), "组件内不得声明同名 useLayoutEffect")
    _reject(
        bool(facts.get("nestedHooks")),
        "结算钩子必须直接出现在组件函数体，不能嵌套在条件或函数里",
    )
    hooks = facts.get("directHooks")
    if not isinstance(hooks, list):
        raise ValueError("AST 结果缺少 directHooks")
    matches = [hook for hook in hooks if hook.get("body") == AST_BODY]
    _reject(len(matches) != 1, "结算语句序列必须逐字一致且恰有一处直接 useLayoutEffect")
    settlement = matches[0].get("line")
    returns = facts.get("topLevelReturns") or []
    _reject(
        any(item.get("line", 0) < settlement for item in returns),
        "结算钩子必须位于组件任何顶层 return 之前",
    )

    assignments = facts.get("refAssignments")
    if not isinstance(assignments, list):
        raise ValueError("AST 结果缺少 refAssignments")
    captures = [
        item for item in assignments
        if item.get("ref") == "findReturnFocus" and item.get("rhs") != "null"
    ]
    clears = [
        item for item in assignments
        if item.get("ref") == "findReturnFocus" and item.get("rhs") == "null"
    ]
    _reject(
        len(captures) != 1
        or captures[0].get("container") != "handle"
        or captures[0].get("ifCondition") != "!findOpen",
        "打开前的焦点回执必须唯一记录在 ⌘F 处理器的 !findOpen 分支",
    )
    _reject(
        len(clears) != 1 or clears[0].get("hookLine") != settlement,
        "回执只能在结算钩子内清空一次",
    )

    calls = facts.get("calls")
    if not isinstance(calls, list):
        raise ValueError("AST 结果缺少 calls")
    opens = [
        item for item in calls
        if item.get("name") == "setFindOpen" and item.get("args") == ["true"]
    ]
    closes = [
        item for item in calls
        if item.get("name") == "setFindOpen" and item.get("args") == ["false"]
    ]
    _reject(len(opens) != 1, "查找栏只应有一个打开入口")
    _reject(
        len(closes) != 1 or closes[0].get("container") != "closeFind",
        "查找栏关闭入口必须唯一且位于 closeFind",
    )
    _reject(
        captures[0].get("line", 0) >= opens[0].get("line", 0),
        "必须先记录打开前的焦点，再打开查找栏",
    )
    plans = [item for item in calls if item.get("name") == "findCloseFocusPlan"]
    _reject(
        len(plans) != 1 or plans[0].get("hookLine") != settlement,
        "去向判定必须恰有一处且在结算钩子内",
    )
    return 12


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 查找关闭焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 查找关闭焦点试算失败，请核对 Node.js 24+ 与 findCloseFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的查找关闭焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回查找关闭焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"查找关闭焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"查找关闭焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_find_close_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_find_close_focus.py")
    if "(#check_find_close_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_find_close_focus.py 链接")
    if "共 61 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_find_close_focus.py 检查 61 项结构、4 项行为")


def check_find_close_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    structure += _check_ast()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_find_close_focus()
    except (OSError, ValueError) as error:
        print(f"查找关闭焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"查找关闭焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
