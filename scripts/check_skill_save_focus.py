#!/usr/bin/env python3
"""核对保存技能成功后把键盘焦点交回编辑入口。

保存成功关闭编辑弹窗并触发正文重读；读取期间详情区卸载「编辑技能…」按钮，
ModalSurface 交还的焦点退回页面根部，正文回来、按钮重新出现后也不会自动回来。
`WorkspaceSkillDialogs.tsx` 在保存成功时上报技能 id，`AppShell.tsx` 生成单调 token
并经 `WorkspacePages.tsx` 传到技能页。`WorkspaceSkills.tsx` 等正文按本次操作重读完成、
编辑入口重新出现后结算：焦点仍在页面根部或该入口时才接管，用户已移到删除入口、
其它条目或导航、切换选中项、读取失败时不抢占。挂载时已有的回执视为已消费。
`skillFocusAfterSave.ts` 只表达判定本身；这里静态核对模块与各层接线，并用 Node
加载真实纯函数试算边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillFocusAfterSave.ts"
PANEL = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/WorkspaceSkillDialogs.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 保存技能正文后是否把键盘焦点交回详情区的编辑入口。",
    "export function shouldFocusSavedSkill(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onEditTrigger: boolean,",
    "  return present && (idle || onEditTrigger);",
)

PANEL_FRAGMENTS = (
    'import { shouldFocusSavedSkill } from "../data/skillFocusAfterSave";',
    "/** 保存成功回执；token 标识一次保存，便于正文重读完成后把焦点交回编辑入口。 */",
    "savedSkill?: { id: string; token: number } | null;",
    "/** 保存回执等正文重读完成、编辑入口重新出现后再把焦点交回该入口。 */",
    "const saveFocus = useRef<{ id: string } | null>(null);",
    "const lastSaveToken = useRef(props.savedSkill?.token ?? 0);",
    "const mutation = props.savedSkill;",
    "if (mutation && mutation.token !== lastSaveToken.current) {",
    "saveFocus.current = { id: mutation.id };",
    "const pending = saveFocus.current;",
    "if (selectedId !== pending.id || detailError) { saveFocus.current = null; return; }",
    "if (detailLoading || !shownDetail || shownDetail.id !== pending.id",
    "|| !request || request.id !== pending.id || request.revision !== props.mutationRevision) return;",
    "const onEditTrigger = active instanceof HTMLElement && active.dataset.skillEdit !== undefined;",
    'const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-edit]") ?? null;',
    "if (!shouldFocusSavedSkill(button !== null, active === null || active === document.body, onEditTrigger)) return;",
    "button?.focus();",
    "}, [props.savedSkill, props.mutationRevision, selectedId, shownDetail, detailLoading, detailError]);",
    "data-skill-edit",
)

DIALOG_FRAGMENTS = (
    "/** 保存成功时报告技能 id，供技能页在正文重读完成后把焦点交回编辑入口。 */",
    "onSkillSaved?: (id: string) => void;",
    'if (dialog.kind === "edit") return <EditSkillDialog skill={dialog.skill} root={dialog.root} onClose={onClose}',
    "onSaved={skill => { onSkillSaved?.(skill.id); onChanged(`已保存技能 ${skill.id}；技能目录与正文已刷新，下一回合生效。`); }} />;",
)

SHELL_FRAGMENTS = (
    "const [skillSaved, setSkillSaved] = useState<{ id: string; token: number } | null>(null);",
    "onSkillSaved={id => setSkillSaved(previous => ({ id, token: (previous?.token ?? 0) + 1 }))}",
    "deletedSkill={skillDeleted} createdSkill={skillCreated} savedSkill={skillSaved}",
)

PAGES_FRAGMENTS = (
    "/** 保存成功回执；正文重读完成后由技能页把焦点交回编辑入口。 */ savedSkill?: { id: string; token: number } | null;",
    "savedSkill = null,",
    "deletedSkill={deletedSkill} createdSkill={createdSkill} savedSkill={savedSkill} />",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusSavedSkill } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onEditTrigger]) => shouldFocusSavedSkill(present, idle, onEditTrigger))));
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
    count += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)
    count += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    count += _expect(PAGES_FRAGMENTS, _read(PAGES), PAGES)

    count += _expect_order(
        panel,
        "saveFocus.current = { id: mutation.id };",
        "const pending = saveFocus.current;",
        "回执必须先记录一次，再在同一次渲染里结算",
    )
    count += _expect_order(
        panel,
        "request.revision !== props.mutationRevision) return;",
        "saveFocus.current = null;",
        "正文未按本次操作重读完成前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        panel,
        'const button = sectionRef.current?.querySelector<HTMLButtonElement>("[data-skill-edit]") ?? null;',
        "button?.focus();",
        "先定位编辑入口，再按纯函数结论决定是否聚焦",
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
        panel.count("data-skill-edit") != 2,
        "标记应只出现在「编辑技能…」入口与其定位选择器上，避免把其它按钮当作回执落点",
    )
    _reject(
        panel.count("shouldFocusSavedSkill(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        panel.count("saveFocus.current = null;") != 2,
        "回执必须在用户移开时丢弃一次、结算时消费一次",
    )
    _reject(
        "useRef(props.savedSkill?.token ?? 0)" not in panel,
        "挂载时已有的回执必须视为已消费，返回技能页时不得补做聚焦",
    )
    _reject(
        "request.revision !== props.mutationRevision" not in panel,
        "必须等正文按本次操作重读完成，不能把旧快照当成保存结果",
    )
    _reject(
        dialogs.count("onSkillSaved") != 3,
        "保存回执必须声明、转交并在保存成功时上报",
    )
    _reject(
        shell.count("onSkillSaved") != 1,
        "保存回执只能由外壳生成一次单调 token",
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
        raise ValueError("Node 保存技能焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 保存技能焦点试算失败，请核对 Node.js 24+ 与 skillFocusAfterSave.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的保存技能焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回保存技能焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"保存技能焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"保存技能焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_skill_save_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_save_focus.py")
    if "(#check_skill_save_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_skill_save_focus.py 链接")
    if "共 38 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_save_focus.py 检查 38 项结构、6 项行为")


def check_skill_save_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_save_focus()
    except (OSError, ValueError) as error:
        print(f"保存技能焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"保存技能焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
