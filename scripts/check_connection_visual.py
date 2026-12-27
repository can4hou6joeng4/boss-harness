#!/usr/bin/env python3
"""核对 ConnectionSettings 的 CPUI scoped 视觉切片与连接/模型行为契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/connection.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
GUIDE = ROOT / "docs/DESKTOP_GUIDE.md"
SCRIPT = "check_connection_visual.py"
SCOPE = ".connection-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = {NARROW, REDUCED}
CPUI_TOKENS = frozenset((
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-accent", "--cpui-danger", "--cpui-success",
    "--cpui-warning", "--cpui-ring", "--cpui-scrim", "--cpui-selection",
    "--cpui-modal-surface", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-space-6",
    "--cpui-control-height-sm", "--cpui-control-height-md", "--cpui-control-height-lg",
    "--cpui-row-height", "--cpui-focus-ring-width", "--cpui-focus-ring-offset",
    "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-motion-normal",
    "--cpui-density-gap",
))
STRUCTURAL_TOKENS = frozenset(("--radius-sm", "--radius-md", "--radius-lg", "--font-mono"))
ALLOWED_VARS = CPUI_TOKENS | STRUCTURAL_TOKENS
REQUIRED_TOKENS = (
    "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted",
    "--cpui-success", "--cpui-warning", "--cpui-danger",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-motion-fast", "--cpui-space-2",
)
REQUIRED_SELECTORS = frozenset((
    ".connection-surface",
    ".connection-surface .settings-row",
    ".connection-surface .settings-row-title",
    ".connection-surface .settings-row-description",
    ".connection-surface .settings-badge",
    ".connection-surface .settings-badge.is-connected",
    ".connection-surface .settings-button",
    ".connection-surface .connection-check-row",
    ".connection-surface .connection-check-controls",
    ".connection-surface .connection-check-time",
    ".connection-surface .connection-check-error",
    ".connection-surface .connection-login-status",
    ".connection-surface .connection-login-status[role=\"alert\"]",
    ".connection-surface .connection-account-notice",
    ".connection-surface .connection-startup",
    ".connection-surface .connection-startup-warning",
    ".connection-surface .connection-startup-actions",
    ".connection-surface .connection-startup-checks",
    ".connection-surface .connection-startup-checks li",
    ".connection-surface .connection-startup-checks code",
    ".connection-surface .settings-policy-status",
    ".connection-surface .settings-model-form",
    ".connection-surface .settings-model-field",
    ".connection-surface .settings-select",
    ".connection-surface .settings-model-input",
    ".connection-surface .settings-model-check",
    ".connection-surface .settings-model-note",
    ".connection-surface .settings-model-actions",
    ".connection-surface .settings-note",
))
EXPECTED_DATA_ATTRIBUTES = frozenset((
    "data-connection-action",
    "data-model-action",
    "data-model-draft-dirty",
    "data-model-load-future",
    "data-model-load-malformed",
    "data-model-load-unreadable",
    "data-model-loading",
    "data-model-pending-restart",
    "data-model-recovery-pending",
    "data-model-reset-cancel",
    "data-model-restart-cancel",
    "data-model-restart-guard",
    "data-model-test-pending",
))
FORBIDDEN = (
    (re.compile(r"!\s*important\b|@import\b|@(?:font-face|supports|layer|keyframes)\b|"
                r"\burl\s*\(|\bexpression\s*\(|(?:^|[;{])\s*behavior\s*:|"
                r"(?:^|[;{])\s*-moz-binding\s*:", re.I),
     "样式包含危险资源、at-rule 或 important"),
    (re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|light-dark)\s*\(", re.I),
     "样式包含硬编码颜色"),
    (re.compile(r"(?<![-\w])(?:red|blue|green|white|black|yellow|orange|purple|"
                r"gray|grey|silver|transparent|currentcolor|rebeccapurple)(?![-\w])", re.I),
     "样式包含硬编码颜色关键字"),
    (re.compile(r"(?<![-\w])content\s*:|\battr\s*\(|::(?:before|after|first-letter|first-line|selection)\b", re.I),
     "样式包含 content/attr 或伪元素"),
)
RUNTIME_PATTERNS = (
    re.compile(r"\b(?:fetch|setInterval|queueMicrotask|requestAnimationFrame|"
               r"requestIdleCallback)\s*\(", re.I),
    re.compile(r"\b(?:ipcRenderer|WebSocket|EventSource|XMLHttpRequest)\b|\bpostMessage\s*\(", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
)
COMPONENT_FRAGMENTS = (
    'import "../styles/connection.css";',
    'return <div className="connection-surface">',
    "shouldFocusConnectionAction",
    "actionFocus.current = null;",
    'data-connection-action="reconnect"',
    'data-connection-action="refresh"',
    'data-connection-action="manual"',
    "actionFocus.current = { trigger: row.target",
    'data-model-action="reload"',
    'data-model-action="reset"',
    'data-model-action="restart"',
    'data-model-action="save"',
    "modelReloadFocus",
    "cancelModelReset",
    "modelResetArmed",
    "modelRestartArmed",
    "modelRestartNeedsConfirm",
    "modelRestartConfirmLabel(runningThreadCount)",
    "cancelModelRestart",
    "onModelDraftDirtyChange",
    'role="status"',
    'role="alert"',
    'role="note"',
    'aria-label="模型配置"',
    "connection-login-status",
    "connection-account-notice",
    "loginActive(login)",
)
COMPONENT_MUTATIONS = (
    (lambda text: text.replace('import "../styles/connection.css";', "", 1), "组件样式导入缺失未拒绝"),
    (lambda text: text.replace('return <div className="connection-surface">', "return <>", 1), "根节点作用域缺失未拒绝"),
    (lambda text: text.replace('data-model-action="save"', 'data-model-action="save" data-evil="1"', 1), "新增 data-* 属性未拒绝"),
    (lambda text: text.replace('data-connection-action="manual"', 'data-connection-action="manual2"', 1), "连接动作数量变化未拒绝"),
    (lambda text: text.replace("shouldFocusConnectionAction", "shouldFocusOtherAction"), "连接动作焦点回执被移除未拒绝"),
    (lambda text: text.replace('role="alert"', 'role="note"'), "告警播报语义被移除未拒绝"),
    (lambda text: text.replace("</div>;\n}", "</div>;\n}", 1) + "\nconst suspicious = fetch(\"/x\");\n", "网络调用未拒绝"),
    (lambda text: text + "\nconst html = { dangerouslySetInnerHTML: { __html: \"x\" } };\n", "危险 HTML 未拒绝"),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    if css.count("/*") != css.count("*/"):
        raise ValueError("样式注释未闭合")
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote = ""
    for index, char in enumerate(prelude):
        if quote:
            if char == quote and prelude[index - 1] != "\\":
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        elif char == "," and depth == 0:
            parts.append(prelude[start:index].strip())
            start = index + 1
    if depth or quote:
        raise ValueError("selector 括号或引号不匹配")
    parts.append(prelude[start:].strip())
    return parts


def opening_brace(text: str, start: int, end: int) -> int:
    quote = ""
    for index in range(start, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char == "{":
            return index
    return -1


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
                quote = ""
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


def scoped(selector: str) -> bool:
    return selector.startswith(SCOPE) and (
        len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#>+~["
    )


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = strip_comments(css)
    result: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = opening_brace(cleaned, cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                for selector in split_selectors(prelude):
                    if not selector:
                        raise ValueError("selector 为空")
                    if not scoped(selector):
                        raise ValueError(f"越界 selector：{selector}")
                    if "*" in selector or "\\" in selector or "::" in selector:
                        raise ValueError(f"不允许的 selector：{selector}")
                    result.append((media, selector, body.strip()))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def style_problems(css: str) -> list[str]:
    source = strip_comments(css)
    problems = [message for pattern, message in FORBIDDEN if pattern.search(source)]
    if "\\" in source:
        problems.append("样式包含 CSS escape")
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return problems + [str(error)]
    base_motion: set[str] = set()
    reduced_motion: set[str] = set()
    for media, _, body in rules:
        for declaration in (item.strip() for item in body.split(";") if item.strip()):
            if ":" not in declaration:
                problems.append("CSS 声明格式无效")
                continue
            name, value = (part.strip() for part in declaration.split(":", 1))
            lname, lvalue = name.lower(), value.lower()
            if lname.startswith("--"):
                problems.append("禁止在切片内定义自定义属性")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", lvalue, re.I):
                if variable not in ALLOWED_VARS:
                    problems.append(f"未登记 CSS 变量：{variable}")
            for pattern, message in FORBIDDEN[1:]:
                if pattern.search(lvalue):
                    problems.append(message)
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", lvalue, re.I):
                problems.append("样式包含零时长动效")
            if lname in ("transition", "animation") and lvalue == "none":
                problems.append("禁止禁用动效")
            if lname.startswith(("transition", "animation")):
                kind = lname.split("-", 1)[0]
                if media in (None, NARROW):
                    if media == NARROW:
                        problems.append("窄窗区块不得修改动效")
                    if lname != "transition":
                        problems.append("基础样式禁止 animation")
                    elif "var(--cpui-motion-" not in lvalue:
                        problems.append("transition 必须使用 CPUI motion 令牌")
                    base_motion.add(kind)
                elif media == REDUCED:
                    if lname not in ("transition-duration", "animation-duration") or lvalue != "0.01ms":
                        problems.append("减少动效必须使用 0.01ms 时长")
                    reduced_motion.add(kind)
    if base_motion and not base_motion.issubset(reduced_motion):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems


def component_validation(source: str) -> list[str]:
    problems: list[str] = []
    if source.count('import "../styles/connection.css";') != 1:
        problems.append("ConnectionSettings 必须且只能导入一次 connection.css")
    if 'return <div className="connection-surface">' not in source:
        problems.append("根节点缺少 connection-surface 作用域 marker")
    if source.count('className="connection-surface"') != 1:
        problems.append("connection-surface marker 必须唯一")
    if source.count("data-connection-action") != 4:
        problems.append("data-connection-action 数量必须保持 4")
    if source.count("setTimeout(") != 1:
        problems.append("既有轮询定时器数量发生变化")
    attributes = frozenset(re.findall(r"data-[a-z][a-z0-9-]*", source))
    if attributes != EXPECTED_DATA_ATTRIBUTES:
        problems.append("data-* 属性集合发生变化")
    missing = [fragment for fragment in COMPONENT_FRAGMENTS if fragment not in source]
    if missing:
        problems.append("ConnectionSettings 缺少契约片段：" + "、".join(missing))
    if source.count('role="status"') < 8 or source.count('role="alert"') < 5:
        problems.append("状态与告警播报语义减少")
    if 'aria-label="本地配置自检结果"' not in source or 'aria-label="模型配置"' not in source:
        problems.append("既有 ARIA 标签缺失")
    for pattern in RUNTIME_PATTERNS:
        if pattern.search(source):
            problems.append("ConnectionSettings 出现未登记的运行时能力")
            break
    return problems


def rejects_css(css: str) -> bool:
    try:
        return bool(style_problems(css))
    except ValueError:
        return True


def rejects_component(source: str) -> bool:
    return bool(component_validation(source))


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        settings = read(SETTINGS)
        docs = read(DOCS)
        guide = read(GUIDE)
        rules = parse_rules(style)
        selectors = {selector for _, selector, _ in rules}
        problems = style_problems(style)
        structures = 0
        structures += expect(component.count('import "../styles/connection.css";') == 1, "connection.css 导入必须唯一")
        structures += expect('return <div className="connection-surface">' in component, "connection-surface 根节点缺失")
        structures += expect(component.count('className="connection-surface"') == 1, "connection-surface marker 必须唯一")
        structures += expect(component.count("data-connection-action") == 4, "data-connection-action 数量必须保持 4")
        structures += expect(
            frozenset(re.findall(r"data-[a-z][a-z0-9-]*", component)) == EXPECTED_DATA_ATTRIBUTES,
            "不得新增或删除 data-* 属性",
        )
        structures += expect(all(token in style for token in REQUIRED_TOKENS), "CPUI token 不完整")
        structures += expect(REQUIRED_SELECTORS <= selectors, "连接分区缺少必要作用域 selector")
        structures += expect(any(media == NARROW for media, _, _ in rules), "缺少 640px 窄窗规则")
        structures += expect(any(media == REDUCED for media, _, _ in rules), "缺少 reduced-motion 规则")
        structures += expect(not problems, "样式包含禁止的资源、颜色、变量、动效或作用域")
        structures += expect(not re.search(r"\.connection-[a-z-]+", settings), "settings.css 仍残留 connection-* 规则")
        structures += len(rules)

        behavior = 0
        behavior += expect(not component_validation(component), "ConnectionSettings 契约校验失败")
        behavior += expect(
            all(value in component for value in (
                "shouldFocusConnectionAction",
                "actionFocus.current = null;",
                'data-connection-action="reconnect"',
                'data-connection-action="refresh"',
                'data-connection-action="manual"',
                "data-connection-action={row.target}",
            )),
            "连接动作焦点回执契约缺失",
        )
        behavior += expect(
            all(value in component for value in (
                'data-model-action="reload"',
                'data-model-action="reset"',
                'data-model-action="restart"',
                'data-model-action="save"',
                "modelReloadFocus",
                "modelRestartArmed",
                "modelRestartNeedsConfirm",
                "modelRestartConfirmLabel(runningThreadCount)",
            )),
            "模型重载 / 重置 / 重启确认契约缺失",
        )
        behavior += expect(
            component.count('role="status"') >= 8
            and component.count('role="alert"') >= 5
            and 'role="note"' in component
            and 'aria-label="本地配置自检结果"' in component
            and 'aria-label="模型配置"' in component,
            "状态 / 告警播报与 ARIA 契约缺失",
        )
        behavior += expect(
            all(value in component for value in (
                "connection-account-notice",
                "connection-login-status",
                "loginActive(login)",
                "loginError",
            )),
            "登录状态区分契约缺失",
        )
        behavior += expect(
            not any(pattern.search(component) for pattern in RUNTIME_PATTERNS),
            "ConnectionSettings 新增危险运行时能力",
        )
        behavior += expect("connection-surface" in guide and "连接与模型配置分区" in guide, "桌面指南缺少连接分区视觉说明")
        css_mutations = (
            (style + "\nbody { color: var(--cpui-foreground); }", "body 越界 selector 未拒绝"),
            (style.replace(SCOPE, SCOPE + "-evil", 1), "作用域前缀变形未拒绝"),
            (style.replace("var(--cpui-border)", "var(--text-main)", 1), "旧主题变量未拒绝"),
            (style + "\n.connection-surface .x { color: #fff; }", "硬编码 hex 颜色未拒绝"),
            (style + "\n.connection-surface .x { color: rgb(0 0 0); }", "硬编码 rgb 颜色未拒绝"),
            (style + "\n.connection-surface .x { color: red; }", "命名颜色未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-foreground) !important; }", "important 未拒绝"),
            (style + "\n@import url(\"evil.css\");", "@import 未拒绝"),
            (style + "\n.connection-surface .x { background: url(evil.png); }", "外部资源未拒绝"),
            (style + "\n.connection-surface * { color: var(--cpui-foreground); }", "通配 selector 未拒绝"),
            (style + "\n@media (min-width: 700px) { .connection-surface { color: var(--cpui-muted); } }", "未登记媒体查询未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-evil); }", "未登记 CPUI 令牌未拒绝"),
            (style + "\n.connection-surface .x { content: \"x\"; }", "content 声明未拒绝"),
            (style + "\n.connection-surface .x { color: attr(data-color); }", "attr() 未拒绝"),
            (style + "\n.connection-surface .x, body { color: var(--cpui-muted); }", "逗号带出作用域未拒绝"),
            (style.replace("0.01ms", "0s", 1), "零时长动效未拒绝"),
            (style + "\n.connection-surface .x { transition: none; }", "transition none 未拒绝"),
            (style + "\n.connection-surface .x\\y { color: var(--cpui-muted); }", "CSS escape 未拒绝"),
            (style + "\n.connection-surface .x { color: var(--cpui-muted); .y { color: var(--cpui-muted); } }", "嵌套规则未拒绝"),
        )
        for mutation, message in css_mutations:
            behavior += expect(rejects_css(mutation), message)
        for mutate, message in COMPONENT_MUTATIONS:
            behavior += expect(rejects_component(mutate(component)), message)
        require_documented_counts(docs, str(DOCS.relative_to(ROOT)), SCRIPT, structures, behavior)
    except (OSError, ValueError) as error:
        print(f"ConnectionSettings visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ConnectionSettings visual: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
