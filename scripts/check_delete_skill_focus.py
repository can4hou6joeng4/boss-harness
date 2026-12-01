#!/usr/bin/env python3
"""核对「删除技能」失败后的键盘焦点。

删除技能确认弹窗的「删除技能」按钮在删除期间禁用，焦点从按钮退回页面
根部；删除成功会关闭弹窗并沿用既有的列表焦点，但删除失败（目录里还有
其它文件、摘要已变化或内核报错）时弹窗保留、按钮恢复，焦点不会回来。
`DeleteSkillDialog.tsx` 在提交时记录回执，等 `deleting` 真正进入忙碌态、
再回到终态后结算：触发按钮存在且焦点仍在页面根部或动作区时把焦点交回
「删除技能」；删除成功在关闭前清除回执，不覆盖既有列表焦点；用户已移
到别处时不抢占。`deleteSkillFocus.ts` 只表达判定本身；这里静态核对模块
与接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/deleteSkillFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/DeleteSkillDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 删除技能失败后的键盘焦点。",
    "export function shouldFocusDeleteSkillAction(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusDeleteSkillAction } from "../data/deleteSkillFocus";',
    "/** 删除回执：删除期间按钮禁用，失败后把焦点交回「删除技能」。 */",
    'const actionFocus = useRef<"wait" | "loading" | null>(null);',
    'if (deleting) { actionFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "actionFocus.current = null;",
    "const onAction = active === button || (active instanceof HTMLElement && active.dataset.skillDeleteAction !== undefined);",
    "if (!shouldFocusDeleteSkillAction(button !== null, active === null || active === document.body, onAction)) return;",
    "button?.focus();",
    "}, [deleting]);",
    'actionFocus.current = "wait";',
    "data-skill-delete-action",
    "// 删除成功会关闭弹窗并沿用既有列表焦点，这里不结算。\n      actionFocus.current = null;\n      props.onDeleted(props.skill.id);",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusDeleteSkillAction } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusDeleteSkillAction(present, idle, onTrigger))));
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
        'actionFocus.current = "wait";',
        "setDeleting(true);",
        "提交时必须先记录回执，再进入忙碌态",
    )
    count += _expect_order(
        component,
        'if (deleting) { actionFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    actionFocus.current = null;',
        "删除尚未真正进入忙碌态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "actionFocus.current = null;\n    const button = deleteButton.current;",
        "button?.focus();",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-skill-delete-action") != 1,
        "删除标记应只出现在「删除技能」按钮上",
    )
    _reject(
        component.count("shouldFocusDeleteSkillAction(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("actionFocus.current = null;") != 2,
        "回执只能在删除成功关闭前与结算两处清除",
    )
    _reject(
        "button !== null" not in component,
        "按钮不存在时不能把焦点交给它",
    )
    _reject(
        "dataset.skillDeleteAction" not in component,
        "判定必须识别功能按钮上的标记",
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
        raise ValueError("Node 删除技能焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 删除技能焦点试算失败，请核对 Node.js 24+ 与 deleteSkillFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的删除技能焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回删除技能焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"删除技能焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"删除技能焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_delete_skill_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_delete_skill_focus.py")
    if "(#check_delete_skill_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_delete_skill_focus.py 链接")
    if "共 22 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_delete_skill_focus.py 检查 22 项结构、6 项行为")


def check_delete_skill_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_delete_skill_focus()
    except (OSError, ValueError) as error:
        print(f"删除技能焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"删除技能焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
