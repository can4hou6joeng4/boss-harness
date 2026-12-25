#!/usr/bin/env python3
"""核对智能体 Markdown 排版的 CPUI 纯视觉切片与既有链接安全契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/RichMarkdown.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/markdown-surface.css"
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
    return count

def _check_behaviors(component: str, style: str) -> int:
    checks = (
        ("保留外链协议白名单", "EXTERNAL_SCHEMES" in component),
        ("保留 externalTarget 接线", "externalTarget" in component),
        ("保留代码块复制回执", "code-block-copy-btn" in component and "useClipboardCopy" in component),
        ("保留引文与行内链接类名", "chat-citation-pill" in component and "chat-inline-link" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
        ("不新增 IPC/RPC/网络", not re.search(r"(?:fetch|ipcRenderer|window\.boss|invoke|send[A-Z])", style)),
        ("不在 CSS 中重写链接目标", "href" not in style and not re.search(r"(?:^|[\s{;])content\s*:", style, re.M)),
    )
    return sum(_expect(condition, message) for message, condition in checks)

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_markdown_surface_visual.py" in docs, "技术文档缺少 MarkdownSurface guard 说明")
    except (OSError, ValueError) as error:
        print(f"MarkdownSurface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"MarkdownSurface visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
