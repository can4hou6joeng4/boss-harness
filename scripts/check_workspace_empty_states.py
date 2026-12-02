#!/usr/bin/env python3
"""核对工作区空状态与读取失败都给出可点的恢复操作。

「最近聊天」无会话、筛选无匹配、「资料库」筛选无匹配与工具清单读取失败
或为空都属于没有内容可展示的状态。只有一行文字时用户得自己回头找入口、
手动清空搜索框或重启应用；这里固定每处状态的数据标记、文案与按钮语义，
并要求样式保留紧凑布局、操作列与按钮间距。会话全部归档时，侧栏「已归档」
分组可能被本地偏好关闭：空态必须说明这一点并提供开启入口，点击后焦点交回
仍存在的空态标题。桌面指南同样要写清分组默认关闭与空态入口。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/replica.css"
RECENTS_NOTICE = "apps/desktop/src/renderer/src/data/recentsArchivedNotice.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"

MARKER = re.compile(r'data-(recents|library)-empty="([a-z-]+)"')
EMPTY_STATES = (
    ("recents-none", "最近聊天无会话", ("还没有聊天", "开始一个任务", "onClick={onNewTask}")),
    ("recents-archived", "最近聊天全部归档", ("所有聊天都已归档", "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })", "开始一个任务", "onClick={onNewTask}")),
    ("recents-no-match", "最近聊天无匹配", ("没有找到匹配的聊天", "清空筛选", "onClick={clearRecentsFilter}")),
    ("library-no-match", "资料库无匹配", ("没有匹配的文件或来源", "清空筛选", 'onClick={() => setLibraryQuery("")}')),
    ("library-no-file-match", "资料库文件无匹配", ("没有匹配的文件", "清空筛选", 'onClick={() => setLibraryQuery("")}')),
    ("library-no-source-match", "资料库来源无匹配", ("没有匹配的来源", "清空筛选", 'onClick={() => setLibraryQuery("")}')),
)
TOOL_MARKERS = (
    ('toolCatalogState === "error" ? <div', "工具清单读取失败态", ("重新读取", "onRefreshTools?.();")),
    ('toolCatalogState === "empty" ? <div className="page-tool-empty">', "工具清单空态", ("重新读取", "onRefreshTools?.();")),
)
NEXT_TOOL = ': toolCatalogState ==='
SHELL_FRAGMENTS = (
    "const [toolRefresh, setToolRefresh] = useState(0);",
    "[props.harnessUp, toolRefresh]",
    "onRefreshTools={() => setToolRefresh(previous => previous + 1)}",
    'import { archivedSessions } from "../data/sidebarVisibility";',
    "const archivedVisibleCount = archivedSessions(sessions, new Set(hidden), sidebarPreferences.showHidden).length;",
    "archivedVisibleCount={archivedVisibleCount}",
    "archivedSidebarVisible={sidebarPreferences.showArchived}",
    "const showArchivedSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showArchived: true }));",
    "if (!props.isSidebarOpen) props.onToggleSidebar();",
    "onShowArchived={showArchivedSidebar}",
    "const showHiddenSidebar = () => {",
    "setSidebarPreferences(previous => ({ ...previous, showHidden: true }));",
    "onShowHidden={showHiddenSidebar}",
)
RECENTS_ARCHIVE_FRAGMENTS = (
    'import { archivedRecentsNotice } from "../data/recentsArchivedNotice";',
    "const archivedCount = folders",
    ".filter(session => session.archived === true).length",
    "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: true })",
    "archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })",
)
RECENTS_NOTICE_FRAGMENTS = (
    "export interface RecentsArchivedNoticeOptions {",
    "visible: number;",
    "sidebarVisible: boolean;",
    "filtered: boolean;",
    'import { formatCount } from "@boss-harness/shared";',
    "export function archivedRecentsNotice(options: RecentsArchivedNoticeOptions): string {",
    'if (options.total <= 0) return "";',
    'const count = `${formatCount(options.total)} 个已归档聊天不在最近聊天中显示`;',
    "且都在侧栏「已归档」中被隐藏；可在侧栏显示选项中开启「显示已隐藏的聊天」。",
)
ARCHIVED_REVEAL_FRAGMENTS = (
    "const archivedReveal = useRef(false);",
    "const hiddenReveal = useRef(false);",
    "{archivedSidebarVisible ? null : <button",
    'className="subtle-button" onClick={() => { archivedReveal.current = true; onShowArchived(); }}',
    "{archivedSidebarVisible && archivedVisibleCount === 0 ? <button",
    "hiddenReveal.current = true; onShowHidden();",
    ">显示已隐藏的聊天</button>",
    "ref={archivedHeading} tabIndex={-1}",
    "archivedHeading.current?.focus();",
    "}, [archivedVisibleCount]);",
)
DESKTOP_GUIDE_FRAGMENTS = (
    "「已归档」分组默认关闭",
    "最近聊天页的空态提供「在侧栏显示已归档」入口",
    "归档聊天全部被隐藏时，最近聊天空态会说明已隐藏并提供「显示已隐藏的聊天」入口",
)
SEARCH_CLEAR_FRAGMENTS = (
    '{query && <button type="button" className="search-clear" data-recents-search-clear aria-label="清除最近聊天筛选" onClick={clearRecentsFilter}',
    '{libraryQuery && <button type="button" className="search-clear" data-library-search-clear aria-label="清除资料筛选" onClick={() => setLibraryQuery("")}',
)
RECENTS_CLEAR_FOCUS_FRAGMENTS = (
    "const recentsSearch = useRef<HTMLInputElement>(null);",
    'const clearRecentsFilter = () => { setQuery(""); recentsSearch.current?.focus(); };',
    "ref={recentsSearch}",
)
STYLE_FRAGMENTS = (
    ".page-empty.recent-empty { min-height: 280px; }",
    ".page-empty-action { display: flex; flex-direction: column; align-items: flex-start; gap: 12px; }",
    ".page-tool-empty .subtle-button { margin-top: 10px; display: flex; width: fit-content; }",
    ".page-empty h2:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 3px; }",
)
SEGMENT_LIMIT = 900
EXPECTED_RECENTS_NOTICE = 10

RECENTS_NOTICE_SCRIPT = """\
import { archivedRecentsNotice } from "./recentsArchivedNotice.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const base = { total: 3, visible: 3, sidebarVisible: true, filtered: false };
expect("显示分组且可见时指向分组", archivedRecentsNotice(base).includes("可在侧栏「已归档」查看。"));
expect("分组关闭时说明未显示", archivedRecentsNotice({ ...base, sidebarVisible: false }).includes("当前侧栏未显示「已归档」分组。"));
const allHidden = archivedRecentsNotice({ ...base, visible: 0 });
expect("归档全隐藏时说明隐藏", allHidden.includes("且都在侧栏「已归档」中被隐藏"));
expect("全隐藏时指向显示选项", allHidden.includes("开启「显示已隐藏的聊天」"));
expect("全隐藏时不指向空分组", !allHidden.includes("查看。"));
expect("筛选无匹配保留前缀", archivedRecentsNotice({ ...base, visible: 0, filtered: true }).startsWith("没有找到匹配的聊天。"));
expect("分组关闭且筛选时说明清空筛选", archivedRecentsNotice({ ...base, visible: 0, sidebarVisible: false, filtered: true }).includes("清空筛选后可选择在侧栏显示「已归档」。"));
expect("没有归档时不出文案", archivedRecentsNotice({ total: 0, visible: 0, sidebarVisible: true, filtered: false }) === "");
expect("一千以上使用千分位", archivedRecentsNotice({ ...base, total: 1234 }).includes("1,234 个已归档聊天"));
expect("九百九十九不加分隔符", archivedRecentsNotice({ ...base, total: 999 }).includes("999 个已归档聊天") && !archivedRecentsNotice({ ...base, total: 999 }).includes("9,99"));

