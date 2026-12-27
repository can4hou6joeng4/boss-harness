import { useLayoutEffect, useRef, useState } from "react";
import type { SkillReadResponse } from "@boss-harness/protocol";
import { deleteSkill } from "../data/harnessBridge";
import { skillMutationFailureNotice } from "../data/commitFailure";
import { shouldFocusDeleteSkillAction } from "../data/deleteSkillFocus";
import { ModalSurface } from "./ModalSurface";
import "../styles/skill-editor.css";
import "../styles/skill-dialogs.css";

interface Props {
  /** 读取到的技能快照；摘要用于确认磁盘内容未被修改。 */
  skill: SkillReadResponse;
  root: string | null;
  onClose: () => void;
  onDeleted: (id: string) => void;
  /** 结果未确认时重读技能目录；技能可能已经删除，不能直接重复提交。 */
  onUnconfirmed?: () => void;
}

/**
 * 删除技能：需要二次确认，且只删除仅包含 SKILL.md 的目录。
 * 目录里还有脚本或素材时内核会拒绝，避免连带删除用户文件。
 */
export function DeleteSkillDialog(props: Props) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const root = props.root ?? ".boss-harness/skills";

  /** 删除回执：删除期间按钮禁用，失败后把焦点交回「删除技能」。 */
  const actionFocus = useRef<"wait" | "loading" | null>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const pending = actionFocus.current;
    if (!pending) return;
    if (deleting) { actionFocus.current = "loading"; return; }
    if (pending !== "loading") return;
    actionFocus.current = null;
    const button = deleteButton.current;
    const active = document.activeElement;
    const onAction = active === button || (active instanceof HTMLElement && active.dataset.skillDeleteAction !== undefined);
    if (!shouldFocusDeleteSkillAction(button !== null, active === null || active === document.body, onAction)) return;
    button?.focus();
  }, [deleting]);

  const submit = async () => {
    if (deleting) return;
    actionFocus.current = "wait";
    setDeleting(true); setError("");
    try {
      const result = await deleteSkill(props.skill.id, props.skill.digest);
      if (result?.id !== props.skill.id) {
        // 回执无法核对时不能断言删除失败；重读目录确认技能是否仍然存在。
        setError("删除结果尚未确认：内核返回的删除结果与当前技能不匹配。正在重新读取技能目录；若技能已消失，无需重复删除。");
        props.onUnconfirmed?.();
        return;
      }
      // 删除成功会关闭弹窗并沿用既有列表焦点，这里不结算。
      actionFocus.current = null;
      props.onDeleted(props.skill.id);
    } catch (cause) {
      const failure = skillMutationFailureNotice("delete", cause);
      setError(failure.notice);
      if (!failure.rejected) props.onUnconfirmed?.();
    } finally {
      setDeleting(false);
    }
  };

  return <ModalSurface title={`删除技能 ${props.skill.name}`} onClose={props.onClose} closeDisabled={deleting} className="compact-dialog skill-dialog-surface">
    <div className="dialog-form">
      <p className="dialog-note">删除后不可恢复。只会删除仅包含一个 <code>SKILL.md</code> 的技能目录；目录里还有脚本、素材或其他文件时会拒绝删除。</p>
      <p className="skill-editor-path">删除：<code>{root}/{props.skill.id}/SKILL.md</code></p>
      <p className="skill-editor-hint">读取摘要：{props.skill.digest.slice(0, 12)}…（若文件已被外部修改，删除会失败）</p>
      {error && <p className="skill-editor-error" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary-button" onClick={props.onClose} disabled={deleting}>取消</button>
        <button type="button" ref={deleteButton} data-skill-delete-action="delete" className="solid-button danger-button" onClick={() => { void submit(); }} disabled={deleting}>{deleting ? "正在删除…" : "删除技能"}</button>
      </div>
    </div>
  </ModalSurface>;
}
