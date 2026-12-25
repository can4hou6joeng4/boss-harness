import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import type { SkillDescriptor, SkillProblem, SkillReadResponse } from "@boss-harness/protocol";
import { harnessErrorText, readSkill, type SkillCatalogState } from "../data/harnessBridge";
import type { WorkspaceSkillDialog } from "./WorkspaceSkillDialogs";
import { IconChevronRight, IconClose, IconSearch, IconSparkles } from "./Icons";
import { filterSkillProblems, filterSkills } from "../data/skillFilter";
import { resolveSkillFocus } from "../data/skillFocus";
import { skillReadOf, skillSourceOf, skillSourceSummary } from "../data/skillCatalog";
import { skillSelectionSurvives, visibleSkillDetail } from "../data/skillDetail";
import { skillFocusAfterDelete } from "../data/skillFocusAfterDelete";
import { shouldFocusCreatedSkill } from "../data/skillFocusAfterCreate";
import { shouldFocusSavedSkill } from "../data/skillFocusAfterSave";
import { shouldFocusReloadedSkill } from "../data/skillFocusAfterReload";
import { shouldFocusRefreshedSkill } from "../data/skillFocusAfterRefresh";
import "../styles/workspace-skills.css";

export interface WorkspaceSkillsProps {
  skills: SkillDescriptor[];
  state: SkillCatalogState;
  error?: string;
  /** 内核声明 skillsRead 时才请求正文；否则只展示目录里的名称与描述。 */
  readable: boolean;
  /** 当前生效的技能目录；旧内核不返回时为 null。 */
  root: string | null;
  /** 用户级只读技能目录的绝对路径；内核未读取该目录时为 null。 */
  userRoot?: string | null;
  /** 内核声明 skillsCreate 时才显示新建入口。 */
  creatable: boolean;
  /** 内核声明 skillsWrite 时才显示编辑入口。 */
  writable: boolean;
  /** 内核声明 skillsDelete 时才显示删除入口。 */
  deletable: boolean;
  /** 目录里无法安全读取的 SKILL.md；旧内核不返回时为空。 */
  problems: SkillProblem[];
  /** 可加载技能超过展示上限，清单只含字典序前若干项；旧内核视为完整。 */
  skillsTruncated?: boolean;
  /** 未加载项超过展示上限，清单只含前若干条；旧内核视为完整。 */
  problemsTruncated?: boolean;
  /** 目录数量超过有界枚举上限，仍有目录未被检查；旧内核视为完整。 */
  candidatesTruncated?: boolean;
  /** 把技能预选进新会话草稿；不会自动发送。 */
  onUseSkill: (skillId: string) => void;
  preview: boolean;
  onRefresh: () => void;
  /** 技能管理弹窗由外层持有，不随页面导航卸载。 */
  onOpenDialog: (dialog: WorkspaceSkillDialog) => void;
  mutationNotice: string;
  /** 已完成的技能操作代数；即使目录摘要未更新也要显式重读正文。 */
  mutationRevision: number;
  /** 从对话里的回合技能标签跳转进来时，目录就绪后选中该技能。 */
  focusSkillId?: string | null;
  /** 聚焦已完成或确认无法完成；上层据此清除一次性跳转意图。 */
  onFocusSkill?: () => void;
  /** 删除成功回执；token 标识一次删除，便于目录刷新移除该技能后恢复焦点。 */
  deletedSkill?: { id: string; token: number } | null;
  /** 新建成功回执；token 标识一次新建，便于目录刷新出现该技能后选中并聚焦。 */
  createdSkill?: { id: string; token: number } | null;
  /** 保存成功回执；token 标识一次保存，便于正文重读完成后把焦点交回编辑入口。 */
  savedSkill?: { id: string; token: number } | null;
}

const byteText = (value: number) => `${formatCount(value)} 字节`;

/**
 * 「技能与工具」页的工作区技能列表、正文与新建 / 编辑 / 删除入口。正文来自 SKILL.md，
 * 选择后才作为上下文注入；这里不提供执行入口。
 */
