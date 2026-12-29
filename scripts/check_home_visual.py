#!/usr/bin/env python3
"""核对 HomeView 的 CPUI scoped surface 与草稿确认契约。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/HomeView.tsx"
STATUS_CHILD = ROOT / "apps/desktop/src/renderer/src/components/WorkspaceStatus.tsx"
HINT_CHILD = ROOT / "apps/desktop/src/renderer/src/components/HomeKeyboardHint.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/home-surface.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".home-surface"
MEDIA = {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}
SELECTORS = {
    SCOPE, f"{SCOPE} .home-content", f"{SCOPE} .home-emblem", f"{SCOPE} .home-content h1",
    f"{SCOPE} .home-project-picker", f"{SCOPE} .home-project-picker > button",
    f"{SCOPE} .home-project-picker > button:hover", f"{SCOPE} .home-suggestion-confirm",
    f"{SCOPE} .home-suggestion-confirm > button", f"{SCOPE} .home-suggestion-confirm > button:hover",
    f"{SCOPE} .home-suggestion-confirm > button:focus-visible", f"{SCOPE} .home-suggestion-confirm > button:last-of-type",
    f"{SCOPE} .home-suggestion-confirm > button:disabled", f"{SCOPE} .home-keyboard-hint",
    f"{SCOPE} .home-keyboard-hint kbd",
}
TOKENS = ("--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-muted-foreground", "--cpui-border", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-6", "--cpui-control-height-sm", "--cpui-motion-fast")
ALLOWED_VARS = {"--font-display", "--radius-sm", "--radius-md"}
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
RUNTIME = re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(|window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|navigator\.clipboard|document\.(?:querySelector|createElement|write|execCommand)", re.I)
PURE_DISPLAY = re.compile(r"\buse[A-Z]\w*\s*\(|\bon[A-Z]\w*\s*=|\bref\s*=|\b(?:window|document)\b|dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def parse(css: str) -> list[tuple[str | None, str, str]]:
    source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = source.find("{", cursor, end)
            if opening < 0: raise ValueError("样式存在未闭合内容")
            prelude = source[cursor:opening].strip()
            depth, quote, index = 1, "", opening + 1
            while index < end and depth:
                char = source[index]
                if quote:
                    if char == quote: quote = ""
                elif char in ("'", '"'):
                    quote = char
                elif char == "{": depth += 1
                elif char == "}": depth -= 1
                index += 1
            if depth: raise ValueError("样式花括号不匹配")
            body = source[opening + 1:index - 1]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if media is not None or normalized not in MEDIA: raise ValueError("不允许的 at-rule")
                walk(opening + 1, index - 1, normalized)
            else:
                if "," in prelude or "{" in body or "}" in body: raise ValueError("selector 分组或嵌套样式不允许")
                selector = prelude.strip()
                if selector not in SELECTORS: raise ValueError(f"未允许 selector：{selector}")
                rules.append((media, selector, body.strip()))
            cursor = index
    walk(0, len(source), None)
    return rules

def style_errors(css: str) -> list[str]:
    source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    errors: list[str] = []
    if re.search(r"!\s*important\b|@import\b|\burl\s*\(|\\", source, re.I): errors.append("样式包含禁止能力")
    try: rules = parse(source)
    except ValueError as error: return [str(error)]
    seen: set[tuple[str | None, str]] = set(); base_motion: set[tuple[str, str]] = set(); reduced_motion: set[tuple[str, str]] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen: errors.append("重复 selector")
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS: errors.append("未登记 CSS 变量")
            if any(var not in ALLOWED_VARS and not var.startswith("--cpui-") for var in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value)): errors.append("未登记 CSS 变量")
            if COLOR.search(value): errors.append("硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I): errors.append("零时长动效")
            if name.startswith("transition") or name.startswith("animation"):
                motion = name.split("-", 1)[0]
                if media is None: base_motion.add((selector, motion))
                elif media == "@media (prefers-reduced-motion: reduce)":
                    if name != "transition-duration" or value != "0.01ms": errors.append("reduced-motion 动效时长错误")
                    reduced_motion.add((selector, motion))
                else: errors.append("响应式规则不得加入动效")
    if not base_motion.issubset(reduced_motion): errors.append("reduced-motion 未覆盖基础动效")
    return errors

def home_keyboard_hint_style_errors(css: str) -> list[str]:
    errors: list[str] = []
    try: rules = parse(css)
    except ValueError as error: return [str(error)]
    declarations: dict[tuple[str | None, str], dict[str, str]] = {}
    for media, selector, body in rules:
        values: dict[str, str] = {}
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            values[name] = value
        declarations[(media, selector)] = values
    base = declarations.get((None, f"{SCOPE} .home-keyboard-hint"), {})
    kbd = declarations.get((None, f"{SCOPE} .home-keyboard-hint kbd"), {})
    compact = declarations.get(("@media (max-width: 640px)", f"{SCOPE} .home-keyboard-hint"), {})
    if base.get("gap") != "var(--cpui-space-6)": errors.append("HomeKeyboardHint gap 必须使用 CPUI space token")
    if base.get("margin-top") != "var(--cpui-space-6)": errors.append("HomeKeyboardHint margin-top 必须使用 CPUI space token")
    if base.get("color") != "var(--cpui-muted-foreground)": errors.append("HomeKeyboardHint 文字必须使用 muted-foreground token")
    if kbd.get("margin-right") != "var(--cpui-space-1)": errors.append("HomeKeyboardHint kbd 间距必须使用 CPUI space token")
    if compact.get("gap") != "var(--cpui-space-3)": errors.append("HomeKeyboardHint 窄窗 gap 必须保留")
    return errors

def component_errors(component: str) -> list[str]:
    required = (
        'import "../styles/home-surface.css";', 'className="home-screen home-surface"', 'data-screen-label="新聊天"',
        'const homeConfirm = pendingSuggestion !== null ? "suggestion" : props.pendingTemplate ? "template" : pendingNewTask ? "new-task" : null;',
        'useInlineConfirmFocus(homeConfirm, () => ref.current);', 'suggestionFillIntent(draftRef.current.text, prompt)',
        'draftBusyNow()', 'withDraftText(previous, text)', 'role="menuitemradio"', 'aria-checked=',
        'onResolveTemplate?.(true)', 'onResolveNewTask?.(true)', 'role="alert"', 'disabled={draftBusy}',
        'onStartSessionWithPrompt',
    )
    errors = ["组件契约缺失" for fragment in required if component.count(fragment) == 0]
    if component.count('role="alert"') != 3: errors.append("确认条 alert 数量漂移")
    if component.count("disabled={draftBusy}") != 3: errors.append("确认条 busy 禁用契约漂移")
    if RUNTIME.search(component): errors.append("组件出现未登记 runtime 能力")
    return errors

def workspace_status_errors(child: str) -> list[str]:
    required = (
        'export interface WorkspaceStatusProps',
        'preview: boolean', 'harnessUp: boolean',
        'export function WorkspaceStatus({ preview, harnessUp }: WorkspaceStatusProps)',
        'className="workspace-status workspace-status-surface" role="status"',
        'preview || !harnessUp ? "status-dot preview" : "status-dot"',
        'preview ? "界面预览 · 使用示例数据"',
        'harnessUp ? "已连接本地招聘 Harness" : "本地招聘 Harness 未连接"',
        '<span className="status-divider">·</span>',
        'preview ? "对外操作由你确认" : "新会话默认只读"',
    )
    errors = ["WorkspaceStatus 契约缺失" for fragment in required if child.count(fragment) == 0]
    if child.count('<span') != 2: errors.append("WorkspaceStatus 状态点数量漂移")
    if child.count('className="workspace-status workspace-status-surface" role="status"') != 1: errors.append("WorkspaceStatus marker 数量漂移")
    if RUNTIME.search(child) or PURE_DISPLAY.search(child): errors.append("WorkspaceStatus 出现未登记 runtime 能力")
    return errors

def home_keyboard_hint_errors(child: str) -> list[str]:
    required = (
        'export interface HomeKeyboardHintProps',
        'lineBreakShortcut: string',
        'export function HomeKeyboardHint({ lineBreakShortcut }: HomeKeyboardHintProps)',
        'className="home-keyboard-hint"',
        '<kbd>/</kbd> 快捷指令',
        '<kbd>{lineBreakShortcut}</kbd> 换行',
    )
    errors = ["HomeKeyboardHint 契约缺失" for fragment in required if child.count(fragment) == 0]
    if child.count('<span>') != 2 or child.count('<kbd>') != 2:
        errors.append("HomeKeyboardHint span/kbd 数量漂移")
    if child.count('className="home-keyboard-hint"') != 1:
        errors.append("HomeKeyboardHint marker 数量漂移")
    if re.search(r"\b(?:role|aria-[\w-]+)\s*=", child):
        errors.append("HomeKeyboardHint 不应新增 role/ARIA")
    if PURE_DISPLAY.search(child):
        errors.append("HomeKeyboardHint 出现未登记 runtime 能力")
    return errors

def check() -> tuple[int, int]:
    component, status_child, hint_child, style, replica, docs = (read(path) for path in (COMPONENT, STATUS_CHILD, HINT_CHILD, STYLE, REPLICA, DOCS))
    errors = component_errors(component)
    errors.extend(workspace_status_errors(status_child))
    errors.extend(home_keyboard_hint_errors(hint_child))
    if component.count('import { HomeKeyboardHint } from "../components/HomeKeyboardHint";') != 1:
        errors.append("HomeKeyboardHint import 必须唯一")
    if component.count('<HomeKeyboardHint lineBreakShortcut={currentShortcutLabel("⇧ Enter")} />') != 1:
        errors.append("HomeKeyboardHint 挂载必须唯一")
    if 'className="home-keyboard-hint"' in component:
        errors.append("HomeView 不得残留 home-keyboard-hint 内联 marker")
    if errors: raise ValueError("；".join(errors))
    style_failures = style_errors(style)
    if style_failures: raise ValueError("样式契约失败：" + "；".join(style_failures))
    style_failures = home_keyboard_hint_style_errors(style)
    if style_failures: raise ValueError("HomeKeyboardHint 令牌契约失败：" + "；".join(style_failures))
    if re.search(r"(?:^|[\s{])\.(?:home-screen|home-content|home-emblem|home-project-picker|home-suggestion-confirm|home-keyboard-hint)(?:[\s.{:#[]|$)", replica): raise ValueError("replica.css 仍保留首页壳层规则")
    if ".starter-prompts" in replica: raise ValueError("replica.css 仍保留 starter prompts 规则")
    rules = parse(style)
    structures = len(rules) + len(TOKENS) + 10
    behaviors = 0
    for source in (component.replace("home-surface", "home-outside", 1), component.replace("role=\"alert\"", "role=\"note\"", 1), component.replace("disabled={draftBusy}", "disabled={false}", 1), component + "\nwindow.boss.request('x');"):
        if not component_errors(source): raise ValueError("组件变异未拒绝")
        behaviors += 1
    for source in (status_child.replace("role=\"status\"", "role=\"note\"", 1), status_child.replace("preview: boolean", "preview: string", 1), status_child + "\nfetch('x');"):
        if not workspace_status_errors(source): raise ValueError("WorkspaceStatus 组件变异未拒绝")
        behaviors += 1
    for source in (
        hint_child.replace("lineBreakShortcut: string", "lineBreakShortcut: number", 1),
        hint_child.replace("<kbd>{lineBreakShortcut}</kbd>", "<kbd>⇧ Enter</kbd>", 1),
        hint_child.replace("<span>", "<div>", 1),
        hint_child + "\nuseMemo(() => null);",
    ):
        if not home_keyboard_hint_errors(source): raise ValueError("HomeKeyboardHint 组件变异未拒绝")
        behaviors += 1
    mutations = (
        style + f"\n{SCOPE}, body {{ color: var(--cpui-muted); }}",
        style + f"\n{SCOPE} * {{ color: var(--cpui-muted); }}",
        style.replace("background: var(--cpui-background);", "background: #fff;", 1),
        style.replace("var(--cpui-background)", "var(--legacy-background)", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style.replace("@media (max-width: 640px)", "@media (max-width: 641px)", 1),
        style + f"\n{SCOPE} {{ color: var(--cpui-muted); }}",
    )
    for source in mutations:
        if not style_errors(source): raise ValueError("样式变异未拒绝")
        behaviors += 1
    hint_token_mutations = (
        style.replace("gap: var(--cpui-space-6);", "gap: 18px;", 1),
        style.replace("margin-top: var(--cpui-space-6);", "margin-top: 23px;", 1),
        style.replace("margin-right: var(--cpui-space-1);", "margin-right: 3px;", 1),
        style.replace("color: var(--cpui-muted-foreground);", "color: var(--cpui-muted);", 1),
    )
    for source in hint_token_mutations:
        if not home_keyboard_hint_style_errors(source): raise ValueError("HomeKeyboardHint 令牌变异未拒绝")
        behaviors += 1
    if "check_home_visual.py" not in docs: raise ValueError("技术参考未登记 guard")
    require_documented_counts(docs, str(DOCS), "check_home_visual.py", structures, behaviors)
    return structures, behaviors

def main() -> int:
    try:
        structures, behaviors = check()
    except (OSError, ValueError) as error:
        print(f"HomeView visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"HomeView visual: {structures} structural checks, {behaviors} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
