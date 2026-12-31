/**
 * 窄窗侧栏抽屉的断点、开关与焦点落点规则。
 *
 * 窄窗下侧栏覆盖正文，进入窄窗时必须自动收起；扩宽窗口只恢复布局，
 * 不覆盖用户已经关闭的状态。关闭抽屉后按来源选择落点：导航动作交给
 * 主区输入区（没有输入区时退回主地标），Esc、遮罩与切换按钮交回标题栏的切换按钮。
 */
export const NARROW_SIDEBAR_QUERY = "(max-width: 699px)";
export const NARROW_SIDEBAR_MAX_WIDTH = 699;

/** 无 matchMedia 时的宽度兜底；与 CSS 的 699px 断点保持一致。 */
export function isNarrowSidebarViewport(width: number): boolean {
  return Number.isFinite(width) && width <= NARROW_SIDEBAR_MAX_WIDTH;
}

/** 只在进入窄窗时关闭侧栏；窄窗内更新或扩宽时保持用户当前的开关状态。 */
export function sidebarOpenAfterViewportChange(open: boolean, wasNarrow: boolean, narrow: boolean): boolean {
  return !wasNarrow && narrow ? false : open;
}

export type SidebarDrawerCloseIntent = "navigation" | "dismiss";
export type SidebarDrawerFocusTarget = "main" | "toggle";

/** 导航关闭交给主区，其余关闭路径交回标题栏切换按钮。 */
export function sidebarDrawerFocusTarget(intent: SidebarDrawerCloseIntent): SidebarDrawerFocusTarget {
  return intent === "navigation" ? "main" : "toggle";
}

/**
 * 浮层经 portal 挂到 body，与锚点没有 DOM 祖先关系；只能靠触发按钮是否在侧栏内
 * 判断它是否属于抽屉。
 */
export function isSidebarAnchoredOverlay(activeInOverlay: boolean, triggerInSidebar: boolean): boolean {
  return activeInOverlay && triggerInSidebar;
}

/**
 * 只有焦点仍在页面根部、抽屉内、切换按钮上或锚定于侧栏的浮层里时才接管；
 * 用户已经把焦点移到别处时不抢占。
 */
export function shouldRestoreSidebarDrawerFocus(
  activeIsBody: boolean,
  activeInSidebar: boolean,
  activeIsToggle: boolean,
  activeInSidebarOverlay = false,
): boolean {
  return activeIsBody || activeInSidebar || activeIsToggle || activeInSidebarOverlay;
}

/**
 * 抽屉关闭时弹窗仍开着，焦点不能从模态里抢走；等弹窗关闭后再按此规则判断
 * 是否要把焦点交给抽屉关闭时的目标。焦点已落在可用节点时不抢占。
 */
export function shouldRestorePendingSidebarFocus(
  activeConnected: boolean,
  activeIsBody: boolean,
  activeVisible: boolean,
  modalOpen: boolean,
): boolean {
  if (modalOpen) return false;
  return activeIsBody || !activeConnected || !activeVisible;
}
