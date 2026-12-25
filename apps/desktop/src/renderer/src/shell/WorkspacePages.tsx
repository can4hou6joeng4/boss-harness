import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { IconHistory, IconFolder, IconSearch, IconPlus, IconSparkles, IconChevronRight, IconTerminal, IconClose } from "../components/Icons";
import { ModalSurface } from "../components/ModalSurface";
import { STRATEGY_DOMAINS, type ProjectFolder, type SessionItem, type MessageItem } from "../data/mockData";
import { sessionRows } from "../data/sessionRows";
import { useLocalNow } from "../data/useLocalNow";
import { useClipboardCopy } from "../data/clipboardCopy";
import type { SkillDescriptor, SkillProblem, ToolDescriptor } from "@boss-harness/protocol";
import type { SkillCatalogState, ToolCatalogState } from "../data/harnessBridge";
import { WorkspaceSkills } from "../components/WorkspaceSkills";
import type { WorkspaceSkillDialog } from "../components/WorkspaceSkillDialogs";
import { WorkspaceInstructionsSection } from "../components/WorkspaceInstructionsSection";
import "../styles/tool-catalog.css";
import "../styles/library-grid.css";
import "../styles/page-chrome.css";
import { collectLibraryFiles, collectLibrarySources, filterLibraryFiles, filterLibrarySources, formatSourceQueriedAt, shortLibraryId } from "../data/libraryFiles";
import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";
import { syncLibraryVisit, withLibraryFile, type LibraryVisit } from "../data/libraryVisit";
import { archivedRecentsNotice } from "../data/recentsArchivedNotice";
import { formatCount, formatRelativeTime } from "@boss-harness/shared";
import type { WorkspacePage } from "./NavigationRail";
interface Props { page: WorkspacePage; folders: ProjectFolder[]; messages: MessageItem[]; onSelect: (session: SessionItem) => void; onNewTask: () => void; onDraft: (text: string) => void; tools: ToolDescriptor[]; toolCatalogState: ToolCatalogState; toolCatalogError: string; onRefreshTools?: () => void; skills: SkillDescriptor[]; skillCatalogState: SkillCatalogState; skillCatalogError?: string; onRefreshSkills: () => void; onOpenSkillDialog: (dialog: WorkspaceSkillDialog) => void; skillMutationNotice: string; skillMutationRevision: number; skillsReadable: boolean; skillsCreatable: boolean; skillsWritable: boolean; skillsDeletable: boolean; skillRoot?: string | null; skillUserRoot?: string | null; skillProblems: SkillProblem[]; skillSkillsTruncated?: boolean; skillProblemsTruncated?: boolean; skillCandidatesTruncated?: boolean; onUseSkill: (skillId: string) => void; workspaceInstructionsEditable: boolean; harnessUp: boolean; preview: boolean; focusSkillId?: string | null; onFocusSkill?: () => void; /** 删除成功回执；目录刷新移除该技能后由技能页恢复焦点。 */ deletedSkill?: { id: string; token: number } | null; /** 新建成功回执；目录刷新出现该技能后由技能页选中并聚焦。 */ createdSkill?: { id: string; token: number } | null; /** 保存成功回执；正文重读完成后由技能页把焦点交回编辑入口。 */ savedSkill?: { id: string; token: number } | null; /** 工作区说明的未保存状态交给外层，页面卸载前用于拦截导航。 */ onInstructionsDirty?: (dirty: boolean) => void; /** 工作区说明的保存在途状态交给外层。 */ onInstructionsSaving?: (saving: boolean) => void; /** 侧栏当前是否显示「已归档」分组；关闭时空态不能把用户指向不存在的分组。 */ archivedSidebarVisible: boolean; /** 侧栏「已归档」分组当前实际列出的会话数；为 0 时最近聊天空态不能指向空分组。 */ archivedVisibleCount: number; /** 从最近聊天空态打开侧栏「已归档」分组；只改本地偏好，不做归档数据操作。 */ onShowArchived: () => void; /** 从最近聊天空态开启「显示已隐藏的聊天」；只改本地偏好并展开侧栏。 */ onShowHidden: () => void; }
export function WorkspacePages({ page, folders, messages, onSelect, onNewTask, onDraft, tools, toolCatalogState, toolCatalogError, onRefreshTools, skills, skillCatalogState, skillCatalogError = "", onRefreshSkills, onOpenSkillDialog, skillMutationNotice, skillMutationRevision, skillsReadable, skillsCreatable, skillsWritable, skillsDeletable, skillRoot = null, skillUserRoot = null, skillProblems = [], skillSkillsTruncated = false, skillProblemsTruncated = false, skillCandidatesTruncated = false, onUseSkill, workspaceInstructionsEditable, harnessUp, preview, focusSkillId = null, onFocusSkill, deletedSkill = null, createdSkill = null, savedSkill = null, onInstructionsDirty, onInstructionsSaving, archivedSidebarVisible, archivedVisibleCount, onShowArchived, onShowHidden }: Props) {
  const now = useLocalNow(page === "recents");
  const [query, setQuery] = useState("");
  const [libraryQuery, setLibraryQuery] = useState("");
  // 清空工作区筛选后把焦点交回搜索框：清除按钮会随筛选词或空态一起卸载。
  const recentsSearch = useRef<HTMLInputElement>(null);
  const clearRecentsFilter = () => { setQuery(""); recentsSearch.current?.focus(); };
  const librarySearch = useRef<HTMLInputElement>(null);
  const clearLibraryFilter = () => { setLibraryQuery(""); librarySearch.current?.focus(); };
  // 文件详情只属于当前这次资料库访问；页面切换时在渲染期同步，返回时不重开旧详情，也不先画出旧弹窗。
  const [libraryVisit, setLibraryVisit] = useState<LibraryVisit>(() => ({ page, file: null }));
  if (libraryVisit.page !== page) setLibraryVisit(syncLibraryVisit(libraryVisit, page));
  const file = libraryVisit.file;
  const setFile = (next: string | null) => setLibraryVisit(current => withLibraryFile(current, next));
  const { feedback: copyNote, copy: copyLibraryText, reset: resetCopy } = useClipboardCopy(2600);
  // 页面或文件详情切换后，使旧回执失效，避免返回时重新出现过期提示。
  useEffect(() => { resetCopy(); }, [page, file, resetCopy]);
  /** 工具目录回执：读取期间按钮随提示移除，结束后把焦点交回按钮或区域标题。 */
  const toolFocus = useRef<"wait" | "loading" | null>(null);
  const toolRefresh = useRef<HTMLButtonElement>(null);
  const toolHeading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const pending = toolFocus.current;
    if (!pending) return;
    if (toolCatalogState === "loading") { toolFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    toolFocus.current = null;
    const active = document.activeElement;
    const idle = active === null || active === document.body;
    const onTrigger = active === toolRefresh.current || (active instanceof HTMLElement && active.dataset.toolCatalogRefresh !== undefined);
    const button = toolRefresh.current;
    if (button !== null && !button.disabled) {
      if (!shouldFocusToolCatalogTarget(true, idle, onTrigger)) return;
      button.focus();
      return;
    }
    // 成功加载出工具后按钮不再出现：把焦点交给区域标题，便于继续浏览刷新后的列表。
    if (tools.length === 0) return;
    const heading = toolHeading.current;
    if (!shouldFocusToolCatalogTarget(heading !== null, idle, onTrigger)) return;
    heading?.focus();
  }, [toolCatalogState, tools.length, preview, page]);
  /** 空态里开启侧栏归档分组后按钮消失；把焦点交给仍存在的空态标题，而不是落回页面根部。 */
  const archivedReveal = useRef(false);
  const hiddenReveal = useRef(false);
  const archivedHeading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    if (!archivedReveal.current || !archivedSidebarVisible) return;
    archivedReveal.current = false;
    archivedHeading.current?.focus();
  }, [archivedSidebarVisible]);
  /** 开启隐藏开关后归档条目重新可见，按钮消失；焦点交回仍存在的空态标题。 */
  useLayoutEffect(() => {
    if (!hiddenReveal.current || archivedVisibleCount === 0) return;
    hiddenReveal.current = false;
    archivedHeading.current?.focus();
  }, [archivedVisibleCount]);
  const copyNoteText = copyNote ? (copyNote.ok ? "已复制。" : `复制失败：${copyNote.reason}`) : "";
  const recentRows = sessionRows(folders, query);
  // 归档会话默认不出现在最近聊天；有归档时在无匹配提示里说明去处，避免误以为会话被删除。
  const archivedCount = folders.flatMap(folder => folder.sessions).filter(session => session.archived === true).length;
  if (page === "recents") return <div className="workspace-page page-chrome-surface" data-screen-label="最近聊天"><div className="page-heading"><div><h1>最近聊天</h1><p>从上次停下的地方继续。</p></div><button className="subtle-button" onClick={onNewTask}><IconPlus size={15} />新聊天</button></div><div className="page-search"><IconSearch size={16} /><input ref={recentsSearch} aria-label="筛选最近聊天" placeholder="搜索聊天…" value={query} onChange={event => setQuery(event.target.value)} />{query && <button type="button" className="search-clear" data-recents-search-clear aria-label="清除最近聊天筛选" onClick={clearRecentsFilter}><IconClose size={14} /></button>}</div>
    <div className="recent-table">{recentRows.map(({ session, project }) => <button className="recent-row" key={session.id} onClick={() => onSelect(session)}><span className="recent-row-icon"><IconHistory size={18} /></span><span><strong>{session.title}</strong><small>{project}</small></span><time dateTime={session.updatedAt}>{session.updatedAt ? formatRelativeTime(session.updatedAt, now) : session.timeAgo}</time><IconChevronRight size={14} /></button>)}
    {!recentRows.length && (query.trim()
      ? <div className="page-empty-note page-empty-action" data-recents-empty="no-match"><p>{archivedCount > 0 ? archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: true }) : "没有找到匹配的聊天。"}</p><button type="button" className="subtle-button" onClick={clearRecentsFilter}>清空筛选</button></div>
      : archivedCount > 0
        ? <div className="page-empty recent-empty" data-recents-empty="archived"><IconHistory size={36} /><h2 ref={archivedHeading} tabIndex={-1}>所有聊天都已归档</h2><p>{archivedRecentsNotice({ total: archivedCount, visible: archivedVisibleCount, sidebarVisible: archivedSidebarVisible, filtered: false })}</p>{archivedSidebarVisible ? null : <button type="button" className="subtle-button" onClick={() => { archivedReveal.current = true; onShowArchived(); }}>在侧栏显示已归档</button>}{archivedSidebarVisible && archivedVisibleCount === 0 ? <button type="button" className="subtle-button" onClick={() => { hiddenReveal.current = true; onShowHidden(); }}>显示已隐藏的聊天</button> : null}<button className="subtle-button" onClick={onNewTask}><IconPlus size={15} />开始一个任务</button></div>
        : <div className="page-empty recent-empty" data-recents-empty="none"><IconHistory size={36} /><h2>还没有聊天</h2><p>创建任务后，聊天会保存在本地并出现在这里，可以从最近的位置继续。</p><button className="subtle-button" onClick={onNewTask}><IconPlus size={15} />开始一个任务</button></div>)}</div></div>;
  if (page === "library") {
    const files = collectLibraryFiles(messages);
    const sources = collectLibrarySources(messages);
    const visibleFiles = filterLibraryFiles(files, libraryQuery);
    const visibleSources = filterLibrarySources(sources, libraryQuery);
    const empty = files.length === 0 && sources.length === 0;
    const noMatch = !empty && visibleFiles.length === 0 && visibleSources.length === 0;
    const selected = file === null ? null : files.find(item => item.path === file) ?? null;
    return <div className="workspace-page" data-screen-label="资料库">
      <div className="page-heading"><div><h1>资料库</h1><p>当前会话中的文件变更与工具来源{preview ? " · 示例" : ""}</p></div></div>
      {!empty && <div className="page-search"><IconSearch size={16} /><input ref={librarySearch} aria-label="筛选资料" placeholder="筛选文件或来源…" value={libraryQuery} onChange={event => setLibraryQuery(event.target.value)} />{libraryQuery && <button type="button" className="search-clear" data-library-search-clear aria-label="清除资料筛选" onClick={clearLibraryFilter}><IconClose size={14} /></button>}</div>}
      {empty ? <div className="page-empty"><IconFolder size={36} /><h2>资料会汇集在这里</h2><p>会话中出现的文件变更与工具来源会显示在这里。文件变更摘要目前只有示例会话提供；真实会话里调用工具后，来源会出现在下方列表。</p><button className="subtle-button" onClick={onNewTask}>开始一个任务</button></div>
        : noMatch ? <div className="page-empty-note page-empty-action" data-library-empty="no-match"><p>没有匹配的文件或来源。</p><button type="button" className="subtle-button" onClick={clearLibraryFilter}>清空筛选</button></div>
        : <>
          {files.length > 0 && <><h2 className="page-section-title">文件 <span>{formatCount(visibleFiles.length)} / {formatCount(files.length)}</span></h2>
            {visibleFiles.length ? <div className="library-grid library-grid-surface">{visibleFiles.map(item => <button key={item.path} onClick={() => setFile(item.path)}>
              <div className="library-file-preview"><IconFolder size={32} /><span>{item.kind}</span></div>
              <strong>{item.name}</strong>
              <small>{item.directory || "会话根目录"} · +{formatCount(item.additions)} −{formatCount(item.deletions)}{item.occurrences > 1 ? ` · ${formatCount(item.occurrences)} 次` : ""}</small>
            </button>)}</div> : <div className="page-empty-note page-empty-action" data-library-empty="no-file-match"><p>没有匹配的文件。</p><button type="button" className="subtle-button" onClick={clearLibraryFilter}>清空筛选</button></div>}
          </>}
          {sources.length > 0 && <><h2 className="page-section-title">工具来源 <span>{formatCount(visibleSources.length)} / {formatCount(sources.length)}</span></h2>
            {visibleSources.length ? <ul className="library-source-list library-grid-surface">{visibleSources.map(source => <li key={source.ref}>
              <IconTerminal size={16} />
              <span><code>{source.ref}</code><small>{source.tool} · {formatSourceQueriedAt(source.queriedAt)}{source.turnId ? ` · 回合 ${shortLibraryId(source.turnId)}` : ""}</small></span>
              <button type="button" className="subtle-button" onClick={() => { void copyLibraryText(source.ref, `source:${source.ref}`); }} aria-label={`复制来源 ${source.ref}`}>复制</button>
              {copyNote?.key === `source:${source.ref}` && <em className="library-copy-note" role="status">{copyNoteText}</em>}
            </li>)}</ul> : <div className="page-empty-note page-empty-action" data-library-empty="no-source-match"><p>没有匹配的来源。</p><button type="button" className="subtle-button" onClick={clearLibraryFilter}>清空筛选</button></div>}
          </>}
        </>}
      {selected && <ModalSurface title={selected.name || selected.path} onClose={() => setFile(null)}><div className="file-reference-detail">
        <IconFolder size={32} /><code>{selected.path}</code>
        <p>所在目录：{selected.directory || "会话根目录"}</p>
        <p>本会话累计新增 {formatCount(selected.additions)} 行、删除 {formatCount(selected.deletions)} 行，出现 {formatCount(selected.occurrences)} 次。</p>
        {selected.turnId && <p>来自回合 {shortLibraryId(selected.turnId)}。</p>}
        <p>这是会话中的文件变更引用。内核尚未提供文件读取接口，无法在这里预览内容，但可以复制路径后在本地打开。</p>
        <div className="library-detail-actions">
          <button className="subtle-button" onClick={() => { void copyLibraryText(selected.path, `file:${selected.path}`); }}>复制路径</button>
          <button className="subtle-button" onClick={() => setFile(null)}>返回资料库</button>
        </div>
        {copyNote?.key === `file:${selected.path}` && <span className="library-copy-note" role="status">{copyNoteText}</span>}
      </div></ModalSurface>}
    </div>;
  }
  return <div className="workspace-page page-chrome-surface" data-screen-label="技能与工具"><div className="page-heading"><div><h1>技能与工具</h1><p>组合基础能力，推进你的招聘任务。</p></div></div><WorkspaceSkills skills={skills} state={skillCatalogState} error={skillCatalogError} readable={skillsReadable} root={skillRoot} userRoot={skillUserRoot} creatable={skillsCreatable} writable={skillsWritable} deletable={skillsDeletable} problems={skillProblems} skillsTruncated={skillSkillsTruncated} problemsTruncated={skillProblemsTruncated} candidatesTruncated={skillCandidatesTruncated} onUseSkill={onUseSkill} preview={preview} onRefresh={onRefreshSkills} onOpenDialog={onOpenSkillDialog} mutationNotice={skillMutationNotice} mutationRevision={skillMutationRevision} focusSkillId={focusSkillId} onFocusSkill={onFocusSkill} deletedSkill={deletedSkill} createdSkill={createdSkill} savedSkill={savedSkill} /><WorkspaceInstructionsSection editable={workspaceInstructionsEditable} connected={harnessUp} preview={preview} onDirtyChange={onInstructionsDirty} onSavingChange={onInstructionsSaving} /><h2 className="page-section-title">招聘任务模板</h2><div className="skill-grid">{STRATEGY_DOMAINS.map(domain => <button key={domain.id} onClick={() => onDraft(domain.defaultPrompt)}><span className="skill-icon"><IconSparkles size={23} /></span><strong>{domain.name}</strong><p>{domain.desc}</p><span className="skill-action">在新聊天中使用<IconChevronRight size={12} /></span></button>)}</div><h2 className="page-section-title" ref={toolHeading} tabIndex={-1}>已连接工具 <span>{toolCatalogState === "ready" || toolCatalogState === "empty" ? tools.length : "—"}</span></h2>{tools.length ? <div className="tool-list tool-list-surface">{tools.map(tool => <div key={tool.name}><IconTerminal size={17} /><span><strong>{tool.name}</strong><p>{tool.description}</p></span><small>{tool.readOnly ? "只读" : "需要授权"}{tool.executionMode === "sequential" ? " · 串行" : tool.executionMode === "parallel" ? " · 并行" : ""}</small></div>)}</div> : <div className="page-tool-empty tool-empty-surface"><span aria-live="polite" aria-atomic="true">{toolCatalogState === "loading" ? "正在读取工具清单…" : toolCatalogState === "empty" ? "内核当前没有声明可用工具。" : null}</span><span role="alert">{toolCatalogState === "error" ? <>工具清单读取失败{toolCatalogError ? `：${toolCatalogError}` : ""}。这只表示读取没有完成，不代表内核没有可用工具；请稍后重试。</> : null}</span>{toolCatalogState !== "loading" && toolCatalogState !== "error" && toolCatalogState !== "empty" && <span>{preview ? "浏览器预览未连接工具。启动桌面端后显示实际工具清单。" : "连接尚未就绪，暂时无法读取工具清单。"}</span>}{toolCatalogState === "error" && onRefreshTools && !preview && <button type="button" className="subtle-button" ref={toolRefresh} data-tool-catalog-refresh onClick={() => { toolFocus.current = "wait"; onRefreshTools?.(); }}>重新读取</button>}{toolCatalogState === "empty" && onRefreshTools && !preview && <button type="button" className="subtle-button" ref={toolRefresh} data-tool-catalog-refresh onClick={() => { toolFocus.current = "wait"; onRefreshTools?.(); }}>重新读取</button>}</div>}</div>;
}
