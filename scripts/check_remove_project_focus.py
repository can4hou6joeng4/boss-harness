#!/usr/bin/env python3
"""核对移除本地分组后的焦点回退。

确认移除本地分组后，项目行与打开菜单的触发按钮一起卸载，且删除与弹窗关闭发生在
同一批提交里：`ModalSurface` 清理时触发元素仍连接，交还后随行删除，焦点落到页面
根部。这里固定 `modalFocus.ts` 的回退选择顺序与下一帧补回退判定、`ModalSurface`
仅在触发元素不可用时才使用回退目标并在下一帧确认焦点没有丢失、外层把侧栏主分组
标题交给「移除本地分组」弹窗，并用 Node 直接加载真实模块核对可用性组合与补回退
判定。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
MODAL_SURFACE = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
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
    'import { pickFocusTarget, modalReturnTarget, modalTriggerUsable, shouldRepairModalFocus } from "../data/modalFocus";',
    "returnFocus?: () => HTMLElement | null",
    "const returnFocusRef = useRef(returnFocus); returnFocusRef.current = returnFocus;",
    "const fallbackTarget = () => {",
    'return fallback !== null && fallback.isConnected && !fallback.closest("[inert]") ? fallback : null;',
    "const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest(\"[inert]\") !== null, trigger === document.body);",
    "const fallback = triggerUsable ? null : fallbackTarget();",
    "const target = modalReturnTarget(triggerUsable, fallback !== null);",
    'if (target === "trigger") trigger?.focus({ preventScroll: true }); else if (target === "fallback") fallback?.focus({ preventScroll: true });',
    'if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;',
    "fallbackTarget()?.focus({ preventScroll: true });",
)

# 同步回退必须先恢复 inert 再判断可用性，同一批提交的删除才不会被误判成「触发元素可用」。
CLEANUP_ORDER = (
    "siblings.forEach(({ el, inert }) => { el.inert = inert; });\n"
    "      const triggerUsable = modalTriggerUsable(trigger !== null, trigger !== null && trigger.isConnected, trigger !== null && trigger.closest(\"[inert]\") !== null, trigger === document.body);\n"
    "      const fallback = triggerUsable ? null : fallbackTarget();\n"
    "      const target = modalReturnTarget(triggerUsable, fallback !== null);"
)

# 同一批提交里触发元素随列表行卸载时，下一帧确认焦点确实丢失才补回退目标。
REPAIR_BLOCK = (
    "requestAnimationFrame(() => {\n"
    "        const active = document.activeElement;\n"
    "        if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;\n"
    "        fallbackTarget()?.focus({ preventScroll: true });\n"
    "      });"
)

APP_SHELL_FRAGMENTS = (
    "const sidebarMainHeadingRef = useRef<HTMLHeadingElement>(null);",
    "mainHeadingRef={sidebarMainHeadingRef}",
    'title="移除本地分组" onClose={() => setRemoveProject(null)} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}',
)

SIDEBAR_FRAGMENTS = (
    "type RefObject } from \"react\";",
    "mainHeadingRef?: RefObject<HTMLHeadingElement>;",
    "const internalMainHeading = useRef<HTMLHeadingElement>(null);",
    "const mainHeading = props.mainHeadingRef ?? internalMainHeading;",
    "<h2 ref={mainHeading} tabIndex={-1}>",
)

FOCUS_NOTE = "确认移除本地分组后，菜单触发按钮随项目行卸载，焦点交给侧栏主分组标题。"
REPAIR_NOTE = "触发按钮随对话框在同一批提交里卸载时，关闭后下一帧确认焦点没有丢失，再交给侧栏主分组标题。"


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
    checked += _expect((CLEANUP_ORDER,), modal_surface, MODAL_SURFACE)
    checked += _expect((REPAIR_BLOCK,), modal_surface, MODAL_SURFACE)
    checked += _expect(APP_SHELL_FRAGMENTS, app_shell, APP_SHELL)
    checked += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    if FOCUS_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少移除本地分组后的焦点说明")
    if FOCUS_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少移除本地分组后的焦点说明")
    if REPAIR_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少同批卸载后的下一帧回退说明")
    if REPAIR_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少同批卸载后的下一帧回退说明")
    checked += 4
    # 反向断言：不能退回只检查触发元素、无条件解析回退或忽略回退可用性的旧写法。
    if 'if (trigger?.isConnected && !trigger.closest("[inert]")) trigger.focus({ preventScroll: true });' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 关闭时必须经 modalReturnTarget 选择回退目标")
    if "const fallback = fallbackTarget();" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 只在触发元素不可用时才解析回退目标")
    if "requestAnimationFrame(() => { fallbackTarget()?.focus" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 下一帧补回退前必须确认焦点确实丢失")
    if 'const triggerUsable = trigger !== null && trigger.isConnected && !trigger.closest("[inert]");' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 触发元素必须经 modalTriggerUsable 判定并排除 document.body")
    if "const mainHeading = useRef<HTMLHeadingElement>(null);" in sidebar:
        raise ValueError(f"{SIDEBAR} 主分组标题必须接受外层 ref，供弹窗回退焦点")
    return checked + 5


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


def _check_documentation(structure: int) -> None:
    docs = _read(DOCS)
    if "`check_remove_project_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_remove_project_focus.py")
    if "(#check_remove_project_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_remove_project_focus.py 链接")
    if f"共 {structure} 项结构、{EXPECTED} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_remove_project_focus.py 检查 {structure} 项结构、{EXPECTED} 项行为")


def check_remove_project_focus() -> tuple[int, int]:
    modal_focus = _read(MODAL_FOCUS)
    modal_surface = _read(MODAL_SURFACE)
    app_shell = _read(APP_SHELL)
    sidebar = _read(SIDEBAR)
    structure = _check_structure(modal_focus, modal_surface, app_shell, sidebar)
    behavior = _check_behaviors()
    _check_documentation(structure)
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
