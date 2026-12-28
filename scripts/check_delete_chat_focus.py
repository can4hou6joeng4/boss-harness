#!/usr/bin/env python3
"""核对删除聊天失败后的键盘焦点与删除期间的关闭入口。

「删除聊天」确认弹窗的按钮在删除期间禁用并显示「正在删除…」，焦点从
按钮退回页面根部；删除成功会关闭弹窗并沿用既有的会话列表行为，但删除
失败（仍有运行中的回合、排队消息或内核报错）时弹窗保留、按钮恢复，焦点
不会回来。`AppShell.tsx` 在点击时记录回执，等 `deleteBusy` 真正进入忙碌
态、再回到终态后结算：删除失败且按钮恢复可用时把焦点交回「删除聊天」；
删除成功在关闭前清除回执；用户已移到别处时不抢占。删除进行中还必须把
忙碌态交给 ModalSurface，让标题栏关闭按钮禁用、背景点击与 Esc 不再调用
关闭，而不是依赖无操作的回调兜底。`deleteChatFocus.ts` 只表达判定本身；
这里静态核对模块与接线，并用 Node 加载真实纯函数试算。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/deleteChatFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SessionDialogs.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 删除聊天失败后的键盘焦点。",
    "export function shouldFocusDeleteChatTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusDeleteChatTarget } from "../data/deleteChatFocus";',
    "/** 删除回执：删除期间按钮禁用，失败后把焦点交回「删除聊天」。 */",
    'const deleteFocus = useRef<"wait" | "loading" | null>(null);',
    'if (deleteBusy) { deleteFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "deleteFocus.current = null;",
    "const onTrigger = active === deleteButton.current || (active instanceof HTMLElement && active.dataset.deleteChatAction !== undefined);",
    "if (!shouldFocusDeleteChatTarget(deleteButton.current !== null, idle, onTrigger)) return;",
    "deleteButton.current?.focus();",
    "}, [deleteBusy, deleteSession]);",
    'deleteFocus.current = "wait";',
    "<SessionDialogs",
    "deleteButton={deleteButton}",
    "onConfirmDelete={() => { void confirmDeleteSession(); }}",
    "deleteCleanup={deleteCleanup}",
    "returnFocus={() => sidebarMainHeadingRef.current}",
    "// 成功会关闭弹窗，不结算焦点回执。\n    deleteFocus.current = null;\n    setDeleteSession(null);",
)

DIALOG_FRAGMENTS = (
    '<ModalSurface title="删除聊天"',
    'onClose={() => { if (!deleteBusy) onCloseDelete(); }}',
    'closeDisabled={deleteBusy}',
    'returnFocus={returnFocus}',
    'data-delete-cleanup',
    'data-delete-chat-action="delete"',
    '正在删除…',
)

AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "deleteFocus"
AST_CALLS = "shouldFocusDeleteChatTarget,setDeleteBusy"
AST_BODY = """const pending = deleteFocus.current;
if (!pending) return;
if (!deleteSession) { deleteFocus.current = null; return; }
if (deleteBusy) { deleteFocus.current = "loading"; return; }
if (pending !== "loading") return;
deleteFocus.current = null;
const active = document.activeElement;
const idle = active === null || active === document.body;
const onTrigger = active === deleteButton.current || (active instanceof HTMLElement && active.dataset.deleteChatAction !== undefined);
if (!shouldFocusDeleteChatTarget(deleteButton.current !== null, idle, onTrigger)) return;
deleteButton.current?.focus();"""

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusDeleteChatTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusDeleteChatTarget(present, idle, onTrigger))));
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
        'deleteFocus.current = "wait";',
        "setDeleteBusy(true);",
        "提交时必须先记录回执，再进入忙碌态",
    )
    count += _expect_order(
        component,
        'if (deleteBusy) { deleteFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    deleteFocus.current = null;',
        "删除尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "deleteFocus.current = null;\n    const active = document.activeElement;",
        "deleteButton.current?.focus();",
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
        raise ValueError("Node 删除聊天焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 删除聊天焦点 AST 分析失败，请核对 Node.js 24+ 与 scripts/queue_focus_ast.mjs"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的删除聊天焦点 AST 报告") from None
    if not isinstance(report, dict):
        raise ValueError("Node 返回的删除聊天焦点 AST 报告不是对象")
    if "error" in report:
        raise ValueError(f"删除聊天焦点 AST 分析失败：{report['error']}")
    return report


def _check_ast() -> int:
    report = _run_ast()
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", [])
              if any(item.get("ref") == "deleteFocus" for item in hook.get("firstBindings", []))]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 deleteFocus 的结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            "结算 useLayoutEffect 之前不得有顶层 return")
    _reject(any(any(item.get("ref") == "deleteFocus" for item in nested.get("firstBindings", []))
                for nested in report.get("nestedHooks", [])),
            "结算 useLayoutEffect 不能嵌在函数或条件里")
    if hook.get("body") != AST_BODY:
        raise ValueError("删除结算的语句序列与既有实现不一致")
    assignments = [item for item in report.get("refAssignments", []) if item.get("ref") == "deleteFocus"]
    if len(assignments) != 5:
        raise ValueError(f"deleteFocus.current 必须恰有五处赋值，实际 {len(assignments)}")
    wait = [item for item in assignments if item.get("rhs") == '"wait"'
            and item.get("container") == "confirmDeleteSession" and item.get("hookLine") is None]
    reset_closed = [item for item in assignments if item.get("rhs") == "null"
                    and item.get("ifCondition") == "!deleteSession"]
    loading = [item for item in assignments if item.get("rhs") == '"loading"'
               and item.get("ifCondition") == "deleteBusy"]
    reset_settle = [item for item in assignments if item.get("rhs") == "null"
                    and item.get("ifCondition") is None and item.get("hookLine") == hook.get("line")]
    reset_success = [item for item in assignments if item.get("rhs") == "null"
                     and item.get("container") == "confirmDeleteSession" and item.get("hookLine") is None]
    if len(wait) != 1 or len(reset_closed) != 1 or len(loading) != 1 or len(reset_settle) != 1 or len(reset_success) != 1:
        raise ValueError("删除回执的提交、等待、结算与两处清除必须各有一处")
    calls = [item for item in report.get("calls", []) if item.get("name") == "shouldFocusDeleteChatTarget"]
    if len(calls) != 1 or calls[0].get("args") != ["deleteButton.current !== null", "idle", "onTrigger"] \
            or calls[0].get("hookLine") != hook.get("line"):
        raise ValueError("接管判定必须在结算 useLayoutEffect 内按按钮、空闲与触发标记试算一次")
    busy = [item for item in report.get("calls", [])
            if item.get("name") == "setDeleteBusy" and item.get("args") == ["true"]]
    if len(busy) != 1 or wait[0].get("line", 0) >= busy[0].get("line", 0):
        raise ValueError("提交时必须先记录回执，再进入忙碌态")
    return 9


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    dialog = _read(DIALOG)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        dialog.count("data-delete-chat-action") != 1,
        "删除标记应只出现在「删除聊天」按钮上",
    )
    _reject(
        component.count("shouldFocusDeleteChatTarget(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("deleteFocus.current = null;") != 3,
        "回执只能在关闭弹窗、结算与删除成功关闭前清除",
    )
    _reject(
        "deleteButton.current !== null" not in component,
        "按钮不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.deleteChatAction" not in component,
        "判定必须识别删除按钮上的标记",
    )
    _reject(
        dialog.count("closeDisabled={deleteBusy}") != 1,
        "删除进行中必须恰有一处把忙碌态交给 ModalSurface 禁用关闭入口",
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
        raise ValueError("Node 删除聊天焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 删除聊天焦点试算失败，请核对 Node.js 24+ 与 deleteChatFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的删除聊天焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回删除聊天焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"删除聊天焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"删除聊天焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    heading = "### `check_delete_chat_focus.py`"
    if heading not in docs:
        raise ValueError(f"{DOCS} 缺少 check_delete_chat_focus.py")
    if "(#check_delete_chat_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_delete_chat_focus.py 链接")
    section = docs[docs.index(heading) + len(heading):]
    following = section.find("\n### ")
    if following >= 0:
        section = section[:following]
    if f"共 {structure} 项结构、{behavior} 项行为" not in section:
        raise ValueError(f"{DOCS} 需在 check_delete_chat_focus.py 小节说明检查 {structure} 项结构、{behavior} 项行为")


def check_delete_chat_focus() -> tuple[int, int]:
    structure = _check_structure()
    structure += _check_ast()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_delete_chat_focus()
    except (OSError, ValueError) as error:
        print(f"删除聊天焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"删除聊天焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
