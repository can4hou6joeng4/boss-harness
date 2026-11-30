#!/usr/bin/env python3
"""核对技能删除成功后的键盘焦点落点。

`skillFocusAfterDelete.ts` 沿删除前顺序优先返回下一个仍有技能行的条目，其次前一个，
没有其它技能时返回 undefined。
`WorkspaceSkills.tsx` 收到删除回执时先记录删除前顺序，等目录刷新真正移除该技能后
再结算；详情区按钮或页面根部才接管，用户已把焦点移到别处时不抢占，没有技能行时
回到工具栏第一个可用按钮。删除回执由 `WorkspaceSkillDialogs.tsx` 在删除成功时上报，
经 `AppShell.tsx` 与 `WorkspacePages.tsx` 传到技能页。
这里静态核对模块与各层接线，并用 Node 加载真实纯函数试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillFocusAfterDelete.ts"
PANEL = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DIALOGS = "apps/desktop/src/renderer/src/components/WorkspaceSkillDialogs.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 技能删除成功且目录刷新移除该技能后要接管的键盘位置。",
    " * 沿删除前顺序优先选下一个仍有技能行的条目，其次前一个；删除前顺序缺失时回退",
    "export function skillFocusAfterDelete(",
    "const candidates = current.filter(id => id !== deleted);",
    "if (!candidates.length) return undefined;",
    "const index = previous.indexOf(deleted);",
    "return candidates[0];",
)

PANEL_FRAGMENTS = (
    'import { skillFocusAfterDelete } from "../data/skillFocusAfterDelete";',
    "const listRef = useRef<HTMLDivElement>(null);",
    "const sectionRef = useRef<HTMLElement>(null);",
    "const deleteFocus = useRef<{ id: string; order: string[]; token: number } | null>(null);",
    "const lastDeleteToken = useRef(0);",
    "if (mutation && mutation.token !== lastDeleteToken.current) {",
    "deleteFocus.current = { id: mutation.id, order: props.skills.map(skill => skill.id), token: mutation.token };",
    "if (!pending || props.skills.some(skill => skill.id === pending.id)) return;",
    'const inDetail = active instanceof HTMLElement && active.closest(".workspace-skill-detail") !== null;',
    "if (active !== null && active !== document.body && active.isConnected && !inDetail) return;",
    "const target = skillFocusAfterDelete(pending.order, ids, pending.id);",
    "buttons.find(button => button.dataset.skillId === target)?.focus();",
    "data-skill-id={skill.id}",
    'sectionRef.current?.querySelector<HTMLButtonElement>(".workspace-skill-tools button:not(:disabled)")?.focus();',
)

DIALOGS_FRAGMENTS = (
    "onSkillDeleted?: (id: string) => void;",
    "onSkillDeleted?.(id);",
)

SHELL_FRAGMENTS = (
    "const [skillDeleted, setSkillDeleted] = useState<{ id: string; token: number } | null>(null);",
    "onSkillDeleted={id => setSkillDeleted(previous => ({ id, token: (previous?.token ?? 0) + 1 }))}",
    "deletedSkill={skillDeleted}",
)

PAGES_FRAGMENTS = (
    "deletedSkill?: { id: string; token: number } | null;",
    "deletedSkill={deletedSkill}",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { skillFocusAfterDelete } = await import(pathToFileURL(process.argv[1]).href);
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[2]).href);
const cases = [
  [["a", "b", "c"], ["a", "c"], "b"],
  [["a", "b", "c"], ["a", "b"], "c"],
  [["a", "b", "c"], ["b", "c"], "a"],
  [["a", "b"], [], "a"],
  [["a"], ["x"], "a"],
];
for (const [index, [previous, current, deleted]] of cases.entries()) {
  const skill = skillFocusAfterDelete(previous, current, deleted) ?? null;
  const removal = queueFocusAfterRemoval(previous, current, deleted) ?? null;
  if (skill !== removal) throw new Error(`技能与队列回退第 ${index + 1} 个用例不一致：${skill} / ${removal}`);
}
process.stdout.write(JSON.stringify(cases.map(([previous, current, deleted]) => skillFocusAfterDelete(previous, current, deleted) ?? null)));
"""

EXPECTED = ("c", "b", "b", None, "x")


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
    count += _expect(DIALOGS_FRAGMENTS, _read(DIALOGS), DIALOGS)
    count += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    count += _expect(PAGES_FRAGMENTS, _read(PAGES), PAGES)

    effect = panel.index("if (mutation && mutation.token !== lastDeleteToken.current) {")
    panel.index("if (!pending || props.skills.some(skill => skill.id === pending.id)) return;", effect)
    count += _expect_order(
        panel,
        "deleteFocus.current =",
        "if (!pending || props.skills.some",
        "删除回执需先记录删除前顺序，再等待目录刷新移除该技能",
    )
    count += _expect_order(
        panel,
        'const target = skillFocusAfterDelete(pending.order, ids, pending.id);',
        'buttons.find(button => button.dataset.skillId === target)?.focus();',
        "技能焦点落点需由纯函数试算后再聚焦对应行",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("skillFocusAfterDelete(") != 1,
        "技能删除焦点落点只能经由 skillFocusAfterDelete 试算一次",
    )
    _reject(
        panel.count("deleteFocus.current = null") != 1,
        "待结算标记应在 effect 入口消费一次",
    )
    _reject(
        panel.count("data-skill-id]") < 1,
        "技能焦点回退必须读取仍存在的技能行",
    )
    _reject(
        "onSkillDeleted?.(id);" not in _read(DIALOGS) or _read(DIALOGS).count("onSkillDeleted?.(id);") != 1,
        "删除成功上报必须只出现一次",
    )


def _run_node(target: Path) -> list:
    removal = ROOT / "apps/desktop/src/renderer/src/data/queueFocusAfterRemoval.ts"
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target), str(removal)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 技能删除焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 技能删除焦点试算失败，请核对 Node.js 24+ 与 skillFocusAfterDelete.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的技能删除焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回技能删除焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"技能删除焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"技能删除焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_skill_delete_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_delete_focus.py")
    if "(#check_skill_delete_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_skill_delete_focus.py 链接")
    if "共 30 项结构、5 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_delete_focus.py 检查 30 项结构、5 项行为")


def check_skill_delete_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_delete_focus()
    except (OSError, ValueError) as error:
        print(f"技能删除焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能删除焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
