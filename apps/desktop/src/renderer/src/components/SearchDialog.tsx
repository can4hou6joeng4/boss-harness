import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { ModalSurface } from "./ModalSurface";
import { IconSearch, IconChat, IconChevronRight, IconClose } from "./Icons";
import type { ProjectFolder, SessionItem } from "../data/mockData";
import { sessionRows } from "../data/sessionRows";
import { useLocalNow } from "../data/useLocalNow";
import { buildSearchOptions, searchHitFocus, searchRoleLabel, type SearchOption } from "../data/searchOptions";
import { searchEmptyCopy, searchStatusText, MESSAGE_SEARCH_MIN_LENGTH, MESSAGE_SEARCH_MAX_LENGTH, type MessageSearchState } from "../data/searchStatus";
import { splitKernelQueryHighlight, splitQueryHighlight } from "../data/findHighlight";
import { visibleThreadSearchHits, liveMessageSearchState, type MessageSearchSettlement, type ThreadSearchBatch } from "../data/messageSearch";
import { searchThreadMessages } from "../data/harnessBridge";
import { threadSearchResultOf } from "../data/threadSearchResult";
import { clearRecentSearches, readRecentSearches, rememberRecentSearch, removeRecentSearch, restoreRecentSearches, RECENT_SEARCH_MIN_LENGTH } from "../data/recentSearches";
import { effectiveIncludeArchived, hiddenArchivedHint, readIncludeArchived, rememberIncludeArchived } from "../data/searchPreferences";
import { findSeedFromSelection, isEditableTarget } from "../data/findSeed";
import { formatRelativeTime, codePointLength } from "@boss-harness/shared";
import "../styles/search-dialog.css";

/** 与 `thread/search` 的上限及「仅显示部分结果」的说明一致：内核最多返回 50 条。 */
const MESSAGE_SEARCH_LIMIT = 50;

/**
 * 用 `mark` 标出关键词；无命中时原样输出。
 * 标题与项目名按空白拆分关键词、与会话过滤共用整串 NFKC 小写归一化；消息片段来自内核搜索，
 * 用内核 casefold 归一化。项目名同样参与过滤，必须一并标注，否则命中的结果行看不出原因。
 */
function Highlighted({ text, query, kernel = false }: { text: string; query: string; kernel?: boolean }) {
  const segments = kernel ? splitKernelQueryHighlight(text, query) : splitQueryHighlight(text, query);
  return <>{segments.map((segment, index) => segment.match
    ? <mark className="search-match" key={index}>{segment.text}</mark>
    : segment.text)}</>;
}

