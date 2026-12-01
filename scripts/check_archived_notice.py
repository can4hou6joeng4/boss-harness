#!/usr/bin/env python3
"""核对归档会话输入区的恢复提示不会指向隐藏的侧栏分组。

侧栏「已归档」分组由本地显示偏好控制且默认关闭。归档会话的输入区若固定
提示「在侧栏『已归档』中恢复」，默认配置下用户找不到该分组，也没有开启
入口。这里固定 `archivedNoticeCopy` 的两条分支、会话区接线、入口点击后的焦点交回、
提示样式与侧栏展开，并要求桌面 / 用户指南说明分组关闭时的入口与侧栏收起时的
展开行为。行为侧把真实 `archivedNotice.ts` 复制到临时目录，由 Node 直接加载
核对文案与入口互斥。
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
NOTICE = "apps/desktop/src/renderer/src/data/archivedNotice.ts"
AREA = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"

EXPECTED = 6

NODE_SCRIPT = """\
import { archivedNoticeCopy } from "./archivedNotice.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const hidden = archivedNoticeCopy(false);
expect("关闭分组说明", hidden.text.includes("侧栏「已归档」分组当前未显示") && hidden.text.includes("开启后可在其中恢复"));
expect("关闭分组入口", hidden.action === "在侧栏显示已归档");
const visible = archivedNoticeCopy(true);
expect("显示分组文案", visible.text === "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。");
expect("显示分组无入口", visible.action === null);
expect("关闭文案不指向现有分组", !hidden.text.includes("中恢复后可继续对话"));
expect("两种提示文案不同", hidden.text !== visible.text);

console.log(`PASS ${passed}`);
"""

NOTICE_FRAGMENTS = (
    "export interface ArchivedNotice {",
    "action: string | null;",
    "export function archivedNoticeCopy(sidebarVisible: boolean): ArchivedNotice {",
    "侧栏「已归档」分组当前未显示，开启后可在其中恢复。",
    'action: "在侧栏显示已归档"',
    "action: null",
)

AREA_FRAGMENTS = (
    'import { archivedNoticeCopy } from "../data/archivedNotice";',
    "archivedSidebarVisible: boolean;",
    "onShowArchived: () => void;",
    "const archivedReveal = useRef(false);",
    "const archivedNoticeRef = useRef<HTMLDivElement>(null);",
    "archivedNoticeRef.current?.focus();",
    "const archivedCopy = archived ? archivedNoticeCopy(archivedSidebarVisible) : null;",
    'ref={archivedNoticeRef} tabIndex={-1} className="composer-notice archived-notice" role="status"',
    "{archivedCopy.text}",
    'className="archived-notice-action"',
    "onClick={() => { archivedReveal.current = true; onShowArchived(); }}",
    "{archivedCopy.action}</button>",
)

SHELL_FRAGMENTS = (
    "archivedSidebarVisible={sidebarPreferences.showArchived}",
    "const showArchivedSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showArchived: true }));",
    "if (!props.isSidebarOpen) props.onToggleSidebar();",
    "onShowArchived={showArchivedSidebar}",
)

STYLE_FRAGMENTS = (
    ".archived-notice { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 12px; }",
    ".archived-notice-action { padding: 0; border: 0; background: transparent; color: var(--text-main); font: inherit; text-decoration: underline; cursor: pointer; }",
    ".archived-notice-action:hover { color: var(--accent-cyan); }",
    ".archived-notice-action:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }",
    ".archived-notice:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }",
)

DESKTOP_GUIDE_FRAGMENTS = (
    "归档会话的输入区提示也会说明分组是否显示",
    "分组关闭时同样提供「在侧栏显示已归档」入口",
    "侧栏收起时，入口会先展开侧栏再显示归档分组",
)

USER_GUIDE_FRAGMENTS = (
    "归档会话的输入区提示也会说明分组状态",
    "并在分组关闭时提供「在侧栏显示已归档」入口",
    "侧栏收起时，入口会先展开侧栏",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(notice: str, area: str, shell: str, styles: str) -> int:
    checked = 0
    checked += _expect(NOTICE_FRAGMENTS, notice, NOTICE)
    checked += _expect(AREA_FRAGMENTS, area, AREA)
    checked += _expect(SHELL_FRAGMENTS, shell, SHELL)
    checked += _expect(STYLE_FRAGMENTS, styles, STYLES)
    checked += _expect(DESKTOP_GUIDE_FRAGMENTS, _read(DESKTOP_GUIDE), DESKTOP_GUIDE)
    checked += _expect(USER_GUIDE_FRAGMENTS, _read(USER_GUIDE), USER_GUIDE)
    # 反向断言：分组偏好必须同时接到工作区页面与会话区，且两处共用展开侧栏的回调。
    if shell.count("archivedSidebarVisible={sidebarPreferences.showArchived}") < 2:
        raise ValueError(f"{SHELL} 未把归档分组偏好同时传给工作区页面和会话区")
    if shell.count("onShowArchived={showArchivedSidebar}") < 2:
        raise ValueError(f"{SHELL} 的归档入口必须共用 showArchivedSidebar，不能只接到一处")
    if "onShowArchived={() => setSidebarPreferences" in shell:
        raise ValueError(f"{SHELL} 的归档入口不得各写内联偏好回调")
    if "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。" in area:
        raise ValueError(f"{AREA} 的固定文案必须经 archivedNoticeCopy 选择，不能绕过分组状态")
    return checked + 4


def _check_behaviors() -> int:
    source = _read(NOTICE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "archivedNotice.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("归档提示行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"归档提示行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_archived_notice.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_archived_notice.py")
    if "共 38 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_archived_notice.py 检查 38 项结构、6 项行为")
    return 2


def check_archived_notice() -> tuple[int, int]:
    notice = _read(NOTICE)
    area = _read(AREA)
    shell = _read(SHELL)
    styles = _read(STYLES)
    structure = _check_structure(notice, area, shell, styles)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_archived_notice()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"归档提示核对失败，{error}", file=sys.stderr)
        return 2
    print(f"归档提示一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
