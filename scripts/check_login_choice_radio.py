#!/usr/bin/env python3
"""核对平台登录选择单选组的键盘模型与选择后焦点连续性。

`LoginChoice.tsx` 的登录选择原先所有 `role="radio"` 都留在 Tab 顺序中，
方向键只改 React 状态、不移动 DOM 焦点，Enter 直接提交旧 `choice`，选择后
立即禁用全部选项把焦点丢到页面根部，且「登录选项」触发器写死
`aria-expanded={false}`。这里固定 roving tabindex、方向键与 Home / End
同步选中和焦点、Enter / 空格提交当前聚焦项、180 ms 与忙碌窗口的可见状态
落点、对话框语义，以及 `dismiss`、IME、重复按键与忙碌态保护。
行为侧用 Node 加载真实 `loginChoiceKeys.ts` 核对目标选择、循环、首尾、
提交与重复按键意图以及过渡态文案；结构侧固定组件接线、事件顺序和样式。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
KEYS = "apps/desktop/src/renderer/src/data/loginChoiceKeys.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/LoginChoice.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-sidebar.css"
CHOICE_STYLE = "apps/desktop/src/renderer/src/styles/login-choice.css"
WORKFLOW = ".github/workflows/build.yml"
DOCS = "docs/TECHNICAL_REFERENCE.md"
DOM_SCRIPT = "scripts/login_choice_radio_dom.mjs"

KEY_FRAGMENTS = (
    'export type LoginChoiceId = "open" | "later" | "cancel";',
    "export type LoginChoiceIntent<T extends string> =",
    '| { type: "submit"; choice: T }',
    '| { type: "move"; choice: T }',
    '| { type: "block" }',
    '| { type: "none" };',
    "export function loginChoiceTarget<T extends string>(",
    "  options: readonly T[],",
    "  selected: T,",
    "  focused: string | undefined,",
    "): T {",
    "  if (focused === undefined) return selected;",
    "  return options.find(option => option === focused) ?? selected;",
    "export function loginChoiceStep<T extends string>(",
    "  key: string,",
    '  if (key === "Home") return options[0] ?? null;',
    '  if (key === "End") return options[options.length - 1] ?? null;',
    '  const delta = key === "ArrowDown" || key === "ArrowRight" ? 1',
    ': key === "ArrowUp" || key === "ArrowLeft" ? -1 : 0;',
    "  if (!delta) return null;",
    "  return options[(index + delta + options.length) % options.length] ?? null;",
    "export function loginChoiceIntent<T extends string>(",
    "  key: string,",
    "  repeat: boolean,",
    "): LoginChoiceIntent<T> {",
    "  const active = loginChoiceTarget(options, selected, focused);",
    '  if (key === "Enter" || key === " ") {',
    '    return repeat ? { type: "block" } : { type: "submit", choice: active };',
    "  const next = loginChoiceStep(options, active, key);",
    '  return next === null ? { type: "none" } : { type: "move", choice: next };',
    "export function loginChoiceProgress(",
    '  if (choice === "open") return pending ? "正在打开官方登录页…" : "正在展开登录页面…";',
    '  if (choice === "later") return pending ? "正在收起登录选择…" : "正在收起登录页面…";',
    '  if (choice === "cancel") return "正在取消本次登录…";',
    '  return busy ? "正在处理登录选项…" : "";',
)

COMPONENT_FRAGMENTS = (
    'import { loginChoiceIntent, loginChoiceProgress } from "../data/loginChoiceKeys";',
    'import type { LoginChoiceId } from "../data/loginChoiceKeys";',
    'role="radiogroup" aria-labelledby={`${id}-title`} aria-orientation="vertical"',
    "tabIndex={choice === option.id ? 0 : -1}",
    "data-login-choice={option.id}",
    "aria-posinset={index + 1} aria-setsize={options.length}",
    "const focusRadio = (id: Choice) =>",
    "focusRadio(intent.choice);",
    "const focusSelected = () =>",
    'optionsGroup.current?.querySelector<HTMLButtonElement>(\'[role="radio"][tabindex="0"]\')?.focus({ preventScroll: true });',
    "if (busy || advancing) {",
    "wasBlocked.current = true;",
    "progress.current?.focus({ preventScroll: true });",
    "if (active === progress.current || active === document.body || active === document.documentElement) focusSelected();",
    "if (busy || advancing || timer.current !== null) return;",
    "event.nativeEvent.isComposing || event.keyCode === 229",
    '(event.target instanceof Element && event.target.closest("[role=\'radio\']") === null) return;',
    "const focused = document.activeElement instanceof HTMLElement ? document.activeElement.dataset.loginChoice : undefined;",
    "const intent = loginChoiceIntent(optionIds, choice, focused, event.key, event.repeat);",
    'if (intent.type === "block") return;',
    'if (intent.type === "submit") { answer(intent.choice); return; }',
    "if (timer.current !== null) return;",
    "setChoice(intent.choice); setHovered(intent.choice);",
    'role="dialog" aria-modal="false"',
    'aria-live="polite" aria-atomic="true" tabIndex={-1}>{loginChoiceProgress(advancing, pending, busy)}',
    'role="status" aria-live="polite" aria-atomic="true" tabIndex={-1}>{description}',
    '{busy && <p ref={busyStatus} className="login-choice-progress" role="status" aria-live="polite" aria-atomic="true" tabIndex={-1}>正在处理登录操作…</p>}',
    "data-login-options-trigger",
    'aria-haspopup="dialog" aria-expanded={optionsOpen} aria-controls={optionsOpen ? optionsDialogId : undefined} onClick={optionsOpen ? () => closeOptions() : () => setOptionsOpen(true)}',
    "triggerRef: RefObject<HTMLButtonElement | null>;",
    "onClose: (returnFocus?: boolean) => void;",
    "const close = (returnFocus = true) => {",
    "onClose(returnFocus);",
    "const handleOutsidePointer = (event: PointerEvent) => {",
    "if (dialog.current?.contains(target) || triggerRef.current?.contains(target)) return;",
    "close(false);",
    'document.addEventListener("pointerdown", handleOutsidePointer, true);',
    'document.removeEventListener("pointerdown", handleOutsidePointer, true);',
    "const closeOptions = (returnFocus = true) => {",
    "if (returnFocus) requestAnimationFrame(() => optionsTrigger.current?.focus({ preventScroll: true }));",
    "const request = <LoginRequest",
    "const statusPanel = <section",
    "{(!choosing || !pending) && statusPanel}",
    "{choosing && request}",
    "focusAfterChoice.current = true;",
    "busyLanding.current = true;",
    "busyStatus.current.focus({ preventScroll: true });",
    "if (document.activeElement === document.body) statusRegion.current?.focus({ preventScroll: true });",
)

ORDERED = (
    (
        "用 DOM 聚焦项作为当前项，交给纯函数判定意图后再提交或移动。",
        "const focused = document.activeElement instanceof HTMLElement ? document.activeElement.dataset.loginChoice : undefined;",
        "const intent = loginChoiceIntent(optionIds, choice, focused, event.key, event.repeat);",
        'if (intent.type === "block") return;',
        'if (intent.type === "submit") { answer(intent.choice); return; }',
        "setChoice(intent.choice); setHovered(intent.choice);",
    ),
    (
        "方向键先阻止默认，再在过渡态中忽略，随后同步选中与 DOM 焦点。",
        'if (intent.type === "none") return;',
        "event.preventDefault();",
        "if (timer.current !== null) return;",
        "setChoice(intent.choice); setHovered(intent.choice);",
        "focusRadio(intent.choice);",
    ),
    (
        "选择后 180 ms 内禁用选项，焦点立即交给可见状态文案；忙碌时同样落在状态区。",
        "const answer = (next: Choice) => {",
        "if (busy || advancing || timer.current !== null) return;",
        "setChoice(next); setHovered(next); setAdvancing(next);",
        "timer.current = setTimeout(() => { timer.current = null; onAnswer(next); }, 180);",
    ),
    (
        "忙碌态优先落到状态区，结算时仅在焦点丢失时交给状态说明。",
        "if (busy || advancing) {",
        "wasBlocked.current = true;",
        "progress.current?.focus({ preventScroll: true });",
        "busyStatus.current.focus({ preventScroll: true });",
        "if (document.activeElement === document.body) statusRegion.current?.focus({ preventScroll: true });",
    ),
)

STYLE_FRAGMENTS = (
    ".login-choice-surface .login-choice-progress:empty {\n  display: none;\n}",
    ".login-choice-surface .login-choice-progress:focus,\n.login-choice-surface .login-choice-description:focus",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { loginChoiceTarget, loginChoiceStep, loginChoiceIntent, loginChoiceProgress } =
  await import(pathToFileURL(process.argv[1]).href);

let passed = 0;
function expect(label, condition) {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}
const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
const connection = ["open", "later"];
const waiting = ["open", "later", "cancel"];

expect("聚焦项优先", loginChoiceTarget(connection, "open", "later") === "later");
expect("焦点缺失回退选中项", loginChoiceTarget(connection, "open", undefined) === "open");
expect("未知聚焦项回退选中项", loginChoiceTarget(connection, "open", "cancel") === "open");
expect("焦点在第二项按 Enter 提交聚焦项", same(loginChoiceIntent(connection, "open", "later", "Enter", false), { type: "submit", choice: "later" }));
expect("焦点在第二项按空格提交聚焦项", same(loginChoiceIntent(connection, "open", "later", " ", false), { type: "submit", choice: "later" }));
expect("重复 Enter 被阻止", same(loginChoiceIntent(connection, "open", "later", "Enter", true), { type: "block" }));
expect("重复空格被阻止", same(loginChoiceIntent(waiting, "open", "later", " ", true), { type: "block" }));
expect("方向下移到第二项", same(loginChoiceIntent(connection, "open", "open", "ArrowDown", false), { type: "move", choice: "later" }));
expect("方向上移到末项并循环", same(loginChoiceIntent(waiting, "open", "open", "ArrowUp", false), { type: "move", choice: "cancel" }));
expect("方向右移到第二项", same(loginChoiceIntent(waiting, "open", "open", "ArrowRight", false), { type: "move", choice: "later" }));
expect("方向左移到末项并循环", same(loginChoiceIntent(waiting, "open", "open", "ArrowLeft", false), { type: "move", choice: "cancel" }));
expect("重复方向键继续移动", same(loginChoiceIntent(waiting, "open", "open", "ArrowDown", true), { type: "move", choice: "later" }));
expect("Home 回到首项", same(loginChoiceIntent(waiting, "later", "later", "Home", false), { type: "move", choice: "open" }));
expect("End 到末项", same(loginChoiceIntent(waiting, "open", "open", "End", false), { type: "move", choice: "cancel" }));
expect("其他按键不处理", same(loginChoiceIntent(waiting, "open", "open", "Tab", false), { type: "none" }));
expect("未知选项不移动", loginChoiceStep(waiting, "unknown", "ArrowDown") === null);
expect("空选项保护", loginChoiceStep([], "open", "ArrowDown") === null);
expect(
  "进度文案覆盖 180 ms 窗口",
  loginChoiceProgress("later", true, false) === "正在收起登录选择…"
    && loginChoiceProgress("open", false, false) === "正在展开登录页面…"
    && loginChoiceProgress("cancel", false, false) === "正在取消本次登录…"
    && loginChoiceProgress(undefined, false, true) === "正在处理登录选项…"
    && loginChoiceProgress(undefined, false, false) === "",
);

// 合成状态模型：验证焦点在第二项时 Enter 提交聚焦项，方向键 + Enter 先移动再提交。
function keyboard(initialSelected, initialFocused, keys) {
  const options = ["open", "later", "cancel"];
  let selected = initialSelected;
  let focused = initialFocused;
  let submitted = null;
  let submits = 0;
  for (const [key, repeat = false] of keys) {
    if (key === "Enter" || key === " ") {
      const intent = loginChoiceIntent(options, selected, focused, key, repeat);
      if (intent.type === "submit") {
        submitted = intent.choice;
        submits += 1;
      }
      continue;
    }
    const intent = loginChoiceIntent(options, selected, focused, key, repeat);
    if (intent.type === "move") {
      selected = intent.choice;
      focused = intent.choice;
    }
  }
  return { selected, focused, submitted, submits };
}
expect("焦点在第二项 + Enter", same(keyboard("open", "later", [["Enter"]]), { selected: "open", focused: "later", submitted: "later", submits: 1 }));
expect("方向键 + Enter", same(keyboard("open", "open", [["ArrowDown"], ["Enter"]]), { selected: "later", focused: "later", submitted: "later", submits: 1 }));
expect("重复 Enter 不再提交", keyboard("open", "open", [["Enter"], ["Enter", true]]).submits === 1);

console.log(`PASS ${passed}`);
"""

