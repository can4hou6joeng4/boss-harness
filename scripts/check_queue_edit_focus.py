#!/usr/bin/env python3
"""核对队列编辑框关闭后的键盘焦点落点。

`queueFocusAfterEdit.ts` 优先回到仍在列表中的原条目编辑入口，其次沿打开编辑前的
顺序回退相邻可编辑条目，没有可编辑条目时返回 undefined。
`QueuePanel.tsx` 记录打开编辑前的编辑按钮顺序，并监听 `editing` 从非空到空的过渡，
覆盖取消、保存与条目离开后的自动关闭；轮到结算时只在焦点已落到页面根部或编辑框
内部时接管，ModalSurface 已还给编辑入口或用户焦点在别处时不抢占。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueFocusAfterEdit.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "focusAfterEdit,editOrder,lastEditingId"
AST_CALLS = "setFocusAfterEdit,startEditing"
AST_WATCH = "queueFocusAfterEdit"
AST_EDIT_BODY = """\
const edited = focusAfterEdit;
if (!edited || editing !== null) return;
setFocusAfterEdit(null);
const active = document.activeElement;
if (active instanceof HTMLElement && active !== document.body && active.isConnected) return;
const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-edit]") ?? [])];
const ids = buttons.map(button => button.dataset.queueEdit ?? "").filter(Boolean);
const target = queueFocusAfterEdit(editOrder.current, ids, edited);
if (target) {
buttons.find(button => button.dataset.queueEdit === target)?.focus();
return;
}
removeListRef.current?.querySelector<HTMLButtonElement>("li button:not(:disabled)")?.focus();"""
AST_TRANSITION_FIRST = 'if (editing !== null) { lastEditingId.current = editing.item.id; return; }'
AST_TRANSITION_BODY = """\
if (editing !== null) { lastEditingId.current = editing.item.id; return; }
const edited = lastEditingId.current;
if (!edited) return;
lastEditingId.current = null;
setFocusAfterEdit(edited);"""
AST_EDIT_ORDER = '[...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-edit]") ?? [])] .map(element => element.dataset.queueEdit ?? "").filter(Boolean)'

DATA_FRAGMENTS = (
    " * 队列编辑框关闭后要接管的键盘位置。",
    "export function queueFocusAfterEdit(",
    "if (current.includes(edited)) return edited;",
    "const candidates = current.filter(id => id !== edited);",
    "if (!candidates.length) return undefined;",
    "const index = previous.indexOf(edited);",
    "return candidates[0];",
)

PANEL_FRAGMENTS = (
    'import { queueFocusAfterEdit } from "../data/queueFocusAfterEdit";',
    "const editOrder = useRef<string[]>([]);",
    "const lastEditingId = useRef<string | null>(null);",
    "const [focusAfterEdit, setFocusAfterEdit] = useState<string | null>(null);",
    'editOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-edit]") ?? [])]',
    "data-queue-edit={item.id}",
    "if (editing !== null) { lastEditingId.current = editing.item.id; return; }",
    "setFocusAfterEdit(edited);",
    "const edited = focusAfterEdit;",
    "if (!edited || editing !== null) return;",
    "setFocusAfterEdit(null);",
    "if (active instanceof HTMLElement && active !== document.body && active.isConnected) return;",
    "const target = queueFocusAfterEdit(editOrder.current, ids, edited);",
    "buttons.find(button => button.dataset.queueEdit === target)?.focus();",
    'removeListRef.current?.querySelector<HTMLButtonElement>("li button:not(:disabled)")?.focus();',
)

AST_BODY = AST_EDIT_BODY
NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterEdit } = await import(pathToFileURL(process.argv[1]).href);
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[2]).href);
const cases = [
  [["a", "b", "c"], ["a", "b", "c"], "b"],
  [["a", "b", "c"], ["a", "c"], "b"],
  [["a", "b", "c"], ["a", "b"], "c"],
  [["a", "b"], [], "a"],
  [["a"], ["x"], "a"],
];
for (const [index, [previous, current, edited]] of cases.entries()) {
  if (current.includes(edited)) continue;
  const edit = queueFocusAfterEdit(previous, current, edited) ?? null;
  const removal = queueFocusAfterRemoval(previous, current, edited) ?? null;
  if (edit !== removal) throw new Error(`编辑与撤回回退第 ${index + 1} 个用例不一致：${edit} / ${removal}`);
}
process.stdout.write(JSON.stringify(cases.map(([previous, current, edited]) => queueFocusAfterEdit(previous, current, edited) ?? null)));
"""

