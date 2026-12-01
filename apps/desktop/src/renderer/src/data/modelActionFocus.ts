/**
 * 模型配置动作（保存模型配置、重启内核）结束后的焦点接管。
 *
 * 保存与重启期间按钮禁用，焦点从按钮退回设置弹窗根部；回到终态后，本次触发的
 * 按钮恢复可用时交回该按钮；用户已移动到其它控件时不抢占。与连接检查动作共用
 * 同一套判定语义，但保持独立模块：连接动作区的「只经由纯函数试算一次」约束
 * 不应被另一个功能区的结算调用打破。
 */
export function shouldFocusModelAction(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
