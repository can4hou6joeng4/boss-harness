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


def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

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

    early_return = panel.index("if (!items.length && !editing && !removeTarget && !removeTargets) return null;")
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
    if "共 26 项结构、5 项行为" not in docs:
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
