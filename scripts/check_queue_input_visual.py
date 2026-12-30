#!/usr/bin/env python3
"""核对 QueueInputDialog 的 CPUI scoped surface 与只读复制契约。"""
from __future__ import annotations
from pathlib import Path
import re
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
COMPONENT = "apps/desktop/src/renderer/src/shell/QueueInputDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/queue-input.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_queue_input_visual.py"
SURFACE = ".queue-input-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog"
HEADING = SURFACE + " > .surface-heading"
CLOSE = HEADING + " > button"
FORM = SURFACE + " .queue-input-dialog"
NOTE = FORM + " > .dialog-note"
DETAIL = FORM + " > .queue-input-detail"
FACTS = FORM + " .queue-input-facts"
FACT_ITEM = FACTS + " span"
INPUT = FORM + " > .turn-queue-full-input"
ACTIONS = FORM + " > .dialog-actions.queue-input-actions"
FEEDBACK_OK = FORM + " .queue-input-copy-status"
FEEDBACK_ERROR = FORM + " .queue-input-copy-error"
BUTTON = FORM + " .dialog-actions > button"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
BASE = frozenset((ROOT_SELECTOR, HEADING, HEADING + " h2", CLOSE, CLOSE + ":hover", CLOSE + ":focus-visible", FORM, NOTE, DETAIL, FACTS, FACT_ITEM, INPUT, ACTIONS, FEEDBACK_OK, FEEDBACK_ERROR, BUTTON, BUTTON + ":hover", BUTTON + ":focus-visible", BUTTON + ":disabled"))
ALLOWED = {None: BASE, NARROW: frozenset((ROOT_SELECTOR, HEADING, FORM, ACTIONS, BUTTON)), REDUCED: frozenset((CLOSE, BUTTON))}
TOKENS = ("--cpui-background", "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-success", "--cpui-ring", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-5", "--cpui-control-height-md", "--cpui-motion-fast")
ALLOWED_VARS = {"--radius-sm", "--radius-md"}
RUNTIME = re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(|window\.boss|ipcRenderer|dangerouslySetInnerHTML|innerHTML|outerHTML|navigator\.clipboard|document\.(?:querySelector|createElement|write|execCommand)", re.I)
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
BUTTON_FOCUS_SELECTOR = BUTTON + ":focus-visible"
CLOSE_FOCUS_SELECTOR = CLOSE + ":focus-visible"
BUTTON_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
    "border-color": "var(--cpui-ring)",
}
CLOSE_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": POSITIVE_OFFSET,
    "border-color": "var(--cpui-ring)",
}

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
    problems: list[str] = []
    if re.search(r"!\s*important\b|@import\b|\burl\s*\(|\\", source, re.I): problems.append("样式包含禁止能力")
    try: rules = parse(source)
    except ValueError as error: return [str(error)]
    seen: set[tuple[str | None, str]] = set(); motions: set[tuple[str, str]] = set(); overrides: set[tuple[str, str]] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen: problems.append("重复 selector")
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS: problems.append("未登记 CSS 变量")
            if any(var not in ALLOWED_VARS and not var.startswith("--cpui-") for var in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value)): problems.append("未登记 CSS 变量")
            if COLOR.search(value): problems.append("硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I): problems.append("零时长动效")
            if name.startswith("transition") or name.startswith("animation"):
                if media is None: motions.add((selector, name.split("-", 1)[0]))
                elif media == REDUCED:
                    if name not in ("transition-duration", "animation-duration") or value != "0.01ms": problems.append("reduced-motion 动效时长错误")
                    overrides.add((selector, name.split("-", 1)[0]))
                else: problems.append("窄窗规则不得加入动效")
    for motion in motions:
        if motion not in overrides: problems.append("reduced-motion 未覆盖基础动效")
    return problems

def component_problems(component: str) -> list[str]:
    required = ('import "../styles/queue-input.css";', 'className="queue-input-surface"', 'returnFocus?: () => HTMLElement | null;', 'className="dialog-form queue-input-dialog"', 'className="turn-queue-full-input"', 'className="dialog-actions queue-input-actions"', 'disabled={!input}', 'onClick={onCopy}', 'type="button"', 'role="status"')
    problems = ["组件契约缺失" for fragment in required if component.count(fragment) != 1]
    if RUNTIME.search(component): problems.append("组件出现未登记 runtime 能力")
    return problems


def _focus_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        normalized = name.strip().lower()
        if not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs or None


def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    documents = dict(style_documents)
    documents["queue-input.css"] = style
    problems: list[str] = []
    try:
        parsed = parse(documents["queue-input.css"])
    except ValueError as error:
        return [str(error)]
    registered = {
        BUTTON_FOCUS_SELECTOR: BUTTON_FOCUS_DECLARATIONS,
        CLOSE_FOCUS_SELECTOR: CLOSE_FOCUS_DECLARATIONS,
    }
    seen: set[str] = set()
    for media, selector, body in parsed:
        if media is not None or selector not in registered:
            continue
        if selector in seen:
            problems.append(f"queue-input.css: {selector} 焦点规则重复声明")
            continue
        seen.add(selector)
        pairs = _focus_pairs(body)
        expected = registered[selector]
        if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
            problems.append(f"queue-input.css: {selector} 焦点声明集合失配")
    for selector in registered:
        if selector not in seen:
            problems.append(f"queue-input.css: 缺少 {selector} 焦点规则")
    for filename, css in documents.items():
        if filename == "queue-input.css":
            continue
        source = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", source):
            selector, body = match.group(1).strip(), match.group(2)
            if ":focus" not in selector:
                continue
            if not re.search(r"queue-input-surface|queue-input-dialog|queue-input-actions", selector):
                continue
            pairs = _focus_pairs(body)
            names = {name for name, _ in (pairs or ())}
            if names & {"outline", "all"} or any(name.startswith("outline-") for name in names):
                problems.append(f"{filename}: {selector} 不得声明焦点几何")
    return problems

def check() -> tuple[int, int]:
    component, style, replica, docs = (read(path) for path in (COMPONENT, STYLE, REPLICA, DOCS))
    if component_problems(component): raise ValueError("；".join(component_problems(component)))
    if SURFACE in replica: raise ValueError("replica.css 残留完整输入 surface 选择器")
    errors = style_problems(style)
    if errors: raise ValueError("样式契约失败：" + "；".join(errors))
    rules = parse(style)
    for token in TOKENS:
        if token not in style: raise ValueError(f"缺少 CPUI token：{token}")
    for fragment in ("width: min(620px, calc(100vw - 28px));", "max-height: min(88vh, 680px);", "overflow-wrap: anywhere;", "overscroll-behavior: contain;", "transition-duration: 0.01ms;"):
        if fragment not in style: raise ValueError(f"样式缺少关键声明：{fragment}")
    style_documents = {path.name: read(str(STYLES_DIR / path.name)) for path in sorted(STYLES_DIR.glob("*.css"))}
    focus_problems = focus_errors(style, style_documents)
    if focus_problems: raise ValueError("队列消息弹窗焦点环边界失败：" + "；".join(focus_problems))
    structure = 4 + len(TOKENS) + 5 + len(rules); behavior = 0
    for source in (component.replace("queue-input-surface", "queue-input-outside", 1), component.replace("disabled={!input}", "disabled={false}", 1), component + "\nwindow.boss.request('x');"):
        if not component_problems(source): raise ValueError("组件变异未拒绝")
        behavior += 1
    for source in (style + "\n.queue-input-surface .outside { color: var(--cpui-foreground); }", style.replace(ROOT_SELECTOR + " {", ROOT_SELECTOR + ", body {", 1), style.replace("background: var(--cpui-surface);", "background: #fff;", 1), style.replace("var(--cpui-surface)", "var(--legacy-surface)", 1), style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1), style.replace("@media (max-width: 640px)", "@media (max-width: 700px)", 1), style + "\n.queue-input-surface { color: var(--cpui-foreground); }"):
        if not style_problems(source): raise ValueError("样式变异未拒绝")
        behavior += 1
    focus_rejections = (
        (style.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1), "页脚按钮焦点不得回流正向偏移"),
        (style + "\n" + BUTTON_FOCUS_SELECTOR + " { outline: none; }", "页脚按钮焦点规则不得重复回流"),
        (style + "\n" + CLOSE_FOCUS_SELECTOR + " { all: unset; }", "关闭按钮焦点规则不得使用 all 重置"),
        (style.replace(
            BUTTON_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  border-color: var(--cpui-ring);\n}",
            BUTTON_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  border-color: var(--cpui-ring);\n  outline-width: 0;\n}",
            1), "页脚按钮焦点规则不得追加 outline longhand"),
        (style.replace(
            CLOSE_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + POSITIVE_OFFSET + ";\n  border-color: var(--cpui-ring);\n}",
            CLOSE_FOCUS_SELECTOR + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  border-color: var(--cpui-ring);\n}",
            1), "关闭按钮焦点不得改为内嵌偏移"),
    )
    for source, label in focus_rejections:
        if source == style: raise ValueError("队列消息弹窗焦点 mutation 未改变输入：" + label)
        mutated_documents = dict(style_documents)
        mutated_documents["queue-input.css"] = source
        if not focus_errors(source, mutated_documents): raise ValueError("队列消息弹窗焦点变异未拒绝：" + label)
        behavior += 1
    cross_file = dict(style_documents)
    cross_file["app.css"] = style_documents["app.css"] + "\n" + SURFACE + " .queue-input-dialog .dialog-actions > button:focus-visible { outline: none; }"
    if not focus_errors(style, cross_file): raise ValueError("其他样式表不得覆盖队列消息弹窗焦点环")
    behavior += 1
    safe_cross_file = dict(style_documents)
    safe_cross_file["app.css"] = style_documents["app.css"] + "\n.unrelated-surface .queue-note { color: var(--cpui-muted); }"
    if focus_errors(style, safe_cross_file): raise ValueError("非焦点跨样式表规则不应误判")
    behavior += 1
    if f"`{SCRIPT}`" not in docs: raise ValueError("技术参考缺少守卫小节")
    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior

def main() -> int:
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"QueueInputDialog visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"QueueInputDialog visual: {structure} structural checks, {behavior} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
