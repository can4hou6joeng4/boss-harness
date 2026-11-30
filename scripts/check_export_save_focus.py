#!/usr/bin/env python3
"""核对导出会话结束后的键盘焦点。

「导出会话」弹窗点击「选择保存位置…」后会打开系统保存对话框并写入文件；导出
期间按钮禁用并显示「正在导出…」，焦点从按钮退回弹窗根部，导出进入终态
（成功、失败或取消）、按钮恢复可用后焦点也不会回来。`ExportDialog.tsx` 在点击
时记录回执，等导出真正进入保存态、再回到终态后结算：焦点仍在弹窗根部或该
按钮时才把焦点交回，用户已移到其它控件时不抢占。
`exportSaveFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node 加载
真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/exportSaveFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 导出会话结束后是否把键盘焦点交回「选择保存位置…」。",
    "export function shouldFocusExportSave(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusExportSave } from "../data/exportSaveFocus";',
    "/** 导出回执：系统保存对话框与写盘期间按钮被禁用，结束后（含失败 / 取消）恢复时把焦点交回该按钮。 */",
    'const saveFocus = useRef<"wait" | "loading" | null>(null);',
    "const pending = saveFocus.current;",
    'if (saving) { saveFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "saveFocus.current = null;",
    "const active = document.activeElement;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.exportSave !== undefined;",
    'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-export-save]") ?? null;',
    "if (!shouldFocusExportSave(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [saving]);",
    '<div className="dialog-form" ref={rootRef}>',
    'data-export-save disabled={blocked} onClick={() => { void save(); }}',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusExportSave } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusExportSave(present, idle, onTrigger))));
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
        'saveFocus.current = "wait";',
        'setStatus({ kind: "saving" });',
        "点击时必须先记录回执，再进入保存态",
    )
    count += _expect_order(
        component,
        'if (pending !== "loading") return;',
        "saveFocus.current = null;",
        "导出尚未真正进入保存态前必须等待，不能提前消费回执",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-export-save") != 2,
        "标记应只出现在「选择保存位置…」按钮与其定位选择器上",
    )
    _reject(
        component.count("shouldFocusExportSave(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count('saveFocus.current = "loading";') != 1,
        "进入保存态的回执只记录一次",
    )
    _reject(
        component.count('saveFocus.current = "wait";') != 1,
        "点击只能记录一次等待回执",
    )
    _reject(
        component.count("saveFocus.current = null;") != 1,
        "回执只应在结算一处清除",
    )
    _reject(
        'if (pending !== "loading") return;' not in component,
        "必须见过导出进入保存态，才能在回到终态时结算",
    )
    _reject(
        "button !== null && !button.disabled" not in component,
        "按钮不可用时不能把焦点交给它",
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
        raise ValueError("Node 导出保存焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 导出保存焦点试算失败，请核对 Node.js 24+ 与 exportSaveFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的导出保存焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回导出保存焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"导出保存焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"导出保存焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_export_save_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_export_save_focus.py")
    if "(#check_export_save_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_export_save_focus.py 链接")
    if "共 23 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_export_save_focus.py 检查 23 项结构、6 项行为")


def check_export_save_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_export_save_focus()
    except (OSError, ValueError) as error:
        print(f"导出保存焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出保存焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
