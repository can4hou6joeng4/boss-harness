#!/usr/bin/env python3
"""核对技能创建与保存失败后的键盘焦点。

「新建工作区技能」与「编辑技能」弹窗提交时，按钮在写入期间禁用并显示
「正在创建… / 正在保存…」，焦点从按钮退回弹窗根部；创建或保存失败、按钮
恢复可点击后焦点也不会回来，错误提示反而出现在动作区上方。两个弹窗都在
提交时记录回执，等写入真正进入保存态、再回到终态（失败）后结算：焦点仍在
弹窗根部或该按钮时才把焦点交回提交按钮，用户已移到其它控件时不抢占；
保存成功关闭弹窗的路径沿用现有入口焦点。`skillSubmitFocus.ts` 只表达判定
本身；这里静态核对两个组件与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillSubmitFocus.ts"
CREATE = "apps/desktop/src/renderer/src/components/CreateSkillDialog.tsx"
EDIT = "apps/desktop/src/renderer/src/components/EditSkillDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 技能创建或保存失败后是否把键盘焦点交回提交按钮。",
    "export function shouldFocusSkillSubmit(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusSkillSubmit } from "../data/skillSubmitFocus";',
    "/** 提交回执：写入期间按钮被禁用，结束后（含失败）恢复时把焦点交回提交按钮。 */",
    'const submitFocus = useRef<"wait" | "loading" | null>(null);',
    "const pending = submitFocus.current;",
    'if (saving) { submitFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "submitFocus.current = null;",
    "const active = document.activeElement;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.skillSubmit !== undefined;",
    'const button = rootRef.current?.querySelector<HTMLButtonElement>("[data-skill-submit]") ?? null;',
    "if (!shouldFocusSkillSubmit(button !== null && !button.disabled, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [saving]);",
    '<div className="dialog-form skill-editor-form" ref={rootRef}>',
)

CREATE_BUTTON = 'data-skill-submit onClick={() => { void submit(); }} disabled={!canSave}>{saving ? "正在创建…" : "创建技能"}'
EDIT_BUTTON = 'data-skill-submit onClick={() => { void submit(); }} disabled={!canSave}>{saving ? "正在保存…" : changed ? "保存修改" : "没有修改"}'

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusSkillSubmit } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusSkillSubmit(present, idle, onTrigger))));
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
    create = _read(CREATE)
    edit = _read(EDIT)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, create, CREATE)
    count += _expect(COMPONENT_FRAGMENTS, edit, EDIT)
    count += _expect((CREATE_BUTTON,), create, CREATE)
    count += _expect((EDIT_BUTTON,), edit, EDIT)

    for path, text in ((CREATE, create), (EDIT, edit)):
        count += _expect_order(
            text,
            'submitFocus.current = "wait";',
            "setSaving(true);",
            f"{path} 提交时必须先记录回执，再进入保存态",
        )
        count += _expect_order(
            text,
            'if (pending !== "loading") return;',
            "submitFocus.current = null;",
            f"{path} 写入尚未真正进入保存态前必须等待，不能提前消费回执",
        )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    for path in (CREATE, EDIT):
        component = _read(path)
        _reject(
            component.count("data-skill-submit") != 2,
            f"{path} 标记应只出现在提交按钮与其定位选择器上",
        )
        _reject(
            component.count("shouldFocusSkillSubmit(") != 1,
            f"{path} 是否接管的判定只能经由纯函数试算一次",
        )
        _reject(
            component.count('submitFocus.current = "loading";') != 1,
            f"{path} 进入保存态的回执只记录一次",
        )
        _reject(
            component.count('submitFocus.current = "wait";') != 1,
            f"{path} 点击只能记录一次等待回执",
        )
        _reject(
            component.count("submitFocus.current = null;") != 1,
            f"{path} 回执只应在结算一处清除",
        )
        _reject(
            'if (pending !== "loading") return;' not in component,
            f"{path} 必须见过写入进入保存态，才能在回到终态时结算",
        )
        _reject(
            "button !== null && !button.disabled" not in component,
            f"{path} 按钮不可用时不能把焦点交给它",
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
        raise ValueError("Node 技能提交焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 技能提交焦点试算失败，请核对 Node.js 24+ 与 skillSubmitFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的技能提交焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回技能提交焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"技能提交焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"技能提交焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_skill_submit_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_submit_focus.py")
    if "(#check_skill_submit_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_skill_submit_focus.py 链接")
    if "共 40 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_submit_focus.py 检查 40 项结构、6 项行为")


def check_skill_submit_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_submit_focus()
    except (OSError, ValueError) as error:
        print(f"技能提交焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能提交焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
