/**
 * 渲染层可识别内核 RPC 错误码的方法。
 *
 * 主进程默认把内核错误当作普通 IPC 失败抛出，渲染层只看到拼接后的消息；这里列出的方法
 * 会以 `__harnessRpcError` 返回，且调用方都经 renderer 的 contextRequest 解析该形状。
 * 只加入确实按错误码分支或需要精确文案的方法，避免改变其他调用方的返回约定。
 * 提交型方法必须保留结构化错误：内核可能已经持久化，只有明确拒绝与结果未确认分开，
 * 界面才能决定是提示失败还是重新读取状态。
 */
const PRESERVED: ReadonlySet<string> = new Set([
  "approval/respond",
  "context/compact/abort",
  "context/compact/read",
  "context/compact/start",
  "context/edit",
  "context/edit/read",
  "context/instructions/write",
  "queue/add",
  "queue/steer",
  "queue/remove",
  "queue/update",
  "task/read",
  "thread/branchSummary/read",
  "thread/item/content/read",
  "thread/item/result/read",
  "thread/branches/list",
  "thread/archive",
  "thread/delete",
  "thread/fork",
  "thread/leaf/read",
  "thread/leaf/set",
  "thread/list",
  "thread/model/set",
  "thread/name/set",
  "thread/unarchive",
  "thread/usage/read",
  "turn/continuation/read",
  "turn/continue",
  "turn/start",
  "turn/steer",
  "skills/create",
  "skills/write",
  "skills/delete",
  // 停止被明确拒绝（如目标回合已变化）需要与回执未确认区分展示。
  "turn/interrupt",
]);

export function preservesRpcError(method: string): boolean {
  return PRESERVED.has(method);
}
