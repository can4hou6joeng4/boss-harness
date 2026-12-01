/**
 * 模型服务测试结果的配置来源说明。
 *
 * 「测试模型」经运行中的内核执行，测试的是内核启动时解析的线路；应用内保存的
 * 配置需要重启内核或重新连接才生效。存在待重启配置且模型行已有检查结果时，
 * 必须在结果旁说明它来自运行中的旧配置，避免把旧线路的结论误当成新配置的状态。
 */

export const MODEL_TEST_PENDING_RESTART_NOTE = "应用内保存的模型配置尚未生效；这次测试使用的是运行中的内核配置，重启内核后再测试才能反映保存的配置。";

/**
 * 是否展示来源说明：只有已保存配置、保存后尚未重启、且模型行已有检查结果时成立。
 * 未保存配置（沿用启动环境）、已重启或尚无结果时都不展示，避免无信息量的常驻提示。
 */
export function modelTestNotice(input: { stored: boolean; pendingRestart: boolean; hasResult: boolean }): string {
  return input.stored && input.pendingRestart && input.hasResult ? MODEL_TEST_PENDING_RESTART_NOTE : "";
}
