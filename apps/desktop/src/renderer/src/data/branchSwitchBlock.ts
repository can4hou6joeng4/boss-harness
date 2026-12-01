import type { QueueItem } from "@boss-harness/protocol";

/** 切换前的界面侧阻断条件；与内核 `thread/leaf/set` 的 -32004 拒绝条件对应。 */
export interface BranchSwitchBlockOptions {
  connected: boolean;
  archived: boolean;
  running: boolean;
  queueItems: QueueItem[];
  compacting: boolean;
  switching: boolean;
}

/** 切换前的界面侧阻断原因；与内核 `thread/leaf/set` 的 -32004 拒绝条件对应。 */
export function branchSwitchBlock(options: BranchSwitchBlockOptions): string | null {
  if (!options.connected) return "本地内核未连接，暂不能切换分支。";
  // 「已归档」分组是本地显示偏好且默认关闭，侧栏也可能收起：不能只把用户指向该分组。
  if (options.archived) return "会话已归档，暂不能切换分支：请先在侧栏恢复会话；若侧栏未显示「已归档」分组，可先在侧栏显示选项中开启（内核 -32004：请先恢复会话，再切换分支）。";
  if (options.switching) return "正在切换分支，请稍候。";
  if (options.running) return "回合运行中，暂不能切换分支：请先停止或等待回合结束（内核 -32004：请先中断该会话的运行回合）。";
  if (options.compacting) return "正在生成摘要，暂不能切换分支：请等待完成或先取消摘要（内核 -32004：该会话正在生成摘要）。";
  if (options.queueItems.some(item => item.status === "queued" || item.status === "delivering")) {
    return "队列中仍有排队或投递中的消息，暂不能切换分支：请等待投递完成或先撤回（排队消息切换后会自动投递到新分支，界面先行阻断；投递中时内核返回 -32004）。已暂停的消息不会自动投递，可在切换后重新排队或撤回。";
  }
  return null;
}