EXPECTED = ("b", "c", "b", None, "x")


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


def _run_ast() -> dict:
    try:
        result = subprocess.run(
            ["node", str(ROOT / AST_SCRIPT), str(ROOT / PANEL), "QueuePanel", AST_REFS, AST_CALLS, AST_WATCH],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 队列焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列焦点 AST 分析失败，请核对 Node.js 24+ 与 scripts/queue_focus_ast.mjs"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列焦点 AST 报告") from None
    if not isinstance(report, dict):
        raise ValueError("Node 返回的队列焦点 AST 报告不是对象")
    if "error" in report:
        raise ValueError(f"队列焦点 AST 分析失败：{report['error']}")
    return report


def _check_hook(report: dict, binding: str, label: str) -> dict:
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", [])
              if any(item.get("identifier") == binding for item in hook.get("firstBindings", []))]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 {binding} 的{label}结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            f"{label}结算 useLayoutEffect 之前不得有顶层 return")
    panel_return = report.get("panelReturnLine")
    if panel_return is None or hook.get("line", 0) >= panel_return:
        raise ValueError(f"{label}结算 useLayoutEffect 必须先于面板卸载早退")
    _reject(any(any(item.get("identifier") == binding for item in nested.get("firstBindings", []))
                for nested in report.get("nestedHooks", [])),
            f"{label}结算 useLayoutEffect 不能嵌在函数或条件里")
    return hook

def _check_ast(report: dict) -> int:
    hook = _check_hook(report, "focusAfterEdit", "队列编辑")
    if hook.get("body") != AST_BODY:
        raise ValueError("队列编辑结算的语句序列与既有实现不一致")
    transitions = [item for item in report.get("directHooks", [])
                   if item.get("firstStatement") == AST_TRANSITION_FIRST]
    if len(transitions) != 1:
        raise ValueError(f"编辑框关闭过渡必须恰有一处直接 useLayoutEffect，实际 {len(transitions)}")
    transition = transitions[0]
    if transition.get("body") != AST_TRANSITION_BODY:
        raise ValueError("编辑框关闭过渡的语句序列与既有实现不一致")
    panel_return = report.get("panelReturnLine")
    if panel_return is None or transition.get("line", 0) >= panel_return:
        raise ValueError("编辑框关闭过渡必须先于面板卸载早退")
    orders = [item for item in report.get("refAssignments", []) if item.get("ref") == "editOrder"]
    if len(orders) != 1:
        raise ValueError(f"editOrder.current 必须恰有一处赋值，实际 {len(orders)}")
    order = orders[0]
    if (order.get("container") != "startEditing" or order.get("ifCondition") is not None
            or order.get("hookLine") is not None or order.get("rhs") != AST_EDIT_ORDER):
        raise ValueError("editOrder.current 必须只在 startEditing 打开编辑框前记录按钮顺序")
    setters = [item for item in report.get("calls", []) if item.get("name") == "setFocusAfterEdit"]
    if len(setters) != 2:
        raise ValueError(f"setFocusAfterEdit 必须恰有 2 次调用，实际 {len(setters)}")
    handoff = [item for item in setters if item.get("args") == ["edited"]]
    clears = [item for item in setters if item.get("args") == ["null"]]
    if len(handoff) != 1 or handoff[0].get("hookLine") != transition.get("line"):
        raise ValueError("编辑框关闭过渡必须把条目 id 交给结算 useLayoutEffect")
    if len(clears) != 1 or clears[0].get("hookLine") != hook.get("line"):
        raise ValueError("待结算标记必须在结算 useLayoutEffect 入口消费一次")
    edits = [item for item in report.get("refAssignments", []) if item.get("ref") == "lastEditingId"]
    if len(edits) != 2:
        raise ValueError(f"lastEditingId.current 必须恰有两处赋值，实际 {len(edits)}")
    record = [item for item in edits if item.get("rhs") == "editing.item.id"]
    reset = [item for item in edits if item.get("rhs") == "null"]
    if (len(record) != 1 or record[0].get("ifCondition") != "editing !== null"
            or record[0].get("hookLine") != transition.get("line")
            or len(reset) != 1 or reset[0].get("hookLine") != transition.get("line")):
        raise ValueError("编辑框关闭过渡必须记录条目 id 并在消费后清空")
    starts = [item for item in report.get("calls", []) if item.get("name") == "startEditing"]
    if len(starts) != 1 or starts[0].get("args") != ["item"] or starts[0].get("container") is not None:
        raise ValueError("startEditing 只能由单项按钮的 JSX 处理器调用一次")
    buttons = [element for element in report.get("jsxElements", [])
               if "data-queue-edit" in element.get("attributes", {})]
    if len(buttons) != 1:
        raise ValueError(f"「编辑」按钮必须恰有一处渲染，实际 {len(buttons)}")
    button = buttons[0]
    if (button.get("tag") != "button" or button.get("attributes", {}).get("data-queue-edit") != "item.id"
            or "startEditing(item)" not in button.get("handlers", {}).get("onClick", "")):
        raise ValueError("「编辑」按钮必须携带条目 id 并调用 startEditing")
    imports = report.get("importSources", {})
    if imports.get("queueFocusAfterEdit") != "../data/queueFocusAfterEdit":
        raise ValueError("queueFocusAfterEdit 必须从对应模块导入")
    _reject(any(item.get("name") == "queueFocusAfterEdit"
                for item in report.get("watchShadowDeclarations", [])),
            "结算依赖的纯函数不得被组件内的同名声明遮蔽")
    return 21

