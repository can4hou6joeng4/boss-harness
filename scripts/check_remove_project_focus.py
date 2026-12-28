#!/usr/bin/env python3
"""核对移除本地分组后的焦点回退。

确认移除本地分组后，项目行与打开菜单的触发按钮一起卸载，且删除与弹窗关闭发生在
同一批提交里：`ModalSurface` 清理时触发元素仍连接，交还后随行删除，焦点落到页面
根部。点击遮罩关闭同理：清理在 mousedown 处理器里同步执行，浏览器默认行为随后
抢走焦点。这里固定 `modalFocus.ts` 的回退选择顺序与下一帧补回退判定、`ModalSurface`
仅在触发元素不可用时才使用回退目标并在下一帧确认焦点没有丢失且重新判定触发元素
可用性、外层把侧栏主分组标题交给「移除本地分组」弹窗，并用 Node 直接加载真实模块
核对可用性组合与补回退判定。
"""

from __future__ import annotations

from pathlib import Path
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
MODAL_SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PROJECT_DIALOGS = "apps/desktop/src/renderer/src/components/ProjectDialogs.tsx"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"

EXPECTED = 13

NODE_SCRIPT = """\
import { modalReturnTarget, modalTriggerUsable, shouldRepairModalFocus } from "./modalFocus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

expect("触发元素可用时优先交还", modalReturnTarget(true, true) === "trigger");
expect("只有触发元素可用时交还", modalReturnTarget(true, false) === "trigger");
expect("触发元素不可用时使用回退", modalReturnTarget(false, true) === "fallback");
expect("两者都不可用时不移动焦点", modalReturnTarget(false, false) === "none");
expect("焦点仍在连接节点上时不补回退", shouldRepairModalFocus(true, false) === false);
expect("焦点落在页面根部时补回退", shouldRepairModalFocus(true, true) === true);
expect("焦点落在断开节点上时补回退", shouldRepairModalFocus(false, false) === true);
expect("焦点为空且页面根部时补回退", shouldRepairModalFocus(false, true) === true);
expect("触发元素连接时可用", modalTriggerUsable(true, true, false, false) === true);
expect("触发元素为页面根部时不可用", modalTriggerUsable(true, true, false, true) === false);
expect("触发元素断开时不可用", modalTriggerUsable(true, false, false, false) === false);
expect("触发元素在 inert 内时不可用", modalTriggerUsable(true, true, true, false) === false);
expect("没有触发元素时不可用", modalTriggerUsable(false, false, false, false) === false);

console.log(`PASS ${passed}`);
"""

