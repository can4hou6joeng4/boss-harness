#!/usr/bin/env python3
"""核对登录选项面板的 CPUI 作用域样式与键盘/焦点契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
COMPONENT = "apps/desktop/src/renderer/src/components/LoginChoice.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/login-choice.css"
LEGACY = "apps/desktop/src/renderer/src/styles/login-sidebar.css"
STYLES_DIR = "apps/desktop/src/renderer/src/styles"
COMPOSER_COMPANION_SELECTOR = ".thread-composer-inner:has(> .login-choice-surface.is-choosing) > .thread-composer-input"
DOCS = "docs/TECHNICAL_REFERENCE.md"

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

FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
OPTION_FOCUS_SELECTOR = ".login-choice-surface .login-choice-option:focus-visible"
OPTION_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": FOCUS_OFFSET,
}
# Legitimate positive-offset focus rules outside the option scroll body. Focus
# geometry on these selectors must stay a positive-offset ring (never hidden and
# never the fully-inset option variant); other unrelated declarations are allowed.
POSITIVE_FOCUS_DECLARATIONS = {
    "outline": FOCUS_OUTLINE,
    "outline-offset": "var(--cpui-focus-ring-offset)",
}
ALLOWED_LOGIN_FOCUS = frozenset((
    ".login-choice-surface :is(button, input):focus-visible",
    ".login-choice-surface .login-choice-progress:focus",
    ".login-choice-surface .login-choice-description:focus",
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

def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None

def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def _selectors(css: str) -> list[str]:
    return [match.group(1).strip() for match in re.finditer(r"([^{}]+)\{", css)]

def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def _balanced_declarations(css: str) -> str:
    """把 :is(...)/:has(...) 等括号体内的逗号折叠掉，避免 prelude 逗号误拆。"""
    cleaned = _strip_css_comments(css)
    output: list[str] = []
    depth = 0
    for char in cleaned:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "," and depth:
            output.append(" ")
            continue
        output.append(char)
    return "".join(output)

def _scoped_selector_problems(css: str) -> list[str]:
    """按花括号层级解析 selector；@keyframes 体不算越界。"""
    cleaned = _balanced_declarations(_strip_css_comments(css))
    problems: list[str] = []
    stack: list[str] = []
    start = 0
    quote = ""
    escaped = False
    for index, char in enumerate(cleaned):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in "\'\"":
            quote = char
            continue
        if char == "{":
            prelude = " ".join(cleaned[start:index].split())
            start = index + 1
            if prelude.startswith("@keyframes"):
                stack.append("@keyframes")
            elif prelude.startswith("@"):
                stack.append("@block")
            else:
                innermost = stack[-1] if stack else ""
                if innermost != "@keyframes":
                    for selector in (item.strip() for item in prelude.split(",")):
                        if not selector.startswith(".login-choice-surface") and selector != COMPOSER_COMPANION_SELECTOR:
                            problems.append(selector)
        elif char == "}":
            start = index + 1
            if stack:
                stack.pop()
    return problems

def _selector_has(css: str, selector: str, declaration: str) -> bool:
    cleaned = _balanced_declarations(_strip_css_comments(css))
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", cleaned):
        selectors = {" ".join(item.split()) for item in match.group(1).split(",")}
        if selector in selectors and declaration in match.group(2):
            return True
    return False

def _check_structures(component: str, style: str, legacy: str) -> int:
    fragments = (
        'import "../styles/login-choice.css";',
        'className="login-choice login-choice-surface is-choosing"',
        "const statusPanel = <section className={`login-choice login-choice-surface is-status",
    )
    count = sum(_expect(fragment in component, f"LoginChoice 缺少 {fragment}") for fragment in fragments)
    selectors = _selectors(style)
    count += _expect(len(selectors) >= 24, f"作用域规则过少：{len(selectors)}")
    scoped = _scoped_selector_problems(style)
    count += _expect(not scoped, "存在未限定在作用域内的选择器：" + "、".join(scoped[:3]))
    count += _expect(all(token in style for token in ("--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-accent", "--cpui-danger", "--cpui-success", "--cpui-focus-ring-color")), "CSS 未使用完整 CPUI token")
    count += _expect("@media (max-width: 640px)" in style, "缺少窄窗规则")
    count += _expect("@media (prefers-reduced-motion: reduce)" in style, "缺少减少动效规则")
    count += _expect("animation-duration: 0.01ms" in style and "transition-duration: 0.01ms" in style, "减少动效必须使用 0.01ms")
    border = "border: 1px solid var(--cpui-border)"
    count += _expect(_selector_has(style, ".login-choice-surface", border), "登录卡片缺少 1px 边框")
    count += _expect(_selector_has(style, ".login-choice-surface .login-option-number", border), "选项序号缺少 1px 边框")
    count += _expect(_selector_has(style, ".login-choice-surface .login-choice-recommendation", border), "推荐标签缺少 1px 边框")
    for selector in (
        ".login-choice-surface .login-choice-close",
        ".login-choice-surface .login-choice-option",
        ".login-choice-surface .login-options-trigger",
        ".login-choice-surface .login-choice-secondary",
    ):
        count += _expect(_selector_has(style, selector, "background: transparent"), f"{selector} 缺少透明按钮背景")
    reduced = style.split("@media (prefers-reduced-motion: reduce)", 1)[1]
    count += _expect(
        ".login-choice-surface .login-status-symbol.is-loading" in reduced
        and "animation-duration: 0.01ms" in reduced,
        "reduced-motion 必须覆盖加载指示器的高优先级选择器",
    )
    count += _expect(".login-choice-surface" not in legacy, "旧 login-sidebar.css 不得声明 CPUI surface")
    count += _expect(not re.search(r"\.login-choice(?:-[A-Za-z0-9_-]+|\s|\{|\.|:)", legacy), "login-sidebar.css 残留 LoginChoice 选择器")
    legacy_body = re.sub(r"\.login-status-symbol\.is-loading(?=[\s.{:,])", "", legacy)
    count += _expect(not re.search(r"\.login-(?:choice|option|request|status)(?:-[A-Za-z0-9_-]+|\s|\{|\.|:)", legacy_body), "login-sidebar.css 残留登录选项旧选择器")
    count += _expect("@keyframes loginPulse" in style, "login-choice.css 缺少 loginPulse keyframes")
    count += _expect("@container (max-width: 1024px)" in style, "login-choice.css 缺少容器查询")
    count += _expect(_selector_has(style, COMPOSER_COMPANION_SELECTOR, "display: none"), "缺少选择面板打开时隐藏输入框的伴生规则")
    style_documents = {
        path.name: (ROOT / STYLES_DIR / path.name).read_text(encoding="utf-8")
        for path in sorted((ROOT / STYLES_DIR).glob("*.css"))
    }
    focus_problems = _focus_errors(style, style_documents)
    count += _expect(not focus_problems, "登录选项焦点环边界失败：" + "、".join(focus_problems))
    return count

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

def _targets_login_option(rule) -> bool:
    """Return True when a rule lives inside the login surface and carries a focus pseudo-class.

    The option buttons carry ``login-choice-option`` plus state classes
    (``is-highlighted`` / ``is-advancing``) and are also reachable through
    descendant selectors, so matching the literal option class alone misses
    real overrides. Every focus rule scoped to the login surface is therefore
    inspected; the legitimate positive-offset option/progress/description rules
    are validated separately by their exact declaration set.
    """
    cleaned = unescape_css(_rule_scope_text(rule))
    return selector_mentions_class(cleaned, "login-choice-surface", include_functional=True) and \
        bool(re.search(r":focus(?:-visible)?(?:\b|[:\(])", cleaned))

GLOBAL_LOGIN_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_LOGIN_ATTRIBUTES = frozenset((
    "aria-disabled", "class", "id", "role", "tabindex", "type",
))
_ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)

def _generic_login_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_LOGIN_ANCESTOR_CLASSES:
        return False
    attributes = {match.group(1).lower() for match in _ATTRIBUTE_NAME.finditer(cleaned)}
    return attributes <= GLOBAL_LOGIN_ATTRIBUTES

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

def _can_override_login_focus(selector: str) -> bool:
    ids, classes = _selector_specificity(selector)
    return ids > 0 or classes >= 4

def _generic_login_override(rule) -> bool:
    scope_text = _rule_scope_text(rule)
    return _generic_login_selector_may_match(scope_text) and _can_override_login_focus(scope_text)

def _focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    documents = dict(style_documents)
    documents["login-choice.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]

    matches = [
        rule for rule in rules
        if not rule.contexts and _normalized_selector(rule.selector) == OPTION_FOCUS_SELECTOR
    ]
    if len(matches) != 1:
        problems.append(f"{OPTION_FOCUS_SELECTOR} 必须且只能声明一次，实际 {len(matches)} 条")
    else:
        pairs = _declaration_pairs(matches[0].body)
        if pairs is None or dict(pairs) != OPTION_FOCUS_DECLARATIONS or len(pairs) != len(OPTION_FOCUS_DECLARATIONS):
            problems.append(f"{OPTION_FOCUS_SELECTOR} 焦点声明集合失配")

    def _positive_ring_problems(body: str) -> list[str]:
        pairs = _declaration_pairs(body)
        if pairs is None:
            return ["声明格式无效或重复"]
        mapping = dict(pairs)
        if "all" in mapping:
            return ["all"]
        problems: list[str] = []
        for name, value in pairs:
            if name == "outline":
                if value != FOCUS_OUTLINE:
                    problems.append("outline 必须为 CPUI 焦点环")
            elif name.startswith("outline") and name != "outline-offset":
                problems.append(name)
            elif name == "outline-offset" and value != POSITIVE_FOCUS_DECLARATIONS["outline-offset"]:
                problems.append("outline-offset 必须为正向 CPUI 偏移")
        # When the outline family is present it must carry the shorthand ring;
        # a lone longhand or a hidden ring is rejected. Unrelated declarations
        # (border-radius, etc.) are left untouched.
        has_ring = "outline" in mapping or "outline-offset" in mapping \
            or "outline-style" in mapping or "outline-width" in mapping \
            or "outline-color" in mapping
        if has_ring and "outline" not in mapping:
            problems.append("outline 简写缺失")
        return sorted(set(problems))

    for rule in rules:
        if not rule.contexts:
            selector = _normalized_selector(rule.selector)
            if selector == OPTION_FOCUS_SELECTOR:
                continue
            if selector in ALLOWED_LOGIN_FOCUS:
                bad = _positive_ring_problems(rule.body)
                if bad:
                    problems.append(f"login-choice.css: {_rule_scope_text(rule)} 焦点几何失配：" + "、".join(bad))
                continue
        if not _targets_login_option(rule):
            if not _generic_login_override(rule):
                continue
        forbidden = _forbidden_focus_names(rule.body)
        if forbidden:
            problems.append(f"login-choice.css: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))

    for filename, css in documents.items():
        if filename == "login-choice.css":
            continue
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if not _targets_login_option(rule) and not _generic_login_override(rule):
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

def _check_behaviors(component: str, style: str, legacy: str) -> int:
    checks = (
        ("保留 radiogroup 语义", 'role="radiogroup"' in component and "aria-orientation" in component),
        ("保留 roving tabindex", "tabIndex={choice === option.id ? 0 : -1}" in component),
        ("保留意图纯函数判定", "const intent = loginChoiceIntent(optionIds, choice, focused, event.key, event.repeat);" in component),
        ("保留忙碌过渡态锁定", "if (busy || advancing || timer.current !== null) return;" in component),
        ("保留忙碌焦点落到状态区", "busyStatus.current.focus({ preventScroll: true });" in component),
        ("保留状态播报", 'aria-live="polite" aria-atomic="true"' in component),
        ("保留外部点击收起", 'document.addEventListener("pointerdown", handleOutsidePointer, true);' in component),
        ("保留数字快捷键", "/^[1-9]$/.test(event.key)" in component),
        ("不新增危险 DOM", all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML"))),
        ("不新增 IPC/RPC/网络调用", not re.search(r"window\.boss|fetch\(|ipcRenderer", component + style)),
        ("不新增外部样式资源", "@import" not in style and "url(" not in style),
        ("不硬编码颜色", not re.search(r"#[0-9a-fA-F]{3,8}", style)),
        ("不使用 important", "!important" not in style),
    )
    count = sum(_expect(condition, message) for message, condition in checks)
    mutations = (
        (".login-choice { color: var(--text-main); }", "legacy root"),
        (".login-choice-option:hover { color: var(--text-main); }", "legacy option"),
        (".login-choice-submit { background: var(--btn-primary-bg); }", "legacy submit"),
        (".login-choice-secondary:focus-visible { color: var(--text-main); }", "legacy secondary"),
        (".login-choice-extra { color: var(--text-main); }", "similar class"),
    )
    for mutation, label in mutations:
        found = bool(re.search(r"\.login-choice(?:-option|-submit|-secondary)?(?:\s|:|\{|$)", mutation))
        if label == "similar class":
            count += _expect(not found and ".login-choice-extra" in mutation, "相似 class mutation 被错误视为目标")
        else:
            count += _expect(found and "login-choice-surface" not in mutation and re.search(r"(?:color|background)\s*:\s*var\(--(?:text|btn)-", mutation), f"{label} mutation 构造失败")
            count += _expect(bool(_scoped_selector_problems(legacy + "\n" + mutation)), f"{label} mutation 未被作用域解析拒绝")
    geometry_mutations = (
        (style.replace("container-type: inline-size;", "", 1), "缺少容器查询上下文"),
        (style.replace("max-height: min(60vh, 400px);", "", 1), "缺少选择面板高度上限"),
        (style.replace(COMPOSER_COMPANION_SELECTOR, ".thread-composer-inner > .thread-composer-input", 1), "伴生规则失去选择面板限定"),
    )
    for mutated, label in geometry_mutations:
        count += _expect(mutated != style, f"几何 mutation 未实际改动：{label}")
    count += _expect(".thread-composer-inner:has(> .is-choosing)" not in style, "伴生规则退化为无 surface 限定")
    count += _expect(".login-choice-extra" not in style and ".login-choice-extra" not in component, "相似 class 泄漏")

    style_documents = {
        path.name: (ROOT / STYLES_DIR / path.name).read_text(encoding="utf-8")
        for path in sorted((ROOT / STYLES_DIR).glob("*.css"))
    }
    focus_rejections = (
        (style.replace(FOCUS_OFFSET, "var(--cpui-focus-ring-offset)", 1),
         "登录选项焦点环不得回退到正向 offset", "焦点声明集合失配"),
        (style + "\n" + OPTION_FOCUS_SELECTOR + " { outline: none; }",
         "登录选项焦点规则不得重复回流", "必须且只能声明一次"),
        (style.replace(
            "outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";",
            "outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n  outline-width: 0;",
            1),
         "登录选项焦点规则不得追加 outline longhand", "焦点声明集合失配"),
        (style + "\n.login-choice-surface .login-choice-option:focus-visible { all: unset; }",
         "登录选项焦点规则不得使用 all 重置", "必须且只能声明一次"),
        (style + "\n.login-choice-surface { --cpui-focus-ring-width: 0px; }",
         "登录作用域不得重定义焦点令牌", "不得重定义 --cpui-focus-ring-width"),
        (style + "\n@scope (.login-choice-surface) { .login-choice-option:focus-visible { outline: none; } }",
         "登录 @scope 不得隐藏焦点", "不得声明 outline"),
        (style + "\n.login-choice-surface .login-choice-option:foc\\75 s-visible { outline: none; }",
         "登录转义焦点选择器不得回流", "必须且只能声明一次"),
        (style + "\n.login-choice-surface.login-choice-surface .login-choice-option:focus-visible { outline: none; }",
         "登录高特异性基础规则不得隐藏焦点", "不得声明 outline"),
        (style + "\n@keyframes hide-login-focus { to { outline: none; } }",
         "登录关键帧不得隐藏焦点", "不得声明 outline"),
        (style + "\n@property --cpui-focus-ring-width { syntax: \"<length>\"; inherits: false; initial-value: 0px; }",
         "登录样式不得注册焦点令牌", "不得注册焦点依赖令牌"),
        (style + "\n.login-choice-surface .is-highlighted:focus-visible { outline: none; }",
         "登录状态类焦点规则不得隐藏焦点环", "不得声明 outline"),
        (style + "\n.login-choice-surface .login-choice-options button:focus-visible { outline: none; }",
         "登录选项后代按钮焦点规则不得隐藏焦点环", "不得声明 outline"),
        (style.replace(
            ".login-choice-surface :is(button, input):focus-visible,\n"
            ".login-choice-surface .login-choice-progress:focus,\n"
            ".login-choice-surface .login-choice-description:focus {\n"
            "  outline: " + FOCUS_OUTLINE + ";\n"
            "  outline-offset: var(--cpui-focus-ring-offset);\n"
            "}",
            ".login-choice-surface :is(button, input):focus-visible,\n"
            ".login-choice-surface .login-choice-progress:focus,\n"
            ".login-choice-surface .login-choice-description:focus {\n"
            "  outline: none;\n"
            "}",
            1),
         "登录通用焦点规则不得改为隐藏焦点环", "焦点几何失配"),
    )
    for mutation, label, expected in focus_rejections:
        count += _expect(mutation != style, f"登录焦点 mutation 未改变输入：{label}")
        documents = dict(style_documents)
        documents["login-choice.css"] = mutation
        errors = _focus_errors(mutation, documents)
        count += _expect(any(expected in error for error in errors),
                         f"登录焦点变异未命中目标诊断：{label}；诊断={errors}")

    cross_file_documents = dict(style_documents)
    cross_file_documents["app.css"] = (
        style_documents["app.css"]
        + "\n.login-choice-surface .login-choice-option:focus-visible { outline: none; }"
    )
    count += _expect(
        any("不得声明 outline" in error for error in _focus_errors(style, cross_file_documents)),
        "其他样式表不得覆盖登录选项焦点环",
    )
    for mutation, label in (
        ("[class][class][class][class] button:focus-visible { outline: none; }", "通用 class 属性高特异性规则"),
        (".dark.dark.dark.dark button:focus-visible { outline: none; }", "重复全局祖先类高特异性规则"),
        ("#root #root button:focus-visible { outline: none; }", "高特异性 ID 规则"),
    ):
        documents = dict(style_documents)
        documents["app.css"] = style_documents["app.css"] + "\n" + mutation
        count += _expect(
            any("不得声明 outline" in error for error in _focus_errors(style, documents)),
            label + "不得覆盖登录选项焦点环",
        )

    for mutation, label in (
        (style + "\n.login-choice-surface .login-choice-details { --template: \"a; outline: none\"; }",
         "登录字符串分号不应误判焦点覆盖"),
        (style + "\n.login-choice-surface .login-choice-details { --template: {foo; outline: none}; }",
         "登录自定义属性块值不应误判焦点覆盖"),
        (style + "\n.login-choice-option-extra { outline: none; }",
         "登录相似 class 不应误判焦点覆盖"),
        (style + "\n.unrelated-surface button:focus-visible { outline: none; }",
         "非登录作用域焦点规则不应误判"),
    ):
        count += _expect(mutation != style, f"登录焦点安全样本未改变输入：{label}")
        documents = dict(style_documents)
        documents["login-choice.css"] = mutation
        count += _expect(not _focus_errors(mutation, documents),
                         label + "：" + "、".join(_focus_errors(mutation, documents)))
    return count

def main() -> int:
    try:
        component = _read(COMPONENT)
        style = _read(STYLE)
        legacy = _read(LEGACY)
        docs = _read(DOCS)
        structures = _check_structures(component, style, legacy)
        behaviors = _check_behaviors(component, style, legacy)
        _expect("check_login_choice_visual.py" in docs, "技术文档缺少 LoginChoice guard 说明")
    except (OSError, ValueError) as error:
        print(f"LoginChoice visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"LoginChoice visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
