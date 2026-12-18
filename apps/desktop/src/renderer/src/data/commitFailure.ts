import { harnessErrorText, isHarnessRpcRejection } from "./harnessBridge";

/**
 * 提交型操作的失败提示。
 *
 * 只有内核明确拒绝才能断言操作没有生效；传输断开、超时、IPC 失败或回执无法解析时，
 * 内核可能已经持久化，界面必须显示「结果尚未确认」并重新读取对应状态。
 */
export interface CommitFailureNotice {
  rejected: boolean;
  notice: string;
}

function failure(rejected: boolean, notice: string): CommitFailureNotice {
  return { rejected, notice };
}

/** 归档 / 恢复会暂停队列并让待审批失效；结果未知时不能写「未归档 / 仍未恢复」。 */
export function archiveFailureNotice(archived: boolean, error: unknown): CommitFailureNotice {
  const action = archived ? "归档" : "恢复";
  if (isHarnessRpcRejection(error)) {
    return failure(true,
      `${action}聊天失败：${harnessErrorText(error)}。聊天${archived ? "未归档" : "仍未恢复"}，列表保持不变。`);
  }
  return failure(false,
    `${action}结果尚未确认：${harnessErrorText(error)}。正在重新读取会话列表；若聊天已${action}，列表会随之更新，请勿重复操作。`);
}

/** 重命名回执丢失时标题可能已经写入；不能继续显示「聊天名称保持不变」。 */
export function renameFailureNotice(error: unknown): CommitFailureNotice {
  if (isHarnessRpcRejection(error)) {
    return failure(true, `重命名失败：${harnessErrorText(error)}。聊天名称保持不变。`);
  }
  return failure(false,
    `重命名结果尚未确认：${harnessErrorText(error)}。正在重新读取会话列表；若名称已更新，请以列表为准，请勿重复提交。`);
}

/** 分叉会创建新的持久会话；结果未知时不能让用户直接重复创建。 */
export function forkFailureNotice(error: unknown): CommitFailureNotice {
  if (isHarnessRpcRejection(error)) {
    return failure(true, `创建分支失败：${harnessErrorText(error)}`);
  }
  return failure(false,
    `创建分支结果尚未确认：${harnessErrorText(error)}。正在重新读取会话列表；若分支已创建，会出现在列表中，请勿重复创建。`);
}

/** 队列正文可能已经改写；失败时保留草稿，结果未知时先重读队列。 */
export function queueUpdateFailureNotice(error: unknown): CommitFailureNotice {
  if (isHarnessRpcRejection(error)) {
    return failure(true, `保存失败：${harnessErrorText(error)}。草稿仍保留在编辑框中。`);
  }
  return failure(false,
    `保存结果尚未确认：${harnessErrorText(error)}。正在重新读取队列；草稿仍保留在编辑框中，请核对后再决定是否重试。`);
}

/** 技能写入 / 删除与工作区说明保存共用「明确拒绝 vs 结果未知」的判定。 */
export function skillMutationFailureNotice(action: "create" | "write" | "delete", error: unknown): CommitFailureNotice {
  if (isHarnessRpcRejection(error)) {
    const label = action === "create" ? "创建技能失败" : action === "write" ? "修改技能失败" : "删除技能失败";
    return failure(true, `${label}：${harnessErrorText(error)}`);
  }
  const actionLabel = action === "create" ? "创建" : action === "write" ? "保存" : "删除";
  const next = action === "create"
    ? "若技能已创建，会出现在列表中，请勿重复创建。"
    : action === "write" ? "请以目录中的摘要与正文为准，请勿重复保存。" : "若技能已消失，无需重复删除。";
  return failure(false,
    `${actionLabel}结果尚未确认：${harnessErrorText(error)}。正在重新读取技能目录；${next}`);
}

export function workspaceInstructionsFailureNotice(error: unknown): CommitFailureNotice {
  if (isHarnessRpcRejection(error)) {
    return failure(true, `保存失败：${harnessErrorText(error)}`);
  }
  return failure(false,
    `保存结果尚未确认：${harnessErrorText(error)}。正在重新读取工作区说明核对，请勿重复保存。`);
}