# 把 useLayoutEffect 返回的清理函数从源码里括号配对地取出来，在桩环境里真实执行。
# 静态片段只能保证文字存在，这里直接验证控制流：同批卸载时必须真的排入下一帧补焦。
CLEANUP_HARNESS = """

const cleanupSource: string = __CLEANUP_SOURCE__;

interface ElementStub {
  isConnected: boolean;
  inert: boolean;
  focusCalls: number;
  focus: (options?: { preventScroll?: boolean }) => void;
  closest: (selector: string) => ElementStub | null;
}

const documentStub: { activeElement: ElementStub | { isConnected: boolean; focus?: () => void } | null; body: { isConnected: boolean }; removeEventListener: () => void } = {
  activeElement: null,
  body: { isConnected: true },
  removeEventListener: () => {},
};

function element(inInertOwner: ElementStub | null = null): ElementStub {
  const stub: ElementStub = {
    isConnected: true,
    inert: false,
    focusCalls: 0,
    focus: () => { stub.focusCalls += 1; documentStub.activeElement = stub; },
    closest: () => inInertOwner,
  };
  return stub;
}

interface CleanupRun { frames: Array<() => void>; siblings: Array<{ el: ElementStub; inert: boolean }>; }

function runCleanup(trigger: ElementStub | null, fallback: ElementStub | null): CleanupRun {
  const frames: Array<() => void> = [];
  const sibling = element();
  sibling.inert = true;
  const siblings = [{ el: sibling, inert: false }];
  const modalId = { current: Symbol("modal") };
  // 栈行为本身由 check_modal_stack.py 覆盖；这里模拟关闭最后一个浮层时恢复背景。
  const popModal = (): void => { siblings.forEach(item => { item.el.inert = item.inert; }); };
  const build = new Function(
    "handle", "focus", "trigger", "siblings", "fallbackTarget", "modalTriggerUsable",
    "modalReturnTarget", "shouldRepairModalFocus", "document", "requestAnimationFrame",
    "popModal", "modalId", `return (${cleanupSource});`,
  );
  const cleanup = build(
    () => {}, () => {}, trigger, siblings, () => fallback,
    modalTriggerUsable, modalReturnTarget, shouldRepairModalFocus,
    documentStub, (callback: () => void) => { frames.push(callback); },
    popModal, modalId,
  ) as () => void;
  cleanup();
  return { frames, siblings };
}

const batchedTrigger = element();
const batchedFallback = element();
const batched = runCleanup(batchedTrigger, batchedFallback);
expect("清理时先交还仍连接的触发元素", batchedTrigger.focusCalls === 1);
expect("清理时恢复 siblings 的 inert", batched.siblings.every(item => item.el.inert === item.inert));
batchedTrigger.isConnected = false;
documentStub.activeElement = documentStub.body;
batched.frames.forEach(run => run());
expect("同批卸载后下一帧确实排入补焦", batchedFallback.focusCalls === 1);

const keptTrigger = element();
const keptFallback = element();
const kept = runCleanup(keptTrigger, keptFallback);
documentStub.activeElement = keptTrigger;
kept.frames.forEach(run => run());
expect("焦点仍在触发元素上时不补回退", keptFallback.focusCalls === 0);

const movedTrigger = element();
const movedFallback = element();
const moved = runCleanup(movedTrigger, movedFallback);
documentStub.activeElement = element();
moved.frames.forEach(run => run());
expect("用户已移到别处时不补回退", movedFallback.focusCalls === 0);

const bareTrigger = element();
const bare = runCleanup(bareTrigger, null);
bareTrigger.isConnected = false;
documentStub.activeElement = documentStub.body;
bare.frames.forEach(run => run());
expect("没有回退目标时下一帧安全退出", bare.frames.length === 1);

// 点击遮罩关闭：清理里的同步聚焦被 mousedown 默认行为抢走，下一帧焦点在页面根部。
// 未传 returnFocus 的弹窗只能靠重试触发元素，否则焦点永久丢失。
const backdropTrigger = element();
const backdrop = runCleanup(backdropTrigger, null);
expect("遮罩关闭时清理先聚焦触发元素", backdropTrigger.focusCalls === 1);
documentStub.activeElement = documentStub.body;
backdrop.frames.forEach(run => run());
expect("遮罩关闭且无回退目标时下一帧重试触发元素", backdropTrigger.focusCalls === 2 && documentStub.activeElement === backdropTrigger);

// 同批卸载时触发元素已断开：此时不能盲目重试，仍由回退目标接管。
const brokenTrigger = element();
const brokenFallback = element();
const broken = runCleanup(brokenTrigger, brokenFallback);
brokenTrigger.isConnected = false;
documentStub.activeElement = documentStub.body;
broken.frames.forEach(run => run());
expect("触发元素断开时仍由回退目标接管", brokenFallback.focusCalls === 1 && brokenTrigger.focusCalls === 1);

console.log(`PASS ${passed}`);
"""

MODAL_FOCUS_FRAGMENTS = (
    " * 弹窗关闭时的焦点回退顺序。",
    "原触发元素仍连接且未被 inert 时交还给它；触发元素随菜单或列表项卸载时（例如",
    "确认移除本地分组），改用调用方提供的回退目标；两者都不可用时不移动焦点。",
    'export type ModalReturnTarget = "trigger" | "fallback" | "none";',
    "export function modalReturnTarget(triggerUsable: boolean, fallbackUsable: boolean): ModalReturnTarget {",
    'if (triggerUsable) return "trigger";',
    'if (fallbackUsable) return "fallback";',
    'return "none";',
    " * 下一帧焦点落在页面根部或已断开节点时才补回退，用户已移到别处时不抢占。",
    " * 关闭后键盘位置丢失。触发元素必须排除 body。",
    "export function modalTriggerUsable(triggerPresent: boolean, triggerConnected: boolean, triggerInInert: boolean, triggerIsBody: boolean): boolean {",
    "return triggerPresent && triggerConnected && !triggerInInert && !triggerIsBody;",
    "export function shouldRepairModalFocus(activeConnected: boolean, activeIsBody: boolean): boolean {",
    "return !activeConnected || activeIsBody;",
)

