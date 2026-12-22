#!/usr/bin/env python3
"""核对归档会话输入区的恢复提示与就地恢复入口。

侧栏「已归档」分组由本地显示偏好控制且默认关闭，组内条目还可能被单独隐藏。
归档会话的输入区若固定提示「在侧栏『已归档』中恢复」，默认配置下用户找不到
该分组；分组已显示但会话被隐藏时同样找不到条目。能就地恢复时直接提供
「恢复聊天」，否则按分组与隐藏状态给出开启入口。这里固定 `archivedNoticeCopy`
的五条分支、会话区接线、恢复按钮与焦点交回、提示样式与侧栏展开，并要求
桌面 / 用户指南说明就地恢复与分组关闭 / 条目隐藏时的入口。行为侧把真实
`archivedNotice.ts` 复制到临时目录，由 Node 直接加载核对文案与入口互斥。
恢复成功的读屏播报同样来自该模块，未恢复时为空串，再次恢复前先清空以便重复播报；
提示文字使用独立的 live region，操作按钮不再进入播报范围。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
USER_GUIDE = "docs/USER_GUIDE.md"
NOTICE = "apps/desktop/src/renderer/src/data/archivedNotice.ts"
AREA = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"

EXPECTED = 19

NODE_SCRIPT = """\
import { archivedNoticeCopy, archivedRestoreAnnouncement } from "./archivedNotice.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const groupsHidden = archivedNoticeCopy(false);
expect("关闭分组说明", groupsHidden.text.includes("侧栏「已归档」分组当前未显示") && groupsHidden.text.includes("开启后可在其中恢复"));
expect("关闭分组入口", groupsHidden.action?.reveal === "archived" && groupsHidden.action?.label === "在侧栏显示已归档");
const visible = archivedNoticeCopy(true);
expect("显示分组文案", visible.text === "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。");
expect("显示分组无入口", visible.action === null);
const hiddenInVisible = archivedNoticeCopy(true, true);
expect("隐藏条目说明", hiddenInVisible.text.includes("已在侧栏中被隐藏") && hiddenInVisible.text.includes("显示已隐藏的聊天"));
expect("隐藏条目入口", hiddenInVisible.action?.reveal === "hidden" && hiddenInVisible.action?.label === "显示已隐藏的聊天");
expect("隐藏条目不承诺直接恢复", !hiddenInVisible.text.includes("恢复后可继续对话"));
const bothHidden = archivedNoticeCopy(false, true);
expect("分组关闭且条目隐藏", bothHidden.text.includes("分组当前未显示") && bothHidden.text.includes("在其中被隐藏"));
expect("先开启分组", bothHidden.action?.reveal === "archived");
expect("四种提示文案不同", new Set([groupsHidden.text, visible.text, hiddenInVisible.text, bothHidden.text]).size === 4);
expect("隐藏开关默认关闭", visible.text === archivedNoticeCopy(true, false).text);
expect("关闭文案不指向现有分组", !groupsHidden.text.includes("中恢复后可继续对话"));
const restorable = archivedNoticeCopy(true, false, true);
expect("就地恢复文案", restorable.text === "此聊天已归档，可查看历史；恢复后可继续对话。");
expect("就地恢复无侧栏入口", restorable.action === null);
expect("就地恢复不依赖分组与隐藏", restorable.text === archivedNoticeCopy(false, true, true).text);
expect("就地恢复文案独立", restorable.text !== visible.text);
expect("未恢复不播报", archivedRestoreAnnouncement(false) === "");
expect("恢复成功播报", archivedRestoreAnnouncement(true) === "聊天已恢复，可以继续对话。");
expect("播报不与提示文案重复", ![groupsHidden.text, visible.text, hiddenInVisible.text, bothHidden.text, restorable.text].includes(archivedRestoreAnnouncement(true)));

