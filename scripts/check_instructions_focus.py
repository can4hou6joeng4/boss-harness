#!/usr/bin/env python3
"""核对工作区说明编辑器打开、关闭、保存与重新读取后的键盘焦点。

工作区常驻说明使用内联编辑器：在上下文面板打开会卸载「编辑」入口，正文读取
期间输入框禁用；关闭会卸载「编辑」与「保存」按钮，焦点退回页面根部；保存期间
「保存」按钮被禁用并显示「正在保存…」，完成（含失败）后焦点也不会回来。
`ContextPanel.tsx` 在打开时请求编辑器自动聚焦，关闭时记录回执，等编辑入口重新
出现且可用后结算，入口不可用时回退到仍可用的「刷新预算」按钮；
`WorkspaceInstructionsSection.tsx` 在关闭时记录回执，等编辑入口重新出现且可用后
结算；`WorkspaceInstructionsEditor.tsx` 在打开时等正文读取完成、输入框可用后聚焦
正文，在保存或重新读取开始时记录回执，等结束、按钮恢复后结算（含失败）。各处都只在
焦点仍位于页面根部或目标按钮时接管，用户已移到别处时不抢占。`instructionsFocus.ts`
只表达判定本身；这里静态核对模块与三处接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/instructionsFocus.ts"
SECTION = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx"
EDITOR = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
PANEL = "apps/desktop/src/renderer/src/components/ContextPanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 工作区说明的编辑入口或保存按钮重新出现后是否把键盘焦点交回。",
    "export function shouldFocusInstructionsEntry(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
    " * 关闭上下文面板内联编辑器后把焦点交给谁：入口按钮优先，",
    " * 入口按钮不存在或仍不可用时回退到面板内仍可用的按钮。",
    "export function instructionsReopenTarget(",
    "  entryReady: boolean,",
    "  fallbackReady: boolean,",
    '): "entry" | "fallback" | "none" {',
    '  if (entryReady) return "entry";',
    '  return fallbackReady ? "fallback" : "none";',
)

SECTION_FRAGMENTS = (
    'import { shouldFocusInstructionsEntry } from "../data/instructionsFocus";',
    "/** 关闭内联编辑器回执：编辑入口重新出现且可用后把焦点交回该按钮。 */",
    "const closeFocus = useRef(false);",
    "data-instructions-edit",
    "onClose={() => { closeFocus.current = true; setEditing(false); }}",
    "if (editing || !closeFocus.current) return;",
    "if (!props.editable || !props.connected || reading) return;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.instructionsEdit !== undefined;",
    'const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-instructions-edit]") ?? null;',
    "if (!shouldFocusInstructionsEntry(button !== null, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [editing, reading, props.editable, props.connected]);",
)

EDITOR_FRAGMENTS = (
    'import { shouldFocusInstructionsEntry } from "../data/instructionsFocus";',
    "  /** 从上下文面板打开时，正文读取完成且输入框可用后把焦点放进正文。 */",
    "  autoFocus?: boolean;",
    "/** 保存回执：按钮在保存期间禁用，结束（含失败）后恢复时把焦点交回该按钮。 */",
    "/** 重新读取回执：按钮在读取期间禁用，结束（含失败）后恢复时把焦点交回该按钮。 */",
    "/** 打开回执：只在父级显式传入 autoFocus 时生效，等待正文读取完成。 */",
    "const focusOnOpen = useRef(false);",
    "const textareaRef = useRef<HTMLTextAreaElement>(null);",
    "const saveFocus = useRef(false);",
    "const reloadFocus = useRef(false);",
    "const rootRef = useRef<HTMLDivElement>(null);",
    "if (!props.open) { focusOnOpen.current = false; return; }",
    "if (props.autoFocus) focusOnOpen.current = true;",
    "saveFocus.current = true;",
    "if (!saveFocus.current || saving) return;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.instructionsSave !== undefined;",
    'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-instructions-save]") ?? null;',
    "if (!shouldFocusInstructionsEntry(button !== null, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [saving, info, loading]);",
    "if (!reloadFocus.current) setLoading(false);",
    "if (!reloadFocus.current || loading || saving || !props.connected) return;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.instructionsReload !== undefined;",
    'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-instructions-reload]") ?? null;',
    "if (!shouldFocusInstructionsEntry(button !== null && !button.disabled,",
    "active === null || active === document.body, onTrigger)) return;",
    "reloadFocus.current = false;",
    "}, [loading, saving, props.connected]);",
    "reloadFocus.current = true;",
    "if (!focusOnOpen.current || !props.open) return;",
    "if (loading || saving || !props.connected || info === null) return;",
    "if (active !== null && active !== document.body) return;",
    "textareaRef.current?.focus();",
    "}, [loading, saving, props.connected, info, props.open]);",
    "data-instructions-save",
    'data-instructions-reload onClick={reload} disabled={loading || saving || !props.connected}>{loading ? "正在读取…" : "重新读取"}</button>',
    "ref={textareaRef}",
    '<div className="context-panel-instructions-editor workspace-instructions-editor-surface" ref={rootRef} role="group" aria-label="工作区常驻说明编辑器" tabIndex={-1}>',
)

PANEL_FRAGMENTS = (
    'import { instructionsReopenTarget, shouldFocusInstructionsEntry } from "../data/instructionsFocus";',
    "/** 关闭内联编辑器回执：入口按钮重新出现且可用后把焦点交回该按钮。 */",
    "const instructionsCloseFocus = useRef(false);",
    "const instructionsEditButton = useRef<HTMLButtonElement | null>(null);",
    "instructionsCloseFocus.current = true;",
    "if (editingInstructions || !instructionsCloseFocus.current) return;",
    "if (!props.isOpen) { instructionsCloseFocus.current = false; return; }",
    "const onTrigger = active instanceof HTMLElement && active.dataset.instructionsEdit !== undefined;",
    "const entry = instructionsEditButton.current;",
    'const fallback = actionButtons.current.get("refresh") ?? null;',
    "const plan = instructionsReopenTarget(entry !== null && !entry.disabled, fallback !== null && !fallback.disabled);",
    'const target = plan === "entry" ? entry : plan === "fallback" ? fallback : null;',
    "if (!shouldFocusInstructionsEntry(target !== null, active === null || active === document.body, onTrigger)) return;",
    "}, [editingInstructions, props.isOpen]);",
    "ref={instructionsEditButton}",
    "autoFocus",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusInstructionsEntry, instructionsReopenTarget } = await import(pathToFileURL(process.argv[1]).href);
const focus = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
const target = [
  [true, true],
  [true, false],
  [false, true],
  [false, false],
];
process.stdout.write(JSON.stringify({
  focus: focus.map(([present, idle, onTrigger]) => shouldFocusInstructionsEntry(present, idle, onTrigger)),
  target: target.map(([entryReady, fallbackReady]) => instructionsReopenTarget(entryReady, fallbackReady)),
}));
"""

