#!/usr/bin/env python3
"""核对通知弹窗 CPUI scoped 视觉边界与轮询、焦点和审批定位契约。"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/NotificationsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/notifications-dialog.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCOPE = ".notifications-surface"
REDUCED = "@media (prefers-reduced-motion: reduce)"
BASE = frozenset(f"{SCOPE}{suffix}" for suffix in (
    "", " .notification-empty", " .notification-empty h3", " .notification-empty p",
    " .notification-empty > span", " .notification-toolbar", " .notification-toolbar > span",
    " .notification-toolbar .secondary-button", " .notification-refresh-stale",
    " .notification-refresh-stale > span", " .notification-refresh-stale .secondary-button",
    " .notification-list", " .notification-group", " .notification-group-heading",
    " .notification-group-thread", " .notification-group-list", " .notification-row",
    " .notification-row:hover:not(:disabled)", " .notification-row:disabled", " .notification-row:focus-visible",
    " .notification-row-heading", " .notification-row-heading strong",
    " .notification-remaining", " .notification-row-summary",
))
MEDIA_640 = frozenset(f"{SCOPE}{suffix}" for suffix in (
    "", " .notification-toolbar", " .notification-refresh-stale",
    " .notification-row-heading", " .notification-row-summary",
))
ALLOWED = {None: BASE, "@media (max-width: 640px)": MEDIA_640, REDUCED: frozenset((SCOPE + " .notification-row",))}
ALLOWED_VARS = frozenset(("--radius-md", "--radius-lg"))
TOKENS = ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-warning", "--cpui-ring", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4", "--cpui-space-5", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast")
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
NAMED = frozenset("black white red blue green yellow gray orange purple pink brown teal navy silver gold".split())
ZERO = re.compile(r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I)

def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1; quote = ""; escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped: escaped = False; continue
        if char == "\\": escaped = True; continue
        if quote:
            if char == quote: quote = ""
            continue
        if char in ("'", "\""): quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse_rules(css: str):
    cleaned = strip_comments(css); rules = []; seen = set()
    def walk(start: int, end: int, context: str | None):
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0 or closing > end: raise ValueError("CSS 花括号不完整")
            prelude = " ".join(cleaned[cursor:opening].strip().split()); body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if context is not None or prelude not in ALLOWED: raise ValueError("不允许的媒体区块：" + prelude)
                walk(opening + 1, closing, prelude)
            else:
                if context not in ALLOWED or "," in prelude or "*" in prelude or "::" in prelude: raise ValueError("越界或危险 selector：" + prelude)
                selector = " ".join(prelude.split())
                if selector not in ALLOWED[context]: raise ValueError("未登记 selector：" + selector)
                key = (context, selector)
                if key in seen: raise ValueError("重复 selector：" + selector)
                seen.add(key); rules.append((context, selector, body))
            cursor = closing + 1
    walk(0, len(cleaned), None)
    return rules

def style_errors(style: str) -> list[str]:
    css = strip_comments(style); errors = []
    try: rules = parse_rules(css)
    except ValueError as error: return [str(error)]
    if re.search(r"@import|@font-face|\burl\s*\(|!important|(?:^|[;{}\s])content\s*:", css, re.I): errors.append("危险 CSS")
    motions = {}; overrides = {}
    for ordinal, (context, selector, body) in enumerate(rules):
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            prop, value = (part.strip() for part in declaration.split(":", 1)); prop = prop.lower()
            if prop.startswith("--") and not prop.startswith("--cpui-") and prop not in ALLOWED_VARS: errors.append("未登记属性 " + prop)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS: errors.append("未登记变量 " + variable)
            if COLOR.search(value) or {word.lower() for word in re.findall(r"[A-Za-z]+", value)} & NAMED: errors.append("硬编码颜色")
            if context == REDUCED:
                if prop != "transition-duration" or value != "0.01ms": errors.append("reduced-motion 必须为 0.01ms")
                overrides[selector] = ordinal
            elif prop.startswith("transition") or prop.startswith("animation"):
                if ZERO.search(value) or re.search(r"\bnone\b", value): errors.append("非法动效")
                motions[selector] = ordinal
    for selector, ordinal in motions.items():
        if selector not in overrides or overrides[selector] <= ordinal: errors.append("缺少 reduced 覆盖 " + selector)
    for token in TOKENS:
        if token not in css: errors.append("缺少 token " + token)
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", css): errors.append("存在旧变量")
    return errors

def main() -> int:
    component = COMPONENT.read_text(encoding="utf-8"); style = STYLE.read_text(encoding="utf-8")
    replica = REPLICA.read_text(encoding="utf-8"); docs = DOCS.read_text(encoding="utf-8"); manifest = MANIFEST.read_text(encoding="utf-8")
    structural = 0; behavior = 0
    required = (
        'import "../styles/notifications-dialog.css";',
        '<ModalSurface title="通知" onClose={onClose} className="notifications-dialog notifications-surface">',
        "createSingleFlightReload", "listPendingApprovals(100)", "window.setInterval(refreshIfVisible, 15_000)",
        "window.addEventListener(\"focus\", onFocus)", "document.addEventListener(\"visibilitychange\", refreshIfVisible)",
        "clearInterval(timer)", "removeEventListener(\"visibilitychange\", refreshIfVisible)",
    )
    structural += sum(1 for item in required if item in component)
    if structural != len(required): raise ValueError("组件结构契约缺失")
    errors = style_errors(style)
    if errors: raise ValueError("CSS 边界失败：" + "；".join(errors))
    structural += 1; structural += int("check_notifications_dialog_visual.py" in docs and "check_notifications_dialog_visual.py" in manifest)
    if re.search(r"\bnotification-(?:empty|toolbar|refresh-stale|list|group|row|remaining)\b", replica): raise ValueError("replica.css 残留通知弹窗规则")
    checks = (
        "15 秒轮询", "window.setInterval(refreshIfVisible, 15_000)" in component,
        "刷新可见性门禁", "shouldRefreshOnVisibility(document.visibilityState)" in component,
        "后台错误保留列表", "if (readyNow.current) setRefreshNotice(staleRefreshNotice(message));" in component,
        "焦点恢复", all(value in component for value in ("focusedBeforeRefresh", "notificationFocusAfterRefresh", "restoreAfterReload")),
        "键盘导航", all(value in component for value in ("event.nativeEvent.isComposing", "event.keyCode === 229", "ArrowDown", "ArrowUp", "Home", "End")),
        "ARIA 状态", all(value in component for value in ('role="status"', 'role="alert"', 'data-approval-id={approval.approvalId}')),
        "审批回调", all(value in component for value in ("onOpenMessage(session, approval.itemId)", "onSelect(session)", "onClose();")),
        "数据属性稳定", sorted(set(re.findall(r"data-[a-z-]+", component))) == ["data-approval-id"],
        "无危险运行时", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|fetch\s*\(|ipcRenderer|window\.boss|localStorage|sessionStorage|import\s*\(", component),
        "无消息/定位越界", not re.search(r"position\s*:|z-index\s*:", style),
    )
    for index in range(0, len(checks), 2):
        if not checks[index + 1]: raise ValueError(checks[index])
        behavior += 1
    mutations = (
        style.replace("var(--cpui-foreground)", "var(--legacy-surface)", 1),
        style.replace("transition-duration: 0.01ms", "transition-duration: 0s"),
        style + "\nbody { color: var(--cpui-muted); }",
    )
    for mutated in mutations:
        if not style_errors(mutated): raise ValueError("CSS mutation 未被拒绝")
        behavior += 1
    require_documented_counts(docs, "docs/TECHNICAL_REFERENCE.md", "check_notifications_dialog_visual.py", structural, behavior)
    print(f"NotificationsDialog visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0

if __name__ == "__main__":
    try: raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"NotificationsDialog visual 检查失败：{error}", file=sys.stderr); raise SystemExit(1)
