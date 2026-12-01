/**
 * 弹窗初始焦点的选择顺序。
 *
 * 单行输入优先（搜索、新建技能等沿用原有行为），其次多行文本域，最后才回退到
 * 弹窗里第一个可聚焦控件。文本域弹窗（编辑排队消息、编辑技能）此前被跳过，
 * 焦点只能落在标题栏的关闭按钮上：直接键入不进入正文，误按 Enter 还会关闭弹窗。
 */
export function pickFocusTarget<T extends { tagName: string }>(items: readonly T[]): T | undefined {
  return items.find(item => item.tagName === "INPUT")
    ?? items.find(item => item.tagName === "TEXTAREA")
    ?? items[0];
}

/**
 * 弹窗关闭时的焦点回退顺序。
 *
 * 原触发元素仍连接且未被 inert 时交还给它；触发元素随菜单或列表项卸载时（例如
 * 确认移除本地分组），改用调用方提供的回退目标；两者都不可用时不移动焦点。
 */
export type ModalReturnTarget = "trigger" | "fallback" | "none";

export function modalReturnTarget(triggerUsable: boolean, fallbackUsable: boolean): ModalReturnTarget {
  if (triggerUsable) return "trigger";
  if (fallbackUsable) return "fallback";
  return "none";
}

/**
 * 弹窗捕获的触发元素是否还能接收焦点。
 *
 * 异步读取期间触发按钮会先被禁用，Chromium 把焦点移回 `document.body`，弹窗随后
 * 挂载就把 body 记为触发元素；body 始终连接但不接收焦点，交还它等于不移动焦点，
 * 关闭后键盘位置丢失。触发元素必须排除 body。
 */
export function modalTriggerUsable(triggerPresent: boolean, triggerConnected: boolean, triggerInInert: boolean, triggerIsBody: boolean): boolean {
  return triggerPresent && triggerConnected && !triggerInInert && !triggerIsBody;
}

/**
 * 弹窗关闭后的下一帧是否补回退焦点。
 *
 * 触发元素与弹窗同批卸载时（确认移除本地分组、删除聊天成功），React 先执行弹窗
 * 清理再删除列表行：清理时触发元素仍连接，交还后随行删除，焦点落到页面根部。
 * 下一帧焦点落在页面根部或已断开节点时才补回退，用户已移到别处时不抢占。
 */
export function shouldRepairModalFocus(activeConnected: boolean, activeIsBody: boolean): boolean {
  return !activeConnected || activeIsBody;
}
