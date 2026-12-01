#!/usr/bin/env python3
"""核对从侧栏菜单打开的对话框关闭后的焦点回退。

侧栏会话菜单的「重命名」「删除聊天…」与项目菜单的「更改项目显示名称」会先关闭
菜单再打开 `ModalSurface`，弹窗捕获的触发元素是随后卸载的菜单项。这里固定三个
弹窗都把侧栏主分组标题交给 `returnFocus`，并复用 `modalReturnTarget` 的行为用例
确认只有触发元素不可用时才使用回退。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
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

APP_SHELL_FRAGMENTS = (
    "const sidebarMainHeadingRef = useRef<HTMLHeadingElement>(null);",
    'title="更改显示名称" onClose={() => { if (!renameBusy) setRename(null); }} closeDisabled={renameBusy} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}',
    'title="更改项目显示名称" onClose={() => setRenameProject(null)} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}',
    'title="删除聊天" onClose={() => { if (!deleteBusy) setDeleteSession(null); }} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}',
)

FOCUS_NOTE = "从侧栏菜单打开「重命名」「删除聊天…」或「更改项目显示名称」后，关闭对话框时焦点交给侧栏主分组标题。"

OLD_OPENINGS = (
    'closeDisabled={renameBusy} className="compact-dialog"><form',
    'setRenameProject(null)} className="compact-dialog"><form',
    'if (!deleteBusy) setDeleteSession(null); }} className="compact-dialog"><div',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(app_shell: str) -> int:
    checked = _expect(APP_SHELL_FRAGMENTS, app_shell, APP_SHELL)
    if FOCUS_NOTE not in _read(DESKTOP_GUIDE):
        raise ValueError(f"{DESKTOP_GUIDE} 缺少侧栏对话框的焦点说明")
    if FOCUS_NOTE not in _read(USER_GUIDE):
        raise ValueError(f"{USER_GUIDE} 缺少侧栏对话框的焦点说明")
    checked += 2
    # 反向断言：三个弹窗都必须保留 returnFocus，不能退回没有回退目标的旧写法。
    for opening in OLD_OPENINGS:
        if opening in app_shell:
            raise ValueError(f"{APP_SHELL} 的侧栏菜单对话框缺少 returnFocus 回退")
    return checked + len(OLD_OPENINGS)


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
        raise ValueError("侧栏对话框焦点回退用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"侧栏对话框焦点回退用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation(structure: int) -> None:
    docs = _read(DOCS)
    if "`check_sidebar_dialog_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_sidebar_dialog_focus.py")
    if "(#check_sidebar_dialog_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_sidebar_dialog_focus.py 链接")
    if f"共 {structure} 项结构、{EXPECTED} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_sidebar_dialog_focus.py 检查 {structure} 项结构、{EXPECTED} 项行为")


def check_sidebar_dialog_focus() -> tuple[int, int]:
    structure = _check_structure(_read(APP_SHELL))
    behavior = _check_behaviors()
    _check_documentation(structure)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_sidebar_dialog_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"侧栏对话框焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"侧栏对话框焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
