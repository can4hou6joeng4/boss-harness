#!/usr/bin/env python3
"""核对从侧栏菜单打开的对话框关闭后的焦点回退。

侧栏会话菜单的「重命名」「删除聊天…」与项目菜单的「更改项目显示名称」会先关闭
菜单再打开 `ModalSurface`。`Popover` 在 selection / escape 关闭路径中先把焦点交回
持久锚点按钮（行内 `.session-select` / `.session-overflow` 或项目按钮），因此取消或
完成时弹窗捕获的是仍可用的触发元素，`modalReturnTarget` 交还它；确认删除聊天成功
时该行与弹窗在同一批提交里卸载，触发元素随之失效，rc.992 的下一帧补焦交给
`returnFocus` 指向的侧栏主分组标题。这里固定三个弹窗的 `returnFocus` 接线、`Popover`
的持久触发按钮回焦片段与 `modalReturnTarget` 的行为用例。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
POPOVER = "apps/desktop/src/renderer/src/components/Popover.tsx"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PROJECT_DIALOGS = "apps/desktop/src/renderer/src/components/ProjectDialogs.tsx"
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
    'title="删除聊天" onClose={() => { if (!deleteBusy) setDeleteSession(null); }} closeDisabled={deleteBusy} className="compact-dialog" returnFocus={() => sidebarMainHeadingRef.current}',
)

# 菜单项点击后 Popover 先把焦点交回持久锚点按钮，再关闭菜单；弹窗随后捕获到的
# 就是这个按钮，因此取消或完成路径不需要靠 returnFocus 回退。菜单保持打开、弹窗
# 抢走焦点时 activeElement 仍在浮层内，模态必须靠 Popover 写入的 aria-controls
# 找回同一个按钮；这里一并固定该写入与 cleanup 的移除。
POPOVER_FRAGMENTS = (
    'const trigger = anchor.querySelector<HTMLElement>(":scope > button, :scope > [aria-haspopup=\'menu\']")',
    'for (const [name, value] of [["aria-haspopup", "menu"], ["aria-controls", id], ["aria-expanded", "true"]]) {',
    'addedAttributes.forEach(({ name, value }) => { if (trigger?.getAttribute(name) === value) trigger.removeAttribute(name); });',
    'const triggerFocus = previousFocus && anchor.contains(previousFocus) ? previousFocus : trigger;',
    'if ((nextReason === "selection" || nextReason === "escape") && menu.contains(document.activeElement)',
    '&& target?.isConnected && !target.closest("[inert]")) target.focus({ preventScroll: true });',
)

FOCUS_NOTE = "从侧栏菜单打开「重命名」「删除聊天…」或「更改项目显示名称」后，取消或完成时焦点回到该行的触发按钮；确认删除聊天成功后该行已移除，焦点交给侧栏主分组标题。"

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


def _check_structure(popover: str, app_shell: str) -> int:
    checked = _expect(POPOVER_FRAGMENTS, popover, POPOVER)
    checked += _expect(APP_SHELL_FRAGMENTS, app_shell, APP_SHELL)
    checked += _expect(('title="更改项目显示名称" onClose={onCloseRenameProject} className="compact-dialog" returnFocus={returnFocus}',), _read(PROJECT_DIALOGS), PROJECT_DIALOGS)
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
    structure = _check_structure(_read(POPOVER), _read(APP_SHELL))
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
