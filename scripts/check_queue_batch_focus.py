#!/usr/bin/env python3
"""核对批量队列操作结束后的键盘焦点落点。

`queueBatchFocus.ts` 按「批量入口仍在 → 首个可撤回条目 → 刷新按钮」选择落点，
没有可用目标时返回 undefined。
`QueuePanel.tsx` 在批量重新排队或撤回结束时记录操作类型，等批量区退出后按同一
优先级结算；入口按钮按操作类型匹配，焦点随确认框或入口移除时继续结算，
用户已把焦点移到仍连接的批量区之外时不抢占。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueBatchFocus.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "batchFocusPending"
AST_CALLS = "setBatch"
AST_WATCH = "queueBatchFocusTarget"
AST_BATCH_BODY = """\
const mode = batchFocusPending.current;
if (!mode || batch) return;
batchFocusPending.current = null;
const active = document.activeElement;
const inBatch = active instanceof HTMLElement && active.closest(".turn-queue-batch") !== null;
if (active !== null && active !== document.body && active.isConnected && !inBatch) return;
const panel = removeListRef.current?.closest<HTMLElement>(".turn-queue") ?? null;
const batchPrefix = mode === "retry" ? "重新排队全部暂停项" : "撤回全部暂停项";
const batchButton = [...(panel?.querySelectorAll<HTMLButtonElement>(".turn-queue-batch button") ?? [])]
.find(button => button.textContent?.trim().startsWith(batchPrefix)) ?? null;
const refreshButton = panel?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;
const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];
const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);
const target = queueBatchFocusTarget(batchButton !== null, ids, refreshButton !== null);
if (!target) return;
if (target.kind === "batch") batchButton?.focus();
else if (target.kind === "item") buttons.find(button => button.dataset.queueRemove === target.id)?.focus();
else refreshButton?.focus();"""

DATA_FRAGMENTS = (
    " * 批量队列操作结束后的键盘焦点落点。",
    "export type QueueBatchFocusTarget =",
    '  | { kind: "batch" }',
    '  | { kind: "item"; id: string }',
    '  | { kind: "refresh" };',
    "export function queueBatchFocusTarget(",
    'if (batchButton) return { kind: "batch" };',
    "const first = current[0];",
    'if (first !== undefined) return { kind: "item", id: first };',
    'if (refresh) return { kind: "refresh" };',
    "return undefined;",
)

PANEL_FRAGMENTS = (
    'import { queueBatchFocusTarget } from "../data/queueBatchFocus";',
    'const batchFocusPending = useRef<"retry" | "remove" | null>(null);',
    "const mode = batchFocusPending.current;",
    "if (!mode || batch) return;",
    "if (active !== null && active !== document.body && active.isConnected && !inBatch) return;",
    'const batchPrefix = mode === "retry" ? "重新排队全部暂停项" : "撤回全部暂停项";',
    ".find(button => button.textContent?.trim().startsWith(batchPrefix)) ?? null;",
    "const target = queueBatchFocusTarget(batchButton !== null, ids, refreshButton !== null);",
    'if (target.kind === "batch") batchButton?.focus();',
    'else if (target.kind === "item") buttons.find(button => button.dataset.queueRemove === target.id)?.focus();',
    "else refreshButton?.focus();",
    'batchFocusPending.current = "retry";',
    'batchFocusPending.current = "remove";',
)

AST_BODY = AST_BATCH_BODY
NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueBatchFocusTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, ["a", "b"], true],
  [false, ["a", "b"], true],
  [false, [], true],
  [false, [], false],
  [false, ["a"], false],
];
process.stdout.write(JSON.stringify(cases.map(([batchButton, current, refresh]) => queueBatchFocusTarget(batchButton, current, refresh) ?? null)));
"""

