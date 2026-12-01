/**
 * 被放弃分支摘要提示取消或关闭后的键盘焦点。
 *
 * 摘要任务运行期间提示条提供「取消摘要」，取消后任务进入终态、提示条改为
 * 「关闭摘要提示」，或任务随内核回执消失；关闭提示后提示条整块移除。
 * 两种路径都会让焦点随按钮退回页面根部或脱离文档。只有焦点空闲时才把
 * 焦点交给下一个可用控件；用户已移到别处时不抢占。
 */
export function shouldFocusBranchSummaryTarget(
  present: boolean,
  idle: boolean,
): boolean {
  return present && idle;
}