console.log(`PASS ${passed}`);
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _segments(text: str) -> dict[str, str]:
    matches = list(MARKER.finditer(text))
    found: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        found[f"{match.group(1)}-{match.group(2)}"] = text[match.start():min(end, match.start() + SEGMENT_LIMIT)]
    return found


def _problems(text: str) -> list[str]:
    found: list[str] = []
    segments = _segments(text)
    for marker, label, fragments in EMPTY_STATES:
        segment = segments.get(marker)
        if segment is None:
            found.append(f"{label}缺少数据标记 {marker}")
            continue
        missing = [fragment for fragment in fragments if fragment not in segment]
        if missing:
            found.append(f"{label}缺少：" + "、".join(missing))
    return found


def _tool_problems(text: str) -> list[str]:
    found: list[str] = []
    for marker, label, fragments in TOOL_MARKERS:
        start = text.find(marker)
        if start < 0:
            found.append(f"{label}缺少分支 {marker}")
            continue
        boundary = text.find(NEXT_TOOL, start + len(marker))
        segment = text[start:boundary if boundary > 0 else start + SEGMENT_LIMIT]
        missing = [fragment for fragment in fragments if fragment not in segment]
        if missing:
            found.append(f"{label}缺少：" + "、".join(missing))
    return found


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：" + fragment for fragment in fragments if fragment not in text]


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"工作区空状态变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _check_behaviors() -> int:
    sample = (
        '<div className="page-empty-note page-empty-action" data-recents-empty="no-match">'
        '<p>没有找到匹配的聊天。</p>'
        '<button type="button" onClick={clearRecentsFilter}>清空筛选</button></div>\n'
        '<div className="page-empty recent-empty" data-recents-empty="none"><h2>还没有聊天</h2>'
        '<button className="subtle-button" onClick={onNewTask}>开始一个任务</button></div>\n'
        '<div className="page-empty recent-empty" data-recents-empty="archived"><h2>所有聊天都已归档</h2>'
        '<p>{archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}</p>'
        '<button className="subtle-button" onClick={onNewTask}>开始一个任务</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-match">'
        '<p>没有匹配的文件或来源。</p>'
        '<button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-file-match">'
        '<p>没有匹配的文件。</p>'
        '<button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button></div>\n'
        '<div className="page-empty-note page-empty-action" data-library-empty="no-source-match">'
        '<p>没有匹配的来源。</p>'
        '<button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button></div>\n'
    )
    tool_button = (
        '<button type="button" className="subtle-button" ref={toolRefresh} data-tool-catalog-refresh '
        'onClick={() => { toolFocus.current = "wait"; onRefreshTools?.(); }}>重新读取</button>'
    )
    tool_sample = (
        '{toolCatalogState === "error" ? <div>工具清单读取失败。'
        + tool_button + '</div>'
        ' : toolCatalogState === "empty" ? <div className="page-tool-empty">内核当前没有声明可用工具。'
        + tool_button + '</div>'
        ' : <div>连接尚未就绪</div>}'
    )
    checked = 0
    checked += _expect_value(len(_problems(sample)), 0, "干净样本")
    checked += _expect_value(
        len(_problems(sample.replace('>清空筛选</button></div>\n<div className="page-empty recent-empty"',
                                      '></button></div>\n<div className="page-empty recent-empty"'))),
        1, "缺少最近聊天清空按钮")
    checked += _expect_value(
        len(_problems(sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setFile(null)}'))),
        1, "最近聊天清空按钮用错设置函数")
    checked += _expect_value(
        len(_problems(sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setQuery("")}'))),
        1, "最近聊天清空按钮绕过焦点恢复处理器")
    checked += _expect_value(
        len(_problems(sample.replace(' onClick={onNewTask}', ''))), 2, "最近聊天空态缺少开始入口")
    checked += _expect_value(
        len(_problems(sample.replace('data-library-empty="no-match"', 'data-library-empty="none"'))),
        1, "缺少资料库空状态标记")
    checked += _expect_value(
        len(_problems(sample.replace(' data-library-empty="no-match"', ''))), 1, "资料库标记被删除")
    checked += _expect_value(
        len(_problems(sample.replace(
            '<p>没有匹配的文件。</p><button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button>',
            '<p>没有匹配的文件。</p>'))),
        1, "资料库文件无匹配缺少清空筛选")
    checked += _expect_value(
        len(_problems(sample.replace(
            '<p>没有匹配的来源。</p><button type="button" onClick={() => setLibraryQuery("")}>清空筛选</button>',
            '<p>没有匹配的来源。</p><button type="button" onClick={() => setQuery("")}>清空筛选</button>'))),
        1, "资料库来源无匹配用错设置函数")
    checked += _expect_value(len(_tool_problems(tool_sample)), 0, "干净工具样本")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(
            tool_button + '</div> : toolCatalogState === "empty"',
            '</div> : toolCatalogState === "empty"'))),
        1, "工具清单读取失败缺少重新读取")
    checked += _expect_value(
        len(_tool_problems(tool_sample.replace(
            '内核当前没有声明可用工具。' + tool_button,
            '内核当前没有声明可用工具。'))),
        1, "工具清单空态缺少重新读取")
    archive_sample = (
        'import { archivedRecentsNotice } from "../data/recentsArchivedNotice";\n'
        "const archivedCount = folders.flatMap(folder => folder.sessions)"
        ".filter(session => session.archived === true).length;\n"
        "const notice = archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: true });\n"
        "const emptyNotice = archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false });"
    )
    checked += _expect_value(
        len(_fragment_problems(archive_sample, RECENTS_ARCHIVE_FRAGMENTS, "归档提示")), 0, "干净归档提示")
    checked += _expect_value(
        len(_fragment_problems(archive_sample.replace("sidebarVisible: archivedSidebarVisible, filtered: false", "sidebarVisible: true, filtered: false"),
                              RECENTS_ARCHIVE_FRAGMENTS, "归档提示")),
        1, "归档提示绕开显示状态")
    reveal_sample = (
        "const archivedReveal = useRef(false);\n"
        "const hiddenReveal = useRef(false);\n"
        '<h2 ref={archivedHeading} tabIndex={-1}>所有聊天都已归档</h2>'
        '<p>{archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}</p>'
        '{archivedSidebarVisible ? null : <button type="button" className="subtle-button" '
        'onClick={() => { archivedReveal.current = true; onShowArchived(); }}>在侧栏显示已归档</button>}'
        '{archivedSidebarVisible && archivedVisibleCount === 0 ? <button type="button" className="subtle-button" '
        'onClick={() => { hiddenReveal.current = true; onShowHidden(); }}>显示已隐藏的聊天</button> : null}\n'
        "archivedHeading.current?.focus();\n"
        "}, [archivedVisibleCount]);"
    )
    checked += _expect_value(
        len(_fragment_problems(reveal_sample, ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")), 0, "干净归档分组入口")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("{archivedSidebarVisible ? null : <button", "<button"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少显示条件")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("{archivedSidebarVisible && archivedVisibleCount === 0 ? <button", "<button"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "隐藏入口缺少显示条件")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("}, [archivedVisibleCount]);", ""),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "隐藏入口缺少焦点恢复")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("ref={archivedHeading} tabIndex={-1}", "tabIndex={-1}"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少焦点落点")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("archivedReveal.current = true; onShowArchived();", "onShowArchived();"),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口未记录点击来源")
    checked += _expect_value(
        len(_fragment_problems(reveal_sample.replace("archivedHeading.current?.focus();", ""),
                              ARCHIVED_REVEAL_FRAGMENTS, "归档分组入口")),
        1, "归档分组入口缺少焦点恢复")
    search_sample = (
        '<div className="page-search">{query && <button type="button" className="search-clear" '
        'data-recents-search-clear aria-label="清除最近聊天筛选" onClick={clearRecentsFilter}>'
        '<IconClose size={14} /></button>}</div>\n'
        '<div className="page-search">{libraryQuery && <button type="button" className="search-clear" '
        'data-library-search-clear aria-label="清除资料筛选" onClick={() => setLibraryQuery("")}>'
        '<IconClose size={14} /></button>}</div>'
    )
    checked += _expect_value(
        len(_fragment_problems(search_sample, SEARCH_CLEAR_FRAGMENTS, "搜索清除")), 0, "干净搜索清除")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace("data-recents-search-clear ", ""),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "最近聊天搜索缺少清除按钮")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace('aria-label="清除资料筛选"', 'aria-label="清除筛选"'),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "资料搜索清除按钮文案不清")
    checked += _expect_value(
        len(_fragment_problems(search_sample.replace('onClick={clearRecentsFilter}', 'onClick={() => setQuery("")}'),
                              SEARCH_CLEAR_FRAGMENTS, "搜索清除")),
        1, "最近聊天搜索清除绕过焦点恢复处理器")
    return checked


