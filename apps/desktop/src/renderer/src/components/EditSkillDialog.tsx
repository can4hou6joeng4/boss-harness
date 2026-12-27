import { useLayoutEffect, useRef, useState } from "react";
import { formatCount } from "@boss-harness/shared";
import type { SkillDescriptor, SkillReadResponse } from "@boss-harness/protocol";
import { writeSkill } from "../data/harnessBridge";
import { skillMutationFailureNotice } from "../data/commitFailure";
import { skillDescriptorOf } from "../data/skillCatalog";
import { skillDialogCloseIntent } from "../data/skillEditorClose";
import { shouldFocusSkillSubmit } from "../data/skillSubmitFocus";
import { ModalSurface } from "./ModalSurface";
import "../styles/skill-editor.css";
import "../styles/skill-dialogs.css";

interface Props {
  /** 读取到的技能快照；摘要用作并发校验，正文作为编辑初值。 */
  skill: SkillReadResponse;
  root: string | null;
  onClose: () => void;
  onSaved: (skill: SkillDescriptor) => void;
  /** 结果未确认时重读技能目录；保存可能已经写入，不能直接重复提交。 */
  onUnconfirmed?: () => void;
}

const LIMIT_BYTES = 64 * 1024;
const byteLength = (value: string) => new TextEncoder().encode(value).byteLength;

/**
 * 编辑已有技能：保存时携带读取摘要，技能被外部修改后内核拒绝写入，
 * 不会静默覆盖别人的改动。
 */
export function EditSkillDialog(props: Props) {
  const [content, setContent] = useState(props.skill.content);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [confirmClose, setConfirmClose] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  /** 提交回执：写入期间按钮被禁用，结束后（含失败）恢复时把焦点交回提交按钮。 */
  const submitFocus = useRef<"wait" | "loading" | null>(null);
  const bytes = byteLength(content);
  const overLimit = bytes > LIMIT_BYTES;
  const changed = content !== props.skill.content;
  const canSave = changed && content.trim().length > 0 && !overLimit && !saving;
  const root = props.root ?? ".boss-harness/skills";

  // 结算提交回执：等按钮真正进入禁用态，失败恢复后再把焦点交回提交按钮；
  // 用户已把焦点移到弹窗内其它控件时不抢占。
  useLayoutEffect(() => {
    const pending = submitFocus.current;
    if (!pending) return;
    if (saving) { submitFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    submitFocus.current = null;
    const active = document.activeElement;
    const onTrigger = active instanceof HTMLElement && active.dataset.skillSubmit !== undefined;
    const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-skill-submit]") ?? null;
    if (!shouldFocusSkillSubmit(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;
    button?.focus();
  }, [saving]);

  // 「取消」、Esc、遮罩与右上角按钮共用同一关闭入口：保存中不关闭，未保存时先提示一次。
  const requestClose = () => {
    const intent = skillDialogCloseIntent(saving, changed, confirmClose);
    if (intent === "ignore") return;
    if (intent === "confirm") { setConfirmClose(true); return; }
    setConfirmClose(false);
    props.onClose();
  };

  const submit = async () => {
    if (!canSave) return;
    submitFocus.current = "wait";
    setSaving(true); setError(""); setConfirmClose(false);
    try {
      const result = await writeSkill(props.skill.id, content, props.skill.digest);
      // 回执来自进程边界：形状与归属都必须成立，错配 id 不能写成「已保存技能 X」。
      const skill = skillDescriptorOf(result?.skill);
      if (!skill || skill.id !== props.skill.id) {
        // 回执无法核对时不能断言保存失败；重读目录确认正文是否已经落盘。
        setError("保存结果尚未确认：内核返回的修改结果无法识别。正在重新读取技能目录；请以目录中的摘要与正文为准，请勿重复保存。");
        props.onUnconfirmed?.();
        return;
      }
      props.onSaved(skill);
    } catch (cause) {
      const failure = skillMutationFailureNotice("write", cause);
      setError(failure.notice);
      if (!failure.rejected) props.onUnconfirmed?.();
    } finally {
      setSaving(false);
    }
  };

  return <ModalSurface title={`编辑技能 ${props.skill.name}`} onClose={requestClose} closeDisabled={saving} className="compact-dialog skill-dialog-surface">
    <div className="dialog-form skill-editor-form" ref={rootRef}>
      <p className="dialog-note">保存会覆盖磁盘上的 SKILL.md。若文件在此期间被外部修改，保存会失败而不会覆盖；此时请关闭并重新读取。</p>
      <p className="skill-editor-path">写入：<code>{root}/{props.skill.id}/SKILL.md</code></p>
      <p className="skill-editor-hint">读取摘要：{props.skill.digest.slice(0, 12)}…（保存时用于确认内容未被修改）</p>
      <label>SKILL.md 正文
        <textarea value={content} disabled={saving} onChange={event => { setContent(event.target.value); setConfirmClose(false); }} spellCheck={false} />
      </label>
      <p className={"skill-editor-count" + (overLimit ? " is-over" : "")}>{formatCount(bytes)} / {formatCount(LIMIT_BYTES)} 字节{overLimit ? "，已超过上限" : ""}</p>
      {confirmClose && changed && <p className="skill-editor-warning" role="alert">有未保存的修改；再次关闭将丢弃。</p>}
      {error && <p className="skill-editor-error" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary-button" onClick={requestClose} disabled={saving}>取消</button>
        <button type="button" className="solid-button" data-skill-submit onClick={() => { void submit(); }} disabled={!canSave}>{saving ? "正在保存…" : changed ? "保存修改" : "没有修改"}</button>
      </div>
    </div>
  </ModalSurface>;
}
