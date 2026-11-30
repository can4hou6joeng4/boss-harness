#!/usr/bin/env python3
"""核对队列单项撤回后的键盘焦点落点。

`queueFocusAfterRemoval.ts` 沿撤回前顺序优先选下一个仍在列表的条目，其次前一个，
原顺序缺失时回退当前首项；列表已空或只剩被移除项时返回 undefined。
`QueuePanel.tsx` 在撤回前记录顺序，确认成功后交给相邻条目的撤回按钮；
列表尚未刷新、条目仍临时存在时也只接管相邻项，用户已移开焦点时不抢占。
这里静态核对模块与面板接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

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
    "const removed = focusAfterRemove.current;",
    "if (!removed || removeTarget) return;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.queueRemove === removed;",
    "if (active !== null && active !== document.body && !onTrigger) { focusAfterRemove.current = null; return; }",
    "const target = queueFocusAfterRemoval(removeOrder.current, ids, removed);",
    "if (ids.includes(removed) || items.some(item => item.id === removed)) return;",
    "focusAfterRemove.current = removeTarget.id;",
    'removeOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])]',
    "<ul ref={removeListRef}>",
    "data-queue-remove={item.id} aria-label={`撤回排队消息：${safeSlice(item.input, 80)}`}",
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
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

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
    confirm_block = panel[confirm:confirm_end]
    count += _expect_order(
        confirm_block,
        "focusAfterRemove.current = removeTarget.id;",
        "setRemoveTarget(null);",
        "confirmRemove 需在关闭确认框前记录待接管焦点",
    )

    effect = panel.index("useLayoutEffect(() => {\n    const removed = focusAfterRemove.current;")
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


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 队列撤回焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列撤回焦点试算失败，请核对 Node.js 24+ 与 queueFocusAfterRemoval.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列撤回焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回队列撤回焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列撤回焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列撤回焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_queue_remove_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_remove_focus.py")
    if "(#check_queue_remove_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_remove_focus.py 链接")
    if "共 30 项结构、10 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_remove_focus.py 检查 30 项结构、10 项行为")
    return 3


def check_queue_remove_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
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
