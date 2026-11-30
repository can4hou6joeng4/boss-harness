/**
 * 保存技能正文后是否把键盘焦点交回详情区的编辑入口。
 *
 * 弹窗关闭时 ModalSurface 会把焦点还给触发按钮，但保存会触发正文重读，编辑入口在
 * 读取期间卸载，焦点退回页面根部。正文重读完成且编辑入口重新出现后，只有焦点仍在
 * 页面根部或已经在该入口时才接管；用户已移动到其它条目、删除入口或导航时不抢占。
 */
export function shouldFocusSavedSkill(
  present: boolean,
  idle: boolean,
  onEditTrigger: boolean,
): boolean {
  return present && (idle || onEditTrigger);
}
