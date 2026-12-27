#!/usr/bin/env python3
"""核对队列编辑、单项撤回与批量撤回弹窗的 CPUI scoped 视觉契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/queue-dialogs.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_queue_dialogs_visual.py"
SURFACE = ".queue-dialogs-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog"
HEADING = SURFACE + " > .surface-heading"
CLOSE = HEADING + " > button"
FORM = SURFACE + " .queue-input-dialog"
NOTE = FORM + " > .dialog-note"
EDITOR = SURFACE + " .queue-input-editor"
EDITOR_FOCUS = EDITOR + ":focus-visible"
EDITOR_DISABLED = EDITOR + ":disabled"
META = SURFACE + " .queue-input-editor-meta"
WARNING = META + " .is-warning"
ERROR = SURFACE + " .queue-input-edit-error"
INPUT = SURFACE + " .turn-queue-full-input"
FACTS = SURFACE + " .queue-input-facts"
FACT_ITEM = FACTS + " span"
ACTIONS = SURFACE + " .dialog-actions"
BUTTON = ACTIONS + " > button"
BUTTON_HOVER = BUTTON + ":hover"
BUTTON_FOCUS = BUTTON + ":focus-visible"
BUTTON_DISABLED = BUTTON + ":disabled"
DANGER = BUTTON + ".danger-button"
BATCH = SURFACE + " .queue-batch-remove-list"
BATCH_ITEM = BATCH + " li"
BATCH_LABEL = BATCH_ITEM + " span"
BATCH_TEXT = BATCH_ITEM + " p"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
BASE = frozenset((ROOT_SELECTOR, HEADING, HEADING + " h2", CLOSE, CLOSE + ":hover", CLOSE + ":focus-visible", FORM, NOTE, EDITOR, EDITOR_FOCUS, EDITOR_DISABLED, META, WARNING, ERROR, INPUT, FACTS, FACT_ITEM, ACTIONS, BUTTON, BUTTON_HOVER, BUTTON_FOCUS, BUTTON_DISABLED, DANGER, BATCH, BATCH_ITEM, BATCH_LABEL, BATCH_TEXT))
ALLOWED = {None: BASE, NARROW: frozenset((ROOT_SELECTOR, HEADING, FORM, ACTIONS, BUTTON)), REDUCED: frozenset((CLOSE, BUTTON))}
TOKENS = ("--cpui-background", "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-ring", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-5", "--cpui-control-height-md", "--cpui-motion-fast")
VARS = {"--radius-sm", "--radius-md"}
RUNTIME = re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(|window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|navigator\.clipboard|document\.(?:querySelector|createElement|write|execCommand)", re.I)
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)

def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")

def parse(css: str) -> list[tuple[str | None, str, str]]:
    source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    result: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = source.find("{", cursor, end)
            if opening < 0: raise ValueError("样式存在未闭合内容")
            prelude = source[cursor:opening].strip()
            depth, quote, escaped, index = 1, "", False, opening + 1
            while index < end and depth:
                char = source[index]
                if escaped: escaped = False
                elif char == "\\": escaped = True
                elif quote:
                    if char == quote: quote = ""
                elif char in ("'", '"'): quote = char
                elif char == "{": depth += 1
                elif char == "}": depth -= 1
                index += 1
            if depth: raise ValueError("样式花括号不匹配")
            body = source[opening + 1:index - 1]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if media is not None or normalized not in (NARROW, REDUCED): raise ValueError("不允许的 at-rule")
                walk(opening + 1, index - 1, normalized)
            else:
                if "," in prelude or "{" in body or "}" in body: raise ValueError("selector 分组或嵌套样式不允许")
                selector = prelude.strip()
                if selector not in ALLOWED.get(media, frozenset()): raise ValueError(f"未允许 selector：{selector}")
                result.append((media, selector, body.strip()))
            cursor = index
    walk(0, len(source), None)
    return result

def style_problems(css: str) -> list[str]:
    source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    if re.search(r"!\s*important\b|@import\b|\burl\s*\(|\\", source, re.I): return ["样式包含禁止能力"]
    try: rules = parse(source)
    except ValueError as error: return [str(error)]
    problems: list[str] = []; seen: set[tuple[str | None, str]] = set(); motions: set[str] = set(); overrides: set[str] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen: problems.append("重复 selector")
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and not name.startswith("--cpui-") and name not in VARS: problems.append("未登记 CSS 变量")
            if any(var not in VARS and not var.startswith("--cpui-") for var in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value)): problems.append("未登记 CSS 变量")
            if COLOR.search(value): problems.append("硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I): problems.append("零时长动效")
            if name.startswith("transition") or name.startswith("animation"):
                if media is None: motions.add(selector)
                elif media == REDUCED:
                    if name != "transition-duration" or value != "0.01ms": problems.append("reduced-motion 动效时长错误")
                    overrides.add(selector)
                else: problems.append("窄窗规则不得加入动效")
    for selector in motions:
        if selector not in overrides: problems.append("reduced-motion 未覆盖基础动效")
    return problems

def component_problems(component: str) -> list[str]:
    required = ('import "../styles/queue-dialogs.css";', 'className="queue-dialogs-surface queue-edit-dialog"', 'className="queue-dialogs-surface queue-remove-dialog"', 'className="queue-dialogs-surface queue-remove-dialog queue-batch-remove-dialog"', "data-queue-remove-input", "queue-input-editor-meta", "queue-batch-remove-list", "sliceCodePoints(item.input, REMOVE_PREVIEW_INPUT_LIMIT)", "closeDisabled={saving}", 'role="alert"', "data-queue-remove={item.id}", "data-queue-edit={item.id}", "batchFocusPending.current", "removeOrder.current", "editOrder.current")
    return ["组件契约缺失" for fragment in required if component.count(fragment) < 1] + (["组件出现未登记 runtime 能力"] if RUNTIME.search(component) else [])

def check() -> tuple[int, int]:
    component, style, replica, docs = (read(path) for path in (COMPONENT, STYLE, REPLICA, DOCS))
    errors = component_problems(component)
    if errors: raise ValueError("；".join(errors))
    if any(fragment in replica for fragment in (".queue-input-editor", ".queue-input-editor-meta", ".queue-input-edit-error", ".queue-batch-remove-list", ".turn-queue-batch", ".turn-queue-full-input")): raise ValueError("replica.css 残留队列弹窗旧规则")
    errors = style_problems(style)
    if errors: raise ValueError("样式契约失败：" + "；".join(errors))
    rules = parse(style)
    for token in TOKENS:
        if token not in style: raise ValueError(f"缺少 CPUI token：{token}")
    structure = len(rules) + len(TOKENS) + 10
    behavior = 0
    component_mutations = (("queue-dialogs-surface", "queue-dialogs-outside"), ("data-queue-remove-input", "data-queue-remove-missing"), ("closeDisabled={saving}", "closeDisabled={false}"), ("sliceCodePoints(item.input, REMOVE_PREVIEW_INPUT_LIMIT)", "item.input"), ("batchFocusPending.current", "batchFocusPending.broken"), ("removeOrder.current", "removeOrder.broken"))
    for old, new in component_mutations:
        if not component_problems(component.replace(old, new)): raise ValueError("组件变异未拒绝")
        behavior += 1
    style_mutations = (("var(--cpui-surface)", "var(--legacy-surface)"), ("border-color: var(--cpui-border);", "border-color: #fff;"), ("@media (max-width: 640px)", "@media (max-width: 700px)"), (".queue-dialogs-surface .outside", ".outside"), ("transition-duration: 0.01ms;", "transition-duration: 0s;"))
    for old, new in style_mutations:
        candidate = style.replace(old, new, 1) if old in style else style + "\n" + new + " { color: var(--cpui-foreground); }"
        if not style_problems(candidate): raise ValueError("样式变异未拒绝")
        behavior += 1
    if SCRIPT not in docs: raise ValueError("技术参考缺少守卫小节")
    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior

if __name__ == "__main__":
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"Queue dialogs visual 检查失败：{error}", file=sys.stderr); raise SystemExit(1)
    print(f"Queue dialogs visual: {structure} structural checks, {behavior} behavior checks passed")
