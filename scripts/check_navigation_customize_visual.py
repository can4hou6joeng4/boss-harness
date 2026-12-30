#!/usr/bin/env python3
"""核对导航自定与工作区帮助弹窗的 CPUI scoped 视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import (  # noqa: E402
    class_tokens,
    parse_at_rules,
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    split_css_declarations,
    unescape_css,
)

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/navigation-customize.css"
LEGACY = ROOT / "apps/desktop/src/renderer/src/styles/navigation-menus.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_navigation_customize_visual.py"
MEDIA = {"@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"}
PREFIXES = (
    ".navigation-customize-surface",
    ".workspace-help-surface",
    ".surface-dialog.navigation-customize-dialog.navigation-customize-surface",
    ".surface-dialog.workspace-help-dialog.workspace-help-surface",
)
FORBIDDEN = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "动效禁用 transition/animation"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:[^;{}]*?(?<![\w.-])0+(?:\.0+)?\s*(?:s|ms)\b", re.I), "动效使用零时长"),
)
COLOR = re.compile(r"(?:#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(|\b(?:white|black|red|blue|green|yellow|purple|orange)\b)", re.I)

FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
DRAG_HANDLE_FOCUS_SELECTOR = ".navigation-customize-surface .navigation-drag-handle:focus-visible"
DRAG_HANDLE_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)
# A focus rule on the registered selector may only add background / color
# feedback; any outline-family, `all`, or focus-token declaration on it is a
# hidden / re-targeted ring and must be rejected even when the geometry rule
# itself stays intact.
ALLOWED_FEEDBACK_NAMES = frozenset(("background", "background-color", "color"))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def clean(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(text: str) -> list[str]:
    result: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            result.append(text[start:index].strip())
            start = index + 1
    result.append(text[start:].strip())
    return result


def matching(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def rules(css: str) -> list[tuple[str, str]]:
    text = clean(css)
    found: list[tuple[str, str]] = []

    def walk(start: int, end: int, nested_media: bool = False) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (text[cursor].isspace() or text[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = text.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            closing = matching(text, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = text[cursor:opening].strip()
            body = text[opening + 1:closing]
            if prelude.startswith("@"):
                if prelude not in MEDIA or nested_media:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, True)
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not any(item.startswith(prefix) for prefix in PREFIXES) for item in selectors):
                    raise ValueError(f"发现弹窗外的未作用域选择器：{prelude}")
                if any(re.search(r"\s+(?:html|body|:root)\b", item) for item in selectors):
                    raise ValueError(f"发现弹窗外的未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                found.append((prelude, body))
            cursor = closing + 1

    walk(0, len(text))
    return found


def style_problems(css: str) -> list[str]:
    text = clean(css)
    problems = [message for pattern, message in FORBIDDEN if pattern.search(text)]
    try:
        parsed = rules(text)
    except ValueError as error:
        return problems + [str(error)]
    for selector, body in parsed:
        if COLOR.search(body):
            problems.append(f"{selector} 使用了硬编码颜色")
    return problems


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())


def _declaration_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip()
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        if not separator or not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs


def _forbidden_focus_names(body: str) -> list[str]:
    pairs = _declaration_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKENS))
    )


def _rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))


def _targets_drag_handle(rule) -> bool:
    """Return True when a rule lives inside the customize surface and carries
    a focus pseudo-class. The drag handle is reachable through descendant and
    state selectors, so every focus rule scoped to the surface is inspected;
    the registered handle rule is validated by its exact declaration set.
    """
    cleaned = unescape_css(_rule_scope_text(rule))
    return (
        selector_mentions_class(cleaned, "navigation-customize-surface", include_functional=True)
        and bool(re.search(r":focus(?:-visible)?(?:\b|[:\(])", cleaned))
    )


GLOBAL_NAV_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_NAV_ATTRIBUTES = frozenset((
    "aria-disabled", "class", "id", "role", "tabindex", "type",
))
_ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)


def _generic_nav_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_NAV_ANCESTOR_CLASSES:
        return False
    attributes = {match.group(1).lower() for match in _ATTRIBUTE_NAME.finditer(cleaned)}
    return attributes <= GLOBAL_NAV_ATTRIBUTES


def _selector_specificity(selector: str) -> tuple[int, int]:
    cleaned = unescape_css(selector)
    cleaned = re.sub(r":where\s*\([^)]*\)", " ", cleaned, flags=re.I)
    cleaned = re.sub(r":(?:is|not|has)\s*\(", "(", cleaned, flags=re.I)
    attributes = re.findall(r"\[[^\]]*\]", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    ids = len(re.findall(r"#[-\w]+", cleaned))
    classes = (
        len(re.findall(r"\.[-_a-zA-Z][\w-]*", cleaned))
        + len(re.findall(r"(?<!:):(?!:)[-_a-zA-Z][\w-]*", cleaned))
        + len(attributes)
    )
    return ids, classes


def _can_override_drag_focus(selector: str) -> bool:
    ids, classes = _selector_specificity(selector)
    return ids > 0 or classes >= 4


def _generic_nav_override(rule) -> bool:
    scope_text = _rule_scope_text(rule)
    return _generic_nav_selector_may_match(scope_text) and _can_override_drag_focus(scope_text)


def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    documents = dict(style_documents)
    documents["navigation-customize.css"] = style
    problems: list[str] = []
    try:
        parsed = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]

    # The handle selector appears twice on purpose: a hover/focus background
    # rule plus the ring rule. At most one occurrence may carry focus
    # geometry, and it must match the registered declaration set exactly.
    matches = [
        rule for rule in parsed
        if not rule.contexts and _normalized_selector(rule.selector) == DRAG_HANDLE_FOCUS_SELECTOR
    ]
    geometry_matches = []
    for rule in matches:
        pairs = _declaration_pairs(rule.body)
        names = {name for name, _ in (pairs or ())}
        if names & set(DRAG_HANDLE_FOCUS_DECLARATIONS):
            geometry_matches.append((rule, pairs))
    if len(geometry_matches) != 1:
        problems.append(
            f"{DRAG_HANDLE_FOCUS_SELECTOR} 焦点几何规则必须且只能声明一次，实际 {len(geometry_matches)} 条"
        )
    else:
        rule, pairs = geometry_matches[0]
        if pairs is None or dict(pairs) != DRAG_HANDLE_FOCUS_DECLARATIONS or len(pairs) != len(DRAG_HANDLE_FOCUS_DECLARATIONS):
            problems.append(f"{DRAG_HANDLE_FOCUS_SELECTOR} 焦点声明集合失配")

    for rule in parsed:
        if not rule.contexts and _normalized_selector(rule.selector) == DRAG_HANDLE_FOCUS_SELECTOR:
            pairs = _declaration_pairs(rule.body)
            names = {name for name, _ in (pairs or ())} if pairs is not None else set()
            if any(item[0] is rule for item in geometry_matches):
                continue
            forbidden = (
                ["声明格式无效或重复"] if pairs is None else [
                    name for name in sorted(names)
                    if name not in ALLOWED_FEEDBACK_NAMES
                    or name.startswith("outline")
                    or name == "all"
                    or name in PROTECTED_THEME_TOKENS
                ]
            )
            if forbidden:
                problems.append(f"navigation-customize.css: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))
            continue
        if not _targets_drag_handle(rule):
            if not _generic_nav_override(rule):
                continue
        forbidden = _forbidden_focus_names(rule.body)
        if forbidden:
            problems.append(f"navigation-customize.css: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))

    for filename, css in documents.items():
        if filename == "navigation-customize.css":
            continue
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if not _targets_drag_handle(rule) and not _generic_nav_override(rule):
                continue
            forbidden = _forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(f"{filename}: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))

    for filename, css in documents.items():
        try:
            at_rules = parse_at_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for at_rule in at_rules:
            if not at_rule.name.endswith("keyframes"):
                continue
            try:
                frames = parse_cascade_rules(at_rule.body)
            except ValueError as error:
                problems.append(f"{filename}: {error}")
                continue
            for frame in frames:
                forbidden = _forbidden_focus_names(frame.body)
                if forbidden:
                    problems.append(
                        f"{filename}: {at_rule.prelude} {frame.selector} 不得声明 " + "、".join(forbidden)
                    )

    problems.extend(
        protected_theme_token_problems(
            documents,
            token_filename="tokens.css",
            allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
        )
    )
    return problems


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        parsed = rules(style)
        nav_focus_problems = focus_errors(clean(style), {
            path.name: read(path) for path in sorted(STYLES_DIR.glob("*.css"))
        })
        structural = sum(expect(condition, message) for condition, message in (
            ('../styles/navigation-customize.css' in component, "缺少导航弹窗样式导入"),
            ('navigation-customize-surface' in component and 'workspace-help-surface' in component, "缺少两个弹窗 surface marker"),
            (len(parsed) >= 16, "导航弹窗作用域规则不足"),
            (all(token in style for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-accent", "--cpui-focus-ring-color", "--cpui-space-5")), "未使用完整 CPUI 令牌"),
            ('@media (max-width: 640px)' in style, "缺少窄窗规则"),
            ('@media (prefers-reduced-motion: reduce)' in style and 'transition-duration: 0.01ms' in style, "缺少 reduced-motion 规则"),
            (not LEGACY.exists(), "navigation-menus.css 应已退役"),
            (not style_problems(style), "样式包含禁止的资源、颜色、动效或作用域问题"),
            (not nav_focus_problems, "排序柄焦点环边界失败：" + "、".join(nav_focus_problems)),
        ))
        behavior = sum(expect(condition, message) for condition, message in (
            ('role="switch"' in component and 'aria-checked={layout.pinned.includes(item.id)}' in component, "可见性开关语义缺失"),
            ('draggable' in component and 'aria-pressed={grabbed === item.id}' in component and 'aria-describedby={reorderHintId}' in component, "拖拽柄语义缺失"),
            ('role="status"' in component and 'aria-live="polite"' in component and 'aria-atomic="true"' in component, "排序状态播报缺失"),
            ('event.key === " "' in component and 'event.key === "Enter"' in component and 'ArrowUp' in component and 'ArrowDown' in component and 'event.key === "Escape"' in component, "键盘排序契约缺失"),
            ('setHelp(false); props.onOpenShortcuts()' in component, "帮助快捷键回调缺失"),
            ('onClose={closeCustomize}' in component and 'onClose={() => setHelp(false)}' in component, "弹窗关闭回调缺失"),
            (not any(token in component for token in ('dangerouslySetInnerHTML', 'innerHTML', 'outerHTML')), "新增危险 DOM"),
            (not any(token in style for token in ('var(--text-', 'var(--border-', 'var(--btn-', 'var(--accent-')), "仍使用旧主题令牌"),
        ))
        for mutation, message in (
            ('.navigation-customize-surface body { color: var(--cpui-muted); }', "scope mutation"),
            ('.navigation-customize-surface { color: #000; }', "color mutation"),
            ('.navigation-customize-surface { transition: opacity 0s; }', "motion mutation"),
        ):
            try:
                if message == "scope mutation":
                    rules(mutation)
                else:
                    style_problems(mutation)
            except ValueError:
                behavior += 1
                continue
            if message == "scope mutation" or not style_problems(mutation):
                raise ValueError(f"{message} 未被拒绝")
            behavior += 1

        style_documents = {
            path.name: read(path) for path in sorted(STYLES_DIR.glob("*.css"))
        }
        focus_rejections = (
            (
                style.replace(FOCUS_OFFSET, "var(--cpui-focus-ring-offset)", 1),
                "排序柄焦点不得回流正向偏移",
                "焦点声明集合失配",
            ),
            (
                style + "\n" + DRAG_HANDLE_FOCUS_SELECTOR + " { outline: none; }",
                "排序柄焦点规则不得重复回流",
                "必须且只能声明一次",
            ),
            (
                style + "\n" + DRAG_HANDLE_FOCUS_SELECTOR + " { all: unset; }",
                "排序柄焦点规则不得使用 all 重置",
                "不得声明 all",
            ),
            (
                style + "\n.navigation-customize-surface { --cpui-focus-ring-width: 0px; }",
                "弹窗作用域不得重定义焦点令牌",
                "不得重定义 --cpui-focus-ring-width",
            ),
            (
                style + "\n@scope (.navigation-customize-surface) { .navigation-drag-handle:focus-visible { outline: none; } }",
                "弹窗 @scope 不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n.navigation-customize-surface .navigation-drag-handle:foc\\75 s-visible { outline: none; }",
                "弹窗转义焦点选择器不得回流",
                "必须且只能声明一次",
            ),
            (
                style + "\n.navigation-customize-surface.navigation-customize-surface .navigation-drag-handle:focus-visible { outline: none; }",
                "弹窗高特异性基础规则不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n@keyframes hide-nav-drag-focus { to { outline: none; } }",
                "弹窗关键帧不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n@property --cpui-focus-ring-width { syntax: \"<length>\"; inherits: false; initial-value: 0px; }",
                "弹窗样式不得注册焦点令牌",
                "不得注册焦点依赖令牌",
            ),
            (
                style + "\n.navigation-customize-surface .is-keyboard-dragging button:focus-visible { outline: none; }",
                "弹窗状态类焦点覆盖不得放行",
                "不得声明 outline",
            ),
            (
                style + "\n.navigation-customize-surface .navigation-customize-row button:focus-visible { outline: none; }",
                "弹窗后代按钮焦点覆盖不得放行",
                "不得声明 outline",
            ),
            (
                style + "\n.navigation-customize-surface :is(button, [role=\"switch\"]):focus-visible { outline: none; }",
                "弹窗通用焦点规则覆盖不得放行",
                "不得声明 outline",
            ),
        )
        for mutation, label, expected in focus_rejections:
            if mutation == style:
                raise ValueError("排序柄焦点 mutation 未改变输入：" + label)
            documents = dict(style_documents)
            documents["navigation-customize.css"] = mutation
            errors = focus_errors(mutation, documents)
            if not any(expected in error for error in errors):
                raise ValueError(f"排序柄焦点变异未命中目标诊断：{label}；诊断={errors}")
            behavior += 1

        cross_file_documents = dict(style_documents)
        cross_file_documents["app.css"] = (
            style_documents["app.css"]
            + "\n.navigation-customize-surface .navigation-drag-handle:focus-visible { outline: none; }"
        )
        cross_file_errors = focus_errors(style, cross_file_documents)
        if not any("不得声明 outline" in error for error in cross_file_errors):
            raise ValueError("其他样式表不得覆盖排序柄焦点环")
        behavior += 1

        generic_focus_mutations = (
            (
                "[class][class][class][class] button:focus-visible { outline: none; }",
                "通用 class 属性高特异性规则",
            ),
            (
                ".dark.dark.dark.dark button:focus-visible { outline: none; }",
                "重复全局祖先类高特异性规则",
            ),
            (
                "#root #root button:focus-visible { outline: none; }",
                "高特异性 ID 规则",
            ),
        )
        for mutation, label in generic_focus_mutations:
            documents = dict(style_documents)
            documents["app.css"] = style_documents["app.css"] + "\n" + mutation
            errors = focus_errors(style, documents)
            if not any("不得声明 outline" in error for error in errors):
                raise ValueError(label + "不得覆盖排序柄焦点环")
            behavior += 1

        safe_focus_mutations = (
            (
                style + "\n.navigation-customize-surface .navigation-reorder-hint { --template: \"a; outline: none\"; }",
                "弹窗字符串分号不应误判焦点覆盖",
            ),
            (
                style + "\n.navigation-customize-surface .navigation-reorder-hint { --template: {foo; outline: none}; }",
                "弹窗自定义属性块值不应误判焦点覆盖",
            ),
            (
                style + "\n.navigation-drag-handle-extra { outline: none; }",
                "弹窗相似 class 不应误判焦点覆盖",
            ),
            (
                style + "\n.unrelated-surface button:focus-visible { outline: none; }",
                "非弹窗作用域焦点规则不应误判",
            ),
        )
        for mutation, label in safe_focus_mutations:
            if mutation == style:
                raise ValueError("排序柄焦点安全样本未改变输入：" + label)
            documents = dict(style_documents)
            documents["navigation-customize.css"] = mutation
            errors = focus_errors(mutation, documents)
            if errors:
                raise ValueError(label + "：" + "；".join(errors))
            behavior += 1

        require_documented_counts(read(DOCS), str(DOCS), SCRIPT, structural, behavior)
    except (OSError, ValueError) as error:
        print(f"Navigation customize visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Navigation customize visual: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
