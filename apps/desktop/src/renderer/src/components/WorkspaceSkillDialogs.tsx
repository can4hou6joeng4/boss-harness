import type { SkillReadResponse } from "@boss-harness/protocol";
import { CreateSkillDialog } from "./CreateSkillDialog";
import { DeleteSkillDialog } from "./DeleteSkillDialog";
import { EditSkillDialog } from "./EditSkillDialog";

/** 打开时固定目录与技能快照；工作区页面卸载不能销毁表单或在途操作。 */
export type WorkspaceSkillDialog =
  | { kind: "create"; root: string | null }
  | { kind: "edit" | "delete"; root: string | null; skill: SkillReadResponse };

interface Props {
  dialog: WorkspaceSkillDialog | null;
  onClose: () => void;
  /** 操作成功后由外层刷新全局目录，并保留返回技能页时可见的结果。 */
  onChanged: (notice: string) => void;
  /** 删除成功时报告技能 id，供技能页在目录刷新后恢复键盘焦点。 */
  onSkillDeleted?: (id: string) => void;
  /** 新建成功时报告技能 id，供技能页在目录刷新后选中并聚焦新条目。 */
  onSkillCreated?: (id: string) => void;
  /** 保存成功时报告技能 id，供技能页在正文重读完成后把焦点交回编辑入口。 */
  onSkillSaved?: (id: string) => void;
  /** 提交回执未确认时重读技能目录，让界面呈现内核里的实际状态。 */
  onRefresh?: () => void;
}

/** 与工作区导航独立挂载，通知切换背景会话时保留输入、确认、错误和提交锁。 */
export function WorkspaceSkillDialogs({ dialog, onClose, onChanged, onSkillDeleted, onSkillCreated, onSkillSaved, onRefresh }: Props) {
  if (!dialog) return null;
  if (dialog.kind === "create") return <CreateSkillDialog root={dialog.root} onClose={onClose}
    onUnconfirmed={onRefresh}
    onCreated={skill => { onSkillCreated?.(skill.id); onChanged(`已创建技能 ${skill.id}；目录刷新后可在列表中查看。`); }} />;
  if (dialog.kind === "edit") return <EditSkillDialog skill={dialog.skill} root={dialog.root} onClose={onClose}
    onUnconfirmed={onRefresh}
    onSaved={skill => { onSkillSaved?.(skill.id); onChanged(`已保存技能 ${skill.id}；目录刷新后下一回合生效。`); }} />;
  return <DeleteSkillDialog skill={dialog.skill} root={dialog.root} onClose={onClose}
    onUnconfirmed={onRefresh}
    onDeleted={id => { onSkillDeleted?.(id); onChanged(`已删除技能 ${id}；目录刷新后将从列表移除。`); }} />;
}
