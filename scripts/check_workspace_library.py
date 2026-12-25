#!/usr/bin/env python3
"""核对资料库文件卡片与工具来源列表组件、独立样式与纯展示边界。

资料库页的文件卡片与工具来源列表原先内联在 `WorkspacePages.tsx`，样式混在
`replica.css`。这里固定抽离后的 `WorkspaceLibrary.tsx` 只接收列表数据与打开 /
复制回调，不包含状态、副作用、筛选、空态或详情；`WorkspacePages.tsx` 继续独占
查询、筛选、空态、文件详情、`useClipboardCopy` 与复制回调。文件卡片与来源列表
的专属样式迁入 `workspace-library.css`，`replica.css` 不再保留资料库选择器。
行为侧用合成源码确认缺少 key、错误回调、回执作用域、内联标记或样式回潮都会
被检出、干净样本不误报。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceLibrary.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/workspace-library.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

COMPONENT_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'import { IconFolder, IconTerminal } from "./Icons";',
    'import { formatSourceQueriedAt, shortLibraryId, type LibraryFile, type LibrarySource } from "../data/libraryFiles";',
    'import "../styles/workspace-library.css";',
    "export interface WorkspaceLibraryFilesProps {",
    "files: LibraryFile[];",
    "onOpenFile: (path: string) => void;",
    "export function WorkspaceLibraryFiles({ files, onOpenFile }: WorkspaceLibraryFilesProps) {",
    '<div className="library-grid">',
    "{files.map(item => <button key={item.path} onClick={() => onOpenFile(item.path)}>",
    '<div className="library-file-preview"><IconFolder size={32} /><span>{item.kind}</span></div>',
    "<strong>{item.name}</strong>",
    '<small>{item.directory || "会话根目录"} · +{formatCount(item.additions)} −{formatCount(item.deletions)}{item.occurrences > 1 ? ` · ${formatCount(item.occurrences)} 次` : ""}</small>',
    "export interface WorkspaceLibrarySourcesProps {",
    "sources: LibrarySource[];",
    "copyNote?: { key: string; text: string } | null;",
    "onCopySource: (ref: string) => void;",
    "export function WorkspaceLibrarySources({ sources, copyNote = null, onCopySource }: WorkspaceLibrarySourcesProps) {",
    '<ul className="library-source-list">',
    "{sources.map(source => <li key={source.ref}>",
    "<IconTerminal size={16} />",
    '<span><code>{source.ref}</code><small>{source.tool} · {formatSourceQueriedAt(source.queriedAt)}{source.turnId ? ` · 回合 ${shortLibraryId(source.turnId)}` : ""}</small></span>',
    '<button type="button" className="subtle-button" onClick={() => onCopySource(source.ref)} aria-label={`复制来源 ${source.ref}`}>复制</button>',
    '{copyNote?.key === `source:${source.ref}` && <em className="library-copy-note" role="status">{copyNote.text}</em>}',
)
PAGES_WIRING_FRAGMENTS = (
    'import { WorkspaceLibraryFiles, WorkspaceLibrarySources } from "../components/WorkspaceLibrary";',
    'import { collectLibraryFiles, collectLibrarySources, filterLibraryFiles, filterLibrarySources, shortLibraryId } from "../data/libraryFiles";',
    'const { feedback: copyNote, copy: copyLibraryText, reset: resetCopy } = useClipboardCopy(2600);',
    "if (libraryVisit.page !== page) setLibraryVisit(syncLibraryVisit(libraryVisit, page));",
    "const visibleFiles = filterLibraryFiles(files, libraryQuery);",
    "const visibleSources = filterLibrarySources(sources, libraryQuery);",
    "文件 <span>{formatCount(visibleFiles.length)} / {formatCount(files.length)}</span>",
    "<WorkspaceLibraryFiles files={visibleFiles} onOpenFile={setFile} />",
    'data-library-empty="no-file-match"',
    "工具来源 <span>{formatCount(visibleSources.length)} / {formatCount(sources.length)}</span>",
    "<WorkspaceLibrarySources sources={visibleSources} copyNote={copyNote ? { key: copyNote.key, text: copyNoteText } : null} onCopySource={ref => { void copyLibraryText(ref, `source:${ref}`); }} />",
    'data-library-empty="no-source-match"',
    "<ModalSurface title={selected.name || selected.path} onClose={() => setFile(null)}>",
    "本会话累计新增 {formatCount(selected.additions)} 行、删除 {formatCount(selected.deletions)} 行，出现 {formatCount(selected.occurrences)} 次。",
    "void copyLibraryText(selected.path, `file:${selected.path}`);",
)
STYLE_FRAGMENTS = (
    ".library-grid {",
    "display: grid;",
    "grid-template-columns: repeat(2, minmax(0, 1fr));",
    "gap: 15px;",
    ".library-grid>button {",
    "border: 1px solid var(--border-color);",
    "border-radius: 12px;",
    "padding: 18px;",
    "cursor: pointer;",
    ".library-grid>button:hover {",
    "background: var(--btn-ghost-hover);",
    ".library-file-preview {",
    "height: 115px;",
    "background: var(--panel-bg);",
    ".library-file-preview>span {",
    "font-family: var(--font-mono);",
    ".library-grid strong {",
    ".library-grid small {",
    ".library-source-list {",
    ".library-source-list>li {",
    ".library-source-list>li>span {",
    ".library-source-list code {",
    ".library-source-list small {",
    ".library-detail-actions {",
    ".library-copy-note {",
    "@media (max-width: 699px) {\n  .library-grid {\n    grid-template-columns: 1fr;\n  }\n}",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _purity_problems(text: str) -> list[str]:
    found: list[str] = []
    if re.search(r"\buse[A-Z][A-Za-z0-9_]*\(", text):
        found.append("资料库组件不得调用 React hook")
    for token, message in (
        ("setInterval", "不得创建定时器"),
        ("setTimeout", "不得创建延时任务"),
        ("requestAnimationFrame", "不得创建动画帧任务"),
        ("fetch(", "不得发起网络请求"),
        ("localStorage", "不得读写本地存储"),
        ("sessionStorage", "不得读写会话存储"),
        ("indexedDB", "不得读写 IndexedDB"),
        ("document.", "不得直接操作 DOM"),
        ("window.", "不得直接访问 window"),
        ("Date.now", "不得自行读取当前时间"),
        ("clipboard", "不得直接操作剪贴板"),
        ("copyText", "不得直接写入剪贴板"),
        ("useClipboardCopy", "不得接入剪贴板 hook"),
        ("harnessBridge", "不得接入内核桥"),
        ("api.request", "不得发起 RPC 请求"),
        ("dangerouslySetInnerHTML", "不得注入原始 HTML"),
    ):
        if token in text:
            found.append(f"资料库组件{message}")
    return found


def _wiring_problems(pages: str, component: str) -> list[str]:
    found: list[str] = []
    for token, message in (
        ('<div className="library-grid">', "WorkspacePages 不得保留内联资料库网格"),
        ('<ul className="library-source-list">', "WorkspacePages 不得保留内联工具来源列表"),
        ('className="library-file-preview"', "WorkspacePages 不得保留内联文件卡片预览"),
        ("IconTerminal", "WorkspacePages 不得保留已迁出的来源图标"),
        ("formatSourceQueriedAt", "WorkspacePages 不得保留已迁出的来源时间格式化"),
        ("copyLibraryText(source.ref", "WorkspacePages 不得绕过组件回调直接渲染来源复制"),
    ):
        if token in pages:
            found.append(message)
    for token, message in (
        ("collectLibraryFiles(", "资料库组件不得自行汇总文件"),
        ("collectLibrarySources(", "资料库组件不得自行汇总来源"),
        ("filterLibraryFiles(", "资料库组件不得自行筛选文件"),
        ("filterLibrarySources(", "资料库组件不得自行筛选来源"),
        ("EmptyState", "资料库组件不得接管空态"),
        ("ModalSurface", "资料库组件不得接管文件详情"),
        ("copyLibraryText", "资料库组件不得直接调用剪贴板写入"),
        ("libraryVisit", "资料库组件不得接管页面访问状态"),
    ):
        if token in component:
            found.append(message)
    return found


def _style_problems(styles: str, replica: str) -> list[str]:
    found = _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    for selector in (
        ".library-grid",
        ".library-file-preview",
        ".library-source-list",
        ".library-detail-actions",
        ".library-copy-note",
    ):
        if selector in replica:
            found.append(f"replica.css 不得保留已迁出的资料库样式：{selector}")
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"资料库组件守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"资料库组件守卫变化 {label}：未检出")
    return 1


def _check_behaviors() -> int:
    component = _read(COMPONENT)
    pages = _read(PAGES)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    checked = 0
    checked += _expect_value(len(_purity_problems(component)), 0, "干净资料库组件")
    checked += _expect_detected(
        _purity_problems(component + "\nconst [value] = useState(0);"),
        "资料库组件引入状态 hook")
    checked += _expect_detected(
        _purity_problems(component + "\nsetTimeout(() => {}, 1_000);"),
        "资料库组件创建延时任务")
    checked += _expect_detected(
        _purity_problems(component + '\nfetch("/api");'),
        "资料库组件发起网络请求")
    checked += _expect_detected(
        _purity_problems(component + '\nlocalStorage.getItem("key");'),
        "资料库组件读写存储")
    checked += _expect_detected(
        _purity_problems(component + '\nnavigator.clipboard.writeText("x");'),
        "资料库组件直接操作剪贴板")
    checked += _expect_detected(
        _purity_problems(component + '\n<div dangerouslySetInnerHTML={{ __html: "x" }} />'),
        "资料库组件注入原始 HTML")
    checked += _expect_value(
        len(_fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)),
        0, "干净资料库组件片段")
    checked += _expect_detected(
        _fragment_problems(component.replace("key={item.path} ", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "文件卡片缺少 key")
    checked += _expect_detected(
        _fragment_problems(component.replace("onOpenFile(item.path)", "onOpenFile(item.name)"), COMPONENT_FRAGMENTS, COMPONENT),
        "文件卡片打开回调传错字段")
    checked += _expect_detected(
        _fragment_problems(component.replace("formatCount(item.additions)", "item.additions"), COMPONENT_FRAGMENTS, COMPONENT),
        "文件卡片绕过 formatCount")
    checked += _expect_detected(
        _fragment_problems(component.replace("key={source.ref}", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "来源行缺少 key")
    checked += _expect_detected(
        _fragment_problems(component.replace("onCopySource(source.ref)", "onCopySource(source.tool)"), COMPONENT_FRAGMENTS, COMPONENT),
        "来源复制回调传错字段")
    checked += _expect_detected(
        _fragment_problems(component.replace("copyNote?.key === `source:${source.ref}`", "copyNote"), COMPONENT_FRAGMENTS, COMPONENT),
        "复制回执绕过来源作用域")
    checked += _expect_detected(
        _fragment_problems(component.replace(' role="status"', ""), COMPONENT_FRAGMENTS, COMPONENT),
        "复制回执缺少 status 角色")
    checked += _expect_value(len(_wiring_problems(pages, component)), 0, "干净页面接线")
    checked += _expect_detected(
        _wiring_problems(pages + '\n<div className="library-grid"></div>', component),
        "页面恢复内联资料库网格")
    checked += _expect_detected(
        _wiring_problems(pages + '\n<ul className="library-source-list"></ul>', component),
        "页面恢复内联来源列表")
    checked += _expect_detected(
        _wiring_problems(pages + '\n<div className="library-file-preview"></div>', component),
        "页面恢复内联文件卡片预览")
    checked += _expect_detected(
        _wiring_problems(pages + "\nIconTerminal;", component),
        "页面保留已迁出的来源图标")
    checked += _expect_detected(
        _wiring_problems(pages + '\nformatSourceQueriedAt("x");', component),
        "页面保留已迁出的来源时间格式化")
    checked += _expect_detected(
        _wiring_problems(pages + '\ncopyLibraryText(source.ref, "x");', component),
        "页面绕过组件回调直接复制来源")
    checked += _expect_detected(
        _wiring_problems(pages, component + "\ncollectLibraryFiles([]);"),
        "组件自行汇总文件")
    checked += _expect_detected(
        _wiring_problems(pages, component + '\nfilterLibraryFiles([], "");'),
        "组件自行筛选文件")
    checked += _expect_detected(
        _wiring_problems(pages, component + "\n<EmptyState />"),
        "组件接管空态")
    checked += _expect_detected(
        _wiring_problems(pages, component + "\n<ModalSurface />"),
        "组件接管文件详情")
    checked += _expect_detected(
        _wiring_problems(pages, component + '\ncopyLibraryText("x", "y");'),
        "组件直接调用剪贴板写入")
    checked += _expect_detected(
        _wiring_problems(pages, component + "\nlibraryVisit;"),
        "组件接管页面访问状态")
    checked += _expect_value(len(_style_problems(styles, replica)), 0, "干净资料库样式")
    checked += _expect_detected(
        _style_problems(styles.replace("grid-template-columns: repeat(2, minmax(0, 1fr));", "grid-template-columns: 1fr;"), replica),
        "资料库样式缺少宽窗双列")
    checked += _expect_detected(
        _style_problems(styles.replace("@media (max-width: 699px) {\n  .library-grid {\n    grid-template-columns: 1fr;\n  }\n}", ""), replica),
        "资料库样式缺少窄窗单列")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-source-list {", ".source-list {"), replica),
        "资料库样式缺少来源列表")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-file-preview {", ".file-preview {"), replica),
        "资料库样式缺少文件卡片预览")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.library-grid { display: block; }"),
        "旧样式表残留资料库网格")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.library-source-list { display: block; }"),
        "旧样式表残留来源列表")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.library-copy-note { display: none; }"),
        "旧样式表残留复制提示")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    pages = _read(PAGES)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    problems = (
        _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
        + _fragment_problems(pages, PAGES_WIRING_FRAGMENTS, PAGES)
        + _purity_problems(component)
        + _wiring_problems(pages, component)
        + _style_problems(styles, replica)
    )
    if problems:
        raise ValueError("资料库组件或样式不一致：" + "；".join(problems))
    return len(COMPONENT_FRAGMENTS) + len(PAGES_WIRING_FRAGMENTS) + len(STYLE_FRAGMENTS) + 3


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_workspace_library.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_library.py")
    require_documented_counts(
        docs, DOCS, "check_workspace_library.py", structure, behavior
    )


def check_workspace_library() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_library()
    except (OSError, ValueError) as error:
        print(f"资料库组件守卫失败，{error}", file=sys.stderr)
        return 2
    print(f"资料库组件一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
