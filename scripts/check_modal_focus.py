#!/usr/bin/env python3
"""核对弹窗初始焦点的选择顺序。

`modalFocus.ts` 先找单行输入，再找多行文本域，最后回退到第一个控件；这保证文本域
弹窗的键盘输入直接落在正文上。这里静态核对模块契约，并用 Node 直接加载真实模块
覆盖优先级、同优先级首次命中与空列表边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/modalFocus.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"

FRAGMENTS = (
    " * 弹窗初始焦点的选择顺序。",
    " * 单行输入优先（搜索、新建技能等沿用原有行为），其次多行文本域，最后才回退到",
    " * 弹窗里第一个可聚焦控件。文本域弹窗（编辑排队消息、编辑技能）此前被跳过，",
    " * 焦点只能落在标题栏的关闭按钮上：直接键入不进入正文，误按 Enter 还会关闭弹窗。",
    "export function pickFocusTarget<T extends { tagName: string }>(items: readonly T[]): T | undefined {",
    'return items.find(item => item.tagName === "INPUT")',
    '?? items.find(item => item.tagName === "TEXTAREA")',
    "?? items[0];",
)

# 触发元素捕获：新弹窗必须把浮层内的焦点解析到持久触发按钮，并在读到 body 时返回 null，
# 而不是记下一个即将随菜单或旧弹窗卸载的节点。
TRIGGER_FRAGMENTS = (
    " * 新弹窗该把哪个元素记成「关闭后的回退目标」。",
    "export function modalTriggerSource(active: HTMLElement | null): HTMLElement | null {",
    "if (active === null || active === document.body) return null;",
    'const popover = active.closest<HTMLElement>("[data-popover]");',
    "if (popover === null) return active;",
    "if (!popover.id) return null;",
    'return document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(popover.id)}"]`);',
)

# 面板侧：layout effect 里捕获（旧弹窗清理已把焦点交回持久目标），且必须走 modalTriggerSource。
SURFACE_FRAGMENTS = (
    "const triggerRef = useRef<HTMLElement | null>(null);",
    "triggerRef.current = modalTriggerSource(document.activeElement instanceof HTMLElement ? document.activeElement : null);",
    "const trigger = triggerRef.current;",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { pickFocusTarget } = await import(pathToFileURL(process.argv[1]).href);
const pick = tags => {
  const items = tags.map((tagName, index) => ({ tagName, index }));
  const found = pickFocusTarget(items);
  return found ? found.index : -1;
};
const result = [
  pick([]),
  pick(["BUTTON"]),
  pick(["TEXTAREA"]),
  pick(["INPUT"]),
  pick(["BUTTON", "TEXTAREA"]),
  pick(["BUTTON", "TEXTAREA", "INPUT"]),
  pick(["TEXTAREA", "INPUT"]),
  pick(["INPUT", "INPUT"]),
  pick(["TEXTAREA", "TEXTAREA"]),
  pick(["input"]),
  pick(["BUTTON", "SELECT"]),
];
process.stdout.write(JSON.stringify(result));
"""

EXPECTED = (-1, 0, 0, 0, 1, 2, 1, 0, 0, 0, 0)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 焦点选择试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 焦点选择试算失败，请核对 Node.js 24+ 与 modalFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的焦点选择结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回焦点选择列表")
    return payload


def _compare(actual: list, expected: tuple) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"焦点选择用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"焦点选择第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _check_behaviors() -> int:
    return _compare(_run_node(ROOT / TARGET), EXPECTED)


# 桩环境执行真实的 modalTriggerSource：验证浮层内焦点沿 aria-controls 找回持久触发按钮、
# body 与非浮层焦点的处理，以及找不到对应控件时返回 null 而不是记下即将卸载的节点。
TRIGGER_NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
// 作为脚本文件运行时 argv[1] 是脚本自身，模块路径在 argv[2]。
const { modalTriggerSource } = await import(pathToFileURL(process.argv[2]).href);

class StubElement {
  constructor(id) { this.id = id; }
}

