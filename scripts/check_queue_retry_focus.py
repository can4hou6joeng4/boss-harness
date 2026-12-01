#!/usr/bin/env python3
"""核对队列单项重新排队成功后的键盘焦点落点。

`queueFocusAfterRetry.ts` 从当前列表里找出撤回前顺序中不存在的新项 id；
列表尚未刷新、旧项仍在或没有可识别新项时返回 undefined，由调用方等待或回退相邻条目。
`QueuePanel.tsx` 在发出单项重新排队前记录完整列表顺序，确认新项受理且旧项撤回后
把焦点交给新项的撤回按钮；列表未刷新时等待，用户已移开焦点时不抢占。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueFocusAfterRetry.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "focusAfterRetry,retryOrder"
AST_CALLS = "setFocusAfterRetry,retry"
AST_WATCH = "queueFocusAfterRetry,queueFocusAfterRemoval"
AST_RETRY_BODY = """\
const retired = focusAfterRetry;
if (!retired) return;
const active = document.activeElement;
const onTrigger = active instanceof HTMLElement && active.dataset.queueRetry === retired;
if (active !== null && active !== document.body && !onTrigger) { setFocusAfterRetry(null); return; }
const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
const target = queueFocusAfterRetry(retryOrder.current, ids, retired);
if (target) {
setFocusAfterRetry(null);
buttons.find(button => button.dataset.queueRemove === target)?.focus();
return;
}
if (ids.includes(retired) || items.some(item => item.id === retired)) return;
setFocusAfterRetry(null);
const fallback = queueFocusAfterRemoval(retryOrder.current, ids, retired);
if (fallback) buttons.find(button => button.dataset.queueRemove === fallback)?.focus();"""
AST_RETRY_ORDER = '[...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])] .map(element => element.dataset.queueItemId ?? "") .filter(Boolean)'

DATA_FRAGMENTS = (
    " * 队列项重新排队成功后要接管的键盘位置。",
    "export function queueFocusAfterRetry(",
    "  previous: readonly string[],",
    "  current: readonly string[],",
    "  retired: string,",
    "): string | undefined {",
    "const seen = new Set(previous);",
    "if (id !== retired && !seen.has(id)) return id;",
    "return undefined;",
)

PANEL_FRAGMENTS = (
    'import { queueFocusAfterRetry } from "../data/queueFocusAfterRetry";',
    "const retryOrder = useRef<string[]>([]);",
    "const [focusAfterRetry, setFocusAfterRetry] = useState<string | null>(null);",
    "const retired = focusAfterRetry;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.queueRetry === retired;",
    "if (active !== null && active !== document.body && !onTrigger) { setFocusAfterRetry(null); return; }",
    "const target = queueFocusAfterRetry(retryOrder.current, ids, retired);",
    "if (ids.includes(retired) || items.some(item => item.id === retired)) return;",
    "const fallback = queueFocusAfterRemoval(retryOrder.current, ids, retired);",
    "const retry = async (item: QueueItem, handoff = false):",
    'retryOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])]',
    'if (handoff && outcome.status === "done") setFocusAfterRetry(item.id);',
    "data-queue-retry={item.id}",
    "data-queue-item-id={item.id}",
    "void retry(item, true);",
)

AST_BODY = AST_RETRY_BODY
NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterRetry } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [["a", "b", "c"], ["a", "c", "n-b"], "b"],
  [["a"], ["n-a", "a"], "a"],
  [["a", "b"], ["a", "b"], "b"],
  [["a", "b"], ["a"], "b"],
  [["a"], ["n-1", "a", "n-2"], "a"],
  [["a", "b"], ["a", "b", "n-b"], "b"],
  [[], ["n"], "x"],
  [["a"], [], "a"],
];
process.stdout.write(JSON.stringify(cases.map(([previous, current, retired]) => queueFocusAfterRetry(previous, current, retired) ?? null)));
"""

