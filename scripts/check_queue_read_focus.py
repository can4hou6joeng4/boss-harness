#!/usr/bin/env python3
"""核对队列项读取完整输入失败后的键盘焦点。

队列里正文被截断的条目会显示「查看完整输入」与「编辑」按钮。读取完整输入期间
两个按钮都被禁用，Chromium 把焦点移回页面根部；读取成功会打开对话框由
`ModalSurface` 接管焦点，读取失败（或读取后发现条目已不再排队）不会打开对话
框，`reading` 复位后按钮重新可用，焦点却留在页面根部。`QueuePanel.tsx` 在两条
读取路径进入读取态前记录失败回执，等 `reading` 回到 null 且没有打开对话框时结
算：原触发按钮重新可用就交回它，条目已离开或按钮仍不可用时交给队列「刷新」按
钮，两者都不可用时不移动焦点；读取期间用户已把焦点移到别处时不抢占。
`queueReadFocus.ts` 只表达落点判定本身；这里用共享 AST 分析器固定面板的结算与
回执接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueReadFocus.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
AST_SCRIPT = "scripts/queue_focus_ast.mjs"
AST_REFS = "readFailureFocus"
AST_CALLS = "setReading,queueReadFailureFocusTarget"
AST_WATCH = "queueReadFailureFocusTarget"

AST_READ_BODY = """\
const pending = readFailureFocus.current;
if (!pending || reading !== null) return;
readFailureFocus.current = null;
if (viewing !== null || editing !== null) return;
const active = document.activeElement;
if (active !== null && active !== document.body) return;
const selector = pending.kind === "view" ? `[data-queue-view="${pending.id}"]` : `[data-queue-edit="${pending.id}"]`;
const trigger = removeListRef.current?.querySelector<HTMLButtonElement>(selector) ?? null;
const refresh = removeListRef.current?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh") ?? null;
const target = queueReadFailureFocusTarget(trigger !== null && !trigger.disabled, refresh !== null && !refresh.disabled);
if (target === "trigger") trigger?.focus();
else if (target === "refresh") refresh?.focus();"""

DATA_FRAGMENTS = (
    " * 读取完整输入失败后要接管的键盘位置。",
    "export function queueReadFailureFocusTarget(",
    '  if (triggerPresent) return "trigger";',
    '  if (refreshPresent) return "refresh";',
    '  return "none";',
)

PANEL_FRAGMENTS = (
    'import { queueReadFailureFocusTarget } from "../data/queueReadFocus";',
    "/** 读取完整输入失败回执：读取期间触发按钮被禁用，失败后把焦点交回它或队列刷新按钮。 */",
    'const readFailureFocus = useRef<{ id: string; kind: "view" | "edit" } | null>(null);',
    'readFailureFocus.current = { id: item.id, kind: "view" };',
    'readFailureFocus.current = { id: item.id, kind: "edit" };',
    "if (!pending || reading !== null) return;",
    "if (viewing !== null || editing !== null) return;",
    "if (active !== null && active !== document.body) return;",
    "}, [reading, viewing, editing, items]);",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueReadFailureFocusTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true],
  [true, false],
  [false, true],
  [false, false],
];
process.stdout.write(JSON.stringify(cases.map(([triggerPresent, refreshPresent]) => queueReadFailureFocusTarget(triggerPresent, refreshPresent))));
"""

EXPECTED = ("trigger", "trigger", "refresh", "none")


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ValueError(message)


def _run_ast() -> dict:
    try:
        result = subprocess.run(
            ["node", str(ROOT / AST_SCRIPT), str(ROOT / PANEL), "QueuePanel", AST_REFS, AST_CALLS, AST_WATCH],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 队列读取焦点 AST 分析超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列读取焦点 AST 分析失败，请核对 Node.js 24+ 与 scripts/queue_focus_ast.mjs"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列读取焦点 AST 报告") from None
    if not isinstance(report, dict):
        raise ValueError("Node 返回的队列读取焦点 AST 报告不是对象")
    if "error" in report:
        raise ValueError(f"队列读取焦点 AST 分析失败：{report['error']}")
    return report


def _check_hook(report: dict) -> dict:
    if report.get("hookImportSource") != "react":
        raise ValueError("useLayoutEffect 必须从 react 导入")
    if report.get("hookLocalNames") != ["useLayoutEffect"]:
        raise ValueError("useLayoutEffect 只能有一个未改名的导入")
    _reject(bool(report.get("hookShadowDeclarations")), "组件内不得遮蔽 useLayoutEffect")
    direct = [hook for hook in report.get("directHooks", [])
              if any(item.get("ref") == "readFailureFocus" for item in hook.get("firstBindings", []))]
    if len(direct) != 1:
        raise ValueError(f"必须恰有一处直接读取 readFailureFocus 的失败结算 useLayoutEffect，实际 {len(direct)}")
    hook = direct[0]
    _reject(any(item.get("line", 0) < hook.get("line", 0) for item in report.get("topLevelReturns", [])),
            "读取失败结算 useLayoutEffect 之前不得有顶层 return")
    panel_return = report.get("panelReturnLine")
    if panel_return is None or hook.get("line", 0) >= panel_return:
        raise ValueError("读取失败结算 useLayoutEffect 必须先于面板卸载早退")
    _reject(any(any(item.get("ref") == "readFailureFocus" for item in nested.get("firstBindings", []))
                for nested in report.get("nestedHooks", [])),
            "读取失败结算 useLayoutEffect 不能嵌在函数或条件里")
    return hook