EXPECTED_BEHAVIORS = 21
EXPECTED_DOM_BEHAVIORS = 49


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _check_structure() -> int:
    source = _read(KEYS)
    component = _read(COMPONENT)
    style = _read(STYLE) + "\n" + _read(CHOICE_STYLE)
    checked = 0
    checked += _expect(KEY_FRAGMENTS, source, KEYS)
    checked += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    for group in ORDERED:
        checked += _ordered(group[1:], component, COMPONENT)
    checked += _expect(STYLE_FRAGMENTS, style, STYLE)

    if "tabIndex={choice === option.id ? 0 : -1}" not in component:
        raise ValueError(f"{COMPONENT} 单选组必须采用 roving tabindex")
    if "aria-expanded={false}" in component:
        raise ValueError(f"{COMPONENT} 的登录选项触发器不得写死 aria-expanded=false")
    if "answer(choice);" in component:
        raise ValueError(f"{COMPONENT} 不得提交可能陈旧的 choice")
    if "onKeyDown" not in component or "optionsGroup.current" not in component:
        raise ValueError(f"{COMPONENT} 必须保留组内键盘处理与 DOM 焦点移动")
    if 'event.key === "ArrowDown" || event.key === "ArrowUp"' in component:
        raise ValueError(f"{COMPONENT} 方向键逻辑应经 loginChoiceKeys 统一处理")
    checked += 6
    return checked


