#!/usr/bin/env python3
"""核对设置弹窗关闭后的键盘焦点。

`SettingsDialog` 关闭清理此前只在 `previousFocus?.isConnected` 为真时回焦，断开时
完全不移动焦点。设置可由导航栏菜单打开，而菜单项在打开设置时随菜单卸载，于是它
总是断开。这里固定捕获侧的浮层解析、关闭侧与 `ModalSurface` 一致的选择规则、
下一帧在焦点确实丢失时重试，并用 Node 加载真实模块核对可用性组合与补焦判定。
"""

from __future__ import annotations

from pathlib import Path
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
MODAL_FOCUS = "apps/desktop/src/renderer/src/data/modalFocus.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

EXPECTED = 6

NODE_SCRIPT = """\
import { modalReturnTarget, modalTriggerSource, modalTriggerUsable, shouldRepairModalFocus } from "./modalFocus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

// 关闭侧：设置弹窗不提供额外回退目标，可用性只由捕获的触发按钮决定。
expect("触发按钮可用时交还它", modalReturnTarget(modalTriggerUsable(true, true, false, false), false) === "trigger");
expect("触发按钮断开时不移动焦点", modalReturnTarget(modalTriggerUsable(true, false, false, false), false) === "none");
expect("捕获为 null 时不移动焦点", modalReturnTarget(modalTriggerUsable(false, false, false, false), false) === "none");
expect("捕获到页面根部时不移动焦点", modalReturnTarget(modalTriggerUsable(true, true, false, true), false) === "none");

// 下一帧修复：只在焦点确实丢失时重试。
expect("焦点落到页面根部时重试", shouldRepairModalFocus(true, true) === true);
expect("焦点仍在节点上时不重试", shouldRepairModalFocus(true, false) === false);

console.log(`PASS ${passed}`);
"""

TRIGGER_NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
// 作为脚本文件运行时 argv[1] 是脚本自身，模块路径在 argv[2]。
const { modalTriggerSource } = await import(pathToFileURL(process.argv[2]).href);

class StubElement {
  constructor(id) { this.id = id; }
}

function node(id, flags = {}, parent = null) {
  const element = new StubElement(id);
  element.flags = flags;
  element.parent = parent;
  element.closest = selector => {
    let cursor = element;
    while (cursor) {
      if (cursor.flags[selector]) return cursor;
      cursor = cursor.parent;
    }
    return null;
  };
  return element;
}

const body = node("body");
const triggerButton = node("nav-settings-button");
// 导航栏菜单项：设置从 Popover 菜单打开，菜单项随菜单卸载，只有锚点按钮持久。
const popover = node("rail-menu", { "[data-popover]": true });
const menuItem = node("settings-menu-item", {}, popover);
const plainButton = node("plain-button");

globalThis.document = { body, querySelector: selector => (selector === '[aria-controls="rail-menu"]' ? triggerButton : null) };
globalThis.CSS = { escape: value => String(value) };

const cases = [
  [menuItem, "nav-settings-button"],
  [triggerButton, "nav-settings-button"],
  [plainButton, "plain-button"],
  [body, null],
];

