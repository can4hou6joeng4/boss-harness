/**
 * 导出会话结束后是否把键盘焦点交回「选择保存位置…」。
 *
 * 系统保存对话框与写入文件期间按钮禁用并显示「正在导出…」，焦点退回弹窗
 * 根部；导出进入终态（成功、失败或取消）且按钮恢复可用后，只有焦点仍在
 * 弹窗根部或该按钮时才接管；用户已移动到其它控件时不抢占。
 */
export function shouldFocusExportSave(
  present: boolean,
  idle: boolean,
  onTrigger: boolean,
): boolean {
  return present && (idle || onTrigger);
}