def _check_reverse() -> None:
    source = _read(KEYS)
    component = _read(COMPONENT)
    if source.count("if (repeat) return { type: \"block\" };") != 0:
        raise ValueError(f"{KEYS} 只能拦截重复的 Enter / 空格，不能阻断重复方向键")
    if 'role="radio" aria-checked={choice === option.id}' not in component:
        raise ValueError(f"{COMPONENT} 的 role=radio 只应出现在选项按钮上")
    if "aria-checked={choice === option.id}" not in component:
        raise ValueError(f"{COMPONENT} 必须由选中状态绑定 aria-checked")
    if "disabled={busy || !!advancing}" not in component:
        raise ValueError(f"{COMPONENT} 忙碌态与 180 ms 过渡态必须禁用选项")
    if "event.nativeEvent.isComposing || event.keyCode === 229" not in component:
        raise ValueError(f"{COMPONENT} 必须保留 IME 保护")
    if 'event.key === "Escape"' not in component:
        raise ValueError(f"{COMPONENT} 必须保留 Esc 关闭")
    if 'event.target.closest("[data-login-dismiss]")' not in component:
        raise ValueError(f"{COMPONENT} 必须保留 dismiss 例外逻辑")
    if "if (pending) onDismiss();" not in component:
        raise ValueError(f"{COMPONENT} 必须保留 pending 时 dismiss 行为")
    if "if (timer.current !== null) clearTimeout(timer.current);" not in component:
        raise ValueError(f"{COMPONENT} 关闭时必须清理 180 ms 定时器")
    if 'aria-haspopup="dialog"' not in component:
        raise ValueError(f"{COMPONENT} 的登录选项触发器必须声明弹出对话框语义")
    if "const optionsDialogId = `${id}-options`;" not in component:
        raise ValueError(f"{COMPONENT} 的触发器与对话框必须以动态 id 关联")
    if "if (choosing) return" in component:
        raise ValueError(f"{COMPONENT} 不得在展开选择面板时整体替换并卸载状态卡与触发器")
    if "{(!choosing || !pending) && statusPanel}" not in component:
        raise ValueError(f"{COMPONENT} 的等待态状态卡必须在选择面板打开期间保持挂载")
    if "close(false);" not in component or 'document.addEventListener("pointerdown", handleOutsidePointer, true);' not in component:
        raise ValueError(f"{COMPONENT} 必须由选择面板清定时器并以不抢焦点方式处理外部指针关闭")


