#!/usr/bin/env python3
"""核对队列项转为 steering 成功后的键盘焦点落点。

`queueFocusAfterSteer.ts` 在条目仍可撤回时返回原 id，否则返回 undefined，
由调用方沿转换前顺序回退相邻条目。
`QueuePanel.tsx` 在发出转换前记录完整列表顺序，内核确认转换后等待原
「转为当前回合」按钮消失，再把焦点交给该条目的撤回按钮；条目已离开列表时
回退相邻条目，用户已移开焦点时不抢占，拒绝与未确认保留原按钮。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueFocusAfterSteer.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "focusAfterSteer,steerOrder"
AST_CALLS = "setFocusAfterSteer,steer"
AST_WATCH = "queueFocusAfterSteer,queueFocusAfterRemoval"
AST_STEER_BODY = """\
const steered = focusAfterSteer;
if (!steered) return;
const active = document.activeElement;
const onTrigger = active instanceof HTMLElement && active.dataset.queueSteer === steered;
if (active !== null && active !== document.body && !onTrigger) { setFocusAfterSteer(null); return; }
if (removeListRef.current?.querySelector(`[data-queue-steer="${steered}"]`)) return;
const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
setFocusAfterSteer(null);
const own = queueFocusAfterSteer(ids, steered);
if (own) {
buttons.find(button => button.dataset.queueRemove === own)?.focus();
return;
}
const fallback = queueFocusAfterRemoval(steerOrder.current, ids, steered);
if (fallback) buttons.find(button => button.dataset.queueRemove === fallback)?.focus();"""
AST_STEER_ORDER = '[...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])] .map(element => element.dataset.queueItemId ?? "") .filter(Boolean)'

DATA_FRAGMENTS = (
    " * 队列项转为 steering 成功后要接管的键盘位置。",
    "export function queueFocusAfterSteer(",
    "  current: readonly string[],",
    "  steered: string,",
    "): string | undefined {",
    "return current.includes(steered) ? steered : undefined;",
)

PANEL_FRAGMENTS = (
    'import { queueFocusAfterSteer } from "../data/queueFocusAfterSteer";',
    "const steerOrder = useRef<string[]>([]);",
    "const [focusAfterSteer, setFocusAfterSteer] = useState<string | null>(null);",
    "const steered = focusAfterSteer;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.queueSteer === steered;",
    "if (active !== null && active !== document.body && !onTrigger) { setFocusAfterSteer(null); return; }",
    'if (removeListRef.current?.querySelector(`[data-queue-steer="${steered}"]`)) return;',
    "const own = queueFocusAfterSteer(ids, steered);",
    "const fallback = queueFocusAfterRemoval(steerOrder.current, ids, steered);",
    'steerOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLElement>("[data-queue-item-id]") ?? [])]',
    'if (outcome.status === "done") setFocusAfterSteer(item.id);',
    "data-queue-steer={item.id}",
)

AST_BODY = AST_STEER_BODY
NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterSteer } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [["a", "b", "c"], "b"],
  [["a", "c"], "b"],
  [[], "b"],
  [["a"], "a"],
];
process.stdout.write(JSON.stringify(cases.map(([current, steered]) => queueFocusAfterSteer(current, steered) ?? null)));
"""

