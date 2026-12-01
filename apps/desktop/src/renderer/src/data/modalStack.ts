/**
 * 模态浮层的挂载栈。
 *
 * 浮层可能因异步回调同时挂载：队列「查看完整输入」在读取返回后挂载，而撤回确认框
 * 已在读取期间打开；原生通知在设置打开时切换会话并还原队列编辑草稿。多个浮层并存
 * 时各自为政会出三类错误：
 *
 * - 每个浮层都在 document 捕获阶段处理 Esc：先注册的下层浮层拦下按键并关闭自己，
 *   视觉上层与栈顶浮层反而不响应；`closeDisabled` 时 Esc 被吞掉但谁都不关。
 * - 后挂载浮层把先挂载浮层的子树设为 inert，先挂载浮层的 Tab 焦点循环随之失效。
 * - 各浮层保存/恢复自己的 inert 快照且没有引用计数：先关闭先挂载的浮层时 `#root`
 *   被恢复为未 inert，再关闭最后一个浮层时又把它永久写回 inert，主界面只能刷新恢复。
 *
 * 因此挂载/卸载统一在这里登记：只有栈顶浮层响应 Esc、Tab 与焦点拉回；背景 inert
 * 按当前栈重算，栈空时恢复所有元素在原文档中的 inert 值；滚动锁定按栈引用，
 * 最后一个浮层关闭时才恢复。关闭顺序因此不影响最终状态。
 */

type Entry = { id: symbol; backdrop: HTMLElement };

const stack: Entry[] = [];
/** 首次被本栈设为 inert 的 body 子元素及其原值；栈空时统一恢复。 */
const originals = new Map<HTMLElement, boolean>();
let scrollLock: { previous: string } | null = null;

/** 登记一个刚挂载的浮层；`lockScroll` 让设置页等整页浮层锁定背景滚动。 */
export function pushModal(id: symbol, backdrop: HTMLElement, lockScroll = false): void {
  // 开发期严格模式会重复执行挂载 effect；同一浮层只保留一个栈条目。
  if (stack.some(entry => entry.id === id)) return;
  stack.push({ id, backdrop });
  if (lockScroll && scrollLock === null) {
    scrollLock = { previous: document.body.style.overflow };
    document.body.style.overflow = "hidden";
  }
  applyInert();
}

/** 注销浮层；栈顶因此变化时按新栈重算 inert，关闭顺序不同也能恢复一致状态。 */
export function popModal(id: symbol): void {
  const index = stack.findIndex(entry => entry.id === id);
  if (index < 0) return;
  stack.splice(index, 1);
  applyInert();
  if (stack.length === 0 && scrollLock !== null) {
    document.body.style.overflow = scrollLock.previous;
    scrollLock = null;
  }
}

/** 浮层是否为当前最上层；只有它处理键盘与焦点，较低层直接放行。 */
export function isTopModal(id: symbol): boolean {
  return stack.length > 0 && stack[stack.length - 1]?.id === id;
}

function applyInert(): void {
  if (stack.length === 0) {
    for (const [element, inert] of originals) element.inert = inert;
    originals.clear();
    return;
  }
  const top = stack[stack.length - 1]?.backdrop ?? null;
  for (const child of Array.from(document.body.children)) {
    if (!(child instanceof HTMLElement)) continue;
    if (!originals.has(child)) originals.set(child, child.inert);
    // 包括下层浮层的遮罩：被遮住的浮层不可交互，也不能参与 Tab。
    child.inert = true;
  }
  if (top) top.inert = false;
}
