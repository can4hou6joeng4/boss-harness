#!/usr/bin/env python3
"""核对「技能与工具」页工作区技能区的 CPUI 纯视觉重构边界。

`WorkspaceSkills.tsx` 继续独占选择、刷新、正文读取、焦点回执与创建 / 编辑 / 删除
回调；本次只新增独立覆盖样式 `styles/workspace-skills.css`、组件作用域类名与
`data-skill-state` 状态标记。这里固定组件仍保留全部 hooks / effects 数量、焦点与
回调接线、data / aria 语义与加载 / 空态 / 错误 / 不支持 / 截断文案，并核对覆盖
样式全部限定在技能页与组件作用域、只引用语义令牌、保留窄窗单列，且不改写
`replica.css` 的旧技能规则。行为侧用合成源码确认漏导入、改逻辑、丢状态文案、
未限定选择器、硬编码颜色、`!important`、缺窄窗或错误态规则、旧样式表越界都会
被检出。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/workspace-skills.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
GUIDE = "docs/DESKTOP_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.workspace-page[data-screen-label="技能与工具"] .workspace-skills'
SHADOW_HEX = "#0000000d"

COMPONENT_FRAGMENTS = (
    'import "../styles/workspace-skills.css";',
    '<section aria-labelledby="workspace-skills-heading" ref={sectionRef} className="workspace-skills" data-skill-state={props.state}>',
    '<p className="workspace-skill-source workspace-skill-notice" role="status">',
    '<div className="page-tool-empty workspace-skill-empty">正在读取技能目录…</div>',
    '<div className="page-tool-empty workspace-skill-empty">技能目录读取失败',
    '{props.preview ? "浏览器预览未连接技能目录。启动桌面端后显示技能。" : "连接本地 Harness 后可读取技能目录。"}',
    '<div className="page-tool-empty workspace-skill-empty">当前没有可加载的技能。',
    '<p className="workspace-skill-source workspace-skill-root">工作区技能目录：',
    '<p className="workspace-skill-source workspace-skill-root">用户级技能目录：',
    '<p className="workspace-skill-source workspace-skill-truncation" role="status">可加载技能超过展示上限',
    '<p className="workspace-skill-source workspace-skill-filter-count" role="status">匹配 ',
    '<div className="workspace-skill-problems" role="status">',
    '<div className="page-tool-empty workspace-skill-empty">没有匹配的可加载技能',
    '<div className="workspace-skill-layout">',
    '<div className="workspace-skill-list" ref={listRef}>',
    'data-skill-id={skill.id} aria-pressed={skill.id === selectedId}',
    '<div className="workspace-skill-detail" aria-live="polite">',
    '当前内核未声明技能正文读取能力，无法在应用内查看内容；仍可在输入区选择该技能。',
    '<pre className="workspace-skill-content">{shownDetail.content}</pre>',
    '<button type="button" className="solid-button" onClick={() => props.onUseSkill(selected.id)}>在新聊天中使用该技能</button>',
)

PRESERVED_BEHAVIOR_FRAGMENTS = (
    "const [selectedId, setSelectedId] = useState<string | null>(null);",
    "const [detail, setDetail] = useState<SkillReadResponse | null>(null);",
    "const [detailError, setDetailError] = useState(\"\");",
    "const [detailLoading, setDetailLoading] = useState(false);",
    "const [reload, setReload] = useState(0);",
    "const [query, setQuery] = useState(\"\");",
    "const deleteFocus = useRef<{ id: string; order: string[]; token: number } | null>(null);",
    "const saveFocus = useRef<{ id: string } | null>(null);",
    "const reloadFocus = useRef<{ id: string; reload: number } | null>(null);",
    "const refreshFocus = useRef<{ phase: \"wait\" | \"loading\" } | null>(null);",
    "skillFocusAfterDelete(pending.order, ids, pending.id)",
    "shouldFocusCreatedSkill(true, onTrigger, active === null || active === document.body)",
    "shouldFocusSavedSkill(button !== null, active === null || active === document.body, onEditTrigger)",
    "shouldFocusReloadedSkill(button !== null, active === null || active === document.body, onTrigger)",
    "shouldFocusRefreshedSkill(button !== null, active === null || active === document.body, onTrigger)",
    "const parsed = skillReadOf(value, selectedId);",
    "readSkill(selectedId).then(value => {",
    "onClick={() => openDialog({ kind: \"create\", root: props.root })}",
    "onClick={() => openDialog({ kind: \"edit\", root: props.root, skill: shownDetail })}",
    "onClick={() => openDialog({ kind: \"delete\", root: props.root, skill: shownDetail })}",
    "data-skill-refresh onClick={() => { refreshFocus.current = { phase: \"wait\" }; props.onRefresh(); }}",
    "data-skill-reload onClick={() => { const next = reload + 1; reloadFocus.current = { id: selectedId ?? \"\", reload: next }; setReload(next); }}",
    "onClick={() => { setSelectedId(skill.id); setReload(0); }}",
)

HOOK_COUNTS = {
    "useState": 9,
    "useRef": 13,
    "useEffect": 4,
    "useLayoutEffect": 7,
}

SEMANTIC_COUNTS = {
    'aria-labelledby="workspace-skills-heading"': 1,
    "aria-pressed": 1,
    'aria-live="polite"': 1,
    'role="status"': 5,
    'role="alert"': 1,
    "data-skill-create": 1,
    "data-skill-refresh": 2,
    "data-skill-reload": 2,
    "data-skill-edit": 2,
}

CSS_FRAGMENTS = (
    f"{SCOPE} {{",
    "margin-bottom: 32px;",
    f"{SCOPE} .page-section-title > span {{",
    "font-variant-numeric: tabular-nums;",
    f"{SCOPE} .workspace-skill-tools .subtle-button[data-skill-create] {{",
    f"{SCOPE} .workspace-skill-notice {{",
    f"{SCOPE} .workspace-skill-root code {{",
    f"{SCOPE} .workspace-skill-search:focus-within {{",
    f"{SCOPE} .workspace-skill-problems {{",
    f"{SCOPE} .workspace-skill-empty {{",
    f'{SCOPE}[data-skill-state="error"] .workspace-skill-empty {{',
    f"{SCOPE} .workspace-skill-layout {{",
    "grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);",
    f"{SCOPE} .workspace-skill-list {{",
    f"{SCOPE} .workspace-skill-row {{",
    f"{SCOPE} .workspace-skill-row:focus-visible {{",
    f"{SCOPE} .workspace-skill-row.is-selected {{",
    f"{SCOPE} .workspace-skill-row.is-selected::before {{",
    f"{SCOPE} .workspace-skill-row .skill-icon {{",
    f"{SCOPE} .workspace-skill-row p {{",
    f"{SCOPE} .workspace-skill-detail {{",
    f"{SCOPE} .workspace-skill-meta {{",
    f'{SCOPE} .workspace-skill-detail .page-empty-note[role="alert"] {{',
    f"{SCOPE} .workspace-skill-actions {{",
    f"{SCOPE} .workspace-skill-content {{",
    "@media (max-width: 760px) {",
    "@media (max-width: 699px) {",
    "grid-template-columns: minmax(0, 1fr);",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _component_problems(component: str) -> list[str]:
    found = _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
    found.extend(_fragment_problems(component, PRESERVED_BEHAVIOR_FRAGMENTS, COMPONENT))
    for token, expected in HOOK_COUNTS.items():
        actual = component.count(token)
        if actual != expected:
            found.append(f"{COMPONENT} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    for token, expected in SEMANTIC_COUNTS.items():
        actual = component.count(token)
        if actual != expected:
            found.append(f"{COMPONENT} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    if component.count('import "../styles/workspace-skills.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次独立覆盖样式")
    if 'className="workspace-skills"' not in component:
        found.append(f"{COMPONENT} 的 section 必须带 workspace-skills 作用域类名")
    if "data-skill-state={props.state}" not in component:
        found.append(f"{COMPONENT} 的 section 必须标记 data-skill-state")
    return found


def _unscoped_selectors(styles: str) -> list[str]:
    text = re.sub(r"/\*.*?\*/", "", styles, flags=re.DOTALL)
    found: list[str] = []
    start = 0
    for match in re.finditer(r"[{}]", text):
        if match.group() == "}":
            start = match.end()
            continue
        header = text[start:match.start()].strip()
        start = match.end()
        if not header or header.startswith("@"):
            continue
        for selector in header.split(","):
            candidate = " ".join(selector.split())
            if candidate and not candidate.startswith(SCOPE):
                found.append(f"选择器未限定在技能页与组件作用域：{candidate}")
    return found


def _style_problems(styles: str, replica: str) -> list[str]:
    found = _fragment_problems(styles, CSS_FRAGMENTS, STYLES)
    if "@import" in styles:
        found.append("独立覆盖样式不得使用 @import")
    if "!important" in styles:
        found.append("独立覆盖样式不得使用 !important")
    found.extend(_unscoped_selectors(styles))
    colors = sorted(set(re.findall(r"#[0-9a-fA-F]{3,8}\b", styles)))
    stray = [color for color in colors if color.lower() != SHADOW_HEX]
    if stray:
        found.append("独立覆盖样式不得写死主题颜色：" + "、".join(stray))
    if re.search(r"(?<!color-mix)(?<!var\()\b(?:rgba?|hsla?)\(", styles):
        found.append("独立覆盖样式不得写死 rgb / hsl 颜色")
    if ".workspace-skills" in replica:
        found.append("replica.css 不得写入技能页新样式，应保持独立覆盖")
    if ".workspace-skill-row {" not in replica:
        found.append("replica.css 需保留旧技能行规则作为覆盖基线")
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"技能页视觉守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"技能页视觉守卫变化 {label}：未检出")
    return 1


def _check_behaviors() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    checked = 0
    checked += _expect_value(len(_component_problems(component)), 0, "干净技能组件")
    checked += _expect_detected(
        _component_problems(component.replace('import "../styles/workspace-skills.css";\n', "")),
        "缺少独立覆盖样式导入")
    checked += _expect_detected(
        _component_problems(component.replace(' className="workspace-skills"', "")),
        "缺少组件作用域类名")
    checked += _expect_detected(
        _component_problems(component.replace(" data-skill-state={props.state}", "")),
        "缺少状态标记")
    checked += _expect_detected(
        _component_problems(component + "\nconst [extra, setExtra] = useState(0);"),
        "纯视觉改动引入额外状态")
    checked += _expect_detected(
        _component_problems(component.replace("shouldFocusSavedSkill(", "shouldFocusOther(")),
        "丢失保存焦点判定")
    checked += _expect_detected(
        _component_problems(component.replace(
            "当前内核未声明技能正文读取能力，无法在应用内查看内容；仍可在输入区选择该技能。", "不支持")),
        "丢失不支持正文读取文案")
    checked += _expect_detected(
        _component_problems(component.replace("props.onUseSkill(selected.id)", "undefined")),
        "丢失技能选择回调")
    checked += _expect_value(len(_style_problems(styles, replica)), 0, "干净覆盖样式")
    checked += _expect_detected(
        _style_problems(styles + '\n.workspace-skill-row { display: block; }\n', replica),
        "新增未限定作用域的选择器")
    checked += _expect_detected(
        _style_problems(styles.replace(SCOPE, ".workspace-skills"), replica),
        "去掉页面与组件作用域")
    checked += _expect_detected(
        _style_problems(styles + "\n.workspace-page[data-screen-label=\"技能与工具\"] .workspace-skills { color: #ff0000; }\n", replica),
        "写死主题颜色")
    checked += _expect_detected(
        _style_problems(styles.replace("margin-bottom: 32px;", "margin-bottom: 32px !important;"), replica),
        "使用 !important")
    checked += _expect_detected(
        _style_problems(styles.replace("@media (max-width: 760px) {", "@media (max-width: 900px) {"), replica),
        "缺少 760px 窄窗规则")
    checked += _expect_detected(
        _style_problems(styles.replace(f'{SCOPE}[data-skill-state="error"] .workspace-skill-empty {{', f'{SCOPE} .workspace-skill-empty {{'), replica),
        "缺少错误态规则")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.workspace-skills { margin: 0; }"),
        "旧样式表写入技能页新样式")
    checked += _expect_detected(
        _style_problems(styles, replica.replace(".workspace-skill-row {", ".workspace-skill-other {")),
        "旧样式表丢失覆盖基线")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    problems = _component_problems(component) + _style_problems(styles, replica)
    if problems:
        raise ValueError("技能页纯视觉边界不一致：" + "；".join(problems))
    return (
        len(COMPONENT_FRAGMENTS)
        + len(PRESERVED_BEHAVIOR_FRAGMENTS)
        + len(CSS_FRAGMENTS)
        + len(HOOK_COUNTS)
        + len(SEMANTIC_COUNTS)
        + 2
    )


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_workspace_skills_visual.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_skills_visual.py")
    if "(#check_workspace_skills_visualpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_workspace_skills_visual.py 链接")
    require_documented_counts(
        docs, DOCS, "check_workspace_skills_visual.py", structure, behavior
    )
    guide = _read(GUIDE)
    if "技能与工具页" not in guide or "CPUI 0.4.3" not in guide:
        raise ValueError(f"{GUIDE} 的视觉语言需说明技能与工具页的 CPUI 样式边界")


def check_workspace_skills_visual() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_skills_visual()
    except (OSError, ValueError) as error:
        print(f"技能页视觉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能页视觉边界一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
