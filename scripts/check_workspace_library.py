#!/usr/bin/env python3
"""核对资料库文件卡片与工具来源列表组件、独立样式与纯展示边界。

资料库页的文件卡片与工具来源列表由 `WorkspaceLibrary.tsx` 承接，样式由
`workspace-library.css` 承载；`WorkspacePages.tsx` 继续独占查询、筛选、空态、
文件详情、`useClipboardCopy` 与复制回调。组件不得包含状态、副作用、筛选、
空态或详情；文件卡片保留路径 key、路径目录、类型、增删行数、出现次数与
打开回调，来源列表保留引用 key、引用、工具、查询时间、回合短 id、复制回调
与回执状态。行为侧用合成源码确认缺少 key、错误回调、回执作用域、空态/筛选
焦点回退、内联标记或旧样式回潮都会被检出、干净样本不误报。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceLibrary.tsx"
FILE_ROW = "apps/desktop/src/renderer/src/components/LibraryFileRow.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/workspace-library.css"
PAGE_STYLES = "apps/desktop/src/renderer/src/styles/workspace-pages.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
OLD_STYLES = "apps/desktop/src/renderer/src/styles/library-grid.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

COMPONENT_FRAGMENTS = (
    'import { IconTerminal } from "./Icons";',
    'import { LibraryFileRow } from "./LibraryFileRow";',
    'import { formatSourceQueriedAt, shortLibraryId, type LibraryFile, type LibrarySource } from "../data/libraryFiles";',
    'import "../styles/workspace-library.css";',
    "export interface WorkspaceLibraryFilesProps {",
    "files: LibraryFile[];",
    "onOpenFile: (path: string) => void;",
    "export function WorkspaceLibraryFiles({ files, onOpenFile }: WorkspaceLibraryFilesProps) {",
    '<div className="library-grid library-grid-surface">',
    "{files.map(item => <LibraryFileRow key={item.path} file={item} onOpenFile={onOpenFile} />)}",
    "export interface WorkspaceLibrarySourcesProps {",
    "sources: LibrarySource[];",
    "copyNote: { key: string; text: string } | null;",
    "onCopySource: (ref: string) => void;",
    "export function WorkspaceLibrarySources({ sources, copyNote, onCopySource }: WorkspaceLibrarySourcesProps) {",
    '<ul className="library-source-list library-grid-surface">',
    "{sources.map(source => <li key={source.ref}>",
    "<IconTerminal size={16} />",
    '<span><code>{source.ref}</code><small>{source.tool} · {formatSourceQueriedAt(source.queriedAt)}{source.turnId ? ` · 回合 ${shortLibraryId(source.turnId)}` : ""}</small></span>',
    '<button type="button" className="subtle-button" onClick={() => onCopySource(source.ref)} aria-label={`复制来源 ${source.ref}`}>复制</button>',
    '{copyNote?.key === `source:${source.ref}` && <em className="library-copy-note" role="status">{copyNote.text}</em>}',
)
FILE_ROW_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'import { IconFolder } from "./Icons";',
    'import type { LibraryFile } from "../data/libraryFiles";',
    "export interface LibraryFileRowProps {",
    "file: LibraryFile;",
    "onOpenFile: (path: string) => void;",
    "export function LibraryFileRow({ file, onOpenFile }: LibraryFileRowProps) {",
    '<button type="button" onClick={() => onOpenFile(file.path)}>',
    '<div className="library-file-preview"><IconFolder size={32} /><span>{file.kind}</span></div>',
    "<strong>{file.name}</strong>",
    '<small>{file.directory || "会话根目录"} · +{formatCount(file.additions)} −{formatCount(file.deletions)}{file.occurrences > 1 ? ` · ${formatCount(file.occurrences)} 次` : ""}</small>',
)
PAGES_WIRING_FRAGMENTS = (
    'import { WorkspaceLibraryFiles, WorkspaceLibrarySources } from "../components/WorkspaceLibrary";',
    'import { collectLibraryFiles, collectLibrarySources, filterLibraryFiles, filterLibrarySources, shortLibraryId } from "../data/libraryFiles";',
    'const { feedback: copyNote, copy: copyLibraryText, reset: resetCopy } = useClipboardCopy(2600);',
    'const [libraryQuery, setLibraryQuery] = useState("");',
    "const librarySearch = useRef<HTMLInputElement>(null);",
    "const clearLibraryFilter = () => { setLibraryQuery(\"\"); librarySearch.current?.focus(); };",
    "if (libraryVisit.page !== page) setLibraryVisit(syncLibraryVisit(libraryVisit, page));",
    "const visibleFiles = filterLibraryFiles(files, libraryQuery);",
    "const visibleSources = filterLibrarySources(sources, libraryQuery);",
    "文件 <span>{formatCount(visibleFiles.length)} / {formatCount(files.length)}</span>",
    "<WorkspaceLibraryFiles files={visibleFiles} onOpenFile={setFile} />",
    'data-library-empty="no-file-match"',
    "工具来源 <span>{formatCount(visibleSources.length)} / {formatCount(sources.length)}</span>",
    "<WorkspaceLibrarySources sources={visibleSources} copyNote={copyNote ? { key: copyNote.key, text: copyNoteText } : null} onCopySource={ref => { void copyLibraryText(ref, `source:${ref}`); }} />",
    'data-library-empty="no-source-match"',
    'aria-label="筛选资料" placeholder="筛选文件或来源…"',
    '<button type="button" className="search-clear" data-library-search-clear aria-label="清除资料筛选" onClick={clearLibraryFilter}>',
    '<ModalSurface title={selected.name || selected.path} onClose={() => setFile(null)} className="file-detail-surface">',
    "本会话累计新增 {formatCount(selected.additions)} 行、删除 {formatCount(selected.deletions)} 行，出现 {formatCount(selected.occurrences)} 次。",
    "void copyLibraryText(selected.path, `file:${selected.path}`);",
)
STYLE_FRAGMENTS = (
    ".library-grid-surface.library-grid > button {",
    "border: 1px solid var(--cpui-border);",
    "border-radius: var(--radius-xl);",
    "background: var(--cpui-surface);",
    "transition: border-color var(--cpui-motion-fast), background-color var(--cpui-motion-fast), transform var(--cpui-motion-fast);",
    ".library-grid-surface.library-grid {",
    "display: grid;",
    "grid-template-columns: repeat(2, minmax(0, 1fr));",
    "gap: var(--cpui-space-3);",
    "text-align: left;",
    "cursor: pointer;",
    ".library-grid-surface.library-grid > button:hover {",
    "border-color: var(--cpui-ring);",
    "transform: translateY(-1px);",
    ".library-grid-surface.library-grid > button:focus-visible,",
    ".library-grid-surface.library-source-list > li:focus-within {",
    "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
    "outline-offset: var(--cpui-focus-ring-offset);",
    ".library-grid-surface.library-grid > button .library-file-preview {",
    "height: 115px;",
    ".library-grid-surface.library-grid > button .library-file-preview > span {",
    ".library-grid-surface.library-grid > button strong {",
    ".library-grid-surface.library-grid > button small,",
    ".library-grid-surface.library-source-list > li small {",
    ".library-grid-surface.library-grid > button small {",
    ".library-grid-surface.library-source-list {",
    ".library-grid-surface.library-source-list > li {",
    ".library-grid-surface.library-source-list > li > span {",
    ".library-grid-surface.library-source-list > li code {",
    ".library-grid-surface.library-source-list > li .library-copy-note {",
    "@media (max-width: 699px) {",
    "@media (prefers-reduced-motion: reduce) {",
    "transition-duration: 0.01ms;",
)
OLD_STYLE_SELECTORS = (
    ".library-grid",
    ".library-file-preview",
    ".library-source-list",
    ".library-detail-actions",
    ".library-copy-note",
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
        ("window.boss", "不得接入桌面桥"),
        ("dangerouslySetInnerHTML", "不得注入原始 HTML"),
    ):
        if token in text:
            found.append(f"资料库组件{message}")
    return found


def _wiring_problems(pages: str, component: str) -> list[str]:
    found: list[str] = []
    for token, message in (
        ('className="library-grid', "WorkspacePages 不得保留内联资料库网格"),
        ('className="library-source-list', "WorkspacePages 不得保留内联工具来源列表"),
        ('className="library-file-preview', "WorkspacePages 不得保留内联文件卡片预览"),
        ("IconTerminal", "WorkspacePages 不得保留已迁出的来源图标"),
        ("formatSourceQueriedAt", "WorkspacePages 不得保留已迁出的来源时间格式化"),
        ("copyLibraryText(source.ref", "WorkspacePages 不得绕过组件回调直接渲染来源复制"),
    ):
        if token in pages:
            found.append(message)
    for token, expected, message in (
        ('data-library-empty="no-match"', 1, "资料库总空态标记必须唯一"),
        ('data-library-empty="no-file-match"', 1, "资料库文件空态标记必须唯一"),
        ('data-library-empty="no-source-match"', 1, "资料库来源空态标记必须唯一"),
        ("data-library-search-clear", 1, "资料库筛选清除入口必须唯一"),
        ("onClick={clearLibraryFilter}", 4, "资料库清空筛选入口数量变化"),
        ("librarySearch.current?.focus()", 1, "资料库清空筛选后必须交还搜索框焦点"),
    ):
        actual = pages.count(token)
        if actual != expected:
            found.append(f"{message}：期望 {expected}，实际 {actual}")
    for token, message in (
        ("collectLibraryFiles(", "资料库组件不得自行汇总文件"),
        ("collectLibrarySources(", "资料库组件不得自行汇总来源"),
        ("filterLibraryFiles(", "资料库组件不得自行筛选文件"),
        ("filterLibrarySources(", "资料库组件不得自行筛选来源"),
        ("EmptyState", "资料库组件不得接管空态"),
        ("ModalSurface", "资料库组件不得接管文件详情"),
        ("copyLibraryText", "资料库组件不得直接调用剪贴板写入"),
        ("libraryVisit", "资料库组件不得接管页面访问状态"),
        ("data-library-empty", "资料库组件不得接管空态标记"),
        ("data-library-search-clear", "资料库组件不得接管筛选清除"),
        ("setLibraryQuery", "资料库组件不得接管查询状态"),
    ):
        if token in component:
            found.append(message)
    return found


def _style_problems(styles: str, page_styles: str, replica: str, old_exists: bool) -> list[str]:
    found = _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    if old_exists:
        found.append(f"{OLD_STYLES} 仍存在，应已删除")
    if re.search(r"var\(--cpui-muted\)", styles):
        found.append(f"{STYLES} 新文本不得回退到兼容令牌 --cpui-muted")
    for token, message in (
        ("--border-color", "旧边框令牌"),
        ("--panel-bg", "旧面板令牌"),
        ("--btn-ghost-hover", "旧按钮悬浮令牌"),
        ("!important", "!important"),
        ("url(", "外部资源"),
        ("transition: none", "零时长动效"),
        ("0s", "零秒动效"),
        ("0ms", "零毫秒动效"),
    ):
        if token in styles:
            found.append(f"{STYLES} 不得包含{message}：{token}")
    if re.search(r"#[0-9a-fA-F]{3,8}\b", styles) or re.search(r"\b(?:rgba?|hsla?)\(", styles):
        found.append(f"{STYLES} 不得包含硬编码颜色")
    for line in styles.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("@media"):
            continue
        selector = stripped.split("{", 1)[0].strip() if "{" in stripped else (stripped if stripped.endswith(",") else "")
        if selector and not selector.startswith(".library-grid-surface"):
            found.append(f"{STYLES} 选择器越界：{selector}")
    for label, text in ((PAGE_STYLES, page_styles), (REPLICA, replica)):
        for selector in OLD_STYLE_SELECTORS:
            if selector in text:
                found.append(f"{label} 不得保留已迁出的资料库样式：{selector}")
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
    file_row = _read(FILE_ROW)
    pages = _read(PAGES)
    styles = _read(STYLES)
    page_styles = _read(PAGE_STYLES)
    replica = _read(REPLICA)
    old_exists = (ROOT / OLD_STYLES).exists()
    checked = 0

    checked += _expect_value(len(_purity_problems(component)), 0, "干净资料库组件")
    checked += _expect_detected(
        _purity_problems(component + "\nconst [value] = useState(0);"),
        "资料库组件引入状态 hook")
    checked += _expect_detected(
        _purity_problems(component + "\nuseEffect(() => {}, []);"),
        "资料库组件引入副作用 hook")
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
        _purity_problems(component + "\nwindow.boss.request();"),
        "资料库组件接入桌面桥或 RPC")
    checked += _expect_detected(
        _purity_problems(component + '\n<div dangerouslySetInnerHTML={{ __html: "x" }} />'),
        "资料库组件注入原始 HTML")

    checked += _expect_value(len(_fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)), 0, "干净资料库组件片段")
    checked += _expect_detected(
        _fragment_problems(component.replace("key={item.path} ", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "文件卡片缺少 key")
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
    checked += _expect_detected(
        _fragment_problems(component.replace("shortLibraryId(source.turnId)", "source.turnId"), COMPONENT_FRAGMENTS, COMPONENT),
        "来源行缺少回合短 id")
    checked += _expect_detected(
        _fragment_problems(component.replace("formatSourceQueriedAt(source.queriedAt)", "source.queriedAt"), COMPONENT_FRAGMENTS, COMPONENT),
        "来源行缺少查询时间格式化")
    checked += _expect_detected(
        _fragment_problems(component.replace("library-grid library-grid-surface", "library-grid"), COMPONENT_FRAGMENTS, COMPONENT),
        "文件网格缺少 scoped marker")
    checked += _expect_detected(
        _fragment_problems(component.replace("library-source-list library-grid-surface", "library-source-list"), COMPONENT_FRAGMENTS, COMPONENT),
        "来源列表缺少 scoped marker")

    checked += _expect_value(len(_fragment_problems(file_row, FILE_ROW_FRAGMENTS, FILE_ROW)), 0, "干净文件卡片片段")
    checked += _expect_detected(
        _fragment_problems(file_row.replace("onOpenFile(file.path)", "onOpenFile(file.name)"), FILE_ROW_FRAGMENTS, FILE_ROW),
        "文件卡片打开回调传错字段")
    checked += _expect_detected(
        _fragment_problems(file_row.replace("file.directory || \"会话根目录\"", "file.directory"), FILE_ROW_FRAGMENTS, FILE_ROW),
        "文件卡片缺少目录回退")
    checked += _expect_detected(
        _fragment_problems(file_row.replace("formatCount(file.additions)", "file.additions"), FILE_ROW_FRAGMENTS, FILE_ROW),
        "文件卡片绕过 formatCount 输出新增行数")
    checked += _expect_detected(
        _fragment_problems(file_row.replace("file.occurrences > 1", "false"), FILE_ROW_FRAGMENTS, FILE_ROW),
        "文件卡片缺少出现次数条件")
    checked += _expect_detected(
        _fragment_problems(file_row.replace("<IconFolder size={32} />", "<IconFolder size={16} />"), FILE_ROW_FRAGMENTS, FILE_ROW),
        "文件卡片缺少预览图标契约")

    checked += _expect_value(len(_wiring_problems(pages, component)), 0, "干净页面接线")
    checked += _expect_detected(
        _fragment_problems(pages.replace("<WorkspaceLibraryFiles files={visibleFiles} onOpenFile={setFile} />", ""), PAGES_WIRING_FRAGMENTS, PAGES),
        "页面缺失文件组件接线")
    checked += _expect_detected(
        _fragment_problems(pages.replace("filterLibraryFiles(files, libraryQuery)", "files"), PAGES_WIRING_FRAGMENTS, PAGES),
        "页面绕过文件筛选")
    checked += _expect_detected(
        _wiring_problems(pages.replace("librarySearch.current?.focus();", ""), component),
        "清空筛选后焦点未交还搜索框")
    checked += _expect_detected(
        _wiring_problems(pages.replace('data-library-empty="no-file-match"', "", 1), component),
        "文件空态标记丢失")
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

    checked += _expect_value(len(_style_problems(styles, page_styles, replica, old_exists)), 0, "干净资料库样式")
    checked += _expect_detected(
        _style_problems(styles.replace("grid-template-columns: repeat(2, minmax(0, 1fr));", "grid-template-columns: 1fr;"), page_styles, replica, old_exists),
        "资料库样式缺少宽窗双列")
    checked += _expect_detected(
        _style_problems(styles.replace("@media (max-width: 699px) {\n  .library-grid-surface.library-grid {\n    grid-template-columns: 1fr;\n  }\n}", ""), page_styles, replica, old_exists),
        "资料库样式缺少窄窗单列")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-grid-surface.library-grid > button:focus-visible,", ".library-grid-surface.library-grid > button,"), page_styles, replica, old_exists),
        "资料库样式缺少卡片 focus-visible")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-grid-surface.library-source-list > li:focus-within {", ".library-grid-surface.library-source-list > li {"), page_styles, replica, old_exists),
        "资料库样式缺少来源行 focus-within")
    checked += _expect_detected(
        _style_problems(styles.replace("transition-duration: 0.01ms;", "transition-duration: 0s;"), page_styles, replica, old_exists),
        "资料库样式缺少 reduced-motion 收敛")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-grid-surface.library-source-list {", ".source-list {"), page_styles, replica, old_exists),
        "资料库样式缺少来源列表")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-grid-surface.library-grid > button .library-file-preview {", ".file-preview {"), page_styles, replica, old_exists),
        "资料库样式缺少文件卡片预览")
    checked += _expect_detected(
        _style_problems(styles.replace(".library-grid-surface.library-source-list > li .library-copy-note {", ".copy-note {"), page_styles, replica, old_exists),
        "资料库样式缺少复制提示")
    checked += _expect_detected(
        _style_problems(styles.replace("var(--cpui-muted-foreground)", "var(--cpui-muted)"), page_styles, replica, old_exists),
        "资料库样式回退兼容 muted 令牌")
    checked += _expect_detected(
        _style_problems(styles.replace("font-size: 12px;", "font-size: 12px; color: #123456;", 1), page_styles, replica, old_exists),
        "资料库样式硬编码颜色")
    checked += _expect_detected(
        _style_problems(styles.replace("gap: var(--cpui-space-3);", "gap: var(--cpui-space-3) !important;", 1), page_styles, replica, old_exists),
        "资料库样式使用 !important")
    checked += _expect_detected(
        _style_problems(styles.replace("border-radius: var(--radius-xl);", "background: url(x); border-radius: var(--radius-xl);", 1), page_styles, replica, old_exists),
        "资料库样式引用外部资源")
    checked += _expect_detected(
        _style_problems(styles + "\n.library-grid { display: block; }", page_styles, replica, old_exists),
        "资料库样式缺少作用域")
    checked += _expect_detected(
        _style_problems(styles, page_styles + "\n.library-grid { display: block; }", replica, old_exists),
        "workspace-pages.css 残留资料库网格")
    checked += _expect_detected(
        _style_problems(styles, page_styles, replica + "\n.library-source-list { display: block; }", old_exists),
        "replica.css 残留来源列表")
    checked += _expect_detected(
        _style_problems(styles, page_styles, replica, True),
        "旧资料库样式表未删除")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    file_row = _read(FILE_ROW)
    pages = _read(PAGES)
    styles = _read(STYLES)
    page_styles = _read(PAGE_STYLES)
    replica = _read(REPLICA)
    old_exists = (ROOT / OLD_STYLES).exists()
    problems = (
        _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
        + _fragment_problems(file_row, FILE_ROW_FRAGMENTS, FILE_ROW)
        + _fragment_problems(pages, PAGES_WIRING_FRAGMENTS, PAGES)
        + _purity_problems(component)
        + _wiring_problems(pages, component)
        + _style_problems(styles, page_styles, replica, old_exists)
    )
    if problems:
        raise ValueError("资料库组件或样式不一致：" + "；".join(problems))
    return (
        len(COMPONENT_FRAGMENTS)
        + len(FILE_ROW_FRAGMENTS)
        + len(PAGES_WIRING_FRAGMENTS)
        + len(STYLE_FRAGMENTS)
        + 4
    )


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
