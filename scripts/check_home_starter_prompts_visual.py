#!/usr/bin/env python3
"""核对首页建议卡的 CPUI 纯视觉重构边界。

`HomeView.tsx` 继续独占四项建议数据、草稿填充确认、忙碌保护、内联确认条、
焦点回退与发送接线；本次只新增独立覆盖样式 `styles/home-starter-prompts.css`
与一次导入。这里固定组件行为与文案、四条建议的顺序、作用域选择器、语义
令牌、深浅主题对比度、五组响应式断点与减少动效规则，并用合成源码确认漏
导入、改逻辑、去作用域、硬编码颜色、`!important`、缺断点、丢失焦点环、
旧样式表越界都会检出。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402
import style_contrast  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/HomeView.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/home-starter-prompts.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
GUIDE = "docs/DESKTOP_GUIDE.md"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.home-screen[data-screen-label="新聊天"] .starter-prompts'
SHADOW_HEX = "#0000000d"

COMPONENT_FRAGMENTS = (
    'import "../styles/home-starter-prompts.css";',
    '<div className="home-screen" data-screen-label="新聊天">',
    '<div className="starter-prompts">',
    '{suggestions.map(item => <button key={item.title} onClick={() => applySuggestion(item.prompt)}><item.icon size={18} /><strong>{item.title}</strong><span>{item.detail}</span></button>)}',
    'const [pendingSuggestion, setPendingSuggestion] = useState<string | null>(null);',
    'const setValue = (text: string) => { setPendingSuggestion(null); props.onDraftChange(previous => withDraftText(previous, text)); };',
    'const draftRef = useRef(props.draft);',
    'draftRef.current = props.draft;',
    'const draftBusyNow = () => draftRef.current.pendingReads > 0 || draftRef.current.submitting;',
    'const homeConfirm = pendingSuggestion !== null ? "suggestion" : props.pendingTemplate ? "template" : pendingNewTask ? "new-task" : null;',
    'useInlineConfirmFocus(homeConfirm, () => ref.current);',
    'const applySuggestion = (prompt: string) => {',
    'props.onResolveNewTask?.(false); props.onResolveTemplate?.(false);',
    'if (suggestionFillIntent(draftRef.current.text, prompt) === "confirm" || draftBusyNow()) { setPendingSuggestion(prompt); return; }',
    'setValue(prompt);',
    'ref.current?.focus();',
    'useEffect(() => { ref.current?.focus({ preventScroll: true }); }, []);',
    '<div className="home-suggestion-confirm" role="alert" data-home-suggestion-confirm>',
    '<span>建议会替换当前未发送的草稿。</span>',
    'if (draftBusyNow()) return; setValue(pendingSuggestion); ref.current?.focus();',
    '<div className="home-suggestion-confirm" role="alert" data-home-template-confirm>',
    'props.onResolveTemplate?.(true); ref.current?.focus();',
    '<div className="home-suggestion-confirm" role="alert" data-home-new-task-confirm>',
    'props.onResolveNewTask?.(true); ref.current?.focus();',
    '<button type="button" onClick={() => { props.onResolveNewTask?.(false); ref.current?.focus(); }}>取消</button>',
)

SUGGESTION_LINES = (
    '  { icon: IconSearch, title: "拆解岗位画像", detail: "把招聘需求转化为清晰的筛选依据", prompt: "请帮我拆解一个岗位的必备能力、加分项与待确认问题，并注明判断依据。" },',
    '  { icon: IconFolder, title: "对齐候选人履历", detail: "从经历与证据出发，找到合适的人", prompt: "请为我建立候选人履历与岗位要求的比对框架，区分来源事实、模型判断和待确认信息。" },',
    '  { icon: IconChat, title: "准备沟通话术", detail: "写一封有针对性、值得回复的邀约", prompt: "请帮我起草一份个性化招聘邀约，只准备草稿，等待我确认后再发送。" },',
    '  { icon: IconCockpit, title: "复盘招聘进展", detail: "梳理任务进度，明确下一步行动", prompt: "请帮我梳理当前招聘任务的进度、阻塞点与下一步待办，所有结论应附上依据。" },',
)

PRESERVED_BEHAVIOR_FRAGMENTS = (
    'const draftBusy = props.draft.pendingReads > 0 || props.draft.submitting;',
    'if (pendingNewTask || props.pendingTemplate) setPendingSuggestion(null);',
    '<button type="button" disabled={draftBusy} onClick={() => { if (draftBusyNow()) return; setValue(pendingSuggestion); ref.current?.focus(); }}>替换</button>',
    '<button type="button" onClick={() => setPendingSuggestion(null)}>取消</button>',
    '<button type="button" disabled={draftBusy} onClick={() => { props.onResolveTemplate?.(true); ref.current?.focus(); }}>替换</button>',
    '<button type="button" onClick={() => props.onResolveTemplate?.(false)}>取消</button>',
    '<button type="button" disabled={draftBusy} onClick={() => { props.onResolveNewTask?.(true); ref.current?.focus(); }}>丢弃草稿并开始</button>',
    'onSend={(text, skillIds) => props.onStartSessionWithPrompt(project ? `招聘项目：${props.folders.find(folder => folder.id === project)?.name}\\n\\n${text}` : text, "precision-match", props.activeModelProvider ?? "", props.activeModelId, skillIds)} />',
)

HOOK_COUNTS = {
    "useState": 3,
    "useRef": 3,
    "useEffect": 3,
    "useLayoutEffect": 0,
}

SEMANTIC_COUNTS = {
    'role="alert"': 3,
    "disabled={draftBusy}": 3,
    "data-home-suggestion-confirm": 1,
    "data-home-template-confirm": 1,
    "data-home-new-task-confirm": 1,
    "正在读取附件或转交消息，请稍候。": 3,
    "ref.current?.focus()": 5,
    "key={item.title}": 1,
    "onClick={() => applySuggestion(item.prompt)}": 1,
    "<item.icon size={18} />": 1,
}

CSS_FRAGMENTS = (
    f"{SCOPE} {{",
    "grid-template-columns: repeat(4, minmax(0, 1fr));",
    "gap: 12px;",
    "margin-top: 24px;",
    f"{SCOPE} > button {{",
    "min-height: 124px;",
    "background: var(--panel-bg);",
    "border-radius: var(--radius-xl);",
    f"{SCOPE} > button:hover {{",
    "background: var(--panel-bg-hover);",
    f"{SCOPE} > button:active {{",
    f"{SCOPE} > button:focus-visible {{",
    "outline: 2px solid var(--accent-cyan);",
    "outline-offset: 2px;",
    f"{SCOPE} > button > svg {{",
    "flex: 0 0 32px;",
    "padding: 7px;",
    "border-radius: 10px;",
    "background: color-mix(in srgb, var(--text-main) 6%, transparent);",
    f"{SCOPE} > button:hover > svg,",
    f"{SCOPE} > button:focus-visible > svg {{",
    f"{SCOPE} > button > strong {{",
    "font-weight: 550;",
    f"{SCOPE} > button > span {{",
    "color: var(--text-muted);",
    "@media (max-width: 1399px) {",
    "@media (max-width: 1199px) {",
    "grid-template-columns: repeat(2, minmax(0, 1fr));",
    "@media (max-width: 899px) {",
    "flex-direction: row;",
    "@media (max-width: 699px) {",
    "grid-template-columns: minmax(0, 1fr);",
    "@media (max-height: 680px) {",
    "@media (prefers-reduced-motion: reduce) {",
    "transition: none;",
)

REPLICA_FRAGMENTS = (
    ".starter-prompts { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 12px; margin-top: 28px; }",
    ".starter-prompts>button { text-align: left; border: 1px solid var(--border-color); border-radius: 14px; min-height: 126px; padding: 16px 14px 14px; display: flex; flex-direction: column; align-items: flex-start; background: transparent; cursor: pointer; transition: background var(--transition-fast); }",
    ".starter-prompts { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; }",
    ".starter-prompts { margin-top: 16px; }",
)

EXTRA_INVARIANTS = (
    "独立样式导入恰好一次",
    "四条建议顺序固定",
    "旧样式表保持 16 处基线引用",
    "899px 与低高度隐藏说明",
    "899px 与低高度切换横向卡片",
    "深浅主题对比度达到阈值",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _component_problems(component: str) -> list[str]:
    found = _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
    found.extend(_fragment_problems(component, SUGGESTION_LINES, COMPONENT))
    found.extend(_fragment_problems(component, PRESERVED_BEHAVIOR_FRAGMENTS, COMPONENT))
    for token, expected in HOOK_COUNTS.items():
        actual = component.count(token)
        if actual != expected:
            found.append(f"{COMPONENT} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    for token, expected in SEMANTIC_COUNTS.items():
        actual = component.count(token)
        if actual != expected:
            found.append(f"{COMPONENT} 的 {token} 数量变化：期望 {expected}，实际 {actual}")
    if component.count('import "../styles/home-starter-prompts.css";') != 1:
        found.append(f"{COMPONENT} 必须恰好导入一次独立覆盖样式")
    positions = [component.find(line) for line in SUGGESTION_LINES]
    if any(position < 0 for position in positions) or positions != sorted(positions):
        found.append(f"{COMPONENT} 的四条建议卡顺序或内容变化")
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
                found.append(f"选择器未限定在首页与建议卡作用域：{candidate}")
    return found


def _contrast_problems(tokens_css: str) -> list[str]:
    themes = style_contrast.theme_variables(tokens_css)
    checks = (
        ("--text-main", "--panel-bg", 4.5, "标题 / 卡片"),
        ("--text-main", "--panel-bg-hover", 4.5, "标题 / 悬停卡片"),
        ("--text-muted", "--panel-bg", 4.5, "说明 / 卡片"),
        ("--text-muted", "--panel-bg-hover", 4.5, "说明 / 悬停卡片"),
        ("--accent-cyan", "--bg-window", 3.0, "焦点环 / 页面背景"),
        ("--accent-cyan", "--panel-bg-hover", 3.0, "焦点环 / 悬停卡片"),
    )
    found: list[str] = []
    for theme, variables in themes.items():
        for foreground, background, minimum, label in checks:
            ratio = style_contrast.contrast_ratio(
                style_contrast.resolve_color(f"var({foreground})", variables),
                style_contrast.resolve_color(f"var({background})", variables),
            )
            if ratio < minimum:
                found.append(
                    f"{theme} 主题 {label} 对比度 {ratio:.2f} 低于 {minimum:.1f}:1"
                )
    return found


def _style_problems(styles: str, replica: str, tokens: str) -> list[str]:
    found = _fragment_problems(styles, CSS_FRAGMENTS, STYLES)
    found.extend(_fragment_problems(replica, REPLICA_FRAGMENTS, REPLICA))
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
    if "outline: none" in styles:
        found.append("焦点规则不得只移除 outline")
    if re.search(r"\border\s*:", styles):
        found.append("独立覆盖样式不得通过 order 改变建议卡顺序")
    if re.search(r"grid-auto-flow\s*:\s*dense", styles):
        found.append("独立覆盖样式不得使用 grid-auto-flow: dense")
    if "@keyframes" in styles or re.search(r"\banimation\s*:", styles):
        found.append("独立覆盖样式不得新增 keyframes 或 animation")
    for value in re.findall(r"transition\s*:\s*([^;]+);", styles):
        parts = [part.strip() for part in value.split(",")]
        if value.strip() == "none":
            continue
        if any(not part.endswith("var(--transition-fast)") for part in parts):
            found.append("过渡必须使用 var(--transition-fast) 或 none：" + value.strip())
    if styles.count("display: none;") != 2:
        found.append("899px 与 max-height: 680px 必须各保留一处说明隐藏规则")
    if styles.count("flex-direction: row;") != 2:
        found.append("899px 与 max-height: 680px 必须各保留一处横向卡片规则")
    span_body = style_contrast.rule_body(styles, f"{SCOPE} > button > span")
    if span_body is None:
        found.append("缺少建议卡说明文字规则")
    elif "color: var(--text-muted);" not in span_body or "var(--text-faint)" in span_body:
        found.append("建议卡说明文字必须使用 --text-muted 以满足悬停表面对比度")
    strong_body = style_contrast.rule_body(styles, f"{SCOPE} > button > strong")
    if strong_body is None or "color: var(--text-main);" not in strong_body:
        found.append("建议卡标题必须使用 --text-main")
    focus_body = style_contrast.rule_body(styles, f"{SCOPE} > button:focus-visible")
    if focus_body is None or "outline: 2px solid var(--accent-cyan);" not in focus_body:
        found.append("建议卡焦点态必须保留可见 outline")
    if replica.count(".starter-prompts") != 16:
        found.append(
            "replica.css 的 .starter-prompts 基线引用数量变化：期望 16，实际 "
            f"{replica.count('.starter-prompts')}"
        )
    found.extend(_contrast_problems(tokens))
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"首页建议卡视觉守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"首页建议卡视觉守卫变化 {label}：未检出")
    return 1


def _swap_suggestions(component: str) -> str:
    first, second = SUGGESTION_LINES[:2]
    return component.replace(first + "\n" + second, second + "\n" + first)


def _check_behaviors() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    tokens = _read(TOKENS)
    checked = 0
    checked += _expect_value(len(_component_problems(component)), 0, "干净首页组件")
    checked += _expect_detected(
        _component_problems(component.replace('import "../styles/home-starter-prompts.css";\n', "")),
        "缺少独立覆盖样式导入")
    checked += _expect_detected(
        _component_problems(component + '\nimport "../styles/home-starter-prompts.css";'),
        "重复导入独立覆盖样式")
    checked += _expect_detected(
        _component_problems(component.replace("key={item.title}", "key={item.detail}")),
        "丢失建议卡 key")
    checked += _expect_detected(
        _component_problems(component.replace(
            "onClick={() => applySuggestion(item.prompt)}", "onClick={() => undefined}")),
        "丢失建议卡回调")
    checked += _expect_detected(
        _component_problems(_swap_suggestions(component)),
        "改变建议卡顺序")
    checked += _expect_detected(
        _component_problems(component.replace(
            'if (suggestionFillIntent(draftRef.current.text, prompt) === "confirm" || draftBusyNow())',
            "if (false)")),
        "删除草稿确认与忙碌保护")
    checked += _expect_detected(
        _component_problems(component.replace(
            "props.onDraftChange(previous => withDraftText(previous, text))",
            "props.onDraftChange(() => ({ ...props.draft, text }))")),
        "绕过 withDraftText 直接覆盖草稿")
    checked += _expect_detected(
        _component_problems(component.replace("  draftRef.current = props.draft;\n", "")),
        "删除最新草稿同步")
    checked += _expect_detected(
        _component_problems(component.replace("    ref.current?.focus();\n", "", 1)),
        "删除建议应用后的输入焦点")
    checked += _expect_detected(
        _component_problems(component + "\nconst [extra, setExtra] = useState(0);"),
        "纯视觉改动引入额外状态")
    checked += _expect_detected(
        _component_problems(component.replace("data-home-suggestion-confirm", "data-home-other")),
        "丢失建议确认条标记")
    checked += _expect_value(len(_style_problems(styles, replica, tokens)), 0, "干净覆盖样式")
    checked += _expect_detected(
        _style_problems(styles + "\n.starter-prompts { display: block; }\n", replica, tokens),
        "新增未限定作用域的选择器")
    checked += _expect_detected(
        _style_problems(styles.replace(SCOPE, ".starter-prompts"), replica, tokens),
        "去掉首页与建议卡作用域")
    checked += _expect_detected(
        _style_problems(styles + f"\n{SCOPE} > button {{ color: #ff0000; }}\n", replica, tokens),
        "写死主题颜色")
    checked += _expect_detected(
        _style_problems(styles.replace("margin-top: 24px;", "margin-top: 24px !important;"), replica, tokens),
        "使用 !important")
    checked += _expect_detected(
        _style_problems("@import \"other.css\";\n" + styles, replica, tokens),
        "使用 @import")
    for label, old, new in (
        ("1399px 断点", "@media (max-width: 1399px) {", "@media (max-width: 1499px) {"),
        ("1199px 断点", "@media (max-width: 1199px) {", "@media (max-width: 1299px) {"),
        ("899px 断点", "@media (max-width: 899px) {", "@media (max-width: 999px) {"),
        ("699px 断点", "@media (max-width: 699px) {", "@media (max-width: 799px) {"),
        ("低高度断点", "@media (max-height: 680px) {", "@media (max-height: 780px) {"),
        ("减少动效", "@media (prefers-reduced-motion: reduce) {", "@media (prefers-reduced-motion: no-preference) {"),
    ):
        checked += _expect_detected(
            _style_problems(styles.replace(old, new), replica, tokens),
            f"缺少{label}")
    checked += _expect_detected(
        _style_problems(styles.replace("outline: 2px solid var(--accent-cyan);", "outline: none;"), replica, tokens),
        "丢失焦点 outline")
    checked += _expect_detected(
        _style_problems(styles.replace(f"{SCOPE} > button:hover {{", f"{SCOPE} > button:hover-x {{"), replica, tokens),
        "丢失 hover 规则")
    checked += _expect_detected(
        _style_problems(styles.replace(f"{SCOPE} > button:active {{", f"{SCOPE} > button:active-x {{"), replica, tokens),
        "丢失 active 规则")
    checked += _expect_detected(
        _style_problems(styles.replace("display: none;", "display: block;", 1), replica, tokens),
        "丢失窄窗说明隐藏")
    checked += _expect_detected(
        _style_problems(styles + f"\n{SCOPE} > button {{ order: 2; }}\n", replica, tokens),
        "使用 order 改变卡片顺序")
    checked += _expect_detected(
        _style_problems(styles + f"\n{SCOPE} {{ grid-auto-flow: dense; }}\n", replica, tokens),
        "使用 grid-auto-flow: dense")
    checked += _expect_detected(
        _style_problems(styles + "\n@keyframes pulse { from { opacity: 0; } to { opacity: 1; } }\n", replica, tokens),
        "引入 keyframes 动画")
    checked += _expect_detected(
        _style_problems(styles.replace("var(--transition-fast)", "200ms", 1), replica, tokens),
        "使用非令牌过渡时长")
    checked += _expect_detected(
        _style_problems(
            styles.replace("  color: var(--text-muted);\n  font-size: 11px;", "  color: var(--text-faint);\n  font-size: 11px;"),
            replica,
            tokens,
        ),
        "说明文字改用低对比度 --text-faint")
    checked += _expect_detected(
        _style_problems(styles, replica + "\n.starter-prompts { margin: 0; }", tokens),
        "旧样式表写入新建议卡样式")
    checked += _expect_detected(
        _style_problems(styles, replica.replace(".starter-prompts>button {", ".starter-prompts>button.legacy {"), tokens),
        "旧样式表丢失覆盖基线")
    checked += _expect_detected(
        _style_problems(styles, replica, tokens.replace("--text-muted: #ada99f;", "--text-muted: #202020;")),
        "低对比度说明文字令牌")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    styles = _read(STYLES)
    replica = _read(REPLICA)
    tokens = _read(TOKENS)
    problems = _component_problems(component) + _style_problems(styles, replica, tokens)
    if problems:
        raise ValueError("首页建议卡纯视觉边界不一致：" + "；".join(problems))
    return (
        len(COMPONENT_FRAGMENTS)
        + len(SUGGESTION_LINES)
        + len(PRESERVED_BEHAVIOR_FRAGMENTS)
        + len(CSS_FRAGMENTS)
        + len(REPLICA_FRAGMENTS)
        + len(HOOK_COUNTS)
        + len(SEMANTIC_COUNTS)
        + len(EXTRA_INVARIANTS)
    )


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_home_starter_prompts_visual.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_home_starter_prompts_visual.py")
    if "(#check_home_starter_prompts_visualpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_home_starter_prompts_visual.py 链接")
    require_documented_counts(
        docs, DOCS, "check_home_starter_prompts_visual.py", structure, behavior
    )
    guide = _read(GUIDE)
    if "首页建议卡" not in guide or "CPUI 0.4.3" not in guide:
        raise ValueError(f"{GUIDE} 的视觉语言需说明首页建议卡的 CPUI 样式边界")


def check_home_starter_prompts_visual() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_home_starter_prompts_visual()
    except (OSError, ValueError) as error:
        print(f"首页建议卡视觉核对失败，{error}", file=sys.stderr)
        return 2
    print(f"首页建议卡视觉边界一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
