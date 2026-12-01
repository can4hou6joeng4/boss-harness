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
 * 新弹窗该把哪个元素记成「关闭后的回退目标」。
 *
 * 直接取 `document.activeElement` 会在两种接力场景里记下即将消失的节点：
 *
 * 1. 菜单项打开弹窗：点击的菜单项属于 Popover，Popover 会因新弹窗的首次聚焦
 *    派发 focusin 而自行关闭（`dismiss("outside")` 按设计不恢复焦点），菜单项
 *    连同触发按钮一起卸载。
 * 2. 弹窗里的按钮打开另一个弹窗：旧弹窗与新弹窗同批挂载 / 卸载，旧弹窗清理时
 *    交还焦点给它自己的 trigger（通常是持久锚点），但渲染期已经取过值。
 *
 * 浮层（`[data-popover]`）经 portal 渲染在 `body` 或当前弹窗内，它与锚点之间没有
 * DOM 祖先关系，无法从菜单项向上找到锚点。`Popover` 打开时会为触发按钮写入
 * `aria-controls`，这里沿它找回那个持久按钮；找不到时返回 null，让调用方退回
 * `returnFocus`，而不是记下一个即将卸载的菜单项。
 */
export function modalTriggerSource(active: HTMLElement | null): HTMLElement | null {
  if (active === null || active === document.body) return null;
  const popover = active.closest<HTMLElement>("[data-popover]");
  if (popover === null) return active;
  if (!popover.id) return null;
  return document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(popover.id)}"]`);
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
