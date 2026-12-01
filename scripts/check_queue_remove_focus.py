#!/usr/bin/env python3
"""核对队列单项撤回后的键盘焦点落点。

`queueFocusAfterRemoval.ts` 沿撤回前顺序优先选下一个仍在列表的条目，其次前一个，
原顺序缺失时回退当前首项；列表已空或只剩被移除项时返回 undefined。
`QueuePanel.tsx` 在撤回前记录顺序，确认成功后交给相邻条目的撤回按钮；
列表尚未刷新、原撤回按钮仍存在时等待更新，用户已移开焦点时不抢占。

结构侧把结算 effect 的控制流整段固定为唯一连续多行片段：从读取
`focusAfterRemove.current` 开始，经用户移开判定、相邻条目选择、条目仍在时等待刷新，
到最终回退首项按钮或刷新按钮，中间不得插入、删除或换序任何语句（包括提前
`return`）。行为侧除了用 Node 加载真实纯函数试算边界，还直接执行从面板提取出的
真实结算函数：在桩环境里覆盖相邻项接管、用户移开、条目仍在、列表清空回退与
弹窗未关闭等场景。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueFocusAfterRemoval.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 队列撤回成功后要接管的键盘位置。",
    "export function queueFocusAfterRemoval(",
    "  previous: readonly string[],",
    "  current: readonly string[],",
    "  removed: string,",
    "): string | undefined {",
    "const candidates = current.filter(id => id !== removed);",
    "if (!candidates.length) return undefined;",
    "const index = previous.indexOf(removed);",
    "for (let i = index + 1; i < previous.length; i += 1) {",
    "for (let i = index - 1; i >= 0; i -= 1) {",
    "if (id !== undefined && candidates.includes(id)) return id;",
    "return candidates[0];",
)

PANEL_FRAGMENTS = (
    'import { queueFocusAfterRemoval } from "../data/queueFocusAfterRemoval";',
    "const removeListRef = useRef<HTMLUListElement>(null);",
    "const removeOrder = useRef<string[]>([]);",
    "const focusAfterRemove = useRef<string | null>(null);",
    "focusAfterRemove.current = removeTarget.id;",
    'removeOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])]',
    "<ul ref={removeListRef}>",
    "data-queue-remove={item.id} aria-label={`撤回排队消息：${safeSlice(item.input, 80)}`}",
)

SETTLEMENT_FLOW_START = "useLayoutEffect(() => {\n    const removed = focusAfterRemove.current;"
SETTLEMENT_FLOW_END = "\n  }, [items, removeTarget]);"

# 结算 effect 的控制流整段固定。片段彼此独立时，插一行 `if (removed) return;`
# 就能静默禁用整个结算，检查仍假阳性通过。
SETTLEMENT_FLOW = (
    "    const removed = focusAfterRemove.current;\n"
    "    if (!removed || removeTarget) return;\n"
    "    const active = document.activeElement;\n"
    "    // 关闭确认框后焦点应停在页面根部或原触发按钮；用户已移动到别处时不抢占。\n"
    '    const onTrigger = active instanceof HTMLElement && active.dataset.queueRemove === removed;\n'
    "    if (active !== null && active !== document.body && !onTrigger) { focusAfterRemove.current = null; return; }\n"
    '    const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];\n'
    '    const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);\n'
    "    const target = queueFocusAfterRemoval(removeOrder.current, ids, removed);\n"
    "    if (target) {\n"
    "      focusAfterRemove.current = null;\n"
    "      buttons.find(button => button.dataset.queueRemove === target)?.focus();\n"
    "      return;\n"
    "    }\n"
    "    // 原条目的撤回按钮仍在 DOM 时等待下一次列表更新再结算；不能看 items 是否仍含该 id：\n"
    "    // 撤回成功后记录以 cancelled 状态留在列表里，那个条件会恒真，焦点永远停在页面根部。\n"
    "    if (ids.includes(removed)) return;\n"
    "    focusAfterRemove.current = null;\n"
    '    (removeListRef.current?.querySelector<HTMLButtonElement>("li button")\n'
    '      ?? removeListRef.current?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh"))\n'
    "      ?.focus();"
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [["a", "b", "c"], ["a", "c"], "b"],
  [["a", "b", "c"], ["b", "c"], "a"],
  [["a", "b", "c"], ["a", "b"], "c"],
  [["a", "b", "c", "d"], ["a", "d"], "b"],
  [["a", "b", "c"], ["a", "c"], "c"],
  [["a", "b"], ["a", "b"], "a"],
  [["a", "b"], ["b"], "a"],
  [["a"], ["a"], "a"],
  [["a"], [], "a"],
  [[], ["x", "y"], "z"],
];
process.stdout.write(JSON.stringify(cases.map(([previous, current, removed]) => queueFocusAfterRemoval(previous, current, removed) ?? null)));
"""

