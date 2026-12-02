#!/usr/bin/env python3
"""核对侧栏归档 / 恢复后的键盘焦点交接。

从侧栏会话菜单归档或恢复聊天后，会话行会移动到另一个分组；分组关闭或会话被
隐藏时行会直接消失。Popover 只能把焦点交回触发按钮，触发按钮随行卸载后焦点
落到页面根部。这里固定 `sidebarArchiveFocusTarget` 的落点选择、会话区的回执与
结算条件、可见焦点描边和指南说明，并用 Node 直接加载真实模块核对 6 个用例。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
HELPER = "apps/desktop/src/renderer/src/data/sidebarArchiveFocus.ts"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"

EXPECTED = 6

NODE_SCRIPT = """\
import { sidebarArchiveFocusTarget } from "./sidebarArchiveFocus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

expect("归档后会话仍可见", sidebarArchiveFocusTarget(true, true, true) === "row");
expect("归档后分组可见", sidebarArchiveFocusTarget(true, false, true) === "archived-heading");
expect("归档后分组关闭", sidebarArchiveFocusTarget(true, false, false) === "main-heading");
expect("恢复后会话仍可见", sidebarArchiveFocusTarget(false, true, true) === "row");
expect("恢复后会话被隐藏", sidebarArchiveFocusTarget(false, false, true) === "main-heading");
expect("恢复后分组关闭", sidebarArchiveFocusTarget(false, false, false) === "main-heading");

console.log(`PASS ${passed}`);
"""

HELPER_FRAGMENTS = (
    'export type SidebarArchiveFocusTarget = "row" | "archived-heading" | "main-heading";',
    "export function sidebarArchiveFocusTarget(archived: boolean, rowVisible: boolean, archivedHeadingVisible: boolean): SidebarArchiveFocusTarget {",
    'if (rowVisible) return "row";',
    'return archived && archivedHeadingVisible ? "archived-heading" : "main-heading";',
)

SIDEBAR_FRAGMENTS = (
    'import { sidebarArchiveFocusTarget } from "../data/sidebarArchiveFocus";',
    "const archiveFocus = useRef<{ id: string; archived: boolean } | null>(null);",
    "const archiveFocusTimer = useRef<number | undefined>(undefined);",
    "const sidebarRef = useRef<HTMLElement>(null);",
    "const internalMainHeading = useRef<HTMLHeadingElement>(null);",
    "const mainHeading = props.mainHeadingRef ?? internalMainHeading;",
    "const markArchiveFocus = (id: string, archived: boolean) => {",
    "window.setTimeout(() => { archiveFocus.current = null; }, 5000);",
    "useEffect(() => () => window.clearTimeout(archiveFocusTimer.current), []);",
    "const pending = archiveFocus.current;",
    "if (!session || (session.archived === true) !== pending.archived) return;",
    "if (active !== null && active !== document.body && active.isConnected) return;",
    "sidebarArchiveFocusTarget(pending.archived, row !== undefined, preferences.showArchived)",
    'if (target === "row") row?.querySelector<HTMLElement>(".session-select")?.focus();',
    'else if (target === "archived-heading") archivedHeading.current?.focus();',
    "else mainHeading.current?.focus();",
    "data-session-id={session.id}",
    "markArchiveFocus(session.id, false); props.onUnarchive(session); close();",
    "markArchiveFocus(session.id, true); props.onArchive(session); close();",
    "<aside ref={sidebarRef}",
    "<h2 ref={mainHeading} tabIndex={-1}>",
)

STYLE_FRAGMENTS = (
    ".sidebar-section-heading h2:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }",
)

DESKTOP_GUIDE_FRAGMENTS = (
    "从侧栏菜单归档或恢复聊天后，焦点会落到移动后的会话行",
    "目标不可见时交给「已归档」或主分组标题",
)

USER_GUIDE_FRAGMENTS = (
    "从侧栏菜单归档或恢复聊天后，焦点会落到移动后的会话行",
    "目标不可见时交给「已归档」或主分组标题",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(helper: str, sidebar: str, styles: str) -> int:
    checked = 0
    checked += _expect(HELPER_FRAGMENTS, helper, HELPER)
    checked += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    checked += _expect(STYLE_FRAGMENTS, styles, STYLES)
    checked += _expect(DESKTOP_GUIDE_FRAGMENTS, _read(DESKTOP_GUIDE), DESKTOP_GUIDE)
    checked += _expect(USER_GUIDE_FRAGMENTS, _read(USER_GUIDE), USER_GUIDE)
    # 反向断言：菜单动作必须先记录回执，不能保留直接 close 的旧写法。
    if "onClick={() => { props.onUnarchive(session); close(); }}" in sidebar:
        raise ValueError(f"{SIDEBAR} 的恢复动作必须在关闭菜单前记录焦点回执")
    if "onClick={() => { props.onArchive(session); close(); }}" in sidebar:
        raise ValueError(f"{SIDEBAR} 的归档动作必须在关闭菜单前记录焦点回执")
    return checked + 2


def _check_behaviors() -> int:
    source = _read(HELPER)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "sidebarArchiveFocus.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("侧栏归档焦点行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"侧栏归档焦点行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_sidebar_archive_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_sidebar_archive_focus.py")
    if "共 32 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_sidebar_archive_focus.py 检查 31 项结构、6 项行为")
    return 2


def check_sidebar_archive_focus() -> tuple[int, int]:
    helper = _read(HELPER)
    sidebar = _read(SIDEBAR)
    styles = _read(STYLES)
    structure = _check_structure(helper, sidebar, styles)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_sidebar_archive_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"侧栏归档焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"侧栏归档焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