def _check_workflow() -> None:
    workflow = _read(WORKFLOW)
    if "python scripts/check_login_choice_radio.py" not in workflow:
        raise ValueError(f"{WORKFLOW} 未接入 check_login_choice_radio.py")
    if "Verify login choice radio" not in workflow:
        raise ValueError(f"{WORKFLOW} 的登录选择单选组步骤必须以 Verify 命名")


def _check_behaviors() -> int:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(ROOT / KEYS)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 登录选择单选组试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 登录选择单选组试算失败，请核对 Node.js 24+ 与 loginChoiceKeys.ts"
            + (f"：{detail[:400]}" if detail else "")
        ) from None
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"登录选择单选组行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def _check_dom_behaviors() -> int:
    try:
        result = subprocess.run(
            ["node", "--no-warnings", DOM_SCRIPT],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("登录选择组件 DOM 行为测试超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "登录选择组件 DOM 行为测试失败，请核对 jsdom、React 19 与 LoginChoice.tsx"
            + (f"：{detail[:600]}" if detail else "")
        ) from None
    if f"PASS {EXPECTED_DOM_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"登录选择组件 DOM 行为用例数量不符：{result.stdout.strip()}")
    if "TREE " not in result.stdout:
        raise ValueError("登录选择组件 DOM 行为测试未输出 accessible tree")
    return EXPECTED_DOM_BEHAVIORS


def _check_documentation(structure: int, behavior: int, dom_behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_login_choice_radio.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_login_choice_radio.py")
    if "(#check_login_choice_radiopy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_login_choice_radio.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项纯函数行为、{dom_behavior} 项真实组件 DOM 行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_login_choice_radio.py 检查 {structure} 项结构、{behavior} 项行为")


def check_login_choice_radio() -> tuple[int, int, int]:
    structure = _check_structure()
    _check_reverse()
    _check_workflow()
    behavior = _check_behaviors()
    dom_behavior = _check_dom_behaviors()
    _check_documentation(structure, behavior, dom_behavior)
    return structure, behavior, dom_behavior


def main() -> int:
    try:
        structure, behavior, dom_behavior = check_login_choice_radio()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"登录选择单选组核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"登录选择单选组一致：{structure} 项结构、{behavior} 项纯函数行为、"
        f"{dom_behavior} 项真实组件 DOM 行为"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
