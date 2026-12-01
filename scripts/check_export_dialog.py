#!/usr/bin/env python3
"""核对导出弹窗的目标固定、回执失效、明文确认与默认值记忆。

导出会写出包含会话内容的文件，弹窗必须固定打开时的目标会话；切换目标要让旧回执
失效，保存期间锁定选项与关闭入口；包含工具结果明文必须二次确认，请求只能携带固定
字段。这里固定这些顺序与反向条件，避免重构把旧回执写到新目标或绕过确认。
默认值只能保存视图与格式两个枚举，任一值非法整体回退，且不得夹带会话或路径。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DIALOG = "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
DEFAULTS = "apps/desktop/src/renderer/src/data/exportDefaults.ts"
HARNESS = "apps/desktop/src/main/harness.ts"
DOCUMENT = "docs/TECHNICAL_REFERENCE.md"

DIALOG_FRAGMENTS = (
    "export interface ExportTarget { threadId: string; title: string }",
    "const targetId = target?.threadId ?? null;",
    "const previousTargetId = useRef(targetId);",
    "if (previousTargetId.current === targetId) return;",
    "previousTargetId.current = targetId;",
    "version.current += 1;",
    'const effectiveView: ExportView = branchViews ? view : "log";',
    'const saving = status.kind === "saving";',
    "const requestClose = () => { if (!saving) onClose(); };",
    "const blocked = !connected || !window.boss?.exportSession || saving || (includeToolResults && !acknowledged);",
    "const mine = ++version.current;",
    "const response: unknown = await window.boss.exportSession({ threadId, view: effectiveView, format, includeToolResults,",
    "acknowledgePlaintext: includeToolResults && acknowledged });",
    "if (version.current !== mine) return;",
    "const failure = rpcError(response);",
    "const result = savedExportResult(response);",
    "setStatus(result.saved ? { kind: \"saved\", result } : { kind: \"canceled\" });",
    'const message = error instanceof Error && error.message ? harnessErrorText(error) : "导出失败";',
    '<ModalSurface title="导出会话" onClose={requestClose} className="context-panel export-dialog" closeDisabled={saving}>',
    'aria-label="导出范围"',
    'aria-label="导出格式"',
    "Markdown（便于阅读与粘贴）",
    "HTML（自包含，可用浏览器打开与打印）",
    "JSON（结构化，便于工具处理）",
    "data-export-include",
    "setIncludeToolResults(event.target.checked); setAcknowledged(false);",
    "data-export-ack",
    "我了解风险，仍要包含明文",
    "data-export-risk",
    "当前桌面外壳不支持会话导出，请更新桌面端后重试。",
    "本地内核未连接，暂不能导出。",
    'data-export-status="saved"',
    "status.result.truncated",
    'status.result.toolResults === "included"',
    "status.result.permissionsUnchanged",
    'data-export-status="permissions"',
    'data-export-status="canceled"',
    'data-export-status="error"',
    "已取消保存，未写入文件。",
    "number(status.result.exportedTurnCount)",
    "data-export-owner={threadId}",
    "data-export-reveal",
    'const [revealStatus, setRevealStatus] = useState<"idle" | "shown" | "missing">("idle");',
    '}, [status, targetId, clipboard.reset]);',
    "const reveal = async () => {",
    "const shown = await window.boss?.revealExported?.();",
    'setRevealStatus(shown ? "shown" : "missing");',
    "onClick={() => { void reveal(); }}",
    'data-export-reveal-status="shown"',
    'data-export-reveal-status="missing"',
    "已在文件管理器中显示。",
    "未能定位文件，请按保存的文件名手动打开。",
    'import { useClipboardCopy } from "../data/clipboardCopy";',
    "const clipboard = useClipboardCopy();",
    "data-export-copy-name",
    'void clipboard.copy(status.result.fileName, "export-file")',
    'data-export-copy-feedback="ok"',
    'data-export-copy-feedback="error"',
    "已复制文件名。",
    "复制失败：{clipboard.feedback.reason}",
    "const [initialDefaults] = useState(readExportDefaults);",
    "const [view, setView] = useState<ExportView>(initialDefaults.view);",
    "const [format, setFormat] = useState<ExportFormat>(initialDefaults.format);",
    "if (result.saved) rememberExportDefaults(view, format);",
)

DEFAULTS_FRAGMENTS = (
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    "export interface ExportDefaults {",
    'view: "branch" | "log";',
    'format: "markdown" | "json" | "html";',
    "export const EXPORT_DEFAULTS_KEY = `${UI_STORAGE_PREFIX}exportDefaults`;",
    'export const DEFAULT_EXPORT_DEFAULTS: ExportDefaults = { view: "branch", format: "markdown" };',
    "export function parseExportDefaults(raw: string | null | undefined): ExportDefaults {",
    'if (typeof raw !== "string") return DEFAULT_EXPORT_DEFAULTS;',
    "value = JSON.parse(raw);",
    "if (!valid || !formatValid) return DEFAULT_EXPORT_DEFAULTS;",
    "export function serializeExportDefaults(view: ExportDefaults[\"view\"], format: ExportDefaults[\"format\"]): string {",
    "return JSON.stringify({ view, format });",
    "export function readExportDefaults(): ExportDefaults {",
    "return parseExportDefaults(localStorage.getItem(EXPORT_DEFAULTS_KEY));",
    "export function rememberExportDefaults(view: ExportDefaults[\"view\"], format: ExportDefaults[\"format\"]): void {",
    "localStorage.setItem(EXPORT_DEFAULTS_KEY, serializeExportDefaults(view, format));",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def check_export_dialog() -> int:
    dialog = _read(DIALOG)
    defaults = _read(DEFAULTS)
    harness = _read(HARNESS)
    checked = 0
    checked += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    checked += _expect(DEFAULTS_FRAGMENTS, defaults, DEFAULTS)
    # 目标切换：先记录目标，再递增版本使旧回执失效。
    checked += _ordered(
        (
            "const targetId = target?.threadId ?? null;",
            "const previousTargetId = useRef(targetId);",
            "if (previousTargetId.current === targetId) return;",
            "previousTargetId.current = targetId;",
            "version.current += 1;",
        ),
        dialog,
        DIALOG,
    )
    # 保存前先占版本，回执必须核对版本，失败与成功都按固定状态落库。
    checked += _ordered(
        (
            "const mine = ++version.current;",
            "const response: unknown = await window.boss.exportSession({",
            "if (version.current !== mine) return;",
            "const failure = rpcError(response);",
            "const result = savedExportResult(response);",
            'setStatus(result.saved ? { kind: "saved", result } : { kind: "canceled" });',
        ),
        dialog,
        DIALOG,
    )
    # 模板：关闭入口经 requestClose，保存期间关闭按钮禁用。
    checked += _ordered(
        (
            "const requestClose = () => { if (!saving) onClose(); };",
            '<ModalSurface title="导出会话" onClose={requestClose}',
            "closeDisabled={saving}>",
        ),
        dialog,
        DIALOG,
    )
    # 明文：勾选后先清空确认，确认框只在勾选后出现。
    checked += _ordered(
        (
            "data-export-include",
            "setIncludeToolResults(event.target.checked); setAcknowledged(false);",
            "data-export-ack",
            "我了解风险，仍要包含明文",
        ),
        dialog,
        DIALOG,
    )
    # 默认值：先读取初始视图与格式，保存成功后才记住本次实际选择，不得提前写回。
    checked += _ordered(
        (
            "const [initialDefaults] = useState(readExportDefaults);",
            "const [view, setView] = useState<ExportView>(initialDefaults.view);",
            "const [format, setFormat] = useState<ExportFormat>(initialDefaults.format);",
            "if (result.saved) rememberExportDefaults(view, format);",
            'setStatus(result.saved ? { kind: "saved", result } : { kind: "canceled" });',
        ),
        dialog,
        DIALOG,
    )
    # 揭示：先按主进程布尔结果落状态，按钮经 reveal 调用，不直接丢弃结果。
    checked += _ordered(
        (
            "const reveal = async () => {",
            "const shown = await window.boss?.revealExported?.();",
            'setRevealStatus(shown ? "shown" : "missing");',
        ),
        dialog,
        DIALOG,
    )
    # 主进程揭示：只操作自己记录的保存路径；文件已不在时返回 false，让渲染层给出「未能定位」。
    # 先截出处理器区块：trustedSender 等片段在其它 handler 中也会出现，全文顺序检查会误判。
    reveal_start = harness.find('ipcMain.handle("session-export:reveal"')
    reveal_end = harness.find("\n  });", reveal_start)
    if reveal_start < 0 or reveal_end < 0:
        raise ValueError(f"{HARNESS} 缺少 session-export:reveal 处理器")
    reveal = harness[reveal_start:reveal_end]
    checked += _ordered(
        (
            'ipcMain.handle("session-export:reveal", (event): boolean => {',
            "trustedSender(event);",
            "if (!lastExportPath) return false;",
            "if (!existsSync(lastExportPath)) return false;",
            "shell.showItemInFolder(lastExportPath);",
            "return true;",
        ),
        reveal,
        HARNESS,
    )
    # 反向断言：整份主进程只有一处显示调用，且参数只能是主进程记录的保存路径。
    if harness.count("shell.showItemInFolder(") != 1:
        raise ValueError(f"{HARNESS} 只允许一处 shell.showItemInFolder 调用")
    for argument in re.findall(r"shell\.showItemInFolder\(([^)]*)\)", reveal):
        if argument.strip() != "lastExportPath":
            raise ValueError(f"{HARNESS} 的显示调用只能使用 lastExportPath，不得传入渲染层提供的路径")
    # 反向断言：确认不能被短路，关闭不能绕过保存锁定，弹窗必须使用 requestClose。
    for forbidden in ("acknowledgePlaintext: true", "closeDisabled={false}", "onClose={onClose}",
                      "const requestClose = () => { onClose(); };"):
        if forbidden in dialog:
            raise ValueError(f"{DIALOG} 的导出弹窗不得包含 {forbidden}")
    if re.search(r"acknowledgePlaintext:\s*includeToolResults\s*[,}]", dialog):
        raise ValueError(f"{DIALOG} 的 acknowledgePlaintext 必须同时要求 includeToolResults 与 acknowledged")
    # 反向断言：揭示调用不得携带路径参数，结果不得再被 void 丢弃。
    for call in re.finditer(r"revealExported\?\.\(([^)]*)\)", dialog):
        if call.group(1).strip():
            raise ValueError(f"{DIALOG} 的 revealExported() 不得携带参数，路径只留在主进程")
    if re.search(r"void\s+window\.boss\?\.revealExported", dialog):
        raise ValueError(f"{DIALOG} 必须按 revealExported() 的布尔结果给出回执，不能直接丢弃")
    # 反向断言：剪贴板只复制回执中的文件名，不得复制路径或正文。
    for argument in re.findall(r"clipboard\.copy\(([^,]+),", dialog):
        if argument.strip() != "status.result.fileName":
            raise ValueError(f"{DIALOG} 的复制内容必须只是 status.result.fileName，不得包含路径或正文")
    # 反向断言：偏好只记录用户选择，不得记录界面强制的 effectiveView。
    if "rememberExportDefaults(effectiveView" in dialog:
        raise ValueError(f"{DIALOG} 的偏好必须记录 view，不得用 effectiveView 覆盖无分支会话的默认值")
    # 反向断言：偏好只存两个枚举；不得记录会话、标题、路径或正文，初始选择也不得写死。
    for forbidden in ("threadId", "title", "filePath", "suggestedFileName", "content"):
        if forbidden in defaults:
            raise ValueError(f"{DEFAULTS} 不得保存 {forbidden}，只允许视图与格式两个枚举")
    if 'useState<ExportView>("branch")' in dialog or 'useState<ExportFormat>("markdown")' in dialog:
        raise ValueError(f"{DIALOG} 的初始视图与格式必须来自 readExportDefaults()")
    if defaults.count("localStorage.setItem(") != 1:
        raise ValueError(f"{DEFAULTS} 只允许一处写入，且必须写入规范序列化结果")
    return checked + 3


def _check_documentation() -> None:
    """技术参考的导出弹窗小节必须写明揭示前的存在性核对与对应反向断言。"""
    document = _read(DOCUMENT)
    heading = "### `check_export_dialog.py`"
    start = document.find(heading)
    if start < 0:
        raise ValueError(f"{DOCUMENT} 缺少 {heading} 小节")
    end = document.find("\n### ", start + len(heading))
    section = document[start:end if end >= 0 else len(document)]
    for fragment in ("主进程在显示前先核对最近一次导出的文件仍然存在", "不得在核对文件存在前调用显示"):
        if fragment not in section:
            raise ValueError(f"{DOCUMENT} 的导出弹窗小节缺少：{fragment}")


def main() -> int:
    try:
        checked = check_export_dialog()
        _check_documentation()
    except ValueError as error:
        print(f"导出弹窗核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出弹窗一致：{checked} 项目标固定、明文确认、锁定与回执防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