EXPECTED = (
    "n-b", "n-a", None, None,
    "n-1", "n-b", "n", None,
)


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
    hook = _check_hook(report, "focusAfterRetry", "重新排队")
    if hook.get("body") != AST_BODY:
        raise ValueError("队列重新排队结算的语句序列与既有实现不一致")
    orders = [item for item in report.get("refAssignments", []) if item.get("ref") == "retryOrder"]
    if len(orders) != 1:
        raise ValueError(f"retryOrder.current 必须恰有一处赋值，实际 {len(orders)}")
    order = orders[0]
    if (order.get("container") != "retry" or order.get("ifCondition") != "handoff"
            or order.get("hookLine") is not None or order.get("rhs") != AST_RETRY_ORDER):
        raise ValueError("retryOrder.current 必须只在 retry 的 handoff 分支记录完整条目顺序")
    setters = [item for item in report.get("calls", []) if item.get("name") == "setFocusAfterRetry"]
    if len(setters) != 4:
        raise ValueError(f"setFocusAfterRetry 必须恰有 4 次调用，实际 {len(setters)}")
    arm = [item for item in setters if item.get("args") == ["item.id"]]
    if (len(arm) != 1 or arm[0].get("container") != "retry"
            or arm[0].get("ifCondition") != 'handoff && outcome.status === "done"'):
        raise ValueError("只有单项受理且旧项撤回后才记录待接管焦点")
    clears = [item for item in setters if item.get("args") == ["null"]]
    if len(clears) != 3 or any(item.get("hookLine") != hook.get("line") for item in clears):
        raise ValueError("三处清空必须都在重新排队结算 useLayoutEffect 内")
    retries = [item for item in report.get("calls", []) if item.get("name") == "retry"]
    if sorted(tuple(item.get("args", [])) for item in retries) != [("item",), ("item", "true")]:
        raise ValueError("retry 只能由批量入口与单项按钮各调用一次")
    handoff = [item for item in retries if item.get("args") == ["item", "true"]]
    if len(handoff) != 1 or handoff[0].get("container") is not None:
        raise ValueError("只有单项按钮的 JSX 处理器可以请求 handoff")
    buttons = [element for element in report.get("jsxElements", [])
               if "data-queue-retry" in element.get("attributes", {})]
    if len(buttons) != 1:
        raise ValueError(f"「重新排队」按钮必须恰有一处渲染，实际 {len(buttons)}")
    button = buttons[0]
    if (button.get("tag") != "button" or button.get("attributes", {}).get("data-queue-retry") != "item.id"
            or "retry(item, true)" not in button.get("handlers", {}).get("onClick", "")):
        raise ValueError("「重新排队」按钮必须携带条目 id 并调用 handoff 版 retry")
    imports = report.get("importSources", {})
    if imports.get("queueFocusAfterRetry") != "../data/queueFocusAfterRetry":
        raise ValueError("queueFocusAfterRetry 必须从对应模块导入")
    if imports.get("queueFocusAfterRemoval") != "../data/queueFocusAfterRemoval":
        raise ValueError("queueFocusAfterRemoval 必须从对应模块导入")
    _reject(any(item.get("name") in ("queueFocusAfterRetry", "queueFocusAfterRemoval")
                for item in report.get("watchShadowDeclarations", [])),
            "结算依赖的纯函数不得被组件内的同名声明遮蔽")
    return 20

def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _check_ast(_run_ast())

    retry = panel.index("const retry = async (item: QueueItem, handoff = false):")
    retry_end = panel.index("const retryAll = async () => {", retry)
    retry_block = panel[retry:retry_end]
    count += _expect_order(
        retry_block,
        "retryOrder.current = [",
        "actions.beginRetry(item.id);",
        "retry 需在发出前记录完整列表顺序",
    )
    count += _expect_order(
        retry_block,
        "setFocusAfterRetry(item.id);",
        'actions.settleRetry(item.id, notice ?? "");',
        "retry 需在结算在途状态前记录待接管焦点",
    )
    retry_all = panel.index("const retryAll = async () => {")
    slice_after = panel[retry_all:panel.index("const removeOne = async (item: QueueItem)", retry_all)]
    _reject("await retry(item);" not in slice_after, "批量重新排队必须调用不带 handoff 的 retry")
    count += 1
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("void retry(item, true);") != 1,
        "只有单项「重新排队」按钮可以请求焦点接管",
    )
    _reject(
        panel.count("await retry(item);") != 1,
        "批量重新排队必须且只能调用一次不带 handoff 的 retry",
    )
    _reject(
        panel.count("setFocusAfterRetry(null)") != 3,
        "`setFocusAfterRetry(null)` 应恰好出现 3 次（用户移开、成功落点、无新项回退）",
    )
    _reject(
        panel.count("data-queue-retry={item.id}") != 1,
        "「重新排队」按钮缺省只应渲染一次并携带条目 id",
    )
    _reject(
        panel.count("data-queue-item-id={item.id}") != 1,
        "队列条目只应渲染一个完整顺序标记",
    )
    _reject("focusAfterRetry.current" in panel, "焦点接管必须用 state 驱动重渲染，不能只存 ref")


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 队列重新排队焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列重新排队焦点试算失败，请核对 Node.js 24+ 与 queueFocusAfterRetry.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列重新排队焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回队列重新排队焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列重新排队焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列重新排队焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_queue_retry_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_retry_focus.py")
    if "(#check_queue_retry_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_retry_focus.py 链接")
    if "共 47 项结构、8 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_retry_focus.py 检查 27 项结构、8 项行为")


def check_queue_retry_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_retry_focus()
    except (OSError, ValueError) as error:
        print(f"队列重新排队焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列重新排队焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