EXPECTED = (
    "c", "b", "b", "d", "a",
    "b", "b", None, None, "x",
)

# 桩环境执行提取出的真实结算函数。`__SETTLEMENT_BODY__` 由检查脚本替换为面板原文。
SETTLEMENT_HARNESS = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[2]).href);

const ORDER = ["a", "b", "c"];
let trace = null;

class StubElement {
  constructor(id) { this.id = id; this.dataset = {}; }
  focus() { trace.focused = this.id; }
}

function settle({ current, pending, activeElement, keepInList = false, removeTargetOpen = false, refreshPresent = true }) {
  trace = { focused: null };
  const stubBody = new StubElement("body");
  const stubButtons = current.map(id => { const el = new StubElement(id); el.dataset.queueRemove = id; return el; });
  const stubTrigger = new StubElement("trigger");
  stubTrigger.dataset.queueRemove = pending;
  const stubRefresh = refreshPresent ? new StubElement("refresh") : null;
  const stubList = {
    querySelectorAll(selector) { return selector === "[data-queue-remove]" ? stubButtons : []; },
    querySelector(selector) { return null; },
    closest(selector) {
      if (selector !== ".turn-queue") return null;
      return { querySelector: sel => sel === ".turn-queue-refresh" ? stubRefresh : null };
    },
  };
  const stubElsewhere = new StubElement("elsewhere");
  const document = {
    body: stubBody,
    activeElement: activeElement === "body" ? stubBody : activeElement === "trigger" ? stubTrigger
      : activeElement === "elsewhere" ? stubElsewhere : null,
  };
  const HTMLElement = StubElement;
  const HTMLButtonElement = StubElement;
  const items = keepInList ? [{ id: pending }] : [];
  const focusAfterRemove = { current: pending };
  const removeTarget = removeTargetOpen ? { id: pending } : null;
  const removeOrder = { current: ORDER };
  const removeListRef = { current: stubList };
  // 结算函数体里的裸 return 只结束本次结算，不能连桩的返回值一起跳过。
  const runSettlement = () => {
__SETTLEMENT_BODY__
  };
  runSettlement();
  return { focused: trace.focused, pending: focusAfterRemove.current };
}

const scenarios = [
  ["相邻条目接管", { current: ["a", "c"], pending: "b", activeElement: "body" }],
  ["触发按钮可用时继续结算", { current: ["a", "c"], pending: "b", activeElement: "trigger" }],
  ["用户已移开焦点时不抢占", { current: ["a", "c"], pending: "b", activeElement: "elsewhere" }],
  ["条目仍在列表时等待刷新", { current: ["b"], pending: "b", activeElement: "body", keepInList: true }],
  ["最后一个可撤回项撤回后仍在列表", { current: [], pending: "b", activeElement: "body", keepInList: true }],
  ["列表清空后回退刷新按钮", { current: [], pending: "b", activeElement: "body" }],
  ["列表清空且无刷新按钮时不强行设置", { current: [], pending: "b", activeElement: "body", refreshPresent: false }],
  ["确认框仍打开时不结算", { current: ["a", "c"], pending: "b", activeElement: "body", removeTargetOpen: true }],
];

