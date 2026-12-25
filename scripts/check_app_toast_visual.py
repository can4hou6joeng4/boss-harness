#!/usr/bin/env python3
"""核对全局错误与重连 Toast 的 CPUI 纯视觉切片：作用域样式与既有反馈契约不被削弱。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/App.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/app-toast.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".app-toast.app-toast-surface"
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


def _selector_lines(style: str) -> list[str]:
    selectors: list[str] = []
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
            if not prelude:
                raise ValueError("CSS 规则缺少选择器")
            selectors.extend(
                selector.strip()
                for selector in prelude.split(",")
                if selector.strip()
            )
            depth += 1
            continue
        if pending:
            raise ValueError("选择器列表未以规则块结束")
        if depth == 0 or not line.endswith(";"):
            raise ValueError(f"无法识别 CSS 规则行：{line}")
    if pending:
        raise ValueError("存在未闭合的选择器列表")
    if depth != 0:
        raise ValueError("CSS 规则块未闭合")
    return selectors


def _in_scope(selector: str) -> bool:
    if not selector.startswith(SCOPE):
        return False
    remainder = selector[len(SCOPE):]
    return not remainder or remainder[0] in " \t>+~:.["


def _toast_fragment(component: str) -> str:
    marker = '{error && <div className="app-toast app-toast-surface"'
    start = component.find(marker)
    if start < 0:
        return ""
    end = component.find("</div>}", start)
    if end < 0:
        return ""
    return component[start : end + len("</div>}")]


def _check_structures(component: str, style: str) -> int:
    fragments = (
        'import "./styles/app-toast.css";',
        '<div className="app-toast app-toast-surface" role="alert">',
        '<span>{error}</span>',
        "!harnessUp && window.boss && <button onClick=",
        'aria-label="关闭提示"',
    )
    selectors = _selector_lines(style)
    checks = (
        *(fragment in component for fragment in fragments),
        len(selectors) >= 10,
        bool(selectors) and all(_in_scope(selector) for selector in selectors),
        all(
            token in style
            for token in (
                "--cpui-background",
                "--cpui-surface",
                "--cpui-foreground",
                "--cpui-muted",
                "--cpui-border",
                "--cpui-danger",
                "--cpui-focus-ring-color",
            )
        ),
        "@media (max-width: 640px)" in style,
        "@media (prefers-reduced-motion: reduce)" in style,
    )
    return sum(
        _expect(condition, message)
        for condition, message in zip(
            checks,
            (
                "App 缺少 Toast 样式导入",
                "Toast 缺少作用域根类或 alert 角色",
                "Toast 缺少错误文本节点",
                "重连按钮条件挂载发生变化",
                "关闭按钮缺少无障碍名",
                "作用域规则过少",
                "存在未限定在 Toast surface 内的选择器",
                "CSS 未使用完整 CPUI 角色令牌",
                "缺少窄窗规则",
                "缺少减少动效规则",
            ),
        )
    )


def _check_behaviors(component: str, style: str) -> int:
    toast = _toast_fragment(component)
    checks = (
        ("保留错误文本原样输出", '<span>{error}</span>' in component),
        (
            "保留重连调用与状态处理",
            "void reconnectHarness().then(status => {" in component
            and "noticeFromStatus(connectionRef, status)" in component,
        ),
        (
            "保留重连失败文案回退",
            '`重新连接失败：${status.error || "本地内核仍未运行"}。请检查启动配置后重启应用。`' in component,
        ),
        (
            "保留关闭时清理错误所有者",
            "const owner = errorOwner.current ?? activeRef.current?.id ?? null;" in component
            and "sessionErrors.current.delete(owner);" in component
            and 'showError("");' in component,
        ),
        (
            "不新增危险 DOM",
            all(
                value not in component
                for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")
            ),
        ),
        ("不新增 IPC/RPC/网络样式调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码十六进制颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不硬编码 rgb/hsl 颜色", not re.search(r"rgba?\(|hsla?\(", style)),
        ("不使用 important", "!important" not in style),
        ("减少动效不破坏居中位移", not re.search(r"transform\s*:\s*none", style)),
        ("窄窗长错误可换行", "overflow-wrap: anywhere" in style),
        ("操作按钮不收缩", "flex: 0 0 auto" in style and "white-space: nowrap" in style),
        ("底部提示避开安全区", "env(safe-area-inset-bottom, 0px)" in style),
        ("提供键盘焦点样式", f"{SCOPE} button:focus-visible" in style),
        (
            "保留居中叠放定位契约",
            all(
                fragment in style
                for fragment in (
                    "position: fixed;",
                    "left: 50%;",
                    "transform: translateX(-50%);",
                    "z-index: 1200;",
                )
            ),
        ),
        (
            "不新增 Portal 或自动聚焦",
            all(
                value not in component
                for value in ("createPortal", "autoFocus", "tabIndex")
            ),
        ),
        (
            "Toast 片段不新增能力调用",
            bool(toast)
            and toast.count("window.boss") == 1
            and toast.count("reconnectHarness()") == 1
            and toast.count("showError(") == 2
            and not re.search(
                r"fetch\(|ipcRenderer|postMessage|XMLHttpRequest|\.invoke\(|\.send\(",
                toast,
            ),
        ),
    )
    return sum(_expect(condition, message) for message, condition in checks)


def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        docs = _read(DOCS)
        structures = _check_structures(component, style)
        behaviors = _check_behaviors(component, style)
        _expect("check_app_toast_visual.py" in docs, "技术文档缺少 AppToast guard 说明")
    except (OSError, ValueError) as error:
        print(f"AppToast visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(
        f"AppToast visual: {structures} structural checks, "
        f"{behaviors} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