const result = cases.map(([active, want]) => {
  const got = modalTriggerSource(active);
  return { want, got: got ? got.id : null };
});
process.stdout.write(JSON.stringify(result));
"""

DIALOG_FRAGMENTS = (
    'import { modalReturnTarget, modalTriggerSource, modalTriggerUsable, shouldRepairModalFocus } from "../data/modalFocus";',
    "const previousFocus = modalTriggerSource(document.activeElement instanceof HTMLElement ? document.activeElement : null);",
    'const previousUsable = modalTriggerUsable(previousFocus !== null, previousFocus !== null && previousFocus.isConnected, previousFocus !== null && previousFocus.closest("[inert]") !== null, previousFocus === document.body);',
    'if (modalReturnTarget(previousUsable, false) === "trigger") previousFocus?.focus({ preventScroll: true });',
    'if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;',
    'if (previousFocus !== null && previousFocus.isConnected && previousFocus.closest("[inert]") === null) previousFocus.focus({ preventScroll: true });',
)

# 关闭清理整段固定：从移除监听、恢复 inert 与 overflow、选择目标到下一帧重试，
# 中间新增、删除或换序（包括提前 return）都会失配。
CLEANUP_FLOW = (
    "    return () => {\n"
    '      document.removeEventListener("keydown", handleKeyDown, true);\n'
    '      document.removeEventListener("focusin", handleFocus);\n'
    "      siblings.forEach(({ element, wasInert }) => { element.inert = wasInert; });\n"
    "      document.body.style.overflow = previousOverflow;\n"
    "      // 遮罩关闭走 mousedown，清理里同步聚焦会被浏览器随后的默认行为抢走；下一帧确认\n"
    "      // 焦点确实丢失才重试。触发按钮随菜单卸载时两者都不可用，不强行移动焦点。\n"
    '      const previousUsable = modalTriggerUsable(previousFocus !== null, previousFocus !== null && previousFocus.isConnected, previousFocus !== null && previousFocus.closest("[inert]") !== null, previousFocus === document.body);\n'
    '      if (modalReturnTarget(previousUsable, false) === "trigger") previousFocus?.focus({ preventScroll: true });\n'
    "      requestAnimationFrame(() => {\n"
    "        const active = document.activeElement;\n"
    "        if (!shouldRepairModalFocus(active !== null && active.isConnected, active === document.body)) return;\n"
    '        if (previousFocus !== null && previousFocus.isConnected && previousFocus.closest("[inert]") === null) previousFocus.focus({ preventScroll: true });\n'
    "      });\n"
    "    };"
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _run(script: str, target: Path | None = None) -> list:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "modalFocus.ts").write_text(_read(MODAL_FOCUS), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(script, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", str(harness)], cwd=folder, capture_output=True, text=True, timeout=120,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"设置弹窗焦点用例执行失败：{error}") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("设置弹窗焦点用例失败：" + detail[:400])
    return [result.stdout]


def _check_behaviors() -> int:
    output = _run(NODE_SCRIPT)[0]
    if f"PASS {EXPECTED}" not in output:
        raise ValueError(f"设置弹窗焦点用例数量不符：{output.strip()}")
    return EXPECTED


def _check_trigger_behavior() -> int:
    # 桩脚本需要注入全局 document / CSS，因此写成临时文件再以模块路径运行。
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "trigger.mjs"
        harness.write_text(TRIGGER_NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(ROOT / MODAL_FOCUS)],
                cwd=ROOT, capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"设置弹窗触发元素用例执行失败：{error}") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("设置弹窗触发元素用例失败：" + detail[:400])
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的触发元素解析结果") from None
    if not isinstance(payload, list) or len(payload) != 4:
        raise ValueError(f"触发元素解析用例数量变化：期望 4，实际 {len(payload) if isinstance(payload, list) else '非列表'}")
    labels = ("菜单项解析到锚点按钮", "锚点按钮原样返回", "非浮层焦点原样返回", "页面根部返回 null")
    for index, entry in enumerate(payload):
        if entry.get("got") != entry.get("want"):
            raise ValueError(f"触发元素解析用例「{labels[index]}」不符：期望 {entry.get('want')!r}，实际 {entry.get('got')!r}")
    return len(payload)


def _check_structure() -> int:
    dialog = _read(DIALOG)
    checked = _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    checked += _expect((CLEANUP_FLOW,), dialog, DIALOG)
    # 反向断言：不得退回只检查 isConnected、不做下一帧修复的旧写法。
    if '      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });\n' in dialog:
        raise ValueError(f"{DIALOG} 关闭时必须经 modalTriggerUsable 与 modalReturnTarget 判定")
    if 'const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;' in dialog:
        raise ValueError(f"{DIALOG} 捕获触发元素时必须经 modalTriggerSource 解析浮层")
    return checked + 2


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_settings_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_settings_focus.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_settings_focus.py 检查 {summary}")


def check_settings_focus() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors() + _check_trigger_behavior()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_settings_focus()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"设置弹窗焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"设置弹窗焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