EXPECTED = (
    {"kind": "batch"},
    {"kind": "item", "id": "a"},
    {"kind": "refresh"},
    None,
    {"kind": "item", "id": "a"},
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


def _check_hook(report: dict, ref: str, label: str) -> dict:
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", []) if hook.get("firstRef") == ref]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 {ref}.current 的{label}结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            f"{label}结算 useLayoutEffect 之前不得有顶层 return")
    panel_return = report.get("panelReturnLine")
    if panel_return is None or hook.get("line", 0) >= panel_return:
        raise ValueError(f"{label}结算 useLayoutEffect 必须先于面板卸载早退")
    _reject(any(nested.get("firstRef") == ref for nested in report.get("nestedHooks", [])),
            f"{label}结算 useLayoutEffect 不能嵌在函数或条件里")
    return hook

def _check_ast(report: dict) -> int:
    hook = _check_hook(report, "batchFocusPending", "批量队列")
    if hook.get("body") != AST_BODY:
        raise ValueError("批量队列结算的语句序列与既有实现不一致")
    assignments = [item for item in report.get("refAssignments", [])
                   if item.get("ref") == "batchFocusPending"]
    if len(assignments) != 3:
        raise ValueError(f"batchFocusPending.current 必须恰有三处赋值，实际 {len(assignments)}")
    clears = [item for item in assignments if item.get("rhs") == "null"]
    if len(clears) != 1 or clears[0].get("hookLine") != hook.get("line"):
        raise ValueError("待结算标记必须在结算 useLayoutEffect 入口消费一次")
    arms = [item for item in assignments if item.get("rhs") in ('"retry"', '"remove"')]
    if sorted((item.get("container") or "", item.get("rhs") or "") for item in arms) != [
        ("removeAll", '"remove"'), ("retryAll", '"retry"'),
    ]:
        raise ValueError("两种批量操作必须分别在 retryAll 与 removeAll 记录焦点接管")
    exits = [item for item in report.get("calls", [])
             if item.get("name") == "setBatch" and item.get("args") == ["null"]]
    if sorted(item.get("container") or "" for item in exits) != ["removeAll", "retryAll"]:
        raise ValueError("批量状态只能在 retryAll 与 removeAll 各退出一次")
    for arm in arms:
        matching = [item for item in exits if item.get("container") == arm.get("container")]
        if len(matching) != 1 or arm.get("line", 0) >= matching[0].get("line", 0):
            raise ValueError("批量焦点接管必须先于退出批量状态")
    imports = report.get("importSources", {})
    if imports.get("queueBatchFocusTarget") != "../data/queueBatchFocus":
        raise ValueError("queueBatchFocusTarget 必须从对应模块导入")
    _reject(any(item.get("name") == "queueBatchFocusTarget"
                for item in report.get("watchShadowDeclarations", [])),
            "结算依赖的纯函数不得被组件内的同名声明遮蔽")
    return 15

BATCH_AREA_FRAGMENTS = (
    '{(batch !== null || (onRetry && retryablePaused.length >= 2) || removablePaused.length >= 2) && <div className="turn-queue-batch">',
    '{onRetry && (batch?.mode === "retry" || retryablePaused.length >= 2) && <button type="button" disabled={batch !== null || queueBusy || !connected}',
    '{(batch?.mode === "remove" || removablePaused.length >= 2) && <button type="button" className="turn-queue-batch-remove"',
    '{batch?.mode === "retry" && <button type="button" className="turn-queue-batch-stop"',
    "`正在重新排队…（${formatCount(batch.done)}/${formatCount(batch.total)}）`",
    "`正在撤回…（${formatCount(batch.done)}/${formatCount(batch.total)}）`",
)

BATCH_AREA_BANNED = (
    (
        '{((onRetry && retryablePaused.length >= 2) || removablePaused.length >= 2) && <div className="turn-queue-batch">',
        "批量区不得只按剩余数量渲染",
    ),
    (
        "{onRetry && retryablePaused.length >= 2 && <button",
        "重新排队入口不得只按剩余数量渲染",
    ),
    (
        '{removablePaused.length >= 2 && <button type="button" className="turn-queue-batch-remove"',
        "批量撤回入口不得只按剩余数量渲染",
    ),
)


def _check_batch_area(panel: str) -> int:
    """批量进行中即使剩余项降到 1 条，进度与停止入口也必须留在页面上。"""
    count = _expect(BATCH_AREA_FRAGMENTS, panel, PANEL)
    for banned, message in BATCH_AREA_BANNED:
        _reject(banned in panel, message + "，批量进行中会随剩余数下降提前卸载")
    _reject(
        panel.count('<div className="turn-queue-batch">') != 1,
        "批量区容器应恰有一处",
    )
    area = panel.index('<div className="turn-queue-batch">')
    stop = panel.index('className="turn-queue-batch-stop"')
    end = panel.index("</section>", area)
    _reject(not area < stop < end, "停止入口必须留在批量区容器内")
    return count + len(BATCH_AREA_BANNED) + 2


def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _check_batch_area(panel)
    count += _check_ast(_run_ast())

    retry_all = panel.index("const retryAll = async () => {")
    remove_one = panel.index("const removeOne = async (item: QueueItem)", retry_all)
    count += _expect_order(
        panel[retry_all:remove_one],
        'batchFocusPending.current = "retry";',
        "setBatch(null);",
        "批量重新排队需在退出批量状态前记录焦点接管",
    )

    remove_all = panel.index("const removeAll = async () => {")
    stop_batch = panel.index("const stopBatch = () => {", remove_all)
    count += _expect_order(
        panel[remove_all:stop_batch],
        'batchFocusPending.current = "remove";',
        "setBatch(null);",
        "批量撤回需在退出批量状态前记录焦点接管",
    )

    effect = panel.index("useLayoutEffect(() => {\n    const mode = batchFocusPending.current;")
    early_return = panel.index("if (!items.length && skipped <= 0 && !editing && !removeTarget && !removeTargets) return null;")
    _reject(effect > early_return, "批量焦点 effect 必须先于面板卸载早退，否则列表清空时不会执行")
    count += 1
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count('batchFocusPending.current = "retry"') != 1
        or panel.count('batchFocusPending.current = "remove"') != 1,
        "两种批量操作各只能记录一次焦点接管",
    )
    _reject(
        panel.count("queueBatchFocusTarget(") != 1,
        "批量焦点落点只能经由 queueBatchFocusTarget 试算一次",
    )
    _reject(
        panel.count("batchFocusPending.current = null") != 1,
        "待结算标记应在 effect 入口消费一次",
    )
    _reject(
        panel.count("data-queue-remove]") < 1,
        "批量焦点回退必须读取仍可撤回的条目",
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
        raise ValueError("Node 批量焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 批量焦点试算失败，请核对 Node.js 24+ 与 queueBatchFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的批量焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回批量焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"批量焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"批量焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_queue_batch_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_batch_focus.py")
    if "(#check_queue_batch_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_batch_focus.py 链接")
    if "共 53 项结构、5 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_batch_focus.py 检查 53 项结构、5 项行为")


def check_queue_batch_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_batch_focus()
    except (OSError, ValueError) as error:
        print(f"批量队列焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"批量队列焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
