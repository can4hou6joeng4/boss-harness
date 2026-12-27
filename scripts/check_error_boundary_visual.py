#!/usr/bin/env python3
"""核对 ErrorBoundary 的 CPUI scoped surface 与既有错误恢复契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/components/ErrorBoundary.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/error-boundary.css"

SURFACE = ".error-boundary.error-boundary-surface"
COMPACT = ".error-boundary--compact.error-boundary-surface"
CARD = ".error-boundary-surface .error-boundary__card"
COMPACT_CARD = ".error-boundary--compact.error-boundary-surface .error-boundary__card"
REDUCED = "@media (prefers-reduced-motion: reduce)"
NARROW = "@media (max-width: 640px)"

ALLOWED_SELECTORS = frozenset(
    (
        SURFACE,
        COMPACT,
        CARD,
        COMPACT_CARD,
        ".error-boundary-surface .error-boundary__title",
        ".error-boundary-surface .error-boundary__summary",
        ".error-boundary-surface .error-boundary__hint",
        ".error-boundary-surface .error-boundary__note",
        ".error-boundary-surface .error-boundary__actions",
        ".error-boundary-surface .error-boundary__action",
        ".error-boundary-surface .error-boundary__action:hover",
        ".error-boundary-surface .error-boundary__action--primary",
        ".error-boundary-surface .error-boundary__action--primary:hover",
        ".error-boundary-surface .error-boundary__action:focus-visible",
    )
)

ALLOWED_MEDIA = frozenset((REDUCED, NARROW))
REQUIRED_TOKENS = (
    "--cpui-background",
    "--cpui-foreground",
    "--cpui-surface",
    "--cpui-muted",
    "--cpui-border",
    "--cpui-accent",
    "--cpui-control-height-sm",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-space-1",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-space-4",
    "--cpui-space-6",
)

OLD_VARS = re.compile(r"var\(\s*--(?:bg-|text-|panel-|border-|btn-|accent-)", re.I)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FUNCTION = re.compile(r"\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\s*\(", re.I)
NAMED_COLOR = re.compile(
    r"(?<![-\w])(?:black|blue|brown|cyan|fuchsia|gray|green|grey|lime|magenta|maroon|navy|olive|orange|pink|purple|red|silver|teal|violet|white|yellow)(?![-\w])",
    re.I,
)

FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 !important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\\"), "样式包含 CSS 转义"),
)

FORBIDDEN_RUNTIME = (
    (re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b", re.I), "网络请求"),
    (re.compile(r"\b(?:ipcRenderer|window\.boss|window\.require|require)\b", re.I), "IPC/RPC 或模块加载"),
    (re.compile(r"\b(?:WebSocket|EventSource)\b", re.I), "长连接"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "动态 HTML"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "动态代码"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b|document\.cookie", re.I), "持久化或 cookie"),
    (re.compile(r"\b(?:setTimeout|setInterval|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "定时器"),
)


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(prelude: str) -> tuple[str, ...]:
    depth = 0
    buffer: list[str] = []
    selectors: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    selectors.append("".join(buffer).strip())
    return tuple(selectors)


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def rules(css: str) -> list[tuple[str | None, tuple[str, ...], str]]:
    cleaned = without_comments(css)
    result: list[tuple[str | None, tuple[str, ...], str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            prelude = cleaned[cursor:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1 : closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                if not prelude:
                    raise ValueError("样式缺少 selector")
                selectors = split_selectors(prelude)
                if any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"发现未允许选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                result.append((media, selectors, body.strip()))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def style_problems(css: str) -> list[str]:
    cleaned = without_comments(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)]
    if OLD_VARS.search(cleaned):
        problems.append("样式残留旧主题变量")
    try:
        parsed = rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    for media, selectors, body in parsed:
        for name, value in declarations(body):
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value) or NAMED_COLOR.search(value):
                problems.append(f"{selectors[0]} 使用硬编码颜色")
            if name in {"transition", "transition-property", "transition-duration", "transition-delay", "animation", "animation-name", "animation-duration", "animation-delay"}:
                if media != REDUCED:
                    problems.append(f"{selectors[0]} 的动效声明不在 reduced-motion 规则内")
                elif name.endswith("duration") and value != "0.01ms":
                    problems.append(f"{selectors[0]} reduced-motion 时长必须为 0.01ms")
    return problems


def runtime_problems(component: str) -> list[str]:
    return [message for pattern, message in FORBIDDEN_RUNTIME if pattern.search(component)]


def assert_rejected(css: str, mutation: str, expected: str) -> int:
    problems = style_problems(css + "\n" + mutation)
    return expect(any(expected in problem for problem in problems), f"样式变异未拒绝：{mutation}；诊断={problems}")


def check_structure(component: str, css: str) -> int:
    parsed = rules(css)
    checks = (
        (component.count("error-boundary error-boundary-surface") == 1, "surface marker 必须唯一"),
        ('role="alert"' in component, "错误边界必须保留 alert 语义"),
        ('role="status"' in component, "复制回执必须保留 status 语义"),
        ("getDerivedStateFromError" in component and "componentDidCatch" in component, "错误边界生命周期契约缺失"),
        ("attempt: state.attempt + 1" in component and "key={attempt}" in component, "重试重新挂载契约缺失"),
        ("window.location.reload()" in component, "重新加载回调缺失"),
        ("this.copyVersion += 1" in component and "version === this.copyVersion" in component, "复制回执版本契约缺失"),
        ("navigator.clipboard.writeText(text)" in component, "复制详情回调缺失"),
        (len(parsed) >= 16, "ErrorBoundary scoped CSS 规则不完整"),
        (all(selector in ALLOWED_SELECTORS for _, selectors, _ in parsed for selector in selectors), "selector 不在 allowlist"),
        (all(token in css for token in REQUIRED_TOKENS), "CPUI token 不完整"),
        (NARROW in css, "缺少 640px 窄窗规则"),
        (REDUCED not in css, "本切片不应新增未使用的 reduced-motion 规则"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def check_behavior(component: str, css: str) -> int:
    checks = (
        (not style_problems(css), "CSS 存在禁止内容或作用域问题"),
        (not runtime_problems(component), "组件新增危险 runtime 能力"),
        ("describeThrown(error)" in component and "errorSummary(report, this.props.scope)" in component, "错误摘要未收敛"),
        ("this.mounted" in component, "卸载后状态写入保护缺失"),
        ("error-boundary__action--primary" in component, "主操作按钮契约缺失"),
        ("error-boundary__hint" in component and "this.props.hint" in component, "错误提示契约缺失"),
    )
    passed = sum(expect(condition, message) for condition, message in checks)
    baseline = f"{SURFACE} {{ color: var(--cpui-foreground); }}"
    passed += assert_rejected(css, f"{SURFACE}, body {{ color: var(--cpui-muted); }}", "未允许选择器")
    passed += assert_rejected(css, f"{SURFACE}-evil {{ color: var(--cpui-muted); }}", "未允许选择器")
    passed += assert_rejected(css, f"{SURFACE} * {{ color: var(--cpui-muted); }}", "未允许选择器")
    passed += assert_rejected(css, f"{SURFACE} {{ color: #000; }}", "硬编码颜色")
    passed += assert_rejected(css, f"{SURFACE} {{ color: rgb(0, 0, 0); }}", "硬编码颜色")
    passed += assert_rejected(css, f"{SURFACE} {{ color: var(--cpui-muted) !important; }}", "!important")
    passed += assert_rejected(css, f"{SURFACE} {{ background: url(https://example.invalid/x); }}", "外部 URL")
    passed += assert_rejected(css, f"{SURFACE} {{ color: var(--text-main); }}", "旧主题变量")
    passed += assert_rejected(css, f"@media (max-width: 700px) {{ {SURFACE} {{ color: var(--cpui-muted); }} }}", "不允许的 at-rule")
    return passed


def main() -> int:
    try:
        component = read(COMPONENT)
        css = read(STYLE)
        structural = check_structure(component, css)
        behavioral = check_behavior(component, css)
    except (OSError, ValueError) as error:
        print(f"ErrorBoundary visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ErrorBoundary visual: {structural} structural checks, {behavioral} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

