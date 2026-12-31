#!/usr/bin/env python3
"""核对智能体 Markdown 排版的 CPUI 纯视觉切片与既有链接安全契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
COMPONENT = "apps/desktop/src/renderer/src/components/RichMarkdown.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/markdown-surface.css"
APP_CSS = "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MANIFEST = "scripts/check_manifest.txt"
SCRIPT = "check_markdown_surface_visual.py"
SCOPE = ".agent-markdown-surface"
ALLOWED_SELECTORS = {
    SCOPE, SCOPE + " p", SCOPE + " .chat-heading", SCOPE + " .chat-heading-1", SCOPE + " .chat-heading-2",
    SCOPE + " .chat-heading-3", SCOPE + " .chat-heading-4", SCOPE + " .chat-heading-5", SCOPE + " .chat-heading-6",
    SCOPE + " .chat-markdown-spacer", SCOPE + " .chat-inline-strong", SCOPE + " .code-block-feedback-success", SCOPE + " .code-block-feedback-muted",
    SCOPE + " .chat-blockquote", SCOPE + " .chat-list-item", SCOPE + " .chat-list-bullet", SCOPE + " .chat-list-num",
    SCOPE + " .chat-inline-code", SCOPE + " .chat-inline-link", SCOPE + " .chat-inline-link:hover",
    SCOPE + " .chat-inline-link:focus-visible", SCOPE + " .chat-inline-strong", SCOPE + " .chat-markdown-spacer", SCOPE + " .chat-citation-pill", SCOPE + " .chat-citation-pill:hover",
    SCOPE + " .chat-citation-pill:focus-visible", SCOPE + " .code-block-wrapper", SCOPE + " .code-block-header",
    SCOPE + " .code-block-copy-btn", SCOPE + " .code-block-copy-btn:hover", SCOPE + " .code-block-copy-btn:focus-visible",
    SCOPE + " .code-block-pre",
}

def _parse_scoped_css(style: str) -> None:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    for match in re.finditer(r"(?ms)(^|\})\s*([^@{}][^{}]*)\{([^{}]*)\}", cleaned):
        selectors = [part.strip() for part in match.group(2).split(",")]
        if any(selector not in ALLOWED_SELECTORS for selector in selectors):
            raise ValueError("MarkdownSurface CSS selector 越界：" + match.group(2).strip())
    if re.search(r"@media\s*\((?!max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)[^)]*\)", cleaned, re.I):
        raise ValueError("MarkdownSurface CSS media 越界")

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

ALLOWED_SELECTORS = frozenset({
    ".agent-markdown-surface", ".agent-markdown-surface p", ".agent-markdown-surface .chat-markdown-spacer",
    ".agent-markdown-surface .chat-inline-strong", ".agent-markdown-surface .chat-heading",
    *[f".agent-markdown-surface .chat-heading-{level}" for level in range(1, 7)],
    ".agent-markdown-surface .chat-blockquote", ".agent-markdown-surface .chat-list-item",
    ".agent-markdown-surface .chat-list-bullet", ".agent-markdown-surface .chat-list-num",
    ".agent-markdown-surface .chat-inline-code", ".agent-markdown-surface .chat-inline-link",
    ".agent-markdown-surface .chat-inline-link:hover", ".agent-markdown-surface .chat-inline-link:focus-visible",
    ".agent-markdown-surface .chat-citation-pill", ".agent-markdown-surface .chat-citation-pill:hover",
    ".agent-markdown-surface .chat-citation-pill:focus-visible", ".agent-markdown-surface .code-block-wrapper",
    ".agent-markdown-surface .code-block-header", ".agent-markdown-surface .code-block-copy-btn",
    ".agent-markdown-surface .code-block-copy-btn:hover", ".agent-markdown-surface .code-block-copy-btn:focus-visible",
    ".agent-markdown-surface .code-block-pre", ".agent-markdown-surface .code-block-feedback-success",
    ".agent-markdown-surface .code-block-feedback-muted", ".agent-markdown-surface .code-block-feedback-icon",
})

def _css_rules(style: str) -> list[tuple[str | None, str, str]]:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    rules: list[tuple[str | None, str, str]] = []
    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            depth = 1
            closing = opening + 1
            while closing < end and depth:
                if cleaned[closing] == "{": depth += 1
                elif cleaned[closing] == "}": depth -= 1
                closing += 1
            if depth:
                raise ValueError("CSS 花括号不匹配")
            closing -= 1
            selector = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            body = cleaned[opening + 1:closing]
            if selector.startswith("@"):
                if media is not None or selector not in ("@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"):
                    raise ValueError("不允许的 CSS at-rule：" + selector)
                walk(opening + 1, closing, selector)
            else:
                allowed = ALLOWED_SELECTORS
                if media == "@media (max-width: 640px)":
                    allowed = {".agent-markdown-surface .code-block-header", ".agent-markdown-surface .code-block-pre"}
                elif media == "@media (prefers-reduced-motion: reduce)":
                    allowed = {".agent-markdown-surface .chat-inline-link", ".agent-markdown-surface .chat-citation-pill", ".agent-markdown-surface .code-block-copy-btn"}
                if "," in selector or selector not in allowed:
                    raise ValueError("未允许的 Markdown selector：" + selector)
                if "{" in body or "}" in body:
                    raise ValueError("CSS 规则体包含嵌套区块")
                rules.append((media, selector, body))
            cursor = closing + 1
    walk(0, len(cleaned), None)
    return rules

def _check_style_contract(style: str) -> int:
    cleaned = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b|(?:transition|animation)\s*:\s*none\b", cleaned, re.I):
        raise ValueError("CSS 含外部资源、important 或 none 动效")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I):
        raise ValueError("CSS 含硬编码颜色")
    for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", cleaned):
        if not variable.startswith("--cpui-") and variable not in {"--radius-xs", "--radius-sm", "--radius-md", "--radius-full", "--font-mono"}:
            raise ValueError("CSS 含未登记变量：" + variable)
    if re.search(r"(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0+(?:\.0+)?(?:s|ms)\b", cleaned, re.I):
        raise ValueError("CSS 含零时长动效")
    rules = _css_rules(style)
    base_motion = {(selector, name.split("-", 1)[0]) for media, selector, body in rules if media is None for name in re.findall(r"(?m)(?:^|;)\s*((?:transition|animation)(?:-[a-z-]+)?)\s*:", body)}
    reduced_motion = {(selector, name.split("-", 1)[0]) for media, selector, body in rules if media == "@media (prefers-reduced-motion: reduce)" for name in re.findall(r"(?m)(?:^|;)\s*((?:transition|animation)(?:-[a-z-]+)?)\s*:", body)}
    if base_motion - reduced_motion:
        raise ValueError("基础动效缺少 reduced-motion 覆盖")
    for media, selector, body in rules:
        if media == "@media (prefers-reduced-motion: reduce)" and not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", body):
            raise ValueError("reduced-motion 必须使用 0.01ms")
    return len(rules)

def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "../styles/markdown-surface.css";',
        'className="agent-markdown agent-markdown-surface"',
        "EXTERNAL_SCHEMES",
        "externalTarget",
        'className="chat-citation-pill"',
        'className="chat-inline-link"',
        'className="chat-inline-code"',
        'className="code-block-wrapper"',
        'className="code-block-copy-btn"',
        'className="code-block-pre"',
        'className="chat-blockquote"',
        'className="chat-list-item"',
    )
    count = sum(_expect(fragment in component, f"RichMarkdown 缺少 {fragment}") for fragment in fragments)
    count += _expect(".agent-markdown-surface" in style, "CSS 未限定 agent-markdown-surface 作用域")
    scoped = all(
        ".agent-markdown-surface" in line
        for line in style.splitlines()
        if re.search(r"\.(?:chat-|code-block-)", line) and not line.strip().startswith(("@", "/", "*"))
    )
    count += _expect(scoped, "CSS 选择器未全部限定在 Markdown 排版作用域内")
    count += _expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CSS 未使用完整 CPUI surface/focus/motion token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗布局")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("transition-duration: 0.01ms" in style, "reduced-motion 必须使用 0.01ms")
    count += _expect("overflow-wrap: anywhere" in style and "max-width: 100%" in style, "缺少窄窗溢出保护")
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留外链协议白名单", "EXTERNAL_SCHEMES" in component),
        ("保留 externalTarget 接线", "externalTarget" in component),
        ("保留代码块复制回执", "code-block-copy-btn" in component and "useClipboardCopy" in component),
        ("以 React.memo 隔离内容未变重渲染", "const RichMarkdownComponent: React.FC<RichMarkdownProps> = ({ content }) => {" in component and "export const RichMarkdown = React.memo(RichMarkdownComponent);" in component),
        ("保留引文与行内链接类名", "chat-citation-pill" in component and "chat-inline-link" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不在 CSS 中重写链接目标", "href" not in style and not re.search(r"(?:^|[\s{;])content\s*:", style, re.M)),
        ("不使用零时长动效", not re.search(r"(?:transition|animation)[^;{}]*:\s*(?:0s|0ms|none)", style, re.I)),
        ("不使用旧样式变量", not re.search(r"--(?:btn|panel|text|border|bg)-", style)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        _parse_scoped_css(style)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        structures += _check_style_contract(style)
        behaviors = _check_behaviors(component, style)
        _expect("check_markdown_surface_visual.py" in docs, "技术文档缺少 MarkdownSurface guard 说明")
        _expect("check_markdown_surface_visual.py" in _read(MANIFEST), "manifest 缺少 MarkdownSurface guard")
        _expect(not re.search(r"(?m)^\s*\.(?:agent-markdown|chat-|code-block-)", _read(APP_CSS) + _read(REPLICA)), "旧 Markdown 全局规则未清理")
        plan_card_css = _read("apps/desktop/src/renderer/src/styles/plan-card.css")
        _expect(".plan-card-surface details > .agent-markdown" in plan_card_css, "PlanCard Markdown 作用域规则缺失")
        _expect("plan-card details>.agent-markdown" not in _read(REPLICA), "replica.css 残留 PlanCard Markdown 规则")
        require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"MarkdownSurface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"MarkdownSurface visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
