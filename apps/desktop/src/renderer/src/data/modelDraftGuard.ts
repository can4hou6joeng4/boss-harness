/**
 * 模型配置草稿的未保存判定。
 *
 * 设置页关闭或切换分区会把模型表单连同草稿一起卸载；与自动压缩默认值一样，
 * 未保存的修改要先确认。判定与最后读取 / 保存的视图比较：端点与模型按主进程
 * 的保存语义去掉首尾空白后再比较，只输入空白不算修改；输入了凭据或勾选清除
 * 凭据都算修改。视图尚未读到或草稿尚未建立时不报告未保存，避免刚打开设置就
 * 弹出确认。
 */

/**
 * 草稿、权威视图、凭据输入与清除勾选；`view` 为 null 表示尚未读取成功。
 * `draft` 为 null 表示表单尚未建立。
 */
export interface ModelDraftGuardInput {
  draft: {
    provider: string;
    effort: string;
    openai: { baseUrl: string; model: string };
    anthropic: { baseUrl: string; model: string };
  } | null;
  view: {
    provider: string;
    effort: string;
    openai: { baseUrl: string; model: string };
    anthropic: { baseUrl: string; model: string };
  } | null;
  keys: { openai: string; anthropic: string };
  clear: { openai: boolean; anthropic: boolean };
}

/** 是否有未保存的模型配置修改。 */
export function modelDraftDirty(input: ModelDraftGuardInput): boolean {
  if (input.clear.openai || input.clear.anthropic) return true;
  if (input.keys.openai.trim() !== "" || input.keys.anthropic.trim() !== "") return true;
  const draft = input.draft;
  const view = input.view;
  if (draft === null || view === null) return false;
  return draft.provider !== view.provider
    || draft.effort !== view.effort
    || draft.openai.baseUrl.trim() !== view.openai.baseUrl
    || draft.openai.model.trim() !== view.openai.model
    || draft.anthropic.baseUrl.trim() !== view.anthropic.baseUrl
    || draft.anthropic.model.trim() !== view.anthropic.model;
}
