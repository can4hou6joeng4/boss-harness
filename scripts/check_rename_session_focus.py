#!/usr/bin/env python3
"""核对重命名会话失败后的键盘焦点。

「更改显示名称」弹窗保存时，输入框与「保存」按钮在写入期间禁用，焦点从
控件退回页面根部；重命名失败（内核报错或返回未确认）时弹窗保留、控件
恢复，但焦点不会回来。`AppShell.tsx` 在提交时记录触发来源（输入框回车或
「保存」按钮）与回执，等 `renameBusy` 真正进入忙碌态、再回到终态后结算：
触发控件恢复可用时把焦点交回它，不可用时回退到另一个可用控件；重命名
成功关闭弹窗前清除回执，不覆盖既有行为；用户已移到别处时不抢占。
`renameSessionFocus.ts` 只表达判定本身；这里静态核对模块与接线，并用
Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/renameSessionFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SessionDialogs.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 重命名会话失败后的键盘焦点。",
    "export function shouldFocusRenameTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusRenameTarget } from "../data/renameSessionFocus";',
    "/** 重命名回执：保存期间控件禁用，失败后把焦点交回触发控件。 */",
    'const renameFocus = useRef<{ trigger: "input" | "save"; phase: "wait" | "loading" } | null>(null);',
    'if (renameBusy) { renameFocus.current = { ...pending, phase: "loading" }; return; }',
    'if (pending.phase !== "loading") return;',
    "renameFocus.current = null;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.renameAction !== undefined;",
    'const preferred = pending.trigger === "input" ? renameInput.current : renameSave.current;',
    'const fallback = pending.trigger === "input" ? renameSave.current : renameInput.current;',
    "const target = preferred !== null && !preferred.disabled ? preferred : fallback !== null && !fallback.disabled ? fallback : null;",
    "if (!shouldFocusRenameTarget(target !== null, idle, onTrigger)) return;",
    "target?.focus();",
    "}, [renameBusy, rename]);",
    'renameFocus.current = { trigger: active === renameSave.current ? "save" : "input", phase: "wait" };',
    "<SessionDialogs",
    "renameInput={renameInput}",
    "renameSave={renameSave}",
    "onConfirmRename={() => { void confirmRenameSession(); }}",
    "// 成功会关闭弹窗，不结算焦点回执。\n    renameFocus.current = null;\n    setRename(null);",
)

DIALOG_FRAGMENTS = (
    '<ModalSurface title="更改显示名称"',
    'onClose={() => { if (!renameBusy) onCloseRename(); }}',
    'closeDisabled={renameBusy}',
    'returnFocus={returnFocus}',
    'onSubmit={event => { event.preventDefault(); onConfirmRename(); }}',
    'data-rename-action="input"',
    'maxLength={MAX_ALIAS_LENGTH * 2}',
    'role="alert"',
    'data-rename-action="save"',
    '正在保存…',
)

AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "renameFocus"
AST_CALLS = "shouldFocusRenameTarget,setRenameBusy"
AST_BODY = """const pending = renameFocus.current;
if (!pending) return;
if (!rename) { renameFocus.current = null; return; }
if (renameBusy) { renameFocus.current = { ...pending, phase: "loading" }; return; }
if (pending.phase !== "loading") return;
renameFocus.current = null;
const active = document.activeElement;
const idle = active === null || active === document.body;
const onTrigger = active instanceof HTMLElement && active.dataset.renameAction !== undefined;
const preferred = pending.trigger === "input" ? renameInput.current : renameSave.current;
const fallback = pending.trigger === "input" ? renameSave.current : renameInput.current;
const target = preferred !== null && !preferred.disabled ? preferred : fallback !== null && !fallback.disabled ? fallback : null;
if (!shouldFocusRenameTarget(target !== null, idle, onTrigger)) return;
target?.focus();"""

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusRenameTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusRenameTarget(present, idle, onTrigger))));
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
    count += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)

    count += _expect_order(
        component,
        'renameFocus.current = { trigger: active === renameSave.current ? "save" : "input", phase: "wait" };',
        "setRenameBusy(true);",
        "提交时必须先记录回执，再进入忙碌态",
    )
    count += _expect_order(
        component,
        'if (renameBusy) { renameFocus.current = { ...pending, phase: "loading" }; return; }',
        'if (pending.phase !== "loading") return;\n    renameFocus.current = null;',
        "保存尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "renameFocus.current = null;\n    const active = document.activeElement;",
        "target?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _run_ast() -> dict:
    try:
        result = subprocess.run(
            ["node", str(ROOT / AST_SCRIPT), str(ROOT / COMPONENT), "AppShell", AST_REFS, AST_CALLS],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 重命名会话焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 重命名会话焦点 AST 分析失败，请核对 Node.js 24+ 与 scripts/queue_focus_ast.mjs"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的重命名会话焦点 AST 报告") from None
    if not isinstance(report, dict):
        raise ValueError("Node 返回的重命名会话焦点 AST 报告不是对象")
    if "error" in report:
        raise ValueError(f"重命名会话焦点 AST 分析失败：{report['error']}")
    return report


def _check_ast() -> int:
    report = _run_ast()
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", [])
              if any(item.get("ref") == "renameFocus" for item in hook.get("firstBindings", []))]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 renameFocus 的结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            "结算 useLayoutEffect 之前不得有顶层 return")
    _reject(any(any(item.get("ref") == "renameFocus" for item in nested.get("firstBindings", []))
                for nested in report.get("nestedHooks", [])),
            "结算 useLayoutEffect 不能嵌在函数或条件里")
    if hook.get("body") != AST_BODY:
        raise ValueError("重命名结算的语句序列与既有实现不一致")
    assignments = [item for item in report.get("refAssignments", []) if item.get("ref") == "renameFocus"]
    if len(assignments) != 5:
        raise ValueError(f"renameFocus.current 必须恰有五处赋值，实际 {len(assignments)}")
    wait = [item for item in assignments
            if item.get("rhs") == '{ trigger: active === renameSave.current ? "save" : "input", phase: "wait" }'
            and item.get("container") == "confirmRenameSession" and item.get("hookLine") is None]
    reset_closed = [item for item in assignments if item.get("rhs") == "null" and item.get("ifCondition") == "!rename"]
    loading = [item for item in assignments if item.get("rhs") == '{ ...pending, phase: "loading" }'
               and item.get("ifCondition") == "renameBusy"]
    reset_settle = [item for item in assignments if item.get("rhs") == "null"
                    and item.get("ifCondition") is None and item.get("hookLine") == hook.get("line")]
    reset_success = [item for item in assignments if item.get("rhs") == "null"
                     and item.get("container") == "confirmRenameSession" and item.get("hookLine") is None]
    if len(wait) != 1 or len(reset_closed) != 1 or len(loading) != 1 or len(reset_settle) != 1 or len(reset_success) != 1:
        raise ValueError("重命名回执的提交、等待、结算与两处清除必须各有一处")
    calls = [item for item in report.get("calls", []) if item.get("name") == "shouldFocusRenameTarget"]
    if len(calls) != 1 or calls[0].get("args") != ["target !== null", "idle", "onTrigger"] \
            or calls[0].get("hookLine") != hook.get("line"):
        raise ValueError("接管判定必须在结算 useLayoutEffect 内按目标、空闲与触发标记试算一次")
    busy = [item for item in report.get("calls", [])
            if item.get("name") == "setRenameBusy" and item.get("args") == ["true"]]
    if len(busy) != 1 or wait[0].get("line", 0) >= busy[0].get("line", 0):
        raise ValueError("提交时必须先记录回执，再进入忙碌态")
    return 8


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    dialog = _read(DIALOG)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        dialog.count("data-rename-action") != 2,
        "标记应只出现在重命名的输入框与「保存」按钮上",
    )
    _reject(
        component.count("shouldFocusRenameTarget(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("renameFocus.current = null;") != 3,
        "回执只能在关闭弹窗、结算与成功关闭三处清除",
    )
    _reject(
        "target !== null" not in component,
        "目标不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.renameAction" not in component,
        "判定必须识别重命名控件上的标记",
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
        raise ValueError("Node 重命名会话焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 重命名会话焦点试算失败，请核对 Node.js 24+ 与 renameSessionFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的重命名会话焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回重命名会话焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"重命名会话焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"重命名会话焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    heading = "### `check_rename_session_focus.py`"
    start = docs.find(heading)
    if start < 0:
        raise ValueError(f"{DOCS} 缺少 check_rename_session_focus.py")
    end = docs.find("\n### ", start + len(heading))
    section = docs[start:end if end >= 0 else len(docs)]
    if "(#check_rename_session_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_rename_session_focus.py 链接")
    if f"共 {structure} 项结构、{behavior} 项行为" not in section:
        raise ValueError(f"{DOCS} 的重命名会话焦点小节需说明检查 {structure} 项结构、{behavior} 项行为")


def check_rename_session_focus() -> tuple[int, int]:
    structure = _check_structure()
    structure += _check_ast()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_rename_session_focus()
    except (OSError, ValueError) as error:
        print(f"重命名会话焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"重命名会话焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