def _check_recents_notice_behaviors() -> int:
    source = _read(RECENTS_NOTICE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        rewritten = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        if 'from "./shared.ts"' not in rewritten:
            raise ValueError(f"{RECENTS_NOTICE} 的共享导入已变化，需要更新改写")
        (folder / "recentsArchivedNotice.ts").write_text(rewritten, encoding="utf-8")
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(RECENTS_NOTICE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("最近聊天归档提示行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_RECENTS_NOTICE}" not in result.stdout:
        raise ValueError(f"最近聊天归档提示行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_RECENTS_NOTICE


def _check_documentation() -> int:
    docs = _read(DOCS)
    heading = "### `check_workspace_empty_states.py`"
    if heading not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_empty_states.py")
    section = docs[docs.index(heading) + len(heading):]
    following = section.find("\n### ")
    if following >= 0:
        section = section[:following]
    if "共 84 项结构、35 项行为" not in section:
        raise ValueError(f"{DOCS} 需在 check_workspace_empty_states.py 小节说明检查 84 项结构、35 项行为")
    return 2


def check_workspace_empty_states() -> tuple[int, int]:
    pages = _read(PAGES)
    shell = _read(SHELL)
    styles = _read(STYLES)
    problems = _problems(pages) + _tool_problems(pages)
    problems += _fragment_problems(pages, RECENTS_ARCHIVE_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, ARCHIVED_REVEAL_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, SEARCH_CLEAR_FRAGMENTS, PAGES)
    problems += _fragment_problems(pages, RECENTS_CLEAR_FOCUS_FRAGMENTS, PAGES)
    problems += _fragment_problems(shell, SHELL_FRAGMENTS, SHELL)
    problems += _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    problems += _fragment_problems(_read(RECENTS_NOTICE), RECENTS_NOTICE_FRAGMENTS, RECENTS_NOTICE)
    problems += _fragment_problems(_read(DESKTOP_GUIDE), DESKTOP_GUIDE_FRAGMENTS, DESKTOP_GUIDE)
    # 反向断言：两处归档说明都必须经文案模块选择，不能退回页面内联旁路。
    if pages.count("archivedRecentsNotice({") != 2:
        raise ValueError(f"{PAGES} 的归档说明必须同时覆盖筛选与空态两条分支")
    if "个已归档聊天不在最近聊天中显示，可在侧栏「已归档」查看。" in pages:
        raise ValueError(f"{PAGES} 的固定文案必须经 archivedRecentsNotice 选择，不能绕过分组状态")
    if "onShowHidden={() => setSidebarPreferences" in shell:
        raise ValueError(f"{SHELL} 的隐藏入口不得各写内联偏好回调")
    if pages.count("hiddenReveal.current = true") != 1:
        raise ValueError(f"{PAGES} 的隐藏入口必须记录点击来源并交回焦点")
    if pages.count("onClick={clearRecentsFilter}") != 2:
        raise ValueError(f"{PAGES} 最近聊天筛选的两个清除入口必须共用焦点恢复处理器")
    if pages.count("ref={recentsSearch}") != 1:
        raise ValueError(f"{PAGES} 最近聊天搜索框只能挂一个焦点恢复引用")
    if problems:
        raise ValueError("工作区空状态不一致：" + "；".join(problems))
    structure = len(EMPTY_STATES) * 4 + len(STYLE_FRAGMENTS) + len(TOOL_MARKERS) * 3 + len(SHELL_FRAGMENTS)
    structure += len(RECENTS_ARCHIVE_FRAGMENTS) + len(ARCHIVED_REVEAL_FRAGMENTS) + len(DESKTOP_GUIDE_FRAGMENTS) + len(SEARCH_CLEAR_FRAGMENTS)
    structure += len(RECENTS_CLEAR_FOCUS_FRAGMENTS) + len(RECENTS_NOTICE_FRAGMENTS) + 4
    behavior = _check_behaviors() + _check_recents_notice_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_empty_states()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"工作区空状态核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工作区空态一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