MODAL_SURFACE_FRAGMENTS = (
    'import { pickFocusTarget, modalReturnTarget, modalTriggerUsable, modalTriggerSource, shouldRepairModalFocus } from "../data/modalFocus";',
    "returnFocus?: () => HTMLElement | null",
    "const returnFocusRef = useRef(returnFocus); returnFocusRef.current = returnFocus;",
    "const fallbackTarget = () => {",
    'return fallback !== null && fallback.isConnected && !fallback.closest("[inert]") ? fallback : null;',
    "const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest(\"[inert]\") !== null, trigger === document.body);",
    "const fallback = triggerUsable ? null : fallbackTarget();",
    "const target = modalReturnTarget(triggerUsable, fallback !== null);",
    'if (target === "trigger") trigger?.focus({ preventScroll: true }); else if (target === "fallback") fallback?.focus({ preventScroll: true });',
    'if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;',
    'const again = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest("[inert]") !== null, trigger === document.body);',
    "const fallback = again ? null : fallbackTarget();",
    "const retry = modalReturnTarget(again, fallback !== null);",
    'if (retry === "trigger") trigger?.focus({ preventScroll: true }); else if (retry === "fallback") fallback?.focus({ preventScroll: true });',
)

# 清理函数的控制流整段固定：从移除监听开始，按共享模态栈重算 inert、选择并聚焦目标、
# 下一帧确认焦点确实丢失后再补回退，中间不得插入、删除或换序任何语句（包括提前 return）。
CLEANUP_FLOW = (
    "    return () => {\n"
    '      document.removeEventListener("keydown", handle, true); document.removeEventListener("focusin", focus);\n'
    "      // 先按新栈重算 inert 再判断可用性：顺序反过来会把仍在 inert 的回退目标误判为不可用，\n"
    "      // 或把已经恢复可用的触发元素误判为不可用。\n"
    "      popModal(modalId.current);\n"
    '      const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest("[inert]") !== null, trigger === document.body);\n'
    "      const fallback = triggerUsable ? null : fallbackTarget();\n"
    "      const target = modalReturnTarget(triggerUsable, fallback !== null);\n"
    '      if (target === "trigger") trigger?.focus({ preventScroll: true }); else if (target === "fallback") fallback?.focus({ preventScroll: true });\n'
    "      // 触发元素与弹窗同批卸载时（确认移除本地分组、删除聊天成功），此处它仍连接，\n"
    "      // 聚焦后随列表行一起删除，焦点落到页面根部。点击遮罩关闭时同理：清理在\n"
    "      // mousedown 处理器里同步执行，浏览器随后的默认行为又抢走焦点。下一帧确认焦点\n"
    "      // 确实丢失才修复，用户已移到别处时不抢占；重新判定触发元素可用性，这样未传\n"
    "      // returnFocus 的弹窗也能回到触发按钮，而不是只有少数调用方能兜底。\n"
    "      requestAnimationFrame(() => {\n"
    "        const active = document.activeElement;\n"
    "        if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;\n"
    '        const again = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest("[inert]") !== null, trigger === document.body);\n'
    "        const fallback = again ? null : fallbackTarget();\n"
    "        const retry = modalReturnTarget(again, fallback !== null);\n"
    '        if (retry === "trigger") trigger?.focus({ preventScroll: true }); else if (retry === "fallback") fallback?.focus({ preventScroll: true });\n'
    "      });\n"
    "    };"
)

APP_SHELL_FRAGMENTS = (
    "const sidebarMainHeadingRef = useRef<HTMLHeadingElement>(null);",
    "mainHeadingRef={sidebarMainHeadingRef}",
)

SIDEBAR_FRAGMENTS = (
    "type RefObject } from \"react\";",
    "mainHeadingRef?: RefObject<HTMLHeadingElement | null>;",
    "const internalMainHeading = useRef<HTMLHeadingElement>(null);",
    "const mainHeading = props.mainHeadingRef ?? internalMainHeading;",
    "<h2 ref={mainHeading} tabIndex={-1}>",
)

