import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ContextEditReadResponse } from "@boss-harness/protocol";
import { codePointLength, formatCount } from "@boss-harness/shared";
import { harnessErrorText, isHarnessRpcRejection, readContextEdit, writeContextEdit } from "../data/harnessBridge";
import { contextEditOf } from "../data/contextEdit";
import { shouldFocusContextEditAction } from "../data/contextEditFocus";
import { CONTEXT_EDIT_MAX_TEXT_LENGTH, CONTEXT_EDIT_STALE_NOTICE, contextEditSubmitBlocked, contextEditTextTooLong } from "../data/contextEditState";
import { clearContextEditDraft, readContextEditDraft, writeContextEditDraft } from "../data/contextEditDrafts";
import { ModalSurface } from "./ModalSurface";
import "../styles/context-edit-dialog.css";
import "../styles/context-edit.css";

interface Props {
  threadId: string;
  itemId: string;
  title: string;
  /** 打开时固定的会话标题；背景会话切换不能改变编辑对象。 */
  threadTitle?: string;
  onClose: () => void;
  onChanged: (state: ContextEditReadResponse) => void;
}

type ContextEditTrigger = "restore" | "exclude" | "replace" | "reload";

export function ContextEditDialog({ threadId, itemId, title, threadTitle, onClose, onChanged }: Props) {
  const [record, setRecord] = useState<ContextEditReadResponse>();
  const [draft, setDraft] = useState("");
  // 最后一次有效读取 / 提交的正文独立保留；刷新失败或读取中都不会把草稿误当成已保存。
  const [baseline, setBaseline] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [uncertain, setUncertain] = useState(false);
  // 读取失败后 record 仍是上一次成功的快照；重新读取成功前不得把它当作当前状态。
  const [stale, setStale] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const mounted = useRef(true);
  const bodyRef = useRef<HTMLDivElement>(null);
  /** 提交 / 重新读取回执：按钮在写入或读取期间禁用，结束后（含失败）恢复时把焦点交回动作区。 */
  const actionFocus = useRef<{ trigger: ContextEditTrigger; phase: "wait" | "loading" } | null>(null);

  // 进入组件时取一次：意外卸载后重开时仍可从这里恢复未提交草稿。
  const restoredDraftRef = useRef<string | null>(readContextEditDraft(threadId, itemId));
  const draftRef = useRef(draft); draftRef.current = draft;
  const baselineRef = useRef(baseline); baselineRef.current = baseline;

  const refresh = useCallback(async () => {
    const keepDraft = draftRef.current !== baselineRef.current;
    const restored = restoredDraftRef.current;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const next = contextEditOf(await readContextEdit(threadId, itemId), { threadId, itemId });
      // 读取中仍可显式关闭；旧窗口的迟到快照不能回退外层已经更新的消息标记。
      if (!mounted.current) return;
      const current = next.currentText ?? next.originalText;
      setRecord(next);
      setBaseline(current);
      // 重新读取只更新权威快照，仍在编辑的替换文本不能被静默覆盖。
      if (keepDraft) {
        setNotice("已重新读取内核中的当前文本；你的未保存修改已保留。");
        setConfirmClose(false);
      } else if (restored !== null && restored !== current) {
        // 意外卸载前未提交的草稿：恢复正文并说明它仍未写入内核。
        setDraft(restored);
        setNotice("已恢复上次未保存的替换文本；它尚未提交。");
      } else {
        setDraft(current);
      }
      restoredDraftRef.current = null;
      setUncertain(false);
      setStale(false);
      onChanged(next);
    } catch (cause) {
      if (!mounted.current) return;
      setStale(true);
      setError(`读取会话上下文失败：${harnessErrorText(cause)}`);
    } finally {
      if (mounted.current) setLoading(false);
    }
  }, [itemId, onChanged, threadId]);

  useEffect(() => {
    mounted.current = true;
    void refresh();
    return () => { mounted.current = false; };
  }, [refresh]);

  // 结算提交 / 重新读取回执：等按钮真正进入禁用态，再在恢复后把焦点交回动作区。
  // 触发按钮因状态变化不可用时交给动作区第一个可用按钮；用户已把焦点移到
  // 别处时不抢占。
  useLayoutEffect(() => {
    const pending = actionFocus.current;
    if (!pending) return;
    if (saving || loading) {
      actionFocus.current = { trigger: pending.trigger, phase: "loading" };
      return;
    }
    if (pending.phase !== "loading") return;
    actionFocus.current = null;
    const root = bodyRef.current;
    if (!root) return;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement
      && (active.dataset.contextEditAction !== undefined || active.dataset.contextEditReload !== undefined);
    const buttons = [...root.querySelectorAll<HTMLButtonElement>("[data-context-edit-action], [data-context-edit-reload]")];
    const trigger = buttons.find(button => pending.trigger === "reload"
      ? button.dataset.contextEditReload !== undefined
      : button.dataset.contextEditAction === pending.trigger) ?? null;
    const fallback = buttons.find(button => !button.disabled) ?? null;
    const target = trigger !== null && !trigger.disabled ? trigger : fallback;
    if (!shouldFocusContextEditAction(target !== null, active === null || active === document.body, onTrigger)) return;
    target?.focus();
  }, [loading, saving]);

  // 未保存的正文按「会话 + 消息」保留，意外卸载后重开仍能恢复。
  // 读取完成前没有权威基线，不判定脏；提交成功或确认丢弃后由这里清除。
  useEffect(() => {
    if (loading || !record) return;
    if (draft !== baseline) writeContextEditDraft(threadId, itemId, draft);
    else clearContextEditDraft(threadId, itemId);
  }, [baseline, draft, itemId, loading, record, threadId]);

  const apply = async (replacementText: string | null, trigger: ContextEditTrigger) => {
    if (!record || saving || stale || !record.canEdit) return;
    // 主进程会拒绝超限的替换文本；在这里先给出可理解的原因，避免落入「结果未确认」。
    if (contextEditTextTooLong(replacementText)) {
      setError(`替换文本超过 ${formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符上限，未提交。`);
      return;
    }
    actionFocus.current = { trigger, phase: "wait" };
    setSaving(true);
    setError("");
    setUncertain(false);
    let writeError: unknown;
    try {
      await writeContextEdit({ threadId, itemId, sourceDigest: record.sourceDigest, replacementText });
    } catch (cause) {
      writeError = cause;
    }

    // A lost RPC response can follow a durable append. Read the authoritative
    // state before reporting failure; never repeat the append automatically.
    try {
      const actual = contextEditOf(await readContextEdit(threadId, itemId), { threadId, itemId });
      const current = actual.currentText ?? actual.originalText;
      setRecord(actual);
      setStale(false);
      onChanged(actual);
      const expected = replacementText === null ? actual.excluded : !actual.excluded && actual.currentText === replacementText;
      if (expected) {
        setDraft(current);
        setBaseline(current);
        setError("");
        setUncertain(false);
      } else {
        // 回读显示编辑没有生效：基线换成权威文本，但保留用户仍在编辑的草稿，
        // 关闭前仍需确认，重试也仍使用这份正文；不自动重放写入。
        setBaseline(current);
        if (writeError) {
          if (isHarnessRpcRejection(writeError)) {
            // 内核明确拒绝说明记录没有追加；回执失败不能把它改写成「可能已生效」。
            setError(`内核未受理这次编辑，没有写入：${harnessErrorText(writeError)}。来源可能已变化；请核对当前内容后再决定是否重新提交。`);
            setUncertain(false);
          } else {
            setError("提交结果未确认。已重新读取当前上下文；请核对下方内容后再决定下一步。没有自动重试。");
            setUncertain(true);
          }
        } else {
          setError("会话来源已变化，编辑没有按预期生效。请核对当前内容后重新操作。");
        }
      }
      setNotice("");
    } catch (cause) {
      // 回读失败时界面仍保留提交前的 record；标记过期，禁止基于旧快照继续提交。
      setStale(true);
      if (!writeError) {
        setError(`提交后无法读取最新上下文（${harnessErrorText(cause)}），请稍后核对。`);
      } else if (isHarnessRpcRejection(writeError)) {
        // 明确拒绝与「可能已写入」必须分开：前者不需要重新核对日志，后者需要。
        setError(`内核未受理这次编辑，没有写入：${harnessErrorText(writeError)}。当前上下文暂时无法读取；重新读取成功前不会提交新的编辑。`);
        setUncertain(false);
      } else {
        setError("提交结果和当前状态都无法确认。请先刷新并核对，不要重复提交。");
        setUncertain(true);
      }
    } finally {
      setSaving(false);
    }
  };

  const excluded = record?.excluded ?? false;
  const changed = Boolean(record && !excluded && record.currentText !== record.originalText);
  const blocked = contextEditSubmitBlocked({ loading, saving, stale });
  // 未保存判定只看编辑器正文与最后一次有效基线；与「提交后当前是否已替换」无关。
  const dirty = draft !== baseline;
  // 与主进程 `context/edit` 一致按 Unicode 码点计数；HTML `maxLength` 不适用于此上限。
  const draftLength = codePointLength(draft);
  const draftTooLong = draftLength > CONTEXT_EDIT_MAX_TEXT_LENGTH;
  // 关闭按钮、Esc 与遮罩共享同一入口：有修改先提示，再次关闭才丢弃并清除草稿。
  const close = () => {
    if (saving) return;
    if (dirty && !confirmClose) { setConfirmClose(true); return; }
    if (dirty) clearContextEditDraft(threadId, itemId);
    onClose();
  };
  const updateDraft = (value: string) => { setDraft(value); setNotice(""); setConfirmClose(false); };

  return <ModalSurface title={title} onClose={close} closeDisabled={saving} className="context-edit-dialog context-edit-surface">
    <div className="context-edit-body" ref={bodyRef}>
      <p className="context-edit-note context-edit-owner">目标会话：<strong>{threadTitle || threadId}</strong> · <code>{threadId}</code>；消息 <code>{itemId}</code></p>
      <p className="context-edit-note">这里只调整未来模型请求中的上下文。原始会话记录和已发生的操作保持不变。</p>
      {loading && <p className="context-edit-status" role="status">正在读取消息与当前上下文…</p>}
      {record && <>
        <section className="context-edit-state" aria-label="当前模型上下文状态">
          <strong>{excluded ? "此消息已从后续模型上下文排除" : changed ? "后续模型请求使用替换文本" : "后续模型请求使用原始文本"}</strong>
          <span>{record.canEdit ? "可追加新的上下文编辑" : record.reason || "此消息当前不可编辑"}</span>
        </section>
        {record && stale && <p className="context-edit-warning" role="status">{CONTEXT_EDIT_STALE_NOTICE}</p>}
        <section className="context-edit-source">
          <h3>原始会话文本</h3>
          <pre>{record.originalText || "（空文本）"}</pre>
        </section>
        <section className="context-edit-source">
          <h3>当前送入模型的文本</h3>
          <pre>{excluded ? "（此消息不进入后续模型上下文）" : record.currentText || "（空文本）"}</pre>
        </section>
        {record.canEdit && <label className="context-edit-label" htmlFor="context-edit-draft">替换文本{dirty ? " · 未保存" : ""}
          <textarea id="context-edit-draft" rows={7} value={draft} onChange={event => updateDraft(event.target.value)} disabled={saving || loading} />
        </label>}
        {record.canEdit && <p className="context-edit-status">{formatCount(draftLength)} / {formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符</p>}
        {record.canEdit && draftTooLong && <p className="context-edit-warning" role="alert">替换文本超过 {formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符上限，无法提交；请精简后再试。</p>}
        {record.canEdit && dirty && <p className="context-edit-status" role="status">替换文本尚未提交；编辑只在你点击下方按钮后生效。</p>}
        {notice && <p className="context-edit-status" role="status">{notice}</p>}
        {record.reason && !record.canEdit && <p className="context-edit-warning" role="status">{record.reason}</p>}
      </>}
      {error && <p className="context-edit-warning" role="alert">{error}</p>}
      {uncertain && !loading && <p className="context-edit-status" role="status">当前状态尚未确认；刷新只读取，不会再次提交编辑。</p>}
      {error && !loading && <button className="secondary-button" type="button" data-context-edit-reload onClick={() => { actionFocus.current = { trigger: "reload", phase: "wait" }; void refresh(); }} disabled={saving}>重新读取状态</button>}
      {confirmClose && dirty && <p className="context-edit-warning" role="alert">有未保存的替换文本；再次关闭将丢弃。</p>}
      <div className="context-edit-actions">
        <button className="secondary-button" type="button" onClick={close} disabled={saving}>关闭</button>
        {record?.canEdit && <>
          <button className="secondary-button" type="button" data-context-edit-action="restore" onClick={() => void apply(record.originalText, "restore")} disabled={blocked || (!excluded && !changed && draft === record.originalText)}>恢复原文</button>
          <button className="secondary-button" type="button" data-context-edit-action="exclude" onClick={() => void apply(null, "exclude")} disabled={blocked || excluded}>排除消息</button>
          <button className="solid-button" type="button" data-context-edit-action="replace" onClick={() => void apply(draft, "replace")} disabled={blocked || !draft.trim() || draftTooLong || draft === record.currentText}>{saving ? "正在核对…" : "使用替换文本"}</button>
        </>}
      </div>
    </div>
  </ModalSurface>;
}
