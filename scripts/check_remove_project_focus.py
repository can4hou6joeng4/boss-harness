#!/usr/bin/env python3
"""核对移除本地分组后的焦点回退。

确认移除本地分组后，项目行与打开菜单的触发按钮一起卸载，`ModalSurface` 只把
焦点交还触发元素时焦点会落到页面根部。这里固定 `modalFocus.ts` 的回退选择顺序、
`ModalSurface` 仅在触发元素不可用时才使用回退目标、外层把侧栏主分组标题交给
「移除本地分组」弹窗，并用 Node 直接加载真实模块核对三种可用性组合。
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

EXPECTED = 4

NODE_SCRIPT = """\
import { modalReturnTarget } from "./modalFocus.ts";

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
)

MODAL_SURFACE_FRAGMENTS = (
    'import { pickFocusTarget, modalReturnTarget } from "../data/modalFocus";',
    "returnFocus?: () => HTMLElement | null",
    "const returnFocusRef = useRef(returnFocus); returnFocusRef.current = returnFocus;",
    'const triggerUsable = trigger !== null && trigger.isConnected && !trigger.closest("[inert]");',
    "const fallback = triggerUsable ? null : returnFocusRef.current?.() ?? null;",
    'const target = modalReturnTarget(triggerUsable, fallback !== null && fallback.isConnected && !fallback.closest("[inert]"));',
    'if (target === "trigger") trigger?.focus({ preventScroll: true }); else if (target === "fallback") fallback?.focus({ preventScroll: true });',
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
    checked += _expect(APP_SHELL_FRAGMENTS, app_shell, APP_SHELL)
    checked += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    if FOCUS_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少移除本地分组后的焦点说明")
    if FOCUS_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少移除本地分组后的焦点说明")
    checked += 2
    # 反向断言：不能退回只检查触发元素、无条件解析回退或忽略回退可用性的旧写法。
    if 'if (trigger?.isConnected && !trigger.closest("[inert]")) trigger.focus({ preventScroll: true });' in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 关闭时必须经 modalReturnTarget 选择回退目标")
    if "const fallback = returnFocusRef.current?.() ?? null;" in modal_surface:
        raise ValueError(f"{MODAL_SURFACE} 只在触发元素不可用时才解析回退目标")
    if "const mainHeading = useRef<HTMLHeadingElement>(null);" in sidebar:
        raise ValueError(f"{SIDEBAR} 主分组标题必须接受外层 ref，供弹窗回退焦点")
    return checked + 3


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