export function WorkspaceSkills(props: WorkspaceSkillsProps) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<SkillReadResponse | null>(null);
  const [detailError, setDetailError] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);
  const [reload, setReload] = useState(0);
  /** 目录刷新后判断已读正文是否已经是最新快照，避免为同一份内容重复读取、闪回加载态。 */
  const detailRef = useRef<SkillReadResponse | null>(null);
  /** 区分显式重读与目录摘要同步；按钮或保存触发的 reload 不能被快照复用跳过。 */
  const detailRequestRef = useRef<{ id: string; reload: number; revision: number } | null>(null);
  const [notice, setNotice] = useState("");
  const listRef = useRef<HTMLDivElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  /** 删除回执先记录删除前顺序，等目录刷新真正移除该技能后再结算焦点。 */
  const deleteFocus = useRef<{ id: string; order: string[]; token: number } | null>(null);
  const lastDeleteToken = useRef(0);
  /** 新建回执等目录刷新出现该技能后选中，并在下一次渲染聚焦新条目。 */
  const [createdFocus, setCreatedFocus] = useState<string | null>(null);
  // 挂载时已有的回执视为已消费：离开技能页再回来不补做一次用户未请求的聚焦。
  const lastCreateToken = useRef(props.createdSkill?.token ?? 0);
  /** 保存回执等正文重读完成、编辑入口重新出现后再把焦点交回该入口。 */
  const saveFocus = useRef<{ id: string } | null>(null);
  // 挂载时已有的回执视为已消费：离开技能页再回来不补做一次用户未请求的聚焦。
  const lastSaveToken = useRef(props.savedSkill?.token ?? 0);
  /** 手动重新读取回执：按钮读取期间被禁用，读取完成、按钮恢复后把焦点交回该按钮。 */
  const reloadFocus = useRef<{ id: string; reload: number } | null>(null);
  /** 手动刷新目录回执：刷新期间按钮被禁用，目录回到终态后把焦点交回该按钮。 */
  const refreshFocus = useRef<{ phase: "wait" | "loading" } | null>(null);
  const openDialog = (dialog: WorkspaceSkillDialog) => { setNotice(""); props.onOpenDialog(dialog); };
  const [query, setQuery] = useState("");
  const filtering = query.trim().length > 0;
  const filteredSkills = filterSkills(props.skills, query);
  const filteredProblems = filterSkillProblems(props.problems, query);
  const selected = filteredSkills.find(skill => skill.id === selectedId) ?? null;
  // 目录里该技能的摘要；变化说明文件已被外部修改，已读正文需要重取。
  const selectedDigest = props.skills.find(skill => skill.id === selectedId)?.digest ?? "";
  const selectedOrigin = selected
    ? `${skillSourceOf(selected)}:${(selected.overrides ?? []).join(",")}` : "";
  // 切换选中项后旧的正文快照会保留到 effect 执行；详情区只认属于当前选中技能的正文。
  const shownDetail = visibleSkillDetail(selected, detail);
  const detailSkill = shownDetail ?? selected;
  const detailSource = detailSkill === null ? null : skillSourceOf(detailSkill);
  const detailOverrides = detailSkill?.overrides ?? [];
  const workspaceEditable = detailSource === "workspace";
  detailRef.current = detail;
  useEffect(() => {
    // 刷新期间目录仍是上一次结果，不能据此清空选中项；等读取进入终态再判断。
    if (selectedId && !skillSelectionSurvives(props.state === "loading", props.skills, selectedId)) {
      setSelectedId(null); setDetail(null); setDetailError("");
    }
  }, [props.skills, props.state, selectedId]);
  useLayoutEffect(() => {
    const mutation = props.deletedSkill;
    if (mutation && mutation.token !== lastDeleteToken.current) {
      lastDeleteToken.current = mutation.token;
      // 删除回执到达时目录通常还没刷新；先记录删除前顺序。技能已经不在列表时
      // （例如返回技能页后重新挂载）不再接管，避免把焦点从页面入口抢到首行。
      if (props.skills.some(skill => skill.id === mutation.id)) {
        deleteFocus.current = { id: mutation.id, order: props.skills.map(skill => skill.id), token: mutation.token };
      }
    }
    const pending = deleteFocus.current;
    if (!pending || props.skills.some(skill => skill.id === pending.id)) return;
    deleteFocus.current = null;
    const active = document.activeElement;
    const inDetail = active instanceof HTMLElement && active.closest(".workspace-skill-detail") !== null;
    // 详情区按钮被移除或焦点已在页面根部时继续结算；用户已把焦点移到别处时不抢占。
    if (active !== null && active !== document.body && active.isConnected && !inDetail) return;
    const buttons = [...(listRef.current?.querySelectorAll<HTMLButtonElement>("[data-skill-id]") ?? [])];
    const ids = buttons.map(button => button.dataset.skillId ?? "").filter(Boolean);
    const target = skillFocusAfterDelete(pending.order, ids, pending.id);
    if (target) {
      buttons.find(button => button.dataset.skillId === target)?.focus();
      return;
    }
    // 没有其它技能：回到工具栏第一个仍可用的按钮，列表整体卸载时不强行设置。
    sectionRef.current?.querySelector<HTMLButtonElement>(".workspace-skill-tools button:not(:disabled)")?.focus();
  }, [props.deletedSkill, props.skills]);
  useLayoutEffect(() => {
    const mutation = props.createdSkill;
    if (!mutation || mutation.token === lastCreateToken.current) return;
    // 目录刷新尚未包含新技能：保留回执，等列表更新后再结算。
    if (!props.skills.some(skill => skill.id === mutation.id)) return;
    lastCreateToken.current = mutation.token;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.skillCreate !== undefined;
    // 弹窗关闭后焦点回到「新建技能…」或页面根部时接管；用户已移到筛选框、其它条目或导航时不抢占。
    if (!shouldFocusCreatedSkill(true, onTrigger, active === null || active === document.body)) return;
    setSelectedId(mutation.id);
    setReload(0);
    setQuery("");
    setNotice("");
    setCreatedFocus(mutation.id);
  }, [props.createdSkill, props.skills]);
  useLayoutEffect(() => {
    const created = createdFocus;
    if (!created) return;
    setCreatedFocus(null);
    listRef.current?.querySelector<HTMLButtonElement>(`[data-skill-id="${created}"]`)?.focus();
  }, [createdFocus, props.skills, query]);
  useLayoutEffect(() => {
    const mutation = props.savedSkill;
    if (mutation && mutation.token !== lastSaveToken.current) {
      lastSaveToken.current = mutation.token;
      saveFocus.current = { id: mutation.id };
    }
    const pending = saveFocus.current;
    if (!pending) return;
    // 用户已切换选中项或正文读取失败：不再把焦点拉回原技能的编辑入口。
    if (selectedId !== pending.id || detailError) { saveFocus.current = null; return; }
    // 正文重读尚未完成（旧快照、加载态或目录摘要同步中）：等下一次渲染再结算。
    const request = detailRequestRef.current;
    if (detailLoading || !shownDetail || shownDetail.id !== pending.id
      || !request || request.id !== pending.id || request.revision !== props.mutationRevision) return;
    saveFocus.current = null;
    const active = document.activeElement;
    const onEditTrigger = active instanceof HTMLElement && active.dataset.skillEdit !== undefined;
    const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-edit]") ?? null;
    // 弹窗关闭后焦点退回页面根部或仍在编辑入口时接管；用户已移到删除入口、其它条目或导航时不抢占。
    if (!shouldFocusSavedSkill(button !== null, active === null || active === document.body, onEditTrigger)) return;
    button?.focus();
  }, [props.savedSkill, props.mutationRevision, selectedId, shownDetail, detailLoading, detailError]);
  useLayoutEffect(() => {
    const pending = reloadFocus.current;
    if (!pending) return;
    // 用户已切换选中项：新的正文读取与本次重新读取无关，不再拉回旧按钮。
    if (selectedId !== pending.id) { reloadFocus.current = null; return; }
    // 本次重新读取尚未完成：等加载态结束、请求代数对上后再结算。
    const request = detailRequestRef.current;
    if (detailLoading || !request || request.id !== pending.id || request.reload !== pending.reload) return;
    reloadFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.skillReload !== undefined;
    const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-reload]") ?? null;
    // 读取完成或失败后按钮仍在：焦点退回页面根部或仍在该按钮时接管；用户已移到别处时不抢占。
    if (!shouldFocusReloadedSkill(button !== null, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [reload, selectedId, detailLoading, detailError, shownDetail]);
  useLayoutEffect(() => {
    const pending = refreshFocus.current;
    if (!pending) return;
    // 目录已经进入读取：记下阶段，等它回到终态再结算。
    if (props.state === "loading") { refreshFocus.current = { phase: "loading" }; return; }
    // 刷新还没有开始（目录仍显示点击前的结果）：不能在此之前交还焦点。
    if (pending.phase !== "loading") return;
    refreshFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.skillRefresh !== undefined;
    const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-refresh]") ?? null;
    // 目录回到终态后按钮仍在：焦点退回页面根部或仍在该按钮时接管；用户已移到别处时不抢占。
    if (!shouldFocusRefreshedSkill(button !== null, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [props.state]);
  const appliedFocus = useRef<string | null>(null);
  useEffect(() => {
    if (!props.focusSkillId) { appliedFocus.current = null; return; }
    if (appliedFocus.current === props.focusSkillId) return;
    const focus = resolveSkillFocus(props.focusSkillId, props.skills, props.state);
    if (!focus.done) return;
    appliedFocus.current = props.focusSkillId;
    if (focus.selectedId) {
      setSelectedId(focus.selectedId); setReload(0); setQuery(""); setNotice("");
    } else {
      setNotice(`技能 ${props.focusSkillId} 已不在当前技能目录；可能已被删除或重命名。`);
    }
    props.onFocusSkill?.();
  }, [props.focusSkillId, props.skills, props.state, props.onFocusSkill]);
  useEffect(() => {
    const previousRequest = detailRequestRef.current;
    detailRequestRef.current = selectedId && props.readable ? { id: selectedId, reload, revision: props.mutationRevision } : null;
    // 只有目录同步才复用已读快照；显式重读与操作完成必须访问文件，即使目录摘要还没更新。
    // 决定复用前不能清空 detail，否则会连正文与编辑 / 删除入口一起移除。
    const current = detailRef.current;
    const currentOrigin = current
      ? `${skillSourceOf(current)}:${(current.overrides ?? []).join(",")}` : "";
    if (props.readable && previousRequest?.id === selectedId && previousRequest.reload === reload
      && previousRequest.revision === props.mutationRevision
      && current?.id === selectedId && current.digest === selectedDigest
      && currentOrigin === selectedOrigin) return;
    setDetail(null); setDetailError("");
    if (!selectedId || !props.readable) { setDetailLoading(false); return; }
    let active = true;
    setDetailLoading(true);
    readSkill(selectedId).then(value => {
      if (!active) return;
      // 内核返回的正文是展示的唯一依据；基础字段、归属与上限必须同时成立，
      // 否则 NaN 字节数、非法上限或错配正文会静默进入详情区。
      const parsed = skillReadOf(value, selectedId);
      if (!parsed) {
        setDetailError("内核返回的技能正文无法识别。");
        return;
      }
      setDetail(parsed);
    }).catch(cause => { if (active) setDetailError(`读取技能正文失败：${harnessErrorText(cause)}`); })
      .finally(() => { if (active) setDetailLoading(false); });
    return () => { active = false; };
  }, [selectedId, props.readable, reload, selectedDigest, selectedOrigin, props.mutationRevision]);
  return <section aria-labelledby="workspace-skills-heading" ref={sectionRef} className="workspace-skills" data-skill-state={props.state}>
    <div className="page-section-head">
      <h2 className="page-section-title" id="workspace-skills-heading">技能 <span>{props.skills.length || (props.state === "ready" || props.state === "empty" ? 0 : "—")}{props.skillsTruncated ? "+" : ""}</span></h2>
      <span className="workspace-skill-tools">
        {props.creatable && <button type="button" className="subtle-button" data-skill-create onClick={() => openDialog({ kind: "create", root: props.root })} disabled={props.state === "unavailable"}>新建技能…</button>}
        <button type="button" className="subtle-button" data-skill-refresh onClick={() => { refreshFocus.current = { phase: "wait" }; props.onRefresh(); }} disabled={props.state === "loading" || props.state === "unavailable"}>{props.state === "loading" ? "正在读取…" : "刷新技能目录"}</button>
      </span>
    </div>
    {(notice || props.mutationNotice) && <p className="workspace-skill-source workspace-skill-notice" role="status">{notice || props.mutationNotice}</p>}
    {props.state === "loading" && props.skills.length === 0 && <div className="page-tool-empty workspace-skill-empty">正在读取技能目录…</div>}
    {props.state === "error" && <div className="page-tool-empty workspace-skill-empty">技能目录读取失败{props.error ? `：${props.error}` : ""}。这只表示读取没有完成，不代表没有技能。</div>}
    {props.state === "unavailable" && <div className="page-tool-empty workspace-skill-empty">{props.preview ? "浏览器预览未连接技能目录。启动桌面端后显示技能。" : "连接本地 Harness 后可读取技能目录。"}</div>}
    {props.state === "empty" && props.problems.length === 0 && <div className="page-tool-empty workspace-skill-empty">当前没有可加载的技能。可在工作区 <code>{props.root ?? ".boss-harness/skills"}/&lt;id&gt;/SKILL.md</code> 添加。</div>}
    {props.root && (props.state === "ready" || props.state === "empty") && <p className="workspace-skill-source workspace-skill-root">工作区技能目录：<code>{props.root}</code>{props.root === ".boss-cli/skills" ? "（旧目录；新建 .boss-harness/skills 并重启内核后将改用新目录）" : ""}；内置技能随内核分发，不在此目录。</p>}
    {props.userRoot && (props.state === "ready" || props.state === "empty") && <p className="workspace-skill-source workspace-skill-root">用户级技能目录：<code>{props.userRoot}</code>（只读；在工作区新建同名技能即可覆盖）。</p>}
    {(props.state === "ready" || props.state === "empty") && (props.skills.length > 0 || props.problems.length > 0) && <div className="page-search workspace-skill-search"><IconSearch size={16} /><input aria-label="筛选技能" placeholder="搜索技能名称、描述或未加载原因…" value={query} onChange={event => setQuery(event.target.value)} />{query && <button type="button" className="search-clear" aria-label="清除技能筛选" onClick={() => setQuery("")}><IconClose size={14} /></button>}</div>}
    {props.skillsTruncated && <p className="workspace-skill-source workspace-skill-truncation" role="status">可加载技能超过展示上限，以上只是字典序前 {props.skills.length} 个；其余技能不会出现在列表，也无法按 id 读取或选择。整理或移走部分技能后可刷新重试。</p>}
    {filtering && (props.state === "ready" || props.state === "empty") && <p className="workspace-skill-source workspace-skill-filter-count" role="status">匹配 {formatCount(filteredSkills.length)} / {formatCount(props.skills.length)} 个可加载技能{props.problems.length > 0 ? `，${formatCount(filteredProblems.length)} / ${formatCount(props.problems.length)} 个未加载项` : ""}。</p>}
    {filteredProblems.length > 0 && (props.state === "ready" || props.state === "empty") && <div className="workspace-skill-problems" role="status">
      <strong>{filtering ? `${formatCount(filteredProblems.length)} 个未加载项匹配筛选` : `${formatCount(props.problems.length)} 个技能未能加载`}</strong>
      <ul>{filteredProblems.slice(0, 5).map(problem => <li key={problem.id}><code>{problem.id}</code>：{problem.reason}</li>)}</ul>
      {filteredProblems.length > 5 && <p>另有 {filteredProblems.length - 5} 个未列出；修复后刷新目录即可。</p>}
      <p>这些技能不会出现在列表，也不会被注入。常见原因：文件缺失、改为符号链接、超过 64 KiB 或不是 UTF-8。</p>
    </div>}
    {(props.state === "ready" || props.state === "empty") && (props.problemsTruncated || props.candidatesTruncated) && <div className="workspace-skill-problems" role="status">
      {props.problemsTruncated && <p>未能加载的目录超过展示上限，清单只含前 {props.problems.length} 项。</p>}
      {props.candidatesTruncated && <p>技能目录数量超过内核枚举上限，可能还有目录未被检查；整理目录后可刷新重试。</p>}
    </div>}
    {filtering && filteredSkills.length === 0 && (props.state === "ready" || props.state === "empty") && <div className="page-tool-empty workspace-skill-empty">没有匹配的可加载技能{filteredProblems.length > 0 ? "；匹配的未加载项见上方。" : "。"}</div>}
    {filteredSkills.length > 0 && <div className="workspace-skill-layout">
      <div className="workspace-skill-list" ref={listRef}>
        {filteredSkills.map(skill => <button type="button" key={skill.id} data-skill-id={skill.id} aria-pressed={skill.id === selectedId} className={"workspace-skill-row" + (skill.id === selectedId ? " is-selected" : "")} onClick={() => { setSelectedId(skill.id); setReload(0); }}>
          <span className="skill-icon"><IconSparkles size={18} /></span>
          <span><strong>{skill.name}{skill.nameTruncated ? "…" : ""}</strong><small>{skill.id} · {byteText(skill.bytes)} · {skillSourceSummary(skill)}</small><p>{skill.description || "无描述"}{skill.descriptionTruncated ? "…" : ""}</p></span>
          <IconChevronRight size={14} />
        </button>)}
      </div>
      <div className="workspace-skill-detail" aria-live="polite">
        {!selected && <p className="page-empty-note">选择技能可查看它会向模型注入的正文。</p>}
        {selected && !props.readable && <><strong>{selected.name}{selected.nameTruncated ? "…" : ""}</strong><p className="workspace-skill-description">{selected.description || "无描述"}{selected.descriptionTruncated ? "…" : ""}</p><p className="page-empty-note">当前来源：{skillSourceSummary(selected)}。</p><p className="page-empty-note">当前内核未声明技能正文读取能力，无法在应用内查看内容；仍可在输入区选择该技能。</p></>}
        {selected && props.readable && <>
          <div className="page-section-head"><strong>{(detailSkill ?? selected).name}{(detailSkill ?? selected).nameTruncated ? "…" : ""}</strong><span className="workspace-skill-tools"><button type="button" className="subtle-button" data-skill-reload onClick={() => { const next = reload + 1; reloadFocus.current = { id: selectedId ?? "", reload: next }; setReload(next); }} disabled={detailLoading}>{detailLoading ? "正在读取…" : "重新读取"}</button>{props.writable && shownDetail && workspaceEditable && !detailLoading && <button type="button" className="subtle-button" data-skill-edit onClick={() => openDialog({ kind: "edit", root: props.root, skill: shownDetail })}>编辑技能…</button>}{props.deletable && shownDetail && workspaceEditable && !detailLoading && <button type="button" className="subtle-button danger-button" onClick={() => openDialog({ kind: "delete", root: props.root, skill: shownDetail })}>删除技能…</button>}</span></div>
          <small className="workspace-skill-meta">{selected.id} · {byteText(shownDetail?.bytes ?? selected.bytes)} · {skillSourceSummary(detailSkill ?? selected)} · 摘要 {(shownDetail?.digest ?? selected.digest).slice(0, 12)}…</small>
          <p className="page-empty-note">当前来源：{skillSourceSummary(detailSkill ?? selected)}。{detailSource === "user" ? "用户级技能来自用户技能目录，只读；在工作区新建同名技能即可覆盖它。" : detailSource === "builtin" ? "内置技能随内核分发，只读；在工作区与用户级新建同名技能即可覆盖它。" : detailOverrides.length > 0 ? "当前工作区技能覆盖了同名的低层只读版本；被覆盖版本仍保留，删除当前工作区技能后将恢复。" : props.writable && props.deletable ? "工作区技能可编辑或删除。" : props.writable ? "工作区技能可编辑。" : props.deletable ? "工作区技能可删除。" : "工作区技能当前只读。"}</p>
          <div className="workspace-skill-actions"><button type="button" className="solid-button" onClick={() => props.onUseSkill(selected.id)}>在新聊天中使用该技能</button><span className="workspace-skill-hint">只预选到新会话草稿，不会自动发送。</span></div>
          {detailLoading && <p className="page-empty-note">正在读取技能正文…</p>}
          {detailError && <p className="page-empty-note" role="alert">{detailError}</p>}
          {shownDetail && <pre className="workspace-skill-content">{shownDetail.content}</pre>}
          <p className="page-empty-note">最多 {formatCount(shownDetail?.limitBytes ?? 64 * 1024)} 字节；仍需在输入区选择后才会作为上下文注入，不改变工具权限。{props.writable && shownDetail && workspaceEditable ? "保存修改后下一回合生效。" : ""}</p>
        </>}
      </div>
    </div>}
  </section>;
}
