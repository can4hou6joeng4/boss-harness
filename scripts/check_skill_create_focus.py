#!/usr/bin/env python3
"""核对新建技能成功后的选中与键盘焦点。

新建成功由 `WorkspaceSkillDialogs.tsx` 上报技能 id，`AppShell.tsx` 生成单调 token 并经
`WorkspacePages.tsx` 传到技能页。`WorkspaceSkills.tsx` 等目录刷新出现该技能后结算：
清除筛选、选中新技能并把焦点移到新条目。`skillFocusAfterCreate.ts` 决定是否接管：
技能尚未出现时等待；出现后只有焦点仍在「新建技能…」触发按钮或页面根部时才接管，
用户已把焦点移到筛选框、其它条目或导航时不抢占。挂载时已有的回执视为已消费。
这里静态核对模块与各层接线，并用 Node 加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillFocusAfterCreate.ts"
PANEL = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/WorkspaceSkillDialogs.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 新建技能成功后是否把键盘焦点交给新条目。",
    "export function shouldFocusCreatedSkill(",
    "  present: boolean,",
    "  onCreateTrigger: boolean,",
    "  idle: boolean,",
    "  return present && (onCreateTrigger || idle);",
)

PANEL_FRAGMENTS = (
    'import { shouldFocusCreatedSkill } from "../data/skillFocusAfterCreate";',
    "/** 删除成功回执；token 标识一次删除，便于目录刷新移除该技能后恢复焦点。 */",
    "/** 新建成功回执；token 标识一次新建，便于目录刷新出现该技能后选中并聚焦。 */",
    "const [createdFocus, setCreatedFocus] = useState<string | null>(null);",
    "const lastCreateToken = useRef(props.createdSkill?.token ?? 0);",
    "const mutation = props.createdSkill;",
    "if (!mutation || mutation.token === lastCreateToken.current) return;",
    "if (!props.skills.some(skill => skill.id === mutation.id)) return;",
    "lastCreateToken.current = mutation.token;",
    "const onTrigger = active instanceof HTMLElement && active.dataset.skillCreate !== undefined;",
    "if (!shouldFocusCreatedSkill(true, onTrigger, active === null || active === document.body)) return;",
    "setSelectedId(mutation.id);",
    'setQuery("");',
    "setCreatedFocus(mutation.id);",
    "}, [props.createdSkill, props.skills]);",
    "const created = createdFocus;",
    'listRef.current?.querySelector<HTMLButtonElement>(`[data-skill-id="${created}"]`)?.focus();',
    "}, [createdFocus, props.skills, query]);",
    "data-skill-create",
)

DIALOG_FRAGMENTS = (
    "/** 新建成功时报告技能 id，供技能页在目录刷新后选中并聚焦新条目。 */",
    "onSkillCreated?: (id: string) => void;",
    'if (dialog.kind === "create") return <CreateSkillDialog root={dialog.root} onClose={onClose}',
    "onCreated={skill => { onSkillCreated?.(skill.id); onChanged(`已创建技能 ${skill.id}；目录刷新后可在列表中查看。`); }} />;",
)

SHELL_FRAGMENTS = (
    "const [skillCreated, setSkillCreated] = useState<{ id: string; token: number } | null>(null);",
    "onSkillCreated={id => setSkillCreated(previous => ({ id, token: (previous?.token ?? 0) + 1 }))}",
    "deletedSkill={skillDeleted} createdSkill={skillCreated}",
)

PAGES_FRAGMENTS = (
    "/** 新建成功回执；目录刷新出现该技能后由技能页选中并聚焦。 */ createdSkill?: { id: string; token: number } | null;",
    "createdSkill = null,",
    "onFocusSkill={onFocusSkill} deletedSkill={deletedSkill} createdSkill={createdSkill} savedSkill={savedSkill} />",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusCreatedSkill } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [false, true, true],
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, onTrigger, idle]) => shouldFocusCreatedSkill(present, onTrigger, idle))));
"""

EXPECTED = (False, True, True, False, True, False)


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
    count += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)
    count += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    count += _expect(PAGES_FRAGMENTS, _read(PAGES), PAGES)

    count += _expect_order(
        panel,
        "lastCreateToken.current = mutation.token;",
        "if (!shouldFocusCreatedSkill(true, onTrigger",
        "回执必须在新技能出现后消费一次，避免重复结算",
    )
    count += _expect_order(
        panel,
        'setQuery("")',
        "setCreatedFocus(mutation.id);",
        "先清除筛选，确保新技能条目参与下一次渲染",
    )
    count += _expect_order(
        panel,
        "setCreatedFocus(mutation.id);",
        "const created = createdFocus;",
        "选中与筛选处理在前，聚焦新条目在后",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    panel = _read(PANEL)
    dialogs = _read(DIALOG)
    shell = _read(SHELL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("data-skill-create") != 1,
        "只有「新建技能…」入口需要标记，避免把其它按钮当作回执落点",
    )
    _reject(
        panel.count("shouldFocusCreatedSkill(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        panel.count("setCreatedFocus(mutation.id)") != 1,
        "聚焦意图应在结算时置位一次",
    )
    _reject(
        "if (!props.skills.some(skill => skill.id === mutation.id)) return;" not in panel,
        "目录尚未出现新技能时必须等待，不能抢焦点",
    )
    _reject(
        dialogs.count("onSkillCreated") != 3,
        "新建回执必须声明、转交并在创建成功时上报",
    )
    _reject(
        shell.count("onSkillCreated") != 1,
        "新建回执只能由外壳生成一次单调 token",
    )
    _reject(
        "useRef(props.createdSkill?.token ?? 0)" not in panel,
        "挂载时已有的回执必须视为已消费，返回技能页时不得补做聚焦",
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
        raise ValueError("Node 新建技能焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 新建技能焦点试算失败，请核对 Node.js 24+ 与 skillFocusAfterCreate.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的新建技能焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回新建技能焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"新建技能焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"新建技能焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_skill_create_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_create_focus.py")
    if "(#check_skill_create_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_skill_create_focus.py 链接")
    if "共 38 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_create_focus.py 检查 38 项结构、6 项行为")


def check_skill_create_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_create_focus()
    except (OSError, ValueError) as error:
        print(f"新建技能焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"新建技能焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
