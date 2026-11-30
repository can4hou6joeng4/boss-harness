#!/usr/bin/env python3
"""核对运行状态面板刷新结束后的键盘焦点。

点击「运行状态」面板工具栏的「刷新」后按钮在读取期间禁用并显示「刷新中…」，
焦点从按钮退回页面根部；读取进入终态、按钮恢复后焦点也不会回来。`CockpitModal.tsx`
在点击时记录回执，等读取真正进入加载态、再回到终态（成功或失败）后结算：焦点
仍在页面根部或该按钮时才把焦点交回，用户已把焦点移到标签页等别处时不抢占。
`cockpitRefreshFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node
加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/cockpitRefreshFocus.ts"
DIALOG = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 运行状态面板的「刷新」按钮在读取结束后是否把键盘焦点交回。",
    "export function shouldFocusCockpitRefresh(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

DIALOG_FRAGMENTS = (
    "import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from \"react\";",
    'import { shouldFocusCockpitRefresh } from "../data/cockpitRefreshFocus";',
    "/** 手动刷新回执：读取期间按钮被禁用，结束后（含失败）恢复时把焦点交回该按钮。 */",
    'const refreshFocus = useRef<"wait" | "loading" | null>(null);',
    "const toolbarRef = useRef<HTMLDivElement>(null);",
    "const pending = refreshFocus.current;",
    "if (!isOpen) { refreshFocus.current = null; return; }",
    'if (loading) { refreshFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "const onTrigger = active instanceof HTMLElement && active.dataset.cockpitRefresh !== undefined;",
    'const button = toolbarRef.current?.querySelector<HTMLButtonElement>("[data-cockpit-refresh]") ?? null;',
    "if (!shouldFocusCockpitRefresh(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [isOpen, loading, harnessUp]);",
    '<div className="cockpit-toolbar" ref={toolbarRef}>',
    "data-cockpit-refresh disabled={!harnessUp || loading}",
    'onClick={() => { refreshFocus.current = "wait"; void load(false); }}',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusCockpitRefresh } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusCockpitRefresh(present, idle, onTrigger))));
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
    dialog = _read(DIALOG)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)

    count += _expect_order(
        dialog,
        'refreshFocus.current = "wait";',
        "void load(false);",
        "点击时必须先记录回执，再触发状态读取",
    )
    count += _expect_order(
        dialog,
        'if (pending !== "loading") return;',
        "refreshFocus.current = null;",
        "读取尚未真正进入加载态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        dialog,
        'const button = toolbarRef.current?.querySelector<HTMLButtonElement>("[data-cockpit-refresh]") ?? null;',
        "button?.focus();",
        "先定位刷新按钮，再按纯函数结论决定是否聚焦",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    dialog = _read(DIALOG)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        dialog.count("data-cockpit-refresh") != 2,
        "标记应只出现在「刷新」按钮与其定位选择器上，避免把其它按钮当作回执落点",
    )
    _reject(
        dialog.count("shouldFocusCockpitRefresh(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        dialog.count('refreshFocus.current = "wait";') != 1,
        "点击只能记录一次等待回执",
    )
    _reject(
        dialog.count('refreshFocus.current = "loading";') != 1,
        "进入加载态的回执只记录一次",
    )
    _reject(
        'if (pending !== "loading") return;' not in dialog,
        "必须见过读取进入加载态，才能在回到终态时结算",
    )
    _reject(
        "if (!isOpen) { refreshFocus.current = null; return; }" not in dialog,
        "面板关闭后不能沿用旧回执",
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
        raise ValueError("Node 运行状态刷新焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 运行状态刷新焦点试算失败，请核对 Node.js 24+ 与 cockpitRefreshFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的运行状态刷新焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回运行状态刷新焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"运行状态刷新焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"运行状态刷新焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_cockpit_refresh_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_cockpit_refresh_focus.py")
    if "(#check_cockpit_refresh_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_cockpit_refresh_focus.py 链接")
    if "共 26 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_cockpit_refresh_focus.py 检查 26 项结构、6 项行为")


def check_cockpit_refresh_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_cockpit_refresh_focus()
    except (OSError, ValueError) as error:
        print(f"运行状态刷新焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"运行状态刷新焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