export function SearchDialog({ folders, onSelect, onClose, searchMessages = false, searchArchived = false, onOpenMessage }: {
  folders: ProjectFolder[];
  onSelect: (session: SessionItem) => void;
  onClose: () => void;
  /** 内核声明 threadSearch 能力时为真；否则只按标题与项目搜索。 */
  searchMessages?: boolean;
  /** 内核声明 threadSearchArchived 能力时为真；为假时不发送 includeArchived。 */
  searchArchived?: boolean;
  /** 打开会话并定位到命中的消息；缺省时退回只打开会话。工具命中传入展开工具块的意图，查询词用于目标消息内的关键词高亮；
   * `offBranch` 表示该命中已确认在被放弃的分支上，会话区定位失败时据此说明原因。 */
  onOpenMessage?: (session: SessionItem, itemId: string, revealToolBlock: boolean, query: string, offBranch?: boolean) => void;
}) {
  const now = useLocalNow();
  // 与聊天内查找一致：打开时沿用适合作为关键词的选中文本，单行、非空白且不超过 120 个字符。
  const [query, setQuery] = useState(() => findSeedFromSelection(
    typeof window === "undefined" ? null : window.getSelection()?.toString(),
    { editable: typeof document === "undefined" ? false : isEditableTarget(document.activeElement) },
  ) ?? "");
  // 显式选择绑定结果标识，异步消息命中插入前方时仍打开原对象；未选择时默认首项。
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [hitBatch, setHitBatch] = useState<ThreadSearchBatch | null>(null);
  const [messageState, setMessageState] = useState<MessageSearchState>("idle");
  // 最近一次请求完成（成功或失败）时的输入；不等同于当前输入，用于避免把旧状态当成当前结论。
  const [settled, setSettled] = useState<MessageSearchSettlement | null>(null);
  const [recent, setRecent] = useState<string[]>(readRecentSearches);
  // 最近一次逐条移除或一键清除的快照：撤销按原顺序恢复，并回到原位置的移除按钮；关闭弹窗即丢弃。
  const [recentUndo, setRecentUndo] = useState<{ terms: string[]; message: string; focusIndex: number } | null>(null);
  const [includeArchived, setIncludeArchived] = useState(readIncludeArchived);
  // 切换归档范围时同步写回本地偏好，选中项交给默认首项重新计算。
  const updateIncludeArchived = (include: boolean) => {
    setIncludeArchived(include);
    rememberIncludeArchived(include);
    setSelectedKey(null);
  };
  // 开关只在能力存在时显示；隐藏时本地记录不参与搜索范围，能力恢复后仍按原勾选恢复。
  const includeArchivedScope = effectiveIncludeArchived(searchArchived, includeArchived);
  // 开关关闭时统计被排除的归档聊天：查询非空用于状态行提示，空查询用于空态说明。
  const hiddenArchivedCount = !includeArchivedScope
    ? sessionRows(folders, query, { includeArchived: true }).filter(row => row.session.archived === true).length
    : 0;
  const archivedHint = searchArchived && query.trim() ? hiddenArchivedHint(hiddenArchivedCount) : null;
  const rows = sessionRows(folders, query, { includeArchived: includeArchivedScope });
  const allRows = sessionRows(folders, "", { includeArchived: includeArchivedScope });
  const rowsById = new Map(allRows.map(row => [row.session.id, row]));
  const availableThreadIds = new Set(allRows.map(row => row.session.id));
  const { matches: hits, truncated: hitsTruncated } = searchMessages
    ? visibleThreadSearchHits(hitBatch, query, includeArchivedScope, availableThreadIds)
    : { matches: [], truncated: false };
  // 输入或归档范围变化后，旧批次立即失效；在新请求完成前按检索中呈现，不给出「没有命中」的结论。
  const shownMessageState = liveMessageSearchState(messageState, query, includeArchivedScope, settled, searchMessages);
  const options = buildSearchOptions(rows, hits, rowsById);
  const messageOptions = options.filter((option): option is Extract<SearchOption, { kind: "message" }> => option.kind === "message");
  const sessionOptions = options.filter((option): option is Extract<SearchOption, { kind: "session" }> => option.kind === "session");
  // 空态实际渲染时才分配 id 并进入描述，避免未渲染时留下悬空引用。
  const emptyVisible = !sessionOptions.length && !messageOptions.length && shownMessageState !== "loading";
  // 状态行与空态必须与实际完成的搜索范围一致：消息搜索失败或未启用时不能宣称消息没有命中。
  const empty = searchEmptyCopy(query, shownMessageState, searchMessages, hiddenArchivedCount, searchArchived);
  // 归档专属空态是唯一解释「为什么没有结果」的地方；普通空态继续由状态行播报。
  const archivedEmpty = emptyVisible && hiddenArchivedCount > 0 && (!query.trim() || !searchArchived);
  const status = searchStatusText(query, rows.length, messageOptions.length, shownMessageState, hitsTruncated);
  const inputRef = useRef<HTMLInputElement>(null), resultsRef = useRef<HTMLDivElement>(null);
  const recentRef = useRef<HTMLDivElement>(null);
  // 移除后要接住焦点：先记下目标序号，等列表更新后落到下一项，删空时回到搜索框。
  const pendingRecentFocus = useRef<number | null>(null);
  const listId = useId(), statusId = useId(), hintId = useId(), emptyId = useId();
  const selected = Math.max(0, options.findIndex(option => option.key === selectedKey));
  useLayoutEffect(() => {
    resultsRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [selected, options[selected]?.key]);
  useLayoutEffect(() => {
    const index = pendingRecentFocus.current;
    if (index === null) return;
    pendingRecentFocus.current = null;
    const buttons = recentRef.current?.querySelectorAll<HTMLButtonElement>(".search-recent-remove");
    const target = buttons?.length ? buttons[Math.min(index, buttons.length - 1)] : null;
    if (target) target.focus(); else inputRef.current?.focus();
  }, [recent]);
  useEffect(() => {
    const needle = query.trim();
    if (!searchMessages || codePointLength(needle) < MESSAGE_SEARCH_MIN_LENGTH) {
      setHitBatch(null); setMessageState("idle"); setSettled(null);
      return;
    }
    // 超过内核与主进程校验的上限时不发必然失败的请求；标题搜索仍按当前输入工作。
    if (codePointLength(needle) > MESSAGE_SEARCH_MAX_LENGTH) {
      setHitBatch(null); setSettled(null); setMessageState("tooLong");
      return;
    }
    let cancelled = false;
    setMessageState("loading");
    const timer = window.setTimeout(() => {
      void searchThreadMessages(needle, MESSAGE_SEARCH_LIMIT, includeArchivedScope).then(result => {
        if (cancelled) return;
        // 响应形状不可信：逐项校验命中的标识、角色与片段，畸形条目整体拒绝，不带进渲染期。
        const parsed = threadSearchResultOf(result);
        if (!parsed) {
          setHitBatch(null); setSettled({ query: needle, includeArchived: includeArchivedScope }); setMessageState("error");
          return;
        }
        setHitBatch({ query: needle, includeArchived: includeArchivedScope, matches: parsed.matches, truncated: parsed.truncated });
        setSettled({ query: needle, includeArchived: includeArchivedScope });
        setMessageState("ready");
      }).catch(() => {
        if (cancelled) return;
        setHitBatch(null); setSettled({ query: needle, includeArchived: includeArchivedScope }); setMessageState("error");
      });
    }, 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [query, searchMessages, includeArchivedScope]);
  const openOption = (option: SearchOption | undefined) => {
    if (!option) return;
    if (codePointLength(query.trim()) >= RECENT_SEARCH_MIN_LENGTH) setRecent(rememberRecentSearch(query));
    if (option.kind === "session") { onSelect(option.row.session); onClose(); return; }
    if (onOpenMessage) {
      const focus = searchHitFocus(option.hit, query);
      onOpenMessage(option.row.session, focus.itemId, focus.revealToolBlock, focus.query, option.hit.onBranch === false);
      onClose();
    } else { onSelect(option.row.session); onClose(); }
  };
  const move = (delta: number) => {
    const next = options.length ? options[(selected + delta + options.length) % options.length] : undefined;
    setSelectedKey(next?.key ?? null);
  };
  const undoRecentChange = (): void => {
    if (!recentUndo) return;
    pendingRecentFocus.current = recentUndo.focusIndex;
    setRecent(restoreRecentSearches(recentUndo.terms));
    setRecentUndo(null);
  };
  const optionProps = (option: SearchOption) => {
    const current = options.findIndex(entry => entry.key === option.key);
    return {
      role: "option" as const, tabIndex: -1, id: `${listId}-${current}`, "aria-selected": current === selected,
      className: `search-result${current === selected ? " highlighted" : ""}${option.kind === "message" ? " search-message-hit" : ""}`,
      onPointerMove: (event: React.PointerEvent) => { if (event.pointerType === "mouse" && (event.movementX || event.movementY)) setSelectedKey(option.key); },
      onClick: () => openOption(option),
    };
  };
  return <ModalSurface title="搜索聊天" onClose={onClose} className="search-dialog search-dialog-surface">
    <div className="search-field"><IconSearch size={19} /><input ref={inputRef} role="combobox" aria-label="搜索聊天和项目" aria-autocomplete="list" aria-expanded="true" aria-controls={listId} aria-describedby={archivedHint ? `${statusId} ${hintId}` : archivedEmpty ? `${statusId} ${emptyId}` : statusId} aria-activedescendant={options.length ? `${listId}-${selected}` : undefined} autoComplete="off" placeholder="搜索聊天和项目…" value={query} onChange={event => { setQuery(event.target.value); setSelectedKey(null); }} onKeyDown={event => {
      if (event.nativeEvent.isComposing || event.keyCode === 229 || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "ArrowDown") { event.preventDefault(); move(1); }
      if (event.key === "ArrowUp") { event.preventDefault(); move(-1); }
      if (event.key === "Enter" && options[selected]) { event.preventDefault(); event.stopPropagation(); openOption(options[selected]); }
    }} />{query && <button type="button" className="search-clear" aria-label="清除搜索" onClick={() => { setQuery(""); setSelectedKey(null); inputRef.current?.focus(); }}><IconClose size={15} /></button>}</div>
    <div className="search-results" ref={resultsRef}>
      <p id={statusId} role="status">{status}</p>
      {archivedHint && <span className="search-archived-hint" id={hintId} role="status">{archivedHint}</span>}
      {!query.trim() && recent.length > 0 && <div className="search-recent" role="group" aria-label="最近搜索" ref={recentRef}>
        <span className="search-recent-label">最近搜索</span>
        {recent.map((term, index) => <span className="search-recent-item" key={term}>
          <button type="button" className="search-recent-chip" title={term} onClick={() => { setQuery(term); setSelectedKey(null); inputRef.current?.focus(); }}>{term}</button>
          <button type="button" className="search-recent-remove" aria-label={`从最近搜索中移除「${term}」`} title="从最近搜索中移除" onClick={() => { setRecentUndo({ terms: recent, message: `已移除「${term}」`, focusIndex: index }); pendingRecentFocus.current = index; setRecent(removeRecentSearch(term)); }}><IconClose size={11} /></button>
        </span>)}
        <button type="button" className="search-recent-clear" aria-label="清除最近搜索" onClick={() => { setRecentUndo({ terms: recent, message: "已清除最近搜索", focusIndex: 0 }); pendingRecentFocus.current = 0; clearRecentSearches(); setRecent([]); }}>清除</button>
      </div>}
      {!query.trim() && recentUndo && <div className="search-recent-undo">
        <span role="status">{recentUndo.message}</span>
        <button type="button" className="search-recent-undo-action" onClick={undoRecentChange}>撤销</button>
      </div>}
      <div id={listId} role="listbox" aria-label="聊天与消息搜索结果">
        {codePointLength(query.trim()) >= MESSAGE_SEARCH_MIN_LENGTH && searchMessages && <>
          <p className="search-message-heading" role="presentation">{shownMessageState === "loading" ? "正在搜索消息…"
            : shownMessageState === "tooLong" ? `搜索词超过 ${MESSAGE_SEARCH_MAX_LENGTH} 字符，未搜索消息`
            : shownMessageState === "error" ? "消息搜索失败，可继续按标题查找"
            : messageOptions.length ? <>{`消息命中`}{hitsTruncated && <span className="search-truncated" title="搜索有界：最多 100 个会话、50 条消息，较早或过多的命中不会全部返回；也可能有会话未能读取">仅显示部分结果</span>}</>
            : <>{`没有匹配的消息`}{hitsTruncated && <span className="search-truncated" title="搜索有界：部分会话未能读取或未扫描，可能仍有消息命中">消息搜索不完整</span>}</>}</p>
          {messageOptions.map(option => {
            const { hit, row } = option;
            return <button type="button" key={option.key} title={hit.snippet} {...optionProps(option)}>
              <IconChat size={17} /><span><strong><Highlighted text={row.session.title} query={query} /></strong><small>{row.session.archived === true ? "已归档 · " : ""}<Highlighted text={row.project} query={query} /> · {searchRoleLabel(hit.role)}{hit.onBranch === false && <b className="search-branch-badge" title="该消息位于被放弃的分支上：跨会话搜索覆盖完整日志，当前分支的会话视图不显示它；打开后切换到该分支才能定位。">其他分支</b>} · <Highlighted text={hit.snippet} query={query} kernel /></small></span><IconChevronRight size={13} />
            </button>;
          })}
        </>}
        {sessionOptions.map(option => {
          const { row } = option;
          return <button type="button" key={option.key} {...optionProps(option)}><IconChat size={17} /><span><strong><Highlighted text={row.session.title} query={query} /></strong><small>{row.session.archived === true ? "已归档 · " : ""}<Highlighted text={row.project} query={query} /> · {row.session.updatedAt ? formatRelativeTime(row.session.updatedAt, now) : row.session.timeAgo}</small></span><IconChevronRight size={13} /></button>;
        })}
      </div>
      {emptyVisible && <div className="search-empty" id={emptyId} role={archivedEmpty ? "status" : undefined}><IconSearch size={28} /><strong>{hitsTruncated && shownMessageState === "ready" ? "消息搜索不完整" : empty.title}</strong><span>{hitsTruncated && shownMessageState === "ready" ? "部分会话未能读取或未扫描，可能仍有消息命中；可按标题查找或稍后重试。" : empty.hint}</span></div>}
    </div><div className="search-footer">{searchArchived && <label className="search-archived-toggle" title="同时搜索已归档会话；归档不会删除消息"><input type="checkbox" checked={includeArchived} onChange={event => updateIncludeArchived(event.target.checked)} />含已归档</label>}<span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>↵</kbd> 打开</span><span><kbd>esc</kbd> 关闭</span></div>
  </ModalSurface>;
}
