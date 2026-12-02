#!/usr/bin/env python3
"""核对侧栏隐藏 / 移动聊天后的键盘焦点交接。

「在侧栏隐藏」在隐藏开关关闭时会把会话行从列表移除；「移至项目」会让行换组，
目标项目折叠时行直接消失。Popover 只能把焦点交回触发按钮，触发按钮随行卸载后
焦点落到页面根部。这里固定 `sidebarSessionFocus.ts` 的结算与落点选择、侧栏回执、
5 秒超时与菜单动作顺序，并用 Node 直接加载真实模块核对 9 个用例。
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
HELPER = "apps/desktop/src/renderer/src/data/sidebarSessionFocus.ts"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"

EXPECTED = 9

NODE_SCRIPT = """\
import { sidebarSessionFocusSettled, sidebarSessionFocusTarget } from "./sidebarSessionFocus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const hidden = new Set(["a"]);
expect("隐藏已生效", sidebarSessionFocusSettled({ id: "a", hidden: true }, hidden, undefined));
expect("隐藏未生效", !sidebarSessionFocusSettled({ id: "b", hidden: true }, hidden, undefined));
expect("取消隐藏已生效", sidebarSessionFocusSettled({ id: "b", hidden: false }, hidden, undefined));
expect("取消隐藏未生效", !sidebarSessionFocusSettled({ id: "a", hidden: false }, hidden, undefined));
expect("移动已生效", sidebarSessionFocusSettled({ id: "a", folderId: "p1" }, hidden, "p1"));
expect("移动未生效", !sidebarSessionFocusSettled({ id: "a", folderId: "p1" }, hidden, "p2"));
expect("缺少目标不结算", !sidebarSessionFocusSettled({ id: "a" }, hidden, "p1"));
expect("行可见交给行", sidebarSessionFocusTarget(true) === "row");
expect("行不可见交给主标题", sidebarSessionFocusTarget(false) === "main-heading");

console.log(`PASS ${passed}`);
"""

HELPER_FRAGMENTS = (
    'export type SidebarSessionFocusTarget = "row" | "main-heading";',
    "export interface SidebarSessionFocusReceipt {",
    "hidden?: boolean;",
    "folderId?: string;",
    "export function sidebarSessionFocusTarget(rowVisible: boolean): SidebarSessionFocusTarget {",
    'return rowVisible ? "row" : "main-heading";',
    "export function sidebarSessionFocusSettled(",
    "if (receipt.hidden !== undefined) return hidden.has(receipt.id) === receipt.hidden;",
    "return receipt.folderId !== undefined && currentFolderId === receipt.folderId;",
)

SIDEBAR_FRAGMENTS = (
    'import { sidebarSessionFocusSettled, sidebarSessionFocusTarget, type SidebarSessionFocusReceipt } from "../data/sidebarSessionFocus";',
    "const sessionFocus = useRef<SidebarSessionFocusReceipt | null>(null);",
    "const sessionFocusTimer = useRef<number | undefined>(undefined);",
    "const markSessionFocus = (receipt: SidebarSessionFocusReceipt) => {",
    "const markSessionFocus = (receipt: SidebarSessionFocusReceipt) => {\n    sessionFocus.current = receipt;\n    window.clearTimeout(sessionFocusTimer.current);",
    "window.setTimeout(() => { sessionFocus.current = null; }, 5000);",
    "useEffect(() => () => window.clearTimeout(sessionFocusTimer.current), []);",
    "const pending = sessionFocus.current;",
    "if (!allSessions.some(item => item.id === pending.id)) return;",
    "const currentFolderId = props.folders.find(folder => folder.sessions.some(item => item.id === pending.id))?.id;",
    "if (!sidebarSessionFocusSettled(pending, hidden, currentFolderId)) return;",
    "if (!sidebarSessionFocusSettled(pending, hidden, currentFolderId)) return;\n    sessionFocus.current = null;\n    window.clearTimeout(sessionFocusTimer.current);",
    "if (active !== null && active !== document.body && active.isConnected) return;",
    'if (active !== null && active !== document.body && active.isConnected) return;\n    const row = [...(sidebarRef.current?.querySelectorAll<HTMLElement>("[data-session-id]") ?? [])]\n      .find(element => element.dataset.sessionId === pending.id);\n    if (sidebarSessionFocusTarget(row !== undefined) === "row") row?.querySelector<HTMLElement>(".session-select")?.focus();\n    else mainHeading.current?.focus();',
    'if (sidebarSessionFocusTarget(row !== undefined) === "row") row?.querySelector<HTMLElement>(".session-select")?.focus();',
    "else mainHeading.current?.focus();",
    "}, [allSessions, hidden, props.folders]);",
    "markSessionFocus({ id: session.id, hidden: false }); props.onUnhideSession?.(session.id); close();",
    "markSessionFocus({ id: session.id, hidden: true }); props.onHide(session.id); close();",
    "markSessionFocus({ id: session.id, folderId: folder.id }); props.onMoveSession(session.id, folder.id); close();",
)

DESKTOP_GUIDE_FRAGMENTS = (
    "从侧栏菜单隐藏或移动聊天后，焦点会落到移动后的会话行",
    "目标不可见时交给主分组标题",
)

USER_GUIDE_FRAGMENTS = (
    "从侧栏菜单隐藏或移动聊天后，焦点会落到移动后的会话行",
    "目标不可见时交给主分组标题",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(helper: str, sidebar: str) -> int:
    checked = 0
    checked += _expect(HELPER_FRAGMENTS, helper, HELPER)
    checked += _expect(SIDEBAR_FRAGMENTS, sidebar, SIDEBAR)
    checked += _expect(DESKTOP_GUIDE_FRAGMENTS, _read(DESKTOP_GUIDE), DESKTOP_GUIDE)
    checked += _expect(USER_GUIDE_FRAGMENTS, _read(USER_GUIDE), USER_GUIDE)
    # 反向断言：菜单动作必须先记录回执，不能保留直接 close 的旧写法。
    if "onClick={() => { props.onHide(session.id); close(); }}" in sidebar:
        raise ValueError(f"{SIDEBAR} 的隐藏动作必须在关闭菜单前记录焦点回执")
    if "onClick={() => { props.onUnhideSession?.(session.id); close(); }}" in sidebar:
        raise ValueError(f"{SIDEBAR} 的取消隐藏动作必须在关闭菜单前记录焦点回执")
    if "onClick={() => { props.onMoveSession(session.id, folder.id); close(); }}" in sidebar:
        raise ValueError(f"{SIDEBAR} 的移动动作必须在关闭菜单前记录焦点回执")
    return checked + 3


def _check_behaviors() -> int:
    source = _read(HELPER)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "sidebarSessionFocus.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("侧栏隐藏 / 移动焦点行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"侧栏隐藏 / 移动焦点行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_sidebar_session_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_sidebar_session_focus.py")
    if "(#check_sidebar_session_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_sidebar_session_focus.py 链接")
    if "共 36 项结构、9 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_sidebar_session_focus.py 检查 33 项结构、9 项行为")
    return 2


def check_sidebar_session_focus() -> tuple[int, int]:
    helper = _read(HELPER)
    sidebar = _read(SIDEBAR)
    structure = _check_structure(helper, sidebar)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_sidebar_session_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"侧栏隐藏 / 移动焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"侧栏隐藏 / 移动焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