def _check_ast(report: dict) -> int:
    hook = _check_hook(report)
    if hook.get("body") != AST_READ_BODY:
        raise ValueError("读取失败结算的语句序列与既有实现不一致")
    assignments = [item for item in report.get("refAssignments", []) if item.get("ref") == "readFailureFocus"]
    if len(assignments) != 3:
        raise ValueError(f"readFailureFocus.current 必须恰有三处赋值，实际 {len(assignments)}")
    view = [item for item in assignments if item.get("rhs") == '{ id: item.id, kind: "view" }']
    edit = [item for item in assignments if item.get("rhs") == '{ id: item.id, kind: "edit" }']
    reset = [item for item in assignments if item.get("rhs") == "null"]
    if (len(view) != 1 or view[0].get("container") != "showFullInput"
            or view[0].get("ifCondition") is not None or view[0].get("hookLine") is not None):
        raise ValueError("查看路径必须在 showFullInput 进入读取态前记录失败回执")
    if (len(edit) != 1 or edit[0].get("container") != "startEditing"
            or edit[0].get("ifCondition") is not None or edit[0].get("hookLine") is not None):
        raise ValueError("编辑路径必须在 startEditing 进入读取态前记录失败回执")
    if len(reset) != 1 or reset[0].get("hookLine") != hook.get("line"):
        raise ValueError("失败回执必须在结算 useLayoutEffect 入口清空一次")
    targets = [item for item in report.get("calls", []) if item.get("name") == "queueReadFailureFocusTarget"]
    if len(targets) != 1:
        raise ValueError(f"queueReadFailureFocusTarget 必须恰有 1 次调用，实际 {len(targets)}")
    target = targets[0]
    if (target.get("hookLine") != hook.get("line")
            or target.get("args") != ["trigger !== null && !trigger.disabled", "refresh !== null && !refresh.disabled"]):
        raise ValueError("目标选择必须在结算 useLayoutEffect 内按触发按钮与刷新按钮的可用性试算")
    reads = [item for item in report.get("calls", []) if item.get("name") == "setReading"]
    item_reads = [item for item in reads if item.get("args") == ["item.id"]]
    null_reads = [item for item in reads if item.get("args") == ["null"]]
    if len(reads) != 4 or len(item_reads) != 2 or len(null_reads) != 2:
        raise ValueError(f"setReading 必须恰有 2 次进入读取、2 次复位，实际 {len(reads)} 次")

    def read_line(container: str) -> int:
        calls = [call for call in item_reads if call.get("container") == container]
        if len(calls) != 1:
            raise ValueError(f"{container} 必须恰有一次进入读取态的 setReading 调用，实际 {len(calls)}")
        return calls[0].get("line", 0)

    if view[0].get("line", 0) >= read_line("showFullInput"):
        raise ValueError("查看路径的失败回执必须先于进入读取态")
    if edit[0].get("line", 0) >= read_line("startEditing"):
        raise ValueError("编辑路径的失败回执必须先于进入读取态")
    views = [element for element in report.get("jsxElements", [])
             if "data-queue-view" in element.get("attributes", {})]
    if len(views) != 1:
        raise ValueError(f"「查看完整输入」按钮必须恰有一处渲染，实际 {len(views)}")
    view_button = views[0]
    if (view_button.get("tag") != "button" or view_button.get("attributes", {}).get("data-queue-view") != "item.id"
            or "showFullInput(item)" not in view_button.get("handlers", {}).get("onClick", "")):
        raise ValueError("「查看完整输入」按钮必须携带条目 id 并调用 showFullInput")
    edits = [element for element in report.get("jsxElements", [])
             if "data-queue-edit" in element.get("attributes", {})]
    if len(edits) != 1:
        raise ValueError(f"「编辑」按钮必须恰有一处渲染，实际 {len(edits)}")
    edit_button = edits[0]
    if (edit_button.get("tag") != "button" or edit_button.get("attributes", {}).get("data-queue-edit") != "item.id"
            or "startEditing(item)" not in edit_button.get("handlers", {}).get("onClick", "")):
        raise ValueError("「编辑」按钮必须携带条目 id 并调用 startEditing")
    imports = report.get("importSources", {})
    if imports.get("queueReadFailureFocusTarget") != "../data/queueReadFocus":
        raise ValueError("queueReadFailureFocusTarget 必须从对应模块导入")
    _reject(any(item.get("name") == "queueReadFailureFocusTarget"
                for item in report.get("watchShadowDeclarations", [])),
            "结算依赖的纯函数不得被组件内的同名声明遮蔽")
    return 21


def _check_structure() -> int:
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(PANEL_FRAGMENTS, _read(PANEL), PANEL)
    count += _check_ast(_run_ast())
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("queueReadFailureFocusTarget(") != 1,
        "读取失败落点只能经由 queueReadFailureFocusTarget 试算一次",
    )
    _reject(
        panel.count("readFailureFocus.current = null;") != 1,
        "失败回执应在结算 effect 入口消费一次",
    )
    _reject(
        'readFailureFocus.current = { id: item.id, kind: "view" };' not in panel
        or 'readFailureFocus.current = { id: item.id, kind: "edit" };' not in panel,
        "查看与编辑两条读取路径都必须记录失败回执",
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
        raise ValueError("Node 队列读取焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 队列读取焦点试算失败，请核对 Node.js 24+ 与 queueReadFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列读取焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回队列读取焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列读取焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列读取焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_queue_read_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_read_focus.py")
    if "(#check_queue_read_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_read_focus.py 链接")
    if "共 35 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_read_focus.py 检查 35 项结构、4 项行为")


def check_queue_read_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_read_focus()
    except (OSError, ValueError) as error:
        print(f"队列读取焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列读取焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
