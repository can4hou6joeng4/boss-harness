/**
 * 重启内核后的模型线路核对。
 *
 * 重启只保证内核进程重新启动，不保证保存的线路被内核解析或可用。重启成功后在
 * `model/list` 目录中按保存的 provider 查找同线路：可用时报告生效，存在但
 * `available` 为 false 时提示检查凭据与端点，目录中没有该线路时提示内核未报告。
 * 目录读取失败不覆盖重启结果，降级为「请在驾驶舱核对」。`inherit` 报告内核
 * 当前线路，`none` 确认模型调用已禁用。判定与文案保持纯函数，便于 Node 加载核对。
 */

import type { ModelDescriptor, ModelProviderChoice } from "@boss-harness/protocol";

export type ModelRouteCheckKind = "active" | "unavailable" | "missing" | "unreadable" | "inherit" | "disabled";

export interface ModelRouteCheck {
  kind: ModelRouteCheckKind;
  text: string;
}

/** 内核报告的线路描述；模型名以内核为准，保存值留空时由内核解析默认模型。 */
function routeLabel(model: ModelDescriptor): string {
  return `${model.provider} · ${model.id}`;
}

function routeByName(models: ModelDescriptor[], provider: string): ModelDescriptor | null {
  return models.find(model => model.provider === provider) ?? null;
}

/**
 * 核对重启后的线路状态。
 *
 * `models` 为 `null` 表示目录读取失败（未连接、RPC 失败或响应不可识别），不能当作
 * 「没有线路」。`none` 不依赖目录：模型调用禁用与目录内容无关，读取失败也直接确认。
 */
export function modelRouteCheck(input: {
  provider: ModelProviderChoice;
  models: ModelDescriptor[] | null;
}): ModelRouteCheck {
  if (input.provider === "none") {
    return { kind: "disabled", text: "内核已重启，模型调用已禁用（none）。" };
  }
  const models = input.models;
  if (models === null) {
    return { kind: "unreadable", text: "内核已重启；模型线路状态读取失败，请在驾驶舱核对。" };
  }
  if (input.provider === "inherit") {
    const current = models[0] ?? null;
    if (current === null) {
      return { kind: "missing", text: "内核已重启；内核未报告任何模型线路，请在驾驶舱核对。" };
    }
    if (!current.available) {
      return { kind: "unavailable", text: `内核已重启；继承启动环境的线路 ${routeLabel(current)} 不可用，请检查凭据与端点。` };
    }
    return { kind: "inherit", text: `内核已重启；继承启动环境，当前线路为 ${routeLabel(current)}。` };
  }
  const matched = routeByName(models, input.provider);
  if (matched === null) {
    return { kind: "missing", text: "内核已重启，但内核未报告该线路；请检查配置，或在驾驶舱核对。" };
  }
  if (!matched.available) {
    return { kind: "unavailable", text: `内核已重启，但线路 ${routeLabel(matched)} 当前不可用；请检查凭据与端点。` };
  }
  return { kind: "active", text: `内核已重启，模型配置已生效（${routeLabel(matched)}）。` };
}