FOCUS_NOTE = "确认移除本地分组后，菜单触发按钮随项目行卸载，焦点交给侧栏主分组标题。"
REPAIR_NOTE = "触发按钮随对话框在同一批提交里卸载时，关闭后下一帧确认焦点没有丢失，再交给侧栏主分组标题。"
BACKDROP_NOTE = "点击弹窗外暗色遮罩关闭时，下一帧确认焦点没有丢失再交还弹窗的触发按钮；未设回退目标的弹窗也不会把焦点留在页面根部。"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(modal_focus: str, modal_surface: str, app_shell: str, sidebar: str) -> int:
    checked = 0
    checked += _expect(MODAL_FOCUS_FRAGMENTS, modal_focus, MODAL_FOCUS)
    checked += _expect(MODAL_SURFACE_FRAGMENTS, modal_surface, MODAL_SURFACE)
    checked += _expect((CLEANUP_FLOW,), modal_surface, MODAL_SURFACE)
    checked += _expect(APP_SHELL_FRAGMENTS, app_shell, APP_SHELL)
    checked += _expect(('title="移除本地分组" onClose={onCloseRemoveProject} className="compact-dialog" returnFocus={returnFocus}',), _read(PROJECT_DIALOGS), PROJECT_DIALOGS)
    checked += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    if FOCUS_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少移除本地分组后的焦点说明")
    if FOCUS_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少移除本地分组后的焦点说明")
    if REPAIR_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少同批卸载后的下一帧回退说明")
    if REPAIR_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少同批卸载后的下一帧回退说明")
    if BACKDROP_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少遮罩关闭后的焦点说明")
    if BACKDROP_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少遮罩关闭后的焦点说明")
    checked += 6
    # 反向断言：不能退回只检查触发元素、无条件解析回退或忽略回退可用性的旧写法。
    if 'if (trigger?.isConnected && !trigger.closest("[inert]")) trigger.focus({ preventScroll: true });' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 关闭时必须经 modalReturnTarget 选择回退目标")
    if "const fallback = fallbackTarget();" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 只在触发元素不可用时才解析回退目标")
    if "requestAnimationFrame(() => { fallbackTarget()?.focus" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 下一帧补回退前必须确认焦点确实丢失")
    # 反向断言：下一帧不能只走 returnFocus，否则未传它的弹窗在遮罩关闭时永久丢焦点。
    if "        fallbackTarget()?.focus({ preventScroll: true });\n      });" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 下一帧修复必须先重试仍可用的触发元素，不能只走 returnFocus")
    if 'const triggerUsable = trigger !== null && trigger.isConnected && !trigger.closest("[inert]");' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 触发元素必须经 modalTriggerUsable 判定并排除 document.body")
    if "const mainHeading = useRef<HTMLHeadingElement>(null);" in sidebar:
        raise ValueError(f"{SIDEBAR} 主分组标题必须接受外层 ref，供弹窗回退焦点")
    return checked + 8


def _extract_cleanup(surface: str) -> str:
    """括号配对地取出 useLayoutEffect 返回的清理函数源码，供运行时樁环境执行。"""
    marker = "    return () => {"
    start = surface.find(marker)
    if start < 0:
        raise ValueError(f"{MODAL_SURFACE} 缺少 useLayoutEffect 返回的清理函数")
    depth = 0
    for index in range(start + len("    return "), len(surface)):
        char = surface[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return surface[start + len("    return "):index + 1]
    raise ValueError(f"{MODAL_SURFACE} 清理函数括号不配对")


def _check_cleanup_behavior(modal_surface: str) -> int:
    cleanup = _extract_cleanup(modal_surface)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        focus_source = _read(MODAL_FOCUS)
        (folder / "modalFocus.ts").write_text(focus_source, encoding="utf-8")
        harness = folder / "cleanup.ts"
        prefix = (
            'import { modalReturnTarget, modalTriggerUsable, shouldRepairModalFocus } from "./modalFocus.ts";\n'
            "let passed = 0;\n"
            "function expect(label: string, condition: boolean): void {\n"
            "  if (!condition) {\n"
            "    console.error(`FAIL ${label}`);\n"
            "    process.exit(1);\n"
            "  }\n"
            "  passed += 1;\n"
            "}\n"
        )
        harness.write_text(prefix + CLEANUP_HARNESS.replace("__CLEANUP_SOURCE__", json.dumps(cleanup)), encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("移除本地分组下一帧补焦用例失败：" + detail[:400])
    if "PASS 9" not in result.stdout:
        raise ValueError(f"移除本地分组下一帧补焦用例数量不符：{result.stdout.strip()}")
    return 9


def _check_behaviors() -> int:
    source = _read(MODAL_FOCUS)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "modalFocus.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("移除本地分组焦点回退用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"移除本地分组焦点回退用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_remove_project_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_remove_project_focus.py")
    if "(#check_remove_project_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_remove_project_focus.py 链接")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_remove_project_focus.py 检查 {structure} 项结构、{behavior} 项行为")


def check_remove_project_focus() -> tuple[int, int]:
    modal_focus = _read(MODAL_FOCUS)
    modal_surface = _read(MODAL_SURFACE)
    app_shell = _read(APP_SHELL)
    sidebar = _read(SIDEBAR)
    structure = _check_structure(modal_focus, modal_surface, app_shell, sidebar)
    behavior = _check_behaviors() + _check_cleanup_behavior(modal_surface)
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_remove_project_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"移除本地分组焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"移除本地分组焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
