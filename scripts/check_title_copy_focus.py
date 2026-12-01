#!/usr/bin/env python3
"""核对复制聊天标题结束后的键盘焦点。

聊天选项菜单里的「复制聊天标题」在写入剪贴板期间禁用并显示「正在复制…」，
焦点从菜单项退回页面根部；复制成功或失败后菜单项恢复，但焦点落回菜单第一项「重命名」而不是复制项。
`TitleBar.tsx` 在点击时记录回执，等 `copyState` 真正进入 `pending`、再回到
`copied` / `failed` 终态后结算：菜单仍展开且菜单项存在时把焦点交回该项；
菜单关闭时清除回执，不覆盖标题变化关闭菜单的既有行为；用户已移到别处时
不抢占。`titleCopyFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用
Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/titleCopyFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 复制聊天标题结束后的键盘焦点。",
    "export function shouldFocusTitleCopyTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusTitleCopyTarget } from "../data/titleCopyFocus";',
    "/** 复制回执：复制期间菜单项禁用，结束后把焦点交回该项。 */",
    'const copyFocus = useRef<"wait" | "loading" | null>(null);',
    'if (copyState === "pending") { copyFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "copyFocus.current = null;",
    'if (copyState !== "copied" && copyState !== "failed") return;',
    "const onTrigger = active === copyButton.current || (active instanceof HTMLElement && active.dataset.titleCopy !== undefined);",
    "if (!shouldFocusTitleCopyTarget(copyButton.current !== null, idle, onTrigger)) return;",
    "copyButton.current?.focus();",
    "}, [copyState, menu]);",
    'copyFocus.current = "wait";',
    "data-title-copy",
    "if (!menu) { copyFocus.current = null; return; }",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusTitleCopyTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusTitleCopyTarget(present, idle, onTrigger))));
"""

EXPECTED = (True, True, False, False, True, False)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_order(text: str, first: str, second: str, label: str) -> int:
    start = text.find(first)
    if start < 0:
        raise ValueError(f"{label} 缺少：{first}")
    end = text.find(second, start)
    if end < 0:
        raise ValueError(f"{label} 缺少后续：{second}")
    return 1


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ValueError(message)


def _check_structure() -> int:
    component = _read(COMPONENT)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)

    count += _expect_order(
        component,
        'copyFocus.current = "wait";',
        'setCopyState("pending");',
        "复制时必须先记录回执，再进入忙碌态",
    )
    count += _expect_order(
        component,
        'if (copyState === "pending") { copyFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    copyFocus.current = null;',
        "复制尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "copyFocus.current = null;\n    if (copyState !== \"copied\"",
        "copyButton.current?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-title-copy") != 1,
        "复制标记应只出现在「复制聊天标题」菜单项上",
    )
    _reject(
        component.count("shouldFocusTitleCopyTarget(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("copyFocus.current = null;") != 2,
        "回执只能在菜单关闭与结算两处清除",
    )
    _reject(
        "copyButton.current !== null" not in component,
        "菜单项不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.titleCopy" not in component,
        "判定必须识别复制菜单项上的标记",
    )


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 复制聊天标题焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 复制聊天标题焦点试算失败，请核对 Node.js 24+ 与 titleCopyFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的复制聊天标题焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回复制聊天标题焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"复制聊天标题焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"复制聊天标题焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_title_copy_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_title_copy_focus.py")
    if "(#check_title_copy_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_title_copy_focus.py 链接")
    if "共 23 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_title_copy_focus.py 检查 23 项结构、6 项行为")


def check_title_copy_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_title_copy_focus()
    except (OSError, ValueError) as error:
        print(f"复制聊天标题焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"复制聊天标题焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
