#!/usr/bin/env python3
"""核对会话区只读子表面的 CPUI scoped 视觉切片与既有交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/thread-sub-surface.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SURFACE = ".thread-sub-surface"
BASE_SELECTORS = {
    SURFACE + " .thread-header-bar", SURFACE + " .thread-header-title",
    SURFACE + " .mode-segmented-control", SURFACE + " .mode-segment-btn",
    SURFACE + " .mode-segment-btn:hover", SURFACE + " .mode-segment-btn:disabled",
    SURFACE + " .mode-segment-btn:disabled:hover", SURFACE + " .mode-segment-btn.active",
    SURFACE + " .mode-segment-btn:focus-visible", SURFACE + " .continuation-surface",
    SURFACE + " .continuation-surface p", SURFACE + " .turn-continuation-heading",
    SURFACE + " .turn-continuation-heading strong", SURFACE + " .turn-continuation-heading span",
    SURFACE + " .turn-continuation-boundary", SURFACE + " .turn-continuation-warning",
    SURFACE + " .turn-continuation-error", SURFACE + " .turn-continuation-action",
    SURFACE + " .turn-continuation-action:disabled", SURFACE + " .find-surface",
    SURFACE + " .find-surface input", SURFACE + " .find-surface input:focus-visible",
    SURFACE + " .thread-find-count", SURFACE + " .thread-find-details",
    SURFACE + " .thread-find-details input", SURFACE + " .find-surface button",
    SURFACE + " .find-surface button:hover:not(:disabled)", SURFACE + " .find-surface button:disabled",
    SURFACE + " .find-surface button:focus-visible", SURFACE + " .thread-find-close",
}
MEDIA_SELECTORS = {
    "@media (max-width: 699px)": {SURFACE + " .thread-header-bar", SURFACE + " .find-surface"},
    "@media (max-width: 640px)": {
        SURFACE + " .thread-header-bar", SURFACE + " .thread-header-title",
        SURFACE + " .mode-segmented-control", SURFACE + " .find-surface",
        SURFACE + " .find-surface input", SURFACE + " .thread-find-details",
    },
    "@media (prefers-reduced-motion: reduce)": {SURFACE + " .mode-segment-btn"},
}
ALLOWED_VARS = {"--statsbar-height", "--radius-xs", "--radius-sm"}
TOKENS = ("--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-danger", "--cpui-warning", "--cpui-ring", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-5", "--cpui-control-height-sm", "--cpui-control-height-md", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast")
OLD = re.compile(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)")
DANGEROUS = re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(|ipcRenderer|window\.boss|localStorage|sessionStorage|WebSocket|EventSource|@import|url\s*\(|!important|#[0-9a-fA-F]{3,8}|rgba?\s*\(|(?:^|[\s,(])0(?:\.0+)?\s*(?:s|ms)\b)")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def selectors(css: str):
    media = None
    for raw in css.splitlines():
        line = raw.strip()
        if line.startswith("@media"):
            media = line.split("{", 1)[0].strip()
            continue
        if line == "}":
            media = None
            continue
        if line.endswith("{"):
            yield media, line[:-1].strip()

def main() -> int:
    try:
        component = COMPONENT.read_text(encoding="utf-8")
        style = STYLE.read_text(encoding="utf-8")
        app_css = APP_CSS.read_text(encoding="utf-8")
        replica = REPLICA.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8")
        manifest = MANIFEST.read_text(encoding="utf-8")
        structural = 0
        for fragment in (
            'import "../styles/thread-sub-surface.css";',
            '<div className="thread-workspace thread-sub-surface">',
            '<section className="turn-continuation-notice continuation-surface" aria-label="中断回合续接状态">',
            '<div className="thread-find-bar find-surface" role="search" aria-label="在当前聊天中查找">',
            'className="thread-header-bar"', 'className={`mode-segment-btn',
        ):
            structural += expect(fragment in component, f"组件缺少 {fragment}")
        structural += expect("@media (max-width: 699px)" in style, "缺少 699px 规则")
        structural += expect("@media (max-width: 640px)" in style, "缺少 640px 规则")
        structural += expect("@media (prefers-reduced-motion: reduce)" in style, "缺少 reduced-motion 规则")
        structural += expect(all(token in style for token in TOKENS), "CPUI 令牌不完整")
        structural += expect("transition-duration: 0.01ms" in style, "reduced-motion 未降为 0.01ms")
        structural += expect("check_thread_sub_visual.py" in docs and "check_thread_sub_visual.py" in manifest, "文档或 manifest 未接线")
        for media, selector in selectors(style):
            allowed = MEDIA_SELECTORS.get(media, BASE_SELECTORS)
            structural += expect(selector in allowed, f"未登记或越界 selector: {selector}")
            structural += expect(selector.startswith(SURFACE), f"selector 未限定作用域: {selector}")
        structural += expect(not re.search(r"\b(?:thread-header-bar|turn-continuation-notice|thread-find-bar)\b", app_css), "app.css 残留旧子表面规则")
        structural += expect(not re.search(r"\b(?:thread-header-bar|turn-continuation-notice|thread-find-bar)\b", replica), "replica.css 残留旧子表面规则")
        behavior = 0
        for label, condition in (
            ("Esc 关闭查找", 'if (event.key === "Escape") { event.preventDefault(); closeFind(); }' in component),
            ("Enter 查找步进", 'if (event.key === "Enter") { event.preventDefault(); stepFind(event.shiftKey ? -1 : 1); }' in component),
            ("IME 保护", 'event.nativeEvent.isComposing || event.keyCode === 229' in component),
            ("续接播报", '<p role="status">正在核对持久检查点…</p>' in component),
            ("续接错误告警", 'className="turn-continuation-error" role="alert"' in component),
            ("续接焦点回执", 'data-continuation-action="continue"' in component and 'continuationFocus.current = "wait"' in component),
            ("查找计数播报", 'className="thread-find-count" role="status"' in component),
            ("数据属性集合稳定", sorted(set(re.findall(r"data-[a-z-]+", component))) == ["data-approval-approve", "data-continuation-action", "data-focus-miss", "data-focus-miss-dismiss", "data-message-edit-confirm", "data-restart-turn"]),
            ("无危险运行时", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(|ipcRenderer|window\.boss", component)),
            ("无危险 CSS", not DANGEROUS.search(style)),
            ("不改消息滚动容器", not re.search(r"messages-container|messages-inner|position\s*:|z-index\s*:", style)),
        ):
            behavior += expect(condition, label)
        print(f"ThreadSub visual: {structural} structural checks, {behavior} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"ThreadSub visual 检查失败：{error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

