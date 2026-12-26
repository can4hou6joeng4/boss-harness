#!/usr/bin/env python3
"""核对会话运行状态与定位提示的 CPUI scoped visual contract。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/thread-status.css"
LEGACY_STYLE = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".messages-container.thread-status-surface"
ALLOWED_AT_RULES = {
    "@media (max-width: 640px) {",
    "@media (prefers-reduced-motion: reduce) {",
}


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _selectors(style: str) -> list[str]:
    result: list[str] = []
    pending: list[str] = []
    depth = 0
    for raw_line in style.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "{" in line and (not line.endswith("{") or line.count("{") != 1):
            raise ValueError(f"不支持单行或嵌套规则块：{line}")
        if "}" in line and line != "}":
            raise ValueError(f"不支持行内闭合规则块：{line}")
        if line == "}":
            if depth == 0:
                raise ValueError("CSS 存在多余右花括号")
            depth -= 1
            continue
        if line.startswith("@"):
            if line not in ALLOWED_AT_RULES:
                raise ValueError(f"不允许的 at-rule：{line}")
            depth += 1
            continue
        if line.endswith(","):
            if depth == 0:
                raise ValueError("选择器列表不在规则块中")
            pending.append(line)
            continue
        if line.endswith("{"):
            prelude = " ".join([*pending, line[:-1]]).strip()
            pending.clear()
            result.extend(selector.strip() for selector in prelude.split(",") if selector.strip())
            depth += 1
            continue
        if pending or depth == 0 or not line.endswith(";"):
            raise ValueError(f"无法识别 CSS 规则行：{line}")
    if pending or depth != 0:
        raise ValueError("CSS 规则块未闭合")
    return result


def _in_scope(selector: str) -> bool:
    if not selector.startswith(SCOPE):
        return False
    remainder = selector[len(SCOPE):]
    return not remainder or remainder[0] in " \t>+~:.["


def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        legacy = _read(LEGACY_STYLE)
        docs = _read(DOCS)
        structure = 0
        behavior = 0
        for fragment in (
            'import "../styles/thread-status.css";',
            '<div className="messages-container thread-status-surface" ref={scrollerRef} onScroll={handleScroll}>',
            '<div className="agent-running-indicator" role="status">',
            '<div className="focus-miss-notice" data-focus-miss>',
            'data-focus-miss-dismiss onClick={() => {',
        ):
            structure += _expect(fragment in component, f"组件缺少结构片段：{fragment}")
        selectors = _selectors(style)
        structure += _expect(len(selectors) >= 12, f"作用域规则不足：{len(selectors)}")
        structure += _expect(all(_in_scope(selector) for selector in selectors), "存在未限定在消息区域的选择器")
        for token in (
            "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted",
            "--cpui-accent", "--cpui-warning", "--cpui-focus-ring-color",
            "--cpui-control-height-sm", "--cpui-motion-fast",
        ):
            structure += _expect(token in style, f"CSS 缺少 CPUI token：{token}")
        structure += _expect("@media (max-width: 640px) {" in style, "缺少窄窗规则")
        structure += _expect("@media (prefers-reduced-motion: reduce) {" in style, "缺少减少动效规则")
        behavior += _expect('currentModelRetry?.phase === "waiting" ? "等待模型重试…" : "正在处理任务…"' in component, "运行状态文案发生变化")
        behavior += _expect("要定位的消息位于被放弃的分支上" in component and "没有找到要定位的消息" in component, "定位失败说明发生变化")
        behavior += _expect("role=\"status\"" in component and component.count('role="status"') >= 2, "状态 live region 被移除")
        behavior += _expect("focusMissDismissFocus.current = threadId ?? \"\";" in component and "onFocusMessage?.();" in component, "定位提示关闭焦点回执发生变化")
        behavior += _expect(".focus-miss-notice {" in legacy and ".agent-running-indicator {" in legacy, "旧基础样式需保留")
        behavior += _expect(all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")), "组件出现危险 DOM")
        behavior += _expect(not re.search(r"window\.boss|fetch\(|ipcRenderer", style), "样式新增 IPC/RPC/网络调用")
        behavior += _expect("@import" not in style and "url(" not in style, "样式新增外部资源")
        behavior += _expect(not re.search(r"#[0-9a-fA-F]{3,8}|rgba?\(|hsla?\(", style), "样式硬编码颜色")
        behavior += _expect("!important" not in style, "样式使用 !important")
        behavior += _expect("check_thread_status_visual.py" in docs, "技术参考缺少本检查说明")
    except (OSError, ValueError) as error:
        print(f"Thread status visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Thread status visual: {structure} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
