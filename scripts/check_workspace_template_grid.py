#!/usr/bin/env python3
"""核对「招聘任务模板」卡片组件、独立样式与纯展示边界。

「技能与工具」页的招聘任务模板原先内联在 `WorkspacePages.tsx`，卡片、图标与
响应式网格样式也和资料库、技能行混在 `replica.css`。这里固定抽离后的
`WorkspaceTemplateGrid.tsx` 只接收模板数据与草稿回调、不包含状态或副作用，
保留四张卡片的文案、key、图标、`defaultPrompt` 点击行为，窄窗（<=699px）收敛
为单列，并确认 `replica.css` 不再残留模板专属选择器；行为侧用合成源码确认
缺少 key、绕过 `defaultPrompt`、模板组件引入 hook / 定时器 / 网络 / 存储 / RPC、
页面恢复内联映射或样式缺列规则都会被检出。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/WorkspaceTemplateGrid.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/workspace-template-grid.css"
LIBRARY_STYLES = "apps/desktop/src/renderer/src/styles/workspace-library.css"
PAGE_STYLES = "apps/desktop/src/renderer/src/styles/workspace-pages.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
SKILL_STYLES = "apps/desktop/src/renderer/src/styles/workspace-skills.css"
SKILLS = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

COMPONENT_FRAGMENTS = (
    'import { IconChevronRight, IconSparkles } from "./Icons";',
    'import type { StrategyDomain } from "../data/mockData";',
    'import "../styles/workspace-template-grid.css";',
    "export interface WorkspaceTemplateGridProps {",
    "templates: StrategyDomain[];",
    "onDraft: (text: string) => void;",
    "export function WorkspaceTemplateGrid({ templates, onDraft }: WorkspaceTemplateGridProps) {",
    '<div className="workspace-template-grid-surface">',
    "{templates.map(template => <button key={template.id} onClick={() => onDraft(template.defaultPrompt)}>",
    '<span className="skill-icon"><IconSparkles size={23} /></span>',
    "<strong>{template.name}</strong>",
    "<p>{template.desc}</p>",
    '<span className="skill-action">在新聊天中使用<IconChevronRight size={12} /></span>',
    "</button>)}",
)
PAGES_WIRING_FRAGMENTS = (
    'import { WorkspaceTemplateGrid } from "../components/WorkspaceTemplateGrid";',
    'import { STRATEGY_DOMAINS, type ProjectFolder, type SessionItem, type MessageItem } from "../data/mockData";',
    "onDraft: (text: string) => void",
    '<h2 className="page-section-title">招聘任务模板</h2>',
    "<WorkspaceTemplateGrid templates={STRATEGY_DOMAINS} onDraft={onDraft} />",
)
STYLE_FRAGMENTS = (
    ".workspace-template-grid-surface {",
    "display: grid;",
    "grid-template-columns: repeat(2, minmax(0, 1fr));",
    "gap: var(--cpui-space-4);",
    "margin-bottom: var(--cpui-space-6);",
    ".workspace-template-grid-surface > button {",
    "border: 1px solid var(--cpui-border);",
    "background: var(--cpui-surface);",
    "color: var(--cpui-foreground);",
    "border-radius: var(--radius-xl);",
    "padding: var(--cpui-space-5);",
    "cursor: pointer;",
    "overflow-wrap: anywhere;",
    ".workspace-template-grid-surface > button:hover {",
    "background: color-mix(in srgb, var(--cpui-foreground) 5%, transparent);",
    ".workspace-template-grid-surface > button:focus-visible {",
    ".workspace-template-grid-surface .skill-icon {",
    "width: 38px;",
    "height: 38px;",
    "margin-bottom: var(--cpui-space-4);",
    ".workspace-template-grid-surface strong {",
    ".workspace-template-grid-surface p {",
    ".workspace-template-grid-surface .skill-action {",
    "@media (max-width: 699px) {",
    ".workspace-template-grid-surface {\n    grid-template-columns: 1fr;",
    "@media (prefers-reduced-motion: reduce) {",
    "transition-duration: 0.01ms;",
)
LIBRARY_KEEP_FRAGMENTS = (
    ".library-grid-surface.library-grid {",
    "grid-template-columns: repeat(2, minmax(0, 1fr));",
    "@media (max-width: 699px)",
)
SKILL_STYLE_FRAGMENTS = (
    ".workspace-skills-surface .workspace-skill-row .skill-icon {",
    "display: flex;",
    "align-items: center;",
    "justify-content: center;",
    "width: var(--cpui-control-height-md);",
    "height: var(--cpui-control-height-md);",
    "border-radius: var(--radius-md);",
    "background: var(--cpui-surface);",
    "color: var(--cpui-muted);",
)
SKILL_ROW_FRAGMENTS = (
    '<span className="skill-icon"><IconSparkles size={18} /></span>',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _purity_problems(text: str) -> list[str]:
    found: list[str] = []
    if re.search(r"\buse[A-Z][A-Za-z0-9_]*\(", text):
        found.append("模板网格组件不得调用 React hook")
    for token, message in (
        ("setInterval", "不得创建定时器"),
        ("setTimeout", "不得创建延时任务"),
        ("requestAnimationFrame", "不得创建动画帧任务"),
        ("fetch(", "不得发起网络请求"),
        ("localStorage", "不得读写本地存储"),
        ("sessionStorage", "不得读写会话存储"),
        ("indexedDB", "不得读写 IndexedDB"),
        ("document.", "不得直接操作 DOM"),
        ("window.", "不得直接访问 window"),
        ("Date.now", "不得自行读取当前时间"),
        ("harnessBridge", "不得接入内核桥"),
        ("api.request", "不得发起 RPC 请求"),
    ):
        if token in text:
            found.append(f"模板网格组件{message}")
    return found


def _wiring_problems(pages: str, component: str) -> list[str]:
    found: list[str] = []
    if "STRATEGY_DOMAINS" in component:
        found.append("模板网格组件不得自行持有 STRATEGY_DOMAINS")
    if '<div className="skill-grid">' in pages:
        found.append("WorkspacePages 不得保留内联模板网格标记")
    if "defaultPrompt" in pages:
        found.append("WorkspacePages 不得保留模板 defaultPrompt 映射")
    if "IconSparkles" in pages or 'IconChevronRight size={12}' in pages or 'className="skill-action"' in pages:
        found.append("WorkspacePages 不得保留已迁出的模板图标")
    return found


def _style_problems(styles: str, replica: str) -> list[str]:
    found = _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    if re.search(r"var\(--cpui-[^,)]+\s*,", styles):
        found.append("模板样式不得为 CPUI 令牌保留 fallback")
    if re.search(r"var\(--(?:btn|text|border|panel|accent|transition)-", styles):
        found.append("模板样式不得消费 legacy 主题令牌")
    if re.search(r"color-mix\([^)]*(?:#[0-9a-f]|\b(?:rgb|hsl)a?\s*\()", styles, re.I):
        found.append("模板样式的 color-mix 不得包含硬编码颜色")
    if re.search(r"(?m)^\s*(?:body|html|\*|\.[^{]*,)", styles):
        found.append("模板样式必须保持精确 scoped selector")
    if "@media (max-width: 700px)" in styles:
        found.append("模板样式不得使用未登记的 700px 断点")
    if ".skill-grid" in replica or ".skill-grid" in styles:
        found.append("replica.css 不得保留模板网格选择器")
    if re.search(r"(?m)^\.skill-grid\b", styles):
        found.append("模板样式必须使用 workspace-template-grid-surface 作用域")
    if re.search(r"(?m)^\.skill-icon\s*\{", replica):
        found.append("replica.css 不得保留独立的模板图标选择器")
    if re.search(r"(?m)^\.skill-action\s*\{", replica):
        found.append("replica.css 不得保留模板操作提示选择器")
    return found


def _page_style_problems(page_styles: str) -> list[str]:
    if ".workspace-template-grid-surface" in page_styles:
        return ["workspace-pages.css 不得重复声明模板网格专属选择器"]
    return []


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"招聘任务模板守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"招聘任务模板守卫变化 {label}：未检出")
    return 1


def _without_narrow_media(styles: str) -> str:
    return re.sub(
        r"\n@media \(max-width: 699px\) \{.*?\n\}\n\n@media \(prefers-reduced-motion:",
        "\n@media (prefers-reduced-motion:",
        styles,
        count=1,
        flags=re.DOTALL,
    )


def _check_behaviors() -> int:
    component = _read(COMPONENT)
    pages = _read(PAGES)
    styles = _read(STYLES)
    page_styles = _read(PAGE_STYLES)
    replica = _read(REPLICA)
    skill_styles = _read(SKILL_STYLES)
    checked = 0
    checked += _expect_value(len(_purity_problems(component)), 0, "干净模板网格组件")
    checked += _expect_detected(
        _purity_problems(component + "\nconst [value] = useState(0);"),
        "模板网格组件引入状态 hook")
    checked += _expect_detected(
        _purity_problems(component + "\nsetTimeout(() => {}, 1_000);"),
        "模板网格组件创建延时任务")
    checked += _expect_detected(
        _purity_problems(component + '\nfetch("/api");'),
        "模板网格组件发起网络请求")
    checked += _expect_detected(
        _purity_problems(component + '\nlocalStorage.getItem("key");'),
        "模板网格组件读写存储")
    checked += _expect_detected(
        _purity_problems(component + "\nwindow.boss.request();"),
        "模板网格组件接入 RPC")
    checked += _expect_value(
        len(_fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)),
        0, "干净模板网格组件片段")
    checked += _expect_detected(
        _fragment_problems(component.replace("key={template.id} ", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "模板卡片缺少 key")
    checked += _expect_detected(
        _fragment_problems(component.replace("onDraft(template.defaultPrompt)", "onDraft(template.name)"), COMPONENT_FRAGMENTS, COMPONENT),
        "模板卡片绕过 defaultPrompt")
    checked += _expect_detected(
        _fragment_problems(component.replace('<span className="skill-icon">', "<span>"), COMPONENT_FRAGMENTS, COMPONENT),
        "模板卡片缺少图标类名")
    checked += _expect_value(len(_wiring_problems(pages, component)), 0, "干净页面接线")
    checked += _expect_detected(
        _wiring_problems(pages + '\n<div className="skill-grid"></div>', component),
        "页面恢复内联模板网格")
    checked += _expect_detected(
        _wiring_problems(pages, component + "\nconst copy = STRATEGY_DOMAINS;"),
        "模板组件自行持有模板数据")
    checked += _expect_detected(
        _wiring_problems(pages + "\nIconSparkles;", component),
        "页面保留已迁出的模板图标")
    checked += _expect_value(len(_style_problems(styles, replica)), 0, "干净模板样式")
    _expect_value(len(_page_style_problems(page_styles)), 0, "干净页面层模板样式")
    checked += _expect_detected(
        _style_problems(styles.replace("grid-template-columns: repeat(2, minmax(0, 1fr));", "grid-template-columns: 1fr;"), replica),
        "模板样式缺少宽窗双列")
    checked += _expect_detected(
        _style_problems(_without_narrow_media(styles), replica),
        "模板样式缺少窄窗单列")
    checked += _expect_detected(
        _style_problems(styles.replace(".workspace-template-grid-surface {", ".skill-grid {", 1), replica),
        "模板样式缺少独立作用域")
    checked += _expect_detected(
        _style_problems(styles.replace("var(--cpui-border)", "var(--border-color)"), replica),
        "模板样式缺少 CPUI 边框令牌")
    checked += _expect_detected(
        _style_problems(styles.replace(".workspace-template-grid-surface > button:focus-visible {", ".workspace-template-grid-surface > button {", 1), replica),
        "模板卡片缺少键盘焦点样式")
    checked += _expect_detected(
        _style_problems(styles.replace("@media (prefers-reduced-motion: reduce) {", "@media (min-width: 1px) {", 1), replica),
        "模板样式缺少 reduced-motion 规则")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.skill-action { display: none; }"),
        "旧样式表残留模板操作提示")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.skill-icon { width: 38px; }"),
        "旧样式表残留独立模板图标")
    checked += _expect_detected(
        _page_style_problems(page_styles + "\n.workspace-template-grid-surface > button:hover { transform: translateY(-1px); }"),
        "页面层重新声明模板网格专属样式")
    _expect_detected(
        _page_style_problems(page_styles + "\n.workspace-template-grid-surface { gap: var(--cpui-space-3); }"),
        "页面层重复模板网格根样式")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    pages = _read(PAGES)
    styles = _read(STYLES)
    page_styles = _read(PAGE_STYLES)
    replica = _read(REPLICA)
    library_styles = _read(LIBRARY_STYLES)
    skill_styles = _read(SKILL_STYLES)
    skills = _read(SKILLS)
    problems = (
        _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
        + _fragment_problems(pages, PAGES_WIRING_FRAGMENTS, PAGES)
        + _fragment_problems(library_styles, LIBRARY_KEEP_FRAGMENTS, LIBRARY_STYLES)
        + _fragment_problems(skill_styles, SKILL_STYLE_FRAGMENTS, SKILL_STYLES)
        + _fragment_problems(skills, SKILL_ROW_FRAGMENTS, SKILLS)
        + _purity_problems(component)
        + _wiring_problems(pages, component)
        + _style_problems(styles, replica)
        + _page_style_problems(page_styles)
    )
    if problems:
        raise ValueError("招聘任务模板组件或样式不一致：" + "；".join(problems))
    return (
        len(COMPONENT_FRAGMENTS)
        + len(PAGES_WIRING_FRAGMENTS)
        + len(STYLE_FRAGMENTS)
        + len(LIBRARY_KEEP_FRAGMENTS)
        + len(SKILL_STYLE_FRAGMENTS)
        + len(SKILL_ROW_FRAGMENTS)
        + 4
    )


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_workspace_template_grid.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_workspace_template_grid.py")
    require_documented_counts(
        docs, DOCS, "check_workspace_template_grid.py", structure, behavior
    )


def check_workspace_template_grid() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_workspace_template_grid()
    except (OSError, ValueError) as error:
        print(f"招聘任务模板守卫失败，{error}", file=sys.stderr)
        return 2
    print(f"招聘任务模板组件一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
