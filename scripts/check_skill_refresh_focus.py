#!/usr/bin/env python3
"""核对刷新技能目录后的键盘焦点。

点击工具栏「刷新技能目录」后按钮进入禁用并显示「正在读取…」，刷新期间焦点从
按钮退回页面根部；目录读取进入终态、按钮恢复后焦点也不会回来。`WorkspaceSkills.tsx`
在点击时记录回执，等目录真正进入加载态、再回到终态（成功、空或失败）后结算：
焦点仍在页面根部或该按钮时才把焦点交回，用户已把焦点移到别处时不抢占。
`skillFocusAfterRefresh.ts` 只表达判定本身；这里静态核对模块与接线，并用 Node
加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillFocusAfterRefresh.ts"
PANEL = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 技能目录刷新完成、按钮恢复后是否把键盘焦点交回「刷新技能目录」。",
    "export function shouldFocusRefreshedSkill(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

PANEL_FRAGMENTS = (
    'import { shouldFocusRefreshedSkill } from "../data/skillFocusAfterRefresh";',
    "/** 手动刷新目录回执：刷新期间按钮被禁用，目录回到终态后把焦点交回该按钮。 */",
    'const refreshFocus = useRef<{ phase: "wait" | "loading" } | null>(null);',
    "const pending = refreshFocus.current;",
    'if (props.state === "loading") { refreshFocus.current = { phase: "loading" }; return; }',
    'if (pending.phase !== "loading") return;',
    "const onTrigger = active instanceof HTMLElement && active.dataset.skillRefresh !== undefined;",
    'const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-refresh]") ?? null;',
    "if (!shouldFocusRefreshedSkill(button !== null, active === null || active === document.body, onTrigger)) return;",
    "button?.focus();",
    "}, [props.state]);",
    'data-skill-refresh onClick={() => { refreshFocus.current = { phase: "wait" }; props.onRefresh(); }}',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusRefreshedSkill } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusRefreshedSkill(present, idle, onTrigger))));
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
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)

    count += _expect_order(
        panel,
        'refreshFocus.current = { phase: "wait" };',
        "props.onRefresh();",
        "点击时必须先记录回执，再触发目录刷新",
    )
    count += _expect_order(
        panel,
        'if (pending.phase !== "loading") return;',
        "refreshFocus.current = null;",
        "目录尚未真正进入读取前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        panel,
        'const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-refresh]") ?? null;',
        "button?.focus();",
        "先定位刷新按钮，再按纯函数结论决定是否聚焦",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("data-skill-refresh") != 2,
        "标记应只出现在「刷新技能目录」按钮与其定位选择器上，避免把其它按钮当作回执落点",
    )
    _reject(
        panel.count("shouldFocusRefreshedSkill(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        panel.count('refreshFocus.current = { phase: "wait" };') != 1,
        "点击只能记录一次等待回执",
    )
    _reject(
        panel.count('refreshFocus.current = { phase: "loading" };') != 1,
        "进入加载态的回执只记录一次",
    )
    _reject(
        'if (pending.phase !== "loading") return;' not in panel,
        "必须见过目录进入加载态，才能在回到终态时结算",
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
        raise ValueError("Node 刷新技能目录焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 刷新技能目录焦点试算失败，请核对 Node.js 24+ 与 skillFocusAfterRefresh.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的刷新技能目录焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回刷新技能目录焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"刷新技能目录焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"刷新技能目录焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_skill_refresh_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_refresh_focus.py")
    if "(#check_skill_refresh_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_skill_refresh_focus.py 链接")
    if "共 21 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_refresh_focus.py 检查 21 项结构、6 项行为")


def check_skill_refresh_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_refresh_focus()
    except (OSError, ValueError) as error:
        print(f"刷新技能目录焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"刷新技能目录焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