console.log(`PASS ${passed}`);
"""

NOTICE_FRAGMENTS = (
    "export interface ArchivedNoticeAction {",
    'reveal: "archived" | "hidden";',
    "export interface ArchivedNotice {",
    "action: ArchivedNoticeAction | null;",
    "export function archivedNoticeCopy(sidebarVisible: boolean, sessionHidden = false, canRestore = false): ArchivedNotice {",
    "if (canRestore) {",
    'return { text: "此聊天已归档，可查看历史；恢复后可继续对话。", action: null };',
    "侧栏「已归档」分组当前未显示，开启后可在其中恢复。",
    "侧栏「已归档」分组当前未显示，且此聊天在其中被隐藏，开启分组和「显示已隐藏的聊天」后才能恢复。",
    'action: { label: "显示已隐藏的聊天", reveal: "hidden" }',
    'action: { label: "在侧栏显示已归档", reveal: "archived" }',
    "action: null",
    "export function archivedRestoreAnnouncement(restored: boolean): string {",
    'return restored ? "聊天已恢复，可以继续对话。" : "";',
)

AREA_FRAGMENTS = (
    'import { archivedNoticeCopy, archivedRestoreAnnouncement } from "../data/archivedNotice";',
    "archivedSidebarVisible: boolean;",
    "archivedSessionHidden: boolean;",
    "onShowArchived: () => void;",
    "onShowHidden: () => void;",
    "onRestoreArchived?: () => Promise<boolean>;",
    "const [restoreBusy, setRestoreBusy] = useState(false);",
    'const [restoreAnnouncement, setRestoreAnnouncement] = useState("");',
    "setRestoreAnnouncement(archivedRestoreAnnouncement(false));\n    // 清掉上一次成功遗留的兜底计时，避免它在新的提交中途解除忙碌。\n    window.clearTimeout(restoreSettleTimer.current);\n    setRestoreBusy(true);",
    "setRestoreAnnouncement(archivedRestoreAnnouncement(true));",
    "const archivedReveal = useRef(false);",
    "const archivedHiddenReveal = useRef(false);",
    "if (!archivedHiddenReveal.current || archivedSessionHidden) return;",
    "const restoreReveal = useRef(false);",
    "const restoreReturnFocus = useRef(false);",
    "const restoreSettleTimer = useRef<number | undefined>(undefined);",
    "const restoreButton = useRef<HTMLButtonElement>(null);",
    "if (!restoreReveal.current || archived) return;",
    "if (!restoreReveal.current || archived) return;\n    restoreReveal.current = false;\n    window.clearTimeout(restoreSettleTimer.current);\n    // 兜底计时已被清除，忙碌态必须在这里解除；否则同会话再次归档时按钮永久停在「正在恢复…」。\n    setRestoreBusy(false);",
    "// 只接回失去落点的焦点：恢复按钮随会话退出归档消失，用户已移到别处时不抢占。\n    if (active !== null && active !== document.body && active.isConnected) return;\n    textareaRef.current?.focus();",
    "if (restoreBusy || !restoreReturnFocus.current) return;",
    "restoreReturnFocus.current = true;",
    "restoreButton.current?.focus();",
    "useEffect(() => () => window.clearTimeout(restoreSettleTimer.current), []);",
    "const archivedNoticeRef = useRef<HTMLDivElement>(null);",
    "archivedNoticeRef.current?.focus();",
    "const archivedCopy = archived ? archivedNoticeCopy(archivedSidebarVisible, archivedSessionHidden, onRestoreArchived !== undefined) : null;",
    'ref={archivedNoticeRef} tabIndex={-1} className="composer-notice archived-notice"',
    '<span role="status">{archivedCopy.text}</span>',
    '<span className="visually-hidden" role="status">{restoreAnnouncement}</span>',
    "{archivedCopy.text}",
    'onRestoreArchived !== undefined && <button ref={restoreButton} type="button" className="archived-notice-action" disabled={restoreBusy}',
    'restoreBusy ? "正在恢复…" : "恢复聊天"',
    "void restoreArchived();",
    "setRestoreBusy(true);",
    "restoreReveal.current = true;",
    "await onRestoreArchived();",
    "if (restored) {",
    "restoreSettleTimer.current = window.setTimeout(() => setRestoreBusy(false), 5000);",
    'className="archived-notice-action"',
    'if (archivedCopy.action?.reveal === "hidden") { archivedHiddenReveal.current = true; onShowHidden(); }',
    "else { archivedReveal.current = true; onShowArchived(); }",
    "{archivedCopy.action.label}</button>",
)

SHELL_FRAGMENTS = (
    "archivedSidebarVisible={sidebarPreferences.showArchived}",
    'archivedSessionHidden={hidden.includes(props.activeSession?.id ?? "")}',
    "const showArchivedSidebar = () => {",
    "const showHiddenSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showArchived: true }));",
    "setSidebarPreferences(previous => ({ ...previous, showHidden: true }));",
    "if (!props.isSidebarOpen) props.onToggleSidebar();",
    "const restoreArchivedSession = (() => {",
    "return session != null && archive !== undefined ? () => archive(session, false) : undefined;",
    "onRestoreArchived={restoreArchivedSession}",
    "onShowArchived={showArchivedSidebar}",
    "onShowHidden={showHiddenSidebar}",
)

STYLE_FRAGMENTS = (
    ".archived-notice { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 12px; }",
    ".archived-notice-action { padding: 0; border: 0; background: transparent; color: var(--text-main); font: inherit; text-decoration: underline; cursor: pointer; }",
    ".archived-notice-action:hover { color: var(--accent-cyan); }",
    ".archived-notice-action:disabled { color: var(--text-muted); cursor: default; text-decoration: none; }",
    ".archived-notice-action:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }",
    ".archived-notice:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }",
)

DESKTOP_GUIDE_FRAGMENTS = (
    "归档会话的输入区提示也会说明分组是否显示",
    "分组关闭时同样提供「在侧栏显示已归档」入口",
    "归档聊天在侧栏被隐藏时，输入区提示也会说明隐藏状态",
    "并提供「显示已隐藏的聊天」入口；分组与隐藏都未显示时先提供开启分组入口",
    "输入区在恢复回调可用时提供「恢复聊天」按钮，恢复成功后焦点回到输入框",
    "恢复失败后焦点回到「恢复聊天」按钮",
    "恢复成功后经读屏播报「聊天已恢复，可以继续对话」",
    "侧栏收起时，入口会先展开侧栏再显示归档分组",
)

USER_GUIDE_FRAGMENTS = (
    "归档会话的输入区提示也会说明分组状态",
    "并在分组关闭时提供「在侧栏显示已归档」入口",
    "若该归档聊天在侧栏被隐藏，输入区提示会说明隐藏状态",
    "并提供「显示已隐藏的聊天」入口；分组与隐藏都未显示时先开启分组",
    "输入区在恢复回调可用时提供「恢复聊天」按钮，恢复成功后焦点回到输入框",
    "恢复失败后焦点回到「恢复聊天」按钮",
    "恢复成功后经读屏播报「聊天已恢复，可以继续对话」",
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
    # 反向断言：分组偏好必须同时接到工作区页面与会话区，隐藏状态也要接到会话区。
    if shell.count("archivedSidebarVisible={sidebarPreferences.showArchived}") < 2:
        raise ValueError(f"{SHELL} 未把归档分组偏好同时传给工作区页面和会话区")
    if shell.count('archivedSessionHidden={hidden.includes(props.activeSession?.id ?? "")}') < 1:
        raise ValueError(f"{SHELL} 未把当前会话的隐藏状态传给会话区")
    if shell.count("onShowArchived={showArchivedSidebar}") < 2:
        raise ValueError(f"{SHELL} 的归档入口必须共用 showArchivedSidebar，不能只接到一处")
    if shell.count("onShowHidden={showHiddenSidebar}") < 2:
        raise ValueError(f"{SHELL} 的隐藏入口必须共用 showHiddenSidebar，不能只接到一处")
    if shell.count("onRestoreArchived={restoreArchivedSession}") < 1:
        raise ValueError(f"{SHELL} 未把就地恢复回调传给会话区")
    if "onShowArchived={() => setSidebarPreferences" in shell:
        raise ValueError(f"{SHELL} 的归档入口不得各写内联偏好回调")
    if "onShowHidden={() => setSidebarPreferences" in shell:
        raise ValueError(f"{SHELL} 的隐藏入口不得各写内联偏好回调")
    if "此聊天已归档，可查看历史；在侧栏「已归档」中恢复后可继续对话。" in area:
        raise ValueError(f"{AREA} 的固定文案必须经 archivedNoticeCopy 选择，不能绕过分组状态")
    if 'className="composer-notice archived-notice" role="status"' in area:
        raise ValueError(f"{AREA} 的归档提示容器不得整体带 live region，否则操作按钮也会进入播报范围")
    # 反向断言：成功分支不得立即解除忙碌，否则刷新窗口内可重复提交 unarchive。
    handler = area.find("const restored = await onRestoreArchived();")
    success = area.find("if (restored) {", handler) if handler >= 0 else -1
    settled = area.find("return;", success) if success >= 0 else -1
    if handler < 0 or success < 0 or settled < 0:
        raise ValueError(f"{AREA} 找不到恢复成功的忙碌保持分支")
    if "setRestoreBusy(false);" in area[success:settled]:
        raise ValueError(f"{AREA} 的恢复成功分支必须保持忙碌直到归档状态回落")
    if "finally { setRestoreBusy(false); }" in area:
        raise ValueError(f"{AREA} 不得用 finally 在成功时立即解除恢复忙碌")
    return checked + 10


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


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_archived_notice.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_archived_notice.py")
    require_documented_counts(docs, DOCS, "check_archived_notice.py", structure, behavior)


def check_archived_notice() -> tuple[int, int]:
    notice = _read(NOTICE)
    area = _read(AREA)
    shell = _read(SHELL)
    styles = _read(STYLES)
    structure = _check_structure(notice, area, shell, styles)
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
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