EXPECTED_FOCUS = (True, True, False, False, True, False)
EXPECTED_TARGET = ("entry", "entry", "fallback", "none")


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
    section = _read(SECTION)
    editor = _read(EDITOR)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(SECTION_FRAGMENTS, section, SECTION)
    count += _expect(EDITOR_FRAGMENTS, editor, EDITOR)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

    count += _expect_order(
        section,
        "closeFocus.current = true;",
        "setEditing(false);",
        "关闭回执必须在收起编辑器之前记录",
    )
    count += _expect_order(
        editor,
        "saveFocus.current = true;",
        "setSaving(true);",
        "保存回执必须在进入保存态之前记录",
    )
    count += _expect_order(
        editor,
        'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-instructions-save]") ?? null;',
        "button?.focus();",
        "先定位保存按钮，再按纯函数结论决定是否聚焦",
    )
    count += _expect_order(
        editor,
        "reloadFocus.current = true;",
        "setLoading(true);",
        "重新读取回执必须在进入读取态之前记录",
    )
    count += _expect_order(
        editor,
        "reloadFocus.current = true;",
        "setReloadVersion(previous => previous + 1);",
        "记录重新读取回执后必须触发读取版本",
    )
    count += _expect_order(
        editor,
        "if (!reloadFocus.current || loading || saving || !props.connected) return;",
        "reloadFocus.current = false;",
        "重新读取仍在进行时不能结算焦点回执",
    )
    count += _expect_order(
        editor,
        'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-instructions-reload]") ?? null;',
        "button?.focus();",
        "先定位重新读取按钮，再按纯函数结论决定是否聚焦",
    )
    count += _expect_order(
        panel,
        "instructionsCloseFocus.current = true;",
        "setEditingInstructions(false);",
        "上下文面板关闭回执必须在收起编辑器之前记录",
    )
    count += _expect_order(
        panel,
        "const plan = instructionsReopenTarget(",
        "if (!shouldFocusInstructionsEntry(target !== null",
        "先按纯函数选定目标，再决定是否接管",
    )
    count += _expect_order(
        panel,
        "if (!shouldFocusInstructionsEntry(target !== null",
        "target?.focus();",
        "先判定是否接管，再聚焦所选目标",
    )
    count += _expect_order(
        editor,
        "if (loading || saving || !props.connected || info === null) return;",
        "textareaRef.current?.focus();",
        "正文读取完成且可用后才聚焦输入框",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    section = _read(SECTION)
    editor = _read(EDITOR)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        section.count("data-instructions-edit") != 2,
        "编辑入口标记应只出现在按钮与其定位选择器上",
    )
    _reject(
        editor.count("data-instructions-save") != 2,
        "保存按钮标记应只出现在按钮与其定位选择器上",
    )
    _reject(
        editor.count("data-instructions-reload") != 2,
        "重新读取按钮标记应只出现在按钮与其定位选择器上",
    )
    _reject(
        section.count("shouldFocusInstructionsEntry(") != 1,
        "关闭路径的是否接管判定只能经由纯函数试算一次",
    )
    _reject(
        editor.count("shouldFocusInstructionsEntry(") != 2,
        "保存与重新读取路径的是否接管判定应各经由纯函数试算一次",
    )
    _reject(
        section.count("closeFocus.current = true") != 1,
        "关闭回执只能记录一次",
    )
    _reject(
        editor.count("saveFocus.current = true") != 1,
        "保存回执只能记录一次",
    )
    _reject(
        editor.count("reloadFocus.current = true") != 1,
        "重新读取回执只能记录一次",
    )
    _reject(
        editor.count("reloadFocus.current = false") != 2,
        "重新读取回执只能在关闭或读取结算时清除",
    )
    _reject(
        "if (editing || !closeFocus.current) return;" not in section,
        "编辑器仍打开时不能结算关闭回执",
    )
    _reject(
        "if (!saveFocus.current || saving) return;" not in editor,
        "保存仍在进行时不能结算保存回执",
    )
    _reject(
        "if (!reloadFocus.current || loading || saving || !props.connected) return;" not in editor,
        "重新读取仍在进行时不能结算读取回执",
    )
    _reject(
        panel.count("shouldFocusInstructionsEntry(") != 1,
        "上下文面板关闭路径的是否接管判定只能经由纯函数试算一次",
    )
    _reject(
        panel.count("instructionsReopenTarget(") != 1,
        "关闭后的目标选择只能经由纯函数试算一次",
    )
    _reject(
        panel.count("instructionsCloseFocus.current = true") != 1,
        "上下文面板关闭回执只能记录一次",
    )
    _reject(
        panel.count("autoFocus") != 1,
        "自动聚焦只能作为属性传给内联编辑器",
    )
    _reject(
        panel.count("ref={instructionsEditButton}") != 1,
        "编辑入口标记只能挂在一个按钮上",
    )
    _reject(
        "autoFocus" in section,
        "技能与工具页的编辑器不应强制自动聚焦",
    )
    _reject(
        editor.count("focusOnOpen.current = true") != 1,
        "打开回执只能记录一次",
    )
    _reject(
        "if (props.autoFocus) focusOnOpen.current = true;" not in editor,
        "打开回执必须由父级显式开启自动聚焦",
    )
    _reject(
        editor.count("textareaRef.current?.focus();") != 1,
        "正文输入框只能在打开结算时聚焦一次",
    )
    _reject(
        editor.count("ref={textareaRef}") != 1,
        "正文输入框标记只能挂在一个元素上",
    )


def _run_node(target: Path) -> dict:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 工作区说明焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 工作区说明焦点试算失败，请核对 Node.js 24+ 与 instructionsFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的工作区说明焦点结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回工作区说明焦点对象")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    total = 0
    for key, expected in (("focus", EXPECTED_FOCUS), ("target", EXPECTED_TARGET)):
        values = actual.get(key)
        if not isinstance(values, list):
            raise ValueError(f"Node 未返回工作区说明焦点 {key} 列表")
        if len(values) != len(expected):
            raise ValueError(f"工作区说明焦点 {key} 用例数量变化：期望 {len(expected)}，实际 {len(values)}")
        for index, (got, want) in enumerate(zip(values, expected)):
            if got != want:
                raise ValueError(f"工作区说明焦点 {key} 第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
        total += len(expected)
    return total


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_instructions_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_instructions_focus.py")
    if "(#check_instructions_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_instructions_focus.py 链接")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(
            f"{DOCS} 需说明 check_instructions_focus.py 检查 {structure} 项结构、{behavior} 项行为"
        )


def check_instructions_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_instructions_focus()
    except (OSError, ValueError) as error:
        print(f"工作区说明焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工作区说明焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
