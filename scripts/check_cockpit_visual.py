#!/usr/bin/env python3
"""核对运行状态弹窗的 CPUI scoped 视觉边界与既有只读交互契约。"""
from __future__ import annotations

from collections import defaultdict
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

SCRIPT = "check_cockpit_visual.py"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/cockpit.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCOPE = ".cockpit-surface"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"

FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
TAB_FOCUS_SELECTOR = SCOPE + " .cockpit-tab-btn:focus-visible"
TAB_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
ALLOWED_COCKPIT_FOCUS = frozenset((
    TAB_FOCUS_SELECTOR,
    SCOPE + " .cockpit-refresh:focus-visible",
    SCOPE + " .cockpit-panel:focus-visible",
))
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
    "--cpui-surface": (":root", "html:not(.dark)"),
    "--cpui-foreground": (":root", "html:not(.dark)"),
    "--cpui-ring": (":root", "html:not(.dark)"),
    "--accent-cyan": (":root", "html:not(.dark)"),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)

BASE_SELECTORS = frozenset((
    SCOPE, SCOPE + " .cockpit-toolbar", SCOPE + " .cockpit-tabs-row",
    SCOPE + " .cockpit-tab-btn", SCOPE + " .cockpit-tab-btn.active",
    SCOPE + " .cockpit-tab-btn:focus-visible", SCOPE + " .cockpit-refresh",
    SCOPE + " .cockpit-refresh:hover:not(:disabled)", SCOPE + " .cockpit-refresh:disabled",
    SCOPE + " .cockpit-refresh:focus-visible", SCOPE + " .cockpit-body",
    SCOPE + " .cockpit-notice", SCOPE + " .cockpit-panel:focus-visible",
    SCOPE + " .cockpit-grid", SCOPE + " .cockpit-card", SCOPE + " .cockpit-card h3",
    SCOPE + " .cockpit-subheading", SCOPE + " .cockpit-facts",
    SCOPE + " .cockpit-fact", SCOPE + " .cockpit-fact-label",
    SCOPE + " .cockpit-fact-value", SCOPE + " .cockpit-stack",
    SCOPE + " .cockpit-list", SCOPE + " .cockpit-row",
    SCOPE + " .cockpit-row:hover", SCOPE + " .cockpit-row-attention",
    SCOPE + " .cockpit-row-main", SCOPE + " .cockpit-row-title",
    SCOPE + " .cockpit-row-sub", SCOPE + " .cockpit-row-alert-text",
    SCOPE + " .cockpit-row-actions", SCOPE + " .cockpit-badges",
    SCOPE + " .cockpit-badge", SCOPE + " .cockpit-badge-warn",
    SCOPE + " .cockpit-empty", SCOPE + " .cockpit-error",
))
ALLOWED = {
    None: BASE_SELECTORS,
    MEDIA_640: frozenset((SCOPE + " .cockpit-grid", SCOPE + " .cockpit-badges", SCOPE + " .cockpit-body")),
    REDUCED: frozenset((SCOPE + " .cockpit-tab-btn", SCOPE + " .cockpit-refresh", SCOPE + " .cockpit-row")),
}
ALLOWED_VARS = frozenset(("--radius-sm", "--radius-md", "--radius-full"))
TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-foreground", "--cpui-muted",
    "--cpui-border", "--cpui-danger", "--cpui-warning", "--cpui-ring",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3", "--cpui-space-4",
    "--cpui-space-5", "--cpui-control-height-sm", "--cpui-control-height-md",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
)
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
ZERO_TIME = re.compile(r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I)
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blue brown coral crimson cyan gold gray green indigo ivory khaki lavender lime magenta maroon navy olive orange orchid pink plum purple red salmon silver tan teal tomato turquoise violet white yellow rebeccapurple".split())

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)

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
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str | None, str, str]] = []
    seen: set[tuple[str | None, str]] = set()

    def walk(start: int, end: int, context: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                media = " ".join(prelude.split())
                if context is not None or media not in ALLOWED:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, media)
            else:
                if "," in prelude or "*" in prelude or "::" in prelude:
                    raise ValueError("禁止逗号、通配或伪元素 selector")
                selector = " ".join(prelude.split())
                if selector not in ALLOWED.get(context, frozenset()):
                    raise ValueError("越界或未登记 selector：" + selector)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                key = (context, selector)
                if key in seen:
                    raise ValueError("重复 selector：" + selector)
                seen.add(key)
                rules.append((context, selector, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return rules

def style_errors(style: str) -> list[str]:
    css = strip_comments(style)
    errors: list[str] = []
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return [str(error)]
    if re.search(r"@import|@font-face|\burl\s*\(|!important|(?:^|[;{}\s])content\s*:", css, re.I):
        errors.append("禁止外部资源、important 或动态 content")
    motions: dict[tuple[str, str], int] = {}
    reduced: dict[tuple[str, str], int] = {}
    for ordinal, (context, selector, body) in enumerate(rules):
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = (part.strip() for part in declaration.split(":", 1))
            prop = prop.lower()
            if prop.startswith("--") and not prop.startswith("--cpui-") and prop not in ALLOWED_VARS:
                errors.append("未登记自定义属性 " + prop)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    errors.append("未登记变量 " + variable)
            if COLOR.search(value) or {word.lower() for word in re.findall(r"[A-Za-z]+", value)} & NAMED_COLORS:
                errors.append("硬编码颜色")
            if context == REDUCED:
                if prop != "transition-duration" or value != "0.01ms":
                    errors.append("reduced-motion 必须只使用 transition-duration: 0.01ms")
                else:
                    reduced[(selector, "transition")] = ordinal
            elif prop.startswith("transition") or prop.startswith("animation"):
                if ZERO_TIME.search(value) or re.search(r"\bnone\b", value):
                    errors.append("基础动效禁止零时长或 none")
                motions[(selector, "transition")] = ordinal
    for key, ordinal in motions.items():
        if key not in reduced:
            errors.append("基础动效缺少 reduced-motion 覆盖：" + key[0])
        elif reduced[key] <= ordinal:
            errors.append("reduced-motion 覆盖顺序错误：" + key[0])
    if set(motions) != set(reduced):
        errors.append("reduced-motion 覆盖集合漂移")
    if any(token not in css for token in TOKENS):
        errors.append("CPUI token 不完整")
    if re.search(r"--(?:bg-|text-|border-|accent-|btn-|panel-|transition-)", css):
        errors.append("存在旧变量")
    return errors

def normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())

def declaration_pairs(body: str) -> list[tuple[str, str]] | None:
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

def forbidden_focus_names(body: str) -> list[str]:
    pairs = declaration_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKENS))
    )

def rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))

def targets_cockpit(rule) -> bool:
    cleaned = unescape_css(rule_scope_text(rule))
    return selector_mentions_class(cleaned, "cockpit-surface", include_functional=True) or \
        selector_mentions_class(cleaned, "cockpit-tab-btn", include_functional=True)

GLOBAL_COCKPIT_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_COCKPIT_ATTRIBUTES = frozenset((
    "aria-disabled",
    "class",
    "id",
    "role",
    "tabindex",
    "type",
))
ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)

def generic_cockpit_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_COCKPIT_ANCESTOR_CLASSES:
        return False
    attributes = {
        match.group(1).lower()
        for match in ATTRIBUTE_NAME.finditer(cleaned)
    }
    return attributes <= GLOBAL_COCKPIT_ATTRIBUTES

def selector_specificity(selector: str) -> tuple[int, int]:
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

def can_override_cockpit_focus(selector: str) -> bool:
    ids, classes = selector_specificity(selector)
    return ids > 0 or classes >= 4

def generic_cockpit_override(rule) -> bool:
    scope_text = rule_scope_text(rule)
    return (
        generic_cockpit_selector_may_match(scope_text)
        and can_override_cockpit_focus(scope_text)
    )

def focus_errors(
    style: str,
    style_documents: dict[str, str] | None = None,
) -> list[str]:
    documents = dict(style_documents or {})
    documents["cockpit.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]

    matches = [
        rule
        for rule in rules
        if not rule.contexts
        and normalized_selector(rule.selector) == TAB_FOCUS_SELECTOR
    ]
    if len(matches) != 1:
        problems.append(
            f"{TAB_FOCUS_SELECTOR} 必须且只能声明一次，实际 {len(matches)} 条"
        )
    else:
        pairs = declaration_pairs(matches[0].body)
        if pairs is None or dict(pairs) != TAB_FOCUS_DECLARATIONS or len(pairs) != len(TAB_FOCUS_DECLARATIONS):
            problems.append(f"{TAB_FOCUS_SELECTOR} 焦点声明集合失配")

    for rule in rules:
        if not rule.contexts and normalized_selector(rule.selector) in ALLOWED_COCKPIT_FOCUS:
            continue
        if not targets_cockpit(rule):
            if not generic_cockpit_override(rule):
                continue
        forbidden = forbidden_focus_names(rule.body)
        if forbidden:
            problems.append(
                f"cockpit.css: {rule_scope_text(rule)} 不得声明 "
                + "、".join(forbidden)
            )

    for filename, css in documents.items():
        if filename == "cockpit.css":
            continue
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if not targets_cockpit(rule) and not generic_cockpit_override(rule):
                continue
            forbidden = forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(
                    f"{filename}: {rule_scope_text(rule)} 不得声明 "
                    + "、".join(forbidden)
                )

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
                forbidden = forbidden_focus_names(frame.body)
                if forbidden:
                    problems.append(
                        f"{filename}: {at_rule.prelude} {frame.selector} 不得声明 "
                        + "、".join(forbidden)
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
        component = COMPONENT.read_text(encoding="utf-8")
        style = STYLE.read_text(encoding="utf-8")
        app_css = APP_CSS.read_text(encoding="utf-8")
        replica = REPLICA.read_text(encoding="utf-8")
        docs = DOCS.read_text(encoding="utf-8")
        manifest = MANIFEST.read_text(encoding="utf-8")
        structures = 0
        for fragment in (
            'import "../styles/cockpit.css";',
            'className="cockpit-dialog cockpit-surface"',
            '<div className="cockpit-toolbar" ref={toolbarRef}>',
            'role="tablist" aria-label="运行状态分区"',
            'role="tabpanel" id={cockpitTabPanelId(activeTab)}',
            'data-cockpit-refresh disabled={!harnessUp || loading}',
            'data-cockpit-task-check disabled={checking}',
        ):
            structures += expect(fragment in component, "组件契约缺失：" + fragment)
        structures += expect(not style_errors(style), "CSS 视觉边界失败：" + "；".join(style_errors(style)))
        style_documents = {
            path.name: path.read_text(encoding="utf-8")
            for path in sorted(STYLES_DIR.glob("*.css"))
        }
        structures += expect(
            not focus_errors(style, style_documents),
            "Cockpit 焦点环边界失败：" + "；".join(focus_errors(style, style_documents)),
        )
        structures += expect(not re.search(r"\.(?:cockpit-(?:modal|dialog|toolbar|tabs-row|tab-btn|body|panel|refresh|grid|card|subheading|facts|fact|stack|list|row|badge|empty|error|notice))\b", app_css), "app.css 残留 Cockpit 规则")
        structures += expect(not re.search(r"\.(?:cockpit-(?:dialog|body|notice))\b", replica), "replica.css 残留 Cockpit 规则")
        structures += expect(SCRIPT in docs and SCRIPT in manifest, "文档或 manifest 未接线")
        behavior = 0
        for label, condition in (
            ("保留 tabs 键盘", "onTabKeyDown" in component and "cockpitTabIndexForKey" in component),
            ("保留 tabs 焦点", "tabRefs.current[targetIndex]?.focus()" in component),
            ("保留刷新焦点", "refreshFocus.current = \"wait\"" in component and "shouldFocusCockpitRefresh" in component),
            ("保留 task 核对焦点", "checkFocus.current = \"wait\"" in component and "shouldFocusTaskCheck" in component),
            ("保留只读接口", all(name in component for name in ("readConfig()", "readRuntimeResources()", "listPendingApprovals(APPROVAL_LIMIT)", "listTools()", "configuredModels()", "readTaskStatus(params)"))),
            ("保留加载播报", 'role="status">正在读取内核状态…' in component),
            ("保留 stale epoch", "if (run !== epoch.current) return;" in component),
            ("保留 debounce 清理", "REFRESH_DEBOUNCE_MS" in component and "clearTimeout(timer)" in component),
            ("数据属性稳定", sorted(set(re.findall(r"data-[a-z-]+", component))) == ["data-cockpit-refresh", "data-cockpit-task-check"]),
            ("无危险 DOM", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|fetch\s*\(", component)),
            ("无 CSS runtime", not re.search(r"@import|url\s*\(|!important|position\s*:|z-index\s*:", style)),
        ):
            behavior += expect(condition, label)
        mutated = style.replace("transition-duration: 0.01ms", "transition-duration: 0s", 1)
        behavior += expect(bool(style_errors(mutated)), "reduced motion mutation 未被拒绝")
        mutated = style.replace("var(--cpui-foreground)", "var(--legacy-surface)", 1)
        behavior += expect(bool(style_errors(mutated)), "旧变量 mutation 未被拒绝")
        mutated = style.replace(SCOPE + " {", SCOPE + ", body {", 1)
        behavior += expect(bool(style_errors(mutated)), "越界 selector mutation 未被拒绝")

        def replace_once(source: str, old: str, new: str, label: str) -> str:
            if source.count(old) != 1:
                raise ValueError("变异基线不唯一：" + label)
            return source.replace(old, new, 1)

        focus_rejections = (
            (
                style.replace(FOCUS_OFFSET, "var(--cpui-focus-ring-offset)", 1),
                "Cockpit 标签焦点环不得回退到正向 offset",
                "焦点声明集合失配",
            ),
            (
                style + "\n" + TAB_FOCUS_SELECTOR + " { outline: none; }",
                "Cockpit 焦点规则不得重复回流",
                "必须且只能声明一次",
            ),
            (
                style.replace(
                    "outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";",
                    "outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  outline-width: 0;",
                    1,
                ),
                "Cockpit 焦点规则不得追加 outline longhand",
                "焦点声明集合失配",
            ),
            (
                style + "\n" + SCOPE + " .cockpit-tab-btn:focus-visible { all: unset; }",
                "Cockpit 焦点规则不得使用 all 重置",
                "必须且只能声明一次",
            ),
            (
                style + "\n" + SCOPE + " { --cpui-focus-ring-width: 0px; }",
                "Cockpit 作用域不得重定义焦点令牌",
                "不得重定义 --cpui-focus-ring-width",
            ),
            (
                style + "\n@scope (.cockpit-surface) { .cockpit-tab-btn:focus-visible { outline: none; } }",
                "Cockpit @scope 不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n" + SCOPE + " .cockpit-tab-btn:foc\\75 s-visible { outline: none; }",
                "Cockpit 转义焦点选择器不得回流",
                "必须且只能声明一次",
            ),
            (
                style + "\n" + SCOPE + SCOPE + " .cockpit-tab-btn:focus-visible { outline: none; }",
                "Cockpit 高特异性基础规则不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n@keyframes hide-cockpit-focus { to { outline: none; } }",
                "Cockpit 关键帧不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style + "\n@property --cpui-focus-ring-width { syntax: \"<length>\"; inherits: false; initial-value: 0px; }",
                "Cockpit 样式不得注册焦点令牌",
                "不得注册焦点依赖令牌",
            ),
        )
        for mutation, label, expected in focus_rejections:
            if mutation == style:
                raise ValueError("Cockpit 焦点 mutation 未改变输入：" + label)
            documents = dict(style_documents)
            documents["cockpit.css"] = mutation
            errors = focus_errors(mutation, documents)
            if not any(expected in error for error in errors):
                raise ValueError(f"Cockpit 焦点变异未命中目标诊断：{label}；诊断={errors}")
            behavior += 1

        cross_file_documents = dict(style_documents)
        cross_file_documents["app.css"] = (
            style_documents["app.css"]
            + "\n"
            + SCOPE + " .cockpit-tab-btn:focus-visible { outline: none; }"
        )
        cross_file_errors = focus_errors(style, cross_file_documents)
        behavior += expect(
            any("不得声明 outline" in error for error in cross_file_errors),
            "其他样式表不得覆盖 Cockpit 焦点环",
        )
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
            behavior += expect(
                any("不得声明 outline" in error for error in errors),
                label + "不得覆盖 Cockpit 焦点环",
            )

        safe_focus_mutations = (
            (
                style + "\n" + SCOPE + " .cockpit-empty { --template: \"a; outline: none\"; }",
                "Cockpit 字符串分号不应误判焦点覆盖",
            ),
            (
                style + "\n" + SCOPE + " .cockpit-empty { --template: {foo; outline: none}; }",
                "Cockpit 自定义属性块值不应误判焦点覆盖",
            ),
            (
                style + "\n.cockpit-tab-btn-extra { outline: none; }",
                "Cockpit 相似 class 不应误判焦点覆盖",
            ),
            (
                style + "\n.unrelated-surface button:focus-visible { outline: none; }",
                "非 Cockpit 作用域焦点规则不应误判",
            ),
        )
        for mutation, label in safe_focus_mutations:
            if mutation == style:
                raise ValueError("Cockpit 焦点安全样本未改变输入：" + label)
            documents = dict(style_documents)
            documents["cockpit.css"] = mutation
            behavior += expect(
                not focus_errors(mutation, documents),
                label + "：" + "；".join(focus_errors(mutation, documents)),
            )
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behavior)
        print(f"Cockpit visual: {structures} structural checks, {behavior} behavior checks passed")
        return 0
    except (OSError, ValueError) as error:
        print(f"Cockpit visual 检查失败：{error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
