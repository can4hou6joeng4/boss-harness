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


def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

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
    early_return = panel.index("if (!items.length && !editing && !removeTarget && !removeTargets) return null;")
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
    if "共 27 项结构、5 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_batch_focus.py 检查 27 项结构、5 项行为")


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
