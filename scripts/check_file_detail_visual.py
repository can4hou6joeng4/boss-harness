#!/usr/bin/env python3
"""核对资料库文件详情弹窗的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/file-detail-surface.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".file-detail-surface"
ALLOWED_MEDIA = {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}
ALLOWED_SELECTORS = {
    SCOPE + " .file-reference-detail-surface",
    SCOPE + " .file-reference-detail-surface > svg",
    SCOPE + " .file-reference-detail-surface > code",
    SCOPE + " .file-reference-detail-surface > p",
    SCOPE + " .file-reference-detail-surface .library-detail-actions",
    SCOPE + " .file-reference-detail-surface .library-detail-actions > button",
    SCOPE + " .file-reference-detail-surface .library-detail-actions > button:hover",
    SCOPE + " .file-reference-detail-surface .library-detail-actions > button:focus-visible",
    SCOPE + " .file-reference-detail-surface .library-copy-note",
}
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
NAMED_COLORS = {"black", "white", "red", "blue", "green", "yellow", "purple", "orange", "gray", "grey", "rebeccapurple"}
RUNTIME = ("fetch(", "ipcRenderer", "window.boss", "localStorage", "sessionStorage", "setTimeout(", "setInterval(", "dangerouslySetInnerHTML", "innerHTML", "querySelector(", "WebSocket(", "eval(", "href=", "src=", "window.open", "postMessage(")

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(value: bool, message: str) -> int:
    if not value:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                if cleaned[cursor:end].strip(): raise ValueError("CSS 声明块缺少花括号")
                return
            previous = cleaned.rfind("}", start, opening)
            prelude = cleaned[max(start, previous + 1):opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA or contexts: raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = [item.strip() for item in prelude.split(",")]
                if not selectors or any(item not in ALLOWED_SELECTORS for item in selectors): raise ValueError("越界或通配 selector：" + prelude)
                if "{" in body or "}" in body: raise ValueError("不允许嵌套 CSS 规则")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(css: str) -> list[str]:
    cleaned = strip_comments(css)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important", cleaned, re.I): errors.append("样式安全边界失败")
    if re.search(r"var\(\s*--(?!cpui-)[a-z0-9_-]+", cleaned, re.I): errors.append("存在未登记旧 CSS 变量")
    if re.search(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*\b(?:none|0s|0ms|0\.0s|0\.0ms)\b", cleaned, re.I): errors.append("禁止无效动效")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value): errors.append("存在硬编码颜色")
            if set(re.findall(r"(?<![-\w])([A-Za-z]+)(?![-\w])", value.lower())) & NAMED_COLORS: errors.append("存在命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if "transition-duration: 0.01ms" not in cleaned: errors.append("缺少 0.01ms 动效约束")
    base_motion = {(selector, name) for selector, body, contexts in parsed if not contexts for name in re.findall(r"\b(transition|animation)\s*:", body)}
    reduced_motion = {(selector, name) for selector, body, contexts in parsed if contexts and any("prefers-reduced-motion" in context for context in contexts) for name in re.findall(r"\b(transition|animation)-duration\s*:", body)}
    if not base_motion.issubset(reduced_motion): errors.append("reduced-motion 未覆盖基础动效")
    return errors

def reject(css: str, label: str) -> None:
    baseline = SCOPE + " { transition: color var(--cpui-motion-fast); } @media (prefers-reduced-motion: reduce) { " + SCOPE + " { transition-duration: 0.01ms; } }"
    if not style_errors(baseline + "\n" + css): raise ValueError("mutation 未拒绝：" + label)

def main() -> int:
    try:
        component, style, replica, docs = read(COMPONENT), read(STYLE), read(REPLICA), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/file-detail-surface.css";') == 1, "样式导入必须唯一")
        structures += expect('className="file-reference-detail file-reference-detail-surface"' in component, "FileDetail inner marker 缺失")
        structures += expect('className="file-detail-surface"' in component, "ModalSurface marker 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(".file-reference-detail" not in replica, "replica.css 仍保留 FileDetail 规则")
        structures += expect(".library-detail-actions" not in replica, "replica.css 仍保留详情按钮规则")
        for token in ("--cpui-muted", "--cpui-foreground", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-space-4", "--cpui-motion-fast"):
            structures += expect(token in style, "缺少 CPUI token：" + token)
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式规则缺失")
        behaviors = 0
        for fragment in ("selected && <ModalSurface", "<ModalSurface title={selected.name || selected.path}", "selected.path", "copyLibraryText(selected.path", "onClick={() => setFile(null)}", 'role="status"', "library-copy-note", "formatCount(selected.additions)", "formatCount(selected.deletions)", "formatCount(selected.occurrences)", "内核尚未提供文件读取接口"):
            behaviors += expect(fragment in component, "行为契约缺失：" + fragment)
        start = component.find('  if (page === "library") {')
        end = component.find('  return <div className="workspace-page workspace-pages-surface" data-screen-label="技能与工具"', start)
        library = component[start:end]
        for pattern in RUNTIME: behaviors += expect(pattern not in library, "资料库区块出现危险 runtime：" + pattern)
        for mutation, label in ((SCOPE + ", body { color: var(--cpui-muted); }", "comma"), (SCOPE + "-evil { color: var(--cpui-muted); }", "prefix"), (SCOPE + " * { color: var(--cpui-muted); }", "wildcard"), (SCOPE + " { color: hsl(0 0% 0%); }", "hsl"), (SCOPE + " { color: rebeccapurple; }", "named color"), (SCOPE + " { color: var(--cpui-muted) !IMPORTANT; }", "important"), (SCOPE + " { background: URL(https://example.test); }", "url"), (SCOPE + " { transition: opacity 0s; }", "zero motion"), ("@media (min-width: 1px) { " + SCOPE + " { color: var(--cpui-muted); } }", "media")):
            reject(mutation, label); behaviors += 1
        structures += expect("check_file_detail_visual.py" in docs, "技术参考未登记 guard")
        require_documented_counts(docs, str(DOCS), "check_file_detail_visual.py", structures, behaviors)
        print("FileDetail visual contract passed: " + str(structures) + " structural checks, " + str(behaviors) + " behavior checks")
        return 0
    except (OSError, ValueError) as error:
        print("FileDetail visual contract failed: " + str(error), file=sys.stderr)
        return 2

if __name__ == "__main__": raise SystemExit(main())