process.stdout.write(JSON.stringify(scenarios.map(([label, input]) => ({ label, ...settle(input) }))));
"""

SETTLEMENT_EXPECTED = (
    ("c", None),
    ("c", None),
    (None, None),
    (None, "b"),
    ("refresh", None),
    ("refresh", None),
    (None, None),
    (None, "b"),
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


def _strip_type_arguments(source: str) -> str:
    """去掉提取片段里的 TS 泛型实参，让结算函数能在纯 JS 桩环境里逐字执行。

    只处理 DOM 查询方法上的单层类型参数；函数体其余部分保持面板原文，
    这样控制流、条件与语句顺序都被真实执行。
    """
    for method in ("querySelectorAll", "querySelector", "closest"):
        pattern = re.compile(rf"\b{method}<[A-Za-z][A-Za-z0-9_]*>\(")
        source = pattern.sub(f"{method}(", source)
    return source


def _extract_settlement(panel: str) -> str:
    start = panel.find(SETTLEMENT_FLOW_START)
    if start < 0:
        raise ValueError(f"{PANEL} 缺少撤回焦点结算 effect 的起始片段")
    body_start = start + len("useLayoutEffect(() => {\n")
    end = panel.find(SETTLEMENT_FLOW_END, body_start)
    if end < 0:
        raise ValueError(f"{PANEL} 的撤回焦点结算 effect 缺少结束片段")
    return panel[body_start:end]


def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    body = _extract_settlement(panel)
    _reject(body != SETTLEMENT_FLOW,
            f"{PANEL} 的撤回焦点结算控制流与固定片段不一致：不得在结算中加入、删除或重排语句（含提前 return）")
    count += 1

    start_remove = panel.index("const startRemove = (item: QueueItem) => {")
    start_remove_end = panel.index("const startRemoveAll = () => {", start_remove)
    count += _expect_order(
        panel[start_remove:start_remove_end],
        "removeOrder.current = [",
        "setRemoveTarget(item);",
        "startRemove 需先记录撤回前顺序再打开确认框",
    )

    confirm = panel.index("const confirmRemove = async () => {")
    confirm_end = panel.index("const removeAll = async () => {", confirm)
    count += _expect_order(
        panel[confirm:confirm_end],
        "focusAfterRemove.current = removeTarget.id;",
        "setRemoveTarget(null);",
        "confirmRemove 需在关闭确认框前记录待接管焦点",
    )

    effect = panel.index(SETTLEMENT_FLOW_START)
    early_return = panel.index("if (!items.length && !editing && !removeTarget && !removeTargets) return null;")
    _reject(effect > early_return, "焦点结算 effect 必须先于面板卸载早退，否则列表清空时不会执行")
    count += 1
    return count


def _check_reverse() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("focusAfterRemove.current = removeTarget.id;") != 1,
        "批量撤回不得记录单项焦点接管：`focusAfterRemove.current = removeTarget.id;` 只应出现一次",
    )
    _reject(
        panel.count("focusAfterRemove.current = null") != 3,
        "`focusAfterRemove.current = null` 应恰好出现 3 次（用户移开、成功落点、无相邻项）",
    )
    _reject(
        panel.count("removeOrder.current = [") != 1,
        "撤回前顺序只应在单项撤回入口记录一次",
    )
    _reject(
        panel.count("data-queue-remove={item.id}") != 1,
        "撤回按钮缺省只应渲染一次并携带条目 id",
    )
    return 6


def _run_node(script: str, argument: Path, label: str) -> str:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", script, str(argument)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"Node {label}超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            f"Node {label}失败，请核对 Node.js 24+ 与相关 TypeScript 源"
            + (f"：{detail[:400]}" if detail else "")
        ) from None
    return result.stdout


def _check_behaviors() -> int:
    payload = _run_node(NODE_SCRIPT, ROOT / TARGET, "队列撤回焦点试算")
    try:
        actual = json.loads(payload)
    except ValueError:
        raise ValueError("Node 未返回有效的队列撤回焦点结果") from None
    if not isinstance(actual, list):
        raise ValueError("Node 未返回队列撤回焦点列表")
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列撤回焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列撤回焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_settlement_behavior() -> int:
    body = _strip_type_arguments(_extract_settlement(_read(PANEL)))
    script = SETTLEMENT_HARNESS.replace("__SETTLEMENT_BODY__", body)
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "settlement.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(ROOT / TARGET)],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 队列撤回结算用例超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 队列撤回结算用例失败，请核对 Node.js 24+ 与 QueuePanel.tsx"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    payload = result.stdout
    try:
        actual = json.loads(payload)
    except ValueError:
        raise ValueError("Node 未返回有效的结算用例结果") from None
    if not isinstance(actual, list) or len(actual) != len(SETTLEMENT_EXPECTED):
        raise ValueError(f"结算用例数量变化：期望 {len(SETTLEMENT_EXPECTED)}，实际 {len(actual) if isinstance(actual, list) else '非列表'}")
    for index, (entry, (want_focus, want_pending)) in enumerate(zip(actual, SETTLEMENT_EXPECTED)):
        if entry.get("focused") != want_focus or entry.get("pending") != want_pending:
            raise ValueError(
                f"结算用例「{entry.get('label')}」不符：期望焦点 {want_focus!r}、待接管 {want_pending!r}，"
                f"实际 {entry.get('focused')!r}、{entry.get('pending')!r}"
            )
    return len(SETTLEMENT_EXPECTED)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_queue_remove_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_remove_focus.py")
    if "(#check_queue_remove_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_remove_focus.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_remove_focus.py 检查 {summary}")


def check_queue_remove_focus() -> tuple[int, int]:
    structure = _check_structure()
    structure += _check_reverse()
    behavior = _check_behaviors()
    behavior += _check_settlement_behavior()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_remove_focus()
    except (OSError, ValueError) as error:
        print(f"队列撤回焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列撤回焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