def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _check_ast(_run_ast())

    start_editing = panel.index("const startEditing = async (item: QueueItem) => {")
    close_edit = panel.index("const closeEdit = () => {", start_editing)
    count += _expect_order(
        panel[start_editing:close_edit],
        "editOrder.current =",
        "if (!item.inputTruncated)",
        "打开编辑前需先记录编辑按钮顺序，截断项读取全文前也不例外",
    )

    transition = panel.index("if (editing !== null) { lastEditingId.current = editing.item.id; return; }")
    consume = panel.index("const edited = focusAfterEdit;")
    _reject(consume < transition, "编辑框关闭过渡必须先于焦点结算")
    count += 1

    early_return = panel.index("if (!items.length && skipped <= 0 && !editing && !removeTarget && !removeTargets) return null;")
    _reject(consume > early_return, "编辑焦点结算必须先于面板卸载早退，否则队列清空时不会执行")
    _reject(transition > early_return, "编辑框关闭过渡必须先于面板卸载早退")
    count += 2
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("queueFocusAfterEdit(") != 1,
        "编辑焦点落点只能经由 queueFocusAfterEdit 试算一次",
    )
    _reject(
        panel.count("setFocusAfterEdit(null)") != 1,
        "待结算标记应在 effect 入口消费一次",
    )
    _reject(
        panel.count("data-queue-edit]") < 1,
        "编辑焦点回退必须读取仍可编辑的条目",
    )
    _reject(
        panel.count("syncQueueEditDialog(") != 1,
        "条目离开后的自动关闭路径必须保留",
    )


def _run_node(target: Path) -> list:
    removal = ROOT / "apps/desktop/src/renderer/src/data/queueFocusAfterRemoval.ts"
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target), str(removal)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 编辑焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 编辑焦点试算失败，请核对 Node.js 24+ 与 queueFocusAfterEdit.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的编辑焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回编辑焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"编辑焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"编辑焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_queue_edit_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_edit_focus.py")
    if "(#check_queue_edit_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_edit_focus.py 链接")
    if "共 47 项结构、5 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_edit_focus.py 检查 26 项结构、5 项行为")


def check_queue_edit_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_edit_focus()
    except (OSError, ValueError) as error:
        print(f"队列编辑焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列编辑焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
