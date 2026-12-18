export type LoginChoiceId = "open" | "later" | "cancel";

export type LoginChoiceIntent<T extends string> =
  | { type: "submit"; choice: T }
  | { type: "move"; choice: T }
  | { type: "block" }
  | { type: "none" };

/** 登录选择单选组的当前操作目标：优先聚焦项，焦点不在选项上时回退选中项。 */
export function loginChoiceTarget<T extends string>(
  options: readonly T[],
  selected: T,
  focused: string | undefined,
): T {
  if (focused === undefined) return selected;
  return options.find(option => option === focused) ?? selected;
}

/** 方向键、Home、End 在登录选择单选组中的目标；其它按键返回 null。 */
export function loginChoiceStep<T extends string>(
  options: readonly T[],
  active: T,
  key: string,
): T | null {
  const index = options.indexOf(active);
  if (index < 0) return null;
  if (key === "Home") return options[0] ?? null;
  if (key === "End") return options[options.length - 1] ?? null;
  const delta = key === "ArrowDown" || key === "ArrowRight" ? 1
    : key === "ArrowUp" || key === "ArrowLeft" ? -1 : 0;
  if (!delta) return null;
  return options[(index + delta + options.length) % options.length] ?? null;
}

/** 单选组内的键盘意图：Enter / 空格提交当前聚焦项，方向键与 Home / End 只移动。 */
export function loginChoiceIntent<T extends string>(
  options: readonly T[],
  selected: T,
  focused: string | undefined,
  key: string,
  repeat: boolean,
): LoginChoiceIntent<T> {
  const active = loginChoiceTarget(options, selected, focused);
  if (key === "Enter" || key === " ") {
    return repeat ? { type: "block" } : { type: "submit", choice: active };
  }
  const next = loginChoiceStep(options, active, key);
  return next === null ? { type: "none" } : { type: "move", choice: next };
}

/** 180 ms 过渡态的可见状态文案。 */
export function loginChoiceProgress(
  choice: LoginChoiceId | undefined,
  pending: boolean,
  busy: boolean,
): string {
  if (choice === "open") return pending ? "正在打开官方登录页…" : "正在展开登录页面…";
  if (choice === "later") return pending ? "正在收起登录选择…" : "正在收起登录页面…";
  if (choice === "cancel") return "正在取消本次登录…";
  return busy ? "正在处理登录选项…" : "";
}
