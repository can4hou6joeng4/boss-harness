#!/usr/bin/env python3
"""核对技能弹窗三件套的 CPUI 纯视觉切片与既有提交/删除/关闭焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
CREATE = "apps/desktop/src/renderer/src/components/CreateSkillDialog.tsx"
EDIT = "apps/desktop/src/renderer/src/components/EditSkillDialog.tsx"
DELETE = "apps/desktop/src/renderer/src/components/DeleteSkillDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/skill-dialogs.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _check_structures(create: str, edit: str, delete: str, style: str) -> int:
    count = 0
    shared = (
        'import "../styles/skill-dialogs.css";',
        'className="compact-dialog skill-dialog-surface"',
    )
    for label, source in (("CreateSkillDialog", create), ("EditSkillDialog", edit), ("DeleteSkillDialog", delete)):
        count += sum(_expect(fragment in source, f"{label} 缺少 {fragment}") for fragment in shared)
    create_fragments = (
        'title="新建工作区技能"',
        'data-skill-submit',
        '"正在创建…"',
        "buildContent",
        "ID_PATTERN",
        'className={"skill-editor-count" + (overLimit ? " is-over" : "")}',
    )
    count += sum(_expect(fragment in create, f"CreateSkillDialog 缺少 {fragment}") for fragment in create_fragments)
    edit_fragments = (
        "writeSkill(props.skill.id, content, props.skill.digest)",
        'data-skill-submit',
        '"正在保存…"',
    )
    count += sum(_expect(fragment in edit, f"EditSkillDialog 缺少 {fragment}") for fragment in edit_fragments)
    delete_fragments = (
        'data-skill-delete-action="delete"',
        'className="solid-button danger-button"',
        '"正在删除…"',
        'deleteSkill(props.skill.id, props.skill.digest)',
    )
    count += sum(_expect(fragment in delete, f"DeleteSkillDialog 缺少 {fragment}") for fragment in delete_fragments)
    count += _expect(".skill-dialog-surface" in style, "CSS 未限定 skill-dialog-surface 作用域")
    scoped = all(
        ".skill-dialog-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:skill-editor-|dialog-note|dialog-actions|label|input)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在技能弹窗作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    return count

def _check_behaviors(create: str, edit: str, delete: str) -> int:
    checks = (
        ("保留提交焦点结算", all("shouldFocusSkillSubmit" in source and 'submitFocus.current = "loading"' in source for source in (create, edit))),
        ("保留删除焦点结算", "shouldFocusDeleteSkillAction" in delete and 'actionFocus.current = "loading"' in delete),
        ("保留关闭意图三态", all("skillDialogCloseIntent" in source for source in (create, edit))),
        ("保留未确认回执核对", "skillDescriptorOf(result?.skill)" in create and "skillDescriptorOf(result?.skill)" in edit and "result?.id !== props.skill.id" in delete),
        ("保留失败提示脱敏", all("skillMutationFailureNotice" in source for source in (create, edit, delete))),
        ("保留警告与错误播报", all('role="alert"' in source for source in (create, edit)) and 'role="alert"' in delete),
        ("保留忙碌禁用", all("closeDisabled={saving}" in source for source in (create, edit)) and "closeDisabled={deleting}" in delete),
        ("保留字节上限提示", 'formatCount(bytes)} / {formatCount(LIMIT_BYTES)} 字节' in create and 'formatCount(bytes)} / {formatCount(LIMIT_BYTES)} 字节' in edit),
        ("不新增危险 DOM", all(all(value not in source for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")) for source in (create, edit, delete))),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def _check_style(style: str) -> int:
    checks = (
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        create = _read(CREATE)
        edit = _read(EDIT)
        delete = _read(DELETE)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(create, edit, delete, style)
        behaviors = _check_behaviors(create, edit, delete)
        style_checks = _check_style(style)
        _expect("check_skill_dialogs_visual.py" in docs, "技术文档缺少 SkillDialogs guard 说明")
    except (OSError, ValueError) as error:
        print(f"SkillDialogs visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SkillDialogs visual: {structures} structural checks, {behaviors + style_checks} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