// 每个节点都能 closest(selector)，在自身及祖先链里查找指定标记。
function node(id, flags = {}, parent = null) {
  const element = new StubElement(id);
  element.flags = flags;
  element.parent = parent;
  element.closest = selector => {
    let cursor = element;
    while (cursor) {
      if (cursor.flags[selector]) return cursor;
      cursor = cursor.parent;
    }
    return null;
  };
  return element;
}

const body = node("body");
// 触发按钮：Popover 打开时给它写入 aria-controls="menu-one"。
const triggerButton = node("trigger-button");
// 菜单项在浮层内；浮层经 portal 渲染，与触发按钮没有 DOM 祖先关系，只能靠 id 关联。
const popover = node("menu-one", { "[data-popover]": true });
const menuItem = node("menu-item", {}, popover);
// 浮层没有 id：返回 null，而不是菜单项。
const blindPopover = node("", { "[data-popover]": true });
const blindItem = node("blind-item", {}, blindPopover);
// 浮层有 id 但页面上没有对应 aria-controls：返回 null。
const lostPopover = node("menu-lost", { "[data-popover]": true });
const lostItem = node("lost-item", {}, lostPopover);

// modalTriggerSource 在调用时读取 document.body 与 document.querySelector。
globalThis.document = { body, querySelector: selector => (selector === '[aria-controls="menu-one"]' ? triggerButton : null) };
globalThis.CSS = { escape: value => String(value) };

const cases = [
  [null, null],
  [body, null],
  [triggerButton, "trigger-button"],
  [menuItem, "trigger-button"],
  [blindItem, null],
  [lostItem, null],
];

const result = cases.map(([active, want]) => {
  const got = modalTriggerSource(active);
  return { want, got: got ? got.id : null };
});
process.stdout.write(JSON.stringify(result));
"""


def _check_trigger_behavior() -> int:
    # TARGET 是模块路径；桩脚本需要用临时文件运行才能注入桩 DOM。
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "trigger.mjs"
        harness.write_text(TRIGGER_NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(ROOT / TARGET)],
                cwd=ROOT, capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("Node 触发元素解析用例超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 触发元素解析用例失败，请核对 Node.js 24+ 与 modalFocus.ts"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的触发元素解析结果") from None
    if not isinstance(payload, list) or len(payload) != 6:
        raise ValueError(f"触发元素解析用例数量变化：期望 6，实际 {len(payload) if isinstance(payload, list) else '非列表'}")
    labels = ("空活动元素", "活动元素为 body", "非浮层焦点原样返回", "浮层内沿 aria-controls 找回触发按钮", "浮层缺 id 时返回 null", "页面上无对应 aria-controls 时返回 null")
    for index, entry in enumerate(payload):
        if entry.get("got") != entry.get("want"):
            raise ValueError(f"触发元素解析用例「{labels[index]}」不符：期望 {entry.get('want')!r}，实际 {entry.get('got')!r}")
    return len(payload)


def _check_surface_structure() -> int:
    surface = _read(SURFACE)
    count = _expect(SURFACE_FRAGMENTS, surface, SURFACE)
    # 反向断言：不得回到渲染期捕获触发元素，那样会记下即将随旧弹窗卸载的按钮。
    if "const triggerRef = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);" in surface:
        raise ValueError(f"{SURFACE} 触发元素必须在 layout effect 内捕获，不能在渲染期固定 document.activeElement")
    return count + 1


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_modal_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_modal_focus.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_modal_focus.py 检查 {summary}")


def check_modal_focus() -> tuple[int, int]:
    structure = _expect(FRAGMENTS, _read(TARGET), TARGET)
    structure += _expect(TRIGGER_FRAGMENTS, _read(TARGET), TARGET)
    structure += _check_surface_structure()
    behavior = _check_behaviors()
    behavior += _check_trigger_behavior()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_modal_focus()
    except (OSError, ValueError) as error:
        print(f"弹窗焦点规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"弹窗焦点规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
