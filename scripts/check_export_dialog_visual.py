#!/usr/bin/env python3
"""核对 ExportDialog 的 CPUI scoped 视觉切片与导出行为契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ExportDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/export-dialog.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_export_dialog_visual.py"
SELECTORS = frozenset((
    ".export-dialog-surface .export-options",
    ".export-dialog-surface .export-options legend",
    ".export-dialog-surface .export-risk",
    ".export-dialog-surface .export-risk strong",
))
TOKENS = frozenset(("--cpui-muted", "--cpui-warning", "--cpui-space-1", "--cpui-space-2"))
FORBIDDEN = (
    re.compile(r"!\s*important\b|@import\b|@(?:font-face|supports|layer|keyframes)\b|\burl\s*\(|\bexpression\s*\(|(?:^|[;{])\s*behavior\s*:|(?:^|[;{])\s*-moz-binding\s*:", re.I),
    re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color(?:-mix)?|light-dark)\s*\(|\b(?:red|blue|green|white|black|yellow|orange|purple|transparent|gray|grey|silver|rebeccapurple|currentcolor)\b", re.I),
    re.compile(r"(?:\bcontent\s*:|\battr\s*\(|::(?:before|after|first-letter|first-line|selection)\b)", re.I),
    re.compile(r"\b(?:transition|animation)(?:-[a-z-]+)?\s*:", re.I),
    re.compile(r"\\", re.I),
)
FORBIDDEN_MESSAGES = (
    "样式包含危险资源、at-rule、运行时或 important",
    "样式包含硬编码颜色",
    "样式包含 content/attr 或伪元素",
    "样式包含未允许的 transition/animation",
    "样式包含 CSS escape",
)
RUNTIME = (
    re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I),
    re.compile(r"\b(?:ipcRenderer|WebSocket|EventSource|XMLHttpRequest)\b|\bpostMessage\s*\(", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|\b(?:eval|Function)\s*\(", re.I),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def clean(text: str) -> str:
    output: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(text) and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("样式注释未闭合")
            index = end + 2
            continue
        output.append(char)
        index += 1
    if quote is not None:
        raise ValueError("样式字符串未闭合")
    return "".join(output)


def opening_brace(text: str, start: int) -> int:
    quote: str | None = None
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
        elif char == "{":
            return index
    return -1


def matching(text: str, opening: int, end: int) -> int:
    depth = 1
    quote: str | None = None
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def parse_rules(css: str) -> list[tuple[str, str]]:
    text = clean(css)
    rules: list[tuple[str, str]] = []
    cursor = 0
    while cursor < len(text):
        while cursor < len(text) and (text[cursor].isspace() or text[cursor] == ";"):
            cursor += 1
        if cursor >= len(text):
            break
        opening = opening_brace(text, cursor)
        if opening < 0:
            raise ValueError("样式存在未闭合内容")
        closing = matching(text, opening, len(text))
        if closing < 0:
            raise ValueError("样式花括号不匹配")
        selector = text[cursor:opening].strip()
        body = text[opening + 1:closing].strip()
        if selector.startswith("@") or "," in selector or "\\" in selector or "*" in selector or "{" in body or "}" in body:
            raise ValueError("样式包含不允许的 at-rule、逗号或嵌套规则")
        if selector not in SELECTORS:
            raise ValueError(f"未允许 selector：{selector}")
        rules.append((selector, body))
        cursor = closing + 1
    return rules


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def style_problems(css: str) -> list[str]:
    source = clean(css)
    problems = [message for pattern, message in zip(FORBIDDEN, FORBIDDEN_MESSAGES) if pattern.search(source)]
    try:
        parsed = parse_rules(source)
    except ValueError as error:
        return problems + [str(error)]
    for _, body in parsed:
        variables = re.findall(r"var\(\s*(--[a-z0-9_-]+)", body, re.I)
        if any(variable.lower() not in {token.lower() for token in TOKENS} for variable in variables):
            problems.append("样式使用未登记主题变量")
        if any(pattern.search(body) for pattern in FORBIDDEN):
            problems.append("样式声明包含禁止内容")
    return problems


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        legacy = clean(read(LEGACY))
        parsed = parse_rules(style)
        structural = sum(expect(condition, message) for condition, message in (
            ('import "../styles/context-panel.css";' in component, "共享 context-panel.css 导入缺失"),
            ('import "../styles/export-dialog.css";' in component, "专属样式导入缺失"),
            ('className="context-panel export-dialog export-dialog-surface"' in component, "ExportDialog surface marker 缺失"),
            (len(parsed) == 4 and {selector for selector, _ in parsed} == SELECTORS, "必须只有四个精确作用域规则"),
            (all(token in style for token in TOKENS), "CPUI 令牌不完整"),
            (not any(name in legacy for name in (".export-options", ".export-risk")), "replica.css 仍残留导出专属规则"),
            (not style_problems(style), "样式包含禁止的资源、颜色、变量、动效或作用域"),
        ))
        behavior = sum(expect(condition, message) for condition, message in (
            ('title="导出会话"' in component and 'onClose={requestClose}' in component and 'closeDisabled={saving}' in component, "ModalSurface 关闭契约缺失"),
            ('aria-label="导出范围"' in component and 'aria-label="导出格式"' in component, "导出范围/格式无障碍标签缺失"),
            (component.count('type="radio"') == 5 and 'name="export-view"' in component and 'name="export-format"' in component, "导出单选项契约缺失"),
            (all(token in component for token in ("data-export-include", "data-export-ack", "data-export-risk")), "明文确认契约缺失"),
            (all(token in component for token in ("threadId, view: effectiveView, format, includeToolResults", "acknowledgePlaintext: includeToolResults && acknowledged")), "保存字段契约缺失"),
            (all(token in component for token in ('status.kind === "saved"', 'status.kind === "canceled"', 'status.kind === "error"', 'data-export-status="permissions"')), "导出状态契约缺失"),
            (all(token in component for token in ('clipboard.copy(status.result.fileName, "export-file")', 'window.boss?.revealExported?.()')), "回执辅助操作契约缺失"),
            (all(token in component for token in ("shouldFocusExportSave", "document.activeElement", "[data-export-save]")), "保存焦点契约缺失"),
            (not any(pattern.search(component) for pattern in RUNTIME), "组件新增危险运行时能力"),
            (not any(token in style for token in ("var(--text-", "var(--accent-", "var(--border-", "var(--btn-")), "样式仍使用旧主题变量"),
        ))
        mutations = (
            (".export-dialog-surface body { color: var(--cpui-muted); }", "body 越界 selector 未拒绝"),
            (".export-dialog-surface .export-options, .export-dialog-surface .export-risk { color: var(--cpui-muted); }", "逗号 selector 未拒绝"),
            (".export-dialog-surface .export-options { color: #fff; }", "硬编码颜色未拒绝"),
            (".export-dialog-surface .export-options { color: var(--text-main); }", "旧变量未拒绝"),
            (".export-dialog-surface .export-options { transition: opacity .2s; }", "任意 transition 未拒绝"),
            ("@media (max-width: 640px) { .export-dialog-surface .export-options { gap: 1px; } }", "media at-rule 未拒绝"),
            (".export-dialog-surface .export-options * { color: var(--cpui-muted); }", "通配后代 selector 未拒绝"),
            ("html { color: var(--cpui-muted); }", "全局 selector 未拒绝"),
            (".export-dialog-surface .export-options { color: var(--cpui-evil); }", "未登记 CPUI 令牌未拒绝"),
            (".export-dialog-surface .export-options { color: attr(data-color); }", "attr() 未拒绝"),
            (".export-dialog-surface .export-options\\x { color: var(--cpui-muted); }", "CSS escape selector 未拒绝"),
        )
        for mutation, message in mutations:
            rejected = bool(style_problems(mutation))
            if "body" in mutation or "," in mutation or "@media" in mutation:
                try:
                    parse_rules(mutation)
                except ValueError:
                    rejected = True
            behavior += expect(rejected, message)
        require_documented_counts(read(DOCS), str(DOCS.relative_to(ROOT)), SCRIPT, structural, behavior)
    except (OSError, ValueError) as error:
        print(f"ExportDialog visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ExportDialog visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
