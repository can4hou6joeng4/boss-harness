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


def _check_structure() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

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
    if "共 27 项结构、8 项行为" not in docs:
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
