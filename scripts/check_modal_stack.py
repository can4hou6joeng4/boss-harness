#!/usr/bin/env python3
"""核对模态浮层共享栈。

浮层可能因异步回调同时挂载：队列「查看完整输入」在读取返回后挂载，而撤回确认框
已在读取期间打开；原生通知在设置打开时切换会话并还原编辑草稿。`modalStack.ts`
统一登记挂载顺序：只有栈顶浮层响应 Esc、Tab 与焦点拉回；背景 inert 按当前栈重算，
栈空时恢复原值；滚动锁定按栈引用。本脚本静态核对该模块与两个接入组件的结构，
并用 Node 桩 DOM 覆盖两种关闭顺序、原值保留、滚动锁定计数与重复挂载。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STACK = "apps/desktop/src/renderer/src/data/modalStack.ts"
SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
SETTINGS = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

STACK_FRAGMENTS = (
    " * 模态浮层的挂载栈。",
    " * 因此挂载/卸载统一在这里登记：只有栈顶浮层响应 Esc、Tab 与焦点拉回；背景 inert",
    " * 按当前栈重算，栈空时恢复所有元素在原文档中的 inert 值；滚动锁定按栈引用，",
    "type Entry = { id: symbol; backdrop: HTMLElement };",
    "const stack: Entry[] = [];",
    "const originals = new Map<HTMLElement, boolean>();",
    "let scrollLock: { previous: string } | null = null;",
    "export function pushModal(id: symbol, backdrop: HTMLElement, lockScroll = false): void {",
    "if (stack.some(entry => entry.id === id)) return;",
    "scrollLock = { previous: document.body.style.overflow };",
    'document.body.style.overflow = "hidden";',
    "export function popModal(id: symbol): void {",
    "const index = stack.findIndex(entry => entry.id === id);",
    "if (index < 0) return;",
    "stack.splice(index, 1);",
    "applyInert();",
    "if (stack.length === 0 && scrollLock !== null) {",
    "document.body.style.overflow = scrollLock.previous;",
    "export function isTopModal(id: symbol): boolean {",
    "return stack.length > 0 && stack[stack.length - 1]?.id === id;",
    "function applyInert(): void {",
    "for (const [element, inert] of originals) element.inert = inert;",
    "originals.clear();",
    "const top = stack[stack.length - 1]?.backdrop ?? null;",
    "if (!originals.has(child)) originals.set(child, child.inert);",
    "if (top) top.inert = false;",
)

SURFACE_FRAGMENTS = (
    'import { isTopModal, popModal, pushModal } from "../data/modalStack";',
    'const modalId = useRef(Symbol("modal-surface"));',
    "if (backdropRef.current) pushModal(modalId.current, backdropRef.current);",
    "if (!isTopModal(modalId.current)) return;",
    "popModal(modalId.current);",
)

SETTINGS_FRAGMENTS = (
    'import { isTopModal, popModal, pushModal } from "../data/modalStack";',
    'const modalId = useRef(Symbol("settings-dialog"));',
    "pushModal(modalId.current, backdrop, true);",
    "if (!isTopModal(modalId.current)) return;",
    "popModal(modalId.current);",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
// 作为脚本文件运行时 argv[1] 是脚本自身，模块路径在 argv[2]。
const { isTopModal, popModal, pushModal } = await import(pathToFileURL(process.argv[2]).href);

class StubElement {
  constructor(id) { this.id = id; this.inert = false; }
}
globalThis.HTMLElement = StubElement;

const body = new StubElement("body");
body.children = [];
body.style = { overflow: "scroll" };
globalThis.document = { body };

const root = new StubElement("root");
const frozen = new StubElement("frozen");
frozen.inert = true;
const A = new StubElement("backdrop-a");
const B = new StubElement("backdrop-b");
const late = new StubElement("late");
const idA = Symbol("a");
const idB = Symbol("b");
body.children = [root, frozen];

// 已卸载的浮层遮罩不再出现在状态里：React 先执行 effect 清理（popModal），
// 再移除节点，节点残留的 inert 值不会再被读取。
const snap = () => {
  const inertOf = element => body.children.includes(element) ? element.inert : null;
  return {
    root: inertOf(root), a: inertOf(A), b: inertOf(B), frozen: inertOf(frozen), late: inertOf(late),
    topA: isTopModal(idA), topB: isTopModal(idB), overflow: document.body.style.overflow,
  };
};
const remove = element => { body.children = body.children.filter(child => child !== element); };
const states = [snap()];

// 双层：后挂载的浮层接管；先关闭先挂载的浮层后，仍打开的浮层保持可交互。
body.children.push(A);
pushModal(idA, A);
states.push(snap());
body.children.push(B);
pushModal(idB, B);
states.push(snap());
popModal(idA);
remove(A);
states.push(snap());
popModal(idB);
remove(B);
states.push(snap());

// 逆序关闭：先关栈顶，再关下层。
body.children.push(A);
pushModal(idA, A);
states.push(snap());
body.children.push(B);
pushModal(idB, B);
states.push(snap());
popModal(idB);
remove(B);
states.push(snap());
popModal(idA);
remove(A);
states.push(snap());

// 滚动锁定：按引用计数，最后一个锁定浮层关闭才恢复原值。
body.children.push(A);
pushModal(idA, A, true);
states.push(snap());
body.children.push(B);
pushModal(idB, B, true);
states.push(snap());
popModal(idA);
remove(A);
states.push(snap());
popModal(idB);
remove(B);
states.push(snap());

// 同一浮层重复登记只保留一个条目（开发期严格模式双调用）；重复出栈幂等。
body.children.push(A);
pushModal(idA, A);
pushModal(idA, A);
states.push(snap());
popModal(idA);
remove(A);
states.push(snap());
popModal(idA);
states.push(snap());

// 严格模式重挂载：挂载、清理、再挂载（节点保持连接）后状态与单次挂载一致。
body.children.push(A);
pushModal(idA, A);
popModal(idA);
pushModal(idA, A);
states.push(snap());
popModal(idA);
remove(A);
states.push(snap());

// 栈非空期间新出现的背景元素同样被 inert，栈空后恢复。
body.children = [root, frozen, A];
pushModal(idA, A);
body.children.push(late);
body.children.push(B);
pushModal(idB, B);
states.push(snap());
popModal(idB);
remove(B);
popModal(idA);
remove(A);
states.push(snap());

process.stdout.write(JSON.stringify(states));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _count(text: str, fragment: str) -> int:
    return text.count(fragment)


def _check_structure() -> int:
    structure = _expect(STACK_FRAGMENTS, _read(STACK), STACK)
    surface = _read(SURFACE)
    structure += _expect(SURFACE_FRAGMENTS, surface, SURFACE)
    settings = _read(SETTINGS)
    structure += _expect(SETTINGS_FRAGMENTS, settings, SETTINGS)
    # ModalSurface 的键盘与焦点守卫必须各一处，且位于原有 defaultPrevented 检查之前：
    # 非栈顶浮层直接放行，不能关闭自己或吞掉按键。
    guards = _count(surface, "if (!isTopModal(modalId.current)) return;")
    if guards != 2:
        raise ValueError(f"{SURFACE} 的 isTopModal 守卫应为键盘与焦点各一处，实际 {guards} 处")
    structure += 1
    escaped = _count(settings, "if (!isTopModal(modalId.current)) return;")
    if escaped != 2:
        raise ValueError(f"{SETTINGS} 的 isTopModal 守卫应为键盘与焦点各一处，实际 {escaped} 处")
    structure += 1
    # 反向断言：两个组件不得再各自保存/恢复 inert 快照或滚动位置。
    if "siblings" in surface:
        raise ValueError(f"{SURFACE} 不得保留各浮层自己的 inert 快照，应交给 modalStack 重算")
    if "siblings" in settings or "previousOverflow" in settings:
        raise ValueError(f"{SETTINGS} 不得保留各浮层自己的 inert/滚动快照，应交给 modalStack")
    structure += 1
    return structure


def _run_node(target: Path) -> list:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "modal-stack.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(target)],
                cwd=ROOT, capture_output=True, text=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 模态栈用例超时") from None
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[:400]
        raise ValueError("Node 模态栈用例失败" + (f"：{detail}" if detail else ""))
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的模态栈结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回模态栈状态列表")
    return payload


def _state(root, a, b, frozen, late, top_a, top_b, overflow) -> dict:
    return {
        "root": root, "a": a, "b": b, "frozen": frozen, "late": late,
        "topA": top_a, "topB": top_b, "overflow": overflow,
    }


# 状态顺序：初始、双层挂载、先关下层、再关栈顶、逆序先关栈顶、再关下层、
# 锁定第一层、锁定第二层、释放第一层、释放第二层、重复登记、出栈、重复出栈、
# 重挂载、再次出栈、新背景元素加入、全部关闭恢复。未连接的遮罩记为 None。
EXPECTED = (
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, False, None, True, None, True, False, "scroll"),
    _state(True, True, False, True, None, False, True, "scroll"),
    _state(True, None, False, True, None, False, True, "scroll"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, False, None, True, None, True, False, "scroll"),
    _state(True, True, False, True, None, False, True, "scroll"),
    _state(True, False, None, True, None, True, False, "scroll"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, False, None, True, None, True, False, "hidden"),
    _state(True, True, False, True, None, False, True, "hidden"),
    _state(True, None, False, True, None, False, True, "hidden"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, False, None, True, None, True, False, "scroll"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, False, None, True, None, True, False, "scroll"),
    _state(False, None, None, True, None, False, False, "scroll"),
    _state(True, True, False, True, True, False, True, "scroll"),
    _state(False, None, None, True, False, False, False, "scroll"),
)

LABELS = (
    "初始状态", "第一层挂载", "第二层挂载", "先关下层浮层", "再关栈顶浮层",
    "逆序第一层挂载", "逆序第二层挂载", "逆序先关栈顶", "逆序再关下层",
    "锁定第一层", "锁定第二层", "释放第一层", "释放第二层", "重复登记", "出栈",
    "重复出栈幂等", "重挂载后", "再次出栈", "新背景元素加入后", "全部关闭后",
)


def _check_behaviors() -> int:
    actual = _run_node(ROOT / STACK)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"模态栈用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"模态栈用例「{LABELS[index]}」不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_modal_stack.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_modal_stack.py")
    anchor = "[`check_modal_stack.py`](#check_modal_stackpy)"
    if anchor not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_modal_stack.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_modal_stack.py 检查 {summary}")
    for fragment in ("栈顶浮层", "先关闭", "滚动锁定"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_modal_stack.py 小节缺少「{fragment}」说明")


def check_modal_stack() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_modal_stack()
    except (OSError, ValueError) as error:
        print(f"模态浮层栈核对失败，{error}", file=sys.stderr)
        return 2
    print(f"模态浮层栈一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
