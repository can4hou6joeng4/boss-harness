#!/usr/bin/env python3
"""核对队列「查看完整输入」对话框关闭后的键盘焦点。

读取完整正文期间「查看完整输入」按钮被禁用，Chromium 把焦点移回页面根部；
`ModalSurface` 随后才挂载，捕获的触发元素是 `document.body`，交还 body 不会
移动焦点，关闭后键盘位置丢失。这里固定 `modalFocus.ts` 的触发元素判定、
`ModalSurface` 用它并排除 body、`QueueInputDialog` 透传 `returnFocus`、面板把
同一队列项的查看按钮或队列刷新按钮交给弹窗，并用 Node 加载真实模块核对落点
选择与触发元素判定。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
MODAL_SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
VIEW_FOCUS = "apps/desktop/src/renderer/src/data/queueViewFocus.ts"
DIALOG = "apps/desktop/src/renderer/src/shell/QueueInputDialog.tsx"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"

EXPECTED = 8

NODE_SCRIPT = """\
import { modalTriggerUsable } from "./modalFocus.ts";
import { queueViewFocusTarget } from "./queueViewFocus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

expect("条目仍在时交还查看按钮", queueViewFocusTarget(true, true) === "view");
expect("条目仍在且无刷新时仍交还查看按钮", queueViewFocusTarget(true, false) === "view");
expect("条目已离开时交给刷新", queueViewFocusTarget(false, true) === "refresh");
expect("两者都不可用时不移动焦点", queueViewFocusTarget(false, false) === "none");
expect("普通按钮是可用触发元素", modalTriggerUsable(true, true, false, false) === true);
expect("页面根部不能充当触发元素", modalTriggerUsable(true, true, false, true) === false);
expect("断开节点不是可用触发元素", modalTriggerUsable(true, false, false, false) === false);
expect("inert 内的节点不是可用触发元素", modalTriggerUsable(true, true, true, false) === false);

console.log(`PASS ${passed}`);
"""

MODAL_FOCUS_FRAGMENTS = (
    " * 关闭后键盘位置丢失。触发元素必须排除 body。",
    "export function modalTriggerUsable(triggerPresent: boolean, triggerConnected: boolean, triggerInInert: boolean, triggerIsBody: boolean): boolean {",
    "return triggerPresent && triggerConnected && !triggerInInert && !triggerIsBody;",
)

MODAL_SURFACE_FRAGMENTS = (
    'import { pickFocusTarget, modalReturnTarget, modalTriggerUsable, modalTriggerSource, shouldRepairModalFocus } from "../data/modalFocus";',
    "const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest(\"[inert]\") !== null, trigger === document.body);",
    "const fallback = triggerUsable ? null : fallbackTarget();",
)

VIEW_FOCUS_FRAGMENTS = (
    'export type QueueViewFocusTarget = "view" | "refresh" | "none";',
    "export function queueViewFocusTarget(viewPresent: boolean, refreshPresent: boolean): QueueViewFocusTarget {",
    'if (viewPresent) return "view";',
    'if (refreshPresent) return "refresh";',
    'return "none";',
)

DIALOG_FRAGMENTS = (
    "returnFocus?: () => HTMLElement | null;",
    'return <ModalSurface title="队列消息完整输入" onClose={props.onClose} returnFocus={props.returnFocus} className="queue-input-surface">',
)

PANEL_FRAGMENTS = (
    'import { queueViewFocusTarget } from "../data/queueViewFocus";',
    "const viewReturnFocus = () => {",
    'const viewButton = list?.querySelector<HTMLElement>(`[data-queue-view="${CSS.escape(viewing?.item.id ?? "")}"]`) ?? null;',
    'const refreshButton = list?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;',
    "const target = queueViewFocusTarget(viewButton !== null, refreshButton !== null);",
    'return target === "view" ? viewButton : target === "refresh" ? refreshButton : null;',
    "retryAvailable={canRetry(viewing.item)} copyFeedback={copyFeedback} returnFocus={viewReturnFocus}",
    'data-queue-view={item.id} disabled={reading !== null}',
)

FOCUS_NOTE = "关闭「查看完整输入」后，焦点回到该队列项的「查看完整输入」按钮；条目已离开列表时交给队列「刷新」按钮。"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(modal_focus: str, modal_surface: str, view_focus: str, dialog: str, panel: str) -> int:
    checked = 0
    checked += _expect(MODAL_FOCUS_FRAGMENTS, modal_focus, MODAL_FOCUS)
    checked += _expect(MODAL_SURFACE_FRAGMENTS, modal_surface, MODAL_SURFACE)
    checked += _expect(VIEW_FOCUS_FRAGMENTS, view_focus, VIEW_FOCUS)
    checked += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    checked += _expect(PANEL_FRAGMENTS, panel, PANEL)
    if FOCUS_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少队列完整输入的焦点说明")
    if FOCUS_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少队列完整输入的焦点说明")
    checked += 2
    # 反向断言：不能退回把 body 当触发元素、弹窗不透传回退目标或面板不交给刷新按钮的旧写法。
    if 'const triggerUsable = trigger !== null && trigger.isConnected && !trigger.closest("[inert]");' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 触发元素必须经 modalTriggerUsable 判定并排除 document.body")
    if 'return <ModalSurface title="队列消息完整输入" onClose={props.onClose}>' in dialog:
        raise ValueError(f"{DIALOG} 必须把 returnFocus 透传给 ModalSurface")
    if 'copyFeedback={copyFeedback}\n      onCopy=' in panel:
        raise ValueError(f"{PANEL} 完整输入窗口必须提供回退焦点目标")
    return checked + 3


def _check_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "modalFocus.ts").write_text(_read(MODAL_FOCUS), encoding="utf-8")
        (folder / "queueViewFocus.ts").write_text(_read(VIEW_FOCUS), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("队列完整输入焦点用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"队列完整输入焦点用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation(structure: int) -> None:
    docs = _read(DOCS)
    if "`check_queue_view_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_view_focus.py")
    if "(#check_queue_view_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_view_focus.py 链接")
    if f"共 {structure} 项结构、{EXPECTED} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_view_focus.py 检查 {structure} 项结构、{EXPECTED} 项行为")


def check_queue_view_focus() -> tuple[int, int]:
    modal_focus = _read(MODAL_FOCUS)
    modal_surface = _read(MODAL_SURFACE)
    view_focus = _read(VIEW_FOCUS)
    dialog = _read(DIALOG)
    panel = _read(PANEL)
    structure = _check_structure(modal_focus, modal_surface, view_focus, dialog, panel)
    behavior = _check_behaviors()
    _check_documentation(structure)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_view_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"队列完整输入焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列完整输入焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