EXPECTED = ("b", None, None, "a")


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
    hook = _check_hook(report, "focusAfterSteer", "队列转换")
    if hook.get("body") != AST_BODY:
        raise ValueError("队列转换结算的语句序列与既有实现不一致")
    orders = [item for item in report.get("refAssignments", []) if item.get("ref") == "steerOrder"]
    if len(orders) != 1:
        raise ValueError(f"steerOrder.current 必须恰有一处赋值，实际 {len(orders)}")
    order = orders[0]
    if (order.get("container") != "steer" or order.get("ifCondition") is not None
            or order.get("hookLine") is not None or order.get("rhs") != AST_STEER_ORDER):
        raise ValueError("steerOrder.current 必须只在 steer 发出前记录完整条目顺序")
    setters = [item for item in report.get("calls", []) if item.get("name") == "setFocusAfterSteer"]
    if len(setters) != 3:
        raise ValueError(f"setFocusAfterSteer 必须恰有 3 次调用，实际 {len(setters)}")
    arm = [item for item in setters if item.get("args") == ["item.id"]]
    if (len(arm) != 1 or arm[0].get("container") != "steer"
            or arm[0].get("ifCondition") != 'outcome.status === "done"'):
        raise ValueError("只有内核确认转换后才记录待接管焦点")
    clears = [item for item in setters if item.get("args") == ["null"]]
    if len(clears) != 2 or any(item.get("hookLine") != hook.get("line") for item in clears):
        raise ValueError("两处清空必须都在队列转换结算 useLayoutEffect 内")
    steers = [item for item in report.get("calls", []) if item.get("name") == "steer"]
    if len(steers) != 1 or steers[0].get("args") != ["item"] or steers[0].get("container") is not None:
        raise ValueError("steer 只能由单项按钮的 JSX 处理器调用一次")
    buttons = [element for element in report.get("jsxElements", [])
               if "data-queue-steer" in element.get("attributes", {})]
    if len(buttons) != 1:
        raise ValueError(f"「转为当前回合」按钮必须恰有一处渲染，实际 {len(buttons)}")
    button = buttons[0]
    if (button.get("tag") != "button" or button.get("attributes", {}).get("data-queue-steer") != "item.id"
            or "steer(item)" not in button.get("handlers", {}).get("onClick", "")):
        raise ValueError("「转为当前回合」按钮必须携带条目 id 并调用 steer")
    imports = report.get("importSources", {})
    if imports.get("queueFocusAfterSteer") != "../data/queueFocusAfterSteer":
        raise ValueError("queueFocusAfterSteer 必须从对应模块导入")
    if imports.get("queueFocusAfterRemoval") != "../data/queueFocusAfterRemoval":
        raise ValueError("queueFocusAfterRemoval 必须从对应模块导入")
    _reject(any(item.get("name") in ("queueFocusAfterSteer", "queueFocusAfterRemoval")
                for item in report.get("watchShadowDeclarations", [])),
            "结算依赖的纯函数不得被组件内的同名声明遮蔽")
    return 19

def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _check_ast(_run_ast())

    steer = panel.index("const steer = async (item: QueueItem) => {")
    steer_end = panel.index("// 批量入口只处理可重试的暂停项", steer)
    steer_block = panel[steer:steer_end]
    count += _expect_order(
        steer_block,
        "steerOrder.current = [",
        "actions.beginSteer(item.id);",
        "steer 需在发出前记录完整列表顺序",
    )
    count += _expect_order(
        steer_block,
        "setFocusAfterSteer(item.id);",
        'actions.settleSteer(item.id, notice ?? "");',
        "steer 需在结算在途状态前记录待接管焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("setFocusAfterSteer(null)") != 2,
        "`setFocusAfterSteer(null)` 应恰好出现 2 次（用户移开、结算落点）",
    )
    _reject(
        panel.count("queueFocusAfterSteer(") != 1,
        "原位判断只能经由 queueFocusAfterSteer 试算一次",
    )
    _reject(
        panel.count("data-queue-steer={item.id}") != 1,
        "「转为当前回合」按钮缺省只应渲染一次并携带条目 id",
    )
    _reject(
        panel.count("data-queue-item-id={item.id}") != 1,
        "队列条目只应渲染一个完整顺序标记",
    )
    _reject("focusAfterSteer.current" in panel, "焦点接管必须用 state 驱动重渲染，不能只存 ref")


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 队列 steering 焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列 steering 焦点试算失败，请核对 Node.js 24+ 与 queueFocusAfterSteer.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列 steering 焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回队列 steering 焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列 steering 焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列 steering 焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_queue_steer_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_steer_focus.py")
    if "(#check_queue_steer_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_steer_focus.py 链接")
    if "共 39 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_steer_focus.py 检查 20 项结构、4 项行为")


def check_queue_steer_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_steer_focus()
    except (OSError, ValueError) as error:
        print(f"队列 steering 焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列 steering 焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
